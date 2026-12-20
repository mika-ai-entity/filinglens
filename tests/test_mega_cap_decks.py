"""Benchmark additions: Apple FY2026 Q4 release, Microsoft FY27 Q1 slides, Amazon Q3 2026 slides.

Runs offline from bundled samples/ documents, slide renders and SEC EDGAR XBRL snapshots.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from filinglens.benchmark_mega_caps import run_aapl_audit, run_amzn_audit, run_msft_audit
from filinglens.paths import data_path
from filinglens.scorecard import build_scorecard
from filinglens.xbrl_engine import SECEdgarXBRLEngine

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def engine() -> SECEdgarXBRLEngine:
    return SECEdgarXBRLEngine()


def _report(key: str) -> dict:
    return json.loads((ROOT / "reports" / f"{key}_audit_report.json").read_text(encoding="utf-8"))


def _digest_ok(rep: dict) -> bool:
    body = {k: v for k, v in rep.items() if k != "evidence_sha256"}
    # The source block is attached after hashing, as in the existing curated reports.
    body["document"] = {k: v for k, v in body["document"].items() if k != "source"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest() == rep["evidence_sha256"]


def test_aapl_release_claims_verified(engine: SECEdgarXBRLEngine) -> None:
    rep = run_aapl_audit(engine)
    s = rep["summary"]
    assert s["total_claims"] == 17 and s["verified_gaap"] == 17 and s["discrepancies"] == 0
    by_id = {c["claim_id"]: c for c in rep["claims"]}
    assert by_id["AAPL-Q4-02"]["xbrl_value"] == 114_477_000_000
    assert by_id["AAPL-Q4-02"]["xbrl_status"] == "DERIVED_Q4"
    assert by_id["AAPL-FY-02"]["xbrl_value"] == 478_834_000_000
    assert by_id["AAPL-Q4-07"]["xbrl_value"] == 30_711_000_000
    assert by_id["AAPL-Q4-08"]["xbrl_value"] == 2.10
    assert by_id["AAPL-FY-07"]["xbrl_value"] == 86_390_000_000
    assert by_id["AAPL-FY-08"]["xbrl_value"] == 15_721_000_000
    assert rep["document"]["source"]["accession"] == "0000320193-26-000024"
    assert _digest_ok(rep)


def test_msft_slides_claims_and_honest_charts(engine: SECEdgarXBRLEngine) -> None:
    rep = run_msft_audit(engine)
    s = rep["summary"]
    assert s["total_claims"] == 16 and s["verified_gaap"] == 13
    assert s["verified_non_gaap_reconciled"] == 3 and s["discrepancies"] == 0
    by_id = {c["claim_id"]: c for c in rep["claims"]}
    assert by_id["MSFT-Q1-02"]["xbrl_value"] == 92_279_000_000
    assert by_id["MSFT-Q1-06"]["xbrl_value"] == 45_915_000_000
    assert by_id["MSFT-Q1-10"]["xbrl_value"] == 4.92
    assert by_id["MSFT-Q1-16"]["verdict"] == "VERIFIED_NON_GAAP_RECONCILED"
    assert by_id["MSFT-Q1-15"]["verdict"] == "VERIFIED_NON_GAAP_RECONCILED"
    charts = rep["chart_audits"]
    assert len(charts) == 2 and all(c["status"] == "HONEST_SCALE" for c in charts)
    assert all(len(c["bars"]) == 5 for c in charts)


def test_amzn_slides_ttm_fcf_bridge_and_charts(engine: SECEdgarXBRLEngine) -> None:
    rep = run_amzn_audit(engine)
    s = rep["summary"]
    assert s["total_claims"] == 17 and s["verified_gaap"] == 15
    assert s["verified_non_gaap_reconciled"] == 2 and s["discrepancies"] == 0
    by_id = {c["claim_id"]: c for c in rep["claims"]}
    assert by_id["AMZN-Q3-02"]["xbrl_value"] == 201_944_000_000
    assert by_id["AMZN-TTM-02"]["xbrl_value"] == 168_300_000_000
    assert by_id["AMZN-TTM-03"]["xbrl_value"] == 215_192_000_000
    assert by_id["AMZN-TTM-05"]["xbrl_value"] == -46_892_000_000
    assert by_id["AMZN-TTM-05"]["verdict"] == "VERIFIED_NON_GAAP_RECONCILED"
    charts = rep["chart_audits"]
    assert len(charts) == 4 and all(c["status"] == "HONEST_SCALE" for c in charts)
    assert all(0.95 <= c["lie_factor"] <= 1.05 for c in charts)


def test_ttm_period_and_dividends_metric(engine: SECEdgarXBRLEngine) -> None:
    r = engine.resolve_metric("AMZN", "operating_cash_flow", 2026, "TTM_Q3")
    assert r.value == 168_300_000_000 and r.primary_fact is not None
    assert r.primary_fact.start == "2025-10-01" and r.primary_fact.end == "2026-09-30"
    assert engine.resolve_metric("AAPL", "dividends_paid", 2026, "FY").value == 15_721_000_000
    assert engine.resolve_metric("MSFT", "dividends_paid", 2027, "Q1").value == 6_757_000_000


def test_new_issuer_snapshot_bundled() -> None:
    assert data_path("pdfs/amzn_q3_2026_webslides.pdf").exists()
    assert data_path("pdfs/msft_fy27_q1_slides.pdf").exists()
    assert (ROOT / "samples/sec_cache/CIK0001018724_companyfacts.json.gz").exists()


def test_benchmark_scorecard_eight_filers(engine: SECEdgarXBRLEngine) -> None:
    card = build_scorecard()
    assert [d["ticker"] for d in card["decks"]] == ["NVDA", "JPM", "TSLA", "META", "GOOGL", "AAPL", "MSFT", "AMZN"]
    t = card["totals"]
    assert t["decks"] == 8
    assert t["claims"] == 114
    assert t["gaap_verified"] == 97
    assert t["non_gaap_reconciled"] == 16
    assert t["discrepancies"] == 0
    assert t["real_charts_audited"] == 16
    assert t["real_charts_honest"] == 12
    assert t["real_charts_mild_distortion"] == 1
    assert t["real_charts_truncated_axis"] == 3
