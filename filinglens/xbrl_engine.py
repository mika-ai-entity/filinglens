"""Multi-Filer, Annual+Quarterly+Restatement+Sector-Aware SEC EDGAR XBRL Engine.

Design requirements:
- SEC API hygiene: Accept-Encoding: gzip, compliant User-Agent, 10 req/s token-bucket rate limiter,
  exponential backoff, and local disk caching.
- Dynamic ticker-to-CIK resolution via SEC company_tickers.json (zero hardcoded CIKs).
- Restatement-safe period resolution using (start, end) + duration-day windows + latest filed date
  (never filtering solely by filing-year fy), supporting 52/53-week fiscal calendars.
- Automatic standalone Q4 derivation (FY - 9M_YTD) with dual provenance when Q4 standalone is absent.
- Unit & scale normalization (USD, thousands, millions, billions, USD/shares, pct).
- Derived ratio integrity asserting identical (accn, start, end) between numerator and denominator.
- Multi-sector support including banks (e.g., JPM), returning NOT_APPLICABLE_FOR_SECTOR for
  non-applicable corporate metrics like gross_margin_pct.
"""

from __future__ import annotations

import os
import gzip
import json
import re
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import requests

from filinglens.paths import default_cache_dir

SEC_USER_AGENT = os.environ.get(
    "SEC_USER_AGENT", "FilingLens research@filinglens.org"
)
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik10}.json"

# Standard corporate + banking XBRL tag fallback chains
METRIC_TAG_CHAINS: Dict[str, List[str]] = {
    "revenue": [
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "RevenuesNetOfInterestExpense",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "SalesRevenueServicesNet",
        "RegulatedAndUnregulatedOperatingRevenue",
    ],
    "net_interest_income": [
        "InterestIncomeExpenseNet",
    ],
    "noninterest_income": [
        "NoninterestIncome",
    ],
    "gross_profit": [
        "GrossProfit",
    ],
    "cost_of_revenue": [
        "CostOfGoodsAndServicesSold",
        "CostOfRevenue",
        "CostOfGoodsSold",
        "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
        "CostOfSales",
    ],
    "operating_income": [
        "OperatingIncomeLoss",
    ],
    "pretax_income": [
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic",
    ],
    "net_income": [
        "NetIncomeLoss",
        "ProfitLoss",
        "NetIncomeLossAvailableToCommonStockholdersBasic",
    ],
    "eps_diluted": [
        "EarningsPerShareDiluted",
        "IncomeLossFromContinuingOperationsPerDilutedShare",
    ],
    "eps_basic": [
        "EarningsPerShareBasic",
        "IncomeLossFromContinuingOperationsPerBasicShare",
    ],
    "assets": [
        "Assets",
    ],
    "stockholders_equity": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ],
    "cash_and_equivalents": [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    ],
    "share_repurchases": [
        "PaymentsForRepurchaseOfCommonStock",
    ],
    "dividends_paid": [
        "PaymentsOfDividends",
        "PaymentsOfDividendsCommonStock",
    ],
    "operating_cash_flow": [
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ],
    "capex": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
        "PaymentsForCapitalImprovements",
        "CapitalExpendituresIncurredButNotYetPaid",
    ],
}

INSTANT_METRICS = {"assets", "stockholders_equity", "cash_and_equivalents"}
PER_SHARE_METRICS = {"eps_diluted", "eps_basic"}
DERIVED_RATIO_METRICS = {
    "gross_margin_pct": ("gross_profit", "revenue"),
    "operating_margin_pct": ("operating_income", "revenue"),
}
# Non-GAAP-defined metrics computed deterministically from GAAP XBRL components.
# Free cash flow = Net cash from operating activities - capital expenditures (company definition
# disclosed on the deck; e.g., Tesla Q3 2026 Update footnote 2).
DERIVED_DIFFERENCE_METRICS = {
    "free_cash_flow": ("operating_cash_flow", "capex"),
    "adjusted_free_cash_flow": ("operating_cash_flow", "capex"),
}
# Non-GAAP measures whose Reg G bridge starts from GAAP net income: resolve the GAAP anchor.
METRIC_ALIASES = {"adjusted_ebitda": "net_income"}
CASH_FLOW_METRICS = {"operating_cash_flow", "capex", "free_cash_flow", "adjusted_free_cash_flow", "dividends_paid", "share_repurchases"}
BANK_NON_APPLICABLE_METRICS = {
    "gross_profit",
    "gross_margin_pct",
    "operating_income",
    "operating_margin_pct",
}
INSURANCE_SIC_CODES = {
    "6311",  # Life Insurance
    "6321",  # Accident & Health Insurance
    "6324",  # Hospital & Medical Service Plans (UNH, ELV, CI, HUM)
    "6331",  # Fire, Marine & Casualty Insurance (PGR, CB, TRV)
    "6351",  # Surety Insurance
    "6361",  # Title Insurance
    "6399",  # Insurance Carriers, NEC
}
INSURANCE_CLAIMS_TAGS = {
    "PolicyholderBenefitsAndClaimsIncurredNet",
    "PolicyholderBenefitsAndClaimsIncurredHealthCare",
    "BenefitsLossesAndExpenses",
    "HealthCareOrganizationMedicalCosts",
    "MedicalCosts",
}
INSURANCE_NON_APPLICABLE_METRICS = {
    "gross_profit",
    "gross_margin_pct",
}


class TokenBucketRateLimiter:
    """Thread-safe rate limiter enforcing <= max_per_sec requests to SEC EDGAR."""

    def __init__(self, max_per_sec: float = 8.0) -> None:
        self.min_interval = 1.0 / max_per_sec
        self._lock = threading.Lock()
        self._last_ts = 0.0

    def acquire(self) -> None:
        with self._lock:
            now = time.monotonic()
            wait = self.min_interval - (now - self._last_ts)
            if wait > 0:
                time.sleep(wait)
            self._last_ts = time.monotonic()


@dataclass
class XBRLFactProvenance:
    tag: str
    unit: str
    value: float
    accn: str
    form: str
    filed: str
    start: Optional[str]
    end: str
    fy: Optional[int]
    fp: Optional[str]
    frame: Optional[str]
    sec_url: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class XBRLResolution:
    status: str  # "OK", "DERIVED_Q4", "NOT_APPLICABLE_FOR_SECTOR", "NOT_FOUND"
    ticker: str
    cik: str
    entity_name: str
    sector: str  # "corporate" or "bank_financial"
    metric: str
    fiscal_year: int
    fiscal_period: str  # "FY", "Q1", "Q2", "Q3", "Q4", "6M", "9M"
    value: Optional[float]
    unit: str  # "USD", "USD/shares", "pct", "N/A"
    primary_fact: Optional[XBRLFactProvenance] = None
    component_facts: List[XBRLFactProvenance] = field(default_factory=list)
    formula: Optional[str] = None
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "ticker": self.ticker,
            "cik": self.cik,
            "entity_name": self.entity_name,
            "sector": self.sector,
            "metric": self.metric,
            "fiscal_year": self.fiscal_year,
            "fiscal_period": self.fiscal_period,
            "value": self.value,
            "unit": self.unit,
            "primary_fact": self.primary_fact.to_dict() if self.primary_fact else None,
            "component_facts": [f.to_dict() for f in self.component_facts],
            "formula": self.formula,
            "note": self.note,
        }


def parse_date(s: Optional[str]) -> Optional[date]:
    if not s:
        return None
    return datetime.strptime(s[:10], "%Y-%m-%d").date()


def build_sec_filing_url(cik: str, accn: str) -> str:
    cik_int = str(int(cik))
    accn_nodash = accn.replace("-", "")
    return f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_nodash}/{accn}-index.htm"


