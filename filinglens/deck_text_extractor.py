"""Deterministic text-layer claim extraction & issuer-identity checks for uploaded PDFs (no VLM required).

Extracts quantitative claims from the PDF text layer using layout-preserving pdftotext across three
common real-world issuer document layouts:
1. Consolidated financial tables with period column headers ("Q3-2026", "4Q25", "FY2026").
2. Slide KPI callouts & vertical label/value blocks (e.g., Costco Q1 FY27 Earnings Supplement).
3. Prepared-remarks / prose / single-period earnings releases (e.g., Adobe Q4 FY26 script),
   while filtering out forward guidance/targets and business-segment sub-lines.

Also provides deterministic issuer identity mismatch detection (comparing PDF text/brand cues
against the requested SEC ticker's official entity name).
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
    (r"adjusted free cash flow", "adjusted_free_cash_flow", "Non-GAAP"),
    (r"free cash flow", "free_cash_flow", "Non-GAAP"),
    (r"capital expenditures|purchases of property", "capex", "GAAP"),
    (r"(?:net )?cash provided by operating activities|operating cash flow|cash flows? from operating|cash flow from operations", "operating_cash_flow", "GAAP"),
    (r"(eps|earnings per share).*diluted|diluted.*(eps|earnings per share)", "eps_diluted", "GAAP"),
    (r"(eps|earnings per share).*basic|basic.*(eps|earnings per share)", "eps_basic", "GAAP"),
    (r"gross margin", "gross_margin_pct", "GAAP"),
    (r"operating margin", "operating_margin_pct", "GAAP"),
    (r"gross profit", "gross_profit", "GAAP"),
    (r"income from operations|operating income", "operating_income", "GAAP"),
    (r"net interest income", "net_interest_income", "GAAP"),
    (r"total revenues?|net revenues?|^revenues?$|^net sales$", "revenue", "GAAP"),
    (r"net income|net earnings", "net_income", "GAAP"),
]

SKIP_LABEL = re.compile(r"growth|yoy|change|% of|ratio|guidance|outlook|target|comparable|adjusted comp|digitally", re.I)
NUM_RE = re.compile(r"\(?-?\$?\s?\d[\d,]*(?:\.\d+)?\)?%?")
PERIOD_RE = re.compile(
    r"\b(?:(?P<q1>[1-4])Q|(?P<q2>Q)(?P<q3>[1-4]))[\s\-']*(?:FY)?[\s\-']?(?P<y1>20\d{2}|\d{2})\b"
    r"|\bFY[\s\-']?(?P<y2>20\d{2}|\d{2})\b",
    re.I,
)
ORDINAL_Q_RE = re.compile(
    r"\b(?P<ord>first|second|third|fourth|1st|2nd|3rd|4th)\s+quarter\b(?:\s+(?:and\s+)?(?:fiscal\s+year|fy)?[\s\-']*(?P<y>20\d{2}|\d{2}))?",
    re.I,
)
FISCAL_YEAR_RE = re.compile(r"\bfiscal\s+(?:year\s+)?(?P<y>20\d{2})\b|\bFY[\s\-']?(?P<y2>20\d{2}|\d{2})\b", re.I)
ORDINAL_MAP = {
    "first": "Q1", "1st": "Q1",
    "second": "Q2", "2nd": "Q2",
    "third": "Q3", "3rd": "Q3",
    "fourth": "Q4", "4th": "Q4",
}

# Standalone KPI value token on a slide callout line (e.g. "$74.4B", "$2.51B", "$5.66", "11.23%")
KPI_VAL_RE = re.compile(
    r"(?<!\w)(?P<val>-?\$\s*\d[\d,]*(?:\.\d+)?\s*(?:[BMK]|billion|million|thousand)?|\d{1,3}(?:\.\d+)?%)(?!\w)",
    re.I,
)

# Corporate boilerplate tokens stripped when comparing entity names
_CORP_STOPWORDS = {
    "inc", "incorporated", "corp", "corporation", "co", "company", "group", "holdings", "holding",
    "ltd", "limited", "plc", "llc", "lp", "llp", "nv", "sa", "ag", "se", "new", "the", "of", "and",
    "for", "in", "on", "at", "by", "de", "del", "wholesale", "retail", "financial", "services",
    "service", "technologies", "technology", "systems", "system", "international", "global",
    "enterprises", "enterprise", "industries", "industry", "solutions", "partners", "capital",
    "bank", "bancorp", "banking", "trust", "insurance", "energy", "resources", "communications",
    "communication", "media", "health", "healthcare", "pharmaceuticals", "therapeutics", "biosciences",
    "brands", "products", "foods", "stores", "motors", "automotive", "electronics", "semiconductor",
    "semiconductors", "software", "networks", "digital", "interactive", "entertainment", "labs",
    "laboratories", "properties", "realty", "ventures", "management", "advisors", "associates",
    "american", "united", "national", "first", "general", "standard", "pacific", "atlantic",
}

# Distinctive brand aliases that map unambiguously to a major US public issuer ticker
_BRAND_ALIASES: Dict[str, Tuple[str, str]] = {
    "costco": ("COST", "COSTCO WHOLESALE CORP"),
    "kirkland signature": ("COST", "COSTCO WHOLESALE CORP"),
    "adobe": ("ADBE", "ADOBE INC."),
    "acrobat": ("ADBE", "ADOBE INC."),
    "goldman sachs": ("GS", "GOLDMAN SACHS GROUP INC"),
    "jpmorgan": ("JPM", "JPMORGAN CHASE & CO"),
    "jp morgan": ("JPM", "JPMORGAN CHASE & CO"),
    "nvidia": ("NVDA", "NVIDIA CORP"),
    "alphabet": ("GOOGL", "Alphabet Inc."),
    "google cloud": ("GOOGL", "Alphabet Inc."),
    "meta platforms": ("META", "Meta Platforms, Inc."),
    "apple inc": ("AAPL", "Apple Inc."),
    "microsoft": ("MSFT", "MICROSOFT CORP"),
    "amazon.com": ("AMZN", "AMAZON COM INC"),
    "tesla": ("TSLA", "Tesla, Inc."),
    "netflix": ("NFLX", "NETFLIX INC"),
    "salesforce": ("CRM", "Salesforce, Inc."),
    "walmart": ("WMT", "Walmart Inc."),
    "unitedhealth": ("UNH", "UNITEDHEALTH GROUP INC"),
    "oracle": ("ORCL", "ORACLE CORP"),
    "broadcom": ("AVGO", "Broadcom Inc."),
    "intel corp": ("INTC", "INTEL CORP"),
    "advanced micro devices": ("AMD", "ADVANCED MICRO DEVICES INC"),
    "bank of america": ("BAC", "BANK OF AMERICA CORP"),
    "morgan stanley": ("MS", "MORGAN STANLEY"),
    "citigroup": ("C", "CITIGROUP INC"),
    "wells fargo": ("WFC", "WELLS FARGO & COMPANY"),
    "berkshire hathaway": ("BRK-B", "BERKSHIRE HATHAWAY INC"),
    "palantir": ("PLTR", "Palantir Technologies Inc."),
    "snowflake": ("SNOW", "Snowflake Inc."),
    "crowdstrike": ("CRWD", "CrowdStrike Holdings, Inc."),
    "servicenow": ("NOW", "ServiceNow, Inc."),
    "intuit": ("INTU", "INTUIT INC."),
    "qualcomm": ("QCOM", "QUALCOMM INC"),
    "cisco systems": ("CSCO", "CISCO SYSTEMS, INC."),
    "starbucks": ("SBUX", "STARBUCKS CORP"),
    "nike, inc": ("NKE", "NIKE, Inc."),
    "disney": ("DIS", "Walt Disney Co"),
    "boeing": ("BA", "BOEING CO"),
    "exxon mobil": ("XOM", "EXXON MOBIL CORP"),
    "chevron": ("CVX", "CHEVRON CORP"),
    "pfizer": ("PFE", "PFIZER INC"),
    "eli lilly": ("LLY", "ELI LILLY & Co"),
    "johnson & johnson": ("JNJ", "JOHNSON & JOHNSON"),
}

_EXCHANGE_TICKER_RE = re.compile(r"\b(?:NYSE|NASDAQ|Nasdaq|AMEX)\s*:\s*([A-Z]{1,5}(?:\.[A-Z])?)\b")


def pdf_pages_text(pdf_path: str | Path) -> List[str]:
    try:
        out = subprocess.run(
            ["pdftotext", "-layout", str(pdf_path), "-"], capture_output=True, text=True, timeout=120
        ).stdout
    except Exception:
        return []
    pages = out.split("\f")
    if len(pages) > 1 and not pages[-1].strip():
        pages = pages[:-1]
    return pages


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


def _detect_document_period(pages: List[str]) -> Tuple[Optional[str], Optional[int]]:
    """Infer the document's primary (period, fiscal_year) from cover / opening pages."""
    head = "\n".join(pages[:3])
    hdr = parse_periods(head)
    q_hits = [(p, y) for _, _, p, y in hdr if p.startswith("Q")]
    fy_hits = [(p, y) for _, _, p, y in hdr if p == "FY"]
    if q_hits:
        return q_hits[0]

    fy_val: Optional[int] = None
    m_fy = FISCAL_YEAR_RE.search(head)
    if m_fy:
        fy_val = _year(m_fy.group("y") or m_fy.group("y2"))
    elif fy_hits:
        fy_val = fy_hits[0][1]

    m_ord = ORDINAL_Q_RE.search(head)
    if m_ord:
        q = ORDINAL_MAP[m_ord.group("ord").lower()]
        y = _year(m_ord.group("y")) if m_ord.group("y") else fy_val
        if y:
            return q, y

    if fy_hits:
        return fy_hits[0]
    if fy_val:
        return "FY", fy_val
    return None, None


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
    lab = label.lower().strip(" :*$()•●-")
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
    t = re.sub(r"\s+billion\b", "B", t, flags=re.I)
    t = re.sub(r"\s+million\b", "M", t, flags=re.I)
    t = re.sub(r"\s+thousand\b", "K", t, flags=re.I)
    t = re.sub(r"\$\s+", "$", t)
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
        neg = False
    sign = "-" if neg else ""
    return sign + "$" + core + suffix


