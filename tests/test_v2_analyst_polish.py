"""Regression tests for FilingLens v2 blind buy-side analyst review P0/P1/P2 polish."""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from filinglens.app import app
from filinglens.html_report import build_key_findings

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports"
SITE = ROOT / "site"
client = TestClient(app)


def _snap(ticker: str, period: str = "latest") -> dict:
    r = client.get(f"/api/edgar/{ticker}", params={"period": period})
    assert r.status_code == 200, r.text
    return r.json()


def _row(snap: dict, metric: str) -> dict:
    return next(m for m in snap["metrics"] if m["metric"] == metric)


# ---------------- P0: derived XBRL tag attribution ----------------

def test_cost_derived_gross_profit_and_margin_show_formula_with_both_tags() -> None:
    for period in ("latest", "annual"):
        snap = _snap("COST", period)
        gp = _row(snap, "gross_profit")
        gm = _row(snap, "gross_margin_pct")
        for row in (gp, gm):
            assert row["derived"] is True
            disp = row["xbrl_tag_display"]
            assert disp.startswith("Derived:"), disp
            assert "RevenueFromContractWithCustomerExcludingAssessedTax" in disp
            assert "CostOfGoodsAndServicesSold" in disp
            # Never a bare single numerator tag on a derived row
            assert disp != row["xbrl_tag"]
            assert "membership" in row.get("analyst_note", "").lower()
        assert gm["xbrl_tag_display"].startswith("Derived: (")


def test_crm_gross_margin_shows_gross_profit_over_revenue() -> None:
    gm = _row(_snap("CRM"), "gross_margin_pct")
    assert gm["derived"] is True
    assert gm["xbrl_tag_display"] == "Derived: GrossProfit / RevenueFromContractWithCustomerExcludingAssessedTax"
    om = _row(_snap("CRM"), "operating_margin_pct")
    assert om["xbrl_tag_display"].startswith("Derived: OperatingIncomeLoss / ")


def test_reported_gross_profit_keeps_its_own_tag() -> None:
    gp = _row(_snap("CRM"), "gross_profit")
    assert gp["derived"] is False
    assert gp["xbrl_tag_display"] == "GrossProfit"


# ---------------- P0: CapEx, FCF, prior-year YoY ----------------

def test_corporate_live_snapshot_has_capex_fcf_and_yoy() -> None:
    for ticker in ("COST", "CRM", "NFLX", "AMD", "NVDA"):
        snap = _snap(ticker)
        keys = [m["metric"] for m in snap["metrics"]]
        for k in ("capex", "free_cash_flow", "operating_margin_pct"):
            assert k in keys, f"{ticker} missing {k}"
        ocf = _row(snap, "operating_cash_flow")["value"]
        capex = _row(snap, "capex")["value"]
        fcf = _row(snap, "free_cash_flow")
        assert capex is not None and capex > 0, ticker
        assert abs(fcf["value"] - (ocf - capex)) < 1.0, ticker
        assert fcf["xbrl_tag_display"].startswith("Derived (Non-GAAP): NetCashProvidedByUsedInOperatingActivities \u2212 Payments")
        rev = _row(snap, "revenue")
        assert rev["prior_year"]["fiscal_year"] == snap["fiscal_year"] - 1
        assert rev["prior_year"]["fiscal_period"] == snap["fiscal_period"]
        assert rev["prior_year"]["value"] is not None, ticker
        expected = (rev["value"] - rev["prior_year"]["value"]) / rev["prior_year"]["value"] * 100
        assert abs(rev["yoy_pct"] - expected) < 0.01, ticker


def test_amd_q3_capex_is_derived_from_ytd() -> None:
    snap = _snap("AMD")
    if snap["fiscal_period"] == "Q3":
        assert _row(snap, "capex")["status"] == "DERIVED_Q3_FROM_YTD"


def test_bank_snapshot_has_prior_year_yoy_without_corporate_rows() -> None:
    snap = _snap("GS")
    assert snap["sector"] == "bank_financial"
    keys = [m["metric"] for m in snap["metrics"]]
    assert "capex" not in keys and "free_cash_flow" not in keys
    nii = _row(snap, "net_interest_income")
    assert nii["prior_year"]["value"] is not None
    assert nii["yoy_pct"] is not None


def test_dashboard_renders_prior_year_columns_and_derived_tags() -> None:
    html = client.get("/").text
    assert "Prior Year (" in html
    assert "xbrl_tag_display" in html
    assert "scrollIntoView" in html
    assert "modeWrap" in html
    assert "(Unavailable)" not in html
    assert 'id="openCsv"' not in html


