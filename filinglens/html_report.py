"""Visual Side-by-Side HTML Evidence Diff UI & Content-Addressed JSON Report Builder."""

from __future__ import annotations

import base64
import hashlib
import html
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from filinglens.chart_geometry import LieFactorAudit
from filinglens.reg_g_auditor import AuditedClaimResult


def _fmt_val(val: Optional[float], unit: str) -> str:
    if val is None:
        return "N/A"
    if unit == "pct":
        return f"{val:.2f}%"
    if unit == "USD/shares":
        return f"${val:,.2f}"
    if abs(val) >= 1e9:
        return f"${val / 1e9:,.3f}B"
    if abs(val) >= 1e6:
        return f"${val / 1e6:,.1f}M"
    return f"${val:,.0f}"


def _img_to_data_uri(path: str | Path) -> str:
    p = Path(path)
    if not p.exists():
        return ""
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
    mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
    return f"data:{mime};base64,{b64}"


def _verdict_badge(verdict: str) -> str:
    palette = {
        "VERIFIED_GAAP": ("#065f46", "#d1fae5", "VERIFIED GAAP"),
        "VERIFIED_GAAP_ROUNDED": ("#047857", "#ecfdf5", "VERIFIED GAAP (ROUNDED)"),
        "VERIFIED_NON_GAAP_RECONCILED": ("#1e40af", "#dbeafe", "RECONCILED NON-GAAP"),
        "NON_GAAP_UNRECONCILED_GAP": ("#9a3412", "#ffedd5", "UNRECONCILED NON-GAAP"),
        "DISCREPANCY": ("#991b1b", "#fee2e2", "DISCREPANCY"),
        "NOT_APPLICABLE_FOR_SECTOR": ("#475569", "#f1f5f9", "N/A FOR SECTOR"),
        "UNVERIFIABLE": ("#6b7280", "#f3f4f6", "UNVERIFIABLE"),
    }
    fg, bg, label = palette.get(verdict, ("#334155", "#f1f5f9", verdict))
    return (
        f'<span class="badge" style="color:{fg};background:{bg};border:1px solid {fg}33;">'
        f"{html.escape(label)}</span>"
    )


def build_json_evidence_report(
    *,
    ticker: str,
    entity_name: str,
    cik: str,
    sector: str,
    document_title: str,
    pdf_path: str | Path,
    model_name: str,
    mode: str,
    claims: Sequence[AuditedClaimResult],
    chart_audits: Sequence[LieFactorAudit],
) -> Dict[str, Any]:
    pdf_p = Path(pdf_path)
    pdf_sha = hashlib.sha256(pdf_p.read_bytes()).hexdigest() if pdf_p.exists() else ""

    summary = {
        "total_claims": len(claims),
        "verified_gaap": sum(1 for c in claims if c.verdict in {"VERIFIED_GAAP", "VERIFIED_GAAP_ROUNDED"}),
        "verified_non_gaap_reconciled": sum(1 for c in claims if c.verdict == "VERIFIED_NON_GAAP_RECONCILED"),
        "discrepancies": sum(1 for c in claims if c.verdict in {"DISCREPANCY", "NON_GAAP_UNRECONCILED_GAP"}),
        "not_applicable_for_sector": sum(1 for c in claims if c.verdict == "NOT_APPLICABLE_FOR_SECTOR"),
        "charts_audited": len(chart_audits),
        "chart_honest": sum(1 for a in chart_audits if a.status == "HONEST_SCALE"),
        "chart_alerts": sum(1 for a in chart_audits if a.status == "TRUNCATED_AXIS_DISTORTION"),
    }

    body: Dict[str, Any] = {
        "schema_version": "filinglens.v1",
        "entity": {
            "ticker": ticker,
            "entity_name": entity_name,
            "cik": cik,
            "sector": sector,
        },
        "document": {
            "title": document_title,
            "file_name": pdf_p.name,
            "pdf_sha256": pdf_sha,
        },
        "engine": {
            "vlm_model": model_name,
            "mode": mode,
            "xbrl_source": "https://data.sec.gov/api/xbrl/companyfacts/",
        },
        "summary": summary,
        "claims": [c.to_dict() for c in claims],
        "chart_audits": [a.to_dict() for a in chart_audits],
    }

    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(canonical).hexdigest()
    return {"evidence_sha256": digest, **body}


