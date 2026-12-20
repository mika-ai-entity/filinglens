"""FilingLens interactive web application (FastAPI + single-page dashboard).

Run:  uvicorn filinglens.app:app --host 127.0.0.1 --port 8765
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import csv
import io
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from filinglens.paths import data_path
from filinglens.deck_text_extractor import extract_claims_from_pdf
from filinglens.html_report import build_json_evidence_report, build_report_csv, humanize_metric, render_html_report
from filinglens.nemotron_client import DEFAULT_MODEL, DEFAULT_NEBIUS_BASE_URL, NemotronVLClient
from filinglens.reg_g_auditor import ReconciliationBridge, RegGDeckAuditor, SlideClaim
from filinglens.xbrl_engine import SECEdgarXBRLEngine

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports"
STATIC = Path(__file__).resolve().parent / "static"
UPLOADS = ROOT / "cache" / "uploads"
MAX_UPLOAD_BYTES = 60 * 1024 * 1024

app = FastAPI(title="FilingLens", version="1.0.0", docs_url="/api/docs", redoc_url=None)

_engine: Optional[SECEdgarXBRLEngine] = None


def engine() -> SECEdgarXBRLEngine:
    global _engine
    if _engine is None:
        _engine = SECEdgarXBRLEngine()
    return _engine


PRELOADED: Dict[str, Dict[str, Any]] = {
    "NVDA": {
        "key": "NVDA",
        "label": "NVIDIA NDR Sept 2026",
        "subtitle": "Semiconductors · Non-Deal Roadshow · Chart Scale Audit",
        "period": "FY26 / FY27 YTD",
        "filing_date": "2026-09",
        "pdf": data_path("pdfs/nvda_2026_ndr.pdf"),
        "json": REPORTS / "nvda_audit_report.json",
        "html": REPORTS / "nvda_audit_report.html",
    },
    "JPM": {
        "key": "JPM",
        "label": "JPMorgan 4Q25 Supplement",
        "subtitle": "Banking · Derived Q4 · Managed-Basis Reg G Bridge",
        "period": "Q4 FY25",
        "filing_date": "2026-01",
        "pdf": data_path("pdfs/jpm_4q25_slides.pdf"),
        "json": REPORTS / "jpm_audit_report.json",
        "html": REPORTS / "jpm_audit_report.html",
    },
    "TSLA": {
        "key": "TSLA",
        "label": "Tesla Q3 2026 Update",
        "subtitle": "Automotive & Energy · YTD Cash Flow · Adjusted EBITDA Reg G",
        "period": "Q3 2026",
        "filing_date": "2026-10",
        "pdf": data_path("pdfs/tsla_q3_2026_update.pdf"),
        "json": REPORTS / "tsla_audit_report.json",
        "html": REPORTS / "tsla_audit_report.html",
    },
    "META": {
        "key": "META",
        "label": "Meta Q3 2026 Earnings Presentation",
        "subtitle": "Internet & Platforms · FCF Incl. Finance Leases · 3 Honest Charts",
        "period": "Q3 2026",
        "filing_date": "2026-10",
        "pdf": data_path("pdfs/meta_q3_2026_slides.pdf"),
        "json": REPORTS / "meta_audit_report.json",
        "html": REPORTS / "meta_audit_report.html",
    },
    "GOOGL": {
        "key": "GOOGL",
        "label": "Alphabet Q3 2026 Earnings Slides",
        "subtitle": "Internet & Cloud · FCF Reg G · 3 Truncated-Axis Charts Flagged",
        "period": "Q3 2026",
        "filing_date": "2026-10",
        "pdf": data_path("pdfs/goog_q3_2026_slides.pdf"),
        "json": REPORTS / "googl_audit_report.json",
        "html": REPORTS / "googl_audit_report.html",
    },
    "AAPL": {
        "key": "AAPL",
        "label": "Apple FY2026 Q4 Earnings Release",
        "subtitle": "Consumer Technology · Exhibit 99.1 · Derived Q4 · Capital Return",
        "period": "Q4 FY26",
        "filing_date": "2026-10",
        "pdf": data_path("pdfs/aapl_fy26_q4_earnings_release.pdf"),
        "json": REPORTS / "aapl_audit_report.json",
        "html": REPORTS / "aapl_audit_report.html",
    },
    "MSFT": {
        "key": "MSFT",
        "label": "Microsoft FY27 Q1 Earnings Call Slides",
        "subtitle": "Software & Cloud · OpenAI-Impact Reg G · FCF · 2 Honest Charts",
        "period": "Q1 FY27",
        "filing_date": "2026-10",
        "pdf": data_path("pdfs/msft_fy27_q1_slides.pdf"),
        "json": REPORTS / "msft_audit_report.json",
        "html": REPORTS / "msft_audit_report.html",
    },
    "AMZN": {
        "key": "AMZN",
        "label": "Amazon Q3 2026 Webcast Slides",
        "subtitle": "E-Commerce & Cloud · TTM FCF Reg G · 4 Honest Charts",
        "period": "Q3 2026",
        "filing_date": "2026-10",
        "pdf": data_path("pdfs/amzn_q3_2026_webslides.pdf"),
        "json": REPORTS / "amzn_audit_report.json",
        "html": REPORTS / "amzn_audit_report.html",
    },
    "STRESS": {
        "key": "STRESS",
        "label": "Truncated-Axis Calibration Test (22.20x)",
        "subtitle": "Synthetic benchmark chart · y-axis starts at $88B (excluded from issuer rows)",
        "period": "Synthetic",
        "filing_date": "Calibration",
        "pdf": ROOT / "artifacts" / "visdeception_truncated_stress.png",
        "json": REPORTS / "stress_audit_report.json",
        "html": REPORTS / "stress_audit_report.html",
    },
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _known_pdf_hashes() -> Dict[str, str]:
    out: Dict[str, str] = {}
    for k, d in PRELOADED.items():
        if d["pdf"].exists():
            out[_sha256(d["pdf"])] = k
    return out


def nemotron_status() -> Dict[str, Any]:
    nebius_key = bool(os.environ.get("NEBIUS_API_KEY"))
    vlm_key = bool(os.environ.get("FILINGLENS_VLM_API_KEY"))
    base = os.environ.get("FILINGLENS_VLM_BASE_URL") or os.environ.get("NEMOTRON_BASE_URL", "")
    model = os.environ.get("FILINGLENS_VLM_MODEL") or os.environ.get("NEMOTRON_MODEL") or DEFAULT_MODEL
    self_hosted = bool(base) and ("localhost" in base or "127.0.0.1" in base or "vllm" in base)
    return {
        "model": model,
        "base_url": (base or DEFAULT_NEBIUS_BASE_URL).rstrip("/"),
        "nebius_api_key_configured": nebius_key,
        "vlm_api_key_configured": vlm_key,
        "self_hosted_endpoint_configured": self_hosted,
        "active": nebius_key or vlm_key or self_hosted,
    }


def _pdf_page_count(pdf: Path) -> int:
    try:
        out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, timeout=30).stdout
        m = re.search(r"Pages:\s+(\d+)", out)
        return int(m.group(1)) if m else 0
    except Exception:
        return 0


def _render_pages(pdf: Path, out_dir: Path, pages: List[int], dpi: int = 70) -> List[Dict[str, Any]]:
    previews = []
    for p in pages:
        prefix = out_dir / f"page_{p:03d}"
        subprocess.run(
            ["pdftoppm", "-png", "-r", str(dpi), "-f", str(p), "-l", str(p), str(pdf), str(prefix)],
            capture_output=True, timeout=60,
        )
        hits = sorted(out_dir.glob(f"page_{p:03d}*.png"))
        if hits:
            b64 = base64.b64encode(hits[0].read_bytes()).decode("ascii")
            previews.append({"page": p, "data_uri": f"data:image/png;base64,{b64}"})
    return previews


def _scope_filter(results: List[Any]) -> List[Dict[str, Any]]:
    """Relabel probable segment-level / memo rows so they are not reported as firm-wide discrepancies.

    A consolidated claim that disagrees with XBRL but is < 60% of the consolidated XBRL value on a
    later page is most likely a business-segment line (e.g., JPM Consumer & Community Banking
    'Net revenue'). Such rows are surfaced as SEGMENT_OR_SCOPE_UNMAPPED for human review.
    """
    out = []
    for r in results:
        d = r.to_dict()
        if (
            d["verdict"] in {"DISCREPANCY", "NON_GAAP_UNRECONCILED_GAP"}
            and d.get("xbrl_value")
            and d.get("claimed_unit") == "USD"
            and abs(d["claimed_value"]) < 0.60 * abs(d["xbrl_value"])
        ):
            d["original_verdict"] = d["verdict"]
            d["verdict"] = "SEGMENT_OR_SCOPE_UNMAPPED"
            d["explanation"] = (
                "Row value is far below the consolidated SEC XBRL figure; likely a segment/memo line rather "
                "than a consolidated claim. Flagged for review instead of DISCREPANCY. " + d.get("explanation", "")
            )
        out.append(d)
    return out


def _summary_from_dicts(claims: List[Dict[str, Any]]) -> Dict[str, int]:
    return {
        "total_claims": len(claims),
        "verified_gaap": sum(1 for c in claims if c["verdict"] in {"VERIFIED_GAAP", "VERIFIED_GAAP_ROUNDED"}),
        "verified_non_gaap_reconciled": sum(1 for c in claims if c["verdict"] == "VERIFIED_NON_GAAP_RECONCILED"),
        "discrepancies": sum(1 for c in claims if c["verdict"] in {"DISCREPANCY", "NON_GAAP_UNRECONCILED_GAP"}),
        "scope_review": sum(1 for c in claims if c["verdict"] == "SEGMENT_OR_SCOPE_UNMAPPED"),
        "unverifiable": sum(1 for c in claims if c["verdict"] in {"UNVERIFIABLE", "NOT_APPLICABLE_FOR_SECTOR"}),
    }


def _claims_from_vlm(payload: Dict[str, Any], ticker: str) -> tuple[List[SlideClaim], List[ReconciliationBridge]]:
    claims = []
    for i, c in enumerate(payload.get("claims", []), 1):
        try:
            claims.append(
                SlideClaim(
                    claim_id=str(c.get("claim_id") or f"{ticker}-VLM-{i:02d}"),
                    slide_number=int(c.get("slide_number") or 0),
                    ticker=ticker,
                    metric=str(c.get("metric")),
                    fiscal_year=int(c.get("fiscal_year")),
                    fiscal_period=str(c.get("fiscal_period") or "FY").upper(),
                    claimed_raw=c.get("claimed_raw"),
                    unit_hint=c.get("unit_hint") or None,
                    basis=str(c.get("basis") or "GAAP"),
                    source_quote=str(c.get("source_quote") or ""),
                    gaap_prominent_on_slide=bool(c.get("gaap_prominent_on_slide", True)),
                )
            )
        except Exception:
            continue
    bridges = []
    for i, b in enumerate(payload.get("reconciliation_bridges", []), 1):
        try:
            bridges.append(
                ReconciliationBridge(
                    bridge_id=str(b.get("bridge_id") or f"{ticker}-VLM-BRIDGE-{i:02d}"),
                    appendix_slide_number=int(b.get("appendix_slide_number") or 0),
                    ticker=ticker,
                    metric=str(b.get("metric")),
                    fiscal_year=int(b.get("fiscal_year")),
                    fiscal_period=str(b.get("fiscal_period") or "FY").upper(),
                    gaap_raw=b.get("gaap_raw"),
                    non_gaap_raw=b.get("non_gaap_raw"),
                    adjustments=list(b.get("adjustments") or []),
                )
            )
        except Exception:
            continue
    return claims, bridges


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"))


@app.get("/api/health")
def health() -> Dict[str, Any]:
    sec_ok, sec_note = False, ""
    try:
        info = engine().resolve_ticker("NVDA")
        sec_ok = info["cik10"] == "0001045810"
        sec_note = "SEC company_tickers.json resolvable (cached)"
    except Exception as exc:  # pragma: no cover
        sec_note = f"SEC EDGAR unavailable: {exc}"
    cv_ok = True
    try:
        import numpy  # noqa: F401
        from filinglens.chart_geometry import compute_tufte_lie_factor
        probe = compute_tufte_lie_factor([("a", 10.0, 100), ("b", 11.0, 110)], "probe")
        cv_ok = probe.lie_factor is not None
    except Exception:
        cv_ok = False
    nem = nemotron_status()
    return {
        "status": "ok" if sec_ok and cv_ok else "degraded",
        "sec_edgar_engine": {"available": sec_ok, "note": sec_note, "cached_companyfacts": len(list((ROOT / "cache").glob("CIK*_companyfacts.json.gz")))},
        "cv_geometry_engine": {"available": cv_ok, "method": "NumPy/PIL bar segmentation + Tufte Lie Factor"},
        "nemotron_vl": nem,
        "default_mode": "nemotron" if nem["active"] else "deterministic",
        "preloaded_decks": [k for k, d in PRELOADED.items() if d["json"].exists()],
    }


def _deck_key_alert(k: str, rep: Dict[str, Any]) -> str:
    if k == "STRESS":
        return "22.20x truncated-axis calibration test"
    charts = rep.get("chart_audits", [])
    trunc = [c for c in charts if c["status"] == "TRUNCATED_AXIS_DISTORTION"]
    if trunc:
        max_lf = max((c.get("lie_factor") or 0.0) for c in trunc)
        return f"{len(trunc)} truncated-axis alert{'s' if len(trunc) != 1 else ''} (up to {max_lf:.2f}x)"
    disc = rep["summary"].get("discrepancies", 0)
    if disc:
        return f"{disc} filing discrepanc{'ies' if disc != 1 else 'y'}"
    if charts:
        return "All claims verified · Honest scale"
    return "All claims verified vs SEC XBRL"


@app.get("/api/decks")
def decks() -> Dict[str, Any]:
    items = []
    for k, d in PRELOADED.items():
        if not d["json"].exists():
            continue
        rep = json.loads(d["json"].read_text(encoding="utf-8"))
        items.append({
            "key": k,
            "label": d["label"],
            "subtitle": d["subtitle"],
            "period": d.get("period", ""),
            "filing_date": d.get("filing_date", ""),
            "key_alert": _deck_key_alert(k, rep),
            "entity_name": rep["entity"]["entity_name"],
            "summary": rep["summary"],
            "evidence_sha256": rep["evidence_sha256"],
            "charts": [
                {"chart_title": c["chart_title"], "status": c["status"], "lie_factor": c["lie_factor"]}
                for c in rep.get("chart_audits", [])
            ],
            "chart_alerts": sum(
                1 for c in rep.get("chart_audits", []) if c["status"] in {"TRUNCATED_AXIS_DISTORTION", "MILD_VISUAL_DISTORTION", "COMPRESSED_UNDERSTATED_SCALE"}
            ),
        })
    return {"decks": items}


@app.get("/api/scorecard")
def scorecard_json() -> JSONResponse:
    from filinglens.scorecard import build_scorecard
    return JSONResponse(build_scorecard())


@app.get("/scorecard", response_class=HTMLResponse)
def scorecard_html() -> HTMLResponse:
    from filinglens.scorecard import build_scorecard, render_scorecard_html
    return HTMLResponse(render_scorecard_html(build_scorecard()))


CORE_GAAP_METRICS: List[tuple] = [
    ("revenue", "Revenue"),
    ("gross_profit", "Gross Profit"),
    ("gross_margin_pct", "Gross Margin"),
    ("operating_income", "Operating Income"),
    ("net_income", "Net Income"),
    ("eps_diluted", "Diluted EPS"),
    ("operating_cash_flow", "Operating Cash Flow"),
]

BANK_GAAP_METRICS: List[tuple] = [
    ("net_interest_income", "Net Interest Income"),
    ("noninterest_income", "Noninterest Income"),
    ("revenue", "Total Revenue (Net of Interest Expense)"),
    ("pretax_income", "Pre-Tax Income"),
    ("net_income", "Net Income"),
    ("eps_diluted", "Diluted EPS"),
    ("operating_cash_flow", "Operating Cash Flow"),
]


def live_edgar_snapshot(ticker: str, period: str = "latest") -> Dict[str, Any]:
    """Resolve the latest 10-Q/10-K (or annual 10-K) period and sector-native GAAP metrics live from SEC EDGAR XBRL."""
    t = re.sub(r"[^A-Z0-9.\-]", "", ticker.upper().strip())
    if not t:
        raise HTTPException(status_code=400, detail="Ticker required")
    prefer = "annual" if (period or "").lower().strip() in {"annual", "10-k", "fy"} else "latest"
    started = time.time()
    eng = engine()
    try:
        info = eng.resolve_ticker(t)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Ticker {t} not found in SEC EDGAR company_tickers.json")
    try:
        available_periods = eng.get_available_latest_periods(t)
        fy, fp = eng.get_latest_reported_period(t, prefer=prefer)
        facts = eng.get_companyfacts(t)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"SEC EDGAR unavailable: {type(exc).__name__}")
    sector = eng.detect_sector(facts)
    metric_list = BANK_GAAP_METRICS if sector == "bank_financial" else CORE_GAAP_METRICS
    metrics: List[Dict[str, Any]] = []
    for key, label in metric_list:
        try:
            res = eng.resolve_metric(t, key, fy, fp).to_dict()
        except Exception as exc:
            res = {"status": "ERROR", "metric": key, "value": None, "unit": "", "note": type(exc).__name__}
        pf = res.get("primary_fact") or {}
        metrics.append({
            "metric": key,
            "label": label,
            "status": res.get("status"),
            "value": res.get("value"),
            "unit": res.get("unit"),
            "xbrl_tag": pf.get("tag"),
            "form": pf.get("form"),
            "filed": pf.get("filed"),
            "period_end": pf.get("end"),
            "accession": pf.get("accn"),
            "sec_url": pf.get("sec_url"),
            "formula": res.get("formula"),
            "note": res.get("note", ""),
        })
    resolved = sum(1 for m in metrics if m["value"] is not None)
    return {
        "kind": "live_edgar",
        "source": "SEC EDGAR XBRL companyfacts (data.sec.gov)",
        "ticker": info["ticker"],
        "cik": info["cik10"],
        "entity_name": str(facts.get("entityName") or info["title"]),
        "sector": sector,
        "period_mode": prefer,
        "fiscal_year": fy,
        "fiscal_period": fp,
        "available_periods": available_periods,
        "metrics": metrics,
        "resolved_metrics": resolved,
        "total_metrics": len(metrics),
        "elapsed_sec": round(time.time() - started, 2),
    }


def build_edgar_csv(snap: Dict[str, Any]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Ticker", "Period", "Metric", "Claimed", "SEC XBRL", "Delta", "Status", "XBRL Tag", "Form", "Filed", "Accession", "SEC URL"])
    period_lbl = f"FY{snap['fiscal_year']} {snap['fiscal_period']}"
    for m in snap.get("metrics", []):
        val = m.get("value")
        unit = m.get("unit") or ""
        if val is None:
            val_str = ""
        elif unit == "pct":
            val_str = f"{val:.2f}%"
        elif unit == "USD/shares":
            val_str = f"${val:,.2f}"
        else:
            val_str = f"${val / 1e6:,.1f}M" if abs(val) >= 1e6 else f"${val:,.0f}"
        w.writerow([
            snap["ticker"],
            period_lbl,
            m.get("label") or humanize_metric(m.get("metric", "")),
            "",
            val_str,
            "",
            m.get("status") or "",
            m.get("xbrl_tag") or m.get("formula") or "",
            m.get("form") or "",
            m.get("filed") or "",
            m.get("accession") or "",
            m.get("sec_url") or "",
        ])
    return buf.getvalue()


@app.get("/api/edgar/{ticker}")
def edgar_snapshot(ticker: str, period: str = Query("latest")) -> JSONResponse:
    """Live any-ticker SEC EDGAR XBRL snapshot (latest 10-Q/10-K or annual 10-K, sector-native GAAP metrics)."""
    return JSONResponse(live_edgar_snapshot(ticker, period=period))


@app.get("/api/edgar/{ticker}/csv")
def edgar_snapshot_csv(ticker: str, period: str = Query("latest")) -> Response:
    snap = live_edgar_snapshot(ticker, period=period)
    csv_body = build_edgar_csv(snap)
    fname = f"filinglens_{snap['ticker'].lower()}_{snap['fiscal_year']}_{snap['fiscal_period'].lower()}.csv"
    return Response(
        csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.get("/api/reports/{ticker}/csv")
def report_csv(ticker: str) -> Response:
    t = ticker.upper().strip()
    if t in PRELOADED and PRELOADED[t]["json"].exists():
        rep = json.loads(PRELOADED[t]["json"].read_text(encoding="utf-8"))
    else:
        up = UPLOADS / f"{re.sub(r'[^A-Z0-9]', '', t)}_latest.json"
        if not up.exists():
            raise HTTPException(status_code=404, detail=f"No audit report for {ticker!r}")
        rep = json.loads(up.read_text(encoding="utf-8"))
    fname = f"filinglens_{t.lower()}_audit.csv"
    return Response(
        build_report_csv(rep),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


CHART_PRESET_FILES: Dict[str, Path] = {
    "googl_q3_2026_slide09.png": data_path("slides/goog_q3_2026-09.png"),
    "googl_q3_2026_slide11.png": data_path("slides/goog_q3_2026-11.png"),
    "nvda_ndr_slide06.png": data_path("slides/nvda_ndr_p06_1080p.png"),
    "stress_truncated_axis.png": data_path("slides/stress_truncated_axis.png"),
}


@app.get("/charts/{name}")
def chart_preset_image(name: str) -> FileResponse:
    p = CHART_PRESET_FILES.get(name)
    if p is None or not p.exists():
        raise HTTPException(status_code=404, detail="Chart asset not found")
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/reports/{ticker}")
def report_json(ticker: str) -> JSONResponse:
    t = ticker.upper().strip()
    if t not in PRELOADED or not PRELOADED[t]["json"].exists():
        up = UPLOADS / f"{re.sub(r'[^A-Z0-9]', '', t)}_latest.json"
        if up.exists():
            return JSONResponse(json.loads(up.read_text(encoding="utf-8")))
        raise HTTPException(status_code=404, detail=f"No audit report for {ticker!r}")
    return JSONResponse(json.loads(PRELOADED[t]["json"].read_text(encoding="utf-8")))


@app.get("/decks/{ticker}", response_class=HTMLResponse)
def deck_html(ticker: str) -> HTMLResponse:
    t = ticker.upper().strip()
    if t not in PRELOADED or not PRELOADED[t]["html"].exists():
        raise HTTPException(status_code=404, detail="Unknown deck")
    return HTMLResponse(PRELOADED[t]["html"].read_text(encoding="utf-8"))


@app.get("/uploads/{name}")
def uploaded_report(name: str) -> FileResponse:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "", name)
    p = UPLOADS / safe
    if not p.exists() or p.suffix != ".html":
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(p, media_type="text/html")


@app.post("/api/audit")
async def audit(
    ticker: str = Form(...),
    mode: str = Form("deterministic"),
    file: Optional[UploadFile] = File(None),
) -> JSONResponse:
    t = re.sub(r"[^A-Z0-9.\-]", "", ticker.upper().strip())
    if not t:
        raise HTTPException(status_code=400, detail="Ticker required")
    started = time.time()
    try:
        info = engine().resolve_ticker(t)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Ticker {t} not found in SEC EDGAR company_tickers.json")

    if file is None or not file.filename:
        if t in PRELOADED:
            rep = json.loads(PRELOADED[t]["json"].read_text(encoding="utf-8"))
            return JSONResponse({"kind": "preloaded", "ticker": t, "report": rep, "html_url": f"/decks/{t}"})
        return JSONResponse(live_edgar_snapshot(t))

    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="PDF too large (max 60 MB)")
    if not data.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Uploaded file is not a PDF")

    UPLOADS.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(data).hexdigest()
    pdf_path = UPLOADS / f"{digest[:16]}.pdf"
    pdf_path.write_bytes(data)

    known = _known_pdf_hashes().get(digest)
    if known and known == t:
        rep = json.loads(PRELOADED[known]["json"].read_text(encoding="utf-8"))
        return JSONResponse({
            "kind": "preloaded", "ticker": t, "report": rep, "html_url": f"/decks/{known}",
            "note": "Uploaded PDF SHA-256 matches a pre-loaded curated audited deck.",
        })

    nem = nemotron_status()
    notes: List[str] = []
    extraction_mode = "deterministic_text_layer"
    claims: List[SlideClaim] = []
    bridges: List[ReconciliationBridge] = []
    n_pages = _pdf_page_count(pdf_path)

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        if mode == "nemotron":
            if not nem["active"]:
                notes.append("Vision AI mode is not currently enabled on this server; audited using deterministic SEC EDGAR XBRL text extraction.")
            else:
                try:
                    imgs = []
                    for pv in range(1, min(n_pages, 40) + 1):
                        subprocess.run(["pdftoppm", "-png", "-r", "80", "-f", str(pv), "-l", str(pv), str(pdf_path), str(tdp / f"vlm_{pv:03d}")], capture_output=True, timeout=60)
                    imgs = sorted(tdp.glob("vlm_*.png"))
                    payload = NemotronVLClient().extract_slides(t, imgs)
                    claims, bridges = _claims_from_vlm(payload, t)
                    extraction_mode = "nemotron_vl"
                except Exception as exc:
                    notes.append(f"Nemotron extraction failed ({type(exc).__name__}: {exc}); fell back to deterministic mode.")

        ext = extract_claims_from_pdf(pdf_path, t)
        if extraction_mode != "nemotron_vl":
            claims, bridges = ext["claims"], ext["bridges"]
            if not ext["has_text_layer"]:
                notes.append("PDF has no text layer (image-only slides). Deterministic text extraction found no claims; enable Nemotron-3.5-Super-VL mode to extract claims from slide images.")
            elif not claims:
                notes.append("Text layer present but no consolidated financial table rows with period column headers (e.g., 'Q3 2026') were detected.")

        results = RegGDeckAuditor(engine()).audit_deck(claims, bridges) if claims else []
        claim_dicts = _scope_filter(results)

        report = build_json_evidence_report(
            ticker=t,
            entity_name=info["title"],
            cik=info["cik10"],
            sector=engine().detect_sector(engine().get_companyfacts(t)),
            document_title=f"Uploaded deck: {file.filename}",
            pdf_path=pdf_path,
            model_name=nem["model"],
            mode=f"live upload · {extraction_mode} + live SEC EDGAR XBRL",
            claims=[],
            chart_audits=[],
        )
        report["claims"] = claim_dicts
        report["summary"].update(_summary_from_dicts(claim_dicts))
        body = {k: v for k, v in report.items() if k != "evidence_sha256"}
        report["evidence_sha256"] = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        report["document"]["uploaded_file_name"] = file.filename
        report["extraction"] = {
            "mode": extraction_mode,
            "pages": n_pages,
            "text_layer_chars": ext["text_chars"],
            "bridges_detected": len(bridges),
            "notes": notes,
        }

        pages_of_interest = sorted({c["slide_number"] for c in claim_dicts if c.get("slide_number")})[:3] or [1]
        previews = _render_pages(pdf_path, tdp, [p for p in pages_of_interest if 1 <= p <= max(n_pages, 1)])
        html_name = f"{t}_{digest[:12]}.html"
        render_html_report(
            report,
            slide_previews=[
                {"title": f"Uploaded deck — page {p['page']}", "image_path": str(UPLOADS / "__no_preview__.png"), "caption": ""} for p in previews
            ],
            output_html_path=UPLOADS / html_name,
        )
        # render_html_report embeds images from paths; inject rendered previews directly.
        html_txt = (UPLOADS / html_name).read_text(encoding="utf-8")
        for p in previews:
            html_txt = html_txt.replace('<img src="" ', f'<img src="{p["data_uri"]}" ', 1)
        (UPLOADS / html_name).write_text(html_txt, encoding="utf-8")

    (UPLOADS / f"{t}_latest.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return JSONResponse({
        "kind": "upload",
        "ticker": t,
        "report": report,
        "html_url": f"/uploads/{html_name}",
        "page_previews": previews,
        "notes": notes,
        "elapsed_sec": round(time.time() - started, 2),
    })

_FAVICON_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><rect width='32' height='32' rx='8' fill='#0ea5e9'/>"
    "<text x='16' y='22' font-size='14' font-family='sans-serif' font-weight='bold' fill='white' text-anchor='middle'>FL</text></svg>"
)


@app.get("/favicon.ico", include_in_schema=False)
@app.get("/favicon.svg", include_in_schema=False)
def favicon():
    from fastapi.responses import Response
    return Response(_FAVICON_SVG, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})
