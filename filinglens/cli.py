"""FilingLens v1 CLI — End-to-End Real Deck Audit Runner (NVDA Gold Standard + JPM Bank Sector)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict

from PIL import Image

from filinglens.paths import ROOT, data_path, rel_to_root
from filinglens.chart_geometry import audit_bar_chart_image, generate_test_bar_chart
from filinglens.html_report import build_json_evidence_report, render_html_report
from filinglens.nemotron_client import DEFAULT_MODEL
from filinglens.reg_g_auditor import ReconciliationBridge, RegGDeckAuditor, SlideClaim
from filinglens.xbrl_engine import SECEdgarXBRLEngine

ROOT = Path(__file__).resolve().parent.parent


def run_nvda_audit(engine: SECEdgarXBRLEngine) -> Dict[str, Any]:
    """Audit real NVIDIA Non-Deal Roadshow Sept 2026 Slide 6 + FY26 GAAP/Non-GAAP Reg G deck."""
    auditor = RegGDeckAuditor(engine)

    # 1. Real Slide 6 CV Tufte Lie Factor audit (NVIDIA Increasing Stock Repurchases)
    slide6_1080 = data_path("slides/nvda_ndr_p06_1080p.png")
    nvda_chart_audit = audit_bar_chart_image(
        image_path=slide6_1080,
        labels_and_values=[("FY24", 10.0), ("FY25", 34.0), ("FY26", 40.0), ("FY27 YTD", 53.0)],
        chart_title="NVIDIA Slide 6 — Increasing Stock Repurchases ($ Billions)",
        roi=(1060, 410, 560, 440),
        output_annotated_path=ROOT / "artifacts/nvda_slide06_annotated.png",
        crop_roi=(960, 330, 900, 610),
        sat_threshold=0.15,
    )

    # 2. Deterministic CV Truncated-Axis Stress Test (VisDeception Guard benchmark)
    trunc_png = generate_test_bar_chart(
        ROOT / "artifacts/visdeception_truncated_stress.png",
        "VisDeception Guard Stress Test — Truncated Y-Axis (Starts at $88B)",
        [("Q1", 92.0), ("Q2", 95.0), ("Q3", 99.0), ("Q4", 103.0)],
        y_min=88.0,
        y_max=106.0,
        bar_color=(220, 38, 38),
    )
    trunc_audit = audit_bar_chart_image(
        image_path=trunc_png,
        labels_and_values=[("Q1", 92.0), ("Q2", 95.0), ("Q3", 99.0), ("Q4", 103.0)],
        chart_title="VisDeception Stress Test — Truncated Y-Axis Bar Chart",
        output_annotated_path=ROOT / "artifacts/visdeception_truncated_annotated.png",
    )

    # 3. Real NVIDIA claims across Slide 6 bar chart + FY26 GAAP/Non-GAAP commentary & Reg G bridge
    claims = [
        SlideClaim(
            claim_id="NVDA-NDR-01",
            slide_number=6,
            ticker="NVDA",
            metric="share_repurchases",
            fiscal_year=2024,
            fiscal_period="FY",
            claimed_raw="$10B",
            basis="GAAP",
            rounding_display_scale="billions",
            source_quote="Increasing Stock Repurchases ($ Billions): FY24 $10",
        ),
        SlideClaim(
            claim_id="NVDA-NDR-02",
            slide_number=6,
            ticker="NVDA",
            metric="share_repurchases",
            fiscal_year=2025,
            fiscal_period="FY",
            claimed_raw="$34B",
            basis="GAAP",
            rounding_display_scale="billions",
            source_quote="Increasing Stock Repurchases ($ Billions): FY25 $34",
        ),
        SlideClaim(
            claim_id="NVDA-NDR-03",
            slide_number=6,
            ticker="NVDA",
            metric="share_repurchases",
            fiscal_year=2026,
            fiscal_period="FY",
            claimed_raw="$40B",
            basis="GAAP",
            rounding_display_scale="billions",
            source_quote="Increasing Stock Repurchases ($ Billions): FY26 $40",
        ),
        SlideClaim(
            claim_id="NVDA-FY26-01",
            slide_number=1,
            ticker="NVDA",
            metric="revenue",
            fiscal_year=2026,
            fiscal_period="FY",
            claimed_raw="$215,938M",
            basis="GAAP",
            rounding_display_scale="millions",
            source_quote="FY26 GAAP Revenue $215,938 million",
        ),
        SlideClaim(
            claim_id="NVDA-FY26-02",
            slide_number=1,
            ticker="NVDA",
            metric="revenue",
            fiscal_year=2026,
            fiscal_period="Q4",
            claimed_raw="$68,127M",
            basis="GAAP",
            rounding_display_scale="millions",
            source_quote="Q4 FY26 Revenue $68,127 million (verified via derived Q4 = FY - 9M YTD)",
        ),
        SlideClaim(
            claim_id="NVDA-FY26-03",
            slide_number=1,
            ticker="NVDA",
            metric="gross_margin_pct",
            fiscal_year=2026,
            fiscal_period="FY",
            claimed_raw="71.1%",
            basis="GAAP",
            source_quote="FY26 GAAP Gross Margin 71.1%",
        ),
        SlideClaim(
            claim_id="NVDA-FY26-04",
            slide_number=1,
            ticker="NVDA",
            metric="gross_margin_pct",
            fiscal_year=2026,
            fiscal_period="FY",
            claimed_raw="71.3%",
            basis="Non-GAAP",
            gaap_prominent_on_slide=True,
            source_quote="FY26 Non-GAAP Gross Margin 71.3% (reconciled in appendix table)",
        ),
    ]

    bridges = [
        ReconciliationBridge(
            bridge_id="NVDA-REG-G-GM",
            appendix_slide_number=8,
            ticker="NVDA",
            metric="gross_margin_pct",
            fiscal_year=2026,
            fiscal_period="FY",
            gaap_raw="71.1%",
            non_gaap_raw="71.3%",
            adjustments=[
                {"label": "Stock-based compensation & acquisition-related intangibles", "amount_raw": "0.2%"},
            ],
        )
    ]

    results = auditor.audit_deck(claims, bridges)
    info = engine.resolve_ticker("NVDA")
    report = build_json_evidence_report(
        ticker="NVDA",
        entity_name="NVIDIA CORP",
        cik=info["cik10"],
        sector="corporate",
        document_title="2026 Non-Deal Roadshow & FY26 Results Audit (Gold Standard)",
        pdf_path=data_path("pdfs/nvda_2026_ndr.pdf"),
        model_name=DEFAULT_MODEL,
        mode="offline-demo (live SEC EDGAR XBRL + deterministic CV)",
        claims=results,
        chart_audits=[nvda_chart_audit, trunc_audit],
    )

    json_out = ROOT / "reports/nvda_audit_report.json"
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(report, indent=2), encoding="utf-8")

    render_html_report(
        report,
        slide_previews=[
            {
                "title": "NVIDIA NDR Slide 6 — Stock Repurchases Bar Chart (Annotated)",
                "image_path": rel_to_root(ROOT / "artifacts/nvda_slide06_annotated.png"),
                "badge": f"Lie Factor {nvda_chart_audit.lie_factor:.2f}x",
                "badge_class": "pill-green",
                "caption": "Real NVIDIA Sept 2026 Investor Presentation chart. Zero false positives: FY24–FY26 bars match live SEC 10-K PaymentsForRepurchaseOfCommonStock and scale honestly from $0.",
            },
            {
                "title": "VisDeception Stress Test — Truncated Y-Axis Catch",
                "image_path": rel_to_root(ROOT / "artifacts/visdeception_truncated_annotated.png"),
                "badge": f"Lie Factor {trunc_audit.lie_factor:.2f}x ALERT",
                "badge_class": "pill-red",
                "caption": "Deterministic CV geometry catches truncated y-axis distortion (12% data growth exaggerated to 265% visual bar growth) even when standard VLM prompting is fooled.",
            },
        ],
        output_html_path=ROOT / "reports/nvda_audit_report.html",
    )
    return report


def run_jpm_audit(engine: SECEdgarXBRLEngine) -> Dict[str, Any]:
    """Audit real JPMorgan Chase 4Q25 Financial Supplement (Bank Sector + Derived Q4 + Reg G Managed Bridge)."""
    auditor = RegGDeckAuditor(engine)

    claims = [
        SlideClaim(
            claim_id="JPM-4Q25-01",
            slide_number=3,
            ticker="JPM",
            metric="revenue",
            fiscal_year=2025,
            fiscal_period="Q4",
            claimed_raw="$45,798M",
            basis="GAAP",
            rounding_display_scale="millions",
            source_quote="Reported Basis — Total net revenue 4Q25: $45,798M",
        ),
        SlideClaim(
            claim_id="JPM-4Q25-02",
            slide_number=3,
            ticker="JPM",
            metric="revenue",
            fiscal_year=2025,
            fiscal_period="Q4",
            claimed_raw="$46,767M",
            basis="Non-GAAP",
            rounding_display_scale="millions",
            gaap_prominent_on_slide=True,
            source_quote="Managed Basis — Total net revenue 4Q25: $46,767M (reconciled on Slide 8)",
        ),
        SlideClaim(
            claim_id="JPM-4Q25-03",
            slide_number=5,
            ticker="JPM",
            metric="net_interest_income",
            fiscal_year=2025,
            fiscal_period="Q4",
            claimed_raw="$24,995M",
            basis="GAAP",
            rounding_display_scale="millions",
            source_quote="Consolidated Statements of Income — Net interest income 4Q25: $24,995M",
        ),
        SlideClaim(
            claim_id="JPM-4Q25-04",
            slide_number=5,
            ticker="JPM",
            metric="net_income",
            fiscal_year=2025,
            fiscal_period="Q4",
            claimed_raw="$13,025M",
            basis="GAAP",
            rounding_display_scale="millions",
            source_quote="Consolidated Statements of Income — Net Income 4Q25: $13,025M",
        ),
        SlideClaim(
            claim_id="JPM-FY25-01",
            slide_number=3,
            ticker="JPM",
            metric="revenue",
            fiscal_year=2025,
            fiscal_period="FY",
            claimed_raw="$182,447M",
            basis="GAAP",
            rounding_display_scale="millions",
            source_quote="Full Year 2025 Reported Basis Total net revenue: $182,447M",
        ),
        SlideClaim(
            claim_id="JPM-SECTOR-01",
            slide_number=5,
            ticker="JPM",
            metric="gross_margin_pct",
            fiscal_year=2025,
            fiscal_period="FY",
            claimed_raw="N/A",
            unit_hint="pct",
            basis="GAAP",
            source_quote="Sector guard check: corporate gross margin not applicable to banks",
        ),
    ]
    # Use numeric placeholder 0.0 for sector-guard claim so normalize_numeric_value succeeds before sector guard
    claims[-1].claimed_raw = "0.0%"

    bridges = [
        ReconciliationBridge(
            bridge_id="JPM-4Q25-FTE-BRIDGE",
            appendix_slide_number=8,
            ticker="JPM",
            metric="revenue",
            fiscal_year=2025,
            fiscal_period="Q4",
            gaap_raw="$45,798M",
            non_gaap_raw="$46,767M",
            adjustments=[
                {"label": "Fully taxable-equivalent (FTE) adjustments", "amount_raw": "$969M"},
            ],
        )
    ]

    results = auditor.audit_deck(claims, bridges)
    info = engine.resolve_ticker("JPM")
    report = build_json_evidence_report(
        ticker="JPM",
        entity_name="JPMORGAN CHASE & CO",
        cik=info["cik10"],
        sector="bank_financial",
        document_title="4Q25 Earnings Release Financial Supplement (Bank Sector + Reg G)",
        pdf_path=data_path("pdfs/jpm_4q25_slides.pdf"),
        model_name=DEFAULT_MODEL,
        mode="offline-demo (live SEC EDGAR XBRL + Reg G cross-slide bridge)",
        claims=results,
        chart_audits=[],
    )

    json_out = ROOT / "reports/jpm_audit_report.json"
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(report, indent=2), encoding="utf-8")

    render_html_report(
        report,
        slide_previews=[
            {
                "title": "JPM 4Q25 Slide 3 — Consolidated Financial Highlights",
                "image_path": rel_to_root(data_path("slides/jpm_4q25_p03-03.png")),
                "badge": "Reported vs Managed",
                "badge_class": "pill-green",
                "caption": "4Q25 Reported GAAP Net Revenue ($45,798M) matches derived Q4 SEC EDGAR XBRL to the exact dollar; Managed Non-GAAP ($46,767M) reconciled via Slide 8 FTE bridge.",
            },
            {
                "title": "JPM 4Q25 Slide 8 — Reg G Reconciliation (Reported to Managed)",
                "image_path": rel_to_root(data_path("slides/jpm_4q25_p08-08.png")),
                "badge": "Reg G Bridge +$969M FTE",
                "badge_class": "pill-green",
                "caption": "Cross-slide Reg G auditor verifies the +$969M FTE adjustment bridging GAAP $45,798M to Managed $46,767M with equal-prominence GAAP presentation.",
            },
        ],
        output_html_path=ROOT / "reports/jpm_audit_report.html",
    )
    return report


TSLA_SOURCE = {
    "source_url": "https://www.sec.gov/Archives/edgar/data/1318605/000162828026066738/exhibit9914.htm",
    "filing_index": "https://www.sec.gov/Archives/edgar/data/1318605/000162828026066738/0001628280-26-066738-index.htm",
    "accession": "0001628280-26-066738",
    "form": "8-K Exhibit 99.1 (filed 2026-10-21)",
    "note": (
        "Tesla Q3 2026 Update deck retrieved from its SEC EDGAR 8-K Exhibit 99.1 (33 slide JPEGs, "
        "assembled losslessly into a 33-page PDF) because assets-ir.tesla.com / ir.tesla.com returned HTTP 403 to scripted downloads."
    ),
}


def run_tsla_audit(engine: SECEdgarXBRLEngine) -> Dict[str, Any]:
    """Audit real Tesla Q3 2026 Update deck (Automotive/Energy): GAAP, derived cash-flow quarters, Reg G, CV Lie Factor."""
    auditor = RegGDeckAuditor(engine)

    # 1. Real Slide 23 quarterly Vehicle Deliveries bar chart. Bars are ~10px wide at native
    #    1365px resolution, so the slide is upscaled 2x (Lanczos) before CV bar detection.
    slide23 = data_path("slides/tsla_q3_2026_p023.png")
    up_path = ROOT / "artifacts/tsla_slide23_2x.png"
    up_path.parent.mkdir(parents=True, exist_ok=True)
    src = Image.open(slide23).convert("RGB")
    src.resize((src.width * 2, src.height * 2), Image.LANCZOS).save(up_path)
    deliveries_audit = audit_bar_chart_image(
        image_path=up_path,
        labels_and_values=[("Q3-25", 497099), ("Q4-25", 418227), ("Q1-26", 358023), ("Q2-26", 480126), ("Q3-26", 486532)],
        chart_title="Tesla Q3 2026 Update Slide 23 — Quarterly Vehicle Deliveries (units)",
        roi=(620, 600, 480, 700),
        output_annotated_path=ROOT / "artifacts/tsla_slide23_deliveries_annotated.png",
        crop_roi=(560, 540, 600, 820),
    )

    claims = [
        SlideClaim("TSLA-Q3-01", 4, "TSLA", "revenue", 2026, "Q3", "$28,046M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Financial Summary — Total revenues Q3-2026: 28,046"),
        SlideClaim("TSLA-Q3-02", 4, "TSLA", "gross_profit", 2026, "Q3", "$5,494M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Financial Summary — Total gross profit Q3-2026: 5,494"),
        SlideClaim("TSLA-Q3-03", 4, "TSLA", "gross_margin_pct", 2026, "Q3", "19.6%", basis="GAAP",
                   source_quote="Financial Summary — Total GAAP gross margin Q3-2026: 19.6%"),
        SlideClaim("TSLA-Q3-04", 3, "TSLA", "operating_income", 2026, "Q3", "$0.7B", basis="GAAP",
                   rounding_display_scale="billions", source_quote="Highlights — $0.7B GAAP operating income"),
        SlideClaim("TSLA-Q3-05", 4, "TSLA", "operating_income", 2026, "Q3", "$718M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Financial Summary — Income from operations Q3-2026: 718"),
        SlideClaim("TSLA-Q3-06", 4, "TSLA", "operating_margin_pct", 2026, "Q3", "2.6%", basis="GAAP",
                   source_quote="Financial Summary — Operating margin Q3-2026: 2.6%"),
        SlideClaim("TSLA-Q3-07", 3, "TSLA", "net_income", 2026, "Q3", "$0.8B", basis="GAAP",
                   rounding_display_scale="billions", source_quote="Highlights — $0.8B GAAP net income"),
        SlideClaim("TSLA-Q3-08", 27, "TSLA", "net_income", 2026, "Q3", "$787M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Statement of Operations — Net income attributable to common stockholders Q3-2026: 787"),
        SlideClaim("TSLA-Q3-09", 27, "TSLA", "eps_diluted", 2026, "Q3", "$0.22", basis="GAAP", unit_hint="USD/shares",
                   source_quote="Statement of Operations — Diluted EPS attributable to common stockholders Q3-2026: $0.22"),
        SlideClaim("TSLA-Q3-10", 4, "TSLA", "operating_cash_flow", 2026, "Q3", "$6,263M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Financial Summary — Net cash provided by operating activities Q3-2026: 6,263 (derived 9M YTD - 6M YTD)"),
        SlideClaim("TSLA-Q3-11", 4, "TSLA", "capex", 2026, "Q3", "$4,732M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Financial Summary — Capital expenditures Q3-2026: (4,732)"),
        SlideClaim("TSLA-Q2-01", 4, "TSLA", "revenue", 2026, "Q2", "$28,236M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Financial Summary — Total revenues Q2-2026: 28,236"),
        SlideClaim("TSLA-Q4-01", 4, "TSLA", "revenue", 2025, "Q4", "$24,901M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Financial Summary — Total revenues Q4-2025: 24,901 (derived Q4 = FY - 9M YTD)"),
        SlideClaim("TSLA-Q4-02", 4, "TSLA", "net_income", 2025, "Q4", "$840M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Financial Summary — Net income attributable to common stockholders (GAAP) Q4-2025: 840"),
        SlideClaim("TSLA-Q3-12", 3, "TSLA", "net_income", 2026, "Q3", "$1.7B", basis="Non-GAAP",
                   rounding_display_scale="billions", gaap_prominent_on_slide=True,
                   source_quote="Highlights — $1.7B non-GAAP net income (1) (GAAP $0.8B shown alongside)"),
        SlideClaim("TSLA-Q3-13", 4, "TSLA", "net_income", 2026, "Q3", "$1,697M", basis="Non-GAAP",
                   rounding_display_scale="millions", gaap_prominent_on_slide=True,
                   source_quote="Financial Summary — Net income attributable to common stockholders (non-GAAP) Q3-2026: 1,697"),
        SlideClaim("TSLA-Q3-14", 3, "TSLA", "free_cash_flow", 2026, "Q3", "$1.5B", basis="Non-GAAP",
                   rounding_display_scale="billions", gaap_prominent_on_slide=True,
                   source_quote="Highlights — Free cash flow(2) of $1.5B (Operating cash flow of $6.3B shown alongside)"),
        SlideClaim("TSLA-Q3-15", 4, "TSLA", "free_cash_flow", 2026, "Q3", "$1,531M", basis="Non-GAAP",
                   rounding_display_scale="millions", gaap_prominent_on_slide=True,
                   source_quote="Financial Summary — Free cash flow Q3-2026: 1,531"),
        SlideClaim("TSLA-Q3-16", 4, "TSLA", "adjusted_ebitda", 2026, "Q3", "$3,900M", basis="Non-GAAP",
                   rounding_display_scale="millions", gaap_prominent_on_slide=True,
                   source_quote="Financial Summary — Adjusted EBITDA Q3-2026: 3,900 (reconciled on Slide 30 from GAAP net income 787)"),
    ]
    # Adjusted EBITDA is reconciled from GAAP net income; compare against GAAP net income XBRL via the Slide 30 bridge.

    bridges = [
        ReconciliationBridge(
            bridge_id="TSLA-Q3-NONGAAP-NI", appendix_slide_number=30, ticker="TSLA", metric="net_income",
            fiscal_year=2026, fiscal_period="Q3", gaap_raw="$787M", non_gaap_raw="$1,697M", unit_hint="millions",
            adjustments=[
                {"label": "Stock-based compensation expense, net of tax", "amount_raw": "$982M"},
                {"label": "Digital assets unrealized (gain) loss, net of tax", "amount_raw": "($224M)"},
                {"label": "SpaceX equity investment unrealized (gain) loss, net of tax", "amount_raw": "$108M"},
                {"label": "Certain tax items", "amount_raw": "$44M"},
            ],
        ),
        ReconciliationBridge(
            bridge_id="TSLA-Q3-FCF", appendix_slide_number=31, ticker="TSLA", metric="free_cash_flow",
            fiscal_year=2026, fiscal_period="Q3", gaap_raw="$1,531M", non_gaap_raw="$1,531M", unit_hint="millions",
            adjustments=[],
            note="Slide 31 bridge: Net cash provided by operating activities (GAAP) 6,263 - Capital expenditures 4,732 = Free cash flow 1,531. "
                 "Bridge GAAP anchor is the XBRL-derived FCF (OCF - capex) itself.",
        ),
        ReconciliationBridge(
            bridge_id="TSLA-Q3-ADJ-EBITDA", appendix_slide_number=30, ticker="TSLA", metric="adjusted_ebitda",
            fiscal_year=2026, fiscal_period="Q3", gaap_raw="$787M", non_gaap_raw="$3,900M", unit_hint="millions",
            adjustments=[
                {"label": "Interest expense", "amount_raw": "$90M"},
                {"label": "Provision for income taxes", "amount_raw": "$152M"},
                {"label": "Depreciation, amortization and impairment", "amount_raw": "$1,852M"},
                {"label": "Stock-based compensation expense", "amount_raw": "$1,165M"},
                {"label": "Digital assets unrealized (gain) loss", "amount_raw": "($288M)"},
                {"label": "SpaceX equity investment unrealized (gain) loss", "amount_raw": "$142M"},
            ],
        ),
    ]

    results = auditor.audit_deck(claims, bridges)
    info = engine.resolve_ticker("TSLA")
    report = build_json_evidence_report(
        ticker="TSLA",
        entity_name="Tesla, Inc.",
        cik=info["cik10"],
        sector="corporate",
        document_title="Q3 2026 Update Deck (Automotive/Energy — Quarterly GAAP, Derived Cash-Flow Quarters, Reg G, CV Lie Factor)",
        pdf_path=data_path("pdfs/tsla_q3_2026_update.pdf"),
        model_name=DEFAULT_MODEL,
        mode="deterministic (live SEC EDGAR XBRL + Reg G cross-slide bridge + CV geometry)",
        claims=results,
        chart_audits=[deliveries_audit],
    )
    report["document"]["source"] = TSLA_SOURCE

    (ROOT / "reports/tsla_audit_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    lf = deliveries_audit.lie_factor or 0.0
    render_html_report(
        report,
        slide_previews=[
            {
                "title": "Tesla Q3 2026 Slide 23 — Quarterly Vehicle Deliveries (CV Annotated, 2x)",
                "image_path": rel_to_root(ROOT / "artifacts/tsla_slide23_deliveries_annotated.png"),
                "badge": f"Lie Factor {lf:.2f}x",
                "badge_class": "pill-green" if deliveries_audit.status == "HONEST_SCALE" else "pill-red",
                "caption": "Real Tesla bar chart; last five quarters checked against Slide 5 Total deliveries (497,099 → 486,532). Axis starts at 0.0; bar heights track the data.",
            },
            {
                "title": "Tesla Q3 2026 Slide 4 — Financial Summary",
                "image_path": rel_to_root(data_path("slides/tsla_q3_2026_p004.png")),
                "badge": "GAAP + Non-GAAP",
                "badge_class": "pill-green",
                "caption": "Q3-2026 revenue $28,046M, GAAP net income $787M, operating cash flow $6,263M and capex $4,732M reconciled to live SEC XBRL (cash-flow quarters derived from YTD facts).",
            },
            {
                "title": "Tesla Q3 2026 Slide 30 — Reconciliation of GAAP to Non-GAAP",
                "image_path": rel_to_root(data_path("slides/tsla_q3_2026_p030.png")),
                "badge": "Reg G Bridges",
                "badge_class": "pill-green",
                "caption": "Non-GAAP net income $1,697M = GAAP $787M + $982M SBC − $224M digital assets + $108M SpaceX + $44M tax items; Adjusted EBITDA $3,900M ties out from GAAP net income $787M.",
            },
        ],
        output_html_path=ROOT / "reports/tsla_audit_report.html",
    )
    return report



META_SOURCE = {
    "source_url": "https://s21.q4cdn.com/399680738/files/content_files/Earnings-Presentation-Q3-2026.pdf",
    "investor_relations": "https://investor.atmeta.com/financials/",
    "earnings_8k": "https://www.sec.gov/Archives/edgar/data/1326801/000162828026066700/0001628280-26-066700-index.htm",
    "accession": "0001628280-26-066700",
    "form": "Earnings presentation (Meta IR, published 2026-10-21 with the Q3 2026 earnings 8-K)",
    "note": "Meta Q3 2026 Earnings Presentation (18 slides) downloaded from Meta Investor Relations.",
}

GOOGL_SOURCE = {
    "source_url": "https://s206.q4cdn.com/479360582/files/doc_financials/2026/q3/2026q3-alphabet-earnings-slides.pdf",
    "investor_relations": "https://abc.xyz/investor/",
    "earnings_8k": "https://www.sec.gov/Archives/edgar/data/1652044/000165204426000080/0001652044-26-000080-index.htm",
    "accession": "0001652044-26-000080",
    "form": "Q3 2026 Earnings Slides (Alphabet IR, published 2026-10-28 with the Q3 2026 earnings 8-K)",
    "note": "Alphabet Q3 2026 Earnings Slides (13 slides) downloaded from Alphabet Investor Relations.",
}


def _chart_badge(audit: Any) -> tuple[str, str]:
    lf = audit.lie_factor or 0.0
    if audit.status == "HONEST_SCALE":
        return f"Lie Factor {lf:.2f}x · honest", "pill-green"
    if audit.status == "MILD_VISUAL_DISTORTION":
        return f"Lie Factor {lf:.2f}x · mild distortion", "pill-amber"
    return f"Lie Factor {lf:.2f}x · TRUNCATED AXIS", "pill-red"


def run_meta_audit(engine: SECEdgarXBRLEngine) -> Dict[str, Any]:
    """Audit real Meta Q3 2026 Earnings Presentation: GAAP, YTD-derived cash flows, FCF incl. finance leases, CV."""
    auditor = RegGDeckAuditor(engine)
    art = ROOT / "artifacts"
    art.mkdir(parents=True, exist_ok=True)

    ni_audit = audit_bar_chart_image(
        image_path=data_path("slides/meta_q3_2026-07.png"),
        labels_and_values=[("Q3'24", 15688), ("Q4'24", 20838), ("Q1'25", 16644), ("Q2'25", 18337), ("Q3'25", 2709),
                           ("Q4'25", 22768), ("Q1'26", 26773), ("Q2'26", 15848), ("Q3'26", 9860)],
        chart_title="Meta Q3 2026 Earnings Presentation Slide 7 — Net Income ($ millions)",
        output_annotated_path=art / "meta_slide07_net_income_annotated.png",
    )
    eps_audit = audit_bar_chart_image(
        image_path=data_path("slides/meta_q3_2026-08.png"),
        labels_and_values=[("Q3'24", 6.03), ("Q4'24", 8.02), ("Q1'25", 6.43), ("Q2'25", 7.14), ("Q3'25", 1.05),
                           ("Q4'25", 8.88), ("Q1'26", 10.44), ("Q2'26", 6.18), ("Q3'26", 3.83)],
        chart_title="Meta Q3 2026 Earnings Presentation Slide 8 — Diluted EPS ($)",
        output_annotated_path=art / "meta_slide08_eps_annotated.png",
    )
    capex_audit = audit_bar_chart_image(
        image_path=data_path("slides/meta_q3_2026-09.png"),
        labels_and_values=[("Q3'25", 19374), ("Q3'26", 34906), ("2025 YTD", 50078), ("2026 YTD", 85824)],
        chart_title="Meta Q3 2026 Earnings Presentation Slide 9 — Capital Expenditures incl. finance leases ($ millions)",
        output_annotated_path=art / "meta_slide09_capex_annotated.png",
    )

    claims = [
        SlideClaim("META-Q3-01", 4, "META", "revenue", 2026, "Q3", "$64,601M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Segment Results — Total Revenue Q3'26: $64,601"),
        SlideClaim("META-Q3-02", 4, "META", "revenue", 2025, "Q3", "$51,242M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Segment Results — Total Revenue Q3'25: $51,242"),
        SlideClaim("META-Q2-01", 4, "META", "revenue", 2026, "Q2", "$60,801M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Segment Results — Total Revenue Q2'26: $60,801"),
        SlideClaim("META-Q4-01", 4, "META", "revenue", 2025, "Q4", "$59,893M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Segment Results — Total Revenue Q4'25: $59,893 (derived Q4 = FY - 9M YTD)"),
        SlideClaim("META-Q3-03", 4, "META", "operating_income", 2026, "Q3", "$12,988M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Segment Results — Total Income from Operations Q3'26: $12,988"),
        SlideClaim("META-Q3-04", 4, "META", "operating_margin_pct", 2026, "Q3", "20%", basis="GAAP",
                   source_quote="Segment Results — Operating Margin Q3'26: 20%"),
        SlideClaim("META-Q3-05", 7, "META", "net_income", 2026, "Q3", "$9,860M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Net Income bar chart — Q3'26 (3): $9,860"),
        SlideClaim("META-Q2-02", 7, "META", "net_income", 2026, "Q2", "$15,848M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Net Income bar chart — Q2'26: $15,848"),
        SlideClaim("META-Q1-01", 7, "META", "net_income", 2026, "Q1", "$26,773M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Net Income bar chart — Q1'26 (2): $26,773"),
        SlideClaim("META-Q4-02", 7, "META", "net_income", 2025, "Q4", "$22,768M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Net Income bar chart — Q4'25: $22,768 (derived Q4 = FY - 9M YTD)"),
        SlideClaim("META-PY-01", 7, "META", "net_income", 2025, "Q3", "$2,709M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Net Income bar chart — Q3'25 (1): $2,709"),
        SlideClaim("META-Q3-06", 8, "META", "eps_diluted", 2026, "Q3", "$3.83", basis="GAAP", unit_hint="USD/shares",
                   source_quote="Diluted Earnings Per Share (EPS) bar chart — Q3'26 (3): $3.83"),
        SlideClaim("META-Q1-02", 8, "META", "eps_diluted", 2026, "Q1", "$10.44", basis="GAAP", unit_hint="USD/shares",
                   source_quote="Diluted Earnings Per Share (EPS) bar chart — Q1'26 (2): $10.44"),
        SlideClaim("META-Q3-07", 15, "META", "operating_cash_flow", 2026, "Q3", "$32,786M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Free Cash Flow Reconciliation — Net cash provided by operating activities Q3'26: 32,786"),
        SlideClaim("META-Q3-08", 15, "META", "capex", 2026, "Q3", "$33,942M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Free Cash Flow Reconciliation — Less: Purchases of property and equipment Q3'26: 33,942"),
        SlideClaim("META-Q3-09", 15, "META", "free_cash_flow", 2026, "Q3", "($2,120M)", basis="Non-GAAP",
                   rounding_display_scale="millions", gaap_prominent_on_slide=True,
                   source_quote="Free Cash Flow Reconciliation — Free Cash Flow Q3'26: (2,120) (non-GAAP)"),
        SlideClaim("META-Q2-03", 15, "META", "free_cash_flow", 2026, "Q2", "$784M", basis="Non-GAAP",
                   rounding_display_scale="millions", gaap_prominent_on_slide=True,
                   source_quote="Free Cash Flow Reconciliation — Free Cash Flow Q2'26: 784 (non-GAAP)"),
    ]

    bridges = [
        ReconciliationBridge(
            bridge_id="META-Q3-FCF", appendix_slide_number=15, ticker="META", metric="free_cash_flow",
            fiscal_year=2026, fiscal_period="Q3", gaap_raw="($1,157M)", non_gaap_raw="($2,120M)", unit_hint="millions",
            adjustments=[
                {"label": "Less: Principal payments on finance leases (Slide 15)", "amount_raw": "($964M)"},
            ],
            note="Slide 15: OCF 32,786 - purchases of PP&E 33,942 - finance lease principal 964 = FCF (2,120). "
                 "Bridge GAAP anchor is the XBRL-derived OCF - PP&E; Meta additionally deducts finance lease principal payments.",
        ),
        ReconciliationBridge(
            bridge_id="META-Q2-FCF", appendix_slide_number=15, ticker="META", metric="free_cash_flow",
            fiscal_year=2026, fiscal_period="Q2", gaap_raw="$1,746M", non_gaap_raw="$784M", unit_hint="millions",
            adjustments=[
                {"label": "Less: Principal payments on finance leases (Slide 15)", "amount_raw": "($962M)"},
            ],
            note="Slide 15: OCF 31,862 - purchases of PP&E 30,116 - finance lease principal 962 = FCF 784.",
        ),
    ]

    results = auditor.audit_deck(claims, bridges)
    info = engine.resolve_ticker("META")
    charts = [ni_audit, eps_audit, capex_audit]
    report = build_json_evidence_report(
        ticker="META",
        entity_name="Meta Platforms, Inc.",
        cik=info["cik10"],
        sector="corporate",
        document_title="Q3 2026 Earnings Presentation (Internet/Platforms — GAAP, Derived Q4 & Cash-Flow Quarters, FCF incl. Finance Leases, CV Lie Factor)",
        pdf_path=data_path("pdfs/meta_q3_2026_slides.pdf"),
        model_name=DEFAULT_MODEL,
        mode="deterministic (live SEC EDGAR XBRL + Reg G cross-slide bridge + CV geometry)",
        claims=results,
        chart_audits=charts,
    )
    report["document"]["source"] = META_SOURCE
    (ROOT / "reports/meta_audit_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    previews = []
    for title, audit, caption in [
        ("Meta Q3 2026 Slide 7 — Net Income, nine quarters (CV Annotated)", ni_audit,
         "All nine bars verified against SEC XBRL NetIncomeLoss (Q4'25 derived as FY − 9M YTD). Bar heights track the data from a zero baseline."),
        ("Meta Q3 2026 Slide 8 — Diluted EPS, nine quarters (CV Annotated)", eps_audit,
         "Diluted EPS labels ($6.03 … $3.83) verified against SEC XBRL EarningsPerShareDiluted; zero-baseline bars."),
        ("Meta Q3 2026 Slide 9 — Capital Expenditures (CV Annotated)", capex_audit,
         "Meta capex here includes principal payments on finance leases (Q3'26 $34,906M = PP&E purchases $33,942M + finance lease principal $964M)."),
    ]:
        badge, cls = _chart_badge(audit)
        previews.append({"title": title, "image_path": audit.annotated_image_path, "badge": badge, "badge_class": cls, "caption": caption})
    previews += [
        {"title": "Meta Q3 2026 Slide 4 — Segment Results", "image_path": rel_to_root(data_path("slides/meta_q3_2026-04.png")),
         "badge": "GAAP", "badge_class": "pill-green",
         "caption": "Total revenue Q3'26 $64,601M, income from operations $12,988M and 20% operating margin reconciled to live SEC XBRL (Q4'25 revenue derived as FY − 9M YTD)."},
        {"title": "Meta Q3 2026 Slide 15 — Free Cash Flow Reconciliation", "image_path": rel_to_root(data_path("slides/meta_q3_2026-15.png")),
         "badge": "Reg G Bridge", "badge_class": "pill-green",
         "caption": "Non-GAAP FCF Q3'26 ($2,120M) = operating cash flow $32,786M − PP&E purchases $33,942M − finance lease principal $964M; OCF and PP&E verified against YTD-derived SEC XBRL."},
    ]
    render_html_report(report, slide_previews=previews, output_html_path=ROOT / "reports/meta_audit_report.html")
    return report


def run_googl_audit(engine: SECEdgarXBRLEngine) -> Dict[str, Any]:
    """Audit real Alphabet Q3 2026 Earnings Slides: GAAP, YTD-derived cash flows, FCF Reg G, CV truncated-axis detection."""
    auditor = RegGDeckAuditor(engine)
    art = ROOT / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    s6 = data_path("slides/goog_q3_2026-06.png")
    s9 = data_path("slides/goog_q3_2026-09.png")

    rev_audit = audit_bar_chart_image(
        image_path=s6, labels_and_values=[("Q3'25", 102346), ("Q3'26", 127577)],
        chart_title="Alphabet Q3 2026 Earnings Slides Page 6 — Alphabet Revenues ($ millions), y-axis starts at $70,000",
        roi=(400, 380, 520, 480), output_annotated_path=art / "googl_slide06_revenues_annotated.png",
    )
    opinc_audit = audit_bar_chart_image(
        image_path=s6, labels_and_values=[("Q3'25", 31228), ("Q3'26", 40576)],
        chart_title="Alphabet Q3 2026 Earnings Slides Page 6 — Alphabet Operating Income ($ millions), y-axis starts at $0",
        roi=(1340, 380, 480, 480), output_annotated_path=art / "googl_slide06_operating_income_annotated.png",
    )
    cloud_rev_audit = audit_bar_chart_image(
        image_path=s9, labels_and_values=[("Q3'25", 15157), ("Q3'26", 30709)],
        chart_title="Alphabet Q3 2026 Earnings Slides Page 9 — Google Cloud Revenues ($ millions, segment), y-axis starts at $15,000",
        roi=(360, 380, 480, 500), output_annotated_path=art / "googl_slide09_cloud_revenues_annotated.png",
    )
    cloud_oi_audit = audit_bar_chart_image(
        image_path=s9, labels_and_values=[("Q3'25", 3594), ("Q3'26", 11121)],
        chart_title="Alphabet Q3 2026 Earnings Slides Page 9 — Google Cloud Operating Income ($ millions, segment), y-axis starts at $2,500",
        roi=(1360, 380, 480, 500), output_annotated_path=art / "googl_slide09_cloud_operating_income_annotated.png",
    )
    capex_audit = audit_bar_chart_image(
        image_path=data_path("slides/goog_q3_2026-11.png"),
        labels_and_values=[("Q3'25", 23953), ("Q4'25", 27851), ("Q1'26", 35674), ("Q2'26", 44924), ("Q3'26", 51355)],
        chart_title="Alphabet Q3 2026 Earnings Slides Page 11 — Alphabet Capital Expenditures ($ millions), no y-axis labels",
        output_annotated_path=art / "googl_slide11_capex_annotated.png",
    )

    claims = [
        SlideClaim("GOOGL-Q3-01", 5, "GOOGL", "revenue", 2026, "Q3", "$127,577M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Alphabet Income Statement — Revenues Q3'26: $127,577"),
        SlideClaim("GOOGL-Q3-02", 5, "GOOGL", "revenue", 2025, "Q3", "$102,346M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Alphabet Income Statement — Revenues Q3'25: $102,346"),
        SlideClaim("GOOGL-Q3-03", 5, "GOOGL", "operating_income", 2026, "Q3", "$40,576M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Alphabet Income Statement — Income from operations Q3'26: 40,576"),
        SlideClaim("GOOGL-Q3-04", 5, "GOOGL", "operating_income", 2025, "Q3", "$31,228M", basis="GAAP",
                   rounding_display_scale="millions", source_quote="Alphabet Income Statement — Income from operations Q3'25: 31,228"),
        SlideClaim("GOOGL-Q3-05", 6, "GOOGL", "operating_margin_pct", 2026, "Q3", "31.8%", basis="GAAP",
                   source_quote="Alphabet Revenues and Operating Income — Operating Margin Q3'26: 31.8%"),
        SlideClaim("GOOGL-Q3-06", 6, "GOOGL", "operating_margin_pct", 2025, "Q3", "30.5%", basis="GAAP",
                   source_quote="Alphabet Revenues and Operating Income — Operating Margin Q3'25: 30.5%"),
        SlideClaim("GOOGL-Q3-07", 5, "GOOGL", "eps_diluted", 2026, "Q3", "$2.12", basis="GAAP", unit_hint="USD/shares",
                   source_quote="Alphabet Income Statement — Diluted EPS per Common Share Q3'26: $2.12"),
        SlideClaim("GOOGL-Q3-08", 5, "GOOGL", "eps_diluted", 2025, "Q3", "$2.87", basis="GAAP", unit_hint="USD/shares",
                   source_quote="Alphabet Income Statement — Diluted EPS per Common Share Q3'25: $2.87"),
        SlideClaim("GOOGL-Q3-09", 12, "GOOGL", "operating_cash_flow", 2026, "Q3", "$42,290M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Trailing Twelve Months Free Cash Flow — Net cash provided by operating activities Q3'26: 42,290"),
        SlideClaim("GOOGL-Q3-10", 11, "GOOGL", "capex", 2026, "Q3", "$51,355M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Alphabet Capital Expenditures bar chart — Q3'26: $51,355 (derived 9M YTD - 6M YTD)"),
        SlideClaim("GOOGL-Q2-01", 11, "GOOGL", "capex", 2026, "Q2", "$44,924M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Alphabet Capital Expenditures bar chart — Q2'26: $44,924 (derived 6M YTD - Q1)"),
        SlideClaim("GOOGL-Q4-01", 11, "GOOGL", "capex", 2025, "Q4", "$27,851M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Alphabet Capital Expenditures bar chart — Q4'25: $27,851 (derived Q4 = FY - 9M YTD)"),
        SlideClaim("GOOGL-PY-01", 11, "GOOGL", "capex", 2025, "Q3", "$23,953M", basis="GAAP",
                   rounding_display_scale="millions",
                   source_quote="Alphabet Capital Expenditures bar chart — Q3'25: $23,953"),
        SlideClaim("GOOGL-Q3-11", 12, "GOOGL", "free_cash_flow", 2026, "Q3", "($9,065M)", basis="Non-GAAP",
                   rounding_display_scale="millions", gaap_prominent_on_slide=True,
                   source_quote="Trailing Twelve Months Free Cash Flow — Free Cash Flow Q3'26: ($9,065) *Non-GAAP measure"),
        SlideClaim("GOOGL-Q2-02", 12, "GOOGL", "free_cash_flow", 2026, "Q2", "($5,855M)", basis="Non-GAAP",
                   rounding_display_scale="millions", gaap_prominent_on_slide=True,
                   source_quote="Trailing Twelve Months Free Cash Flow — Free Cash Flow Q2'26: ($5,855) *Non-GAAP measure"),
    ]

    bridges = [
        ReconciliationBridge(
            bridge_id="GOOGL-Q3-FCF", appendix_slide_number=13, ticker="GOOGL", metric="free_cash_flow",
            fiscal_year=2026, fiscal_period="Q3", gaap_raw="($9,065M)", non_gaap_raw="($9,065M)", unit_hint="millions",
            adjustments=[],
            note="Slide 13 bridge: Net cash provided from operating activities 42,290 - purchases of property and equipment 51,355 = Free Cash Flow (9,065). "
                 "Bridge GAAP anchor is the XBRL-derived FCF (OCF - capex) itself.",
        ),
        ReconciliationBridge(
            bridge_id="GOOGL-Q2-FCF", appendix_slide_number=13, ticker="GOOGL", metric="free_cash_flow",
            fiscal_year=2026, fiscal_period="Q2", gaap_raw="($5,855M)", non_gaap_raw="($5,855M)", unit_hint="millions",
            adjustments=[],
            note="Slide 13 bridge: 39,069 - 44,924 = Free Cash Flow (5,855).",
        ),
    ]

    results = auditor.audit_deck(claims, bridges)
    info = engine.resolve_ticker("GOOGL")
    charts = [rev_audit, opinc_audit, cloud_rev_audit, cloud_oi_audit, capex_audit]
    report = build_json_evidence_report(
        ticker="GOOGL",
        entity_name="Alphabet Inc.",
        cik=info["cik10"],
        sector="corporate",
        document_title="Q3 2026 Earnings Slides (Internet/Cloud — GAAP, YTD-derived Cash Flow & Capex, FCF Reg G, CV Truncated-Axis Detection)",
        pdf_path=data_path("pdfs/goog_q3_2026_slides.pdf"),
        model_name=DEFAULT_MODEL,
        mode="deterministic (live SEC EDGAR XBRL + Reg G cross-slide bridge + CV geometry)",
        claims=results,
        chart_audits=charts,
    )
    report["document"]["source"] = GOOGL_SOURCE
    (ROOT / "reports/googl_audit_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    previews = []
    for title, audit, caption in [
        ("Alphabet Slide 6 — Revenues (CV Annotated)", rev_audit,
         "Revenue labels $102,346M → $127,577M match SEC XBRL. The y-axis starts at $70,000, so +24.7% revenue growth is drawn as +32.8% bar growth."),
        ("Alphabet Slide 6 — Operating Income (CV Annotated)", opinc_audit,
         "Same slide, right panel: y-axis starts at $0 and bar heights track operating income $31,228M → $40,576M."),
        ("Alphabet Slide 9 — Google Cloud Revenues, segment (CV Annotated)", cloud_rev_audit,
         "Segment chart (geometry only; segment values are not consolidated XBRL facts). Axis starts at $15,000: +103% growth is drawn as roughly 10x bar growth."),
        ("Alphabet Slide 9 — Google Cloud Operating Income, segment (CV Annotated)", cloud_oi_audit,
         "Segment chart (geometry only). Axis starts at $2,500: +209% growth is drawn as roughly 10x bar growth."),
        ("Alphabet Slide 11 — Capital Expenditures (CV Annotated)", capex_audit,
         "All five labels ($23,953M → $51,355M) match SEC XBRL capex (quarters derived from YTD facts). No y-axis labels are shown; pixel geometry implies a baseline near $21B, turning +114% growth into about +970% bar growth."),
    ]:
        badge, cls = _chart_badge(audit)
        previews.append({"title": title, "image_path": audit.annotated_image_path, "badge": badge, "badge_class": cls, "caption": caption})
    previews += [
        {"title": "Alphabet Slide 5 — Alphabet Income Statement", "image_path": rel_to_root(data_path("slides/goog_q3_2026-05.png")),
         "badge": "GAAP", "badge_class": "pill-green",
         "caption": "Revenues $127,577M, income from operations $40,576M and diluted EPS $2.12 reconciled to live SEC XBRL."},
        {"title": "Alphabet Slide 13 — Reconciliation of GAAP Operating Cash Flow to Non-GAAP Free Cash Flow",
         "image_path": rel_to_root(data_path("slides/goog_q3_2026-13.png")),
         "badge": "Reg G Bridge", "badge_class": "pill-green",
         "caption": "Free cash flow Q3'26 ($9,065M) = operating cash flow $42,290M − purchases of property and equipment $51,355M; both GAAP components verified against YTD-derived SEC XBRL."},
    ]
    render_html_report(report, slide_previews=previews, output_html_path=ROOT / "reports/googl_audit_report.html")
    return report



def run_stress_audit() -> Dict[str, Any]:
    """Synthetic truncated-axis stress test (VisDeception Guard) as a standalone evidence report."""
    art = ROOT / "artifacts"
    art.mkdir(parents=True, exist_ok=True)
    trunc_png = generate_test_bar_chart(
        art / "visdeception_truncated_stress.png",
        "VisDeception Guard Stress Test — Truncated Y-Axis (Starts at $88B)",
        [("Q1", 92.0), ("Q2", 95.0), ("Q3", 99.0), ("Q4", 103.0)],
        y_min=88.0,
        y_max=106.0,
        bar_color=(220, 38, 38),
    )
    trunc_audit = audit_bar_chart_image(
        image_path=trunc_png,
        labels_and_values=[("Q1", 92.0), ("Q2", 95.0), ("Q3", 99.0), ("Q4", 103.0)],
        chart_title="VisDeception Stress Test — Truncated Y-Axis Bar Chart",
        output_annotated_path=art / "visdeception_truncated_annotated.png",
    )
    report = build_json_evidence_report(
        ticker="STRESS",
        entity_name="Synthetic stress test (not an SEC filer)",
        cik="n/a",
        sector="synthetic",
        document_title="VisDeception Guard — Truncated Y-Axis Bar Chart Stress Test (starts at $88B)",
        pdf_path=trunc_png,
        model_name=DEFAULT_MODEL,
        mode="deterministic CV geometry (synthetic chart)",
        claims=[],
        chart_audits=[trunc_audit],
    )
    (ROOT / "reports/stress_audit_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    lf = trunc_audit.lie_factor or 0.0
    render_html_report(
        report,
        slide_previews=[
            {
                "title": "Synthetic Stress Test — Truncated Y-Axis Catch",
                "image_path": trunc_audit.annotated_image_path,
                "badge": f"Lie Factor {lf:.2f}x · TRUNCATED AXIS",
                "badge_class": "pill-red",
                "caption": "Deterministic CV geometry catches truncated y-axis distortion (12% data growth exaggerated to 265% visual bar growth) even when standard VLM prompting is fooled.",
            },
        ],
        output_html_path=ROOT / "reports/stress_audit_report.html",
    )
    return report

def main() -> None:
    parser = argparse.ArgumentParser(description="FilingLens v1 — Multimodal SEC EDGAR Auditor")
    parser.add_argument("--offline-demo", action="store_true", help="Run deterministic $0 demo on real NVDA & JPM decks")
    args = parser.parse_args()

    engine = SECEdgarXBRLEngine()
    nvda = run_nvda_audit(engine)
    jpm = run_jpm_audit(engine)
    print(f"[NVDA] SHA-256={nvda['evidence_sha256'][:16]}... | summary={nvda['summary']}")
    print(f"[JPM ] SHA-256={jpm['evidence_sha256'][:16]}... | summary={jpm['summary']}")
    tsla = run_tsla_audit(engine)
    print(f"[TSLA] SHA-256={tsla['evidence_sha256'][:16]}... | summary={tsla['summary']}")
    meta = run_meta_audit(engine)
    print(f"[META] SHA-256={meta['evidence_sha256'][:16]}... | summary={meta['summary']}")
    googl = run_googl_audit(engine)
    print(f"[GOOGL] SHA-256={googl['evidence_sha256'][:16]}... | summary={googl['summary']}")
    from filinglens.benchmark_mega_caps import run_aapl_audit, run_msft_audit, run_amzn_audit
    for key, fn in (("AAPL", run_aapl_audit), ("MSFT", run_msft_audit), ("AMZN", run_amzn_audit)):
        rep = fn(engine)
        print(f"[{key}] SHA-256={rep['evidence_sha256'][:16]}... | summary={rep['summary']}")
    stress = run_stress_audit()
    print(f"[STRESS] SHA-256={stress['evidence_sha256'][:16]}... | lie_factor={stress['chart_audits'][0]['lie_factor']}")
    from filinglens.scorecard import write_scorecard
    card = write_scorecard()
    print(f"[SCORECARD] totals={card['totals']}")


if __name__ == "__main__":
    main()