# ---------------- P1: de-jargon + single Export CSV ----------------

JARGON = ["CV Annotated", "CV Lie Factor", "CV Truncated", "Gold Standard", "VLM prompting", "Deterministic CV", "(Unavailable)"]


def _analyst_facing_files():
    files = list(REPORTS.glob("*_audit_report.html")) + list(REPORTS.glob("*_audit_report.json"))
    files += [REPORTS / "benchmark_scorecard.html", ROOT / "filinglens" / "static" / "index.html"]
    if SITE.exists():
        files += list(SITE.glob("*.html")) + list((SITE / "reports").glob("*.html")) + list((SITE / "reports").glob("*.json"))
    return files


def test_zero_ml_jargon_in_analyst_facing_outputs() -> None:
    for f in _analyst_facing_files():
        text = f.read_text(encoding="utf-8")
        text = re.sub(r"data:image/[^;]+;base64,[A-Za-z0-9+/=]+", "", text)
        for bad in JARGON:
            assert bad not in text, f"{bad!r} found in {f.relative_to(ROOT)}"
        assert "CV geometry" not in text, f"CV geometry in {f.relative_to(ROOT)}"


def test_single_export_csv_button_per_report() -> None:
    for f in list(REPORTS.glob("*_audit_report.html")):
        assert f.read_text(encoding="utf-8").count(">Export CSV<") == 1, f.name
    dash = (ROOT / "filinglens" / "static" / "index.html").read_text(encoding="utf-8")
    assert dash.count("Export CSV") == 2  # one in live ticker lookup, one in uploaded PDF report (mutually exclusive)


def test_lightbox_image_has_no_placeholder_src() -> None:
    for f in REPORTS.glob("*_audit_report.html"):
        assert '<img id="lightboxImg" src=""' not in f.read_text(encoding="utf-8"), f.name


# ---------------- P2: accounting & presentation precision ----------------

def test_jpm_key_findings_counts_gaap_q4_derivations_correctly() -> None:
    rep = json.loads((REPORTS / "jpm_audit_report.json").read_text(encoding="utf-8"))
    text = " ".join(b["text"] for b in build_key_findings(rep))
    assert "includes 3 standalone Q4 (FY\u22129M) GAAP derivations + 1 full-year FY25 GAAP + 1 Q4 Non-GAAP" in text
    assert "includes 4 standalone" not in text


def test_negative_currency_sign_precedes_dollar_sign() -> None:
    for f in list(REPORTS.glob("*_audit_report.*")):
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"\$\s*[-−]\d", text), f.name
    googl = (REPORTS / "googl_audit_report.html").read_text(encoding="utf-8")
    assert "= -$9,065.0M" in googl
    assert "(Capex) $51,355.0M" in googl
    meta = (REPORTS / "meta_audit_report.html").read_text(encoding="utf-8")
    assert "= -$2,120.0M" in meta


def test_nvda_single_chart_grammar() -> None:
    html = (REPORTS / "nvda_audit_report.html").read_text(encoding="utf-8")
    assert "All 1 audited bar chart" not in html
    assert "The 1 audited bar chart passed Honest Scale verification" in html


def test_csv_exports_include_raw_numeric_usd_columns() -> None:
    rep_csv = client.get("/api/reports/GOOGL/csv").text
    rows = list(csv.DictReader(io.StringIO(rep_csv)))
    assert "claimed_raw" in rows[0] and "sec_xbrl_raw" in rows[0] and "Unit" in rows[0]
    fcf = next(r for r in rows if r["Claimed"].startswith("-$9,065"))
    assert fcf["claimed_raw"] == "-9065000000"
    assert fcf["sec_xbrl_raw"] == "-9065000000"
    assert fcf["Unit"] == "USD"
    for r in rows:
        if r["sec_xbrl_raw"]:
            float(r["sec_xbrl_raw"])

    live_csv = client.get("/api/edgar/COST/csv").text
    lrows = list(csv.DictReader(io.StringIO(live_csv)))
    assert "sec_xbrl_raw" in lrows[0] and "prior_year_raw" in lrows[0] and "Unit" in lrows[0]
    gp = next(r for r in lrows if r["Metric"] == "Gross Profit")
    assert gp["XBRL Tag"].startswith("Derived: RevenueFromContractWithCustomerExcludingAssessedTax \u2212 CostOfGoodsAndServicesSold")
    assert float(gp["sec_xbrl_raw"]) > 0
    assert gp["Unit"] == "USD"
    assert any(r["Metric"] == "Free Cash Flow" for r in lrows)
    assert any(r["Metric"] == "Capital Expenditures" for r in lrows)
