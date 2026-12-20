#!/usr/bin/env python3
"""Build the static, fully client-side FilingLens demo for GitHub Pages.

Usage:  python3 scripts/build_pages.py [--out site]

Outputs (all relative links, so the site works under a project sub-path such as
https://<user>.github.io/filinglens/ with no backend):
  index.html                       dashboard: 6 one-click decks, embedded evidence reports,
                                   client-side Tufte Lie Factor calculator
  scorecard.html                   5-company SEC EDGAR benchmark scorecard
  reports/<key>_audit_report.html  side-by-side visual evidence reports
  reports/<key>_audit_report.json  SHA-256 JSON evidence digests
  .nojekyll
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from filinglens.scorecard import build_scorecard, render_scorecard_html  # noqa: E402

REPORTS = ROOT / "reports"
DASHBOARD = ROOT / "filinglens" / "static" / "index.html"
REPO_URL = "https://github.com/mika-ai-entity/filinglens"

DECKS: List[Dict[str, str]] = [
    {"key": "NVDA", "label": "NVIDIA NDR Sept 2026", "subtitle": "Non-Deal Roadshow \u00b7 Gold standard \u00b7 CV Lie Factor"},
    {"key": "JPM", "label": "JPMorgan 4Q25 Supplement", "subtitle": "Bank sector \u00b7 Derived Q4 \u00b7 Managed-basis Reg G bridge"},
    {"key": "TSLA", "label": "Tesla Q3 2026 Update", "subtitle": "Automotive/Energy \u00b7 YTD-derived cash flow \u00b7 Adjusted EBITDA Reg G"},
    {"key": "META", "label": "Meta Q3 2026 Earnings Presentation", "subtitle": "Internet/Platforms \u00b7 FCF incl. finance leases \u00b7 3 honest bar charts"},
    {"key": "GOOGL", "label": "Alphabet Q3 2026 Earnings Slides", "subtitle": "Internet/Cloud \u00b7 FCF Reg G \u00b7 real truncated-axis charts caught"},
    {"key": "STRESS", "label": "Truncated-Axis Stress Test (22.20x)", "subtitle": "Synthetic VisDeception Guard chart \u00b7 y-axis starts at $88B"},
]



def report_html_name(key: str) -> str:
    return f"reports/{key.lower()}_audit_report.html"


def report_json_name(key: str) -> str:
    return f"reports/{key.lower()}_audit_report.json"


def deck_items() -> List[Dict[str, Any]]:
    items = []
    for d in DECKS:
        rep = json.loads((REPORTS / report_json_name(d["key"]).split("/", 1)[1]).read_text(encoding="utf-8"))
        charts = rep.get("chart_audits", [])
        items.append({
            "key": d["key"],
            "label": d["label"],
            "subtitle": d["subtitle"],
            "entity_name": rep["entity"]["entity_name"],
            "summary": rep["summary"],
            "evidence_sha256": rep["evidence_sha256"],
            "charts": [{"chart_title": c["chart_title"], "status": c["status"], "lie_factor": c["lie_factor"]} for c in charts],
            "chart_alerts": sum(1 for c in charts if c["status"] in {"TRUNCATED_AXIS_DISTORTION", "MILD_VISUAL_DISTORTION"}),
            "html": report_html_name(d["key"]),
            "json": report_json_name(d["key"]),
        })
    return items


def dashboard_style() -> str:
    src = DASHBOARD.read_text(encoding="utf-8")
    s = src.index("<style>")
    e = src.index("</style>") + len("</style>")
    return src[s:e]


FAVICON = (
    "<link rel=\"icon\" href=\"data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>"
    "<rect width='32' height='32' rx='8' fill='%230ea5e9'/><text x='16' y='22' font-size='14' "
    "font-family='sans-serif' font-weight='bold' fill='white' text-anchor='middle'>FL</text></svg>\" />"
)

EXTRA_CSS = """<style>
  .topnav { display:flex; gap:10px; flex-wrap:wrap; align-items:center; }
  .topnav a { text-decoration:none; font-size:13px; font-weight:600; padding:8px 14px; border-radius:10px; border:1px solid var(--border); color:var(--text); background:var(--surface); }
  .topnav a.cta { background:linear-gradient(135deg,#0ea5e9,#2563eb); border-color:transparent; color:#fff; }
  .topnav a:hover { border-color:var(--accent); }
  .lf-grid { display:grid; grid-template-columns: 1.1fr 1fr; gap:18px; }
  .lf-inputs { display:grid; grid-template-columns: repeat(2, minmax(0,1fr)); gap:12px; }
  .lf-inputs .grp { background:#0f172a; border:1px solid var(--border); border-radius:12px; padding:12px 14px; }
  .lf-inputs .grp h3 { margin:0 0 10px; font-size:13px; color:var(--accent); letter-spacing:.06em; text-transform:uppercase; }
  input[type=number] { width:100%; background:#0b1120; color:var(--text); border:1px solid var(--border); border-radius:10px; padding:10px 12px; font:inherit; font-size:14px; }
  .presets { display:flex; gap:8px; flex-wrap:wrap; margin-top:12px; }
  .presets button { font:inherit; font-size:12px; cursor:pointer; color:#cbd5e1; background:var(--card); border:1px solid var(--border); border-radius:999px; padding:6px 12px; }
  .presets button:hover { border-color:var(--accent); color:#fff; }
  .lf-result { background:#0f172a; border:1px solid var(--border); border-radius:12px; padding:16px 18px; display:flex; flex-direction:column; gap:10px; }
  .lf-value { font-size:44px; font-weight:800; letter-spacing:-0.02em; line-height:1; }
  .lf-verdict { display:inline-block; align-self:flex-start; font-size:12px; font-weight:700; padding:5px 10px; border-radius:999px; }
  .lf-bars { display:flex; align-items:flex-end; gap:22px; height:120px; margin-top:6px; padding:0 6px; border-bottom:2px solid #475569; }
  .lf-bar { width:54px; background:linear-gradient(180deg,#38bdf8,#2563eb); border-radius:4px 4px 0 0; position:relative; min-height:2px; }
  .lf-bar span { position:absolute; top:-18px; left:0; right:0; text-align:center; font-size:11px; color:#cbd5e1; }
  .lf-barlbl { display:flex; gap:22px; padding:4px 6px 0; font-size:11px; color:var(--muted); }
  .lf-barlbl div { width:54px; text-align:center; }
  .formula { font-family: ui-monospace, Menlo, monospace; font-size:12px; color:#cbd5e1; background:#0b1120; border:1px solid var(--border); border-radius:8px; padding:8px 10px; }
  @media (max-width: 980px) { .lf-grid { grid-template-columns: 1fr; } }
</style>"""


def build_index(items: List[Dict[str, Any]]) -> str:
    style = dashboard_style()
    data = json.dumps(items, ensure_ascii=False).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<meta name="description" content="FilingLens: investor-deck claims audited against SEC EDGAR XBRL, Reg G reconciliation, and computer-vision Tufte Lie Factor chart audits." />
<title>FilingLens \u2014 Multimodal SEC EDGAR Deck Auditor</title>
{FAVICON}
{style}
{EXTRA_CSS}
</head>
<body>
<div class="wrap">
  <header class="top">
    <div class="brand">
      <div class="logo">FL</div>
      <div>
        <h1>FilingLens</h1>
        <div class="tagline">Investor-deck claims audited against SEC EDGAR XBRL \u00b7 Reg G cross-slide reconciliation \u00b7 Deterministic CV Tufte Lie Factor</div>
      </div>
    </div>
    <div style="display:flex;flex-direction:column;gap:10px;align-items:flex-end">
      <nav class="topnav" aria-label="Primary">
        <a class="cta" href="scorecard.html">5-Company SEC EDGAR Benchmark Scorecard \u2192</a>
        <a href="{REPO_URL}" target="_blank" rel="noopener">GitHub repository \u2197</a>
      </nav>
      <div class="health">
        <span class="chip"><span class="dot on"></span>SEC EDGAR XBRL engine</span>
        <span class="chip"><span class="dot on"></span>CV geometry \u00b7 Tufte Lie Factor</span>
        <span class="chip"><span class="dot on"></span>Static demo \u00b7 runs fully in your browser</span>
      </div>
    </div>
  </header>

  <h2 class="sec">One-click pre-loaded audited decks <span class="score-link"><a href="scorecard.html">Open 5-deck benchmark scorecard \u2192</a></span></h2>
  <div class="decks" id="decks"></div>

  <h2 class="sec" id="calc">Interactive Tufte Lie Factor calculator</h2>
  <div class="panel">
    <div class="lf-grid">
      <div>
        <div class="lf-inputs">
          <div class="grp">
            <h3>Bar A</h3>
            <label for="aPx">Bar A pixel height</label>
            <input type="number" id="aPx" min="0" step="any" value="33" />
            <label for="aVal" style="margin-top:10px">Bar A stated value</label>
            <input type="number" id="aVal" min="0" step="any" value="15157" />
          </div>
          <div class="grp">
            <h3>Bar B</h3>
            <label for="bPx">Bar B pixel height</label>
            <input type="number" id="bPx" min="0" step="any" value="349" />
            <label for="bVal" style="margin-top:10px">Bar B stated value</label>
            <input type="number" id="bVal" min="0" step="any" value="30709" />
          </div>
        </div>
        <div class="presets" aria-label="Presets">
          <span class="muted" style="font-size:12px;align-self:center">Load a measured chart:</span>
          <button type="button" data-preset="googl_cloud">Alphabet Cloud revenue (9.33x)</button>
          <button type="button" data-preset="googl_capex">Alphabet capex (8.46x)</button>
          <button type="button" data-preset="nvda">NVIDIA buybacks (1.05x)</button>
          <button type="button" data-preset="stress">Stress test (22.20x)</button>
        </div>
        <div class="hint">Lie Factor = (effect size shown in the graphic) / (effect size in the data). The bar with the smaller stated value is the reference. Honest range 0.95\u20131.05; 1.50 or higher (or 0.67 or lower) is flagged as truncated-axis distortion. Same formula and thresholds as the FilingLens CV engine.</div>
      </div>
      <div class="lf-result" aria-live="polite">
        <div class="muted" style="font-size:11px;letter-spacing:.08em">TUFTE LIE FACTOR</div>
        <div class="lf-value" id="lfValue">\u2014</div>
        <div><span class="lf-verdict" id="lfVerdict">\u2014</span></div>
        <div class="formula" id="lfFormula"></div>
        <div style="display:flex;gap:24px;align-items:flex-end;flex-wrap:wrap">
          <div><div class="lf-bars" id="lfBars"></div><div class="lf-barlbl" id="lfBarLbl"></div></div>
        </div>
        <div class="muted" id="lfNote" style="font-size:12px"></div>
      </div>
    </div>
  </div>

  <div class="viewer-head">
    <div class="viewer-title" id="viewerTitle">Audit report</div>
    <div class="viewer-actions">
      <a id="openHtml" href="#" target="_blank" rel="noopener">Open full report \u2197</a>
      <a id="openJson" href="#" target="_blank" rel="noopener">SHA-256 JSON evidence \u2197</a>
    </div>
  </div>
  <div class="frame-wrap"><iframe id="viewer" title="FilingLens audit report"></iframe></div>

  <footer>
    <span>FilingLens v1 \u00b7 MIT License \u00b7 Evidence reports are content-addressed (SHA-256) \u00b7 SEC data: data.sec.gov XBRL companyfacts</span>
    <span><a href="scorecard.html" style="color:var(--accent);text-decoration:none">Benchmark scorecard</a> \u00b7 <a href="{REPO_URL}" style="color:var(--accent);text-decoration:none">Source on GitHub</a></span>
  </footer>
</div>

<script id="deck-data" type="application/json">{data}</script>
<script>
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[c]));
const DECKS = JSON.parse($("deck-data").textContent);

function chartLf(x) {{
  const c = (x.charts || []).filter(c => c.lie_factor !== null && c.lie_factor !== undefined);
  if (!c.length) return "";
  return " \u00b7 LF " + c.map(c => c.lie_factor.toFixed(2) + "x").join(" / ");
}}

function renderDecks() {{
  $("decks").innerHTML = DECKS.map(x => {{
    const s = x.summary;
    return '<button class="deck' + (x.key === "STRESS" ? " stress" : "") + '" data-key="' + esc(x.key) + '">' +
      '<div class="k">' + esc(x.key) + ' \u00b7 ' + esc(x.entity_name) + '</div>' +
      '<div class="t">' + esc(x.label) + '</div>' +
      '<div class="s">' + esc(x.subtitle) + '</div>' +
      '<div class="m">' +
        (x.key === "STRESS" ? "" : '<span class="mini g">' + s.verified_gaap + ' GAAP verified</span>') +
        (x.key === "STRESS" ? "" : '<span class="mini b">' + s.verified_non_gaap_reconciled + ' Non-GAAP reconciled</span>') +
        (x.key === "STRESS" ? "" : '<span class="mini ' + (s.discrepancies ? "r" : "") + '">' + s.discrepancies + ' discrepancies</span>') +
        '<span class="mini ' + ((x.chart_alerts || 0) ? "r" : "") + '">' + s.charts_audited + ' chart' + (s.charts_audited === 1 ? "" : "s") + ' \u00b7 CV' + chartLf(x) + '</span>' +
      '</div>' +
      '<div class="s mono" style="margin-top:10px">SHA-256 ' + esc(x.evidence_sha256.slice(0, 24)) + '\u2026</div>' +
    '</button>';
  }}).join("");
}}

function selectDeck(key, push) {{
  const x = DECKS.find(d => d.key === key) || DECKS[0];
  document.querySelectorAll(".deck").forEach(b => b.classList.toggle("active", b.dataset.key === x.key));
  $("viewer").src = x.html;
  $("openHtml").href = x.html;
  $("openJson").href = x.json;
  $("viewerTitle").textContent = x.label + " \u2014 visual evidence report";
  if (push !== false && history.replaceState) history.replaceState(null, "", "#" + x.key);
}}
window.selectDeck = selectDeck;
$("decks").addEventListener("click", (ev) => {{ const b = ev.target.closest(".deck"); if (b) selectDeck(b.dataset.key); }});

// ---- Tufte Lie Factor calculator (client-side, mirrors filinglens/chart_geometry.py) ----
const PRESETS = {{
  googl_cloud: [33, 15157, 349, 30709],
  googl_capex: null,
  nvda: [16, 10, 66, 40],
  stress: [78, 92, 285, 103],
}};

function classify(lf) {{
  if (lf >= 0.95 && lf <= 1.05) return ["HONEST SCALE", "#065f46", "#d1fae5"];
  if (lf >= 1.50 || lf <= 0.67) return ["TRUNCATED-AXIS DISTORTION", "#991b1b", "#fee2e2"];
  return ["MILD VISUAL DISTORTION", "#854d0e", "#fef9c3"];
}}

function computeLF() {{
  const a = {{ px: parseFloat($("aPx").value), v: parseFloat($("aVal").value) }};
  const b = {{ px: parseFloat($("bPx").value), v: parseFloat($("bVal").value) }};
  const verdict = $("lfVerdict");
  const fail = (msg) => {{ $("lfValue").textContent = "\u2014"; verdict.textContent = msg; verdict.style.color = "#cbd5e1"; verdict.style.background = "#334155"; $("lfFormula").textContent = ""; $("lfNote").textContent = ""; $("lfBars").innerHTML = ""; $("lfBarLbl").innerHTML = ""; }};
  if ([a.px, a.v, b.px, b.v].some(n => !isFinite(n) || n <= 0)) {{ fail("Enter four positive numbers"); return; }}
  if (a.v === b.v) {{ fail("Stated values are identical; effect size in data is zero"); return; }}
  const [lo, hi] = a.v < b.v ? [a, b] : [b, a];
  const [loL, hiL] = a.v < b.v ? ["A", "B"] : ["B", "A"];
  const effData = (hi.v - lo.v) / lo.v;
  const effGfx = (hi.px - lo.px) / lo.px;
  const lf = effGfx / effData;
  $("lfValue").textContent = lf.toFixed(2) + "x";
  const [label, fg, bg] = classify(lf);
  verdict.textContent = label; verdict.style.color = fg; verdict.style.background = bg;
  const pct = (x) => (x * 100).toFixed(1) + "%";
  $("lfFormula").textContent = "graphic: (" + hi.px + " \u2212 " + lo.px + ") / " + lo.px + " = " + pct(effGfx) + "   \u00f7   data: (" + hi.v + " \u2212 " + lo.v + ") / " + lo.v + " = " + pct(effData);
  $("lfNote").textContent = "Stated values change by " + pct(effData) + " (Bar " + loL + " \u2192 Bar " + hiL + ") while the drawn bar heights change by " + pct(effGfx) + ".";
  const maxPx = Math.max(a.px, b.px);
  const h = (p) => Math.max(2, Math.round(110 * p / maxPx));
  $("lfBars").innerHTML = '<div class="lf-bar" style="height:' + h(a.px) + 'px"><span>' + a.px + 'px</span></div><div class="lf-bar" style="height:' + h(b.px) + 'px"><span>' + b.px + 'px</span></div>';
  $("lfBarLbl").innerHTML = '<div>A = ' + esc(a.v) + '</div><div>B = ' + esc(b.v) + '</div>';
}}

function loadCapexPreset() {{
  const g = DECKS.find(d => d.key === "GOOGL");
  return g && g._capex ? g._capex : null;
}}

["aPx", "aVal", "bPx", "bVal"].forEach(id => $(id).addEventListener("input", computeLF));
document.querySelectorAll(".presets button").forEach(btn => btn.addEventListener("click", () => {{
  const p = PRESETS[btn.dataset.preset] || loadCapexPreset();
  if (!p) return;
  ["aPx", "aVal", "bPx", "bVal"].forEach((id, i) => $(id).value = p[i]);
  computeLF();
}}));

renderDecks();
const initial = (location.hash || "").replace("#", "").toUpperCase();
selectDeck(DECKS.some(d => d.key === initial) ? initial : "NVDA", false);
computeLF();
</script>
</body>
</html>
"""


def capex_bars() -> List[float] | None:
    rep = json.loads((REPORTS / "googl_audit_report.json").read_text(encoding="utf-8"))
    for c in rep.get("chart_audits", []):
        if "Capital Expenditures" in c["chart_title"] and len(c.get("bars", [])) >= 2:
            bars = sorted(c["bars"], key=lambda b: b["data_value"])
            lo, hi = bars[0], bars[-1]
            return [lo["pixel_height"], lo["data_value"], hi["pixel_height"], hi["data_value"]]
    return None


def rewrite_scorecard(doc: str) -> str:
    def deck_link(m: re.Match) -> str:
        return f'href="{report_html_name(m.group(1))}"'

    def json_link(m: re.Match) -> str:
        return f'href="{report_json_name(m.group(1))}"'

    doc = re.sub(r'href="/decks/([A-Z]+)"', deck_link, doc)
    doc = re.sub(r'href="/api/reports/([A-Z]+)"', json_link, doc)
    nav = (
        '<div style="margin-bottom:14px;font-size:13px"><a href="index.html">\u2190 FilingLens dashboard</a>'
        f' &nbsp;\u00b7&nbsp; <a href="{REPO_URL}" target="_blank" rel="noopener">GitHub repository \u2197</a></div>\n'
    )
    doc = doc.replace('<div class="wrap">\n', '<div class="wrap">\n' + nav, 1)
    return add_favicon(doc)


def add_favicon(doc: str) -> str:
    if 'rel="icon"' in doc or "rel='icon'" in doc:
        return doc
    import re as _re
    m = _re.search(r"<meta charset=[^>]*>", doc)
    if m:
        return doc[: m.end()] + "\n" + FAVICON + doc[m.end():]
    return doc.replace("<head>", "<head>\n" + FAVICON, 1)


def build(out: Path) -> Path:
    if out.exists():
        shutil.rmtree(out)
    (out / "reports").mkdir(parents=True)
    items = deck_items()
    index = build_index(items)
    capex = capex_bars()
    if capex:
        index = index.replace("googl_capex: null,", "googl_capex: " + json.dumps(capex) + ",")
    (out / "index.html").write_text(index, encoding="utf-8")

    card = build_scorecard()
    (out / "scorecard.html").write_text(rewrite_scorecard(render_scorecard_html(card)), encoding="utf-8")
    (out / "reports" / "benchmark_scorecard.json").write_text(json.dumps(card, indent=2), encoding="utf-8")

    for d in DECKS:
        for name in (report_html_name(d["key"]), report_json_name(d["key"])):
            src = REPORTS / name.split("/", 1)[1]
            if name.endswith(".html"):
                (out / name).write_text(add_favicon(src.read_text(encoding="utf-8")), encoding="utf-8")
            else:
                shutil.copyfile(src, out / name)
    (out / ".nojekyll").write_text("", encoding="utf-8")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(ROOT / "site"), help="output directory (default: site/)")
    args = ap.parse_args()
    out = build(Path(args.out).resolve())
    files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    print(f"Built {len(files)} files in {out}")
    for f in files:
        print("  ", f)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
