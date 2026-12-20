"""Eight-filer verified benchmark scorecard (+ standalone truncated-axis calibration test).

Aggregates the pre-audited SEC EDGAR evidence reports (NVDA, JPM, TSLA, META, GOOGL, AAPL, MSFT, AMZN)
and the standalone synthetic truncated-axis stress test into a machine-readable JSON scorecard and a
clean HTML summary table. Never mixes synthetic test charts into any real company's row.
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports"

DECK_ORDER = ["NVDA", "JPM", "TSLA", "META", "GOOGL", "AAPL", "MSFT", "AMZN"]


def build_scorecard() -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    for key in DECK_ORDER:
        p = REPORTS / f"{key.lower()}_audit_report.json"
        if not p.exists():
            continue
        rep = json.loads(p.read_text(encoding="utf-8"))
        s = rep["summary"]
        charts = [
            {
                "title": c["chart_title"],
                "status": c["status"],
                "lie_factor": c.get("lie_factor"),
            }
            for c in rep.get("chart_audits", [])
        ]
        rows.append({
            "ticker": rep["entity"]["ticker"],
            "entity_name": rep["entity"]["entity_name"],
            "sector": rep["entity"]["sector"],
            "document_title": rep["document"]["title"],
            "claims": s["total_claims"],
            "verified_gaap": s["verified_gaap"],
            "verified_non_gaap_reconciled": s["verified_non_gaap_reconciled"],
            "discrepancies": s["discrepancies"],
            "not_applicable_for_sector": s.get("not_applicable_for_sector", 0),
            "charts": charts,
            "evidence_sha256": rep["evidence_sha256"],
        })

    real_charts = [c for r in rows for c in r["charts"]]
    totals = {
        "decks": len(rows),
        "claims": sum(r["claims"] for r in rows),
        "gaap_verified": sum(r["verified_gaap"] for r in rows),
        "non_gaap_reconciled": sum(r["verified_non_gaap_reconciled"] for r in rows),
        "discrepancies": sum(r["discrepancies"] for r in rows),
        "real_charts_audited": len(real_charts),
        "real_charts_honest": sum(1 for c in real_charts if c["status"] == "HONEST_SCALE"),
        "real_charts_mild_distortion": sum(1 for c in real_charts if c["status"] in {"MILD_VISUAL_DISTORTION", "COMPRESSED_UNDERSTATED_SCALE"}),
        "real_charts_truncated_axis": sum(1 for c in real_charts if c["status"] == "TRUNCATED_AXIS_DISTORTION"),
    }

    stress_entry = None
    stress_p = REPORTS / "stress_audit_report.json"
    if stress_p.exists():
        srep = json.loads(stress_p.read_text(encoding="utf-8"))
        if srep.get("chart_audits"):
            sc = srep["chart_audits"][0]
            stress_entry = {
                "title": sc["chart_title"],
                "status": sc["status"],
                "lie_factor": sc.get("lie_factor"),
            }

    return {
        "schema_version": "filinglens.scorecard.v1",
        "title": "8-Company SEC EDGAR Benchmark Scorecard",
        "decks": rows,
        "totals": totals,
        "stress_test": stress_entry,
    }


def _lf(c: Dict[str, Any]) -> str:
    return f"{c['lie_factor']:.2f}x" if c.get("lie_factor") is not None else "n/a"


def _chart_cell(charts: List[Dict[str, Any]]) -> str:
    if not charts:
        return '<span class="muted">No bar charts</span>'
    parts = []
    for c in charts:
        cls = "ok" if c["status"] == "HONEST_SCALE" else ("bad" if c["status"] == "TRUNCATED_AXIS_DISTORTION" else "warn")
        title = c["title"]
        if " — " in title:
            title = title.split(" — ", 1)[1]
        parts.append(f'<div class="ch {cls}">{html.escape(title)}: <strong>{_lf(c)}</strong></div>')
    return "".join(parts)


def render_scorecard_html(card: Dict[str, Any]) -> str:
    t = card["totals"]
    body_rows = []
    for r in card["decks"]:
        disc_cls = "bad" if r["discrepancies"] else "ok"
        body_rows.append(
            f"<tr>"
            f'<td><strong><a href="/decks/{html.escape(r["ticker"])}">{html.escape(r["ticker"])}</a></strong>'
            f'<div class="muted">{html.escape(r["entity_name"])}</div></td>'
            f'<td>{html.escape(r["document_title"])}<div class="muted">{html.escape(r["sector"].replace("_", " ").title())}</div></td>'
            f'<td class="num">{r["claims"]}</td>'
            f'<td class="num ok">{r["verified_gaap"]}</td>'
            f'<td class="num blue">{r["verified_non_gaap_reconciled"]}</td>'
            f'<td class="num {disc_cls}">{r["discrepancies"]}</td>'
            f'<td>{_chart_cell(r["charts"])}</td>'
            f'<td><a class="report-link" href="/decks/{html.escape(r["ticker"])}">Open report &rarr;</a></td>'
            f"</tr>"
        )
    stress = card.get("stress_test")
    stress_txt = (
        f'Standalone calibration test (excluded from issuer rows): Lie Factor <strong>{_lf(stress)}</strong> '
        f'({html.escape(stress["status"].replace("_", " ").lower())}). <a href="/decks/STRESS">View calibration test</a>'
        if stress else ""
    )
    disc_color = "#f87171" if t["discrepancies"] else "#10b981"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8" /><meta name="viewport" content="width=device-width,initial-scale=1" />
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><rect width='32' height='32' rx='8' fill='%230ea5e9'/><text x='16' y='22' font-size='14' font-family='sans-serif' font-weight='bold' fill='white' text-anchor='middle'>FL</text></svg>" />
<title>FilingLens — {html.escape(card["title"])}</title>
<style>
  body{{margin:0;background:#0b1120;color:#f8fafc;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif;line-height:1.45}}
  .top-nav{{display:flex;justify-content:space-between;align-items:center;padding:12px 28px;background:#0f172a;border-bottom:1px solid #334155;font-size:13px}}
  .top-nav a{{color:#38bdf8;text-decoration:none;font-weight:600}}
  .top-nav a:hover{{text-decoration:underline}}
  .wrap{{max-width:1360px;margin:0 auto;padding:28px 28px 44px}}
  h1{{margin:0 0 6px;font-size:26px}} .muted{{color:#94a3b8;font-size:12px}}
  a{{color:#38bdf8;text-decoration:none}} a:hover{{text-decoration:underline}}
  .kpis{{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:12px;margin:20px 0}}
  .kpi{{background:#111827;border:1px solid #334155;border-radius:12px;padding:14px 16px}}
  .kpi .l{{font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.06em}}
  .kpi .v{{font-size:26px;font-weight:800;margin-top:4px}}
  table{{width:100%;border-collapse:collapse;background:#111827;border:1px solid #334155;border-radius:12px;overflow:hidden;font-size:13px}}
  th{{text-align:left;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:#94a3b8;padding:12px;border-bottom:1px solid #334155;background:#0f172a}}
  td{{padding:12px;border-bottom:1px solid #1e293b;vertical-align:top}}
  td.num{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
  .ok{{color:#34d399}} .blue{{color:#60a5fa}} .warn{{color:#fbbf24}} .bad{{color:#f87171}}
  .ch{{font-size:12px;margin-bottom:3px}} .report-link{{font-size:12px;font-weight:600;white-space:nowrap}}
  .note{{margin-top:16px;padding:12px 14px;background:#111827;border:1px solid #334155;border-radius:10px;font-size:12.5px;color:#cbd5e1}}
  @media (max-width:960px){{.kpis{{grid-template-columns:repeat(2,minmax(0,1fr))}}}}
</style></head><body>
<nav class="top-nav">
  <a href="/">&larr; FilingLens Dashboard</a>
  <span class="muted">8-Filer SEC EDGAR Benchmark</span>
</nav>
<div class="wrap">
<h1>FilingLens &mdash; Verified Benchmark Scorecard</h1>
<div class="muted">{html.escape(card["title"])}. Every real S&amp;P 500 issuer row links to its full slide-and-XBRL audit report.</div>
<div class="kpis">
 <div class="kpi"><div class="l">S&amp;P 500 Filers</div><div class="v">{t["decks"]}</div></div>
 <div class="kpi"><div class="l">Claims Audited</div><div class="v">{t["claims"]}</div></div>
 <div class="kpi"><div class="l">GAAP Verified</div><div class="v" style="color:#10b981">{t["gaap_verified"]}</div></div>
 <div class="kpi"><div class="l">Non-GAAP Reconciled</div><div class="v" style="color:#60a5fa">{t["non_gaap_reconciled"]}</div></div>
 <div class="kpi"><div class="l">Discrepancies</div><div class="v" style="color:{disc_color}">{t["discrepancies"]}</div></div>
 <div class="kpi"><div class="l">Charts Audited</div><div class="v">{t["real_charts_audited"]}</div></div>
</div>
<table><thead><tr><th>Ticker</th><th>Earnings Deck</th><th class="num">Claims</th><th class="num">GAAP Verified</th><th class="num">Reg G Bridges</th><th class="num">Discrepancies</th><th>Chart Scale Audit</th><th>Report</th></tr></thead>
<tbody>{"".join(body_rows)}</tbody></table>
<div class="note">Real deck charts: {t["real_charts_honest"]} honest scale &middot; {t["real_charts_mild_distortion"]} mild/compressed variance &middot; {t["real_charts_truncated_axis"]} truncated-axis alerts. {stress_txt}</div>
<div class="note muted">Lie Factor = (visual bar growth) / (underlying data growth). Classification: &lt;0.95x Compressed / Understated Scale &middot; 0.95&ndash;1.05x Honest Scale &middot; 1.05&ndash;1.50x Mild Distortion &middot; &gt;1.50x Truncated-Axis Distortion.</div>
</div></body></html>"""


def write_scorecard() -> Dict[str, Any]:
    card = build_scorecard()
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / "benchmark_scorecard.json").write_text(json.dumps(card, indent=2), encoding="utf-8")
    (REPORTS / "benchmark_scorecard.html").write_text(render_scorecard_html(card), encoding="utf-8")
    return card
