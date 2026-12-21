"""Regression tests for FilingLens v3 blind-analyst UX review fixes (P0, P1, P2)."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from fastapi.testclient import TestClient

from filinglens.app import app, xbrl_attribution
from filinglens.html_report import normalize_negative_display
from filinglens.xbrl_engine import SECEdgarXBRLEngine, normalize_numeric_value

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports"
STATIC_INDEX = ROOT / "filinglens" / "static" / "index.html"
client = TestClient(app)


# ---------------------------------------------------------------------------
# P0 — Managed-Care / Health Insurer Gross Margin Defect (UNH, ELV, PGR)
# ---------------------------------------------------------------------------

def test_detect_sector_insurance_by_sic_and_xbrl_tags() -> None:
    # SIC 6324 (Hospital & Medical Service Plans) classifies as insurance_financial
    facts_minimal = {"facts": {"us-gaap": {"CostOfGoodsAndServicesSold": {}, "Revenues": {}}}}
    assert SECEdgarXBRLEngine.detect_sector(facts_minimal, {"sic": "6324"}) == "insurance_financial"
    assert SECEdgarXBRLEngine.detect_sector(facts_minimal, {"sic": "6331"}) == "insurance_financial"

    # Even without submissions, PolicyholderBenefits + PremiumsEarnedNet without GrossProfit -> insurance_financial
    facts_tags = {
        "facts": {
            "us-gaap": {
                "PolicyholderBenefitsAndClaimsIncurredNet": {},
                "PremiumsEarnedNet": {},
                "CostOfGoodsAndServicesSold": {},
            }
        }
    }
    assert SECEdgarXBRLEngine.detect_sector(facts_tags) == "insurance_financial"

    # Standard corporate with GrossProfit remains corporate
    facts_corp = {"facts": {"us-gaap": {"GrossProfit": {}, "Revenues": {}}}}
    assert SECEdgarXBRLEngine.detect_sector(facts_corp, {"sic": "7372"}) == "corporate"


def test_unh_and_elv_no_bogus_gross_margin_live() -> None:
    eng = SECEdgarXBRLEngine()
    for ticker in ("UNH", "ELV"):
        gp = eng.resolve_metric(ticker, "gross_profit", 2025, "FY")
        gm = eng.resolve_metric(ticker, "gross_margin_pct", 2025, "FY")
        assert gp.sector == "insurance_financial"
        assert gp.status == "NOT_APPLICABLE_FOR_SECTOR"
        assert gp.value is None
        assert "medical claims" in gp.note.lower() or "policyholder" in gp.note.lower()
        assert gm.status == "NOT_APPLICABLE_FOR_SECTOR"
        assert gm.value is None

        # Live API snapshot omits gross_profit / gross_margin_pct cleanly and keeps core metrics accurate
        for mode in ("latest", "annual"):
            resp = client.get(f"/api/edgar/{ticker}?period={mode}")
            assert resp.status_code == 200
            data = resp.json()
            assert data["sector"] == "insurance_financial"
            keys = {m["metric"] for m in data["metrics"]}
            assert "gross_profit" not in keys
            assert "gross_margin_pct" not in keys
            by_key = {m["metric"]: m for m in data["metrics"]}
            assert by_key["revenue"]["value"] and by_key["revenue"]["value"] > 0
            assert by_key["operating_income"]["value"] is not None
            assert by_key["operating_margin_pct"]["value"] is not None
            assert 0 < by_key["operating_margin_pct"]["value"] < 20
            assert by_key["net_income"]["value"] is not None
            assert by_key["eps_diluted"]["value"] is not None
            assert by_key["operating_cash_flow"]["value"] is not None


# ---------------------------------------------------------------------------
# P1 — Loading Skeleton on Modal /api/decks Hydration
# ---------------------------------------------------------------------------

def test_homepage_has_loading_skeletons_for_decks_and_iframe() -> None:
    html = STATIC_INDEX.read_text(encoding="utf-8")
    assert "@keyframes shimmer" in html
    assert 'id="decks" aria-busy="true"' in html
    assert html.count('class="skel-card"') >= 8
    assert 'id="frameLoading"' in html
    assert "Loading SEC EDGAR audit report" in html


# ---------------------------------------------------------------------------
# P1 — Consistent Negative Sign Formatting
# ---------------------------------------------------------------------------

def test_normalize_negative_display_helper() -> None:
    assert normalize_negative_display("($9,065M)") == "-$9,065M"
    assert normalize_negative_display("($42.4B)") == "-$42.4B"
    assert normalize_negative_display("($2,120M)") == "-$2,120M"
    assert normalize_negative_display("$(42.4)") == "-$42.4"
    assert normalize_negative_display("(12.3%)") == "-12.3%"
    assert normalize_negative_display("$127,577M") == "$127,577M"
    assert normalize_negative_display("-$9,065.0M") == "-$9,065.0M"


def test_prebuilt_reports_use_consistent_leading_minus_signs() -> None:
    for ticker, claim_id, expected_prefix in (
        ("GOOGL", "GOOGL-Q3-11", "-$9,065M"),
        ("META", "META-Q3-09", "-$2,120M"),
        ("AMZN", "AMZN-TTM-04", "-$42.4B"),
        ("AMZN", "AMZN-TTM-05", "-$42,357M"),
    ):
        rep_csv = client.get(f"/api/reports/{ticker}/csv").text
        rows = list(csv.DictReader(io.StringIO(rep_csv)))
        row = next(r for r in rows if r["Claim ID"] == claim_id)
        assert row["Claimed"] == expected_prefix
        assert row["SEC XBRL"].startswith("-$")
        rep_html = (REPORTS / f"{ticker.lower()}_audit_report.html").read_text(encoding="utf-8")
        assert f'<td class="num">{expected_prefix}</td>' in rep_html


# ---------------------------------------------------------------------------
# P2 — CSV Raw Columns + Unit, Annual Period Dedup, Tag Wrapping, Float Precision, Labels & derived flag
# ---------------------------------------------------------------------------

def test_live_csv_raw_columns_unit_and_no_redundant_fy() -> None:
    resp = client.get("/api/edgar/GS/csv?period=annual")
    assert resp.status_code == 200
    rows = list(csv.DictReader(io.StringIO(resp.text)))
    assert "sec_xbrl_raw" in rows[0] and "prior_year_raw" in rows[0] and "Unit" in rows[0]
    assert "sec_xbrl_usd" not in rows[0] and "prior_year_usd" not in rows[0]
    for r in rows:
        assert not r["Period"].endswith(" FY"), f"Redundant FY in Period: {r['Period']}"
        assert r["Period"].startswith("FY")
    eps = next(r for r in rows if r["Metric"] == "Diluted EPS")
    assert eps["Unit"] == "USD/share"

    cost_rows = list(csv.DictReader(io.StringIO(client.get("/api/edgar/COST/csv?period=annual").text)))
    gm = next(r for r in cost_rows if r["Metric"] == "Gross Margin")
    assert gm["Unit"] == "%"


def test_amzn_float_precision_clean_in_normalize_and_csv() -> None:
    val, unit = normalize_numeric_value("$134.8B")
    assert unit == "USD"
    assert val == 134_800_000_000.0
    assert repr(val) == "134800000000.0"

    rep_csv = client.get("/api/reports/AMZN/csv").text
    rows = list(csv.DictReader(io.StringIO(rep_csv)))
    row = next(r for r in rows if r["Claim ID"] == "AMZN-TTM-01")
    assert row["claimed_raw"] == "134800000000"
    assert ".00002" not in rep_csv


def test_xbrl_tag_no_midword_wrap_css_and_tooltip() -> None:
    googl_html = (REPORTS / "googl_audit_report.html").read_text(encoding="utf-8")
    assert "word-break: break-all" not in googl_html
    assert "white-space: nowrap; overflow: hidden; text-overflow: ellipsis" in googl_html
    assert 'title="OperatingIncomeLoss"' in googl_html


def test_synthetic_calibration_label_and_derived_ytd_flag() -> None:
    html = STATIC_INDEX.read_text(encoding="utf-8")
    assert "Synthetic Calibration Test (22.20x)" in html
    assert "Synthetic Stress Test (22.20x)" not in html

    attr = xbrl_attribution({
        "metric": "operating_cash_flow",
        "status": "DERIVED_Q3_FROM_YTD",
        "formula": "9M_YTD - 6M_YTD",
        "primary_fact": {"tag": "NetCashProvidedByUsedInOperatingActivities"},
        "component_facts": [],
    })
    assert attr["derived"] is True
    assert "9M YTD - 6M YTD" in attr["xbrl_tag_display"]
