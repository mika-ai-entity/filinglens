"""Deterministic text-layer claim extraction for uploaded investor-deck PDFs (no VLM required).

Extracts quantitative claims from the PDF text layer using layout-preserving pdftotext:
- detects column headers such as "Q3-2026", "Q3 2026", "4Q25", "FY2026"
- maps financial row labels (Total revenues, Net income, Diluted EPS, ...) to XBRL metrics
- detects Non-GAAP / Adjusted labels and table unit scale ("in millions", "$ in billions")
- extracts GAAP-to-Non-GAAP reconciliation bridges (rows between a GAAP anchor row and a
  Non-GAAP total row) for the cross-slide Reg G auditor.

Image-only decks (no text layer) return zero claims; those need Nemotron-3.5-Super-VL extraction.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from filinglens.reg_g_auditor import ReconciliationBridge, SlideClaim

# (regex on normalized row label, metric, basis) — order matters (first match wins)
ROW_RULES: List[Tuple[str, str, str]] = [
    (r"adjusted ebitda margin|ebitda margin", "", ""),
    (r"adjusted ebitda", "adjusted_ebitda", "Non-GAAP"),
    (r"free cash flow", "free_cash_flow", "Non-GAAP"),
    (r"capital expenditures|purchases of property", "capex", "GAAP"),
    (r"net cash provided by operating activities|operating cash flow|cash flows? from operating", "operating_cash_flow", "GAAP"),
    (r"(eps|earnings per share).*diluted|diluted.*(eps|earnings per share)", "eps_diluted", "GAAP"),
    (r"(eps|earnings per share).*basic|basic.*(eps|earnings per share)", "eps_basic", "GAAP"),
    (r"gross margin", "gross_margin_pct", "GAAP"),
    (r"operating margin", "operating_margin_pct", "GAAP"),
    (r"gross profit", "gross_profit", "GAAP"),
    (r"income from operations|operating income", "operating_income", "GAAP"),
    (r"net interest income", "net_interest_income", "GAAP"),
    (r"total revenues?|net revenues?|^revenues?$", "revenue", "GAAP"),
    (r"net income|net earnings", "net_income", "GAAP"),
]

SKIP_LABEL = re.compile(r"growth|yoy|change|% of|ratio|guidance|outlook", re.I)
NUM_RE = re.compile(r"\(?-?\$?\s?\d[\d,]*(?:\.\d+)?\)?%?")
PERIOD_RE = re.compile(
    r"\b(?:(?P<q1>[1-4])Q|(?P<q2>Q)(?P<q3>[1-4]))[\s\-']*(?:FY)?\s?(?P<y1>20\d{2}|\d{2})\b"
    r"|\bFY[\s\-']?(?P<y2>20\d{2}|\d{2})\b",
    re.I,
)


def pdf_pages_text(pdf_path: str | Path) -> List[str]:
    try:
        out = subprocess.run(
            ["pdftotext", "-layout", str(pdf_path), "-"], capture_output=True, text=True, timeout=120
        ).stdout
    except Exception:
        return []
    return out.split("\f")


def _year(y: str) -> int:
    v = int(y)
    return v + 2000 if v < 100 else v


def parse_periods(line: str) -> List[Tuple[int, int, str, int]]:
    """Return [(start_col, end_col, period, fiscal_year)] found in a header line."""
    res = []
    for m in PERIOD_RE.finditer(line):
        if m.group("y1"):
            q = m.group("q1") or m.group("q3")
            res.append((m.start(), m.end(), f"Q{q}", _year(m.group("y1"))))
        elif m.group("y2"):
            res.append((m.start(), m.end(), "FY", _year(m.group("y2"))))
    return res


def _detect_scale(page: str) -> Optional[str]:
    low = page.lower()
    if re.search(r"in millions|millions of usd|\$ millions|\(millions", low):
        return "millions"
    if re.search(r"in billions|billions of usd|\$ billions", low):
        return "billions"
    if re.search(r"in thousands|thousands of usd|\$ thousands", low):
        return "thousands"
    return None


def _classify(label: str) -> Tuple[str, str]:
    lab = label.lower().strip(" :*$()")
    for pat, metric, basis in ROW_RULES:
        if re.search(pat, lab):
            if not metric:
                return "", ""
            if re.search(r"non-gaap|non gaap|adjusted|managed", lab) and basis == "GAAP":
                basis = "Non-GAAP"
            return metric, basis
    return "", ""


def _row_label_and_numbers(line: str) -> Tuple[str, List[Tuple[int, int, str]]]:
    nums = [(m.start(), m.end(), m.group(0)) for m in NUM_RE.finditer(line)]
    if not nums:
        return line.strip(), []
    return line[: nums[0][0]].strip(), nums


def _assign_columns(nums: List[Tuple[int, int, str]], cols: List[Tuple[int, int, str, int]]) -> Dict[int, str]:
    """Assign numeric tokens to header columns by nearest right-edge alignment."""
    out: Dict[int, str] = {}
    for s, e, tok in nums:
        best, bestd = None, 10**9
        for i, (cs, ce, _p, _y) in enumerate(cols):
            d = abs(e - ce)
            if d < bestd:
                best, bestd = i, d
        if best is not None and bestd <= 8 and best not in out:
            out[best] = tok
    return out


def _norm_tok(tok: str, scale: Optional[str], metric: str) -> str:
    """Attach table scale to bare numbers (e.g. '28,046' in a '$ in millions' table -> '$28,046M')."""
    t = tok.strip()
    if metric in {"gross_margin_pct", "operating_margin_pct"}:
        return t if t.endswith("%") else t + "%"
    if metric in {"eps_diluted", "eps_basic"}:
        return t.replace("$", "").strip()
    if re.search(r"[a-zA-Z%]", t):
        return t
    suffix = {"millions": "M", "billions": "B", "thousands": "K"}.get(scale or "", "")
    neg = (t.startswith("(") and t.endswith(")")) or t.startswith("-")
    core = t.strip("()").replace("$", "").replace("-", "").strip()
    if metric == "capex":
        neg = False  # capex shown in parentheses is a cash outflow magnitude
    return f"{'-' if neg else ''}${core}{suffix}"


def extract_claims_from_pdf(pdf_path: str | Path, ticker: str, max_claims: int = 60) -> Dict[str, Any]:
    pages = pdf_pages_text(pdf_path)
    claims: List[SlideClaim] = []
    bridges: List[ReconciliationBridge] = []
    text_chars = sum(len(p.strip()) for p in pages)
    seen = set()

    for pno, page in enumerate(pages, 1):
        lines = page.splitlines()
        scale = _detect_scale(page)
        cols: List[Tuple[int, int, str, int]] = []
        anchor: Optional[Dict[str, Any]] = None
        pending_adjs: List[Dict[str, Any]] = []
        for line in lines:
            hdr = parse_periods(line)
            label_probe, nums_probe = _row_label_and_numbers(line)
            if len(hdr) >= 1 and (not nums_probe or len(hdr) >= 2) and not _classify(label_probe)[0]:
                cols = hdr
                anchor, pending_adjs = None, []
                continue
            if not cols or not line.strip():
                continue
            label, nums = _row_label_and_numbers(line)
            if not label or not nums or len(label) > 110:
                continue
            assigned = _assign_columns(nums, cols)
            if not assigned:
                continue
            metric, basis = _classify(label)
            low = label.lower()

            if metric and basis == "GAAP" and "non-gaap" not in low:
                anchor = {"metric": metric, "label": label, "assigned": assigned}
                pending_adjs = []
            elif not metric and anchor is not None and not SKIP_LABEL.search(low):
                pending_adjs.append({"label": label, "assigned": assigned})
            elif metric and basis == "Non-GAAP" and anchor is not None:
                anchor_metric = anchor["metric"]
                compatible = (
                    metric == anchor_metric
                    or (metric == "adjusted_ebitda" and anchor_metric == "net_income")
                    or (metric == "free_cash_flow" and anchor_metric == "operating_cash_flow")
                )
                if compatible:
                    for ci, (cs, ce, per, fy) in enumerate(cols):
                        if ci in anchor["assigned"] and ci in assigned:
                            adjs = [a for a in pending_adjs if ci in a["assigned"]]
                            if metric == "free_cash_flow":
                                bridges.append(
                                    ReconciliationBridge(
                                        bridge_id=f"{ticker}-P{pno}-BRIDGE-{metric}-{fy}{per}",
                                        appendix_slide_number=pno, ticker=ticker, metric=metric,
                                        fiscal_year=fy, fiscal_period=per,
                                        gaap_raw=_norm_tok(assigned[ci], scale, metric),
                                        non_gaap_raw=_norm_tok(assigned[ci], scale, metric),
                                        adjustments=[],
                                        note="Free cash flow anchored to XBRL-derived OCF - capex.",
                                    )
                                )
                                continue
                            bridges.append(
                                ReconciliationBridge(
                                    bridge_id=f"{ticker}-P{pno}-BRIDGE-{metric}-{fy}{per}",
                                    appendix_slide_number=pno, ticker=ticker, metric=metric,
                                    fiscal_year=fy, fiscal_period=per,
                                    gaap_raw=_norm_tok(anchor["assigned"][ci], scale, anchor_metric),
                                    non_gaap_raw=_norm_tok(assigned[ci], scale, metric),
                                    adjustments=[
                                        {"label": a["label"], "amount_raw": _norm_tok(a["assigned"][ci], scale, metric)}
                                        for a in adjs
                                    ],
                                )
                            )
                if metric != "free_cash_flow":
                    anchor, pending_adjs = None, []

            if not metric:
                continue
            if SKIP_LABEL.search(low):
                continue
            if metric == "net_income" and re.search(r"per share|basic|diluted", low):
                continue
            if re.search(r"\bwas\b|excluding", low):
                continue
            for ci, (cs, ce, per, fy) in enumerate(cols):
                if ci not in assigned:
                    continue
                tok = assigned[ci].strip()
                if tok in {"-", "—", ""}:
                    continue
                if tok.endswith("%") and metric not in {"gross_margin_pct", "operating_margin_pct"}:
                    continue  # YoY / QoQ change columns
                raw = _norm_tok(tok, scale, metric)
                key = (metric, fy, per, basis, raw)
                if key in seen:
                    continue
                seen.add(key)
                claims.append(
                    SlideClaim(
                        claim_id=f"{ticker}-P{pno:02d}-{len(claims)+1:02d}",
                        slide_number=pno,
                        ticker=ticker,
                        metric=metric,
                        fiscal_year=fy,
                        fiscal_period=per,
                        claimed_raw=raw,
                        basis=basis,
                        rounding_display_scale=scale if scale in {"millions", "billions"} else None,
                        source_quote=f"Page {pno}: {label.strip()} [{per} {fy}] = {tok}",
                    )
                )
                if len(claims) >= max_claims:
                    break
    return {
        "claims": claims,
        "bridges": bridges,
        "pages": len(pages),
        "text_chars": text_chars,
        "has_text_layer": text_chars > 200,
    }
