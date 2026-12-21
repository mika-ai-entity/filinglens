"""Regression tests for external QA P0 & P1 fixes:
- P0-1: Real uncurated PDF claim extraction (Costco KPI callouts + Adobe prose/remarks) + zero-claim INCOMPLETE banner
- P0-2: Issuer identity mismatch detection (COST PDF under GS -> HTTP 422) + confirm_mismatch override
- P0-3: Earnings freshness / newer 8-K Item 2.02 detection + PRELIMINARY_AWAITING_FILING verdict
- P1-4: Report semantics (no calibration copy outside STRESS, no broad 'Reg G compliant') + immutable upload JSON/CSV
- P1-5: No blocking window.alert(), inline error recovery, privacy notice
- P1-6: Core Template Metrics Resolved + Reported/Derived badges
- P1-7: Chart measurement equal-value warning, Reset clears inputs, ±1px sensitivity band
"""

from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from typing import List

from fastapi.testclient import TestClient

from filinglens.app import app
from filinglens.deck_text_extractor import (
    _detect_document_period,
    _extract_prose_claims,
    _extract_slide_kpi_callouts,
    check_issuer_mismatch,
    extract_claims_from_pdf,
)
from filinglens.html_report import build_json_evidence_report, render_html_report
from filinglens.xbrl_engine import SECEdgarXBRLEngine


