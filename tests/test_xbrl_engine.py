"""Comprehensive tests for SECEdgarXBRLEngine across NVDA, AAPL, MSFT, TSLA, and JPM."""

from __future__ import annotations

import pytest

from filinglens.xbrl_engine import SECEdgarXBRLEngine, normalize_numeric_value


@pytest.fixture(scope="module")
def engine() -> SECEdgarXBRLEngine:
    return SECEdgarXBRLEngine()


def test_scale_normalization() -> None:
    assert normalize_numeric_value("$215.94B") == (215_940_000_000.0, "USD")
    assert normalize_numeric_value("$215,938M") == (215_938_000_000.0, "USD")
    assert normalize_numeric_value("215938000000") == (215_938_000_000.0, "USD")
    assert normalize_numeric_value("71.1%") == (71.1, "pct")
    assert normalize_numeric_value("($1,250M)") == (-1_250_000_000.0, "USD")
    assert normalize_numeric_value("$4.63", unit_hint="USD/shares") == (4.63, "USD/shares")


@pytest.mark.parametrize(
    "ticker,fy",
    [
        ("NVDA", 2026),
        ("AAPL", 2025),
        ("MSFT", 2025),
        ("TSLA", 2025),
        ("JPM", 2025),
    ],
)
def test_five_filers_annual_and_quarterly_and_derived_q4(
    engine: SECEdgarXBRLEngine, ticker: str, fy: int
) -> None:
    # Dynamic ticker-to-CIK resolution
    info = engine.resolve_ticker(ticker)
    assert len(info["cik10"]) == 10 and info["cik10"].isdigit()

    # Annual 10-K revenue
    fy_res = engine.resolve_metric(ticker, "revenue", fy, "FY")
    assert fy_res.status == "OK"
    assert fy_res.value is not None and fy_res.value > 1e10
    assert fy_res.primary_fact is not None
    assert fy_res.primary_fact.sec_url.startswith("https://www.sec.gov/Archives/edgar/data/")

    # Quarterly 10-Q Q3 revenue
    q3_res = engine.resolve_metric(ticker, "revenue", fy, "Q3")
    assert q3_res.status == "OK"
    assert q3_res.value is not None and 0 < q3_res.value < fy_res.value

    # Standalone Q4 (either direct or DERIVED_Q4 via FY - 9M_YTD with dual provenance)
    q4_res = engine.resolve_metric(ticker, "revenue", fy, "Q4")
    assert q4_res.status in {"OK", "DERIVED_Q4"}
    assert q4_res.value is not None and 0 < q4_res.value < fy_res.value
    if q4_res.status == "DERIVED_Q4":
        assert q4_res.formula == "FY - 9M_YTD"
        assert len(q4_res.component_facts) == 2


def test_restatement_safe_latest_filed_selection(engine: SECEdgarXBRLEngine) -> None:
    # NVDA FY2025 revenue appears in both FY25 10-K (filed 2025) and comparative FY26 10-K (filed 2026).
    # Restatement-safe engine must pick the later-filed 2026 comparative row rather than filtering fy==2025.
    res = engine.resolve_metric("NVDA", "revenue", 2025, "FY")
    assert res.status == "OK"
    assert res.primary_fact is not None
    assert res.primary_fact.filed >= "2026-01-01"


def test_derived_ratio_accn_start_end_integrity(engine: SECEdgarXBRLEngine) -> None:
    res = engine.resolve_metric("NVDA", "gross_margin_pct", 2026, "FY")
    assert res.status == "OK"
    assert res.value is not None and 70.0 < res.value < 72.0
    assert len(res.component_facts) == 2
    num, den = res.component_facts
    assert num.accn == den.accn
    assert num.start == den.start
    assert num.end == den.end


def test_bank_sector_jpm_support_and_non_applicable_guard(engine: SECEdgarXBRLEngine) -> None:
    nii = engine.resolve_metric("JPM", "net_interest_income", 2025, "Q4")
    assert nii.sector == "bank_financial"
    assert nii.status in {"OK", "DERIVED_Q4"}
    assert nii.value == pytest.approx(24_995_000_000.0, rel=1e-4)

    ni = engine.resolve_metric("JPM", "net_income", 2025, "Q4")
    assert ni.value == pytest.approx(13_025_000_000.0, rel=1e-4)

    gm = engine.resolve_metric("JPM", "gross_margin_pct", 2025, "FY")
    assert gm.status == "NOT_APPLICABLE_FOR_SECTOR"
    assert gm.value is None
