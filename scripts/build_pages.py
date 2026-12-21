#!/usr/bin/env python3
"""Build the static, fully client-side FilingLens showcase for GitHub Pages.

Usage:  python3 scripts/build_pages.py [--out site]

Outputs (all relative links, so the site works under a project sub-path such as
https://<user>.github.io/filinglens/ with no backend):
  index.html                       dashboard: 8 real S&P 500 decks + calibration test,
                                   embedded evidence reports, Canvas Chart Measurement Tool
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
LIVE_APP_URL = "https://mika-ai-entity--filinglens-web.us-east.modal.run/"

DECKS: List[Dict[str, str]] = [
    {"key": "NVDA", "label": "NVIDIA NDR Sept 2026", "subtitle": "Semiconductors · Non-Deal Roadshow · Chart Scale Audit", "period": "FY26 / FY27 YTD", "filing_date": "2026-09"},
    {"key": "JPM", "label": "JPMorgan 4Q25 Supplement", "subtitle": "Banking · Derived Q4 · Managed-Basis Reg G Bridge", "period": "Q4 FY25", "filing_date": "2026-01"},
    {"key": "TSLA", "label": "Tesla Q3 2026 Update", "subtitle": "Automotive & Energy · YTD Cash Flow · Adjusted EBITDA Reg G", "period": "Q3 2026", "filing_date": "2026-10"},
    {"key": "META", "label": "Meta Q3 2026 Earnings Presentation", "subtitle": "Internet & Platforms · FCF Incl. Finance Leases · 3 Honest Charts", "period": "Q3 2026", "filing_date": "2026-10"},
    {"key": "GOOGL", "label": "Alphabet Q3 2026 Earnings Slides", "subtitle": "Internet & Cloud · FCF Reg G · 3 Truncated-Axis Charts Flagged", "period": "Q3 2026", "filing_date": "2026-10"},
    {"key": "AAPL", "label": "Apple FY2026 Q4 Earnings Release", "subtitle": "Consumer Technology · Exhibit 99.1 · Derived Q4 · Capital Return", "period": "Q4 FY26", "filing_date": "2026-10"},
    {"key": "MSFT", "label": "Microsoft FY27 Q1 Earnings Call Slides", "subtitle": "Software & Cloud · OpenAI-Impact Reg G · FCF · 2 Honest Charts", "period": "Q1 FY27", "filing_date": "2026-10"},
    {"key": "AMZN", "label": "Amazon Q3 2026 Webcast Slides", "subtitle": "E-Commerce & Cloud · TTM FCF Reg G · 4 Honest Charts", "period": "Q3 2026", "filing_date": "2026-10"},
    {"key": "STRESS", "label": "Truncated-Axis Calibration Test (22.20x)", "subtitle": "Synthetic benchmark chart · y-axis starts at $88B (excluded from issuer rows)", "period": "Synthetic", "filing_date": "Calibration"},
]


def report_html_name(key: str) -> str:
    return f"reports/{key.lower()}_audit_report.html"


def report_json_name(key: str) -> str:
    return f"reports/{key.lower()}_audit_report.json"


def _key_alert(k: str, rep: Dict[str, Any]) -> str:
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


def deck_items() -> List[Dict[str, Any]]:
    items = []
    for d in DECKS:
        rep = json.loads((REPORTS / report_json_name(d["key"]).split("/", 1)[1]).read_text(encoding="utf-8"))
        charts = rep.get("chart_audits", [])
        items.append({
            "key": d["key"],
            "label": d["label"],
            "subtitle": d["subtitle"],
            "period": d["period"],
            "filing_date": d["filing_date"],
            "key_alert": _key_alert(d["key"], rep),
            "entity_name": rep["entity"]["entity_name"],
            "summary": rep["summary"],
            "evidence_sha256": rep["evidence_sha256"],
            "charts": [{"chart_title": c["chart_title"], "status": c["status"], "lie_factor": c["lie_factor"]} for c in charts],
            "chart_alerts": sum(1 for c in charts if c["status"] in {"TRUNCATED_AXIS_DISTORTION", "MILD_VISUAL_DISTORTION", "COMPRESSED_UNDERSTATED_SCALE"}),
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
    '<link rel="icon" href="data:image/svg+xml,<svg xmlns=\'http://www.w3.org/2000/svg\' viewBox=\'0 0 32 32\'>'
    "<rect width='32' height='32' rx='8' fill='%230ea5e9'/><text x='16' y='22' font-size='14' "
    'font-family=\'sans-serif\' font-weight=\'bold\' fill=\'white\' text-anchor=\'middle\'>FL</text></svg>" />'
)

EXTRA_CSS = """<style>
  .topnav { display:flex; gap:10px; flex-wrap:wrap; align-items:center; }
  .topnav a { text-decoration:none; font-size:13px; font-weight:600; padding:8px 14px; border-radius:10px; border:1px solid var(--border); color:var(--text); background:var(--surface); }
  .topnav a.cta { background:linear-gradient(135deg,#0ea5e9,#2563eb); border-color:transparent; color:#fff; }
  .topnav a:hover { border-color:var(--accent); }
</style>"""


def build_index(items: List[Dict[str, Any]]) -> str:
    real_items = [x for x in items if x["key"] != "STRESS"]
    total_claims = sum(x["summary"]["total_claims"] for x in real_items)
    total_gaap = sum(x["summary"]["verified_gaap"] for x in real_items)
    total_ng = sum(x["summary"]["verified_non_gaap_reconciled"] for x in real_items)
    total_charts = sum(len(x["charts"]) for x in real_items)
    trunc_charts = sum(1 for x in real_items for c in x["charts"] if c["status"] == "TRUNCATED_AXIS_DISTORTION")

    data_js = json.dumps(items, separators=(",", ":"))
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
{FAVICON}
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>FilingLens — SEC EDGAR Earnings Deck &amp; Chart Scale Auditor</title>
{dashboard_style()}
{EXTRA_CSS}
</head>
<body>
<div class="wrap">
  <header class="top">
    <div class="brand">
      <div class="logo">FL</div>
      <div>
        <h1>FilingLens</h1>
        <div class="tagline">Cross-check earnings deck claims against live SEC EDGAR XBRL &middot; Reg G Non-GAAP bridges &middot; Chart Scale Audit</div>
      </div>
    </div>
    <nav class="topnav">
      <a class="cta" href="{LIVE_APP_URL}" target="_blank" rel="noopener">Open Live Any-Ticker App &#8599;</a>
      <a href="scorecard.html">8-Filer Scorecard</a>
      <a href="#inspector">Chart Scale Audit Tool</a>
      <a href="{REPO_URL}" target="_blank" rel="noopener">GitHub &#8599;</a>
    </nav>
  </header>

  <div class="kpis" style="margin-top:20px">
    <div class="kpi"><div class="l">S&amp;P 500 Filers</div><div class="v">{len(real_items)}</div></div>
    <div class="kpi"><div class="l">Claims Audited</div><div class="v">{total_claims}</div></div>
    <div class="kpi"><div class="l">GAAP Verified</div><div class="v" style="color:var(--green)">{total_gaap}</div></div>
    <div class="kpi"><div class="l">Non-GAAP Reconciled</div><div class="v" style="color:#60a5fa">{total_ng}</div></div>
    <div class="kpi"><div class="l">Charts Audited / Alerts</div><div class="v">{total_charts} <span style="font-size:15px;color:#fca5a5">/ {trunc_charts} alerts</span></div></div>
  </div>

  <h2 class="sec">
    <span>Pre-audited S&amp;P 500 earnings decks (8 filers + calibration test)</span>
    <span class="score-link"><a href="scorecard.html">Open 8-filer benchmark scorecard &#8599;</a></span>
  </h2>
  <div class="decks" id="decks"></div>

  <div class="viewer-head">
    <div class="viewer-title" id="viewerTitle">Audit report</div>
    <div class="viewer-actions">
      <a id="openHtml" href="#" target="_blank" rel="noopener">Open full report &#8599;</a>
      <a id="openJson" href="#" target="_blank" rel="noopener">JSON evidence &#8599;</a>
    </div>
  </div>
  <div class="frame-wrap"><iframe id="viewer" title="FilingLens audit report"></iframe></div>

  <h2 class="sec" id="inspector">Chart Scale Audit &mdash; Upload &amp; Measure Any Chart Screenshot</h2>
  <div class="panel">
    <div class="insp-drop" id="inspDrop">
      <div><strong>Drop or choose a bar-chart PNG/JPG</strong> <span class="muted" style="font-size:12px">Runs locally in your browser &mdash; nothing is uploaded. Drag vertically across two bars and type their stated values to measure visual distortion.</span></div>
      <input type="file" id="inspFile" accept="image/png,image/jpeg" />
    </div>
    <div class="insp-presets">
      <button type="button" data-insp-preset="googl_cloud">Alphabet Slide 9 Cloud (9.33x)</button>
      <button type="button" data-insp-preset="googl_capex">Alphabet Slide 11 Capex (8.46x)</button>
      <button type="button" data-insp-preset="nvda">NVIDIA Slide 6 Buybacks (1.05x)</button>
      <button type="button" data-insp-preset="stress">Synthetic Calibration Test (22.20x)</button>
    </div>
    <div class="insp-grid">
      <div>
        <div class="insp-stage"><canvas id="inspCanvas" width="900" height="500"></canvas></div>
        <div class="insp-bar">
          <button type="button" class="a active" id="inspTargetA">Measure Bar A</button>
          <button type="button" class="b" id="inspTargetB">Measure Bar B</button>
          <button type="button" id="inspReset">Reset</button>
          <span class="muted" id="inspSource" style="font-size:12px"></span>
        </div>
        <div class="hint">Drag vertically from the top of a bar to its baseline. Classification: &lt;0.95x Compressed / Understated Scale &middot; 0.95&ndash;1.05x Honest Scale &middot; 1.05&ndash;1.50x Mild Distortion &middot; &gt;1.50x Truncated-Axis Distortion.</div>
      </div>
      <div>
        <div class="insp-readout">
          <div class="grp a"><h3>Bar A</h3><div class="insp-px" id="inspAPx">&mdash;</div>
            <label for="inspAVal">Bar A stated value</label><input type="number" id="inspAVal" min="0" step="any" /></div>
          <div class="grp b"><h3>Bar B</h3><div class="insp-px" id="inspBPx">&mdash;</div>
            <label for="inspBVal">Bar B stated value</label><input type="number" id="inspBVal" min="0" step="any" /></div>
        </div>
        <div class="insp-result" aria-live="polite">
          <div class="muted" style="font-size:11px;letter-spacing:.08em">CHART SCALE LIE FACTOR</div>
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

  <footer>
    <span>FilingLens &middot; MIT License &middot; SEC data: data.sec.gov XBRL companyfacts</span>
    <span><a href="{LIVE_APP_URL}" target="_blank" rel="noopener" style="color:var(--accent);text-decoration:none">Live any-ticker app &#8599;</a> &middot; <a href="{REPO_URL}" target="_blank" rel="noopener" style="color:var(--accent);text-decoration:none">Source code &#8599;</a></span>
  </footer>
</div>

<script id="deck-data" type="application/json">{data_js}</script>
<script>
const DECKS = JSON.parse(document.getElementById("deck-data").textContent);
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[c]));

function chartLf(x) {{
  const c = (x.charts || []).filter(c => c.lie_factor !== null && c.lie_factor !== undefined);
  return c.length ? " · " + c.map(c => c.lie_factor.toFixed(2) + "x").join(" / ") : "";
}}

function classify(lf) {{
  if (lf < 0.95) return ["COMPRESSED / UNDERSTATED SCALE", "#854d0e", "#fef9c3"];
  if (lf <= 1.05) return ["HONEST SCALE", "#065f46", "#d1fae5"];
  if (lf <= 1.50) return ["MILD DISTORTION", "#854d0e", "#fef9c3"];
  return ["TRUNCATED-AXIS DISTORTION", "#991b1b", "#fee2e2"];
}}

function renderDecks() {{
  $("decks").innerHTML = DECKS.map(x => {{
    const s = x.summary;
    const isAlert = (x.chart_alerts || 0) > 0 || (s.discrepancies || 0) > 0 || x.key === "STRESS";
    return '<button class="deck' + (x.key === "STRESS" ? " stress" : "") + '" data-key="' + esc(x.key) + '">' +
      '<div class="k">' + esc(x.key) + ' · ' + esc(x.entity_name) + '</div>' +
      '<div class="t">' + esc(x.label) + '</div>' +
      '<div class="s">' + esc(x.subtitle) + '</div>' +
      '<div class="m">' +
        (x.key === "STRESS" ? "" : '<span class="mini g">' + s.verified_gaap + ' GAAP</span>') +
        (x.key === "STRESS" ? "" : '<span class="mini b">' + s.verified_non_gaap_reconciled + ' Reg G</span>') +
        (x.key === "STRESS" ? "" : '<span class="mini ' + (s.discrepancies ? "r" : "") + '">' + s.discrepancies + ' discrepancies</span>') +
        '<span class="mini ' + ((x.chart_alerts || 0) ? "r" : "") + '">' + s.charts_audited + ' chart' + (s.charts_audited === 1 ? "" : "s") + chartLf(x) + '</span>' +
      '</div>' +
      '<div class="meta-row">' +
        '<span>' + esc(x.period || "") + (x.filing_date ? ' · ' + esc(x.filing_date) : '') + '</span>' +
        '<span class="' + (isAlert ? 'meta-alert' : 'meta-ok') + '">' + esc(x.key_alert || "") + '</span>' +
      '</div>' +
    '</button>';
  }}).join("");
}}

function selectDeck(key, push) {{
  const x = DECKS.find(d => d.key === key) || DECKS[0];
  document.querySelectorAll(".deck").forEach(b => b.classList.toggle("active", b.dataset.key === x.key));
  $("viewer").src = x.html;
  $("openHtml").href = x.html;
  $("openJson").href = x.json;
  $("viewerTitle").textContent = x.label + " — Audit Report";
  if (push !== false && history.replaceState) history.replaceState(null, "", "#" + x.key);
}}
window.selectDeck = selectDeck;
$("decks").addEventListener("click", (ev) => {{ const b = ev.target.closest(".deck"); if (b) selectDeck(b.dataset.key); }});

renderDecks();
const initial = (location.hash || "").replace("#", "").toUpperCase();
selectDeck(DECKS.some(d => d.key === initial) ? initial : "NVDA", false);
{INSPECTOR_JS}
</script>
</body>
</html>
"""


INSPECTOR_JS = r"""
// ---- Chart screenshot Lie Factor inspector (canvas, client-side only) ----
const INSP_PRESETS = {
  googl_cloud: { src: "charts/googl_q3_2026_slide09.png", a: 15157, b: 30709, boxA: [401, 830, 155, 863], boxB: [633, 514, 155, 863], label: "Alphabet Q3 2026 Slide 9 - Google Cloud Revenues" },
  googl_capex: { src: "charts/googl_q3_2026_slide11.png", a: 23953, b: 51355, boxA: [529, 873, 155, 922], boxB: [1380, 399, 155, 922], label: "Alphabet Q3 2026 Slide 11 - Capital Expenditures" },
  nvda: { src: "charts/nvda_ndr_slide06.png", a: 10, b: 53, boxA: [1138, 811, 52, 827], boxB: [1530, 739, 53, 827], label: "NVIDIA 2026 NDR Slide 6 - Stock Repurchases" },
  stress: { src: "charts/stress_truncated_axis.png", a: 92, b: 103, boxA: [132, 344, 86, 422], boxB: [652, 137, 83, 422], label: "Synthetic Calibration Test - Truncated Y-Axis" },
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
  $("inspAPx").textContent = insp.A ? insp.A.px.toFixed(0) + " px" : "—";
  $("inspBPx").textContent = insp.B ? insp.B.px.toFixed(0) + " px" : "—";
  const verdict = $("inspVerdict");
  const fail = (msg) => { $("inspLF").textContent = "—"; verdict.textContent = msg; verdict.style.color = "#cbd5e1"; verdict.style.background = "#334155"; $("inspFormula").textContent = ""; $("inspNote").textContent = ""; $("inspBars").innerHTML = ""; $("inspBarLbl").innerHTML = ""; };
  if (!insp.img) { fail("Load a chart screenshot or pick a preset"); return; }
  if (!insp.A || !insp.B) { fail("Drag over Bar A and Bar B on the canvas"); return; }
  const a = { px: insp.A.px, v: parseFloat($("inspAVal").value) };
  const b = { px: insp.B.px, v: parseFloat($("inspBVal").value) };
  if ([a.px, a.v, b.px, b.v].some(n => !isFinite(n) || n <= 0)) { fail("Enter positive stated values for Bar A and Bar B"); return; }
  const maxPxEq = Math.max(a.px, b.px);
  const drawBars = () => {
    const h = (p) => Math.max(2, Math.round(100 * p / maxPxEq));
    $("inspBars").innerHTML = '<div class="lf-bar" style="height:' + h(a.px) + 'px;background:linear-gradient(180deg,#67e8f9,#0891b2)"><span>' + a.px.toFixed(0) + 'px</span></div><div class="lf-bar" style="height:' + h(b.px) + 'px;background:linear-gradient(180deg,#f9a8d4,#db2777)"><span>' + b.px.toFixed(0) + 'px</span></div>';
    $("inspBarLbl").innerHTML = '<div>A = ' + esc(a.v) + '</div><div>B = ' + esc(b.v) + '</div>';
  };
  if (a.v === b.v) {
    const relDiff = Math.abs(a.px - b.px) / maxPxEq;
    drawBars();
    if (relDiff > 0.05) {
      $("inspLF").textContent = "∞";
      verdict.textContent = "VISUAL DISCREPANCY (Equal Values, Unequal Bars)";
      verdict.style.color = "#991b1b"; verdict.style.background = "#fee2e2";
      $("inspFormula").textContent = "data change = 0.0% (" + a.v + " vs " + b.v + ")   ·   bar height diff = " + (relDiff * 100).toFixed(1) + "% (" + a.px.toFixed(0) + "px vs " + b.px.toFixed(0) + "px)";
      $("inspNote").textContent = "Stated values are equal (" + a.v + "), yet measured bar heights differ by " + (relDiff * 100).toFixed(1) + "% (> 5% threshold).";
    } else {
      $("inspLF").textContent = "1.00x";
      verdict.textContent = "HONEST SCALE (Equal Values, Equal Bars)";
      verdict.style.color = "#065f46"; verdict.style.background = "#d1fae5";
      $("inspFormula").textContent = "data change = 0.0% (" + a.v + " vs " + b.v + ")   ·   bar height diff = " + (relDiff * 100).toFixed(1) + "%";
      $("inspNote").textContent = "Stated values are equal and measured bar heights match within 5%.";
    }
    return;
  }
  const [lo, hi] = a.v < b.v ? [a, b] : [b, a];
  const effData = (hi.v - lo.v) / lo.v;
  const effGfx = (hi.px - lo.px) / lo.px;
  const lf = effGfx / effData;
  const band = [];
  for (const dl of [-1, 1]) {
    for (const dh of [-1, 1]) {
      const lpx = Math.max(1, lo.px + dl);
      const hpx = Math.max(1, hi.px + dh);
      band.push(((hpx - lpx) / lpx) / effData);
    }
  }
  const lfMin = Math.min(...band), lfMax = Math.max(...band);
  const crossesHonest = (lfMin < 0.95 && lfMax >= 0.95) || (lfMin <= 1.05 && lfMax > 1.05);
  $("inspLF").textContent = lf.toFixed(2) + "x";
  let [label, fg, bg] = classify(lf);
  if (crossesHonest) {
    label = "INDETERMINATE (±1px tolerance)";
    fg = "#854d0e"; bg = "#fef9c3";
  }
  verdict.textContent = label; verdict.style.color = fg; verdict.style.background = bg;
  const pct = (x) => (x * 100).toFixed(1) + "%";
  $("inspFormula").textContent = "graphic: (" + hi.px.toFixed(0) + " − " + lo.px.toFixed(0) + ") / " + lo.px.toFixed(0) + " = " + pct(effGfx) + "   ÷   data: (" + hi.v + " − " + lo.v + ") / " + lo.v + " = " + pct(effData) + "   =   " + lf.toFixed(4) + "   (±1px band: " + lfMin.toFixed(2) + "x – " + lfMax.toFixed(2) + "x)";
  $("inspNote").textContent = "Stated values change by " + pct(effData) + " while measured bar heights change by " + pct(effGfx) + ". ±1px drag sensitivity: " + lfMin.toFixed(2) + "x to " + lfMax.toFixed(2) + "x.";
  const maxPx = Math.max(a.px, b.px);
  const h = (p) => Math.max(2, Math.round(100 * p / maxPx));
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
      inspSetTarget(insp.target === "A" ? "B" : "A");
    }
    inspRedraw(); inspCompute();
  };
  cv.addEventListener("pointerup", finish);
  cv.addEventListener("pointercancel", finish);
  $("inspTargetA").addEventListener("click", () => inspSetTarget("A"));
  $("inspTargetB").addEventListener("click", () => inspSetTarget("B"));
  $("inspReset").addEventListener("click", () => { insp.A = null; insp.B = null; insp.drag = null; $("inspAVal").value = ""; $("inspBVal").value = ""; inspSetTarget("A"); inspRedraw(); inspCompute(); });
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
        "samples/slides/stress_truncated_axis.png": "stress_truncated_axis.png",
    }
    for src, dst in copies.items():
        shutil.copyfile(ROOT / src, charts / dst)


def rewrite_scorecard(doc: str) -> str:
    def deck_link(m: re.Match) -> str:
        return f'href="{report_html_name(m.group(1))}"'

    def json_link(m: re.Match) -> str:
        return f'href="{report_json_name(m.group(1))}"'

    doc = re.sub(r'href="/decks/([A-Z]+)"', deck_link, doc)
    doc = re.sub(r'href="/api/reports/([A-Z]+)"', json_link, doc)
    doc = doc.replace('href="/"', 'href="index.html"')
    return add_favicon(doc)


def rewrite_report_html(doc: str) -> str:
    doc = doc.replace('href="/"', 'href="../index.html"')
    doc = doc.replace('href="/scorecard"', 'href="../scorecard.html"')
    return add_favicon(doc)


def add_favicon(doc: str) -> str:
    if 'rel="icon"' in doc or "rel='icon'" in doc:
        return doc
    m = re.search(r"<meta charset=[^>]*>", doc)
    if m:
        return doc[: m.end()] + "\n" + FAVICON + doc[m.end():]
    return doc.replace("<head>", "<head>\n" + FAVICON, 1)


def build(out: Path) -> Path:
    if out.exists():
        shutil.rmtree(out)
    (out / "reports").mkdir(parents=True)
    items = deck_items()
    index = build_index(items)
    (out / "index.html").write_text(index, encoding="utf-8")

    card = build_scorecard()
    (out / "scorecard.html").write_text(rewrite_scorecard(render_scorecard_html(card)), encoding="utf-8")
    (out / "reports" / "benchmark_scorecard.json").write_text(json.dumps(card, indent=2), encoding="utf-8")

    for d in DECKS:
        for name in (report_html_name(d["key"]), report_json_name(d["key"])):
            src = REPORTS / name.split("/", 1)[1]
            if name.endswith(".html"):
                (out / name).write_text(rewrite_report_html(src.read_text(encoding="utf-8")), encoding="utf-8")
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
