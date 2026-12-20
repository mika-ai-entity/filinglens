#!/usr/bin/env python3
"""Build the static, fully client-side FilingLens demo for GitHub Pages.

Usage:  python3 scripts/build_pages.py [--out site]

Outputs (all relative links, so the site works under a project sub-path such as
https://<user>.github.io/filinglens/ with no backend):
  index.html                       dashboard: 9 one-click decks, embedded evidence reports,
                                   client-side Tufte Lie Factor calculator
  scorecard.html                   8-company SEC EDGAR benchmark scorecard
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
    {"key": "AAPL", "label": "Apple FY2026 Q4 Earnings Release", "subtitle": "Consumer Technology \u00b7 SEC Exhibit 99.1 \u00b7 Derived Q4 \u00b7 Buybacks & dividends"},
    {"key": "MSFT", "label": "Microsoft FY27 Q1 Earnings Call Slides", "subtitle": "Software/Cloud \u00b7 OpenAI-impact Non-GAAP Reg G \u00b7 2 honest segment charts"},
    {"key": "AMZN", "label": "Amazon Q3 2026 Webcast Slides", "subtitle": "E-commerce/Cloud \u00b7 TTM free cash flow Reg G \u00b7 4 honest bar charts"},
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
  .formula { font-family: ui-monospace, Menlo, monospace; font-size:12px; color:#cbd5e1; background:#0b1120; border:1px solid var(--border); border-radius:8px; padding:8px 10px; overflow-wrap:anywhere; white-space:normal; }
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
{INSPECTOR_CSS}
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
        <a class="cta" href="scorecard.html">8-Company SEC EDGAR Benchmark Scorecard \u2192</a>
        <a href="{REPO_URL}" target="_blank" rel="noopener">GitHub repository \u2197</a>
      </nav>
      <div class="health">
        <span class="chip"><span class="dot on"></span>SEC EDGAR XBRL engine</span>
        <span class="chip"><span class="dot on"></span>CV geometry \u00b7 Tufte Lie Factor</span>
        <span class="chip"><span class="dot on"></span>Static demo \u00b7 runs fully in your browser</span>
      </div>
    </div>
  </header>

  <h2 class="sec">One-click pre-loaded audited decks <span class="score-link"><a href="scorecard.html">Open 8-filer benchmark scorecard \u2192</a></span></h2>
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

{inspector_section()}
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
{INSPECTOR_JS}
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Browser-side chart screenshot inspector (HTML5 canvas, 100% client-side)
# ---------------------------------------------------------------------------

INSPECTOR_CSS = """<style>
  .insp-grid { display:grid; grid-template-columns: 1.55fr 1fr; gap:18px; }
  .insp-drop { border:2px dashed #475569; border-radius:12px; padding:10px 14px; color:#cbd5e1; font-size:13px; display:flex; gap:12px; align-items:center; flex-wrap:wrap; background:#0f172a; }
  .insp-drop.over { border-color:var(--accent); background:#0b1a33; }
  .insp-drop input[type=file] { font:inherit; font-size:12px; color:#cbd5e1; max-width:100%; }
  .insp-canvas-wrap { margin-top:12px; background:#0b1120; border:1px solid var(--border); border-radius:12px; padding:8px; }
  canvas#inspCanvas { display:block; width:100%; height:auto; cursor:crosshair; touch-action:none; border-radius:8px; background:#fff; }
  .insp-tools { display:flex; gap:8px; flex-wrap:wrap; align-items:center; margin-top:10px; }
  .insp-tools button, .insp-presets button { font:inherit; font-size:12px; cursor:pointer; color:#cbd5e1; background:var(--card); border:1px solid var(--border); border-radius:999px; padding:6px 12px; }
  .insp-tools button.active[data-target="A"] { border-color:#22d3ee; color:#67e8f9; box-shadow:0 0 0 1px #22d3ee inset; }
  .insp-tools button.active[data-target="B"] { border-color:#f472b6; color:#f9a8d4; box-shadow:0 0 0 1px #f472b6 inset; }
  .insp-tools button:hover, .insp-presets button:hover { border-color:var(--accent); color:#fff; }
  .insp-presets { display:flex; gap:8px; flex-wrap:wrap; margin-top:10px; }
  .insp-readout { display:grid; grid-template-columns:1fr 1fr; gap:10px; margin-top:12px; }
  .insp-readout .grp { background:#0f172a; border:1px solid var(--border); border-radius:12px; padding:10px 12px; }
  .insp-readout .grp.a { border-top:3px solid #22d3ee; } .insp-readout .grp.b { border-top:3px solid #f472b6; }
  .insp-readout h3 { margin:0 0 6px; font-size:13px; letter-spacing:.06em; text-transform:uppercase; }
  .insp-readout .grp.a h3 { color:#67e8f9; } .insp-readout .grp.b h3 { color:#f9a8d4; }
  .insp-px { font-family:ui-monospace,Menlo,monospace; font-size:18px; font-weight:700; margin-bottom:6px; }
  .insp-result { background:#0f172a; border:1px solid var(--border); border-radius:12px; padding:16px 18px; display:flex; flex-direction:column; gap:10px; }
  @media (max-width: 980px) { .insp-grid { grid-template-columns: 1fr; } }
</style>"""


def inspector_section() -> str:
    return """
  <h2 class="sec" id="inspector">Upload &amp; measure any chart screenshot <span class="score-link">100% in-browser canvas &middot; no upload leaves your device</span></h2>
  <div class="panel">
    <div class="insp-grid">
      <div>
        <div class="insp-drop" id="inspDrop">
          <strong>Drop a PNG/JPG chart screenshot here</strong> <span class="muted">or choose a file:</span>
          <input type="file" id="inspFile" accept="image/png,image/jpeg" aria-label="Upload chart screenshot" />
        </div>
        <div class="insp-presets" aria-label="Built-in real chart presets">
          <span class="muted" style="font-size:12px;align-self:center">Built-in real charts:</span>
          <button type="button" data-insp-preset="googl_cloud">Alphabet Cloud revenue (9.33x)</button>
          <button type="button" data-insp-preset="googl_capex">Alphabet capex (8.46x)</button>
          <button type="button" data-insp-preset="nvda">NVIDIA buybacks (1.05x)</button>
          <button type="button" data-insp-preset="stress">Stress test (22.20x)</button>
        </div>
        <div class="insp-canvas-wrap"><canvas id="inspCanvas" width="1000" height="560" aria-label="Chart screenshot canvas"></canvas></div>
        <div class="insp-tools">
          <span class="muted" style="font-size:12px">Next drag measures:</span>
          <button type="button" data-target="A" class="active" id="inspTargetA">Bar A</button>
          <button type="button" data-target="B" id="inspTargetB">Bar B</button>
          <button type="button" id="inspReset">Reset measurements</button>
          <span class="muted" id="inspSource" style="font-size:12px"></span>
        </div>
        <div class="hint">Click and drag vertically from the top of a bar to its baseline (or anywhere along its height). The overlay box height is converted back to original image pixels, so zooming the page does not change the result. Drag again on the selected bar to re-measure it.</div>
      </div>
      <div>
        <div class="insp-readout">
          <div class="grp a"><h3>Bar A</h3><div class="insp-px" id="inspAPx">&mdash;</div>
            <label for="inspAVal">Bar A stated value</label><input type="number" id="inspAVal" min="0" step="any" /></div>
          <div class="grp b"><h3>Bar B</h3><div class="insp-px" id="inspBPx">&mdash;</div>
            <label for="inspBVal">Bar B stated value</label><input type="number" id="inspBVal" min="0" step="any" /></div>
        </div>
        <div class="insp-result" style="margin-top:12px" aria-live="polite">
          <div class="muted" style="font-size:11px;letter-spacing:.08em">TUFTE LIE FACTOR (MEASURED ON CANVAS)</div>
          <div class="lf-value" id="inspLF">&mdash;</div>
          <div><span class="lf-verdict" id="inspVerdict">&mdash;</span></div>
          <div class="formula" id="inspFormula"></div>
          <div style="display:flex;gap:24px;align-items:flex-end;flex-wrap:wrap">
            <div><div class="lf-bars" id="inspBars"></div><div class="lf-barlbl" id="inspBarLbl"></div></div>
          </div>
          <div class="muted" id="inspNote" style="font-size:12px"></div>
        </div>
      </div>
    </div>
  </div>
"""


INSPECTOR_JS = r"""
// ---- Chart screenshot Tufte Lie Factor inspector (canvas, client-side only) ----
const INSP_PRESETS = {
  // boxes: [x, top, width, baseline] in original image pixels, as measured by the FilingLens CV engine
  googl_cloud: { src: "charts/googl_q3_2026_slide09.png", a: 15157, b: 30709, boxA: [401, 830, 155, 863], boxB: [633, 514, 155, 863], label: "Alphabet Q3 2026 Slide 9 - Google Cloud revenues" },
  googl_capex: { src: "charts/googl_q3_2026_slide11.png", a: 23953, b: 51355, boxA: [529, 873, 155, 922], boxB: [1380, 399, 155, 922], label: "Alphabet Q3 2026 Slide 11 - Capital expenditures" },
  nvda: { src: "charts/nvda_ndr_slide06.png", a: 10, b: 53, boxA: [1138, 811, 52, 827], boxB: [1530, 739, 53, 827], label: "NVIDIA 2026 NDR Slide 6 - Stock repurchases (FY24 vs FY27 YTD)" },
  stress: { src: "charts/stress_truncated_axis.png", a: 92, b: 103, boxA: [132, 344, 86, 422], boxB: [652, 137, 83, 422], label: "Synthetic stress test - truncated y-axis (Q1 vs Q4)" },
};
const insp = { img: null, target: "A", A: null, B: null, drag: null };

function inspCanvas() { return $("inspCanvas"); }

function inspRedraw() {
  const cv = inspCanvas(); const ctx = cv.getContext("2d");
  ctx.clearRect(0, 0, cv.width, cv.height);
  ctx.fillStyle = "#ffffff"; ctx.fillRect(0, 0, cv.width, cv.height);
  if (insp.img) ctx.drawImage(insp.img, 0, 0, cv.width, cv.height);
  const drawBox = (m, color, name) => {
    if (!m) return;
    const x = Math.min(m.x0, m.x1), w = Math.max(12, Math.abs(m.x1 - m.x0));
    const y = Math.min(m.y0, m.y1), h = Math.abs(m.y1 - m.y0);
    ctx.save();
    ctx.fillStyle = color + "33"; ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = color; ctx.lineWidth = 3; ctx.strokeRect(x, y, w, h);
    const tag = name + ": " + m.px.toFixed(0) + "px";
    ctx.font = "bold 16px sans-serif";
    const tw = ctx.measureText(tag).width;
    const ty = Math.max(20, y - 6);
    ctx.fillStyle = "rgba(15,23,42,0.88)"; ctx.fillRect(x, ty - 18, tw + 12, 22);
    ctx.fillStyle = color; ctx.fillText(tag, x + 6, ty - 2);
    ctx.restore();
  };
  drawBox(insp.A, "#0891b2", "Bar A");
  drawBox(insp.B, "#db2777", "Bar B");
  if (insp.drag) drawBox(insp.drag, insp.target === "A" ? "#0891b2" : "#db2777", "Bar " + insp.target);
}

function inspLoadImage(src, label, vals, boxes) {
  const img = new Image();
  img.onload = () => {
    insp.img = img; insp.A = null; insp.B = null; insp.drag = null;
    const cv = inspCanvas();
    cv.width = img.naturalWidth; cv.height = img.naturalHeight;
    $("inspAVal").value = vals ? vals[0] : ""; $("inspBVal").value = vals ? vals[1] : "";
    if (boxes) {
      const mk = (b) => ({ x0: b[0], x1: b[0] + b[2], y0: b[1], y1: b[3], px: Math.abs(b[3] - b[1]) });
      insp.A = mk(boxes[0]); insp.B = mk(boxes[1]);
    }
    $("inspSource").textContent = label + " (" + img.naturalWidth + "x" + img.naturalHeight + " px)";
    inspSetTarget("A");
    inspRedraw(); inspCompute();
  };
  img.onerror = () => { $("inspSource").textContent = "Could not load image"; };
  img.src = src;
}

function inspLoadFile(file) {
  if (!file || !/^image\/(png|jpeg)$/.test(file.type)) { $("inspSource").textContent = "Please choose a PNG or JPG image"; return; }
  const reader = new FileReader();
  reader.onload = () => inspLoadImage(String(reader.result), "Uploaded: " + file.name, null, null);
  reader.readAsDataURL(file);
}

function inspSetTarget(t) {
  insp.target = t;
  $("inspTargetA").classList.toggle("active", t === "A");
  $("inspTargetB").classList.toggle("active", t === "B");
}

function inspPoint(ev) {
  const cv = inspCanvas(); const r = cv.getBoundingClientRect();
  return { x: (ev.clientX - r.left) * cv.width / r.width, y: (ev.clientY - r.top) * cv.height / r.height };
}

function inspCompute() {
  $("inspAPx").textContent = insp.A ? insp.A.px.toFixed(0) + " px" : "\u2014";
  $("inspBPx").textContent = insp.B ? insp.B.px.toFixed(0) + " px" : "\u2014";
  const verdict = $("inspVerdict");
  const fail = (msg) => { $("inspLF").textContent = "\u2014"; verdict.textContent = msg; verdict.style.color = "#cbd5e1"; verdict.style.background = "#334155"; $("inspFormula").textContent = ""; $("inspNote").textContent = ""; $("inspBars").innerHTML = ""; $("inspBarLbl").innerHTML = ""; };
  if (!insp.img) { fail("Load a chart screenshot or pick a preset"); return; }
  if (!insp.A || !insp.B) { fail("Drag over Bar A and Bar B on the canvas"); return; }
  const a = { px: insp.A.px, v: parseFloat($("inspAVal").value) };
  const b = { px: insp.B.px, v: parseFloat($("inspBVal").value) };
  if ([a.px, a.v, b.px, b.v].some(n => !isFinite(n) || n <= 0)) { fail("Enter positive stated values for Bar A and Bar B"); return; }
  if (a.v === b.v) { fail("Stated values are identical; effect size in data is zero"); return; }
  const [lo, hi] = a.v < b.v ? [a, b] : [b, a];
  const effData = (hi.v - lo.v) / lo.v;
  const effGfx = (hi.px - lo.px) / lo.px;
  const lf = effGfx / effData;
  $("inspLF").textContent = lf.toFixed(2) + "x";
  const [label, fg, bg] = classify(lf);
  verdict.textContent = label; verdict.style.color = fg; verdict.style.background = bg;
  const pct = (x) => (x * 100).toFixed(1) + "%";
  $("inspFormula").textContent = "graphic: (" + hi.px.toFixed(0) + " \u2212 " + lo.px.toFixed(0) + ") / " + lo.px.toFixed(0) + " = " + pct(effGfx) + "   \u00f7   data: (" + hi.v + " \u2212 " + lo.v + ") / " + lo.v + " = " + pct(effData) + "   =   " + lf.toFixed(4);
  $("inspNote").textContent = "Lie Factor = graphic effect size / data effect size. Stated values change by " + pct(effData) + " while measured bar heights change by " + pct(effGfx) + ".";
  const maxPx = Math.max(a.px, b.px);
  const h = (p) => Math.max(2, Math.round(110 * p / maxPx));
  $("inspBars").innerHTML = '<div class="lf-bar" style="height:' + h(a.px) + 'px;background:linear-gradient(180deg,#67e8f9,#0891b2)"><span>' + a.px.toFixed(0) + 'px</span></div><div class="lf-bar" style="height:' + h(b.px) + 'px;background:linear-gradient(180deg,#f9a8d4,#db2777)"><span>' + b.px.toFixed(0) + 'px</span></div>';
  $("inspBarLbl").innerHTML = '<div>A = ' + esc(a.v) + '</div><div>B = ' + esc(b.v) + '</div>';
}

(function initInspector() {
  const cv = inspCanvas();
  if (!cv) return;
  cv.addEventListener("pointerdown", (ev) => {
    if (!insp.img) return;
    cv.setPointerCapture(ev.pointerId);
    const p = inspPoint(ev);
    insp.drag = { x0: p.x, y0: p.y, x1: p.x, y1: p.y, px: 0 };
    ev.preventDefault();
  });
  cv.addEventListener("pointermove", (ev) => {
    if (!insp.drag) return;
    const p = inspPoint(ev);
    insp.drag.x1 = p.x; insp.drag.y1 = p.y; insp.drag.px = Math.abs(p.y - insp.drag.y0) >= 1 ? Math.round(Math.abs(p.y - insp.drag.y0)) + 1 : 0;
    const live = insp.target === "A" ? "inspAPx" : "inspBPx";
    $(live).textContent = insp.drag.px.toFixed(0) + " px";
    inspRedraw();
  });
  const finish = () => {
    if (!insp.drag) return;
    const d = insp.drag; insp.drag = null;
    if (d.px >= 2) {
      insp[insp.target] = d;
      // Alternate so consecutive drags measure Bar A, then Bar B, then Bar A again.
      inspSetTarget(insp.target === "A" ? "B" : "A");
    }
    inspRedraw(); inspCompute();
  };
  cv.addEventListener("pointerup", finish);
  cv.addEventListener("pointercancel", finish);
  $("inspTargetA").addEventListener("click", () => inspSetTarget("A"));
  $("inspTargetB").addEventListener("click", () => inspSetTarget("B"));
  $("inspReset").addEventListener("click", () => { insp.A = null; insp.B = null; insp.drag = null; inspSetTarget("A"); inspRedraw(); inspCompute(); });
  $("inspAVal").addEventListener("input", inspCompute);
  $("inspBVal").addEventListener("input", inspCompute);
  $("inspFile").addEventListener("change", (ev) => inspLoadFile(ev.target.files && ev.target.files[0]));
  const drop = $("inspDrop");
  ["dragenter", "dragover"].forEach(t => drop.addEventListener(t, (ev) => { ev.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach(t => drop.addEventListener(t, (ev) => { ev.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (ev) => inspLoadFile(ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0]));
  cv.addEventListener("dragover", (ev) => ev.preventDefault());
  cv.addEventListener("drop", (ev) => { ev.preventDefault(); inspLoadFile(ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0]); });
  document.querySelectorAll(".insp-presets button").forEach(btn => btn.addEventListener("click", () => {
    const p = INSP_PRESETS[btn.dataset.inspPreset];
    if (p) inspLoadImage(p.src, p.label, [p.a, p.b], [p.boxA, p.boxB]);
  }));
  const first = INSP_PRESETS.googl_cloud;
  inspLoadImage(first.src, first.label, [first.a, first.b], [first.boxA, first.boxB]);
})();
"""


def write_chart_assets(out: Path) -> None:
    charts = out / "charts"
    charts.mkdir(parents=True, exist_ok=True)
    copies = {
        "samples/slides/goog_q3_2026-09.png": "googl_q3_2026_slide09.png",
        "samples/slides/goog_q3_2026-11.png": "googl_q3_2026_slide11.png",
        "samples/slides/nvda_ndr_p06_1080p.png": "nvda_ndr_slide06.png",
    }
    for src, dst in copies.items():
        shutil.copyfile(ROOT / src, charts / dst)
    from filinglens.chart_geometry import generate_test_bar_chart
    generate_test_bar_chart(
        charts / "stress_truncated_axis.png",
        "VisDeception Guard Stress Test - Truncated Y-Axis (Starts at $88B)",
        [("Q1", 92.0), ("Q2", 95.0), ("Q3", 99.0), ("Q4", 103.0)],
        y_min=88.0,
        y_max=106.0,
        bar_color=(220, 38, 38),
    )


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
    write_chart_assets(out)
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
