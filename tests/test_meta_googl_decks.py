"""Real decks 4 & 5: Meta Q3 2026 Earnings Presentation and Alphabet Q3 2026 Earnings Slides.

Runs fully offline from the bundled samples/ PDFs, slide renders and SEC EDGAR XBRL snapshots.
"""

from __future__ import annotations

import gzip
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from filinglens.paths import data_path
from filinglens.cli import run_googl_audit, run_meta_audit, run_stress_audit
from filinglens.scorecard import build_scorecard
from filinglens.xbrl_engine import SECEdgarXBRLEngine

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def engine() -> SECEdgarXBRLEngine:
    return SECEdgarXBRLEngine()


def _pages(pdf: Path) -> int:
    out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    return int(next(ln for ln in out.splitlines() if ln.startswith("Pages:")).split()[1])


# ---------------------------------------------------------------- Meta

def test_meta_pdf_and_sec_snapshot_bundled() -> None:
    pdf = data_path("pdfs/meta_q3_2026_slides.pdf")
    assert pdf.read_bytes().startswith(b"%PDF")
    assert _pages(pdf) == 18
    snap = ROOT / "samples/sec_cache/CIK0001326801_companyfacts.json.gz"
    assert json.load(gzip.open(snap, "rt"))["cik"] == 1326801
    for pg in ("04", "07", "08", "09", "15"):
        assert (ROOT / f"samples/slides/meta_q3_2026-{pg}.png").exists()


def test_meta_q4_and_ytd_derivations(engine: SECEdgarXBRLEngine) -> None:
    assert engine.resolve_ticker("META")["cik10"] == "0001326801"
    q4_rev = engine.resolve_metric("META", "revenue", 2025, "Q4")
    assert q4_rev.status == "DERIVED_Q4" and q4_rev.value == 59_893_000_000
    q4_ni = engine.resolve_metric("META", "net_income", 2025, "Q4")
    assert q4_ni.status == "DERIVED_Q4" and q4_ni.value == 22_768_000_000
    ocf = engine.resolve_metric("META", "operating_cash_flow", 2026, "Q3")
    ppe = engine.resolve_metric("META", "capex", 2026, "Q3")
    assert ocf.status == "DERIVED_Q3_FROM_YTD" and ocf.value == 32_785_000_000
    assert ppe.status == "DERIVED_Q3_FROM_YTD" and ppe.value == 33_942_000_000


def test_meta_finance_lease_principal_from_sec_xbrl(engine: SECEdgarXBRLEngine) -> None:
    """Meta FCF also deducts finance lease principal: 9M YTD 2,769 - 6M YTD 1,805 = 964 (Q3'26)."""
    facts = engine.get_companyfacts("META")["facts"]["us-gaap"]["FinanceLeasePrincipalPayments"]["units"]["USD"]
    ytd9 = max((r for r in facts if r.get("start") == "2026-01-01" and r["end"] == "2026-09-30"), key=lambda r: r["filed"])
    ytd6 = max((r for r in facts if r.get("start") == "2026-01-01" and r["end"] == "2026-06-30"), key=lambda r: r["filed"])
    assert ytd9["val"] - ytd6["val"] == 964_000_000
    # Slide 9 "Capital expenditures" Q3'26 34,906 = PP&E purchases 33,942 + finance lease principal 964
    assert 33_942 + 964 == 34_906


def test_meta_audit_report(engine: SECEdgarXBRLEngine) -> None:
    report = run_meta_audit(engine)
    s = report["summary"]
    assert s["total_claims"] == 17
    assert s["verified_gaap"] == 15
    assert s["verified_non_gaap_reconciled"] == 2
    assert s["discrepancies"] == 0
    verdicts = {c["claim_id"]: c for c in report["claims"]}
    assert verdicts["META-Q3-01"]["xbrl_value"] == 64_601_000_000
    assert verdicts["META-Q3-05"]["xbrl_value"] == 9_860_000_000
    assert verdicts["META-Q3-06"]["xbrl_value"] == 3.83
    assert verdicts["META-Q4-01"]["verdict"] == "VERIFIED_GAAP"
    fcf = verdicts["META-Q3-09"]
    assert fcf["verdict"] == "VERIFIED_NON_GAAP_RECONCILED"
    assert fcf["claimed_value"] == -2_120_000_000
    assert fcf["reg_g_adjustments"][0]["amount"] == -33_942_000_000
    assert fcf["reg_g_adjustments"][1]["amount"] == -964_000_000
    charts = report["chart_audits"]
    assert len(charts) == 3 and all(c["status"] == "HONEST_SCALE" for c in charts)
    assert [len(c["bars"]) for c in charts] == [9, 9, 4]
    disk = json.loads((ROOT / "reports/meta_audit_report.json").read_text())
    assert disk["evidence_sha256"] == report["evidence_sha256"]
    html = (ROOT / "reports/meta_audit_report.html").read_text()
    assert disk["document"]["source"]["investor_relations"] == "https://investor.atmeta.com/financials/" and "Lie Factor" in html and html.count("data:image") >= 5


# ---------------------------------------------------------------- Alphabet

def test_googl_pdf_and_sec_snapshot_bundled() -> None:
    pdf = data_path("pdfs/goog_q3_2026_slides.pdf")
    assert pdf.read_bytes().startswith(b"%PDF")
    assert _pages(pdf) == 13
    snap = ROOT / "samples/sec_cache/CIK0001652044_companyfacts.json.gz"
    assert json.load(gzip.open(snap, "rt"))["cik"] == 1652044
    for pg in ("05", "06", "09", "11", "13"):
        assert (ROOT / f"samples/slides/goog_q3_2026-{pg}.png").exists()


