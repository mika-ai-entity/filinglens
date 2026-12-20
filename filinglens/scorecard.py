"""Eight-filer verified benchmark scorecard (+ truncated-axis stress test).

Aggregates the curated per-deck audit reports in reports/ into
reports/benchmark_scorecard.json and reports/benchmark_scorecard.html.
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports"

DECKS: List[Dict[str, str]] = [
    {"key": "NVDA", "report": "nvda_audit_report.json", "deck": "NVIDIA 2026 Non-Deal Roadshow (Sept 2026)", "sector": "Semiconductors"},
    {"key": "JPM", "report": "jpm_audit_report.json", "deck": "JPMorgan Chase 4Q25 Earnings Release Financial Supplement", "sector": "Bank"},
    {"key": "TSLA", "report": "tsla_audit_report.json", "deck": "Tesla Q3 2026 Update (SEC 8-K Exhibit 99.1)", "sector": "Automotive / Energy"},
    {"key": "META", "report": "meta_audit_report.json", "deck": "Meta Q3 2026 Earnings Presentation", "sector": "Internet / Platforms"},
    {"key": "GOOGL", "report": "googl_audit_report.json", "deck": "Alphabet Q3 2026 Earnings Slides", "sector": "Internet / Cloud"},
    {"key": "AAPL", "report": "aapl_audit_report.json", "deck": "Apple FY2026 Q4 Earnings Release (SEC 8-K Exhibit 99.1)", "sector": "Consumer Technology"},
    {"key": "MSFT", "report": "msft_audit_report.json", "deck": "Microsoft FY27 Q1 Earnings Call Slides", "sector": "Software / Cloud"},
    {"key": "AMZN", "report": "amzn_audit_report.json", "deck": "Amazon Q3 2026 Webcast Slides", "sector": "E-commerce / Cloud"},
]


def build_scorecard() -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    for d in DECKS:
        p = REPORTS / d["report"]
        if not p.exists():
            continue
        rep = json.loads(p.read_text(encoding="utf-8"))
        s = rep["summary"]
        charts = [
            {
                "chart_title": c["chart_title"],
                "status": c["status"],
                "lie_factor": c["lie_factor"],
                "stress_test": "Stress Test" in c["chart_title"],
            }
            for c in rep.get("chart_audits", [])
        ]
        rows.append({
            "ticker": d["key"],
            "entity_name": rep["entity"]["entity_name"],
            "cik": rep["entity"]["cik"],
            "deck": d["deck"],
            "sector": d["sector"],
            "claims": s["total_claims"],
            "gaap_verified": s["verified_gaap"],
            "non_gaap_reconciled": s["verified_non_gaap_reconciled"],
            "not_applicable_for_sector": s.get("not_applicable_for_sector", 0),
            "discrepancies": s["discrepancies"],
            "charts": charts,
            "evidence_sha256": rep["evidence_sha256"],
            "report_html": f"/decks/{d['key']}",
            "report_json": f"/api/reports/{d['key']}",
        })
    real_charts = [c for r in rows for c in r["charts"] if not c["stress_test"]]
    totals = {
        "decks": len(rows),
        "claims": sum(r["claims"] for r in rows),
        "gaap_verified": sum(r["gaap_verified"] for r in rows),
        "non_gaap_reconciled": sum(r["non_gaap_reconciled"] for r in rows),
        "discrepancies": sum(r["discrepancies"] for r in rows),
        "real_charts_audited": len(real_charts),
        "real_charts_honest": sum(1 for c in real_charts if c["status"] == "HONEST_SCALE"),
        "real_charts_mild_distortion": sum(1 for c in real_charts if c["status"] == "MILD_VISUAL_DISTORTION"),
        "real_charts_truncated_axis": sum(1 for c in real_charts if c["status"] == "TRUNCATED_AXIS_DISTORTION"),
    }
    stress = [c for r in rows for c in r["charts"] if c["stress_test"]]
    return {
        "schema_version": "filinglens.scorecard.v1",
        "title": "FilingLens verified benchmark: real public earnings decks audited against SEC EDGAR XBRL",
        "totals": totals,
        "stress_test": stress[0] if stress else None,
        "decks": rows,
    }


def _lf(c: Dict[str, Any]) -> str:
    lf = c.get("lie_factor")
    return "n/a" if lf is None else f"{lf:.2f}x"


def _short(title: str) -> str:
    t = title.replace("VisDeception Stress Test", "Synthetic stress test")
    for prefix in ("Meta Q3 2026 Earnings Presentation ", "Alphabet Q3 2026 Earnings Slides ", "Tesla Q3 2026 Update ", "NVIDIA ", "Microsoft FY27 Q1 Earnings Call Slides ", "Amazon Q3 2026 Webcast Slides "):
        if t.startswith(prefix):
            t = t[len(prefix):]
    t = t.replace("Page ", "Slide ")
    for suffix in (", y-axis starts at $70,000", ", y-axis starts at $0", ", y-axis starts at $15,000",
                   ", y-axis starts at $2,500", ", no y-axis labels"):
        t = t.replace(suffix, "")
    t = t.replace(" ($ millions, segment)", " (segment)").replace(" ($ millions)", "").replace(" ($ Billions)", "")
    return t


def render_scorecard_html(card: Dict[str, Any]) -> str:
    body_rows = []
    for r in card["decks"]:
        charts = "<br/>".join(
            f'{html.escape(_short(c["chart_title"]))}: '
            f'<strong>{_lf(c)}</strong> <span class="st {html.escape(c["status"])}">{html.escape(c["status"].replace("_", " ").title())}</span>'
            for c in r["charts"]
        ) or "&mdash;"
        na = f' (+{r["not_applicable_for_sector"]} sector N/A)' if r["not_applicable_for_sector"] else ""
        body_rows.append(
            "<tr>"
            f'<td><a href="{r["report_html"]}"><strong>{html.escape(r["ticker"])}</strong></a><br/><span class="muted">{html.escape(r["entity_name"])} &middot; CIK {html.escape(r["cik"])}</span></td>'
            f'<td>{html.escape(r["deck"])}<br/><span class="muted">{html.escape(r["sector"])}</span></td>'
            f'<td class="num">{r["claims"]}</td>'
            f'<td class="num">{r["gaap_verified"]}{na}</td>'
            f'<td class="num">{r["non_gaap_reconciled"]}</td>'
            f'<td class="num">{r["discrepancies"]}</td>'
            f"<td>{charts}</td>"
            f'<td class="mono"><a href="{r["report_json"]}">{html.escape(r["evidence_sha256"][:16])}&hellip;</a></td>'
            "</tr>"
        )
    t = card["totals"]
    stress = card.get("stress_test")
    stress_txt = (
        f'Synthetic truncated-axis stress test: Lie Factor <strong>{_lf(stress)}</strong> '
        f'({html.escape(stress["status"].replace("_", " ").lower())}). <a href="/decks/STRESS">Open stress-test evidence</a>'
        if stress else ""
    )
    disc_color = "#ef4444" if t["discrepancies"] else "#10b981"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>FilingLens - Verified Benchmark Scorecard</title>
<style>
 body {{ margin:0; background:#0b1120; color:#f8fafc; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,sans-serif; }}
 .wrap {{ max-width:1400px; margin:0 auto; padding:28px; }}
 h1 {{ margin:0 0 6px; font-size:26px; }} .muted {{ color:#94a3b8; font-size:12px; }}
 a {{ color:#38bdf8; text-decoration:none; }}
 .kpis {{ display:grid; grid-template-columns:repeat(6,minmax(0,1fr)); gap:12px; margin:20px 0; }}
 .kpi {{ background:#111827; border:1px solid #334155; border-radius:12px; padding:14px 16px; }}
 .kpi .l {{ font-size:11px; color:#94a3b8; text-transform:uppercase; letter-spacing:.08em; }} .kpi .v {{ font-size:26px; font-weight:800; margin-top:4px; }}
 table {{ width:100%; border-collapse:collapse; background:#111827; border:1px solid #334155; border-radius:12px; overflow:hidden; }}
 th, td {{ padding:10px 12px; border-bottom:1px solid #1f2937; text-align:left; vertical-align:top; font-size:13px; }}
 th {{ font-size:11px; text-transform:uppercase; letter-spacing:.08em; color:#94a3b8; background:#0f172a; }}
 td.num {{ text-align:right; font-variant-numeric:tabular-nums; }} .mono {{ font-family:ui-monospace,Menlo,monospace; font-size:12px; }}
 .st {{ font-size:11px; padding:1px 6px; border-radius:999px; border:1px solid #334155; white-space:nowrap; }}
 .HONEST_SCALE {{ color:#6ee7b7; }} .MILD_VISUAL_DISTORTION {{ color:#fcd34d; }} .TRUNCATED_AXIS_DISTORTION {{ color:#fca5a5; }}
 .note {{ margin-top:16px; color:#cbd5e1; font-size:13px; }}
</style></head><body><div class="wrap">
<h1>FilingLens &mdash; Verified Benchmark Scorecard</h1>
<div class="muted">{html.escape(card["title"])}. Each row links to its visual evidence report and SHA-256 JSON evidence digest.</div>
<div class="kpis">
 <div class="kpi"><div class="l">Real decks</div><div class="v">{t["decks"]}</div></div>
 <div class="kpi"><div class="l">Claims audited</div><div class="v">{t["claims"]}</div></div>
 <div class="kpi"><div class="l">GAAP verified</div><div class="v" style="color:#10b981">{t["gaap_verified"]}</div></div>
 <div class="kpi"><div class="l">Non-GAAP reconciled</div><div class="v" style="color:#60a5fa">{t["non_gaap_reconciled"]}</div></div>
 <div class="kpi"><div class="l">Discrepancies</div><div class="v" style="color:{disc_color}">{t["discrepancies"]}</div></div>
 <div class="kpi"><div class="l">Real charts audited (CV)</div><div class="v">{t["real_charts_audited"]}</div></div>
</div>
<table><thead><tr><th>Ticker</th><th>Deck</th><th>Claims</th><th>GAAP verified</th><th>Non-GAAP Reg G bridges</th><th>Discrepancies</th><th>Chart Lie Factor (CV)</th><th>Evidence SHA-256</th></tr></thead>
<tbody>{"".join(body_rows)}</tbody></table>
<div class="note">Real deck charts: {t["real_charts_honest"]} honest &middot; {t["real_charts_mild_distortion"]} mild distortion &middot; {t["real_charts_truncated_axis"]} truncated-axis alerts. {stress_txt}</div>
<div class="note muted">Lie Factor = (effect size shown in the graphic) / (effect size in the data), measured from pixel bar heights. Honest range 0.95&ndash;1.05; 1.50 or higher is flagged as truncated-axis distortion. Segment charts are audited for geometry only.</div>
</div></body></html>"""


def write_scorecard() -> Dict[str, Any]:
    card = build_scorecard()
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / "benchmark_scorecard.json").write_text(json.dumps(card, indent=2), encoding="utf-8")
    (REPORTS / "benchmark_scorecard.html").write_text(render_scorecard_html(card), encoding="utf-8")
    return card
