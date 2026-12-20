"""Regression tests for all 5 analyst UX & forensic accounting fix buckets."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from filinglens.app import app
from filinglens.chart_geometry import compute_tufte_lie_factor
from filinglens.scorecard import build_scorecard
from filinglens.xbrl_engine import SECEdgarXBRLEngine

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports"
client = TestClient(app)


def test_nvda_has_zero_synthetic_charts_in_report_and_scorecard() -> None:
    rep = json.loads((REPORTS / "nvda_audit_report.json").read_text(encoding="utf-8"))
    assert rep["summary"]["charts_audited"] == 1
    assert rep["summary"]["chart_alerts"] == 0
    for c in rep["chart_audits"]:
        assert "Stress" not in c["chart_title"]
        assert "Synthetic" not in c["chart_title"]
        assert c["lie_factor"] < 2.0

    card = build_scorecard()
    nvda_row = next(d for d in card["decks"] if d["ticker"] == "NVDA")
    assert len(nvda_row["charts"]) == 1
    assert all("Stress" not in c["title"] for c in nvda_row["charts"])


def test_jpm_has_zero_fake_gross_margin_claim() -> None:
    rep = json.loads((REPORTS / "jpm_audit_report.json").read_text(encoding="utf-8"))
    ids = [c["claim_id"] for c in rep["claims"]]
    metrics = [c["metric"] for c in rep["claims"]]
    assert "JPM-SECTOR-01" not in ids
    assert "gross_margin_pct" not in metrics
    assert rep["summary"]["total_claims"] == 5
    assert rep["summary"]["not_applicable_for_sector"] == 0


def test_googl_fcf_reg_g_bridge_uses_ocf_minus_capex() -> None:
    rep = json.loads((REPORTS / "googl_audit_report.json").read_text(encoding="utf-8"))
    by_id = {c["claim_id"]: c for c in rep["claims"]}
    q3 = by_id["GOOGL-Q3-11"]
    q2 = by_id["GOOGL-Q2-02"]
    assert q3["verdict"] == "VERIFIED_NON_GAAP_RECONCILED"
    assert "GAAP Operating Cash Flow" in q3["explanation"]
    assert "$42,290.0M" in q3["explanation"]
    assert "$51,355.0M" in q3["explanation"]
    assert "+0.00" not in q3["explanation"]
    assert q3["reg_g_adjustments"][0]["amount"] == -51_355_000_000

    assert q2["verdict"] == "VERIFIED_NON_GAAP_RECONCILED"
    assert "GAAP Operating Cash Flow" in q2["explanation"]
    assert "$39,069.0M" in q2["explanation"]
    assert "$44,924.0M" in q2["explanation"]


def test_lie_factor_four_band_classification() -> None:
    # < 0.95 -> COMPRESSED_UNDERSTATED_SCALE (never TRUNCATED_AXIS_DISTORTION)
    compressed = compute_tufte_lie_factor([("A", 10.0, 100), ("B", 20.0, 135)], "Compressed")
    assert compressed.lie_factor == 0.35
    assert compressed.status == "COMPRESSED_UNDERSTATED_SCALE"

    # 0.95..1.05 -> HONEST_SCALE
    honest = compute_tufte_lie_factor([("A", 10.0, 100), ("B", 20.0, 200)], "Honest")
    assert honest.lie_factor == 1.0
    assert honest.status == "HONEST_SCALE"

    # 1.05..1.50 -> MILD_VISUAL_DISTORTION
    mild = compute_tufte_lie_factor([("A", 10.0, 100), ("B", 20.0, 230)], "Mild")
    assert mild.lie_factor == 1.3
    assert mild.status == "MILD_VISUAL_DISTORTION"

    # > 1.50 -> TRUNCATED_AXIS_DISTORTION
    trunc = compute_tufte_lie_factor([("A", 10.0, 100), ("B", 20.0, 400)], "Truncated")
    assert trunc.lie_factor == 3.0
    assert trunc.status == "TRUNCATED_AXIS_DISTORTION"


def test_live_edgar_cost_derives_gross_profit_and_margin() -> None:
    resp = client.get("/api/edgar/COST")
    assert resp.status_code == 200
    data = resp.json()
    by_metric = {m["metric"]: m for m in data["metrics"]}
    assert by_metric["gross_profit"]["status"] == "OK"
    assert by_metric["gross_profit"]["value"] > 0
    assert by_metric["gross_margin_pct"]["status"] == "OK"
    assert 5.0 < by_metric["gross_margin_pct"]["value"] < 25.0


def test_live_edgar_gs_latest_10q_and_bank_metrics() -> None:
    resp_latest = client.get("/api/edgar/GS")
    assert resp_latest.status_code == 200
    latest = resp_latest.json()
    assert latest["sector"] == "bank_financial"
    assert latest["fiscal_year"] >= 2026
    assert latest["fiscal_period"] in {"Q1", "Q2", "Q3", "FY"}
    metric_keys = [m["metric"] for m in latest["metrics"]]
    assert "net_interest_income" in metric_keys
    assert "noninterest_income" in metric_keys
    assert "gross_margin_pct" not in metric_keys
    assert "operating_income" not in metric_keys
    assert latest["resolved_metrics"] >= 6

    resp_annual = client.get("/api/edgar/GS?period=annual")
    assert resp_annual.status_code == 200
    annual = resp_annual.json()
    assert annual["fiscal_period"] == "FY"


def test_bank_operating_income_not_applicable_note_is_accurate() -> None:
    eng = SECEdgarXBRLEngine()
    res = eng.resolve_metric("GS", "operating_income", 2025, "FY")
    assert res.status == "NOT_APPLICABLE_FOR_SECTOR"
    assert "Cost of Goods Sold" not in res.note
    assert "Pre-Tax Income" in res.note


def test_dashboard_clean_ux_canvas_tool_and_no_dev_jargon() -> None:
    html = client.get("/").text
    for forbidden in ["NEBIUS_API_KEY", "NEMOTRON_BASE_URL", "5-deck", "VisDeception Guard", "awaiting NEBIUS"]:
        assert forbidden not in html, f"Forbidden dev jargon found: {forbidden}"
    for required in [
        "8-filer benchmark scorecard",
        'id="inspCanvas"',
        "COMPRESSED / UNDERSTATED SCALE",
        "Export CSV",
        "Chart Scale Audit",
    ]:
        assert required in html, f"Required UX feature missing: {required}"

    # Preset chart asset endpoint serves HTTP 200 PNG
    chart_resp = client.get("/charts/googl_q3_2026_slide09.png")
    assert chart_resp.status_code == 200
    assert chart_resp.headers["content-type"].startswith("image/png")


def test_reports_have_nav_findings_lightbox_and_csv_export() -> None:
    googl_html = client.get("/decks/GOOGL").text
    for marker in [
        "Key Findings &amp; Red Flags",
        "FilingLens Dashboard",
        "openLightbox",
        "Export CSV",
        "Free Cash Flow",
        "Chart Scale Audit",
    ]:
        assert marker in googl_html, f"Missing in GOOGL HTML report: {marker}"

    score_html = client.get("/scorecard").text
    assert "FilingLens Dashboard" in score_html

    csv_rep = client.get("/api/reports/GOOGL/csv")
    assert csv_rep.status_code == 200
    assert "Claimed,SEC XBRL,Delta,Status,XBRL Tag,Accession,SEC URL" in csv_rep.text
    assert "Free Cash Flow" in csv_rep.text

    csv_edgar = client.get("/api/edgar/COST/csv")
    assert csv_edgar.status_code == 200
    assert "Gross Margin" in csv_edgar.text


def test_inline_js_syntax_valid_in_modal_and_pages() -> None:
    import re
    import shutil
    import subprocess
    import tempfile

    node = shutil.which("node")
    if not node:
        return
    for html_text in [client.get("/").text, (ROOT / "reports" / "googl_audit_report.html").read_text(encoding="utf-8")]:
        for script in re.findall(r"<script>(.*?)</script>", html_text, re.S):
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
                f.write(script)
                fn = f.name
            r = subprocess.run([node, "--check", fn], capture_output=True, text=True)
            assert r.returncode == 0, r.stderr
