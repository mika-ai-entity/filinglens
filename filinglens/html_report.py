"""Visual Side-by-Side HTML Evidence Diff UI, CSV Exporter & Content-Addressed JSON Report Builder."""

from __future__ import annotations

import base64
import csv
import hashlib
import html
import io
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from filinglens.chart_geometry import LieFactorAudit
from filinglens.reg_g_auditor import AuditedClaimResult


METRIC_LABELS: Dict[str, str] = {
    "revenue": "Revenue",
    "net_interest_income": "Net Interest Income",
    "noninterest_income": "Noninterest Income",
    "gross_profit": "Gross Profit",
    "gross_margin_pct": "Gross Margin",
    "cost_of_revenue": "Cost of Revenue",
    "operating_income": "Operating Income",
    "operating_margin_pct": "Operating Margin",
    "pretax_income": "Pre-Tax Income",
    "net_income": "Net Income",
    "eps_diluted": "Diluted EPS",
    "eps_basic": "Basic EPS",
    "adjusted_ebitda": "Adjusted EBITDA",
    "operating_cash_flow": "Operating Cash Flow",
    "capex": "Capital Expenditures",
    "free_cash_flow": "Free Cash Flow",
    "adjusted_free_cash_flow": "Adjusted Free Cash Flow",
    "share_repurchases": "Share Repurchases",
    "dividends_paid": "Dividends Paid",
    "assets": "Total Assets",
    "stockholders_equity": "Stockholders' Equity",
    "cash_and_equivalents": "Cash & Equivalents",
}


def humanize_metric(metric: str) -> str:
    if not metric:
        return ""
    if metric in METRIC_LABELS:
        return METRIC_LABELS[metric]
    return metric.replace("_", " ").title()


def _detect_claimed_scale(claimed_raw: Any, unit: str) -> Optional[str]:
    if unit in {"pct", "USD/shares"}:
        return unit
    s = str(claimed_raw or "").strip()
    if re.search(r"\b[Bb]\b|[Bb](?:illion|\.?)(?:\)|$)|\d[Bb]\)?$", s):
        return "billions"
    if re.search(r"\b[Mm]\b|[Mm](?:illion|\.?)(?:\)|$)|\d[Mm]\)?$", s):
        return "millions"
    return None


def normalize_negative_display(raw: Any) -> str:
    """Standardize accounting-parentheses negatives like ($9,065M) or $(42.4B) to leading-minus (-$9,065M)."""
    s = str(raw if raw is not None else "").strip()
    if not s:
        return s
    m = re.match(r"^\(\s*\$?\s*([0-9][0-9.,]*\s*[a-zA-Z%]*)\s*\)$", s)
    if m:
        has_dollar = "$" in s
        inner = m.group(1).strip()
        return f"-{'$' if has_dollar else ''}{inner}"
    m2 = re.match(r"^\$\(\s*([0-9][0-9.,]*\s*[a-zA-Z%]*)\s*\)$", s)
    if m2:
        return "-" + "$" + m2.group(1).strip()
    return s


def _csv_unit(unit: str) -> str:
    u = str(unit or "").strip()
    if u in {"pct", "%", "percent"}:
        return "%"
    if u in {"USD/shares", "USD/share", "per_share"}:
        return "USD/share"
    if u in {"N/A", ""}:
        return ""
    return u


def _fmt_val(val: Optional[float], unit: str, align_scale: Optional[str] = None) -> str:
    if val is None:
        return "N/A"
    if unit == "pct":
        return f"{val:.2f}%"
    if unit == "USD/shares":
        return f"${val:,.2f}"
    neg = val < 0
    a = abs(val)
    sign = "-" if neg else ""
    if align_scale == "millions":
        return f"{sign}${a / 1e6:,.1f}M"
    if align_scale == "billions":
        return f"{sign}${a / 1e9:,.2f}B"
    if a >= 1e9:
        return f"{sign}${a / 1e9:,.3f}B"
    if a >= 1e6:
        return f"{sign}${a / 1e6:,.1f}M"
    return f"{sign}${a:,.0f}"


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
        "SEGMENT_OR_SCOPE_UNMAPPED": ("#854d0e", "#fef9c3", "SEGMENT / SCOPE REVIEW"),
        "NOT_APPLICABLE_FOR_SECTOR": ("#475569", "#f1f5f9", "N/A FOR SECTOR"),
        "PRELIMINARY_AWAITING_FILING": ("#1d4ed8", "#dbeafe", "PRELIMINARY (8-K / AWAITING 10-K)"),
        "UNVERIFIABLE": ("#6b7280", "#f3f4f6", "UNVERIFIABLE"),
    }
    fg, bg, label = palette.get(verdict, ("#334155", "#f1f5f9", verdict))
    return (
        f'<span class="badge" style="color:{fg};background:{bg};border:1px solid {fg}33;">'
        f"{html.escape(label)}</span>"
    )


