"""OpenAI-Compatible nvidia/Nemotron-3.5-Super-VL & Multi-Provider VLM Adapter.

Supports:
- Nebius Token Factory serverless endpoint (https://api.tokenfactory.nebius.com/v1/) — default primary
- Configurable OpenAI-compatible providers via FILINGLENS_VLM_BASE_URL / FILINGLENS_VLM_MODEL / FILINGLENS_VLM_API_KEY
  (e.g., Groq, OpenRouter, Gemini OpenAI-compatible endpoint, or self-hosted vLLM)
- Multi-page base64 PNG ingestion with strict Pydantic JSON schema validation
- Exponential backoff retries on transient 429/5xx/network errors and json_schema -> json_object fallback
- Tool definitions for deterministic lookup_sec_xbrl and measure_chart_lie_factor
- ffmpeg keyframe extraction for 60-second earnings webcast video clips
- Deterministic --offline-demo replay mode at $0 before live API credits are active
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Sequence, Union

import requests
from pydantic import BaseModel, ConfigDict, Field, ValidationError

DEFAULT_MODEL = "nvidia/Nemotron-3.5-Super-VL"
DEFAULT_NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1"
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
_FENCE_RE = re.compile(r"^\x60{3}(?:json)?\s*(.*?)\s*\x60{3}$", flags=re.S | re.I)


class VLMExtractionError(RuntimeError):
    """Structured error raised when VLM inference or schema validation fails."""

    def __init__(
        self,
        message: str,
        *,
        provider_url: str = "",
        model: str = "",
        status_code: Optional[int] = None,
        detail: str = "",
    ) -> None:
        super().__init__(message)
        self.provider_url = provider_url
        self.model = model
        self.status_code = status_code
        self.detail = detail


class ExtractedClaim(BaseModel):
    model_config = ConfigDict(extra="ignore")

    claim_id: str = Field(..., min_length=1)
    slide_number: int = Field(..., ge=0)
    metric: str = Field(..., min_length=1)
    fiscal_year: int = Field(..., ge=1990, le=2100)
    fiscal_period: str = Field(..., min_length=1)
    claimed_raw: Union[str, int, float]
    unit_hint: Optional[str] = None
    basis: Literal["GAAP", "Non-GAAP", "Unknown"] = "Unknown"
    gaap_prominent_on_slide: bool = True
    source_quote: str = ""


class ExtractedAdjustment(BaseModel):
    model_config = ConfigDict(extra="ignore")

    label: str = Field(..., min_length=1)
    amount_raw: Union[str, int, float]


class ExtractedBridge(BaseModel):
    model_config = ConfigDict(extra="ignore")

    bridge_id: str = Field(..., min_length=1)
    appendix_slide_number: int = Field(..., ge=0)
    metric: str = Field(..., min_length=1)
    fiscal_year: int = Field(..., ge=1990, le=2100)
    fiscal_period: str = Field(..., min_length=1)
    gaap_raw: Union[str, int, float]
    non_gaap_raw: Union[str, int, float]
    adjustments: List[ExtractedAdjustment] = Field(default_factory=list)


class VLMExtractionResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ticker: str = Field(..., min_length=1)
    claims: List[ExtractedClaim] = Field(default_factory=list)
    reconciliation_bridges: List[ExtractedBridge] = Field(default_factory=list)


EXTRACTION_JSON_SCHEMA: Dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "filinglens_deck_extraction",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string"},
                "claims": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "claim_id": {"type": "string"},
                            "slide_number": {"type": "integer"},
                            "metric": {"type": "string"},
                            "fiscal_year": {"type": "integer"},
                            "fiscal_period": {"type": "string"},
                            "claimed_raw": {"type": "string"},
                            "unit_hint": {"type": "string"},
                            "basis": {"type": "string", "enum": ["GAAP", "Non-GAAP", "Unknown"]},
                            "gaap_prominent_on_slide": {"type": "boolean"},
                            "source_quote": {"type": "string"},
                        },
                        "required": [
                            "claim_id",
                            "slide_number",
                            "metric",
                            "fiscal_year",
                            "fiscal_period",
                            "claimed_raw",
                            "basis",
                            "source_quote",
                        ],
                    },
                },
                "reconciliation_bridges": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "bridge_id": {"type": "string"},
                            "appendix_slide_number": {"type": "integer"},
                            "metric": {"type": "string"},
                            "fiscal_year": {"type": "integer"},
                            "fiscal_period": {"type": "string"},
                            "gaap_raw": {"type": "string"},
                            "non_gaap_raw": {"type": "string"},
                            "adjustments": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "label": {"type": "string"},
                                        "amount_raw": {"type": "string"},
                                    },
                                    "required": ["label", "amount_raw"],
                                },
                            },
                        },
                        "required": [
                            "bridge_id",
                            "appendix_slide_number",
                            "metric",
                            "fiscal_year",
                            "fiscal_period",
                            "gaap_raw",
                            "non_gaap_raw",
                        ],
                    },
                },
            },
            "required": ["ticker", "claims", "reconciliation_bridges"],
        },
    },
}

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "lookup_sec_xbrl",
            "description": "Resolve an audited GAAP metric from live SEC EDGAR XBRL companyfacts with restatement-safe period matching and derived Q4 support.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticker": {"type": "string"},
                    "metric": {"type": "string"},
                    "fiscal_year": {"type": "integer"},
                    "fiscal_period": {"type": "string", "enum": ["FY", "Q1", "Q2", "Q3", "Q4", "6M", "9M"]},
                },
                "required": ["ticker", "metric", "fiscal_year", "fiscal_period"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "measure_chart_lie_factor",
            "description": "Run deterministic CV bar-height geometry detection on a rendered slide PNG and compute Tufte's Lie Factor to catch truncated/distorted axes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "slide_image_path": {"type": "string"},
                    "chart_title": {"type": "string"},
                    "labels": {"type": "array", "items": {"type": "string"}},
                    "values": {"type": "array", "items": {"type": "number"}},
                },
                "required": ["slide_image_path", "chart_title", "labels", "values"],
            },
        },
    },
]


def _strip_json_fences(raw_text: str) -> str:
    text = raw_text.strip()
    m = _FENCE_RE.match(text)
    return m.group(1).strip() if m else text


def validate_extraction_payload(
    raw: Union[str, Dict[str, Any]],
    *,
    provider_url: str = "",
    model: str = "",
) -> Dict[str, Any]:
    """Parse and strictly validate VLM extraction JSON against VLMExtractionResult."""
    if isinstance(raw, str):
        cleaned = _strip_json_fences(raw)
        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise VLMExtractionError(
                f"VLM returned invalid JSON: {exc}",
                provider_url=provider_url,
                model=model,
                detail=cleaned[:300],
            ) from exc
    elif isinstance(raw, dict):
        parsed = raw
    else:
        raise VLMExtractionError(
            f"Unexpected VLM response type: {type(raw).__name__}",
            provider_url=provider_url,
            model=model,
        )

    try:
        validated = VLMExtractionResult.model_validate(parsed)
    except ValidationError as exc:
        raise VLMExtractionError(
            f"VLM JSON failed strict schema validation: {exc.error_count()} error(s)",
            provider_url=provider_url,
            model=model,
            detail=str(exc)[:600],
        ) from exc

    return validated.model_dump()


def encode_image_data_url(image_path: str | Path) -> str:
    p = Path(image_path)
    mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def extract_video_keyframes(
    video_path: str | Path,
    output_dir: str | Path,
    fps: float = 0.25,
    max_frames: int = 16,
) -> List[Path]:
    """Extract evenly-spaced PNG keyframes from an earnings webcast clip using ffmpeg."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg not found on PATH; cannot sample video keyframes.")
    out_d = Path(output_dir)
    out_d.mkdir(parents=True, exist_ok=True)
    pattern = str(out_d / "frame_%03d.png")
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(video_path),
        "-vf",
        f"fps={fps}",
        "-frames:v",
        str(max_frames),
        pattern,
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return sorted(out_d.glob("frame_*.png"))