def normalize_numeric_value(raw: Any, unit_hint: Optional[str] = None) -> Tuple[float, str]:
    """Normalize numeric strings/numbers with scale suffixes into canonical base units.

    Examples:
        "$215.94B" -> (215_940_000_000.0, "USD")
        "$215,938M" -> (215_938_000_000.0, "USD")
        "215938000000" -> (215_938_000_000.0, "USD")
        "71.1%" -> (71.1, "pct")
        "$4.63" with unit_hint="USD/shares" -> (4.63, "USD/shares")
        "($1,250M)" -> (-1_250_000_000.0, "USD")
    """
    if isinstance(raw, (int, float)):
        dval = Decimal(str(raw))
        val = float(raw)
        hint = (unit_hint or "USD").strip()
        hint_l = hint.lower()
        if hint_l in {"b", "bn", "billion", "billions", "usd_billions"}:
            return float(dval * Decimal(1_000_000_000)), "USD"
        if hint_l in {"m", "mm", "million", "millions", "usd_millions"}:
            return float(dval * Decimal(1_000_000)), "USD"
        if hint_l in {"k", "thousand", "thousands", "usd_thousands"}:
            return float(dval * Decimal(1_000)), "USD"
        if hint_l in {"%", "pct", "percent", "percentage"}:
            return val, "pct"
        if hint_l in {"usd/shares", "per_share", "eps"}:
            return val, "USD/shares"
        return val, hint

    text = str(raw).strip()
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()
    if text.startswith("-"):
        negative = True
        text = text[1:].strip()

    is_pct = "%" in text
    text_clean = text.replace("$", "").replace(",", "").replace("%", "").strip()

    m = re.match(r"^([0-9]+(?:.[0-9]+)?)s*([a-zA-Z]*)$", text_clean)
    if not m:
        raise ValueError(f"Cannot parse numeric value: {raw!r}")
    num_dec = Decimal(m.group(1))
    suffix = m.group(2).lower()

    mult_dec = Decimal(1)
    unit = unit_hint or ("pct" if is_pct else "USD")
    if is_pct or suffix in {"pct", "percent"}:
        unit = "pct"
    elif suffix in {"b", "bn", "billion", "billions"}:
        mult_dec = Decimal(1_000_000_000)
        unit = "USD"
    elif suffix in {"m", "mm", "million", "millions"}:
        mult_dec = Decimal(1_000_000)
        unit = "USD"
    elif suffix in {"k", "thousand", "thousands"}:
        mult_dec = Decimal(1_000)
        unit = "USD"
    elif unit_hint:
        hl = unit_hint.lower()
        if hl in {"b", "bn", "billion", "billions", "usd_billions"}:
            mult_dec = Decimal(1_000_000_000)
            unit = "USD"
        elif hl in {"m", "mm", "million", "millions", "usd_millions"}:
            mult_dec = Decimal(1_000_000)
            unit = "USD"
        elif hl in {"k", "thousand", "thousands", "usd_thousands"}:
            mult_dec = Decimal(1_000)
            unit = "USD"
        elif hl in {"usd/shares", "per_share", "eps"}:
            unit = "USD/shares"
        elif hl in {"%", "pct", "percent"}:
            unit = "pct"

    val = float(num_dec * mult_dec)
    if negative:
        val = -val
    return val, unit