def _chart_status_label(status: str) -> tuple[str, str]:
    mapping = {
        "HONEST_SCALE": ("HONEST SCALE", "pill-green"),
        "MILD_VISUAL_DISTORTION": ("MILD DISTORTION", "pill-amber"),
        "COMPRESSED_UNDERSTATED_SCALE": ("COMPRESSED / UNDERSTATED SCALE", "pill-amber"),
        "TRUNCATED_AXIS_DISTORTION": ("TRUNCATED-AXIS DISTORTION", "pill-red"),
    }
    return mapping.get(status, (status.replace("_", " "), "badge-neutral"))


def build_key_findings(report: Dict[str, Any]) -> List[Dict[str, str]]:
    """Build 3 analyst-facing executive bullets highlighting red flags, Reg G bridges, and GAAP tie-outs."""
    summ = report.get("summary", {})
    claims = report.get("claims", [])
    charts = report.get("chart_audits", [])
    bullets: List[Dict[str, str]] = []

    # 1. Chart scale / red flags bullet
    trunc = [c for c in charts if c.get("status") == "TRUNCATED_AXIS_DISTORTION"]
    mild = [c for c in charts if c.get("status") in {"MILD_VISUAL_DISTORTION", "COMPRESSED_UNDERSTATED_SCALE"}]
    if trunc:
        max_lf = max((c.get("lie_factor") or 0.0) for c in trunc)
        titles = ", ".join(c["chart_title"].split("—")[-1].strip() for c in trunc[:3])
        bullets.append({
            "kind": "red",
            "title": "Chart Distortion Alert",
            "text": f"{len(trunc)} truncated-axis chart{'s' if len(trunc) != 1 else ''} flagged (up to {max_lf:.2f}x Lie Factor): {titles}.",
        })
    elif mild:
        max_lf = max((c.get("lie_factor") or 0.0) for c in mild)
        bullets.append({
            "kind": "amber",
            "title": "Chart Scale Check",
            "text": f"{len(mild)} of {len(charts)} audited chart{'s' if len(charts) != 1 else ''} show mild scale variance ({max_lf:.2f}x Lie Factor); no severe truncated-axis distortion.",
        })
    elif charts:
        lfs = [f"{c['lie_factor']:.2f}x" for c in charts if c.get("lie_factor") is not None]
        bullets.append({
            "kind": "green",
            "title": "Chart Scale Integrity",
            "text": (
                f"The 1 audited bar chart passed Honest Scale verification ({', '.join(lfs[:4])}); zero truncated-axis alerts."
                if len(charts) == 1 else
                f"All {len(charts)} audited bar charts passed Honest Scale verification ({', '.join(lfs[:4])}); zero truncated-axis alerts."
            ),
        })
    else:
        ext_meta = report.get("extraction") or {}
        is_upload = bool(ext_meta) or "live upload" in str(report.get("engine", {}).get("mode", "")).lower()
        if is_upload:
            bullets.append({
                "kind": "neutral",
                "title": "Chart Audit Scope",
                "text": "Bar charts were not analyzed in text-layer mode (not checked). Use the Chart Scale Audit tool to measure any chart screenshot.",
            })
        else:
            bullets.append({
                "kind": "neutral",
                "title": "Filing Scope",
                "text": "Tabular financial disclosure audit — no bar charts audited in this release.",
            })

    # 2. Discrepancies & GAAP tie-out bullet
    gaap_ok = int(summ.get("verified_gaap", 0))
    disc = int(summ.get("discrepancies", 0))
    total_claims = int(summ.get("total_claims", len(claims)))
    if disc > 0:
        bullets.append({
            "kind": "red",
            "title": "Filing Discrepancy",
            "text": f"{disc} of {total_claims} extracted claims show a material variance vs. SEC EDGAR XBRL filings.",
        })
    elif total_claims > 0:
        def _is_ng(c: Dict[str, Any]) -> bool:
            return str(c.get("basis", "")).lower().startswith("non")

        gaap_claims = [c for c in claims if not _is_ng(c)]
        gaap_q4 = [c for c in gaap_claims if c.get("xbrl_status") == "DERIVED_Q4"]
        ng_q4 = [c for c in claims if _is_ng(c) and c.get("xbrl_status") == "DERIVED_Q4"]
        gaap_fy = [c for c in gaap_claims if c.get("xbrl_status") != "DERIVED_Q4" and str(c.get("fiscal_period", "")).upper() == "FY"]
        derived_ytd = sum(
            1 for c in gaap_claims
            if str(c.get("xbrl_status", "")).startswith("DERIVED_") and c.get("xbrl_status") != "DERIVED_Q4"
        )
        extra = ""
        if gaap_q4:
            parts = [f"{len(gaap_q4)} standalone Q4 (FY−9M) GAAP derivation{'s' if len(gaap_q4) != 1 else ''}"]
            mixed = len(gaap_q4) < len(gaap_claims) or bool(ng_q4)
            if mixed and gaap_fy:
                fy_labels = sorted({f"FY{str(c.get('fiscal_year', ''))[-2:]}" for c in gaap_fy})
                parts.append(f"{len(gaap_fy)} full-year {'/'.join(fy_labels)} GAAP")
            if mixed and ng_q4:
                parts.append(f"{len(ng_q4)} Q4 Non-GAAP")
            extra = " (includes " + " + ".join(parts) + ")"
        elif derived_ytd:
            extra = f" (includes {derived_ytd} YTD-differenced quarterly cash-flow derivation{'s' if derived_ytd != 1 else ''})"
        prelim_cnt = int(summ.get("preliminary", 0))
        scope_cnt = int(summ.get("scope_review", 0))
        ext_meta = report.get("extraction") or {}
        cov_str = ""
        if ext_meta.get("pages_total"):
            cov_str = f" Coverage: {ext_meta.get('pages_with_claims_count', '?')} of {ext_meta.get('pages_total')} pages had extracted claims ({ext_meta.get('pages_with_text', '?')} pages with text)."
        scope_str = f" {scope_cnt} additional claim{'s' if scope_cnt != 1 else ''} flagged for scope/definition review." if scope_cnt > 0 else ""
        if gaap_ok == 0 and prelim_cnt > 0:
            bullets.append({
                "kind": "blue",
                "title": "Preliminary 8-K / Awaiting SEC XBRL Filing",
                "text": f"{prelim_cnt} extracted claim{'s' if prelim_cnt != 1 else ''} cover a fiscal period newer than the latest filed 10-Q/10-K (preliminary 8-K release; no XBRL tie-out available yet).{scope_str}{cov_str}",
            })
        else:
            bullets.append({
                "kind": "amber" if scope_cnt > 0 else "green",
                "title": "SEC XBRL Tie-Out" + (" (with Scope Review)" if scope_cnt > 0 else ""),
                "text": f"{gaap_ok} of {total_claims} extracted GAAP claim{'s' if gaap_ok != 1 else ''} tie cleanly to live SEC EDGAR XBRL with 0 material discrepancies{extra}.{scope_str}{cov_str}",
            })
    elif str(report.get("entity", {}).get("ticker", "")).upper() == "STRESS":
        bullets.append({
            "kind": "neutral",
            "title": "Synthetic Calibration Benchmark",
            "text": "Standalone chart-scale calibration test verifying truncated-axis detection (not an SEC filer).",
        })
    else:
        ext = report.get("extraction") or {}
        bullets.append({
            "kind": "red",
            "title": "INCOMPLETE / NOT AUDITED — 0 Claims Extracted",
            "text": (
                f"No verifiable financial claims were extracted ({ext.get('pages_with_text', '?')}/{ext.get('pages_total', ext.get('pages', '?'))} "
                f"pages with text, {ext.get('candidate_metrics_found', 0)} candidate metric labels found). "
                "Do not interpret 0 discrepancies as clean verification."
            ),
        })

    # 3. Non-GAAP reconciliation / Preliminary 8-K bullet
    ng_ok = int(summ.get("verified_non_gaap_reconciled", 0))
    prelim = int(summ.get("preliminary", 0))
    ng_claims = [c for c in claims if c.get("basis", "").lower() == "non-gaap"]
    already_prelim = any("Preliminary" in b.get("title", "") for b in bullets)
    if prelim > 0 and not already_prelim:
        bullets.append({
            "kind": "blue",
            "title": "Preliminary 8-K / Awaiting 10-K",
            "text": f"{prelim} claim{'s' if prelim != 1 else ''} cover a fiscal period newer than the latest filed 10-Q/10-K XBRL and are tagged PRELIMINARY pending SEC filing.",
        })
    elif ng_ok > 0:
        ng_names = sorted({humanize_metric(c["metric"]) for c in ng_claims})
        prom_ok = all(c.get("reg_g_gaap_prominent", True) for c in ng_claims)
        prom_txt = "Reconciliation tied out; GAAP anchor verified with equal or greater prominence." if prom_ok else "Prominence warning flagged on one or more slides."
        bullets.append({
            "kind": "blue" if prom_ok else "amber",
            "title": "Non-GAAP Reconciliations",
            "text": f"{ng_ok} Non-GAAP claim{'s' if ng_ok != 1 else ''} ({', '.join(ng_names[:3])}) reconciled to appendix GAAP bridges. {prom_txt}",
        })
    elif total_claims > 0:
        bullets.append({
            "kind": "neutral",
            "title": "Reporting Basis",
            "text": f"All {total_claims} extracted claims are reported on a GAAP basis (no Non-GAAP bridge required for these extracted rows; unexamined pages are not covered).",
        })
    elif str(report.get("entity", {}).get("ticker", "")).upper() == "STRESS":
        bullets.append({
            "kind": "amber",
            "title": "Calibration Reference",
            "text": "Isolated outside real company scorecards to keep issuer audit counts 100% free of synthetic fixtures.",
        })

    return bullets[:3]


