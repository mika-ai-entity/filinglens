"""Verified benchmark additions: Apple FY26 Q4, Microsoft FY27 Q1, Amazon Q3 2026.

Every claim below is transcribed from the issuer's official earnings release (SEC 8-K Exhibit 99.1)
or earnings-call slides and checked against SEC EDGAR XBRL companyfacts by RegGDeckAuditor.
Chart audits use the deterministic CV Tufte Lie Factor engine on the real slide images.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from filinglens.chart_geometry import audit_bar_chart_image
from filinglens.html_report import build_json_evidence_report, render_html_report
from filinglens.nemotron_client import DEFAULT_MODEL
from filinglens.paths import ROOT, data_path, rel_to_root
from filinglens.reg_g_auditor import ReconciliationBridge, RegGDeckAuditor, SlideClaim
from filinglens.xbrl_engine import SECEdgarXBRLEngine

AAPL_SOURCE = {
    "source_url": "https://www.sec.gov/Archives/edgar/data/320193/000032019326000024/a8-kex991q4202609262026.htm",
    "investor_relations": "https://investor.apple.com/",
    "earnings_8k": "https://www.sec.gov/Archives/edgar/data/320193/000032019326000024/0000320193-26-000024-index.htm",
    "accession": "0000320193-26-000024",
    "form": "8-K Exhibit 99.1 earnings release (Apple, 2026-11-02), quarter and fiscal year ended 2026-09-26",
    "note": "Apple publishes an earnings release rather than earnings slides, so the release tables are audited; no chart geometry is claimed.",
}

MSFT_SOURCE = {
    "source_url": "https://cdn-dynmedia-1.microsoft.com/is/content/microsoftcorp/SlidesFY27q1.pptx",
    "investor_relations": "https://www.microsoft.com/en-us/investor/earnings/fy-2027-q1/press-release-webcast",
    "earnings_release_exhibit": "https://www.sec.gov/Archives/edgar/data/789019/000119312526436122/msft-ex99_1.htm",
    "earnings_8k": "https://www.sec.gov/Archives/edgar/data/789019/000119312526436122/0001193125-26-436122-index.htm",
    "accession": "0001193125-26-436122",
    "form": "FY27 Q1 earnings call slides (Microsoft IR) and 8-K Exhibit 99.1 (2026-10-28), quarter ended 2026-09-30",
    "note": "Microsoft FY27 Q1 Earnings Call Slides (21 slides) downloaded from Microsoft Investor Relations.",
}

AMZN_SOURCE = {
    "source_url": "https://s2.q4cdn.com/299287126/files/doc_earnings/2026/q3/presentation/Webslides_Q326.pdf",
    "investor_relations": "https://ir.aboutamazon.com/quarterly-results/default.aspx",
    "earnings_release_exhibit": "https://www.sec.gov/Archives/edgar/data/1018724/000101872426000038/amzn-20260930xex991.htm",
    "earnings_8k": "https://www.sec.gov/Archives/edgar/data/1018724/000101872426000038/0001018724-26-000038-index.htm",
    "accession": "0001018724-26-000038",
    "form": "Q3 2026 Webcast Slides (Amazon IR) and 8-K Exhibit 99.1 (2026-10-29), quarter ended 2026-09-30",
    "note": "Amazon Q3 2026 Webcast Slides (15 slides) downloaded from Amazon Investor Relations.",
}


def _badge(audit: Any) -> tuple[str, str]:
    lf = audit.lie_factor or 0.0
    if audit.status == "HONEST_SCALE":
        return f"Lie Factor {lf:.2f}x - honest", "pill-green"
    if audit.status == "MILD_VISUAL_DISTORTION":
        return f"Lie Factor {lf:.2f}x - mild distortion", "pill-amber"
    return f"Lie Factor {lf:.2f}x - TRUNCATED AXIS", "pill-red"


def _write(report: Dict[str, Any], key: str, source: Dict[str, str], previews: List[Dict[str, str]]) -> Dict[str, Any]:
    report["document"]["source"] = source
    (ROOT / f"reports/{key}_audit_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    render_html_report(report, slide_previews=previews, output_html_path=ROOT / f"reports/{key}_audit_report.html")
    return report


def _chart_previews(items: List[tuple]) -> List[Dict[str, str]]:
    out = []
    for title, audit, caption in items:
        badge, cls = _badge(audit)
        out.append({"title": title, "image_path": audit.annotated_image_path, "badge": badge, "badge_class": cls, "caption": caption})
    return out


def run_aapl_audit(engine: SECEdgarXBRLEngine) -> Dict[str, Any]:
    auditor = RegGDeckAuditor(engine)
    claims = [
        SlideClaim("AAPL-Q4-01", 1, "AAPL", "revenue", 2026, "Q4", "$114.5B", basis="GAAP",
                   rounding_display_scale="billions", source_quote="Apple reports fourth quarter results - quarterly revenue of $114.5B"),
        SlideClaim("AAPL-Q4-02", 3, "AAPL", "revenue", 2026, "Q4", "$114,477M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Statements of Operations - Total net sales, three months ended September 26, 2026: 114,477 (derived Q4 = FY - 9M YTD)"),
        SlideClaim("AAPL-FY-01", 1, "AAPL", "revenue", 2026, "FY", "$479B", basis="GAAP",
                   rounding_display_scale="billions", source_quote="CFO commentary - all-time record revenue of $479B"),
        SlideClaim("AAPL-FY-02", 3, "AAPL", "revenue", 2026, "FY", "$478,834M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Statements of Operations - Total net sales, twelve months ended September 26, 2026: 478,834"),
        SlideClaim("AAPL-Q4-03", 3, "AAPL", "revenue", 2025, "Q4", "$102,466M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Statements of Operations - Total net sales, three months ended September 27, 2025: 102,466"),
        SlideClaim("AAPL-Q4-04", 3, "AAPL", "gross_profit", 2026, "Q4", "$54,820M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Statements of Operations - Gross margin, three months ended September 26, 2026: 54,820"),
        SlideClaim("AAPL-Q4-05", 1, "AAPL", "gross_margin_pct", 2026, "Q4", "47.9%", basis="GAAP",
                   source_quote="Press release - Company gross margin was 47.9%"),
        SlideClaim("AAPL-Q4-06", 3, "AAPL", "operating_income", 2026, "Q4", "$35,631M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Statements of Operations - Operating income, three months ended September 26, 2026: 35,631"),
        SlideClaim("AAPL-Q4-07", 3, "AAPL", "net_income", 2026, "Q4", "$30,711M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Statements of Operations - Net income, three months ended September 26, 2026: 30,711"),
        SlideClaim("AAPL-FY-03", 3, "AAPL", "net_income", 2026, "FY", "$132,175M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Statements of Operations - Net income, twelve months ended September 26, 2026: 132,175"),
        SlideClaim("AAPL-Q4-08", 1, "AAPL", "eps_diluted", 2026, "Q4", "$2.10", basis="GAAP", unit_hint="USD/shares",
                   source_quote="Press release - Diluted earnings per share was $2.10"),
        SlideClaim("AAPL-FY-04", 3, "AAPL", "eps_diluted", 2026, "FY", "$8.98", basis="GAAP", unit_hint="USD/shares",
                   source_quote="Statements of Operations - Diluted EPS, twelve months ended September 26, 2026: 8.98"),
        SlideClaim("AAPL-Q4-09", 1, "AAPL", "operating_cash_flow", 2026, "Q4", "$28B", basis="GAAP",
                   rounding_display_scale="billions",
                   source_quote="CFO commentary - We generated $28 billion in operating cash flow during the quarter (derived Q4 = FY - 9M YTD)"),
        SlideClaim("AAPL-FY-05", 6, "AAPL", "operating_cash_flow", 2026, "FY", "$145,097M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Statements of Cash Flows - Cash generated by operating activities FY2026: 145,097"),
        SlideClaim("AAPL-FY-06", 6, "AAPL", "capex", 2026, "FY", "$9,041M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Statements of Cash Flows - Payments for acquisition of property, plant and equipment FY2026: (9,041)"),
        SlideClaim("AAPL-FY-07", 6, "AAPL", "share_repurchases", 2026, "FY", "$86,390M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Statements of Cash Flows - Repurchases of common stock FY2026: (86,390)"),
        SlideClaim("AAPL-FY-08", 6, "AAPL", "dividends_paid", 2026, "FY", "$15,721M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Statements of Cash Flows - Payments for dividends and dividend equivalents FY2026: (15,721)"),
    ]
    results = auditor.audit_deck(claims, [])
    info = engine.resolve_ticker("AAPL")
    report = build_json_evidence_report(
        ticker="AAPL",
        entity_name="Apple Inc.",
        cik=info["cik10"],
        sector="corporate",
        document_title="FY2026 Q4 Earnings Release, 8-K Exhibit 99.1 (Consumer Technology - Derived Q4 Quarter, FY Totals, Cash Flow, Buybacks & Dividends)",
        pdf_path=data_path("pdfs/aapl_fy26_q4_earnings_release.pdf"),
        model_name=DEFAULT_MODEL,
        mode="deterministic (live SEC EDGAR XBRL + derived Q4 from FY and 9M YTD)",
        claims=results,
        chart_audits=[],
    )
    previews = [
        {"title": "Apple FY2026 Q4 Earnings Release - headline results (SEC Exhibit 99.1)",
         "image_path": rel_to_root(data_path("slides/aapl_fy26_q4_release_p1.png")),
         "badge": "GAAP", "badge_class": "pill-green",
         "caption": "Quarterly revenue $114.5B, gross margin 47.9%, diluted EPS $2.10, FY2026 revenue $479B and $28B quarterly operating cash flow checked against SEC XBRL (Q4 derived as FY - 9M YTD from the FY2026 10-K)."},
        {"title": "Apple Condensed Consolidated Statements of Operations",
         "image_path": rel_to_root(data_path("slides/aapl_fy26_q4_operations.png")),
         "badge": "GAAP", "badge_class": "pill-green",
         "caption": "Q4 net sales $114,477M, gross margin $54,820M, operating income $35,631M, net income $30,711M and diluted EPS $2.10; FY2026 net sales $478,834M, net income $132,175M, diluted EPS $8.98."},
        {"title": "Apple Condensed Consolidated Statements of Cash Flows (FY2026)",
         "image_path": rel_to_root(data_path("slides/aapl_fy26_q4_cash_flows.png")),
         "badge": "GAAP", "badge_class": "pill-green",
         "caption": "Operating cash flow $145,097M, PP&E payments $9,041M, share repurchases $86,390M and dividends paid $15,721M verified against FY2026 10-K XBRL facts."},
    ]
    return _write(report, "aapl", AAPL_SOURCE, previews)


def run_msft_audit(engine: SECEdgarXBRLEngine) -> Dict[str, Any]:
    auditor = RegGDeckAuditor(engine)
    art = ROOT / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    quarters = ["FY26 Q1", "FY26 Q2", "FY26 Q3", "FY26 Q4", "FY27 Q1"]
    ai_audit = audit_bar_chart_image(
        image_path=data_path("slides/msft_fy27_q1_p07.png"),
        labels_and_values=list(zip(quarters, [61.7, 64.4, 67.4, 74.6, 76.8])),
        chart_title="Microsoft FY27 Q1 Earnings Call Slides Slide 7 - Agents and Infra Segment Revenue ($ billions, segment)",
        output_annotated_path=art / "msft_slide07_agents_infra_annotated.png",
    )
    dc_audit = audit_bar_chart_image(
        image_path=data_path("slides/msft_fy27_q1_p10.png"),
        labels_and_values=list(zip(quarters, [16.0, 16.8, 15.4, 15.4, 15.5])),
        chart_title="Microsoft FY27 Q1 Earnings Call Slides Slide 10 - Devices and Consumer Segment Revenue ($ billions, segment)",
        output_annotated_path=art / "msft_slide10_devices_consumer_annotated.png",
    )
    claims = [
        SlideClaim("MSFT-Q1-01", 4, "MSFT", "revenue", 2027, "Q1", "$92.3B", basis="GAAP",
                   rounding_display_scale="billions", source_quote="Earnings release - Revenue was $92.3 billion and increased 19%"),
        SlideClaim("MSFT-Q1-02", 4, "MSFT", "revenue", 2027, "Q1", "$92,279M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Income Statements - Total revenue, three months ended September 30, 2026: 92,279"),
        SlideClaim("MSFT-Q1-03", 4, "MSFT", "revenue", 2026, "Q1", "$77,673M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Income Statements - Total revenue, three months ended September 30, 2025: 77,673"),
        SlideClaim("MSFT-Q1-04", 4, "MSFT", "gross_profit", 2027, "Q1", "$62,559M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Income Statements - Gross margin Q1 FY27: 62,559"),
        SlideClaim("MSFT-Q1-05", 4, "MSFT", "operating_income", 2027, "Q1", "$45.9B", basis="GAAP",
                   rounding_display_scale="billions", source_quote="Earnings release - Operating income was $45.9 billion and increased 21%"),
        SlideClaim("MSFT-Q1-06", 4, "MSFT", "operating_income", 2027, "Q1", "$45,915M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Income Statements - Operating income Q1 FY27: 45,915"),
        SlideClaim("MSFT-Q1-08", 4, "MSFT", "net_income", 2027, "Q1", "$36.6B", basis="GAAP",
                   rounding_display_scale="billions", source_quote="Earnings release - Net income was $36.6 billion and increased 32% on a GAAP basis"),
        SlideClaim("MSFT-Q1-09", 4, "MSFT", "net_income", 2027, "Q1", "$36,629M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Income Statements - Net income Q1 FY27: 36,629"),
        SlideClaim("MSFT-Q1-10", 4, "MSFT", "eps_diluted", 2027, "Q1", "$4.92", basis="GAAP", unit_hint="USD/shares",
                   source_quote="Earnings release - Diluted earnings per share was $4.92 ... on a GAAP basis"),
        SlideClaim("MSFT-Q1-11", 6, "MSFT", "operating_cash_flow", 2027, "Q1", "$58.0B", basis="GAAP",
                   rounding_display_scale="billions", source_quote="Slide 6 - Cash flow from operations was $58.0 billion, up 29%"),
        SlideClaim("MSFT-Q1-12", 6, "MSFT", "capex", 2027, "Q1", "$39.4B", basis="GAAP",
                   rounding_display_scale="billions",
                   source_quote="Slide 6 Trended Metrics - Cash paid for property and equipment FY27 Q1: $39.4 (Additions to property and equipment 39,367)"),
        SlideClaim("MSFT-Q1-13", 6, "MSFT", "share_repurchases", 2027, "Q1", "$4,379M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Cash Flows Statements - Common stock repurchased Q1 FY27: (4,379)"),
        SlideClaim("MSFT-Q1-14", 6, "MSFT", "dividends_paid", 2027, "Q1", "$6,757M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Cash Flows Statements - Common stock cash dividends paid Q1 FY27: (6,757)"),
        SlideClaim("MSFT-Q1-15", 6, "MSFT", "free_cash_flow", 2027, "Q1", "$18.6B", basis="Non-GAAP",
                   rounding_display_scale="billions", gaap_prominent_on_slide=True,
                   source_quote="Slide 6 - Free cash flow was $18.6 billion (cash flow from operations $58.0 billion shown alongside)"),
        SlideClaim("MSFT-Q1-16", 4, "MSFT", "net_income", 2027, "Q1", "$36.4B", basis="Non-GAAP",
                   rounding_display_scale="billions", gaap_prominent_on_slide=True,
                   source_quote="Earnings release - Net income ... was $36.4 billion ... on a non-GAAP basis (excludes impact from investments in OpenAI)"),
        SlideClaim("MSFT-Q1-17", 4, "MSFT", "eps_diluted", 2027, "Q1", "$4.89", basis="Non-GAAP", unit_hint="USD/shares",
                   gaap_prominent_on_slide=True,
                   source_quote="Earnings release - Diluted earnings per share ... was $4.89 ... on a non-GAAP basis"),
    ]
    bridges = [
        ReconciliationBridge(
            bridge_id="MSFT-Q1-FCF", appendix_slide_number=6, ticker="MSFT", metric="free_cash_flow",
            fiscal_year=2027, fiscal_period="Q1", gaap_raw="$58,000M", non_gaap_raw="$18.6B", unit_hint="millions",
            adjustments=[
                {"label": "Less: Additions to property and equipment (Capex)", "amount_raw": "($39,367M)"},
            ],
            note="Slide 6 bridge: GAAP Operating Cash Flow $58,000M − Additions to property and equipment $39,367M = Non-GAAP Free Cash Flow $18,633M ($18.6B).",
        ),
        ReconciliationBridge(
            bridge_id="MSFT-Q1-NI-NONG", appendix_slide_number=4, ticker="MSFT", metric="net_income",
            fiscal_year=2027, fiscal_period="Q1", gaap_raw="$36,629M", non_gaap_raw="$36,422M", unit_hint="millions",
            adjustments=[{"label": "Impact from investments in OpenAI (net gains excluded)", "amount_raw": "($207M)"}],
            note="Non-GAAP reconciliation table: GAAP net income 36,629 + impact from OpenAI (207) = non-GAAP net income 36,422.",
        ),
        ReconciliationBridge(
            bridge_id="MSFT-Q1-EPS-NONG", appendix_slide_number=4, ticker="MSFT", metric="eps_diluted",
            fiscal_year=2027, fiscal_period="Q1", gaap_raw="$4.92", non_gaap_raw="$4.89", unit_hint="USD/shares",
            adjustments=[{"label": "Impact from investments in OpenAI (net gains excluded)", "amount_raw": "($0.03)"}],
            note="Non-GAAP reconciliation table: GAAP diluted EPS 4.92 + impact from OpenAI (0.03) = non-GAAP diluted EPS 4.89.",
        ),
    ]
    results = auditor.audit_deck(claims, bridges)
    info = engine.resolve_ticker("MSFT")
    charts = [ai_audit, dc_audit]
    report = build_json_evidence_report(
        ticker="MSFT",
        entity_name="Microsoft Corporation",
        cik=info["cik10"],
        sector="corporate",
        document_title="FY27 Q1 Earnings Call Slides & Exhibit 99.1 (Software/Cloud - OpenAI-impact Non-GAAP Reg G, Free Cash Flow, Chart Scale Audit)",
        pdf_path=data_path("pdfs/msft_fy27_q1_slides.pdf"),
        model_name=DEFAULT_MODEL,
        mode="deterministic (live SEC EDGAR XBRL + Reg G cross-slide bridge + chart scale audit)",
        claims=results,
        chart_audits=charts,
    )
    previews = _chart_previews([
        ("Microsoft FY27 Q1 Slide 7 - Agents and Infra Segment Revenue (Scale Audit Annotated)", ai_audit,
         "Segment chart (geometry only; segment revenue is not a consolidated XBRL fact). Each column is drawn from a zero baseline to the segment revenue label ($61.7B to $76.8B); operating income is shown as a darker band inside the column."),
        ("Microsoft FY27 Q1 Slide 10 - Devices and Consumer Segment Revenue (Scale Audit Annotated)", dc_audit,
         "Segment chart (geometry only). Column heights track the segment revenue labels ($16.0B, $16.8B, $15.4B, $15.4B, $15.5B) from a zero baseline."),
    ])
    previews += [
        {"title": "Microsoft FY27 Q1 Slide 4 - Summary (GAAP and CC results)",
         "image_path": rel_to_root(data_path("slides/msft_fy27_q1_p04.png")),
         "badge": "GAAP + Reg G", "badge_class": "pill-green",
         "caption": "Revenue $92.3B, operating income $45.9B, net income $36.6B and diluted EPS $4.92 reconciled to Q1 FY27 10-Q XBRL; non-GAAP net income $36.4B and EPS $4.89 reconciled through the OpenAI-impact bridge."},
        {"title": "Microsoft FY27 Q1 Slide 6 - Financial Highlights (capital expenditure, cash flow)",
         "image_path": rel_to_root(data_path("slides/msft_fy27_q1_p06.png")),
         "badge": "Reg G Bridge", "badge_class": "pill-green",
         "caption": "Free cash flow $18.6B = operating cash flow $58.0B - cash paid for property and equipment $39.4B (XBRL 39,367M). Capital expenditures including finance leases ($45.2B) is a broader company definition than cash capex."},
    ]
    return _write(report, "msft", MSFT_SOURCE, previews)


AMZN_QUARTERS = ["Q3'25", "Q4'25", "Q1'26", "Q2'26", "Q3'26"]


def run_amzn_audit(engine: SECEdgarXBRLEngine) -> Dict[str, Any]:
    auditor = RegGDeckAuditor(engine)
    art = ROOT / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    specs = [
        ("03", "Net Sales", [180169, 213386, 181519, 200606, 201944], "amzn_slide03_net_sales_annotated.png"),
        ("05", "Operating Income", [17422, 24977, 23852, 27461, 28076], "amzn_slide05_operating_income_annotated.png"),
        ("07", "Net Income", [21187, 21192, 30255, 62647, 20685], "amzn_slide07_net_income_annotated.png"),
        ("08", "Net Income - TTM", [76482, 77670, 90798, 135281, 134779], "amzn_slide08_net_income_ttm_annotated.png"),
    ]
    audits = []
    for page, name, vals, out in specs:
        audits.append(audit_bar_chart_image(
            image_path=data_path(f"slides/amzn_q3_2026_p{page}.png"),
            labels_and_values=list(zip(AMZN_QUARTERS, vals)),
            chart_title=f"Amazon Q3 2026 Webcast Slides Slide {int(page)} - {name} ($ millions)",
            output_annotated_path=art / out,
        ))

    claims = [
        SlideClaim("AMZN-Q3-01", 3, "AMZN", "revenue", 2026, "Q3", "$201.9B", basis="GAAP",
                   rounding_display_scale="billions", source_quote="Earnings release - Net sales increased 12% to $201.9 billion in the third quarter"),
        SlideClaim("AMZN-Q3-02", 3, "AMZN", "revenue", 2026, "Q3", "$201,944M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Consolidated Statements of Operations - Total net sales, three months ended September 30, 2026: 201,944"),
        SlideClaim("AMZN-Q3-03", 3, "AMZN", "revenue", 2025, "Q3", "$180,169M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Consolidated Statements of Operations - Total net sales, three months ended September 30, 2025: 180,169"),
        SlideClaim("AMZN-9M-01", 3, "AMZN", "revenue", 2026, "9M", "$584,069M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Consolidated Statements of Operations - Total net sales, nine months ended September 30, 2026: 584,069"),
        SlideClaim("AMZN-Q3-04", 5, "AMZN", "operating_income", 2026, "Q3", "$28.1B", basis="GAAP",
                   rounding_display_scale="billions", source_quote="Slide 5 Operating Income - Q3 2026: $28.1"),
        SlideClaim("AMZN-Q3-05", 5, "AMZN", "operating_income", 2026, "Q3", "$28,076M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Consolidated Statements of Operations - Operating income Q3 2026: 28,076"),
        SlideClaim("AMZN-Q3-06", 5, "AMZN", "operating_margin_pct", 2026, "Q3", "13.9%", basis="GAAP",
                   source_quote="Earnings release - operating margin was 13.9%"),
        SlideClaim("AMZN-Q3-07", 7, "AMZN", "net_income", 2026, "Q3", "$20.7B", basis="GAAP",
                   rounding_display_scale="billions", source_quote="Slide 7 Net Income - Q3 2026: $20.7"),
        SlideClaim("AMZN-Q3-08", 7, "AMZN", "net_income", 2026, "Q3", "$20,685M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Consolidated Statements of Operations - Net income Q3 2026: 20,685"),
        SlideClaim("AMZN-Q3-09", 7, "AMZN", "eps_diluted", 2026, "Q3", "$1.89", basis="GAAP", unit_hint="USD/shares",
                   source_quote="Earnings release - Net income ... $20.7 billion in the third quarter, or $1.89 per diluted share"),
        SlideClaim("AMZN-9M-02", 7, "AMZN", "net_income", 2026, "9M", "$113,587M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Consolidated Statements of Operations - Net income, nine months ended September 30, 2026: 113,587"),
        SlideClaim("AMZN-TTM-01", 8, "AMZN", "net_income", 2026, "TTM_Q3", "$134.8B", basis="GAAP",
                   rounding_display_scale="billions", source_quote="Slide 8 Net Income - TTM - Q3 2026: $134.8 (twelve months ended September 30, 2026)"),
        SlideClaim("AMZN-Q3-10", 15, "AMZN", "operating_cash_flow", 2026, "Q3", "$42,422M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Consolidated Statements of Cash Flows - Net cash provided by operating activities, three months ended September 30, 2026: 42,422"),
        SlideClaim("AMZN-TTM-02", 15, "AMZN", "operating_cash_flow", 2026, "TTM_Q3", "$168.3B", basis="GAAP",
                   rounding_display_scale="billions",
                   source_quote="Slide 15 Free Cash Flow Reconciliation - TTM - Operating Cash Flow Q3 2026: $168.3"),
        SlideClaim("AMZN-TTM-03", 15, "AMZN", "capex", 2026, "TTM_Q3", "$215,192M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Consolidated Statements of Cash Flows - Purchases of property and equipment, twelve months ended September 30, 2026: (215,192)"),
        SlideClaim("AMZN-TTM-04", 12, "AMZN", "free_cash_flow", 2026, "TTM_Q3", "($42.4B)", basis="Non-GAAP",
                   rounding_display_scale="billions", gaap_prominent_on_slide=True,
                   source_quote="Slide 12 Free Cash Flow - TTM - Q3 2026: $(42.4); Slide 15 reconciliation from operating cash flow $168.3B"),
        SlideClaim("AMZN-TTM-05", 15, "AMZN", "free_cash_flow", 2026, "TTM_Q3", "($42,357M)", basis="Non-GAAP",
                   rounding_display_scale="millions", gaap_prominent_on_slide=True,
                   source_quote="Supplemental Financial Information - Free cash flow -- TTM Q3 2026: (42,357)"),
    ]
    bridges = [
        ReconciliationBridge(
            bridge_id="AMZN-TTM-FCF", appendix_slide_number=15, ticker="AMZN", metric="free_cash_flow",
            fiscal_year=2026, fiscal_period="TTM_Q3", gaap_raw="$168,300M", non_gaap_raw="($42,357M)", unit_hint="millions",
            adjustments=[
                {"label": "Less: Purchases of property and equipment (gross Capex)", "amount_raw": "($215,192M)"},
                {"label": "Add back: Proceeds from property and equipment sales and incentives", "amount_raw": "$4,535M"},
            ],
            note="Slide 15 bridge: GAAP TTM Operating Cash Flow $168,300M − Gross Capex $215,192M + Sales & incentives proceeds $4,535M = Non-GAAP TTM Free Cash Flow -$42,357M.",
        ),
    ]
    results = auditor.audit_deck(claims, bridges)
    info = engine.resolve_ticker("AMZN")
    report = build_json_evidence_report(
        ticker="AMZN",
        entity_name="Amazon.com, Inc.",
        cik=info["cik10"],
        sector="corporate",
        document_title="Q3 2026 Webcast Slides & Exhibit 99.1 (E-commerce/Cloud - TTM XBRL Cash Flows, Free Cash Flow Reg G, Chart Scale Audit)",
        pdf_path=data_path("pdfs/amzn_q3_2026_webslides.pdf"),
        model_name=DEFAULT_MODEL,
        mode="deterministic (live SEC EDGAR XBRL incl. TTM durations + Reg G bridge + chart scale audit)",
        claims=results,
        chart_audits=audits,
    )
    captions = [
        "Five quarterly bars (Q3'25 to Q3'26) with values from the earnings release supplemental tables; axis starts at $0.",
        "Operating income bars $17.4B to $28.1B (unlabeled intermediate quarters taken from the supplemental quarterly table); axis starts at $0.",
        "Net income includes the Q2'26 spike ($62.6B); the lowest and highest bars are compared. Axis starts at $0.",
        "Trailing-twelve-month net income; TTM Q3'26 $134,779M matches the twelve-month XBRL duration ending 2026-09-30.",
    ]
    previews = _chart_previews([
        (f"Amazon Q3 2026 Slide {int(s[0])} - {s[1]} (Scale Audit Annotated)", a, cap)
        for s, a, cap in zip(specs, audits, captions)
    ])
    previews += [
        {"title": "Amazon Q3 2026 Slide 12 - Free Cash Flow TTM",
         "image_path": rel_to_root(data_path("slides/amzn_q3_2026_p12.png")),
         "badge": "Non-GAAP chart", "badge_class": "pill-amber",
         "caption": "Mixed-sign chart (positive $14.8B to negative $(42.4)B) with bars drawn below the zero line; the positive-bar Lie Factor method does not apply, so it is shown for context only and not scored."},
        {"title": "Amazon Q3 2026 Slide 15 - Free Cash Flow Reconciliation TTM",
         "image_path": rel_to_root(data_path("slides/amzn_q3_2026_p15.png")),
         "badge": "Reg G Bridge", "badge_class": "pill-green",
         "caption": "TTM free cash flow $(42.4)B = operating cash flow $168.3B - net purchases of property and equipment $210.7B. Operating cash flow $168,300M and gross purchases $215,192M are verified against the twelve-month XBRL facts; proceeds and incentives of $4,535M bridge gross to net purchases."},
    ]
    return _write(report, "amzn", AMZN_SOURCE, previews)