class SECEdgarXBRLEngine:
    """Live SEC EDGAR XBRL engine with caching, rate limiting, and multi-sector resolution."""

    def __init__(
        self,
        cache_dir: Optional[str | Path] = None,
        user_agent: str = SEC_USER_AGENT,
        max_req_per_sec: float = 8.0,
        timeout: int = 30,
    ) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir is not None else default_cache_dir()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        self.limiter = TokenBucketRateLimiter(max_per_sec=max_req_per_sec)
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": user_agent,
                "Accept-Encoding": "gzip, deflate",
                "Accept": "application/json",
            }
        )
        self._tickers_cache: Optional[Dict[str, Dict[str, str]]] = None
        self._facts_mem_cache: Dict[str, Dict[str, Any]] = {}
        self._submissions_mem_cache: Dict[str, Dict[str, Any]] = {}

    def _fetch_json(self, url: str, max_retries: int = 4) -> Dict[str, Any]:
        backoff = 0.5
        last_err: Optional[Exception] = None
        for attempt in range(max_retries):
            self.limiter.acquire()
            try:
                resp = self.session.get(url, timeout=self.timeout)
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code in {429, 500, 502, 503, 504}:
                    time.sleep(backoff)
                    backoff *= 2.0
                    continue
                resp.raise_for_status()
            except requests.RequestException as exc:
                last_err = exc
                if attempt < max_retries - 1:
                    time.sleep(backoff)
                    backoff *= 2.0
                    continue
                raise
        raise RuntimeError(f"SEC EDGAR fetch failed after {max_retries} attempts for {url}: {last_err}")

    def _load_ticker_map(self, force_refresh: bool = False) -> Dict[str, Dict[str, str]]:
        if self._tickers_cache is not None and not force_refresh:
            return self._tickers_cache
        cache_file = self.cache_dir / "company_tickers.json"
        if cache_file.exists() and not force_refresh:
            raw = json.loads(cache_file.read_text(encoding="utf-8"))
        else:
            raw = self._fetch_json(SEC_TICKERS_URL)
            cache_file.write_text(json.dumps(raw), encoding="utf-8")

        mapping: Dict[str, Dict[str, str]] = {}
        for entry in raw.values():
            t = str(entry["ticker"]).upper().strip()
            cik10 = str(int(entry["cik_str"])).zfill(10)
            mapping[t] = {"cik10": cik10, "title": str(entry["title"]), "ticker": t}
        self._tickers_cache = mapping
        return mapping

    def resolve_ticker(self, ticker: str) -> Dict[str, str]:
        t = ticker.upper().strip()
        tmap = self._load_ticker_map()
        if t not in tmap:
            alt = t.replace(".", "-") if "." in t else t.replace("-", ".")
            if alt in tmap:
                return tmap[alt]
            raise KeyError(f"Ticker {ticker!r} not found in SEC EDGAR registry")
        return tmap[t]

    def search_tickers(self, query: str, limit: int = 8) -> List[Dict[str, str]]:
        """Search SEC EDGAR issuers by ticker prefix or company name substring."""
        q = (query or "").strip().lower()
        if not q:
            return []
        tmap = self._load_ticker_map()
        exact: List[Dict[str, str]] = []
        prefix: List[Dict[str, str]] = []
        substr: List[Dict[str, str]] = []
        for tkr, info in tmap.items():
            tl = tkr.lower()
            title = str(info.get("title", ""))
            title_l = title.lower()
            item = {"ticker": tkr, "title": title, "cik10": str(info.get("cik10", ""))}
            if tl == q:
                exact.append(item)
            elif tl.startswith(q) or title_l.startswith(q):
                prefix.append(item)
            elif q in title_l:
                substr.append(item)
        prefix.sort(key=lambda x: (len(x["ticker"]), x["ticker"]))
        substr.sort(key=lambda x: (len(x["title"]), x["ticker"]))
        return (exact + prefix + substr)[:limit]

    def get_companyfacts(self, ticker: str, force_refresh: bool = False) -> Dict[str, Any]:
        info = self.resolve_ticker(ticker)
        cik10 = info["cik10"]
        if cik10 in self._facts_mem_cache and not force_refresh:
            return self._facts_mem_cache[cik10]

        cache_file = self.cache_dir / f"CIK{cik10}_companyfacts.json.gz"
        if cache_file.exists() and not force_refresh:
            with gzip.open(cache_file, "rt", encoding="utf-8") as fh:
                data = json.load(fh)
        else:
            url = SEC_COMPANYFACTS_URL.format(cik10=cik10)
            data = self._fetch_json(url)
            with gzip.open(cache_file, "wt", encoding="utf-8") as fh:
                json.dump(data, fh)

        self._facts_mem_cache[cik10] = data
        return data

    def _fetch_text(self, url: str, max_retries: int = 3) -> str:
        backoff = 0.5
        last_err: Optional[Exception] = None
        for attempt in range(max_retries):
            self.limiter.acquire()
            try:
                resp = self.session.get(url, headers={"Accept": "text/html,application/xml,*/*"}, timeout=self.timeout)
                if resp.status_code == 200:
                    return resp.text
                if resp.status_code in {429, 500, 502, 503, 504}:
                    time.sleep(backoff)
                    backoff *= 2.0
                    continue
                resp.raise_for_status()
            except requests.RequestException as exc:
                last_err = exc
                if attempt < max_retries - 1:
                    time.sleep(backoff)
                    backoff *= 2.0
                    continue
                raise
        raise RuntimeError(f"SEC EDGAR text fetch failed after {max_retries} attempts for {url}: {last_err}")

    def _get_submissions(self, cik10: str, force_refresh: bool = False) -> Dict[str, Any]:
        if cik10 in self._submissions_mem_cache and not force_refresh:
            return self._submissions_mem_cache[cik10]
        cache_file = self.cache_dir / f"CIK{cik10}_submissions.json.gz"
        if cache_file.exists() and not force_refresh:
            with gzip.open(cache_file, "rt", encoding="utf-8") as fh:
                data = json.load(fh)
        else:
            url = SEC_SUBMISSIONS_URL.format(cik10=cik10)
            data = self._fetch_json(url)
            with gzip.open(cache_file, "wt", encoding="utf-8") as fh:
                json.dump(data, fh)
        self._submissions_mem_cache[cik10] = data
        return data

    @staticmethod
    def _parse_human_date(text: str) -> Optional[date]:
        clean = re.sub(r"\s+", " ", text).strip()
        for fmt in ("%b. %d, %Y", "%b %d, %Y", "%B %d, %Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(clean, fmt).date()
            except ValueError:
                continue
        return None

    @staticmethod
    def _parse_statement_of_operations_eps(
        html: str,
        target_end: date,
        period: str,
        metric: str,
    ) -> Optional[float]:
        """Parse Class A / primary common stock EPS from an SEC EDGAR R*.htm Statement of Operations.

        Used as a deterministic fallback when SEC's companyfacts API omits multi-class dimensional
        EPS facts (e.g., Visa Class A / B / C stock under StatementClassOfStockAxis).
        """
        expected_months = {
            "FY": 12,
            "Q1": 3,
            "Q2": 3,
            "Q3": 3,
            "Q4": 3,
            "6M": 6,
            "9M": 9,
        }.get(period)
        if expected_months is None:
            return None

        trs = re.findall(r"<tr[^>]*>.*?</tr>", html, flags=re.S | re.I)
        if len(trs) < 3:
            return None

        def _strip(cell_html: str) -> str:
            txt = re.sub(r"<[^>]+>", " ", cell_html)
            txt = txt.replace("&#160;", " ").replace("&nbsp;", " ")
            return re.sub(r"\s+", " ", txt).strip()

        # Build column -> (duration_months, end_date) map from the table header rows
        header_months: List[Optional[int]] = []
        col_dates: List[Optional[date]] = []

        for tr in trs[:4]:
            ths = re.findall(r"<th([^>]*)>(.*?)</th>", tr, flags=re.S | re.I)
            if not ths:
                continue
            row_dates: List[Optional[date]] = []
            row_months: List[Optional[int]] = []
            for attrs, body in ths:
                cs_m = re.search(r"""colspan\s*=\s*["']?(\d+)""", attrs, flags=re.I)
                colspan = int(cs_m.group(1)) if cs_m else 1
                txt = _strip(body)
                dm = re.search(r"(\d+)\s+Months?\s+Ended", txt, flags=re.I)
                d_val = SECEdgarXBRLEngine._parse_human_date(txt)
                if dm:
                    row_months.extend([int(dm.group(1))] * colspan)
                elif d_val is not None:
                    row_dates.extend([d_val] * colspan)
            if row_months and not header_months:
                header_months = row_months
            if row_dates and not col_dates:
                col_dates = row_dates

        if not col_dates:
            return None

        target_col_idx: Optional[int] = None
        best_gap = 9999
        for idx, d_val in enumerate(col_dates):
            if d_val is None:
                continue
            if header_months and idx < len(header_months) and header_months[idx] is not None:
                if header_months[idx] != expected_months:
                    continue
            gap = abs((d_val - target_end).days)
            if gap <= 15 and gap < best_gap:
                best_gap = gap
                target_col_idx = idx

        if target_col_idx is None:
            return None

        target_tag = "us-gaap_EarningsPerShareDiluted" if metric == "eps_diluted" else "us-gaap_EarningsPerShareBasic"
        target_label = "diluted earnings per share" if metric == "eps_diluted" else "basic earnings per share"

        def _extract_val_from_tr(tr_html: str) -> Optional[float]:
            tds = re.findall(r"<td[^>]*>(.*?)</td>", tr_html, flags=re.S | re.I)
            # Filter out label / footnote cells to get numeric data cells aligned with col_dates
            # In SEC R*.htm tables, row format is [label_td, (optional footnote_td), val_col_0, val_col_1, ...]
            val_cells = tds[-len(col_dates):] if len(tds) >= len(col_dates) else []
            if target_col_idx >= len(val_cells):
                return None
            raw = _strip(val_cells[target_col_idx])
            raw = raw.replace("$", "").replace(",", "").strip()
            if not raw or raw in {"—", "-", "N/A"}:
                return None
            neg = raw.startswith("(") and raw.endswith(")")
            if neg:
                raw = raw[1:-1].strip()
            m_num = re.search(r"-?\d+(?:\.\d+)?", raw)
            if not m_num:
                return None
            val = float(m_num.group(0))
            return -abs(val) if neg else val

        # Prefer Class A common stock section when multi-class rows exist
        in_class_a = False
        has_class_sections = any("StatementClassOfStockAxis" in tr or "Class A common stock" in tr for tr in trs)
        fallback_val: Optional[float] = None

        for tr in trs:
            if "us-gaap_CommonClassAMember" in tr or re.search(r"Class\s+A\s+common\s+stock", tr, flags=re.I):
                in_class_a = True
                continue
            if in_class_a and ("StatementClassOfStockAxis" in tr or re.search(r"Class\s+[B-Z]\s+common\s+stock", tr, flags=re.I)):
                in_class_a = False

            # Skip XBRL definition footnote rows at the bottom of R*.htm
            if "Definition" in tr and "References" in tr:
                continue

            is_match = (target_tag in tr) or (target_label in _strip(tr).lower())
            if not is_match:
                continue

            val = _extract_val_from_tr(tr)
            if val is None:
                continue
            if in_class_a or not has_class_sections:
                return val
            if fallback_val is None:
                fallback_val = val

        return fallback_val

    def _resolve_dimensional_eps_from_filing(
        self,
        cik10: str,
        fiscal_year: int,
        period: str,
        metric: str,
        fy_start: date,
        fy_end: date,
    ) -> Optional[XBRLFactProvenance]:
        """Fallback for multi-class issuers whose EPS is dimensional and omitted from companyfacts."""
        if metric not in PER_SHARE_METRICS:
            return None
        target_end = self._period_end_date(fy_start, fy_end, period)
        target_forms = {"10-K", "10-K/A"} if period == "FY" else {"10-Q", "10-Q/A"}

        try:
            sub = self._get_submissions(cik10)
        except Exception:
            return None

        recent = sub.get("filings", {}).get("recent", {})
        forms = recent.get("form", [])
        accns = recent.get("accessionNumber", [])
        report_dates = recent.get("reportDate", [])
        filing_dates = recent.get("filingDate", [])

        candidates: List[Tuple[int, str, str, str, str]] = []
        for form, accn, rdate, fdate in zip(forms, accns, report_dates, filing_dates):
            if form not in target_forms or not rdate:
                continue
            rd = parse_date(rdate)
            if rd is None:
                continue
            gap = (rd - target_end).days
            # For 10-K, a later comparative 10-K (up to 2 years later) also reports prior FY columns
            if period == "FY" and -15 <= gap <= 760:
                candidates.append((abs(gap), accn, form, fdate, rdate))
            elif period != "FY" and abs(gap) <= 15:
                candidates.append((abs(gap), accn, form, fdate, rdate))

        candidates.sort(key=lambda x: x[0])
        cik_int = str(int(cik10))

        for _, accn, form, fdate, _rdate in candidates[:3]:
            accn_nd = accn.replace("-", "")
            summary_cache = self.cache_dir / f"CIK{cik10}_{accn_nd}_FilingSummary.xml"
            try:
                if summary_cache.exists():
                    summary_xml = summary_cache.read_text(encoding="utf-8")
                else:
                    summary_xml = self._fetch_text(
                        f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_nd}/FilingSummary.xml"
                    )
                    summary_cache.write_text(summary_xml, encoding="utf-8")
                root = ET.fromstring(summary_xml)
            except Exception:
                continue

            stmt_files: List[str] = []
            for rep in root.findall(".//Report"):
                sn = (rep.findtext("ShortName") or "").lower()
                hf = rep.findtext("HtmlFileName") or ""
                if not hf or "parenthetical" in sn:
                    continue
                if any(k in sn for k in ("statements of operations", "statements of income", "statements of earnings", "results of operations")):
                    stmt_files.append(hf)

            for hf in stmt_files[:2]:
                r_cache = self.cache_dir / f"CIK{cik10}_{accn_nd}_{hf}"
                r_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_nd}/{hf}"
                try:
                    if r_cache.exists():
                        r_html = r_cache.read_text(encoding="utf-8")
                    else:
                        r_html = self._fetch_text(r_url)
                        r_cache.write_text(r_html, encoding="utf-8")
                except Exception:
                    continue

                val = self._parse_statement_of_operations_eps(r_html, target_end, period, metric)
                if val is not None:
                    tag_name = "EarningsPerShareDiluted[ClassA]" if metric == "eps_diluted" else "EarningsPerShareBasic[ClassA]"
                    return XBRLFactProvenance(
                        tag=tag_name,
                        unit="USD/shares",
                        value=val,
                        accn=accn,
                        form=form,
                        filed=fdate,
                        start=fy_start.isoformat() if period == "FY" else None,
                        end=target_end.isoformat(),
                        fy=fiscal_year,
                        fp=period,
                        frame=None,
                        sec_url=r_url,
                    )
        return None


    def get_newer_8k_release(
        self,
        ticker: str,
        latest_filing_date: Optional[str] = None,
        resolve_exhibit_99_1: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Detect any recent Form 8-K (Item 2.02: Results of Operations) filed AFTER the latest 10-Q/10-K.

        Returns metadata dict with form, filing_date, accession_number, primary_document, url,
        exhibit_99_1_url (if resolvable), and items; or None if no newer Item 2.02 8-K exists.
        """
        info = self.resolve_ticker(ticker)
        cik10 = info["cik10"]
        try:
            sub = self._get_submissions(cik10)
        except Exception:
            return None
        recent = (sub or {}).get("filings", {}).get("recent", {})
        forms = recent.get("form", []) or []
        dates = recent.get("filingDate", []) or []
        items_col = recent.get("items", []) or []
        accns = recent.get("accessionNumber", []) or []
        docs = recent.get("primaryDocument", []) or []

        latest_10 = latest_filing_date or ""
        for f, d in zip(forms, dates):
            if f in {"10-K", "10-Q", "10-K/A", "10-Q/A"} and d and d > latest_10:
                latest_10 = d

        best: Optional[Dict[str, Any]] = None
        for f, d, it, accn, doc in zip(forms, dates, items_col, accns, docs):
            if f not in {"8-K", "8-K/A"} or not d:
                continue
            if latest_10 and d <= latest_10:
                continue
            if isinstance(it, list):
                items_list = [str(x).strip() for x in it if str(x).strip()]
            else:
                items_list = [x.strip() for x in str(it or "").split(",") if x.strip()]
            if "2.02" not in items_list:
                continue
            if best is None or d > best["filing_date"]:
                cik_int = int(cik10)
                accn_nodash = str(accn).replace("-", "")
                primary_doc = str(doc or "").strip()
                if primary_doc:
                    url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_nodash}/{primary_doc}"
                else:
                    url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_nodash}/{accn}-index.htm"
                ex99_url: Optional[str] = None
                if resolve_exhibit_99_1:
                    try:
                        idx_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_nodash}/index.json"
                        idx_data = self._sec_get_json(idx_url)
                        for entry in (idx_data.get("directory", {}).get("item", []) or []):
                            nm = str(entry.get("name") or "")
                            low = nm.lower()
                            if low.endswith((".htm", ".html")) and any(
                                tok in low for tok in ("ex99-1", "ex99_1", "ex-99", "99-1", "99_1", "ex991", "earnings")
                            ):
                                ex99_url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_nodash}/{nm}"
                                break
                    except Exception:
                        ex99_url = None
                best = {
                    "form": f,
                    "filing_date": d,
                    "accession_number": accn,
                    "primary_document": primary_doc,
                    "url": url,
                    "exhibit_99_1_url": ex99_url,
                    "items": items_list,
                    "latest_10q_10k_date": latest_10 or None,
                }
        return best

    def get_available_latest_periods(self, ticker: str) -> Dict[str, Optional[Dict[str, Any]]]:
        """Return both the latest filed period (10-Q or 10-K) and latest annual 10-K period."""
        facts = self.get_companyfacts(ticker)
        us_gaap = facts.get("facts", {}).get("us-gaap", {})
        probe_tags = [
            "NetIncomeLoss",
            "Revenues",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenuesNetOfInterestExpense",
        ]
        latest_fy: Optional[Tuple[date, date, int, str]] = None
        latest_q: Optional[Tuple[date, date, int, str, str]] = None

        for tag in probe_tags:
            tag_obj = us_gaap.get(tag)
            if not tag_obj:
                continue
            for row in tag_obj.get("units", {}).get("USD", []):
                form = str(row.get("form", ""))
                e = parse_date(row.get("end"))
                filed = parse_date(row.get("filed")) or date(1970, 1, 1)
                d = self._duration_days(row)
                if not e or d is None:
                    continue
                if form.startswith("10-K") and 348 <= d <= 382:
                    fy_year = e.year - 1 if (e.month == 1 and e.day <= 7) else e.year
                    cand = (e, filed, fy_year, form)
                    if latest_fy is None or (e, filed) > (latest_fy[0], latest_fy[1]):
                        latest_fy = cand
                elif form.startswith("10-Q") and 70 <= d <= 105:
                    fp = str(row.get("fp", "")).upper()
                    if fp in {"Q1", "Q2", "Q3"}:
                        fy_val = int(row["fy"]) if row.get("fy") else e.year
                        # Guard against prior-year comparative rows carrying current filing's fy
                        if abs(e.year - fy_val) > 1:
                            continue
                        cand_q = (e, filed, fy_val, fp, form)
                        if latest_q is None or (e, filed) > (latest_q[0], latest_q[1]):
                            latest_q = cand_q

        annual_info = (
            {
                "fiscal_year": latest_fy[2],
                "fiscal_period": "FY",
                "form": latest_fy[3],
                "period_end": latest_fy[0].isoformat(),
                "filed": latest_fy[1].isoformat(),
            }
            if latest_fy is not None
            else None
        )
        quarterly_info = (
            {
                "fiscal_year": latest_q[2],
                "fiscal_period": latest_q[3],
                "form": latest_q[4],
                "period_end": latest_q[0].isoformat(),
                "filed": latest_q[1].isoformat(),
            }
            if latest_q is not None
            else None
        )
        if latest_q is not None and (latest_fy is None or latest_q[0] > latest_fy[0]):
            latest_filing = quarterly_info
        else:
            latest_filing = annual_info or quarterly_info
        return {
            "latest_filing": latest_filing,
            "latest_annual": annual_info,
            "latest_quarterly": quarterly_info,
        }

    def get_latest_reported_period(self, ticker: str, prefer: str = "latest") -> Tuple[int, str]:
        """Return the most recent (fiscal_year, fiscal_period) available in SEC EDGAR companyfacts.

        prefer="latest" (default): returns the most recently ended 10-Q or 10-K period.
        prefer="annual": returns the latest audited 10-K FY (falling back to 10-Q if no 10-K exists).
        prefer="quarterly": returns the latest 10-Q quarter (falling back to 10-K if no 10-Q exists).
        """
        avail = self.get_available_latest_periods(ticker)
        p = (prefer or "latest").lower().strip()
        if p in {"annual", "10-k", "fy"}:
            chosen = avail["latest_annual"] or avail["latest_filing"]
        elif p in {"quarterly", "10-q", "q"}:
            chosen = avail["latest_quarterly"] or avail["latest_filing"]
        else:
            chosen = avail["latest_filing"]
        if chosen is not None:
            return int(chosen["fiscal_year"]), str(chosen["fiscal_period"])
        return date.today().year - 1, "FY"

    @staticmethod
    def has_insurance_claims_tags(companyfacts: Dict[str, Any]) -> bool:
        """Return True if companyfacts contains insurance/managed-care medical claims or policyholder benefit tags."""
        us_gaap = companyfacts.get("facts", {}).get("us-gaap", {})
        return any(tag in us_gaap for tag in INSURANCE_CLAIMS_TAGS)

    @staticmethod
    def detect_sector(
        companyfacts: Dict[str, Any],
        submissions: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Detect whether issuer is a bank, insurance/managed-care carrier, or standard corporate."""
        sic = str((submissions or {}).get("sic") or "").strip()
        if sic in INSURANCE_SIC_CODES:
            return "insurance_financial"
        us_gaap = companyfacts.get("facts", {}).get("us-gaap", {})
        has_nii = "InterestIncomeExpenseNet" in us_gaap
        has_noninterest = "NoninterestIncome" in us_gaap
        has_gross_profit = "GrossProfit" in us_gaap
        if has_nii and has_noninterest and not has_gross_profit:
            return "bank_financial"
        has_claims = any(tag in us_gaap for tag in INSURANCE_CLAIMS_TAGS)
        has_premiums = "PremiumsEarnedNet" in us_gaap
        if has_claims and has_premiums and not has_gross_profit:
            return "insurance_financial"
        return "corporate"

    @staticmethod
    def _extract_rows_for_metric(
        companyfacts: Dict[str, Any],
        metric: str,
        preferred_tags: Optional[Sequence[str]] = None,
    ) -> List[Tuple[str, str, Dict[str, Any]]]:
        """Return list of (tag, unit, row) across tag fallback chain."""
        us_gaap = companyfacts.get("facts", {}).get("us-gaap", {})
        tags = list(preferred_tags) if preferred_tags else METRIC_TAG_CHAINS.get(metric, [])
        expected_units = ["USD/shares"] if metric in PER_SHARE_METRICS else ["USD"]
        out: List[Tuple[str, str, Dict[str, Any]]] = []
        for tag in tags:
            tag_obj = us_gaap.get(tag)
            if not tag_obj:
                continue
            units_map = tag_obj.get("units", {})
            for unit_name in expected_units:
                rows = units_map.get(unit_name, [])
                for row in rows:
                    if row.get("val") is None or not row.get("end"):
                        continue
                    out.append((tag, unit_name, row))
        return out

    @staticmethod
    def _duration_days(row: Dict[str, Any]) -> Optional[int]:
        s = parse_date(row.get("start"))
        e = parse_date(row.get("end"))
        if not s or not e:
            return None
        return (e - s).days

    def _infer_fiscal_year_window(
        self,
        companyfacts: Dict[str, Any],
        fiscal_year: int,
    ) -> Tuple[date, date]:
        """Infer exact (fy_start, fy_end) for a target fiscal year, handling 52/53-week calendars.

        Scans annual duration facts (350-380 days) in 10-K / 10-K/A filings for NetIncomeLoss or
        revenue tags. Never filters solely by filing-year fy, so comparative prior-year periods
        in later 10-Ks are preserved.
        """
        us_gaap = companyfacts.get("facts", {}).get("us-gaap", {})
        probe_tags = [
            "NetIncomeLoss",
            "Revenues",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenuesNetOfInterestExpense",
            "OperatingIncomeLoss",
        ]

        annual_spans: List[Tuple[date, date, str, Optional[int]]] = []
        for tag in probe_tags:
            tag_obj = us_gaap.get(tag)
            if not tag_obj:
                continue
            for row in tag_obj.get("units", {}).get("USD", []):
                form = str(row.get("form", ""))
                if not form.startswith("10-K"):
                    continue
                d = self._duration_days(row)
                if d is None or not (348 <= d <= 382):
                    continue
                s = parse_date(row.get("start"))
                e = parse_date(row.get("end"))
                if s and e:
                    annual_spans.append((s, e, str(row.get("filed", "")), row.get("fy")))

        if not annual_spans:
            # Newly listed / reorganized issuers with only 10-Q filings: infer FY start from YTD rows
            q_starts: List[date] = []
            for tag in probe_tags:
                tag_obj = us_gaap.get(tag)
                if not tag_obj:
                    continue
                for row in tag_obj.get("units", {}).get("USD", []):
                    if not str(row.get("form", "")).startswith("10-Q"):
                        continue
                    s = parse_date(row.get("start"))
                    e = parse_date(row.get("end"))
                    d = self._duration_days(row)
                    # Filter strictly by end.year == fiscal_year so comparative prior-year rows in a 10-Q are excluded
                    if s and e and d and 75 <= d <= 285 and e.year == fiscal_year:
                        fp_u = str(row.get("fp", "")).upper()
                        if fp_u in {"Q1", "Q2", "Q3"} and (d >= 165 or fp_u == "Q1"):
                            q_starts.append(s)
            if q_starts:
                inferred_start = max(set(q_starts), key=q_starts.count)
                return inferred_start, inferred_start + timedelta(days=364)
            return date(fiscal_year, 1, 1), date(fiscal_year, 12, 31)

        end_months = [e.month for _, e, _, _ in annual_spans]
        typical_end_month = max(set(end_months), key=end_months.count)

        # Filter spans whose end date corresponds to fiscal_year
        matched: List[Tuple[date, date, str]] = []
        for s, e, filed, _fy in annual_spans:
            if typical_end_month == 1:
                if (e.year == fiscal_year and e.month in {1, 2}) or (
                    e.year == fiscal_year - 1 and e.month == 12 and e.day >= 25
                ):
                    matched.append((s, e, filed))
            elif typical_end_month == 12:
                if (e.year == fiscal_year and e.month == 12) or (
                    e.year == fiscal_year + 1 and e.month == 1 and e.day <= 7
                ):
                    matched.append((s, e, filed))
            else:
                allowed_months = {
                    typical_end_month,
                    12 if typical_end_month == 1 else typical_end_month - 1,
                    1 if typical_end_month == 12 else typical_end_month + 1,
                }
                if e.year == fiscal_year and e.month in allowed_months:
                    matched.append((s, e, filed))

        if matched:
            matched.sort(key=lambda x: x[2], reverse=True)
            return matched[0][0], matched[0][1]

        # Target fiscal_year still in progress: derive from prior FY end
        prev_matched = [
            (s, e, filed)
            for s, e, filed, _ in annual_spans
            if e.year == fiscal_year - 1 and abs(e.month - typical_end_month) <= 1
        ]
        if prev_matched:
            prev_matched.sort(key=lambda x: x[2], reverse=True)
            prev_end = prev_matched[0][1]
            inferred_start = prev_end + timedelta(days=1)
            inferred_end = inferred_start + timedelta(days=364)
            return inferred_start, inferred_end

        return date(fiscal_year, 1, 1), date(fiscal_year, 12, 31)

    @staticmethod
    def _to_provenance(cik10: str, tag: str, unit: str, row: Dict[str, Any]) -> XBRLFactProvenance:
        accn = str(row.get("accn", ""))
        return XBRLFactProvenance(
            tag=tag,
            unit=unit,
            value=float(row["val"]),
            accn=accn,
            form=str(row.get("form", "")),
            filed=str(row.get("filed", "")),
            start=row.get("start"),
            end=str(row["end"]),
            fy=row.get("fy"),
            fp=row.get("fp"),
            frame=row.get("frame"),
            sec_url=build_sec_filing_url(cik10, accn) if accn else "",
        )

    def _select_duration_fact(
        self,
        cik10: str,
        rows: List[Tuple[str, str, Dict[str, Any]]],
        fy_start: date,
        fy_end: date,
        period: str,
        required_accn: Optional[str] = None,
        required_start: Optional[str] = None,
        required_end: Optional[str] = None,
    ) -> Optional[XBRLFactProvenance]:
        """Select restatement-safe duration fact by period window + duration days + latest filed."""
        candidates: List[Tuple[int, str, XBRLFactProvenance]] = []
        tag_rank: Dict[str, int] = {}
        for tag, _u, _r in rows:
            if tag not in tag_rank:
                tag_rank[tag] = len(tag_rank)

        for tag, unit, row in rows:
            form = str(row.get("form", ""))
            if not (form.startswith("10-K") or form.startswith("10-Q")):
                continue
            if required_accn and row.get("accn") != required_accn:
                continue
            if required_start and row.get("start") != required_start:
                continue
            if required_end and row.get("end") != required_end:
                continue

            s = parse_date(row.get("start"))
            e = parse_date(row.get("end"))
            if not s or not e:
                continue
            dur = (e - s).days

            match = False
            if period == "FY":
                match = (
                    348 <= dur <= 382
                    and abs((e - fy_end).days) <= 10
                    and abs((s - fy_start).days) <= 10
                )
            elif period == "9M":
                match = 255 <= dur <= 290 and abs((s - fy_start).days) <= 10
            elif period == "6M":
                match = 165 <= dur <= 200 and abs((s - fy_start).days) <= 10
            elif period == "Q1":
                match = 75 <= dur <= 105 and abs((s - fy_start).days) <= 10
            elif period == "Q2":
                offset = (s - fy_start).days
                match = 75 <= dur <= 105 and 75 <= offset <= 110
            elif period == "Q3":
                offset = (s - fy_start).days
                match = 75 <= dur <= 105 and 165 <= offset <= 205
            elif period == "Q4":
                match = 75 <= dur <= 105 and abs((e - fy_end).days) <= 10
            elif period == "TTM_Q3":
                # Trailing twelve months ending on the fiscal Q3 end date (e.g., Amazon
                # reports TTM cash flows in its Q3 10-Q comparative columns).
                q3_end = fy_start + timedelta(days=273)
                match = 348 <= dur <= 382 and abs((e - q3_end).days) <= 12

            if match:
                prov = self._to_provenance(cik10, tag, unit, row)
                candidates.append((tag_rank[tag], prov.filed, prov))

        if not candidates:
            return None

        # Restatement-safe: latest filed date first, then preferred tag rank
        candidates.sort(key=lambda x: (x[1], -x[0]), reverse=True)
        return candidates[0][2]

    def _select_instant_fact(
        self,
        cik10: str,
        rows: List[Tuple[str, str, Dict[str, Any]]],
        target_end: date,
    ) -> Optional[XBRLFactProvenance]:
        candidates: List[Tuple[int, str, int, XBRLFactProvenance]] = []
        tag_rank: Dict[str, int] = {}
        for tag, _u, _r in rows:
            if tag not in tag_rank:
                tag_rank[tag] = len(tag_rank)

        for tag, unit, row in rows:
            form = str(row.get("form", ""))
            if not (form.startswith("10-K") or form.startswith("10-Q")):
                continue
            if row.get("start"):
                continue
            e = parse_date(row.get("end"))
            if not e:
                continue
            diff = abs((e - target_end).days)
            if diff <= 12:
                prov = self._to_provenance(cik10, tag, unit, row)
                candidates.append((tag_rank[tag], prov.filed, diff, prov))

        if not candidates:
            return None
        candidates.sort(key=lambda x: (x[1], -x[2], -x[0]), reverse=True)
        return candidates[0][3]

    def resolve_metric(
        self,
        ticker: str,
        metric: str,
        fiscal_year: int,
        fiscal_period: str = "FY",
    ) -> XBRLResolution:
        """Resolve a metric for a ticker, fiscal year, and period (FY, Q1, Q2, Q3, Q4, 6M, 9M)."""
        metric = METRIC_ALIASES.get(metric, metric)
        period = fiscal_period.upper().strip()
        if period not in {"FY", "Q1", "Q2", "Q3", "Q4", "6M", "9M", "TTM_Q3"}:
            raise ValueError(f"Unsupported fiscal_period: {fiscal_period!r}")

        info = self.resolve_ticker(ticker)
        cik10 = info["cik10"]
        facts = self.get_companyfacts(ticker)
        entity_name = str(facts.get("entityName") or info["title"])
        try:
            sub = self._get_submissions(cik10)
        except Exception:
            sub = None
        sector = self.detect_sector(facts, submissions=sub)

        if sector == "insurance_financial" and metric in INSURANCE_NON_APPLICABLE_METRICS:
            return XBRLResolution(
                status="NOT_APPLICABLE_FOR_SECTOR",
                ticker=info["ticker"],
                cik=cik10,
                entity_name=entity_name,
                sector=sector,
                metric=metric,
                fiscal_year=fiscal_year,
                fiscal_period=period,
                value=None,
                unit="N/A",
                note=(
                    f"Metric {metric!r} is not applicable to insurance/managed-care issuer "
                    f"{entity_name} (medical claims and policyholder benefits are not reported as "
                    "corporate Cost of Goods Sold; deriving Gross Profit from partial product COGS "
                    "would materially overstate Gross Margin)."
                ),
            )

        if sector == "bank_financial" and metric in BANK_NON_APPLICABLE_METRICS:
            if metric in {"operating_income", "operating_margin_pct"}:
                bank_reason = (
                    "banks present an unclassified income statement (Net Interest Income + "
                    "Noninterest Income minus Provision and Noninterest Expense = Pre-Tax Income) "
                    "rather than a corporate Operating Income subtotal"
                )
            else:
                bank_reason = (
                    "banks report Net Interest Income and Noninterest Income rather than "
                    "Cost of Goods Sold or Gross Margin"
                )
            return XBRLResolution(
                status="NOT_APPLICABLE_FOR_SECTOR",
                ticker=info["ticker"],
                cik=cik10,
                entity_name=entity_name,
                sector=sector,
                metric=metric,
                fiscal_year=fiscal_year,
                fiscal_period=period,
                value=None,
                unit="N/A",
                note=(
                    f"Metric {metric!r} is not applicable to bank/financial issuer "
                    f"{entity_name} ({bank_reason})."
                ),
            )

        fy_start, fy_end = self._infer_fiscal_year_window(facts, fiscal_year)

        if metric in DERIVED_DIFFERENCE_METRICS:
            a_metric, b_metric = DERIVED_DIFFERENCE_METRICS[metric]
            a = self.resolve_metric(info["ticker"], a_metric, fiscal_year, period)
            b = self.resolve_metric(info["ticker"], b_metric, fiscal_year, period)
            if a.value is None or b.value is None:
                return XBRLResolution(
                    status="NOT_FOUND", ticker=info["ticker"], cik=cik10, entity_name=entity_name,
                    sector=sector, metric=metric, fiscal_year=fiscal_year, fiscal_period=period,
                    value=None, unit="USD",
                    note=f"Components unavailable: {a_metric}={a.status}, {b_metric}={b.status}",
                )
            comps = (a.component_facts or [a.primary_fact]) + (b.component_facts or [b.primary_fact])
            derived = a.status.startswith("DERIVED") or b.status.startswith("DERIVED")
            return XBRLResolution(
                status=("DERIVED_Q4" if period == "Q4" else f"DERIVED_{period}_FROM_YTD") if derived else "OK",
                ticker=info["ticker"], cik=cik10, entity_name=entity_name, sector=sector, metric=metric,
                fiscal_year=fiscal_year, fiscal_period=period, value=round(a.value - b.value, 6), unit="USD",
                primary_fact=a.primary_fact, component_facts=[c for c in comps if c is not None],
                formula=f"{a_metric} - {b_metric}",
                note=(
                    f"Derived {metric} = {a_metric} ({a.value:,.0f}; {a.status}) - {b_metric} ({b.value:,.0f}; {b.status}). "
                    "Free cash flow is a non-GAAP measure; compare only against company-defined FCF."
                ),
            )

        if metric in DERIVED_RATIO_METRICS:
            num_metric, den_metric = DERIVED_RATIO_METRICS[metric]
            return self._resolve_derived_ratio(
                ticker=info["ticker"],
                cik10=cik10,
                entity_name=entity_name,
                sector=sector,
                facts=facts,
                metric=metric,
                num_metric=num_metric,
                den_metric=den_metric,
                fiscal_year=fiscal_year,
                period=period,
                fy_start=fy_start,
                fy_end=fy_end,
            )

        rows = self._extract_rows_for_metric(facts, metric)
        unit_default = "USD/shares" if metric in PER_SHARE_METRICS else "USD"

        if metric in INSTANT_METRICS:
            target_end = self._period_end_date(fy_start, fy_end, period)
            fact = self._select_instant_fact(cik10, rows, target_end)
            if not fact:
                return XBRLResolution(
                    status="NOT_FOUND",
                    ticker=info["ticker"],
                    cik=cik10,
                    entity_name=entity_name,
                    sector=sector,
                    metric=metric,
                    fiscal_year=fiscal_year,
                    fiscal_period=period,
                    value=None,
                    unit=unit_default,
                    note=f"No instant XBRL fact found near {target_end.isoformat()}",
                )
            return XBRLResolution(
                status="OK",
                ticker=info["ticker"],
                cik=cik10,
                entity_name=entity_name,
                sector=sector,
                metric=metric,
                fiscal_year=fiscal_year,
                fiscal_period=period,
                value=fact.value,
                unit=fact.unit,
                primary_fact=fact,
            )

        fact = self._select_duration_fact(cik10, rows, fy_start, fy_end, period)
        if fact:
            return XBRLResolution(
                status="OK",
                ticker=info["ticker"],
                cik=cik10,
                entity_name=entity_name,
                sector=sector,
                metric=metric,
                fiscal_year=fiscal_year,
                fiscal_period=period,
                value=fact.value,
                unit=fact.unit,
                primary_fact=fact,
            )

        if period == "Q4":
            fy_fact = self._select_duration_fact(cik10, rows, fy_start, fy_end, "FY")
            ytd9_fact = self._select_duration_fact(cik10, rows, fy_start, fy_end, "9M")
            if fy_fact and ytd9_fact:
                derived_val = round(fy_fact.value - ytd9_fact.value, 6)
                note = (
                    f"Standalone Q4 derived via FY ({fy_fact.form} filed {fy_fact.filed}) "
                    f"minus 9M YTD ({ytd9_fact.form} filed {ytd9_fact.filed})."
                )
                if metric in PER_SHARE_METRICS:
                    note += " Note: derived Q4 EPS may differ by ~$0.01-$0.03 due to quarterly vs full-year diluted share count weighting."
                return XBRLResolution(
                    status="DERIVED_Q4",
                    ticker=info["ticker"],
                    cik=cik10,
                    entity_name=entity_name,
                    sector=sector,
                    metric=metric,
                    fiscal_year=fiscal_year,
                    fiscal_period="Q4",
                    value=derived_val,
                    unit=fy_fact.unit,
                    primary_fact=fy_fact,
                    component_facts=[fy_fact, ytd9_fact],
                    formula="FY - 9M_YTD",
                    note=note,
                )

        # Cash-flow statements in 10-Qs are presented year-to-date only, so standalone Q2/Q3
        # cash-flow figures are derived by differencing consecutive YTD facts:
        #   Q2 = 6M_YTD - Q1 ; Q3 = 9M_YTD - 6M_YTD
        if period in {"Q2", "Q3"} and metric in CASH_FLOW_METRICS:
            later_p, earlier_p = ("6M", "Q1") if period == "Q2" else ("9M", "6M")
            later = self._select_duration_fact(cik10, rows, fy_start, fy_end, later_p)
            earlier = self._select_duration_fact(cik10, rows, fy_start, fy_end, earlier_p)
            if later and earlier:
                return XBRLResolution(
                    status=f"DERIVED_{period}_FROM_YTD",
                    ticker=info["ticker"],
                    cik=cik10,
                    entity_name=entity_name,
                    sector=sector,
                    metric=metric,
                    fiscal_year=fiscal_year,
                    fiscal_period=period,
                    value=round(later.value - earlier.value, 6),
                    unit=later.unit,
                    primary_fact=later,
                    component_facts=[later, earlier],
                    formula=f"{later_p}_YTD - {'Q1' if period == 'Q2' else '6M_YTD'}",
                    note=(
                        f"Standalone {period} derived from YTD cash-flow facts: {later_p} "
                        f"({later.value:,.0f}, {later.form} accn {later.accn}) minus "
                        f"{'Q1' if period == 'Q2' else '6M YTD'} ({earlier.value:,.0f}, {earlier.form} accn {earlier.accn})."
                    ),
                )

        if metric in PER_SHARE_METRICS:
            dim_fact = self._resolve_dimensional_eps_from_filing(
                cik10=cik10,
                fiscal_year=fiscal_year,
                period=period,
                metric=metric,
                fy_start=fy_start,
                fy_end=fy_end,
            )
            if dim_fact is not None:
                return XBRLResolution(
                    status="OK",
                    ticker=info["ticker"],
                    cik=cik10,
                    entity_name=entity_name,
                    sector=sector,
                    metric=metric,
                    fiscal_year=fiscal_year,
                    fiscal_period=period,
                    value=dim_fact.value,
                    unit=dim_fact.unit,
                    primary_fact=dim_fact,
                    note=(
                        "Resolved from SEC EDGAR Statement of Operations iXBRL report "
                        "(multi-class dimensional EPS omitted from companyfacts)."
                    ),
                )

        if metric == "gross_profit" and sector != "insurance_financial" and not self.has_insurance_claims_tags(facts):
            rev_rows = self._extract_rows_for_metric(facts, "revenue")
            cogs_rows = self._extract_rows_for_metric(facts, "cost_of_revenue")
            rev_fact = self._select_duration_fact(cik10, rev_rows, fy_start, fy_end, period)
            if rev_fact is not None:
                cogs_fact = self._select_duration_fact(
                    cik10,
                    cogs_rows,
                    fy_start,
                    fy_end,
                    period,
                    required_accn=rev_fact.accn,
                    required_start=rev_fact.start,
                    required_end=rev_fact.end,
                )
                if cogs_fact is not None:
                    gp_val = round(rev_fact.value - cogs_fact.value, 6)
                    return XBRLResolution(
                        status="OK",
                        ticker=info["ticker"],
                        cik=cik10,
                        entity_name=entity_name,
                        sector=sector,
                        metric=metric,
                        fiscal_year=fiscal_year,
                        fiscal_period=period,
                        value=gp_val,
                        unit=rev_fact.unit,
                        primary_fact=rev_fact,
                        component_facts=[rev_fact, cogs_fact],
                        formula="revenue - cost_of_revenue",
                        note=(
                            f"Derived Gross Profit = {rev_fact.tag} ({rev_fact.value:,.0f}) "
                            f"- {cogs_fact.tag} ({cogs_fact.value:,.0f}) "
                            f"[matched accn={rev_fact.accn}, period={rev_fact.start}..{rev_fact.end}]."
                        ),
                    )

        if metric == "operating_income":
            pretax_rows = self._extract_rows_for_metric(facts, "pretax_income")
            pretax_fact = self._select_duration_fact(cik10, pretax_rows, fy_start, fy_end, period)
            if pretax_fact is not None:
                return XBRLResolution(
                    status="NOT_APPLICABLE_FOR_SECTOR",
                    ticker=info["ticker"],
                    cik=cik10,
                    entity_name=entity_name,
                    sector=sector,
                    metric=metric,
                    fiscal_year=fiscal_year,
                    fiscal_period=period,
                    value=None,
                    unit="N/A",
                    primary_fact=pretax_fact,
                    note=(
                        f"Issuer {entity_name} presents an unclassified / single-step GAAP income statement "
                        f"without an OperatingIncomeLoss subtotal for {fiscal_year} {period} "
                        f"(reports pretax income {pretax_fact.value:,.0f} under {pretax_fact.tag})."
                    ),
                )

        return XBRLResolution(
            status="NOT_FOUND",
            ticker=info["ticker"],
            cik=cik10,
            entity_name=entity_name,
            sector=sector,
            metric=metric,
            fiscal_year=fiscal_year,
            fiscal_period=period,
            value=None,
            unit=unit_default,
            note=f"No matching XBRL fact for {metric} {fiscal_year} {period} in window {fy_start}..{fy_end}",
        )

    def _resolve_derived_ratio(
        self,
        ticker: str,
        cik10: str,
        entity_name: str,
        sector: str,
        facts: Dict[str, Any],
        metric: str,
        num_metric: str,
        den_metric: str,
        fiscal_year: int,
        period: str,
        fy_start: date,
        fy_end: date,
    ) -> XBRLResolution:
        num_rows = self._extract_rows_for_metric(facts, num_metric)
        den_rows = self._extract_rows_for_metric(facts, den_metric)

        if period == "Q4":
            num_q4 = self._select_duration_fact(cik10, num_rows, fy_start, fy_end, "Q4")
            if num_q4:
                den_q4 = self._select_duration_fact(
                    cik10,
                    den_rows,
                    fy_start,
                    fy_end,
                    "Q4",
                    required_accn=num_q4.accn,
                    required_start=num_q4.start,
                    required_end=num_q4.end,
                )
                if den_q4 and den_q4.value != 0:
                    ratio = round((num_q4.value / den_q4.value) * 100.0, 4)
                    return XBRLResolution(
                        status="OK",
                        ticker=ticker,
                        cik=cik10,
                        entity_name=entity_name,
                        sector=sector,
                        metric=metric,
                        fiscal_year=fiscal_year,
                        fiscal_period="Q4",
                        value=ratio,
                        unit="pct",
                        primary_fact=num_q4,
                        component_facts=[num_q4, den_q4],
                        formula=f"({num_metric} / {den_metric}) * 100 [matched accn/start/end]",
                    )

            num_fy = self._select_duration_fact(cik10, num_rows, fy_start, fy_end, "FY")
            den_fy = (
                self._select_duration_fact(
                    cik10,
                    den_rows,
                    fy_start,
                    fy_end,
                    "FY",
                    required_accn=num_fy.accn,
                    required_start=num_fy.start,
                    required_end=num_fy.end,
                )
                if num_fy
                else None
            )
            num_9m = self._select_duration_fact(cik10, num_rows, fy_start, fy_end, "9M")
            den_9m = (
                self._select_duration_fact(
                    cik10,
                    den_rows,
                    fy_start,
                    fy_end,
                    "9M",
                    required_accn=num_9m.accn,
                    required_start=num_9m.start,
                    required_end=num_9m.end,
                )
                if num_9m
                else None
            )
            if num_fy and den_fy and num_9m and den_9m:
                q4_num = num_fy.value - num_9m.value
                q4_den = den_fy.value - den_9m.value
                if q4_den != 0:
                    ratio = round((q4_num / q4_den) * 100.0, 4)
                    return XBRLResolution(
                        status="DERIVED_Q4",
                        ticker=ticker,
                        cik=cik10,
                        entity_name=entity_name,
                        sector=sector,
                        metric=metric,
                        fiscal_year=fiscal_year,
                        fiscal_period="Q4",
                        value=ratio,
                        unit="pct",
                        primary_fact=num_fy,
                        component_facts=[num_fy, den_fy, num_9m, den_9m],
                        formula=f"(({num_metric}_FY - {num_metric}_9M) / ({den_metric}_FY - {den_metric}_9M)) * 100",
                        note="Both FY pair and 9M pair verified with identical (accn, start, end).",
                    )
            return XBRLResolution(
                status="NOT_FOUND",
                ticker=ticker,
                cik=cik10,
                entity_name=entity_name,
                sector=sector,
                metric=metric,
                fiscal_year=fiscal_year,
                fiscal_period="Q4",
                value=None,
                unit="pct",
                note="Could not derive Q4 ratio with matched accn/start/end pairs.",
            )

        num_fact = self._select_duration_fact(cik10, num_rows, fy_start, fy_end, period)
        if not num_fact and num_metric == "gross_profit" and sector != "insurance_financial" and not self.has_insurance_claims_tags(facts):
            den_fact_fb = self._select_duration_fact(cik10, den_rows, fy_start, fy_end, period)
            if den_fact_fb and den_fact_fb.value != 0:
                cogs_rows = self._extract_rows_for_metric(facts, "cost_of_revenue")
                cogs_fact = self._select_duration_fact(
                    cik10,
                    cogs_rows,
                    fy_start,
                    fy_end,
                    period,
                    required_accn=den_fact_fb.accn,
                    required_start=den_fact_fb.start,
                    required_end=den_fact_fb.end,
                )
                if cogs_fact is not None:
                    gp_val = den_fact_fb.value - cogs_fact.value
                    ratio = round((gp_val / den_fact_fb.value) * 100.0, 4)
                    return XBRLResolution(
                        status="OK",
                        ticker=ticker,
                        cik=cik10,
                        entity_name=entity_name,
                        sector=sector,
                        metric=metric,
                        fiscal_year=fiscal_year,
                        fiscal_period=period,
                        value=ratio,
                        unit="pct",
                        primary_fact=den_fact_fb,
                        component_facts=[den_fact_fb, cogs_fact],
                        formula="((revenue - cost_of_revenue) / revenue) * 100",
                        note=(
                            f"Derived Gross Margin from {den_fact_fb.tag} - {cogs_fact.tag} "
                            f"(verified identical accn={den_fact_fb.accn}, period={den_fact_fb.start}..{den_fact_fb.end})."
                        ),
                    )
        if not num_fact:
            return XBRLResolution(
                status="NOT_FOUND",
                ticker=ticker,
                cik=cik10,
                entity_name=entity_name,
                sector=sector,
                metric=metric,
                fiscal_year=fiscal_year,
                fiscal_period=period,
                value=None,
                unit="pct",
                note=f"Numerator {num_metric} not found for {fiscal_year} {period}",
            )

        den_fact = self._select_duration_fact(
            cik10,
            den_rows,
            fy_start,
            fy_end,
            period,
            required_accn=num_fact.accn,
            required_start=num_fact.start,
            required_end=num_fact.end,
        )
        if not den_fact or den_fact.value == 0:
            return XBRLResolution(
                status="NOT_FOUND",
                ticker=ticker,
                cik=cik10,
                entity_name=entity_name,
                sector=sector,
                metric=metric,
                fiscal_year=fiscal_year,
                fiscal_period=period,
                value=None,
                unit="pct",
                note=(
                    f"Denominator {den_metric} not found with matching "
                    f"(accn={num_fact.accn}, start={num_fact.start}, end={num_fact.end})"
                ),
            )

        assert num_fact.accn == den_fact.accn, "Accession mismatch in derived ratio"
        assert num_fact.start == den_fact.start, "Start date mismatch in derived ratio"
        assert num_fact.end == den_fact.end, "End date mismatch in derived ratio"

        ratio = round((num_fact.value / den_fact.value) * 100.0, 4)
        return XBRLResolution(
            status="OK",
            ticker=ticker,
            cik=cik10,
            entity_name=entity_name,
            sector=sector,
            metric=metric,
            fiscal_year=fiscal_year,
            fiscal_period=period,
            value=ratio,
            unit="pct",
            primary_fact=num_fact,
            component_facts=[num_fact, den_fact],
            formula=f"({num_metric} / {den_metric}) * 100",
            note=f"Verified identical accn={num_fact.accn}, period={num_fact.start}..{num_fact.end}.",
        )

    @staticmethod
    def _period_end_date(fy_start: date, fy_end: date, period: str) -> date:
        if period in {"FY", "Q4"}:
            return fy_end
        if period == "Q1":
            return fy_start + timedelta(days=90)
        if period in {"Q2", "6M"}:
            return fy_start + timedelta(days=181)
        if period in {"Q3", "9M"}:
            return fy_start + timedelta(days=273)
        return fy_end