def render_html_report(
    report: Dict[str, Any],
    slide_previews: Sequence[Dict[str, str]],
    output_html_path: str | Path,
) -> Path:
    """Render a self-contained visual side-by-side HTML Evidence Audit Report."""
    ent = report["entity"]
    doc = report["document"]
    summ = report["summary"]
    digest = report["evidence_sha256"]
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    slide_cards_html: List[str] = []
    for sp in slide_previews:
        data_uri = _img_to_data_uri(sp["image_path"])
        caption = html.escape(sp.get("caption", ""))
        title = html.escape(sp.get("title", "Slide Preview"))
        tag_text = html.escape(sp.get("badge", ""))
        badge_cls = sp.get("badge_class", "badge-neutral")
        slide_cards_html.append(
            f"""
            <div class="slide-card">
              <div class="slide-card-head">
                <span class="slide-title">{title}</span>
                {f'<span class="mini-pill {badge_cls}">{tag_text}</span>' if tag_text else ''}
              </div>
              <div class="slide-img-wrap">
                <img src="{data_uri}" alt="{title}" />
              </div>
              {f'<p class="slide-caption">{caption}</p>' if caption else ''}
            </div>
            """
        )

    claim_rows_html: List[str] = []
    for c in report["claims"]:
        period_str = f"FY{str(c['fiscal_year'])[-2:]} {c['fiscal_period']}"
        if c.get("xbrl_status") == "DERIVED_Q4":
            period_str += ' <span class="derived-tag">FY-9M</span>'
        sec_cell = "—"
        if c.get("xbrl_accn") and c.get("xbrl_sec_url"):
            sec_cell = (
                f'<a class="sec-link" href="{html.escape(c["xbrl_sec_url"])}" target="_blank" rel="noopener">'
                f'{html.escape(c["xbrl_accn"])}</a><br/>'
                f'<span class="tag-mono">{html.escape(str(c.get("xbrl_tag") or ""))}</span>'
            )
        delta_str = "—"
        if c.get("delta_pct") is not None:
            delta_str = f"{c['delta_pct']:+.2f}%"
        regg_str = html.escape(c.get("basis", "GAAP"))
        if c.get("reg_g_bridge_slide") is not None:
            prom = "GAAP Prominent" if c.get("reg_g_gaap_prominent") else "Prominence Warn"
            regg_str += f'<br/><span class="regg-sub">Slide {c["reg_g_bridge_slide"]} Bridge · {prom}</span>'

        claim_rows_html.append(
            f"""
            <tr>
              <td><strong>{html.escape(c['claim_id'])}</strong><br/><span class="muted">Slide {c['slide_number']}</span></td>
              <td><strong>{html.escape(c['metric'])}</strong><br/><span class="muted">{period_str}</span></td>
              <td class="num">{html.escape(str(c['claimed_raw']))}</td>
              <td class="num">{_fmt_val(c.get('xbrl_value'), c.get('xbrl_unit', 'USD'))}</td>
              <td class="num">{delta_str}</td>
              <td>{regg_str}</td>
              <td>{sec_cell}</td>
              <td>{_verdict_badge(c['verdict'])}<div class="expl">{html.escape(c.get('explanation', ''))}</div></td>
            </tr>
            """
        )

    chart_cards_html: List[str] = []
    for a in report["chart_audits"]:
        is_alert = a["status"] == "TRUNCATED_AXIS_DISTORTION"
        pill_cls = "pill-red" if is_alert else "pill-green"
        lf_val = f"{a['lie_factor']:.2f}x" if a.get("lie_factor") is not None else "N/A"
        bars_summary = ", ".join(
            f"{b['label']} ({b['data_value']:g} -> {b['pixel_height']}px)" for b in a.get("bars", [])
        )
        chart_cards_html.append(
            f"""
            <div class="chart-audit-row {'chart-alert' if is_alert else 'chart-ok'}">
              <div class="chart-audit-top">
                <strong>{html.escape(a['chart_title'])}</strong>
                <span class="mini-pill {pill_cls}">Lie Factor {lf_val} · {html.escape(a['status'].replace('_', ' '))}</span>
              </div>
              <div class="chart-audit-note">{html.escape(a.get('note', ''))}</div>
              <div class="chart-audit-bars"><span class="muted">Measured Bars:</span> {html.escape(bars_summary)}</div>
            </div>
            """
        )

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>FilingLens Evidence Audit — {html.escape(ent['ticker'])} ({html.escape(ent['entity_name'])})</title>
<style>
  :root {{
    --bg: #0b1120;
    --surface: #111827;
    --card: #1e293b;
    --border: #334155;
    --text: #f8fafc;
    --muted: #94a3b8;
    --accent: #38bdf8;
    --green: #10b981;
    --blue: #3b82f6;
    --red: #ef4444;
    --amber: #f59e0b;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.45;
  }}
  .page {{ max-width: 1480px; margin: 0 auto; padding: 28px 32px 48px; }}
  .header {{
    display: flex; justify-content: space-between; align-items: flex-start; gap: 24px;
    border-bottom: 1px solid var(--border); padding-bottom: 20px; margin-bottom: 24px;
  }}
  .brand {{ font-size: 13px; letter-spacing: 0.12em; text-transform: uppercase; color: var(--accent); font-weight: 700; }}
  h1 {{ margin: 6px 0 8px; font-size: 28px; font-weight: 700; letter-spacing: -0.02em; }}
  .meta-line {{ color: var(--muted); font-size: 13px; display: flex; flex-wrap: wrap; gap: 14px; }}
  .sha-box {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
    padding: 12px 16px; min-width: 310px; font-size: 12px;
  }}
  .sha-label {{ color: var(--muted); text-transform: uppercase; letter-spacing: 0.08em; font-size: 10px; font-weight: 700; }}
  .sha-val {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; color: #7dd3fc; word-break: break-all; margin-top: 4px; }}
  .kpi-grid {{
    display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 14px; margin-bottom: 26px;
  }}
  .kpi {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 16px 18px;
  }}
  .kpi-label {{ color: var(--muted); font-size: 12px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; }}
  .kpi-num {{ font-size: 28px; font-weight: 700; margin-top: 6px; }}
  .kpi-green {{ color: var(--green); }}
  .kpi-blue {{ color: #60a5fa; }}
  .kpi-red {{ color: #f87171; }}
  .kpi-amber {{ color: var(--amber); }}
  .layout {{
    display: grid; grid-template-columns: 410px minmax(0, 1fr); gap: 20px; align-items: start;
  }}
  .panel {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 18px 20px;
  }}
  .panel h2 {{ margin: 0 0 14px; font-size: 16px; font-weight: 700; color: #e2e8f0; }}
  .slide-card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 10px;
    padding: 12px; margin-bottom: 16px;
  }}
  .slide-card:last-child {{ margin-bottom: 0; }}
  .slide-card-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 10px; }}
  .slide-title {{ font-size: 13px; font-weight: 700; }}
  .slide-img-wrap img {{ width: 100%; height: auto; border-radius: 6px; display: block; border: 1px solid #475569; }}
  .slide-caption {{ margin: 8px 0 0; font-size: 12px; color: var(--muted); }}
  .mini-pill {{
    font-size: 11px; font-weight: 700; padding: 3px 8px; border-radius: 999px; white-space: nowrap;
  }}
  .pill-green {{ background: #064e3b; color: #6ee7b7; border: 1px solid #10b98155; }}
  .pill-red {{ background: #7f1d1d; color: #fca5a5; border: 1px solid #ef444455; }}
  .pill-amber {{ background: #78350f; color: #fcd34d; border: 1px solid #f59e0b55; }}
  .badge-neutral {{ background: #334155; color: #e2e8f0; }}
  .table-wrap {{ overflow-x: auto; }} table {{ width: 100%; border-collapse: collapse; font-size: 12px; table-layout: auto; }}
  th {{
    text-align: left; padding: 10px 10px; color: var(--muted); font-size: 11px;
    text-transform: uppercase; letter-spacing: 0.05em; border-bottom: 1px solid var(--border);
  }}
  td {{ padding: 11px 10px; border-bottom: 1px solid #1e293b; vertical-align: top; }}
  tr:last-child td {{ border-bottom: none; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
  .muted {{ color: var(--muted); font-size: 11.5px; }}
  .badge {{
    display: inline-block; font-size: 10.5px; font-weight: 700; padding: 3px 8px;
    border-radius: 999px; letter-spacing: 0.03em; white-space: nowrap;
  }}
  .derived-tag {{
    display: inline-block; background: #1e3a8a; color: #93c5fd; font-size: 10px;
    padding: 1px 5px; border-radius: 4px; font-weight: 700; margin-left: 4px;
  }}
  .sec-link {{ color: #38bdf8; text-decoration: none; font-family: ui-monospace, Menlo, monospace; font-size: 11.5px; }}
  .sec-link:hover {{ text-decoration: underline; }}
  .tag-mono {{ font-family: ui-monospace, Menlo, monospace; font-size: 10px; color: var(--muted); word-break: break-all; display: inline-block; max-width: 155px; }}
  .regg-sub {{ font-size: 11px; color: #93c5fd; }}
  .expl {{ font-size: 11px; color: #cbd5e1; margin-top: 5px; max-width: 240px; word-break: break-word; }}
  .chart-audit-row {{
    background: var(--card); border-radius: 10px; padding: 12px 14px; margin-bottom: 12px;
    border-left: 4px solid var(--green);
  }}
  .chart-audit-row.chart-alert {{ border-left-color: var(--red); }}
  .chart-audit-top {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 6px; }}
  .chart-audit-note {{ font-size: 12.5px; color: #e2e8f0; }}
  .chart-audit-bars {{ font-size: 11.5px; color: #cbd5e1; margin-top: 6px; font-family: ui-monospace, Menlo, monospace; }}
  .footer {{ margin-top: 24px; color: var(--muted); font-size: 11.5px; text-align: center; }}
</style>
</head>
<body>
  <div class="page">
    <div class="header">
      <div>
        <div class="brand">FilingLens v1 · Multimodal SEC EDGAR Evidence Auditor</div>
        <h1>{html.escape(ent['entity_name'])} ({html.escape(ent['ticker'])}) — {html.escape(doc['title'])}</h1>
        <div class="meta-line">
          <span><strong>CIK:</strong> {html.escape(ent['cik'])}</span>
          <span><strong>Sector:</strong> {html.escape(ent['sector'])}</span>
          <span><strong>VLM:</strong> {html.escape(report['engine']['vlm_model'])} ({html.escape(report['engine']['mode'])})</span>
          <span><strong>Source PDF:</strong> {html.escape(doc['file_name'])}</span>
        </div>
      </div>
      <div class="sha-box">
        <div class="sha-label">Content-Addressed Evidence SHA-256</div>
        <div class="sha-val">{html.escape(digest)}</div>
        <div class="muted" style="margin-top:6px;">Generated {generated_at} · Live SEC EDGAR XBRL</div>
      </div>
    </div>

    <div class="kpi-grid">
      <div class="kpi">
        <div class="kpi-label">Verified GAAP</div>
        <div class="kpi-num kpi-green">{summ['verified_gaap']}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Reconciled Non-GAAP</div>
        <div class="kpi-num kpi-blue">{summ['verified_non_gaap_reconciled']}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Charts Honest Scale</div>
        <div class="kpi-num kpi-green">{summ['chart_honest']} / {summ['charts_audited']}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Lie Factor Alerts</div>
        <div class="kpi-num {'kpi-red' if summ['chart_alerts'] else 'kpi-green'}">{summ['chart_alerts']}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Discrepancies</div>
        <div class="kpi-num {'kpi-red' if summ['discrepancies'] else 'kpi-green'}">{summ['discrepancies']}</div>
      </div>
    </div>

    <div class="layout">
      <div class="panel">
        <h2>Visual Slide &amp; CV Geometry Evidence</h2>
        {''.join(slide_cards_html)}
      </div>

      <div style="display:flex;flex-direction:column;gap:20px;">
        <div class="panel">
          <h2>Claim-by-Claim Live SEC EDGAR XBRL &amp; Reg G Audit</h2>
          <div class="table-wrap"><table>
            <thead>
              <tr>
                <th>Claim</th>
                <th>Metric / Period</th>
                <th class="num">Claimed</th>
                <th class="num">SEC XBRL</th>
                <th class="num">Delta</th>
                <th>Basis / Reg G</th>
                <th>SEC Filing</th>
                <th>Verdict &amp; Rationale</th>
              </tr>
            </thead>
            <tbody>
              {''.join(claim_rows_html)}
            </tbody>
          </table></div>
        </div>

        <div class="panel">
          <h2>Deterministic CV Tufte Lie Factor Audits (VisDeception Guard)</h2>
          {''.join(chart_cards_html) if chart_cards_html else '<p class="muted">No bar charts audited in this deck.</p>'}
        </div>
      </div>
    </div>

    <div class="footer">
      FilingLens v1 · Deterministic SEC EDGAR XBRL Reconciliation + OpenCV/NumPy Tufte Lie Factor Grounding + Cross-Slide Reg G Auditor
    </div>
  </div>
</body>
</html>
"""
    out_p = Path(output_html_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(html_doc, encoding="utf-8")
    return out_p
