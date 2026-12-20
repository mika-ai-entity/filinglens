"""OpenAI-Compatible nvidia/Nemotron-3.5-Super-VL Adapter.

Supports:
- Nebius Token Factory serverless endpoint (https://api.studio.nebius.com/v1/)
- Self-hosted vLLM endpoint (http://localhost:8000/v1)
- Multi-page base64 PNG ingestion with structured JSON schema response_format
- Tool definitions for deterministic lookup_sec_xbrl and measure_chart_lie_factor
- ffmpeg keyframe extraction for 60-second earnings webcast video clips
- Deterministic --offline-demo replay mode at $0 before Nebius credits are active
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import requests

DEFAULT_MODEL = "nvidia/Nemotron-3.5-Super-VL"
DEFAULT_NEBIUS_BASE_URL = "https://api.studio.nebius.com/v1"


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
    """OpenAI-compatible client for nvidia/Nemotron-3.5-Super-VL on Nebius Token Factory or vLLM."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: str = DEFAULT_MODEL,
        timeout: int = 120,
    ) -> None:
        self.base_url = (
            base_url
            or os.environ.get("NEMOTRON_BASE_URL")
            or DEFAULT_NEBIUS_BASE_URL
        ).rstrip("/")
        self.api_key = api_key or os.environ.get("NEBIUS_API_KEY") or ""
        self.model = model
        self.timeout = timeout

    def build_extraction_payload(
        self,
        ticker: str,
        slide_image_paths: Sequence[str | Path],
        include_tools: bool = True,
    ) -> Dict[str, Any]:
        content: List[Dict[str, Any]] = [
            {
                "type": "text",
                "text": (
                    f"You are FilingLens, an institutional SEC EDGAR financial auditor inspecting an investor presentation for {ticker}. "
                    "Extract every quantitative financial claim (headline slides AND appendix GAAP-to-Non-GAAP reconciliation bridges). "
                    "For each claim, identify whether GAAP is presented with equal or greater prominence on the same slide (SEC Reg G). "
                    "Do not guess bar heights visually—invoke measure_chart_lie_factor for bar charts and lookup_sec_xbrl for SEC verification."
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
            "response_format": EXTRACTION_JSON_SCHEMA,
            "messages": [{"role": "user", "content": content}],
        }
        if include_tools:
            payload["tools"] = TOOL_DEFINITIONS
        return payload

    def extract_slides(
        self,
        ticker: str,
        slide_image_paths: Sequence[str | Path],
        offline_replay_path: Optional[str | Path] = None,
    ) -> Dict[str, Any]:
        if offline_replay_path is not None:
            return json.loads(Path(offline_replay_path).read_text(encoding="utf-8"))

        if not self.api_key and "localhost" not in self.base_url and "127.0.0.1" not in self.base_url:
            raise RuntimeError(
                "NEBIUS_API_KEY not set and no offline_replay_path provided. "
                "Set NEBIUS_API_KEY (Nebius Token Factory) or NEMOTRON_BASE_URL=http://localhost:8000/v1 (vLLM), "
                "or pass --offline-demo for deterministic $0 replay."
            )

        payload = self.build_extraction_payload(ticker, slide_image_paths, include_tools=False)
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        resp = requests.post(
            f"{self.base_url}/chat/completions",
            headers=headers,
            json=payload,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        body = resp.json()
        msg_content = body["choices"][0]["message"]["content"]
        return json.loads(msg_content)
