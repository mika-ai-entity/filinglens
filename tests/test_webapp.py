"""FastAPI dashboard and API tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from filinglens.paths import data_path
from filinglens.app import app

ROOT = Path(__file__).resolve().parent.parent
client = TestClient(app)


def test_health() -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    h = r.json()
    assert h["status"] == "ok"
    assert h["sec_edgar_engine"]["available"] is True
    assert h["cv_geometry_engine"]["available"] is True
    assert "active" in h["nemotron_vl"]
    assert h["preloaded_decks"] == ["NVDA", "JPM", "TSLA", "META", "GOOGL", "AAPL", "MSFT", "AMZN", "STRESS"]


def test_index_dashboard() -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert "FilingLens" in r.text
    assert "Run Live SEC Lookup" in r.text and "Upload & Audit PDF Deck" in r.text
    assert "/api/audit" in r.text


def test_decks_list() -> None:
    r = client.get("/api/decks")
    assert r.status_code == 200
    assert [d["key"] for d in r.json()["decks"]] == ["NVDA", "JPM", "TSLA", "META", "GOOGL", "AAPL", "MSFT", "AMZN", "STRESS"]


@pytest.mark.parametrize("ticker", ["NVDA", "JPM", "TSLA", "tsla", "META", "GOOGL", "STRESS"])
def test_reports_json(ticker: str) -> None:
    r = client.get(f"/api/reports/{ticker}")
    assert r.status_code == 200
    body = r.json()
    assert len(body["evidence_sha256"]) == 64
    assert body["entity"]["ticker"] == ticker.upper()


def test_report_unknown_ticker_404() -> None:
    assert client.get("/api/reports/ZZZZQ").status_code == 404


@pytest.mark.parametrize("ticker", ["NVDA", "JPM", "TSLA", "META", "GOOGL", "AAPL", "MSFT", "AMZN", "STRESS"])
def test_deck_html(ticker: str) -> None:
    r = client.get(f"/decks/{ticker}")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]


def test_audit_preloaded_ticker_without_file() -> None:
    r = client.post("/api/audit", data={"ticker": "NVDA", "mode": "deterministic"})
    assert r.status_code == 200
    assert r.json()["kind"] == "preloaded"


def test_audit_upload_known_deck_matches_sha() -> None:
    pdf = data_path("pdfs/tsla_q3_2026_update.pdf")
    with pdf.open("rb") as fh:
        r = client.post(
            "/api/audit",
            data={"ticker": "TSLA", "mode": "deterministic"},
            files={"file": ("tsla.pdf", fh, "application/pdf")},
        )
    assert r.status_code == 200
    assert r.json()["kind"] == "preloaded"
    assert r.json()["html_url"] == "/decks/TSLA"


def test_audit_upload_text_deck_live() -> None:
    pdf = data_path("pdfs/jpm_3q26_presentation.pdf")
    with pdf.open("rb") as fh:
        r = client.post(
            "/api/audit",
            data={"ticker": "JPM", "mode": "nemotron"},
            files={"file": ("jpm3q26.pdf", fh, "application/pdf")},
        )
    assert r.status_code == 200
    body = r.json()
    assert body["kind"] == "upload"
    s = body["report"]["summary"]
    assert s["total_claims"] >= 8
    assert s["verified_gaap"] >= 8
    assert s["discrepancies"] == 0
    assert len(body["report"]["evidence_sha256"]) == 64
    html = client.get(body["html_url"])
    assert html.status_code == 200
    assert "data:image/png;base64" in html.text
    latest = client.get("/api/reports/JPM")
    assert latest.status_code == 200


def test_audit_rejects_non_pdf_and_unknown_ticker() -> None:
    r = client.post("/api/audit", data={"ticker": "AAPL"}, files={"file": ("x.pdf", b"hello", "application/pdf")})
    assert r.status_code == 400
    r = client.post("/api/audit", data={"ticker": "ZZZZQ"})
    assert r.status_code == 404
    r = client.post("/api/audit", data={"ticker": "ORCL"})
    assert r.status_code == 200
    assert r.json()["kind"] == "live_edgar"


def test_scorecard_endpoints() -> None:
    r = client.get("/api/scorecard")
    assert r.status_code == 200
    card = r.json()
    assert [d["ticker"] for d in card["decks"]] == ["NVDA", "JPM", "TSLA", "META", "GOOGL", "AAPL", "MSFT", "AMZN"]
    assert card["totals"]["discrepancies"] == 0
    h = client.get("/scorecard")
    assert h.status_code == 200
    assert "Benchmark Scorecard" in h.text and "GOOGL" in h.text and "META" in h.text


def test_dashboard_links_scorecard_and_stress() -> None:
    r = client.get("/")
    assert "/scorecard" in r.text
    assert "STRESS" in r.text


def test_audit_preloaded_new_decks() -> None:
    for t in ("META", "GOOGL"):
        r = client.post("/api/audit", data={"ticker": t, "mode": "deterministic"})
        assert r.status_code == 200
        assert r.json()["kind"] == "preloaded"
        assert r.json()["report"]["entity"]["ticker"] == t


def test_audit_upload_new_known_deck_matches_sha() -> None:
    pdf = data_path("pdfs/meta_q3_2026_slides.pdf")
    with pdf.open("rb") as fh:
        r = client.post(
            "/api/audit",
            data={"ticker": "META", "mode": "deterministic"},
            files={"file": ("meta.pdf", fh, "application/pdf")},
        )
    assert r.status_code == 200
    assert r.json()["kind"] == "preloaded"
    assert r.json()["html_url"] == "/decks/META"


@pytest.mark.parametrize("ticker", ["NFLX", "AMD"])
def test_live_any_ticker_edgar_snapshot(ticker: str) -> None:
    r = client.get(f"/api/edgar/{ticker}")
    assert r.status_code == 200
    j = r.json()
    assert j["kind"] == "live_edgar"
    assert j["ticker"] == ticker
    by = {m["metric"]: m for m in j["metrics"]}
    for key in ("revenue", "net_income", "eps_diluted", "operating_cash_flow"):
        assert by[key]["value"] is not None, f"{ticker} {key}: {by[key]}"
        assert by[key]["sec_url"], f"{ticker} {key} missing SEC provenance"
    assert j["resolved_metrics"] >= 5


def test_live_edgar_unknown_ticker_404() -> None:
    assert client.get("/api/edgar/ZZZZQ").status_code == 404