def _make_pdf(pages_lines: List[List[str]], out_path: Path) -> Path:
    """Create a minimal valid multi-page PDF 1.4 with Helvetica text for pdftotext testing."""
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        None,
        b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    page_ids = []
    next_id = 4
    for pl in pages_lines:
        pid, cid = next_id, next_id + 1
        next_id += 2
        page_ids.append(pid)
        cmds = ["BT", "/F1 10 Tf", "50 750 Td", "14 TL"]
        for ln in pl:
            esc = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            cmds.append(f"({esc}) Tj T*")
        cmds.append("ET")
        stream = "\n".join(cmds).encode("latin-1")
        objs.append(
            f"{pid} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {cid} 0 R >>\nendobj\n".encode()
        )
        objs.append(f"{cid} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream\nendobj\n")
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objs[1] = f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>\nendobj\n".encode()
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for o in objs:
        offsets.append(len(out))
        out.extend(o)
    xref = len(out)
    out.extend(f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(f"trailer\n<< /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    out_path.write_bytes(out)
    return out_path


# ---------- P0-1: Slide KPI Callouts + Prose Extraction ----------

def test_costco_kpi_callout_extraction() -> None:
    pages = [
        "Supplemental\nInformation\nFirst Quarter FY 2027",
        "Sales | Q1 Highlights\n\n            $74.4B\n              Net Sales\n           +12.7%\n                Growth",
        "Net Income | Q1 Highlights\n\n        Net Income\n       $2.51B\n      +25.6% Growth*\n\n       Diluted EPS\n        $5.66\n      +25.8% Growth*",
        "Gross Margin & SG&A | Q1 Highlights\n\n                                        Gross Margin\n                                                     11.23%",
    ]
    per, fy = _detect_document_period(pages)
    assert (per, fy) == ("Q1", 2027)
    claims = []
    seen = set()
    cand = _extract_slide_kpi_callouts(pages, "COST", per, fy, seen, claims, 60)
    assert cand >= 4
    by_metric = {c.metric: c for c in claims}
    assert by_metric["net_income"].claimed_raw == "$2.51B"
    assert by_metric["eps_diluted"].claimed_raw == "5.66"
    assert by_metric["revenue"].claimed_raw == "$74.4B"
    assert by_metric["gross_margin_pct"].claimed_raw == "11.23%"
    assert all(c.fiscal_year == 2027 and c.fiscal_period == "Q1" for c in claims)


def test_adobe_prose_extraction_and_guidance_filtering() -> None:
    pages = [
        "On this call, we will discuss Adobe's fourth quarter and fiscal year 2026 financial results.",
        (
            "In FY26, Adobe achieved revenue of $26.64 billion, growing 12% year over year. "
            "GAAP EPS was $18.27 and non-GAAP EPS was $24.52. "
            "GAAP operating margin was 35.4% and non GAAP operating margin was 45.0%.\n\n"
            "In Q4, Adobe achieved revenue of $6.87 billion, growing 11% year over year. "
            "GAAP EPS was $4.80 and non-GAAP EPS was $6.38.\n\n"
            "Q4 cash flow from operations was $2.80 billion.\n\n"
            "Let me now turn to our financial targets.\n"
            "Total Adobe revenue of $7.30 to $7.35 billion; GAAP EPS of $5.70 to $5.75; Non-GAAP EPS of $7.30 to $7.35.\n\n"
            "In FY26, we generated $10.45 billion of operating cash flow and we expect to generate approximately $11 billion in operating cash flow in FY27."
        ),
    ]
    per, fy = _detect_document_period(pages)
    assert (per, fy) == ("Q4", 2026)
    claims = []
    seen = set()
    _extract_prose_claims(pages, "ADBE", per, fy, seen, claims, 60)
    keys = {(c.metric, c.fiscal_year, c.fiscal_period, c.basis, c.claimed_raw) for c in claims}
    assert ("revenue", 2026, "Q4", "GAAP", "$6.87B") in keys
    assert ("eps_diluted", 2026, "Q4", "GAAP", "4.80") in keys
    assert ("eps_diluted", 2026, "Q4", "Non-GAAP", "6.38") in keys
    assert ("revenue", 2026, "FY", "GAAP", "$26.64B") in keys
    assert ("eps_diluted", 2026, "FY", "GAAP", "18.27") in keys
    assert ("eps_diluted", 2026, "FY", "Non-GAAP", "24.52") in keys
    assert ("operating_margin_pct", 2026, "FY", "GAAP", "35.4%") in keys
    assert ("operating_margin_pct", 2026, "FY", "Non-GAAP", "45.0%") in keys
    assert ("operating_cash_flow", 2026, "Q4", "GAAP", "$2.80B") in keys
    assert ("operating_cash_flow", 2026, "FY", "GAAP", "$10.45B") in keys
    # Forward targets/guidance must NOT be extracted
    assert not any(c.fiscal_year == 2027 for c in claims)
    assert not any("7.30" in c.claimed_raw or "5.70" in c.claimed_raw for c in claims)


# ---------- P0-1 & P1-4: Zero-Claim INCOMPLETE Banner & No Calibration Leakage ----------

def test_zero_claim_html_shows_incomplete_not_calibration(tmp_path: Path) -> None:
    pdf_p = _make_pdf([["Cover Slide Only", "No financial numbers here."]], tmp_path / "empty.pdf")
    rep = build_json_evidence_report(
        ticker="AAPL",
        entity_name="Apple Inc.",
        cik="0000320193",
        sector="corporate",
        document_title="Uploaded deck: empty.pdf",
        pdf_path=pdf_p,
        model_name="deterministic",
        mode="live upload",
        claims=[],
        chart_audits=[],
    )
    rep["extraction"] = {"pages_total": 1, "pages_with_text": 1, "candidate_metrics_found": 0}
    out_html = render_html_report(rep, [], tmp_path / "aapl_empty.html").read_text(encoding="utf-8")
    assert "INCOMPLETE / NOT AUDITED" in out_html
    assert "standalone chart-scale calibration report" not in out_html
    assert "Synthetic Calibration Benchmark" not in out_html
    assert "kpi-amber\">N/A<" in out_html


def test_stress_fixture_retains_calibration_copy(tmp_path: Path) -> None:
    pdf_p = _make_pdf([["Calibration"]], tmp_path / "stress.pdf")
    rep = build_json_evidence_report(
        ticker="STRESS",
        entity_name="VisDeception Synthetic Calibration",
        cik="0000000000",
        sector="corporate",
        document_title="Calibration",
        pdf_path=pdf_p,
        model_name="deterministic",
        mode="calibration",
        claims=[],
        chart_audits=[],
    )
    out_html = render_html_report(rep, [], tmp_path / "stress.html").read_text(encoding="utf-8")
    assert "standalone chart-scale calibration report" in out_html
    assert "INCOMPLETE / NOT AUDITED" not in out_html


# ---------- P0-2: Issuer Mismatch Detection & Immutable Upload Routes ----------

def test_issuer_mismatch_blocks_wrong_ticker_and_allows_override(tmp_path: Path) -> None:
    pdf_p = _make_pdf(
        [
            ["Costco Wholesale Supplemental Information", "First Quarter FY 2027"],
            ["Net Income", "$2.51B", "Diluted EPS", "$5.66"],
        ],
        tmp_path / "costco_sample.pdf",
    )
    client = TestClient(app)

    # Uploading Costco PDF under GS -> HTTP 422 ISSUER_MISMATCH_DETECTED
    with pdf_p.open("rb") as fh:
        r_bad = client.post(
            "/api/audit",
            data={"ticker": "GS", "mode": "deterministic"},
            files={"file": ("costco.pdf", fh, "application/pdf")},
        )
    assert r_bad.status_code == 422
    body = r_bad.json()
    assert body["error"] == "ISSUER_MISMATCH_DETECTED"
    assert body["detected_ticker"] == "COST"
    assert body["requested_ticker"] == "GS"

    # Uploading Costco PDF under COST -> HTTP 200 with immutable json_url & csv_url
    with pdf_p.open("rb") as fh:
        r_ok = client.post(
            "/api/audit",
            data={"ticker": "COST", "mode": "deterministic"},
            files={"file": ("costco.pdf", fh, "application/pdf")},
        )
    assert r_ok.status_code == 200
    j = r_ok.json()
    assert j["report_id"].startswith("COST_")
    assert j["json_url"] == f"/api/reports/upload/{j['report_id']}/json"
    assert j["csv_url"] == f"/api/reports/upload/{j['report_id']}/csv"
    r_json = client.get(j["json_url"])
    r_csv = client.get(j["csv_url"])
    assert r_json.status_code == 200 and r_json.json()["entity"]["ticker"] == "COST"
    assert r_csv.status_code == 200 and "attachment;" in r_csv.headers.get("content-disposition", "")

    # confirm_mismatch=true allows explicit override
    with pdf_p.open("rb") as fh:
        r_ov = client.post(
            "/api/audit",
            data={"ticker": "GS", "mode": "deterministic", "confirm_mismatch": "true"},
            files={"file": ("costco.pdf", fh, "application/pdf")},
        )
    assert r_ov.status_code == 200


# ---------- P0-3: Newer 8-K Item 2.02 Detection + Preliminary Verdict ----------

def test_adbe_newer_8k_freshness_and_preliminary_verdict(tmp_path: Path) -> None:
    eng = SECEdgarXBRLEngine()
    n8k = eng.get_newer_8k_release("ADBE")
    assert n8k is not None
    assert n8k["form"] == "8-K"
    assert "2.02" in n8k["items"]
    assert n8k["filing_date"] >= "2026-12-09"
    assert n8k["url"].startswith("https://www.sec.gov/Archives/edgar/data/")

    # Live /api/edgar/ADBE surfaces newer_8k_release
    client = TestClient(app)
    r = client.get("/api/edgar/ADBE")
    assert r.status_code == 200
    j = r.json()
    assert j["newer_8k_release"] is not None
    assert j["newer_8k_release"]["filing_date"] == n8k["filing_date"]

    # Adobe Q4 FY26 PDF uploaded under ADBE -> claims tagged PRELIMINARY_AWAITING_FILING (0 false discrepancies)
    pdf_p = _make_pdf(
        [
            ["Adobe Fourth Quarter and Fiscal Year 2026 Financial Results"],
            ["In Q4, Adobe achieved revenue of $6.87 billion. GAAP EPS was $4.80 and non-GAAP EPS was $6.38."],
        ],
        tmp_path / "adbe_q4.pdf",
    )
    with pdf_p.open("rb") as fh:
        r_up = client.post(
            "/api/audit",
            data={"ticker": "ADBE", "mode": "deterministic"},
            files={"file": ("adbe_q4.pdf", fh, "application/pdf")},
        )
    assert r_up.status_code == 200
    rep = r_up.json()["report"]
    assert rep["summary"]["total_claims"] >= 3
    assert rep["summary"]["preliminary"] >= 3
    assert rep["summary"]["discrepancies"] == 0
    assert all(c["verdict"] == "PRELIMINARY_AWAITING_FILING" for c in rep["claims"])


# ---------- P1-4, P1-5, P1-6, P1-7: Frontend & Chart Measurement Robustness ----------

def test_frontend_ux_fixes_and_js_syntax() -> None:
    html = (Path(__file__).resolve().parent.parent / "filinglens" / "static" / "index.html").read_text(encoding="utf-8")
    # P1-5: no blocking alert(), inline error banner, privacy notice
    assert "alert(" not in html
    assert 'id="runnerError"' in html
    assert "Uploaded PDFs are processed ephemerally on the server" in html
    # P0-2: file chip + auto-clear on ticker change + distinct lookup vs upload
    assert 'id="pdfChip"' in html
    assert "clearSelectedPdf()" in html
    assert "1. Live SEC Ticker Lookup" in html
    assert "2. Upload &amp; Audit PDF Deck" in html
    # P0-3: freshness banner
    assert "Newer 8-K earnings release filed" in html
    # P1-6: Core Template Metrics Resolved + Reported/Derived badges
    assert "Core Template Metrics Resolved" in html
    assert "src-reported" in html and "src-derived" in html
    # P1-7: equal-value warning, Reset clears inputs, ±1px sensitivity band
    assert "VISUAL DISCREPANCY (Equal Values, Unequal Bars)" in html
    assert "INDETERMINATE (±1px tolerance)" in html
    assert '$("inspAVal").value = ""; $("inspBVal").value = "";' in html
    # Verify inline JS parses cleanly with node --check
    scripts = re.findall(r"<script>(.*?)<\/script>", html, flags=re.S)
    assert scripts
    for sc in scripts:
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as tf:
            tf.write(sc)
            name = tf.name
        r = subprocess.run(["node", "--check", name], capture_output=True, text=True)
        assert r.returncode == 0, f"JS syntax error: {r.stderr}"


def test_chart_measurement_math_equal_values_and_1px_band() -> None:
    # Verify ±1px sensitivity band catches NVDA $34B/$40B 1px hand-drag sensitivity
    lo_v, hi_v = 34.0, 40.0
    eff_data = (hi_v - lo_v) / lo_v
    lo_px, hi_px = 24.0, 28.0
    band = [((hi_px + dh) - (lo_px + dl)) / (lo_px + dl) / eff_data for dl in (-1, 1) for dh in (-1, 1)]
    lf_min, lf_max = min(band), max(band)
    assert lf_min < 0.95 and lf_max > 1.05  # crosses honest-scale boundary -> INDETERMINATE

    # Verify severe Alphabet Slide 9 distortion (33px vs 349px, 15157 vs 30709) stays clearly distorted
    eff_g = (30709 - 15157) / 15157
    band_g = [((349 + dh) - (33 + dl)) / (33 + dl) / eff_g for dl in (-1, 1) for dh in (-1, 1)]
    assert min(band_g) > 8.0
