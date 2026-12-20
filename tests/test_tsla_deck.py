"""Third real deck: Tesla Q3 2026 Update — live XBRL, YTD-derived cash flows, Reg G, CV Lie Factor."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from filinglens.paths import data_path
from filinglens.cli import run_tsla_audit
from filinglens.xbrl_engine import SECEdgarXBRLEngine

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def engine() -> SECEdgarXBRLEngine:
    return SECEdgarXBRLEngine()


def test_tsla_deck_is_real_image_deck() -> None:
    pdf = data_path("pdfs/tsla_q3_2026_update.pdf")
    assert pdf.exists()
    assert pdf.read_bytes().startswith(b"%PDF")
    out = subprocess.run(["pdfimages", "-list", str(pdf)], capture_output=True, text=True).stdout
    images = [ln for ln in out.splitlines()[2:] if ln.strip()]
    assert len(images) >= 30


def test_ytd_derived_cash_flow_quarters(engine: SECEdgarXBRLEngine) -> None:
    ocf = engine.resolve_metric("TSLA", "operating_cash_flow", 2026, "Q3")
    capex = engine.resolve_metric("TSLA", "capex", 2026, "Q3")
    fcf = engine.resolve_metric("TSLA", "free_cash_flow", 2026, "Q3")
    assert ocf.status == "DERIVED_Q3_FROM_YTD" and ocf.value == 6_263_000_000
    assert capex.status == "DERIVED_Q3_FROM_YTD" and capex.value == 4_732_000_000
    assert fcf.value == 1_531_000_000
    q2 = engine.resolve_metric("TSLA", "free_cash_flow", 2026, "Q2")
    assert q2.status == "DERIVED_Q2_FROM_YTD" and q2.value == -1_092_000_000


def test_adjusted_ebitda_alias_resolves_gaap_net_income(engine: SECEdgarXBRLEngine) -> None:
    r = engine.resolve_metric("TSLA", "adjusted_ebitda", 2026, "Q3")
    assert r.value == 787_000_000


def test_tsla_audit_report(engine: SECEdgarXBRLEngine) -> None:
    report = run_tsla_audit(engine)
    s = report["summary"]
    assert s["total_claims"] == 19
    assert s["discrepancies"] == 0
    assert s["verified_gaap"] == 14
    assert s["verified_non_gaap_reconciled"] == 5
    chart = report["chart_audits"][0]
    assert chart["status"] == "HONEST_SCALE"
    assert 0.95 <= chart["lie_factor"] <= 1.05
    verdicts = {c["claim_id"]: c["verdict"] for c in report["claims"]}
    assert verdicts["TSLA-Q4-01"] == "VERIFIED_GAAP"
    assert verdicts["TSLA-Q3-16"] == "VERIFIED_NON_GAAP_RECONCILED"
    disk = json.loads((ROOT / "reports/tsla_audit_report.json").read_text())
    assert disk["evidence_sha256"] == report["evidence_sha256"]
    html = (ROOT / "reports/tsla_audit_report.html").read_text()
    assert "sec.gov/Archives/edgar" in html and "Lie Factor" in html