class NemotronVLClient:
    """OpenAI-compatible client for nvidia/Nemotron-3.5-Super-VL on Nebius Token Factory or other VLM endpoints."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        timeout: int = 120,
        max_retries: int = 3,
        backoff_base: float = 1.0,
    ) -> None:
        self.base_url = (
            base_url
            or os.environ.get("FILINGLENS_VLM_BASE_URL")
            or os.environ.get("NEMOTRON_BASE_URL")
            or DEFAULT_NEBIUS_BASE_URL
        ).rstrip("/")
        self.api_key = (
            api_key
            if api_key is not None
            else (os.environ.get("FILINGLENS_VLM_API_KEY") or os.environ.get("NEBIUS_API_KEY") or "")
        )
        self.model = (
            model
            or os.environ.get("FILINGLENS_VLM_MODEL")
            or os.environ.get("NEMOTRON_MODEL")
            or DEFAULT_MODEL
        )
        self.timeout = timeout
        self.max_retries = max(1, int(max_retries))
        self.backoff_base = float(backoff_base)

    @property
    def is_local_endpoint(self) -> bool:
        return "localhost" in self.base_url or "127.0.0.1" in self.base_url

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key) or self.is_local_endpoint

    def build_extraction_payload(
        self,
        ticker: str,
        slide_image_paths: Sequence[str | Path],
        include_tools: bool = True,
        response_format: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        content: List[Dict[str, Any]] = [
            {
                "type": "text",
                "text": (
                    f"You are FilingLens, an institutional SEC EDGAR financial auditor inspecting an investor presentation for {ticker}. "
                    "Extract every quantitative financial claim (headline slides AND appendix GAAP-to-Non-GAAP reconciliation bridges). "
                    "For each claim, identify whether GAAP is presented with equal or greater prominence on the same slide (SEC Reg G). "
                    "Do not guess bar heights visually—invoke measure_chart_lie_factor for bar charts and lookup_sec_xbrl for SEC verification. "
                    "Return strictly valid JSON with keys: ticker, claims, reconciliation_bridges."
                ),
            }
        ]
        for idx, img_p in enumerate(slide_image_paths, 1):
            content.append({"type": "text", "text": f"--- Slide Image {idx}: {Path(img_p).name} ---"})
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": encode_image_data_url(img_p)},
                }
            )

        payload: Dict[str, Any] = {
            "model": self.model,
            "temperature": 0.0,
            "response_format": response_format if response_format is not None else EXTRACTION_JSON_SCHEMA,
            "messages": [{"role": "user", "content": content}],
        }
        if include_tools:
            payload["tools"] = TOOL_DEFINITIONS
        return payload

    def _post_with_retry(self, payload: Dict[str, Any], headers: Dict[str, str]) -> Dict[str, Any]:
        url = f"{self.base_url}/chat/completions"
        last_exc: Optional[Exception] = None
        last_status: Optional[int] = None
        last_detail = ""
        downgraded_format = False

        for attempt in range(self.max_retries):
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=self.timeout)
                last_status = resp.status_code
                if resp.status_code == 200:
                    return resp.json()

                last_detail = (resp.text or "")[:500]
                if (
                    resp.status_code == 400
                    and not downgraded_format
                    and isinstance(payload.get("response_format"), dict)
                    and payload["response_format"].get("type") == "json_schema"
                ):
                    downgraded_format = True
                    payload = {**payload, "response_format": {"type": "json_object"}}
                    continue

                if resp.status_code in RETRYABLE_STATUS_CODES and attempt < self.max_retries - 1:
                    retry_after = resp.headers.get("Retry-After")
                    delay = float(retry_after) if retry_after and retry_after.replace(".", "", 1).isdigit() else self.backoff_base * (2 ** attempt)
                    time.sleep(delay)
                    continue

                raise VLMExtractionError(
                    f"VLM endpoint {url} (model={self.model}) returned HTTP {resp.status_code}: {last_detail}",
                    provider_url=self.base_url,
                    model=self.model,
                    status_code=resp.status_code,
                    detail=last_detail,
                )
            except VLMExtractionError:
                raise
            except requests.RequestException as exc:
                last_exc = exc
                if attempt < self.max_retries - 1:
                    time.sleep(self.backoff_base * (2 ** attempt))
                    continue
                raise VLMExtractionError(
                    f"VLM request to {url} (model={self.model}) failed after {self.max_retries} attempts: {exc}",
                    provider_url=self.base_url,
                    model=self.model,
                    status_code=last_status,
                    detail=str(exc),
                ) from exc

        raise VLMExtractionError(
            f"VLM request to {url} (model={self.model}) exhausted {self.max_retries} retries (last status={last_status})",
            provider_url=self.base_url,
            model=self.model,
            status_code=last_status,
            detail=last_detail or (str(last_exc) if last_exc else ""),
        )

    def extract_slides(
        self,
        ticker: str,
        slide_image_paths: Sequence[str | Path],
        offline_replay_path: Optional[str | Path] = None,
    ) -> Dict[str, Any]:
        if offline_replay_path is not None:
            raw_replay = json.loads(Path(offline_replay_path).read_text(encoding="utf-8"))
            return validate_extraction_payload(raw_replay, provider_url="offline-replay", model=self.model)

        if not self.is_configured:
            raise VLMExtractionError(
                "No VLM API key configured and no offline_replay_path provided. "
                "Set NEBIUS_API_KEY (Nebius Token Factory), FILINGLENS_VLM_API_KEY + FILINGLENS_VLM_BASE_URL, "
                "NEMOTRON_BASE_URL=http://localhost:8000/v1 (vLLM), or pass --offline-demo for deterministic $0 replay.",
                provider_url=self.base_url,
                model=self.model,
            )

        payload = self.build_extraction_payload(ticker, slide_image_paths, include_tools=False)
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        body = self._post_with_retry(payload, headers)
        try:
            msg_content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise VLMExtractionError(
                f"Malformed chat completion envelope from {self.base_url}: missing choices[0].message.content",
                provider_url=self.base_url,
                model=self.model,
                detail=str(body)[:400],
            ) from exc

        return validate_extraction_payload(msg_content, provider_url=self.base_url, model=self.model)