def _entity_core_tokens(entity_name: str) -> List[str]:
    clean = re.sub(r"/[A-Z]+$", "", entity_name or "").strip()
    toks = re.findall(r"[a-z0-9]+", clean.lower())
    return [t for t in toks if len(t) >= 3 and t not in _CORP_STOPWORDS]


def detect_pdf_issuer_cues(
    pdf_path: str | Path,
    pages: Optional[List[str]] = None,
    ticker_map: Optional[Dict[str, Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Detect issuer name / brand / exchange-ticker cues from pages 1-2 (and full deck fallback)."""
    pages = pages if pages is not None else pdf_pages_text(pdf_path)
    front_text = "\n".join(pages[:2])
    full_text = "\n".join(pages)
    front_low = front_text.lower()
    full_low = full_text.lower()

    m_ex = _EXCHANGE_TICKER_RE.search(front_text)
    if m_ex:
        tk = m_ex.group(1).upper()
        if ticker_map and tk in ticker_map:
            return {
                "detected_ticker": tk,
                "detected_entity": ticker_map[tk]["title"],
                "evidence": f"Explicit exchange ticker '{m_ex.group(0)}' on pages 1–2",
                "confidence": "high",
            }

    hits_front: List[Tuple[int, str, str, str]] = []
    hits_full: List[Tuple[int, str, str, str]] = []
    for alias, (tk, ent) in _BRAND_ALIASES.items():
        pat = r"\b" + re.escape(alias) + r"\b"
        cf = len(re.findall(pat, front_low))
        if cf > 0:
            hits_front.append((cf, alias, tk, ent))
        ca = len(re.findall(pat, full_low))
        if ca > 0:
            pnum = next((i + 1 for i, pg in enumerate(pages) if re.search(pat, pg.lower())), 1)
            hits_full.append((ca, f"{alias} (page {pnum})", tk, ent))

    if hits_front:
        hits_front.sort(key=lambda x: (-x[0], -len(x[1])))
        cnt, alias, tk, ent = hits_front[0]
        return {
            "detected_ticker": tk,
            "detected_entity": ent,
            "evidence": f"Matched '{alias}' ({cnt}x) on pages 1–2",
            "confidence": "high",
        }
    if hits_full:
        hits_full.sort(key=lambda x: (-x[0], -len(x[1])))
        cnt, alias_pg, tk, ent = hits_full[0]
        return {
            "detected_ticker": tk,
            "detected_entity": ent,
            "evidence": f"Matched '{alias_pg}' ({cnt}x) in PDF text",
            "confidence": "medium" if cnt == 1 else "high",
        }

    if ticker_map and front_low.strip():
        for tk, info in ticker_map.items():
            core = _entity_core_tokens(info.get("title", ""))
            if not core:
                continue
            primary = core[0]
            if len(primary) >= 6 and re.search(r"\b" + re.escape(primary) + r"\b", front_low):
                return {
                    "detected_ticker": tk,
                    "detected_entity": info["title"],
                    "evidence": f"Matched entity token '{primary}' on pages 1–2",
                    "confidence": "medium",
                }

    return {"detected_ticker": None, "detected_entity": None, "evidence": None, "confidence": "none"}


def check_issuer_mismatch(
    pdf_path: str | Path,
    requested_ticker: str,
    requested_entity: str,
    ticker_map: Optional[Dict[str, Dict[str, str]]] = None,
    pages: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Return a structured mismatch dict if the PDF clearly belongs to a different public issuer, else None."""
    pages = pages if pages is not None else pdf_pages_text(pdf_path)
    full_text = "\n".join(pages)
    if len(full_text.strip()) < 40:
        return None

    full_low = full_text.lower()
    req_t = requested_ticker.upper().strip()
    core_tokens = _entity_core_tokens(requested_entity)

    if core_tokens and any(re.search(r"\b" + re.escape(tok) + r"\b", full_low) for tok in core_tokens):
        return None
    for m in _EXCHANGE_TICKER_RE.finditer(full_text):
        if m.group(1).upper() == req_t:
            return None

    cues = detect_pdf_issuer_cues(pdf_path, pages=pages, ticker_map=ticker_map)
    det_t = cues.get("detected_ticker")
    if det_t and det_t.upper() != req_t:
        det_core = set(_entity_core_tokens(cues.get("detected_entity") or ""))
        if det_core and det_core.intersection(core_tokens):
            return None
        return {
            "error": "ISSUER_MISMATCH_DETECTED",
            "detail": (
                f"This appears to be {cues['detected_entity']} ({det_t}), not {requested_entity} ({req_t}). "
                f"Switch ticker to {det_t}, or choose another file. (Evidence: {cues['evidence']}.)"
            ),
            "requested_ticker": req_t,
            "requested_entity": requested_entity,
            "detected_ticker": det_t,
            "detected_entity": cues["detected_entity"],
            "evidence": cues["evidence"],
            "confidence": cues["confidence"],
        }
    return None


def _extract_slide_kpi_callouts(
    pages: List[str],
    ticker: str,
    doc_period: Optional[str],
    doc_fy: Optional[int],
    seen: set,
    claims: List[SlideClaim],
    max_claims: int,
) -> int:
    """Extract vertical/callout KPI blocks from earnings supplement slides (e.g., Costco Q1 FY27)."""
    if not doc_period or not doc_fy:
        return 0
    candidates = 0

    for pno, page in enumerate(pages, 1):
        lines = page.splitlines()
        if not lines:
            continue
        page_low = page.lower()
        if "forward-looking statements" in page_low and "private securities litigation" in page_low:
            continue
        if "lowering everyday" in page_low or "new member values" in page_low:
            continue

        p_per, p_fy = doc_period, doc_fy
        first_line = next((ln for ln in lines[:4] if ln.strip()), "")
        m_pq = re.search(r"\bQ([1-4])\b", first_line)
        if m_pq:
            p_per = f"Q{m_pq.group(1)}"

        for li, line in enumerate(lines):
            if not line.strip():
                continue
            chunks = [(m.start(), m.end(), m.group(0).strip()) for m in re.finditer(r"\S+(?: \S+)*", line)]
            for cs, ce, chunk in chunks:
                if len(chunk) > 45:
                    continue
                low = chunk.lower()
                if SKIP_LABEL.search(low):
                    continue
                metric, basis = _classify(chunk)
                if not metric:
                    continue
                if "|" in chunk or "highlights" in low or "&" in chunk:
                    continue
                if re.search(r"\d|\b(?:was|were|is|are|achieved|grew|exceeded)\b", low) or chunk.endswith("."):
                    continue
                candidates += 1
                center = (cs + ce) / 2.0

                best_val: Optional[Tuple[float, str]] = None
                for offset in (1, 2, -1, -2, 3, -3):
                    ni = li + offset
                    if ni < 0 or ni >= len(lines):
                        continue
                    nline = lines[ni]
                    if not nline.strip():
                        continue
                    for vm in KPI_VAL_RE.finditer(nline):
                        vtok = vm.group("val").strip()
                        if vtok.endswith("%") and metric not in {"gross_margin_pct", "operating_margin_pct"}:
                            continue
                        if not vtok.endswith("%") and metric in {"gross_margin_pct", "operating_margin_pct"}:
                            continue
                        prefix_ctx = nline[max(0, vm.start() - 2): vm.start()]
                        if "+" in prefix_ctx:
                            continue
                        vcenter = (vm.start() + vm.end()) / 2.0
                        horiz_dist = abs(vcenter - center)
                        if horiz_dist <= 22:
                            score = horiz_dist + abs(offset) * 3.0
                            if best_val is None or score < best_val[0]:
                                best_val = (score, vtok)
                if best_val is None:
                    continue
                vtok = best_val[1]
                raw = _norm_tok(vtok, None, metric)
                key = (metric, p_fy, p_per, basis, raw)
                if key in seen:
                    continue
                seen.add(key)
                claims.append(
                    SlideClaim(
                        claim_id=f"{ticker}-P{pno:02d}-{len(claims)+1:02d}",
                        slide_number=pno,
                        ticker=ticker,
                        metric=metric,
                        fiscal_year=p_fy,
                        fiscal_period=p_per,
                        claimed_raw=raw,
                        basis=basis,
                        rounding_display_scale="billions" if raw.endswith("B") else ("millions" if raw.endswith("M") else None),
                        source_quote=f"Page {pno} KPI callout: {chunk} [{p_per} FY{str(p_fy)[-2:]}] = {vtok}",
                    )
                )
                if len(claims) >= max_claims:
                    return candidates
    return candidates


_GUIDANCE_SECTION_RE = re.compile(
    r"\b(?:turn to our financial targets|financial targets for|guidance for|outlook for|our q[1-4] targets|fy\d{2}\s+targets)\b",
    re.I,
)
_FORWARD_SENTENCE_RE = re.compile(
    r"\b(?:expect|expects|expected|target|targets|targeting|guidance|outlook|assume|assumes|estimate|estimates|project|projected|forecast)\b"
    r"|\$\s*\d[\d,.]*\s+to\s+\$?\s*\d[\d,.]*",
    re.I,
)
_SEGMENT_REVENUE_RE = re.compile(
    r"\b(?:subscription|segment|ai-first|creativity|productivity|cxo|creative|digital media|digital experience|"
    r"cloud|aws|azure|advertising|search|youtube|services|products|automotive|energy|north america|international|"
    r"book of business|arr|rpo|crpo|ending arr)\b",
    re.I,
)

_PROSE_RULES: List[Tuple[re.Pattern, str, Optional[str]]] = [
    (
        re.compile(
            r"\b(?:achieved|reported|delivered|posted|generated|total|consolidated)?\s*"
            r"(?:company\s+)?(?:net\s+sales|net\s+revenues?|total\s+revenues?|revenues?)\s+"
            r"(?:of|was|were|reached|totaled)\s+(?P<val>\$\s*\d[\d,]*(?:\.\d+)?\s*(?:billion|million|B|M))\b",
            re.I,
        ),
        "revenue",
        "GAAP",
    ),
    (
        re.compile(
            r"\b(?P<basis>non[-\s]?gaap|adjusted|gaap)?\s*(?:diluted\s+)?(?:eps|earnings\s+per\s+share)\s+"
            r"(?:of|was|were)\s+(?P<val>\$\s*\d[\d,]*(?:\.\d+)?)\b",
            re.I,
        ),
        "eps_diluted",
        None,
    ),
    (
        re.compile(
            r"\b(?P<basis>non[-\s]?gaap|adjusted|gaap)?\s*operating\s+margin\s+(?:of|was|were)\s+(?P<val>\d{1,3}(?:\.\d+)?%)",
            re.I,
        ),
        "operating_margin_pct",
        None,
    ),
    (
        re.compile(
            r"\b(?P<basis>non[-\s]?gaap|adjusted|gaap)?\s*gross\s+margin\s+(?:of|was|were)\s+(?P<val>\d{1,3}(?:\.\d+)?%)",
            re.I,
        ),
        "gross_margin_pct",
        None,
    ),
    (
        re.compile(
            r"\b(?P<basis>non[-\s]?gaap|adjusted|gaap)?\s*(?:operating\s+income|income\s+from\s+operations)\s+"
            r"(?:of|was|were)\s+(?P<val>\$\s*\d[\d,]*(?:\.\d+)?\s*(?:billion|million|B|M))\b",
            re.I,
        ),
        "operating_income",
        None,
    ),
    (
        re.compile(
            r"\b(?P<basis>non[-\s]?gaap|adjusted|gaap)?\s*(?:net\s+income|net\s+earnings)\s+"
            r"(?:of|was|were)\s+(?P<val>\$\s*\d[\d,]*(?:\.\d+)?\s*(?:billion|million|B|M))\b",
            re.I,
        ),
        "net_income",
        None,
    ),
    (
        re.compile(
            r"\b(?:operating\s+cash\s+flow|cash\s+flows?\s+from\s+operations|cash\s+flows?\s+from\s+operating\s+activities)\s+"
            r"(?:of|was|were)\s+(?P<val>\$\s*\d[\d,]*(?:\.\d+)?\s*(?:billion|million|B|M))\b",
            re.I,
        ),
        "operating_cash_flow",
        "GAAP",
    ),
    (
        re.compile(
            r"\bgenerated\s+(?P<val>\$\s*\d[\d,]*(?:\.\d+)?\s*(?:billion|million|B|M))\s+(?:of|in)\s+"
            r"(?:operating\s+cash\s+flow|cash\s+flows?\s+from\s+operations)\b",
            re.I,
        ),
        "operating_cash_flow",
        "GAAP",
    ),
    (
        re.compile(
            r"\bfree\s+cash\s+flow\s+(?:of|was|were)\s+(?P<val>\$\s*\d[\d,]*(?:\.\d+)?\s*(?:billion|million|B|M))\b",
            re.I,
        ),
        "free_cash_flow",
        "Non-GAAP",
    ),
]


def _extract_prose_claims(
    pages: List[str],
    ticker: str,
    doc_period: Optional[str],
    doc_fy: Optional[int],
    seen: set,
    claims: List[SlideClaim],
    max_claims: int,
) -> int:
    """Extract historical financial claims from narrative / prepared-remarks PDFs (skipping guidance)."""
    if not doc_fy:
        return 0
    candidates = 0
    in_guidance = False
    active_per: Optional[str] = doc_period
    active_fy: int = doc_fy

    for pno, page in enumerate(pages, 1):
        page_basis = _detect_page_basis(page)
        text = re.sub(r"[ \t]+", " ", page)
        text = re.sub(r"(?<!\n)\n(?!\n)", " ", text)
        sentences = re.split(r"(?<=[.!?])\s+|\n{2,}", text)

        for sent in sentences:
            s = sent.strip()
            if len(s) < 12:
                continue
            if _GUIDANCE_SECTION_RE.search(s):
                in_guidance = True
                continue
            m_hist = re.search(r"\bIn\s+(?:FY[\s\-']?(?P<fy>\d{2,4})|Q(?P<q>[1-4]))\s*,", s, re.I)
            if m_hist:
                if m_hist.group("fy"):
                    y = _year(m_hist.group("fy"))
                    if y <= doc_fy:
                        in_guidance = False
                        active_per, active_fy = "FY", y
                elif m_hist.group("q"):
                    in_guidance = False
                    active_per, active_fy = f"Q{m_hist.group('q')}", doc_fy

            sent_per, sent_fy = active_per, active_fy
            m_q_fy = PERIOD_RE.search(s)
            if m_q_fy:
                if m_q_fy.group("y1"):
                    q = m_q_fy.group("q1") or m_q_fy.group("q3")
                    sent_per, sent_fy = f"Q{q}", _year(m_q_fy.group("y1"))
                elif m_q_fy.group("y2"):
                    sent_per, sent_fy = "FY", _year(m_q_fy.group("y2"))
                if sent_fy <= doc_fy:
                    active_per, active_fy = sent_per, sent_fy
            else:
                m_q_only = re.search(r"\bQ([1-4])\b", s)
                if m_q_only:
                    sent_per, sent_fy = f"Q{m_q_only.group(1)}", doc_fy
                    active_per, active_fy = sent_per, sent_fy

            if sent_fy > doc_fy:
                continue
            if in_guidance and not m_hist:
                continue
            if _FORWARD_SENTENCE_RE.search(s):
                cut = re.split(r"\band\s+we\s+expect\b|\bwe\s+expect\b", s, maxsplit=1, flags=re.I)[0]
                if cut == s or _FORWARD_SENTENCE_RE.search(cut):
                    continue
                s = cut

            for pat, metric, default_basis in _PROSE_RULES:
                for m in pat.finditer(s):
                    if metric == "revenue":
                        prefix = s[max(0, m.start() - 55): m.start()]
                        if _SEGMENT_REVENUE_RE.search(prefix):
                            continue
                    candidates += 1
                    val_tok = m.group("val").strip()
                    explicit_b = m.group("basis") if "basis" in m.groupdict() else None
                    basis = _infer_local_basis(s, m.start(), m.end(), explicit_b, default_basis, page_basis)
                    raw = _norm_tok(val_tok, None, metric)
                    per = sent_per or doc_period or "FY"
                    key = (metric, sent_fy, per, basis, raw)
                    if key in seen:
                        continue
                    seen.add(key)
                    quote = s if len(s) <= 180 else s[:177] + "..."
                    claims.append(
                        SlideClaim(
                            claim_id=f"{ticker}-P{pno:02d}-{len(claims)+1:02d}",
                            slide_number=pno,
                            ticker=ticker,
                            metric=metric,
                            fiscal_year=sent_fy,
                            fiscal_period=per,
                            claimed_raw=raw,
                            basis=basis,
                            rounding_display_scale="billions" if raw.endswith("B") else ("millions" if raw.endswith("M") else None),
                            source_quote=f"Page {pno}: {quote}",
                        )
                    )
                    if len(claims) >= max_claims:
                        return candidates
    return candidates



_RECON_HEADING_RE = re.compile(
    r"reconciliation\s+of\s+(?:non[-\s]?gaap|gaap)|gaap\s+to\s+non[-\s]?gaap\s+reconciliation",
    re.I,
)
_PAGE_NON_GAAP_HEADING_RE = re.compile(
    r"^\s*(?:selected\s+|summary\s+)?non[-\s]?gaap\b",
    re.I,
)
_PAGE_GAAP_HEADING_RE = re.compile(
    r"^\s*(?:selected\s+|summary\s+)?gaap\b",
    re.I,
)


def _detect_page_basis(page: str) -> Optional[str]:
    """Detect if a slide's top heading explicitly declares the entire table/page as Non-GAAP or GAAP."""
    top_lines = [ln.strip() for ln in page.splitlines() if ln.strip()][:5]
    top_text = " ".join(top_lines)
    if _RECON_HEADING_RE.search(top_text):
        return None
    for ln in top_lines[:3]:
        if _PAGE_NON_GAAP_HEADING_RE.search(ln):
            return "Non-GAAP"
        if _PAGE_GAAP_HEADING_RE.search(ln):
            return "GAAP"
    # Also catch headings like "Q3 FY27 Non-GAAP Financial Measures" (without "GAAP to Non-GAAP")
    for ln in top_lines[:2]:
        low = ln.lower()
        if "non-gaap" in low or "non gaap" in low:
            if not re.search(r"\bgaap\b", re.sub(r"non[-\s]?gaap", "", low)):
                return "Non-GAAP"
    return None


def _infer_local_basis(text: str, match_start: int, match_end: int, explicit_group: Optional[str], default_basis: Optional[str], page_basis: Optional[str]) -> str:
    """Determine GAAP vs Non-GAAP basis from explicit capture, tight local context, or page heading."""
    if explicit_group:
        b = explicit_group.lower()
        return "Non-GAAP" if ("non" in b or "adjust" in b) else "GAAP"
    # Inspect narrow window immediately before and after match
    pre = text[max(0, match_start - 70):match_start].lower()
    post = text[match_end:min(len(text), match_end + 40)].lower()
    # Check closest explicit basis mention in pre
    last_ng = max(pre.rfind("non-gaap"), pre.rfind("non gaap"), pre.rfind("adjusted"))
    # Find standalone "gaap" not preceded by "non-" or "non "
    last_g = -1
    for gm in re.finditer(r"(?<!non[-\s])\bgaap\b", pre):
        last_g = gm.start()
    if last_ng > last_g and last_ng >= 0:
        return "Non-GAAP"
    if last_g > last_ng and last_g >= 0:
        return "GAAP"
    # Check post for parenthetical "(non-GAAP)" or "on a non-GAAP basis"
    if re.search(r"non[-\s]?gaap|\badjusted\b", post):
        if not re.search(r"(?<!non[-\s])\bgaap\b", post):
            return "Non-GAAP"
    if page_basis:
        return page_basis
    return default_basis or "GAAP"


def _extract_horizontal_reconciliation_bridges(
    pages: List[str],
    ticker: str,
) -> List[ReconciliationBridge]:
    """Extract GAAP <-> Non-GAAP bridges from horizontal reconciliation tables (e.g. NVDA p13/14, p16).

    Handles tables with a single fiscal period on the page (e.g. 'Q3 FY2027') and columns ordered
    'Non-GAAP | Adj 1 | Adj 2 | ... | GAAP' or 'GAAP | Adj 1 | ... | Non-GAAP'.
    """
    bridges: List[ReconciliationBridge] = []
    seen_b: set = set()
    for pno, page in enumerate(pages, 1):
        if not _RECON_HEADING_RE.search(page):
            continue
        lines = page.splitlines()
        # Find header line containing both Non-GAAP and GAAP columns
        ng_pos: Optional[int] = None
        gaap_pos: Optional[int] = None
        hdr_idx = -1
        page_per: Optional[str] = None
        page_fy: Optional[int] = None

        for idx, ln in enumerate(lines):
            # Look for single-period marker like Q3 FY2027 or Q3FY2026
            m_p = re.search(r"\bQ([1-4])\s*FY\s*(20\d{2}|\d{2})\b", ln, re.I)
            if m_p and not page_per:
                page_per = f"Q{m_p.group(1)}"
                page_fy = _year(m_p.group(2))
            m_ng = re.search(r"\bNon[-\s]?GAAP\b", ln, re.I)
            # Standalone GAAP (not Non-GAAP)
            m_g = None
            for gm in re.finditer(r"(?<!Non[-\s])(?<!non[-\s])\bGAAP\b", ln):
                m_g = gm
            if m_ng and m_g and abs(m_ng.start() - m_g.start()) >= 15:
                ng_pos = m_ng.start()
                gaap_pos = m_g.start()
                hdr_idx = idx
                break

        if hdr_idx < 0 or ng_pos is None or gaap_pos is None or not page_per or not page_fy:
            continue

        page_scale = _detect_scale(page)
        ng_first = ng_pos < gaap_pos

        for ln in lines[hdr_idx + 1:]:
            if not ln.strip():
                continue
            label, nums = _row_label_and_numbers(ln)
            if not label or len(nums) < 2:
                continue
            metric, _ = _classify(label)
            if not metric or metric in {"revenue", "capex"}:
                continue
            # Detect row-level scale override like "($ in million)"
            row_scale = page_scale
            if re.search(r"in\s+million|millions", label, re.I):
                row_scale = "millions"
            elif re.search(r"in\s+billion|billions", label, re.I):
                row_scale = "billions"
            if metric in {"gross_margin_pct", "operating_margin_pct", "eps_diluted", "eps_basic"}:
                row_scale = None

            # First and last numeric tokens correspond to Non-GAAP and GAAP endpoints
            first_tok = nums[0][2]
            last_tok = nums[-1][2]
            mid_toks = [n[2] for n in nums[1:-1]]
            if ng_first:
                ng_tok, g_tok = first_tok, last_tok
            else:
                g_tok, ng_tok = first_tok, last_tok

            g_raw = _norm_tok(g_tok, row_scale, metric)
            ng_raw = _norm_tok(ng_tok, row_scale, metric)

            # Build adjustments so that GAAP + sum(adjustments) == Non-GAAP
            adjs: List[Dict[str, str]] = []
            for j, mt in enumerate(mid_toks, 1):
                amt = _norm_tok(mt, row_scale, metric)
                if ng_first:
                    # Table direction is Non-GAAP + mid = GAAP => GAAP + (-mid) = Non-GAAP
                    s_amt = amt.strip()
                    if s_amt.startswith("-"):
                        amt = s_amt[1:]
                    elif "(" in s_amt and ")" in s_amt:
                        amt = s_amt.replace("(", "").replace(")", "")
                    elif s_amt and s_amt not in {"0", "0%", "$0", "$0M", "$0B"}:
                        amt = "-" + s_amt
                adjs.append({"label": f"Reconciling adjustment {j}", "amount_raw": amt})

            bkey = (metric, page_fy, page_per, ng_raw)
            if bkey in seen_b:
                continue
            seen_b.add(bkey)
            bridges.append(
                ReconciliationBridge(
                    bridge_id=f"{ticker}-P{pno:02d}-BRIDGE-{metric}-{page_fy}{page_per}",
                    appendix_slide_number=pno,
                    ticker=ticker,
                    metric=metric,
                    fiscal_year=page_fy,
                    fiscal_period=page_per,
                    gaap_raw=g_raw,
                    non_gaap_raw=ng_raw,
                    adjustments=adjs,
                    note=f"Horizontal Non-GAAP to GAAP reconciliation table on Page {pno}.",
                )
            )
    return bridges


def extract_claims_from_pdf(pdf_path: str | Path, ticker: str, max_claims: int = 60) -> Dict[str, Any]:
    pages = pdf_pages_text(pdf_path)
    claims: List[SlideClaim] = []
    bridges: List[ReconciliationBridge] = []
    text_chars = sum(len(p.strip()) for p in pages)
    pages_with_text = sum(1 for p in pages if len(p.strip()) >= 20)
    candidate_metrics_found = 0
    seen = set()

    # Pass 1: Consolidated tables with period column headers
    for pno, page in enumerate(pages, 1):
        lines = page.splitlines()
        scale = _detect_scale(page)
        page_basis = _detect_page_basis(page)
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
            label = re.sub(r"[\s\-—–]+$", "", label)
            if not label or not nums or len(label) > 110:
                continue
            assigned = _assign_columns(nums, cols)
            if not assigned:
                continue
            metric, basis = _classify(label)
            low = label.lower()
            # Propagate explicit page-level Non-GAAP heading (e.g. NVDA p10 "Non-GAAP P&L Financial Measures")
            if metric and page_basis == "Non-GAAP" and metric != "revenue":
                if not re.search(r"(?<!non[-\s])\bgaap\b", low):
                    basis = "Non-GAAP"

            if metric == "capex" and anchor is not None and anchor["metric"] == "operating_cash_flow":
                # Inside an OCF -> FCF reconciliation table: CapEx is an adjustment row, do NOT overwrite OCF anchor!
                pending_adjs.append({"label": label, "assigned": assigned})
            elif metric and basis == "GAAP" and "non-gaap" not in low:
                anchor = {"metric": metric, "label": label, "assigned": assigned}
                pending_adjs = []
            elif not metric and anchor is not None and not SKIP_LABEL.search(low):
                pending_adjs.append({"label": label, "assigned": assigned})
            elif metric and basis == "Non-GAAP" and anchor is not None:
                anchor_metric = anchor["metric"]
                compatible = (
                    metric == anchor_metric
                    or (metric == "adjusted_ebitda" and anchor_metric == "net_income")
                    or (metric in {"free_cash_flow", "adjusted_free_cash_flow"} and anchor_metric == "operating_cash_flow")
                )
                if compatible:
                    for ci, (cs, ce, per, fy) in enumerate(cols):
                        if ci in anchor["assigned"] and ci in assigned:
                            adjs = [a for a in pending_adjs if ci in a["assigned"]]
                            bridges.append(
                                ReconciliationBridge(
                                    bridge_id=f"{ticker}-P{pno:02d}-BRIDGE-{metric}-{fy}{per}",
                                    appendix_slide_number=pno, ticker=ticker, metric=metric,
                                    fiscal_year=fy, fiscal_period=per,
                                    gaap_raw=_norm_tok(anchor["assigned"][ci], scale, anchor_metric),
                                    non_gaap_raw=_norm_tok(assigned[ci], scale, metric),
                                    adjustments=[
                                        {"label": a["label"], "amount_raw": _norm_tok(a["assigned"][ci], scale, metric)}
                                        for a in adjs
                                    ],
                                    note=f"Reconciliation table on Page {pno} starting from {anchor['label'].strip()}.",
                                )
                            )
                if metric not in {"free_cash_flow", "adjusted_free_cash_flow"}:
                    anchor, pending_adjs = None, []

            if not metric:
                continue
            if SKIP_LABEL.search(low):
                continue
            if metric == "net_income" and re.search(r"per share|basic|diluted", low):
                continue
            if re.search(r"\bwas\b|excluding", low):
                continue
            candidate_metrics_found += 1
            for ci, (cs, ce, per, fy) in enumerate(cols):
                if ci not in assigned:
                    continue
                tok = assigned[ci].strip()
                if tok in {"-", "—", ""}:
                    continue
                if tok.endswith("%") and metric not in {"gross_margin_pct", "operating_margin_pct"}:
                    continue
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

    # Pass 2 & 3: Slide KPI callouts & prepared-remarks prose (runs when table pass found < 4 claims)
    doc_period, doc_fy = _detect_document_period(pages)
    if len(claims) < max_claims and len(claims) < 4:
        candidate_metrics_found += _extract_slide_kpi_callouts(
            pages, ticker, doc_period, doc_fy, seen, claims, max_claims
        )
    if len(claims) < max_claims and len(claims) < 4:
        candidate_metrics_found += _extract_prose_claims(
            pages, ticker, doc_period, doc_fy, seen, claims, max_claims
        )

    # Extract horizontal Non-GAAP <-> GAAP reconciliation bridges (e.g., NVDA p13-14)
    horiz_bridges = _extract_horizontal_reconciliation_bridges(pages, ticker)
    if horiz_bridges:
        existing_bkeys = {(b.metric, b.fiscal_year, b.fiscal_period, b.non_gaap_raw) for b in bridges}
        for hb in horiz_bridges:
            bk = (hb.metric, hb.fiscal_year, hb.fiscal_period, hb.non_gaap_raw)
            if bk not in existing_bkeys:
                bridges.append(hb)
                existing_bkeys.add(bk)

    pages_with_claims = sorted({c.slide_number for c in claims})
    return {
        "claims": claims,
        "bridges": bridges,
        "pages": len(pages),
        "pages_total": len(pages),
        "pages_with_text": pages_with_text,
        "pages_with_claims": pages_with_claims,
        "pages_with_claims_count": len(pages_with_claims),
        "pages_unexamined_count": max(0, len(pages) - len(pages_with_claims)),
        "candidate_metrics_found": candidate_metrics_found,
        "doc_period": doc_period,
        "doc_fy": doc_fy,
        "text_chars": text_chars,
        "has_text_layer": pages_with_text > 0,
    }
