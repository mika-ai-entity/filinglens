"""Regression tests for 21 Dec 2026 blind retest P0 & P1 fixes (v4)."""

from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from filinglens.app import app
from filinglens.deck_text_extractor import (
    check_issuer_mismatch,
    extract_claims_from_pdf,
)
from filinglens.html_report import build_key_findings, render_html_report
from filinglens.reg_g_auditor import RegGDeckAuditor, SlideClaim
from filinglens.xbrl_engine import SECEdgarXBRLEngine


def _make_pdf(pages_lines: list[list[str]], out_path: Path) -> Path:
    objs: list[bytes | None] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        None,
        b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>\nendobj\n",
    ]
    page_ids = []
    next_id = 4
    for pl in pages_lines:
        pid, cid = next_id, next_id + 1
        next_id += 2
        page_ids.append(pid)
        cmds = ["BT", "/F1 9 Tf", "30 760 Td", "13 TL"]
        for ln in pl:
            esc = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            cmds.append(f"({esc}) Tj T*")
        cmds.append("ET")
        stream = "\n".join(cmds).encode("latin-1")
        objs.append(
            f"{pid} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 1200 792] "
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


def test_nvda_nongaap_heading_and_horizontal_bridge_extraction(tmp_path: Path) -> None:
    pdf = _make_pdf([
        [
            "                     GAAP P&L Financial Measures",
            "                           $ in billions, except EPS",
            "                                          Q3 FY27        YoY %    Q3 FY26",
            "Operating Income                            $77.5        115%       $36.0",
            "Net Income                                  $65.3        105%       $31.9",
            "Diluted EPS                                 $2.70        108%       $1.30",
        ],
        [
            "                     Non-GAAP P&L Financial Measures",
            "                             $ in billions, except EPS",
            "                                            Q3 FY27        YoY %    Q3 FY26",
            "Operating Income                              $77.9        116%       $36.1",
            "Net Income                                    $64.9        109%       $31.0",
            "Diluted EPS                                   $2.68        111%       $1.27",
        ],
        [
            "Reconciliation of Non-GAAP to GAAP Financial Measures",
            "Q3 FY2027                                 Non-GAAP       Adj1       Adj2       GAAP",
            "Operating income ($ in million)            $77,883      (255)      (108)    $77,520",
            "Net income ($ in million)                  $64,870       417          0     $65,287",
            "Diluted EPS                                  $2.68      0.02          0       $2.70",
        ],
    ], tmp_path / "nvda_synth.pdf")

    ext = extract_claims_from_pdf(pdf, ticker="NVDA")
    p1_claims = [c for c in ext["claims"] if c.slide_number == 1]
    p2_claims = [c for c in ext["claims"] if c.slide_number == 2]
    assert all(c.basis == "GAAP" for c in p1_claims)
    assert len(p2_claims) == 6
    assert all(c.basis == "Non-GAAP" for c in p2_claims)
    assert len(ext["bridges"]) >= 3
    assert ext["pages_with_claims_count"] == 2
    assert ext["pages_unexamined_count"] == 1


def test_adobe_prose_nongaap_operating_margin_basis(tmp_path: Path) -> None:
    pdf = _make_pdf([
        [
            "Adobe Q4 FY2026 Prepared Remarks",
            "In FY26, GAAP operating margin was 35.4% and non-GAAP operating margin was 45.0%.",
            "On a non-GAAP basis, Q4 FY26 operating margin was 45.6%.",
        ]
    ], tmp_path / "adbe_prose.pdf")
    ext = extract_claims_from_pdf(pdf, ticker="ADBE")
    margins = [c for c in ext["claims"] if c.metric == "operating_margin_pct"]
    by_val = {c.claimed_raw: c.basis for c in margins}
    assert by_val.get("35.4%") == "GAAP"
    assert by_val.get("45.0%") == "Non-GAAP"
    assert by_val.get("45.6%") == "Non-GAAP"


def test_fdx_fcf_and_adjusted_fcf_distinct_vertical_bridges(tmp_path: Path) -> None:
    pdf = _make_pdf([
        [
            "GAAP to non-GAAP reconciliations",
            "FY25 - FY26 Free Cash Flow and Adjusted Free Cash Flow",
            "Dollars in millions                                          FY25           FY26",
            "Cash Provided by Operating Activities (GAAP)               7,036          8,925",
            "Capital expenditures                                      (4,055)        (3,809)",
            "Proceeds from disposition of property and equipment          115             97",
            "Free Cash Flow (non-GAAP)                                  3,096          5,213",
            "Voluntary Pension Contributions                              800            275",
            "IEEPA tariff refunds due to customers                          -           (805)",
            "Adjusted Free Cash Flow (non-GAAP)                         3,896          4,683",
        ]
    ], tmp_path / "fdx_p46.pdf")
    ext = extract_claims_from_pdf(pdf, ticker="FDX")
    metrics = {c.metric for c in ext["claims"]}
    assert "free_cash_flow" in metrics
    assert "adjusted_free_cash_flow" in metrics
    assert len(ext["bridges"]) == 4  # FY25 & FY26 for both FCF and Adjusted FCF
    fy26_adj = [b for b in ext["bridges"] if b.metric == "adjusted_free_cash_flow" and b.fiscal_year == 2026][0]
    assert fy26_adj.gaap_raw == "$8,925M"
    assert fy26_adj.non_gaap_raw == "$4,683M"
    assert len(fy26_adj.adjustments) == 4


def test_displayed_precision_rounding_blocks_false_verification() -> None:
    # $1.27 vs $1.30 EPS must NOT pass as rounded
    exact, rounded = RegGDeckAuditor._within_rounding(1.27, 1.30, "USD/shares", None, "$1.27")
    assert not exact and not rounded
    # $77.9B vs $77.52B must NOT pass as rounded (half-ULP of 1-decimal billions is $0.05B)
    exact2, rounded2 = RegGDeckAuditor._within_rounding(77.9e9, 77.52e9, "USD", "billions", "$77.9B")
    assert not exact2 and not rounded2
    # $77.5B vs $77.52B DOES pass within half-ULP ($0.05B)
    exact3, rounded3 = RegGDeckAuditor._within_rounding(77.5e9, 77.52e9, "USD", "billions", "$77.5B")
    assert rounded3


def test_planted_discrepancy_is_still_flagged_live() -> None:
    aud = RegGDeckAuditor(SECEdgarXBRLEngine())
    bad = SlideClaim(
        claim_id="NVDA-BAD-01",
        slide_number=1,
        ticker="NVDA",
        metric="revenue",
        fiscal_year=2026,
        fiscal_period="Q3",
        claimed_raw="$62.5B",  # actual Q3 FY26 is $57.0B
        basis="GAAP",
        rounding_display_scale="billions",
        source_quote="Planted negative control",
    )
    res = aud.audit_deck([bad])[0]
    assert res.verdict == "DISCREPANCY"


def test_cover_only_pdf_human_diagnosis_and_no_jargon(tmp_path: Path) -> None:
    cover = _make_pdf([["NVIDIA Corporation", "Q3 FY27 Earnings Presentation", "November 2026"]], tmp_path / "cover.pdf")
    client = TestClient(app)
    with cover.open("rb") as fh:
        resp = client.post("/api/audit", data={"ticker": "NVDA", "mode": "deterministic"}, files={"file": ("cover.pdf", fh, "application/pdf")})
    assert resp.status_code == 200
    data = resp.json()
    notes_joined = " ".join(data.get("notes", []))
    assert "Text layer detected (1/1 pages)" in notes_joined
    assert "no text layer" not in notes_joined.lower()
    assert "nemotron" not in notes_joined.lower()


def test_human_errors_ticker_search_and_task_first_ui(tmp_path: Path) -> None:
    # Issuer mismatch text has no confirm_mismatch=true parameter jargon
    nvda_pdf = _make_pdf([["NVIDIA Corporation Q3 FY27 Earnings Release (NASDAQ: NVDA)"]], tmp_path / "nvda.pdf")
    mm = check_issuer_mismatch(nvda_pdf, "FDX", "FEDEX CORP")
    assert mm is not None
    assert "confirm_mismatch=true" not in mm["detail"]

    client = TestClient(app)
    # Invalid ticker has no company_tickers.json jargon
    bad = client.get("/api/edgar/NOTAREALTICKER")
    assert bad.status_code == 404
    assert "company_tickers.json" not in bad.json()["detail"]

    # Company name search resolves COST
    sr = client.get("/api/tickers/search?q=Costco")
    assert sr.status_code == 200
    tickers = [x["ticker"] for x in sr.json()["results"]]
    assert "COST" in tickers

    # Task-first dashboard puts live runner before pre-audited demo cards
    html = client.get("/").text
    assert html.index('id="runner"') < html.index('id="decks"')
    assert 'id="tickerSuggestions"' in html
    assert 'id="inspCopyBtn"' in html


def test_standalone_report_honest_charts_coverage_and_merged_prelim(tmp_path: Path) -> None:
    report = {
        "evidence_sha256": "deadbeef12345678",
        "entity": {"ticker": "ADBE", "entity_name": "ADOBE INC.", "cik": "0000796343", "sector": "corporate"},
        "document": {"title": "Uploaded deck: adbe_q4.pdf", "file_name": "adbe_q4.pdf"},
        "engine": {"vlm_model": "deterministic", "mode": "live upload · deterministic_text_layer"},
        "summary": {
            "total_claims": 2, "verified_gaap": 0, "verified_non_gaap_reconciled": 0,
            "discrepancies": 0, "preliminary": 2, "scope_review": 0,
            "charts_audited": 0, "chart_honest": 0, "chart_alerts": 0,
        },
        "extraction": {"pages_total": 22, "pages_with_text": 22, "pages_with_claims_count": 3},
        "claims": [],
        "chart_audits": [],
    }
    bullets = build_key_findings(report)
    titles = [b["title"] for b in bullets]
    # Preliminary bullet must NOT be duplicated
    assert sum(1 for t in titles if "Preliminary" in t) == 1
    # Must NOT say "no bar charts present"
    all_txt = " ".join(b["text"] for b in bullets)
    assert "no bar charts present" not in all_txt.lower()
    assert "3 of 22 pages" in all_txt

    out_html = tmp_path / "rep.html"
    render_html_report(report, slide_previews=[], output_html_path=out_html)
    rendered = out_html.read_text(encoding="utf-8")
    assert "Not checked" in rendered
    assert "Copy Executive Brief" in rendered