def test_googl_capex_derivations(engine: SECEdgarXBRLEngine) -> None:
    assert engine.resolve_ticker("GOOGL")["cik10"] == "0001652044"
    assert engine.resolve_ticker("GOOG")["cik10"] == "0001652044"
    q3 = engine.resolve_metric("GOOGL", "capex", 2026, "Q3")
    q2 = engine.resolve_metric("GOOGL", "capex", 2026, "Q2")
    q4 = engine.resolve_metric("GOOGL", "capex", 2025, "Q4")
    assert (q3.status, q3.value) == ("DERIVED_Q3_FROM_YTD", 51_355_000_000)
    assert (q2.status, q2.value) == ("DERIVED_Q2_FROM_YTD", 44_924_000_000)
    assert (q4.status, q4.value) == ("DERIVED_Q4", 27_851_000_000)
    fcf = engine.resolve_metric("GOOGL", "free_cash_flow", 2026, "Q3")
    assert fcf.value == -9_065_000_000


def test_googl_audit_report_and_real_truncated_axes(engine: SECEdgarXBRLEngine) -> None:
    report = run_googl_audit(engine)
    s = report["summary"]
    assert s["total_claims"] == 15
    assert s["verified_gaap"] == 13
    assert s["verified_non_gaap_reconciled"] == 2
    assert s["discrepancies"] == 0
    verdicts = {c["claim_id"]: c for c in report["claims"]}
    assert verdicts["GOOGL-Q3-01"]["xbrl_value"] == 127_577_000_000
    assert verdicts["GOOGL-Q3-03"]["xbrl_value"] == 40_576_000_000
    assert verdicts["GOOGL-Q3-07"]["xbrl_value"] == 2.12
    assert verdicts["GOOGL-Q3-11"]["verdict"] == "VERIFIED_NON_GAAP_RECONCILED"
    assert verdicts["GOOGL-Q3-11"]["claimed_value"] == -9_065_000_000
    charts = report["chart_audits"]
    statuses = [c["status"] for c in charts]
    assert statuses == [
        "MILD_VISUAL_DISTORTION",       # Slide 6 revenues, axis starts at $70,000
        "HONEST_SCALE",                 # Slide 6 operating income, axis starts at $0
        "TRUNCATED_AXIS_DISTORTION",    # Slide 9 Google Cloud revenues, axis starts at $15,000
        "TRUNCATED_AXIS_DISTORTION",    # Slide 9 Google Cloud operating income, axis starts at $2,500
        "TRUNCATED_AXIS_DISTORTION",    # Slide 11 capex, no axis labels, implied baseline ~ $21B
    ]
    assert 1.25 <= charts[0]["lie_factor"] <= 1.40
    assert charts[2]["lie_factor"] >= 8.0
    assert charts[4]["lie_factor"] >= 7.0
    assert s["chart_alerts"] == 3
    html = (ROOT / "reports/googl_audit_report.html").read_text()
    assert json.loads((ROOT / "reports/googl_audit_report.json").read_text())["document"]["source"]["investor_relations"] == "https://abc.xyz/investor/" and "TRUNCATED" in html and html.count("data:image") >= 7


# ---------------------------------------------------------------- Stress test + scorecard

def test_stress_report_lie_factor() -> None:
    rep = run_stress_audit()
    assert rep["chart_audits"][0]["status"] == "TRUNCATED_AXIS_DISTORTION"
    assert 22.0 <= rep["chart_audits"][0]["lie_factor"] <= 22.4
    assert (ROOT / "reports/stress_audit_report.html").exists()


def test_benchmark_scorecard_five_decks(engine: SECEdgarXBRLEngine) -> None:
    card = build_scorecard()
    assert [d["ticker"] for d in card["decks"]] == ["NVDA", "JPM", "TSLA", "META", "GOOGL", "AAPL", "MSFT", "AMZN"]
    t = card["totals"]
    assert t["decks"] == 8
    assert t["claims"] == 113
    assert t["gaap_verified"] == 97
    assert t["non_gaap_reconciled"] == 16
    assert t["discrepancies"] == 0
    assert t["real_charts_audited"] == 16
    assert t["real_charts_truncated_axis"] == 3
    assert card["stress_test"]["lie_factor"] == pytest.approx(22.1958, abs=1e-3)


def test_offline_fresh_cache_seeds_new_issuers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A fresh clone (empty cache dir) must resolve META/GOOGL from bundled snapshots without network."""
    monkeypatch.setenv("FILINGLENS_CACHE_DIR", str(tmp_path / "fresh"))
    eng = SECEdgarXBRLEngine()
    assert (tmp_path / "fresh" / "CIK0001326801_companyfacts.json.gz").exists()
    assert eng.resolve_metric("META", "revenue", 2026, "Q3").value == 64_601_000_000
    assert eng.resolve_metric("GOOGL", "revenue", 2026, "Q3").value == 127_577_000_000


def test_older_local_cache_gets_missing_snapshots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An older cache/ that already has company_tickers.json still receives newly bundled snapshots."""
    cache = tmp_path / "old"
    cache.mkdir()
    shutil.copy2(ROOT / "samples/sec_cache/company_tickers.json", cache / "company_tickers.json")
    monkeypatch.setenv("FILINGLENS_CACHE_DIR", str(cache))
    eng = SECEdgarXBRLEngine()
    assert eng.resolve_metric("GOOGL", "operating_income", 2026, "Q3").value == 40_576_000_000