def _csv_raw_number(v: Any) -> str:
    """Raw numeric value (base units, e.g. USD dollars) for Excel modelling; blank if missing."""
    if v is None or v == "":
        return ""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return ""
    return str(int(round(f))) if math.isclose(f, round(f), rel_tol=1e-12, abs_tol=1e-6) else repr(round(f, 6))


def build_report_csv(report: Dict[str, Any]) -> str:
    """Serialize audited claims from a report dict to analyst-ready CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Claim ID",
        "Slide",
        "Metric",
        "Period",
        "Basis",
        "Unit",
        "Claimed",
        "SEC XBRL",
        "Delta",
        "Status",
        "XBRL Tag",
        "Accession",
        "SEC URL",
        "claimed_raw",
        "sec_xbrl_raw",
    ])
    for c in report.get("claims", []):
        unit = c.get("xbrl_unit", "USD")
        scale = _detect_claimed_scale(c.get("claimed_raw"), unit)
        delta_str = f"{c['delta_pct']:+.2f}%" if c.get("delta_pct") is not None else ""
        writer.writerow([
            c.get("claim_id", ""),
            c.get("slide_number", ""),
            humanize_metric(c.get("metric", "")),
            f"FY{str(c.get('fiscal_year', ''))[-2:]} {c.get('fiscal_period', '')}".strip(),
            c.get("basis", ""),
            _csv_unit(unit),
            normalize_negative_display(c.get("claimed_raw", "")),
            _fmt_val(c.get("xbrl_value"), unit, align_scale=scale),
            delta_str,
            c.get("verdict", ""),
            c.get("xbrl_tag") or "",
            c.get("xbrl_accn") or "",
            c.get("xbrl_sec_url") or "",
            _csv_raw_number(c.get("claimed_value")),
            _csv_raw_number(c.get("xbrl_value")),
        ])
    return buf.getvalue()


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
        "preliminary": sum(1 for c in claims if c.verdict == "PRELIMINARY_AWAITING_FILING"),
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

    findings = build_key_findings(report)
    findings_html = "".join(
        f'<li class="finding finding-{html.escape(f["kind"])}"><strong>{html.escape(f["title"])}:</strong> {html.escape(f["text"])}</li>'
        for f in findings
    )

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
              <div class="slide-img-wrap" onclick="openLightbox(this.querySelector('img'), '{title}')">
                <img src="{data_uri}" alt="{title}" />
                <div class="zoom-hint">Click to zoom</div>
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
        elif str(c.get("xbrl_status", "")).startswith("DERIVED_"):
            period_str += ' <span class="derived-tag">YTD-Diff</span>'
        sec_cell = "—"
        if c.get("xbrl_accn") and c.get("xbrl_sec_url"):
            sec_cell = (
                f'<a class="sec-link" href="{html.escape(c["xbrl_sec_url"])}" target="_blank" rel="noopener">'
                f'{html.escape(c["xbrl_accn"])}</a><br/>'
                f'<span class="tag-mono" title="{html.escape(str(c.get("xbrl_tag") or ""))}">{html.escape(str(c.get("xbrl_tag") or ""))}</span>'
            )
        delta_str = "—"
        if c.get("delta_pct") is not None:
            delta_str = f"{c['delta_pct']:+.2f}%"
        regg_str = html.escape(c.get("basis", "GAAP"))
        if c.get("reg_g_bridge_slide") is not None:
            prom = "GAAP Prominent" if c.get("reg_g_gaap_prominent") else "Prominence Warn"
            regg_str += f'<br/><span class="regg-sub">Slide {c["reg_g_bridge_slide"]} Bridge · {prom}</span>'

        scale = _detect_claimed_scale(c.get("claimed_raw"), c.get("xbrl_unit", "USD"))
        metric_display = humanize_metric(c["metric"])

        claim_rows_html.append(
            f"""
            <tr>
              <td><strong>{html.escape(c['claim_id'])}</strong><br/><span class="muted">Slide {c['slide_number']}</span></td>
              <td><strong>{html.escape(metric_display)}</strong><br/><span class="muted">{period_str}</span></td>
              <td class="num">{html.escape(normalize_negative_display(c['claimed_raw']))}</td>
              <td class="num">{_fmt_val(c.get('xbrl_value'), c.get('xbrl_unit', 'USD'), align_scale=scale)}</td>
              <td class="num">{delta_str}</td>
              <td>{regg_str}</td>
              <td>{sec_cell}</td>
              <td>{_verdict_badge(c['verdict'])}<div class="expl">{html.escape(c.get('explanation', ''))}</div></td>
            </tr>
            """
        )

    chart_cards_html: List[str] = []
    for a in report["chart_audits"]:
        lbl, pill_cls = _chart_status_label(a["status"])
        is_alert = a["status"] == "TRUNCATED_AXIS_DISTORTION"
        is_warn = a["status"] in {"MILD_VISUAL_DISTORTION", "COMPRESSED_UNDERSTATED_SCALE"}
        row_cls = "chart-alert" if is_alert else ("chart-warn" if is_warn else "chart-ok")
        lf_val = f"{a['lie_factor']:.2f}x" if a.get("lie_factor") is not None else "N/A"
        bars_summary = ", ".join(
            f"{b['label']} ({b['data_value']:g} -> {b['pixel_height']}px)" for b in a.get("bars", [])
        )
        chart_cards_html.append(
            f"""
            <div class="chart-audit-row {row_cls}">
              <div class="chart-audit-top">
                <strong>{html.escape(a['chart_title'])}</strong>
                <span class="mini-pill {pill_cls}">Lie Factor {lf_val} · {html.escape(lbl)}</span>
              </div>
              <div class="chart-audit-note">{html.escape(a.get('note', ''))}</div>
              <div class="chart-audit-bars"><span class="muted">Measured Bars:</span> {html.escape(bars_summary)}</div>
            </div>
            """
        )

    csv_payload_json = json.dumps(build_report_csv(report))
    csv_filename_json = json.dumps(f"filinglens_{ent['ticker'].lower()}_audit.csv")
    sector_map = {
        "bank_financial": "Bank / Financial",
        "insurance_financial": "Insurance / Managed Care",
        "corporate": "Corporate",
    }
    sector_display = sector_map.get(ent["sector"], ent["sector"].replace("_", " ").title())

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><rect width='32' height='32' rx='8' fill='%230ea5e9'/><text x='16' y='22' font-size='14' font-family='sans-serif' font-weight='bold' fill='white' text-anchor='middle'>FL</text></svg>" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<meta name="evidence-sha256" content="{html.escape(digest)}" />
<title>FilingLens Audit — {html.escape(ent['ticker'])} ({html.escape(ent['entity_name'])})</title>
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
  .top-nav {{
    display: flex; justify-content: space-between; align-items: center; gap: 16px;
    padding: 12px 32px; background: #0f172a; border-bottom: 1px solid var(--border);
    font-size: 13px;
  }}
  .top-nav a {{ color: var(--accent); text-decoration: none; font-weight: 600; }}
  .top-nav a:hover {{ text-decoration: underline; }}
  .top-nav .nav-links {{ display: flex; gap: 18px; align-items: center; }}
  .page {{ max-width: 1480px; margin: 0 auto; padding: 24px 32px 48px; }}
  .header {{
    display: flex; justify-content: space-between; align-items: flex-start; gap: 24px;
    border-bottom: 1px solid var(--border); padding-bottom: 18px; margin-bottom: 20px; flex-wrap: wrap;
  }}
  .brand {{ font-size: 12px; letter-spacing: 0.12em; text-transform: uppercase; color: var(--accent); font-weight: 700; }}
  h1 {{ margin: 6px 0 8px; font-size: 26px; font-weight: 700; letter-spacing: -0.02em; }}
  .meta-line {{ color: var(--muted); font-size: 13px; display: flex; flex-wrap: wrap; gap: 14px; }}
  .header-actions {{ display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }}
  .btn {{
    display: inline-flex; align-items: center; gap: 6px; padding: 9px 14px; border-radius: 9px;
    border: 1px solid var(--border); background: var(--surface); color: var(--text);
    font: inherit; font-size: 13px; font-weight: 600; cursor: pointer; text-decoration: none;
  }}
  .btn:hover {{ border-color: var(--accent); color: var(--accent); }}
  .btn-primary {{ background: linear-gradient(135deg, #0ea5e9, #3b82f6); border-color: transparent; color: #fff; }}
  .btn-primary:hover {{ color: #fff; filter: brightness(1.06); }}
  .findings-box {{
    background: linear-gradient(180deg, #111c33, #111827);
    border: 1px solid #2b3b55; border-left: 4px solid var(--accent);
    border-radius: 12px; padding: 16px 20px; margin-bottom: 22px;
  }}
  .findings-title {{
    font-size: 12px; text-transform: uppercase; letter-spacing: 0.1em;
    color: var(--accent); font-weight: 800; margin-bottom: 10px;
  }}
  .findings-list {{ margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 7px; font-size: 13.5px; color: #e2e8f0; }}
  .finding-red strong {{ color: #fca5a5; }}
  .finding-amber strong {{ color: #fcd34d; }}
  .finding-green strong {{ color: #6ee7b7; }}
  .finding-blue strong {{ color: #93c5fd; }}
  .kpi-grid {{
    display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 14px; margin-bottom: 24px;
  }}
  .kpi {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px;
  }}
  .kpi-label {{ color: var(--muted); font-size: 11.5px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; }}
  .kpi-num {{ font-size: 26px; font-weight: 700; margin-top: 5px; }}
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
  .panel-head {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 14px; flex-wrap: wrap; }}
  .panel h2 {{ margin: 0; font-size: 16px; font-weight: 700; color: #e2e8f0; }}
  .slide-card {{
    background: var(--card); border: 1px solid var(--border); border-radius: 10px;
    padding: 12px; margin-bottom: 16px;
  }}
  .slide-card:last-child {{ margin-bottom: 0; }}
  .slide-card-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 10px; }}
  .slide-title {{ font-size: 13px; font-weight: 700; }}
  .slide-img-wrap {{ position: relative; cursor: zoom-in; }}
  .slide-img-wrap img {{ width: 100%; height: auto; border-radius: 6px; display: block; border: 1px solid #475569; transition: border-color .15s; }}
  .slide-img-wrap:hover img {{ border-color: var(--accent); }}
  .zoom-hint {{
    position: absolute; right: 8px; bottom: 8px; background: rgba(11, 17, 32, 0.82);
    color: #e2e8f0; font-size: 11px; padding: 3px 8px; border-radius: 6px;
    border: 1px solid rgba(148, 163, 184, 0.35); pointer-events: none;
  }}
  .slide-caption {{ margin: 8px 0 0; font-size: 12px; color: var(--muted); }}
  .mini-pill {{
    font-size: 11px; font-weight: 700; padding: 3px 8px; border-radius: 999px; white-space: nowrap;
  }}
  .pill-green {{ background: #064e3b; color: #6ee7b7; border: 1px solid #10b98155; }}
  .pill-red {{ background: #7f1d1d; color: #fca5a5; border: 1px solid #ef444455; }}
  .pill-amber {{ background: #78350f; color: #fcd34d; border: 1px solid #f59e0b55; }}
  .badge-neutral {{ background: #334155; color: #e2e8f0; }}
  .table-wrap {{ overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; table-layout: auto; }}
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
  .tag-mono {{ font-family: ui-monospace, Menlo, monospace; font-size: 10px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; display: inline-block; max-width: 220px; vertical-align: bottom; }}
  .regg-sub {{ font-size: 11px; color: #93c5fd; }}
  .expl {{ font-size: 11px; color: #cbd5e1; margin-top: 5px; max-width: 260px; word-break: break-word; }}
  .chart-audit-row {{
    background: var(--card); border-radius: 10px; padding: 12px 14px; margin-bottom: 12px;
    border-left: 4px solid var(--green);
  }}
  .chart-audit-row.chart-alert {{ border-left-color: var(--red); }}
  .chart-audit-row.chart-warn {{ border-left-color: var(--amber); }}
  .chart-audit-top {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 6px; flex-wrap: wrap; }}
  .chart-audit-note {{ font-size: 12.5px; color: #e2e8f0; }}
  .chart-audit-bars {{ font-size: 11.5px; color: #cbd5e1; margin-top: 6px; font-family: ui-monospace, Menlo, monospace; }}
  .footer {{ margin-top: 28px; padding-top: 14px; border-top: 1px solid #1e293b; color: var(--muted); font-size: 11.5px; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 10px; }}
  .footer .mono {{ font-family: ui-monospace, Menlo, monospace; color: #7dd3fc; }}
  .lightbox {{
    display: none; position: fixed; inset: 0; z-index: 9999;
    background: rgba(2, 6, 23, 0.92); padding: 28px; align-items: center; justify-content: center; flex-direction: column; gap: 12px;
  }}
  .lightbox.open {{ display: flex; }}
  .lightbox-bar {{ width: 100%; max-width: 1360px; display: flex; justify-content: space-between; align-items: center; color: #f8fafc; font-size: 14px; font-weight: 600; }}
  .lightbox-close {{ background: #1e293b; border: 1px solid #475569; color: #fff; padding: 6px 14px; border-radius: 8px; cursor: pointer; font: inherit; font-weight: 600; }}
  .lightbox-close:hover {{ border-color: var(--accent); }}
  .lightbox img {{ max-width: 96vw; max-height: 84vh; border-radius: 8px; border: 1px solid #475569; background: #fff; object-fit: contain; }}
  @media (max-width: 1040px) {{ .layout {{ grid-template-columns: 1fr; }} .kpi-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
</style>
</head>
<body>
  <nav class="top-nav" id="topNav">
    <div class="nav-links">
      <a href="/">&larr; FilingLens Dashboard</a>
      <a href="/scorecard">8-Filer Benchmark Scorecard</a>
    </div>
    <span class="muted">{html.escape(ent['ticker'])} &middot; Live SEC EDGAR Evidence</span>
  </nav>

  <div class="page">
    <div class="header">
      <div>
        <div class="brand">FilingLens &middot; SEC EDGAR Evidence &amp; Chart Scale Audit</div>
        <h1>{html.escape(ent['entity_name'])} ({html.escape(ent['ticker'])}) &mdash; {html.escape(doc['title'])}</h1>
        <div class="meta-line">
          <span><strong>CIK:</strong> {html.escape(ent['cik'])}</span>
          <span><strong>Sector:</strong> {html.escape(sector_display)}</span>
          <span><strong>Source Filing Deck:</strong> {html.escape(doc['file_name'])}</span>
          <span><strong>Audited:</strong> {generated_at}</span>
        </div>
      </div>
      <div class="header-actions">
        <button class="btn" id="copyBriefBtn" type="button" onclick="copyExecutiveBrief()">Copy Executive Brief</button>
        <button class="btn btn-primary export-csv-btn" type="button" onclick="exportCsv()">Export CSV</button>
      </div>
    </div>

    <div class="findings-box">
      <div class="findings-title">Key Findings &amp; Red Flags</div>
      <ul class="findings-list">{findings_html}</ul>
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
        <div class="kpi-num {'kpi-amber' if summ['charts_audited'] == 0 else ('kpi-green' if summ['chart_honest'] == summ['charts_audited'] else 'kpi-amber')}">
          {'Not checked' if summ['charts_audited'] == 0 else f"{summ['chart_honest']} / {summ['charts_audited']}"}
        </div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Chart Scale Alerts</div>
        <div class="kpi-num {'kpi-amber' if summ['charts_audited'] == 0 else ('kpi-red' if summ['chart_alerts'] else 'kpi-green')}">{'N/A' if summ['charts_audited'] == 0 else summ['chart_alerts']}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Discrepancies</div>
        <div class="kpi-num {'kpi-amber' if (summ.get('total_claims', 0) == 0 and str(ent.get('ticker', '')).upper() != 'STRESS') else ('kpi-red' if summ['discrepancies'] else 'kpi-green')}">{'N/A' if (summ.get('total_claims', 0) == 0 and str(ent.get('ticker', '')).upper() != 'STRESS') else summ['discrepancies']}</div>
      </div>
    </div>

    <div class="layout">
      <div class="panel">
        <div class="panel-head">
          <h2>Slide &amp; Chart Evidence</h2>
          <span class="muted">Click any slide to zoom</span>
        </div>
        {''.join(slide_cards_html)}
      </div>

      <div style="display:flex;flex-direction:column;gap:20px;">
        <div class="panel">
          <div class="panel-head">
            <h2>Claim-by-Claim SEC EDGAR XBRL &amp; Reg G Audit</h2>
          </div>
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
              {''.join(claim_rows_html) if claim_rows_html else ('<tr><td colspan="8" class="muted">No issuer claims in this standalone chart-scale calibration report.</td></tr>' if str(ent.get('ticker', '')).upper() == 'STRESS' else '<tr><td colspan="8" style="color:#991b1b;font-weight:600;background:#fef2f2;padding:14px;">INCOMPLETE / NOT AUDITED — 0 Claims Extracted. No verifiable financial claims could be extracted from this PDF; do not treat 0 discrepancies as clean verification.</td></tr>')}
            </tbody>
          </table></div>
        </div>

        <div class="panel">
          <div class="panel-head">
            <h2>Chart Scale Audit</h2>
          </div>
          {''.join(chart_cards_html) if chart_cards_html else '<p class="muted">No bar charts audited in this deck.</p>'}
        </div>
      </div>
    </div>

    <div class="footer">
      <span>FilingLens &middot; Live SEC EDGAR XBRL Reconciliation + Reg G Bridge Audit + Chart Scale Audit</span>
      <span>Evidence SHA-256: <span class="mono">{html.escape(digest[:24])}&hellip;</span></span>
    </div>
  </div>

  <div class="lightbox" id="lightbox" onclick="if(event.target===this)closeLightbox()">
    <div class="lightbox-bar">
      <span id="lightboxTitle">Slide Preview</span>
      <button class="lightbox-close" type="button" onclick="closeLightbox()">Close (Esc)</button>
    </div>
    <img id="lightboxImg" alt="Full resolution slide" />
  </div>

<script>
if (window.self !== window.top) {{
  var nav = document.getElementById("topNav");
  if (nav) nav.style.display = "none";
}}
function openLightbox(imgEl, title) {{
  if (!imgEl || !imgEl.src) return;
  document.getElementById("lightboxImg").src = imgEl.src;
  document.getElementById("lightboxTitle").textContent = title || imgEl.alt || "Slide Preview";
  document.getElementById("lightbox").classList.add("open");
}}
function closeLightbox() {{
  document.getElementById("lightbox").classList.remove("open");
}}
function copyExecutiveBrief() {{
  var h1 = (document.querySelector("h1") || {{}}).textContent || "FilingLens Audit";
  var items = Array.prototype.slice.call(document.querySelectorAll(".findings-list li")).map(function(li) {{ return "- " + li.textContent.trim(); }});
  var text = [h1.trim()].concat(items).concat(["Report: " + window.location.href]).join(String.fromCharCode(10));
  if (navigator.clipboard && navigator.clipboard.writeText) {{
    navigator.clipboard.writeText(text).then(function() {{
      var b = document.getElementById("copyBriefBtn");
      if (b) {{ var orig = b.textContent; b.textContent = "Copied!"; setTimeout(function() {{ b.textContent = orig; }}, 1800); }}
    }});
  }}
}}
document.addEventListener("keydown", function(ev) {{
  if (ev.key === "Escape") closeLightbox();
}});
var REPORT_CSV = {csv_payload_json};
var REPORT_CSV_NAME = {csv_filename_json};
function exportCsv() {{
  var blob = new Blob([REPORT_CSV], {{ type: "text/csv;charset=utf-8;" }});
  var url = URL.createObjectURL(blob);
  var a = document.createElement("a");
  a.href = url;
  a.download = REPORT_CSV_NAME;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}}
</script>
</body>
</html>
"""
    out_p = Path(output_html_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(html_doc, encoding="utf-8")
    return out_p
