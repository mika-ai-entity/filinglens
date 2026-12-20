"""Tests for Cross-Slide Reg G Auditor, Nemotron VL Adapter, and End-to-End HTML/SHA-256 Determinism."""

from __future__ import annotations

from pathlib import Path

import pytest

from filinglens.paths import data_path
from filinglens.html_report import build_json_evidence_report, render_html_report
from filinglens.nemotron_client import DEFAULT_MODEL, NemotronVLClient
from filinglens.reg_g_auditor import ReconciliationBridge, RegGDeckAuditor, SlideClaim
from filinglens.xbrl_engine import SECEdgarXBRLEngine


@pytest.fixture(scope="module")
def auditor() -> RegGDeckAuditor:
    return RegGDeckAuditor(SECEdgarXBRLEngine())


def test_reconciled_non_gaap_and_unreconciled_and_discrepancy(auditor: RegGDeckAuditor) -> None:
    claims = [
        # Compliant JPM 4Q25 Managed Revenue with Slide 8 FTE bridge + GAAP prominent
        SlideClaim(
            claim_id="C1",
            slide_number=3,
            ticker="JPM",
            metric="revenue",
            fiscal_year=2025,
            fiscal_period="Q4",
            claimed_raw="$46,767M",
            basis="Non-GAAP",
            gaap_prominent_on_slide=True,
        ),
        # Unreconciled Non-GAAP claim (no bridge provided for NVDA FY26 operating_income)
        SlideClaim(
            claim_id="C2",
            slide_number=4,
            ticker="NVDA",
            metric="operating_income",
            fiscal_year=2026,
            fiscal_period="FY",
            claimed_raw="$145,000M",
            basis="Non-GAAP",
            gaap_prominent_on_slide=False,
        ),
        # Material GAAP discrepancy
        SlideClaim(
            claim_id="C3",
            slide_number=5,
            ticker="NVDA",
            metric="revenue",
            fiscal_year=2026,
            fiscal_period="FY",
            claimed_raw="$250,000M",
            basis="GAAP",
        ),
    ]
    bridges = [
        ReconciliationBridge(
            bridge_id="B1",
            appendix_slide_number=8,
            ticker="JPM",
            metric="revenue",
            fiscal_year=2025,
            fiscal_period="Q4",
            gaap_raw="$45,798M",
            non_gaap_raw="$46,767M",
            adjustments=[{"label": "FTE adjustments", "amount_raw": "$969M"}],
        )
    ]

    res = auditor.audit_deck(claims, bridges)
    assert res[0].verdict == "VERIFIED_NON_GAAP_RECONCILED"
    assert res[0].reg_g_bridge_slide == 8
    assert res[0].reg_g_gaap_prominent is True

    assert res[1].verdict == "NON_GAAP_UNRECONCILED_GAP"
    assert res[1].reg_g_gaap_prominent is False

    assert res[2].verdict == "DISCREPANCY"


def test_nemotron_payload_schema_and_tools() -> None:
    client = NemotronVLClient()
    slide = data_path("slides/nvda_ndr_p06_1080p.png")
    payload = client.build_extraction_payload("NVDA", [slide], include_tools=True)
    assert payload["model"] == DEFAULT_MODEL
    assert payload["response_format"]["type"] == "json_schema"
    tool_names = [t["function"]["name"] for t in payload["tools"]]
    assert "lookup_sec_xbrl" in tool_names
    assert "measure_chart_lie_factor" in tool_names


def test_html_report_and_sha256_determinism(auditor: RegGDeckAuditor, tmp_path: Path) -> None:
    claims = [
        SlideClaim(
            claim_id="DET-1",
            slide_number=1,
            ticker="NVDA",
            metric="revenue",
            fiscal_year=2026,
            fiscal_period="FY",
            claimed_raw="$215,938M",
            basis="GAAP",
        )
    ]
    audited = auditor.audit_deck(claims)
    pdf = data_path("pdfs/nvda_2026_ndr.pdf")

    r1 = build_json_evidence_report(
        ticker="NVDA",
        entity_name="NVIDIA CORP",
        cik="0001045810",
        sector="corporate",
        document_title="Determinism Test",
        pdf_path=pdf,
        model_name=DEFAULT_MODEL,
        mode="offline-demo",
        claims=audited,
        chart_audits=[],
    )
    r2 = build_json_evidence_report(
        ticker="NVDA",
        entity_name="NVIDIA CORP",
        cik="0001045810",
        sector="corporate",
        document_title="Determinism Test",
        pdf_path=pdf,
        model_name=DEFAULT_MODEL,
        mode="offline-demo",
        claims=audited,
        chart_audits=[],
    )
    assert r1["evidence_sha256"] == r2["evidence_sha256"]
    assert len(r1["evidence_sha256"]) == 64

    out_html = render_html_report(r1, [], tmp_path / "det.html")
    content = out_html.read_text(encoding="utf-8")
    assert r1["evidence_sha256"] in content
    assert "https://www.sec.gov/Archives/edgar/data/" in content
