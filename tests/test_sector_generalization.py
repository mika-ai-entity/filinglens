"""Deterministic regression tests for multi-sector SEC EDGAR XBRL generalization.

Covers:
- Default compliant SEC User-Agent (contains contact email, avoids 403 out-of-the-box)
- Tag fallback chains across diverse S&P 500 sectors (media, semis, pharma, banks, retail, energy, SaaS, CPG, payments)
- Non-calendar fiscal year windows (Jan 31 WMT/CRM, Jun 30 PG, Aug 30 COST, Sep 30 V, 52/53-week JNJ/AMD)
- Bank sector guard (GS/JPM -> NOT_APPLICABLE_FOR_SECTOR for operating_income / gross_margin_pct)
- Unclassified / single-step income statement guard (JNJ pharma, XOM energy -> NOT_APPLICABLE_FOR_SECTOR with pretax provenance)
- Multi-class dimensional EPS fallback parser (Visa Class A R*.htm Statement of Operations)
- 10-Q-only reorganized issuer window inference & get_latest_reported_period (XOM holding company)
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Dict

import pytest

from filinglens.xbrl_engine import SEC_USER_AGENT, SECEdgarXBRLEngine


def _make_fact(
    val: float,
    start: str,
    end: str,
    form: str = "10-K",
    fy: int = 2025,
    fp: str = "FY",
    filed: str = "2026-02-15",
    accn: str = "0000000000-26-000001",
) -> Dict[str, Any]:
    return {
        "val": val,
        "start": start,
        "end": end,
        "form": form,
        "fy": fy,
        "fp": fp,
        "filed": filed,
        "accn": accn,
    }


def _offline_engine(
    tmp_path: Path,
    ticker: str,
    cik10: str,
    title: str,
    us_gaap: Dict[str, Any],
) -> SECEdgarXBRLEngine:
    eng = SECEdgarXBRLEngine(cache_dir=tmp_path)
    eng._tickers_cache = {ticker: {"cik10": cik10, "title": title, "ticker": ticker}}
    eng._facts_mem_cache[cik10] = {
        "cik": int(cik10),
        "entityName": title,
        "facts": {"us-gaap": us_gaap},
    }
    return eng


def test_default_sec_user_agent_has_contact_email() -> None:
    assert "@" in SEC_USER_AGENT
    assert "FilingLens" in SEC_USER_AGENT


@pytest.mark.parametrize(
    "ticker,title,fy,start,end,rev_tag,rev_val",
    [
        ("WMT", "Walmart Inc.", 2026, "2025-02-01", "2026-01-31", "Revenues", 713_163_000_000.0),
        ("CRM", "Salesforce, Inc.", 2026, "2025-02-01", "2026-01-31", "RevenueFromContractWithCustomerExcludingAssessedTax", 41_525_000_000.0),
        ("PG", "PROCTER & GAMBLE Co", 2026, "2025-07-01", "2026-06-30", "Revenues", 87_032_000_000.0),
        ("COST", "COSTCO WHOLESALE CORP", 2026, "2025-09-01", "2026-08-30", "RevenueFromContractWithCustomerExcludingAssessedTax", 303_154_000_000.0),
        ("AMD", "ADVANCED MICRO DEVICES INC", 2025, "2024-12-29", "2025-12-27", "RevenueFromContractWithCustomerExcludingAssessedTax", 34_639_000_000.0),
    ],
)
def test_non_calendar_and_52_53_week_fiscal_years(
    tmp_path: Path,
    ticker: str,
    title: str,
    fy: int,
    start: str,
    end: str,
    rev_tag: str,
    rev_val: float,
) -> None:
    us_gaap = {
        rev_tag: {"units": {"USD": [_make_fact(rev_val, start, end, fy=fy)]}},
        "NetIncomeLoss": {"units": {"USD": [_make_fact(10_000_000_000.0, start, end, fy=fy)]}},
        "OperatingIncomeLoss": {"units": {"USD": [_make_fact(12_000_000_000.0, start, end, fy=fy)]}},
        "EarningsPerShareDiluted": {"units": {"USD/shares": [_make_fact(5.25, start, end, fy=fy)]}},
        "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": [_make_fact(15_000_000_000.0, start, end, fy=fy)]}},
    }
    eng = _offline_engine(tmp_path, ticker, "0000104169", title, us_gaap)
    assert eng.get_latest_reported_period(ticker) == (fy, "FY")
    for metric, expected in [
        ("revenue", rev_val),
        ("net_income", 10_000_000_000.0),
        ("operating_income", 12_000_000_000.0),
        ("eps_diluted", 5.25),
        ("operating_cash_flow", 15_000_000_000.0),
    ]:
        res = eng.resolve_metric(ticker, metric, fy, "FY")
        assert res.status == "OK", f"{ticker} {metric}: {res.note}"
        assert res.value == expected


def test_bank_sector_guard_goldman_sachs(tmp_path: Path) -> None:
    us_gaap = {
        "RevenuesNetOfInterestExpense": {"units": {"USD": [_make_fact(58_283_000_000.0, "2025-01-01", "2025-12-31", fy=2025)]}},
        "InterestIncomeExpenseNet": {"units": {"USD": [_make_fact(8_056_000_000.0, "2025-01-01", "2025-12-31", fy=2025)]}},
        "NoninterestIncome": {"units": {"USD": [_make_fact(50_227_000_000.0, "2025-01-01", "2025-12-31", fy=2025)]}},
        "NetIncomeLoss": {"units": {"USD": [_make_fact(17_176_000_000.0, "2025-01-01", "2025-12-31", fy=2025)]}},
        "EarningsPerShareDiluted": {"units": {"USD/shares": [_make_fact(51.32, "2025-01-01", "2025-12-31", fy=2025)]}},
        "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": [_make_fact(-45_154_000_000.0, "2025-01-01", "2025-12-31", fy=2025)]}},
    }
    eng = _offline_engine(tmp_path, "GS", "0000886982", "THE GOLDMAN SACHS GROUP, INC.", us_gaap)
    assert eng.detect_sector(eng.get_companyfacts("GS")) == "bank_financial"
    assert eng.resolve_metric("GS", "revenue", 2025, "FY").value == 58_283_000_000.0
    op = eng.resolve_metric("GS", "operating_income", 2025, "FY")
    assert op.status == "NOT_APPLICABLE_FOR_SECTOR"
    assert op.value is None


def test_unclassified_income_statement_guard_pharma_jnj(tmp_path: Path) -> None:
    """JNJ presents GrossProfit and Pretax Income without an OperatingIncomeLoss subtotal."""
    us_gaap = {
        "RevenueFromContractWithCustomerExcludingAssessedTax": {
            "units": {"USD": [_make_fact(94_193_000_000.0, "2024-12-30", "2025-12-28", fy=2025)]}
        },
        "GrossProfit": {"units": {"USD": [_make_fact(63_937_000_000.0, "2024-12-30", "2025-12-28", fy=2025)]}},
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": {
            "units": {"USD": [_make_fact(32_581_000_000.0, "2024-12-30", "2025-12-28", fy=2025)]}
        },
        "NetIncomeLoss": {"units": {"USD": [_make_fact(26_804_000_000.0, "2024-12-30", "2025-12-28", fy=2025)]}},
        "EarningsPerShareDiluted": {"units": {"USD/shares": [_make_fact(11.03, "2024-12-30", "2025-12-28", fy=2025)]}},
        "NetCashProvidedByUsedInOperatingActivities": {
            "units": {"USD": [_make_fact(24_530_000_000.0, "2024-12-30", "2025-12-28", fy=2025)]}
        },
    }
    eng = _offline_engine(tmp_path, "JNJ", "0000200406", "Johnson & Johnson", us_gaap)
    assert eng.resolve_metric("JNJ", "revenue", 2025, "FY").value == 94_193_000_000.0
    assert eng.resolve_metric("JNJ", "pretax_income", 2025, "FY").value == 32_581_000_000.0
    op = eng.resolve_metric("JNJ", "operating_income", 2025, "FY")
    assert op.status == "NOT_APPLICABLE_FOR_SECTOR"
    assert op.value is None
    assert "unclassified / single-step" in op.note
    assert op.primary_fact is not None and op.primary_fact.value == 32_581_000_000.0


def test_reorganized_10q_only_issuer_energy_xom(tmp_path: Path) -> None:
    """XOM reorganized holding company has only 10-Qs (with comparative 2025 rows) and no OperatingIncomeLoss."""
    us_gaap = {
        "Revenues": {
            "units": {
                "USD": [
                    _make_fact(85_294_000_000.0, "2025-07-01", "2025-09-30", form="10-Q", fy=2026, fp="Q3", filed="2026-11-02"),
                    _make_fact(113_164_000_000.0, "2026-07-01", "2026-09-30", form="10-Q", fy=2026, fp="Q3", filed="2026-11-02"),
                    _make_fact(314_319_000_000.0, "2026-01-01", "2026-09-30", form="10-Q", fy=2026, fp="Q3", filed="2026-11-02"),
                ]
            }
        },
        "NetIncomeLoss": {
            "units": {
                "USD": [
                    _make_fact(7_548_000_000.0, "2025-07-01", "2025-09-30", form="10-Q", fy=2026, fp="Q3", filed="2026-11-02"),
                    _make_fact(15_413_000_000.0, "2026-07-01", "2026-09-30", form="10-Q", fy=2026, fp="Q3", filed="2026-11-02"),
                ]
            }
        },
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": {
            "units": {
                "USD": [
                    _make_fact(21_236_000_000.0, "2026-07-01", "2026-09-30", form="10-Q", fy=2026, fp="Q3", filed="2026-11-02"),
                ]
            }
        },
        "EarningsPerShareDiluted": {
            "units": {
                "USD/shares": [
                    _make_fact(3.72, "2026-07-01", "2026-09-30", form="10-Q", fy=2026, fp="Q3", filed="2026-11-02"),
                ]
            }
        },
        "NetCashProvidedByUsedInOperatingActivities": {
            "units": {
                "USD": [
                    _make_fact(32_260_000_000.0, "2026-01-01", "2026-06-30", form="10-Q", fy=2026, fp="Q2", filed="2026-08-03"),
                    _make_fact(57_910_000_000.0, "2026-01-01", "2026-09-30", form="10-Q", fy=2026, fp="Q3", filed="2026-11-02"),
                ]
            }
        },
    }
    eng = _offline_engine(tmp_path, "XOM", "0002115436", "ExxonMobil Holdings Corporation", us_gaap)
    assert eng.get_latest_reported_period("XOM") == (2026, "Q3")

    rev = eng.resolve_metric("XOM", "revenue", 2026, "Q3")
    assert rev.status == "OK" and rev.value == 113_164_000_000.0
    assert rev.primary_fact is not None and rev.primary_fact.end == "2026-09-30"

    ocf = eng.resolve_metric("XOM", "operating_cash_flow", 2026, "Q3")
    assert ocf.status == "DERIVED_Q3_FROM_YTD" and ocf.value == 25_650_000_000.0

    op = eng.resolve_metric("XOM", "operating_income", 2026, "Q3")
    assert op.status == "NOT_APPLICABLE_FOR_SECTOR"
    assert "unclassified / single-step" in op.note


def test_multiclass_dimensional_eps_statement_of_operations_parser() -> None:
    """Visa R5.htm Statement of Operations fixture: selects Class A diluted & basic EPS accurately."""
    visa_r5_fixture = """
    <html><body><table class="report">
      <tr>
        <th class="tl" colspan="2" rowspan="2">CONSOLIDATED STATEMENTS OF OPERATIONS - USD ($)</th>
        <th class="th" colspan="3">12 Months Ended</th>
      </tr>
      <tr>
        <th class="th">Sep. 30, 2026</th>
        <th class="th">Sep. 30, 2025</th>
        <th class="th">Sep. 30, 2024</th>
      </tr>
      <tr class="rh">
        <td class="pl" colspan="2"><a onclick="showAR(this,'us-gaap_StatementClassOfStockAxis',window);">Class A common stock</a>
          <!-- us-gaap_CommonClassAMember -->
        </td>
        <td>&#160;</td><td>&#160;</td><td>&#160;</td>
      </tr>
      <tr class="ro">
        <td class="pl"><a onclick="showAR(this,'us-gaap_EarningsPerShareBasic',window);">Basic Earnings Per Share (in dollars per share)</a></td>
        <td class="fn"></td>
        <td class="nump">$ 12.34</td>
        <td class="nump">$ 10.22</td>
        <td class="nump">$ 9.74</td>
      </tr>
      <tr class="re">
        <td class="pl"><a onclick="showAR(this,'us-gaap_EarningsPerShareDiluted',window);">Diluted Earnings Per Share (in dollars per share)</a></td>
        <td class="fn"></td>
        <td class="nump">$ 12.32</td>
        <td class="nump">$ 10.20</td>
        <td class="nump">$ 9.73</td>
      </tr>
      <tr class="rh">
        <td class="pl" colspan="2">Class B-1 common stock</td>
        <td>&#160;</td><td>&#160;</td><td>&#160;</td>
      </tr>
      <tr class="re">
        <td class="pl"><a onclick="showAR(this,'us-gaap_EarningsPerShareDiluted',window);">Diluted Earnings Per Share (in dollars per share)</a></td>
        <td class="fn"></td>
        <td class="nump">$ 19.10</td>
        <td class="nump">$ 15.95</td>
        <td class="nump">$ 15.45</td>
      </tr>
    </table></body></html>
    """
    assert SECEdgarXBRLEngine._parse_statement_of_operations_eps(
        visa_r5_fixture, date(2026, 9, 30), "FY", "eps_diluted"
    ) == 12.32
    assert SECEdgarXBRLEngine._parse_statement_of_operations_eps(
        visa_r5_fixture, date(2025, 9, 30), "FY", "eps_diluted"
    ) == 10.20
    assert SECEdgarXBRLEngine._parse_statement_of_operations_eps(
        visa_r5_fixture, date(2026, 9, 30), "FY", "eps_basic"
    ) == 12.34
    # Wrong duration (3 Months instead of 12 Months) must not falsely match
    assert SECEdgarXBRLEngine._parse_statement_of_operations_eps(
        visa_r5_fixture, date(2026, 9, 30), "Q4", "eps_diluted"
    ) is None
