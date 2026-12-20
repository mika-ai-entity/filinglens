"""Unit tests for the multi-provider NemotronVLClient harness."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest
import requests

from filinglens.nemotron_client import (
    DEFAULT_MODEL,
    DEFAULT_NEBIUS_BASE_URL,
    NemotronVLClient,
    VLMExtractionError,
    validate_extraction_payload,
)

PNG_HEADER = bytes.fromhex("89504e470d0a1a0a")


def _sample_extraction(ticker: str = "NVDA") -> Dict[str, Any]:
    return {
        "ticker": ticker,
        "claims": [
            {
                "claim_id": f"{ticker}-01",
                "slide_number": 3,
                "metric": "revenue",
                "fiscal_year": 2026,
                "fiscal_period": "FY",
                "claimed_raw": "$215.9B",
                "unit_hint": "USD",
                "basis": "GAAP",
                "gaap_prominent_on_slide": True,
                "source_quote": "FY26 revenue of $215.9B",
            }
        ],
        "reconciliation_bridges": [
            {
                "bridge_id": f"{ticker}-B1",
                "appendix_slide_number": 14,
                "metric": "net_income",
                "fiscal_year": 2026,
                "fiscal_period": "FY",
                "gaap_raw": "$100.0B",
                "non_gaap_raw": "$105.0B",
                "adjustments": [{"label": "Stock-based compensation", "amount_raw": "$5.0B"}],
            }
        ],
    }


def test_default_provider_is_nebius_token_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "FILINGLENS_VLM_BASE_URL",
        "FILINGLENS_VLM_MODEL",
        "FILINGLENS_VLM_API_KEY",
        "NEMOTRON_BASE_URL",
        "NEMOTRON_MODEL",
        "NEBIUS_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)

    client = NemotronVLClient()
    assert client.base_url == DEFAULT_NEBIUS_BASE_URL == "https://api.tokenfactory.nebius.com/v1"
    assert client.model == DEFAULT_MODEL == "nvidia/Nemotron-3.5-Super-VL"
    assert client.api_key == ""
    assert client.is_configured is False


def test_provider_env_override_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEBIUS_API_KEY", "nebius-key")
    monkeypatch.setenv("NEMOTRON_BASE_URL", "https://legacy.example/v1")
    monkeypatch.setenv("NEMOTRON_MODEL", "legacy/model")
    monkeypatch.setenv("FILINGLENS_VLM_API_KEY", "override-key")
    monkeypatch.setenv("FILINGLENS_VLM_BASE_URL", "https://openrouter.ai/api/v1/")
    monkeypatch.setenv("FILINGLENS_VLM_MODEL", "qwen/qwen2.5-vl-72b-instruct")

    client = NemotronVLClient()
    assert client.base_url == "https://openrouter.ai/api/v1"
    assert client.model == "qwen/qwen2.5-vl-72b-instruct"
    assert client.api_key == "override-key"
    assert client.is_configured is True


def test_strict_json_validation_and_fence_stripping() -> None:
    fence = chr(96) * 3
    fenced = f"{fence}json\n" + json.dumps(_sample_extraction("MSFT")) + f"\n{fence}"
    res = validate_extraction_payload(fenced)
    assert res["ticker"] == "MSFT"
    assert len(res["claims"]) == 1
    assert res["claims"][0]["metric"] == "revenue"
    assert len(res["reconciliation_bridges"]) == 1

    with pytest.raises(VLMExtractionError, match="invalid JSON"):
        validate_extraction_payload("{not-json")

    with pytest.raises(VLMExtractionError, match="strict schema validation"):
        validate_extraction_payload({"ticker": "MSFT", "claims": [{"slide_number": "bad"}]})


def test_offline_replay_mode_validates_without_api_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    monkeypatch.delenv("FILINGLENS_VLM_API_KEY", raising=False)

    replay = tmp_path / "replay.json"
    replay.write_text(json.dumps(_sample_extraction("AAPL")), encoding="utf-8")

    client = NemotronVLClient()
    out = client.extract_slides("AAPL", [], offline_replay_path=replay)
    assert out["ticker"] == "AAPL"
    assert out["claims"][0]["claimed_raw"] == "$215.9B"


def test_missing_api_key_raises_crisp_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    monkeypatch.delenv("FILINGLENS_VLM_API_KEY", raising=False)
    monkeypatch.delenv("FILINGLENS_VLM_BASE_URL", raising=False)
    monkeypatch.delenv("NEMOTRON_BASE_URL", raising=False)

    client = NemotronVLClient()
    with pytest.raises(VLMExtractionError, match="No VLM API key configured"):
        client.extract_slides("NVDA", [])


def test_retry_on_429_and_503_then_succeeds(tmp_path: Path) -> None:
    img = tmp_path / "slide.png"
    img.write_bytes(PNG_HEADER)

    resp_429 = MagicMock(status_code=429, text="rate limited", headers={"Retry-After": "0"})
    resp_503 = MagicMock(status_code=503, text="unavailable", headers={})
    resp_200 = MagicMock(status_code=200, headers={})
    resp_200.json.return_value = {"choices": [{"message": {"content": json.dumps(_sample_extraction("AMD"))}}]}

    client = NemotronVLClient(api_key="test-key", max_retries=3, backoff_base=0.0)
    with patch("filinglens.nemotron_client.requests.post", side_effect=[resp_429, resp_503, resp_200]) as mock_post:
        with patch("filinglens.nemotron_client.time.sleep"):
            out = client.extract_slides("AMD", [img])

    assert mock_post.call_count == 3
    assert out["ticker"] == "AMD"


def test_non_retryable_401_fails_immediately(tmp_path: Path) -> None:
    img = tmp_path / "slide.png"
    img.write_bytes(PNG_HEADER)

    resp_401 = MagicMock(status_code=401, text="invalid api key", headers={})
    client = NemotronVLClient(api_key="bad-key", max_retries=3, backoff_base=0.0)
    with patch("filinglens.nemotron_client.requests.post", return_value=resp_401) as mock_post:
        with pytest.raises(VLMExtractionError) as exc_info:
            client.extract_slides("AMD", [img])

    assert mock_post.call_count == 1
    assert exc_info.value.status_code == 401


def test_json_schema_400_falls_back_to_json_object(tmp_path: Path) -> None:
    img = tmp_path / "slide.png"
    img.write_bytes(PNG_HEADER)

    seen_formats: List[Any] = []

    def fake_post(url: str, headers: Dict[str, str], json: Dict[str, Any], timeout: int) -> MagicMock:
        seen_formats.append(json.get("response_format"))
        if len(seen_formats) == 1:
            return MagicMock(status_code=400, text="response_format json_schema unsupported", headers={})
        ok = MagicMock(status_code=200, headers={})
        ok.json.return_value = {"choices": [{"message": {"content": json_lib.dumps(_sample_extraction("CRM"))}}]}
        return ok

    import json as json_lib

    client = NemotronVLClient(
        base_url="https://api.groq.com/openai/v1",
        api_key="groq-test",
        model="meta-llama/llama-4-scout-17b-16e-instruct",
        max_retries=3,
        backoff_base=0.0,
    )
    with patch("filinglens.nemotron_client.requests.post", side_effect=fake_post):
        out = client.extract_slides("CRM", [img])

    assert seen_formats[0]["type"] == "json_schema"
    assert seen_formats[1] == {"type": "json_object"}
    assert out["ticker"] == "CRM"


def test_network_timeout_retries_then_raises(tmp_path: Path) -> None:
    img = tmp_path / "slide.png"
    img.write_bytes(PNG_HEADER)

    client = NemotronVLClient(api_key="test-key", max_retries=2, backoff_base=0.0)
    with patch("filinglens.nemotron_client.requests.post", side_effect=requests.Timeout("timed out")) as mock_post:
        with patch("filinglens.nemotron_client.time.sleep"):
            with pytest.raises(VLMExtractionError, match="failed after 2 attempts"):
                client.extract_slides("NFLX", [img])

    assert mock_post.call_count == 2
