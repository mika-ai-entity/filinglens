"""1M-Context Cross-Slide Reg G Reconciliation Auditor.

Verifies quantitative claims extracted across an entire multi-slide investor presentation against
live SEC EDGAR XBRL filings AND cross-slide GAAP-to-Non-GAAP reconciliation bridges.
Never falsely flags compliant Non-GAAP slides as DISCREPANCY due to small footnotes.
"""

from __future__ import annotations

import re

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from filinglens.xbrl_engine import SECEdgarXBRLEngine, XBRLResolution, normalize_numeric_value


@dataclass
class SlideClaim:
    claim_id: str
    slide_number: int
    ticker: str
    metric: str
    fiscal_year: int
    fiscal_period: str  # "FY", "Q1", "Q2", "Q3", "Q4"
    claimed_raw: Any
    unit_hint: Optional[str] = None
    basis: str = "GAAP"  # "GAAP", "Non-GAAP", or "Unknown"
    source_quote: str = ""
    gaap_prominent_on_slide: bool = True
    rounding_display_scale: Optional[str] = None  # "billions", "millions", "pct_1dp", None


@dataclass
class ReconciliationBridge:
    bridge_id: str
    appendix_slide_number: int
    ticker: str
    metric: str
    fiscal_year: int
    fiscal_period: str
    gaap_raw: Any
    non_gaap_raw: Any
    unit_hint: Optional[str] = None
    adjustments: List[Dict[str, Any]] = field(default_factory=list)
    note: str = ""


@dataclass
class AuditedClaimResult:
    claim_id: str
    slide_number: int
    ticker: str
    metric: str
    fiscal_year: int
    fiscal_period: str
    basis: str
    verdict: str
    claimed_raw: Any
    claimed_value: float
    claimed_unit: str
    xbrl_value: Optional[float]
    xbrl_unit: str
    delta_abs: Optional[float]
    delta_pct: Optional[float]
    xbrl_status: str
    xbrl_tag: Optional[str]
    xbrl_accn: Optional[str]
    xbrl_sec_url: Optional[str]
    xbrl_formula: Optional[str]
    reg_g_bridge_slide: Optional[int] = None
    reg_g_gaap_prominent: Optional[bool] = None
    reg_g_adjustments: List[Dict[str, Any]] = field(default_factory=list)
    source_quote: str = ""
    explanation: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)



def _period_rank(fy: int, fp: str) -> tuple[int, int]:
    order = {"Q1": 1, "Q2": 2, "Q3": 3, "Q4": 4, "FY": 4}
    return (int(fy), order.get(str(fp).upper(), 4))


class RegGDeckAuditor:
    """Audits multi-slide claims against live SEC EDGAR XBRL and cross-slide Reg G bridges."""

    def __init__(self, xbrl_engine: SECEdgarXBRLEngine) -> None:
        self.xbrl = xbrl_engine

    @staticmethod
    def _displayed_half_ulp(
        claimed_raw: Optional[str],
        unit: str,
        rounding_scale: Optional[str],
    ) -> Optional[float]:
        """Compute half of the last displayed unit (source precision) from claimed_raw."""
        if not claimed_raw:
            return None
        s = str(claimed_raw).strip()
        m = re.search(r"(\d[\d,]*)(?:\.(\d+))?\s*([BMK%]?)", s, re.I)
        if not m:
            return None
        dec = len(m.group(2)) if m.group(2) else 0
        suf = (m.group(3) or "").upper()
        mult = 1.0
        if unit not in {"pct", "USD/shares"}:
            if suf == "B" or (not suf and rounding_scale == "billions"):
                mult = 1e9
            elif suf == "M" or (not suf and rounding_scale == "millions"):
                mult = 1e6
            elif suf == "K":
                mult = 1e3
        return 0.5 * (10.0 ** (-dec)) * mult

    @staticmethod
    def _within_rounding(
        claimed: float,
        xbrl_val: float,
        unit: str,
        rounding_scale: Optional[str],
        claimed_raw: Optional[str] = None,
    ) -> Tuple[bool, bool]:
        diff = abs(claimed - xbrl_val)
        half_ulp = RegGDeckAuditor._displayed_half_ulp(claimed_raw, unit, rounding_scale)

        if unit == "pct":
            if diff <= 0.055:
                return True, True
            tol = max(half_ulp * 1.15, 0.06) if half_ulp is not None else 0.10
            if diff <= tol:
                return False, True
            return False, False

        if unit == "USD/shares":
            if diff <= 0.006:
                return True, True
            tol = max(half_ulp * 1.25, 0.011) if half_ulp is not None else 0.015
            if diff <= tol:
                return False, True
            return False, False

        denom = max(abs(xbrl_val), 1.0)
        rel = diff / denom
        if rel <= 0.0005:
            return True, True
        if half_ulp is not None:
            # Honor true displayed precision (half of last displayed digit + tiny float/rounding slack)
            if diff <= half_ulp * 1.15 + 1e-6:
                return False, True
            return False, False
        if rounding_scale == "billions" and diff <= 0.055e9:
            return False, True
        if rounding_scale == "millions" and diff <= 0.55e6:
            return False, True
        if rel <= 0.002:
            return False, True
        return False, False

    def _find_bridge(
        self,
        claim: SlideClaim,
        bridges: List[ReconciliationBridge],
    ) -> Optional[ReconciliationBridge]:
        matches = [
            b for b in bridges
            if (
                b.ticker.upper() == claim.ticker.upper()
                and b.metric == claim.metric
                and b.fiscal_year == claim.fiscal_year
                and b.fiscal_period.upper() == claim.fiscal_period.upper()
            )
        ]
        if not matches:
            return None
        if len(matches) == 1:
            return matches[0]
        try:
            c_val, _ = normalize_numeric_value(claim.claimed_raw, claim.unit_hint)
            def _dist(b: ReconciliationBridge) -> float:
                try:
                    bv, _ = normalize_numeric_value(b.non_gaap_raw, b.unit_hint or claim.unit_hint)
                    return abs(bv - c_val)
                except Exception:
                    return float("inf")
            return min(matches, key=_dist)
        except Exception:
            return matches[0]

    def audit_deck(
        self,
        claims: List[SlideClaim],
        bridges: Optional[List[ReconciliationBridge]] = None,
    ) -> List[AuditedClaimResult]:
        bridge_list = bridges or []
        results: List[AuditedClaimResult] = []

        for c in claims:
            claimed_val, claimed_unit = normalize_numeric_value(c.claimed_raw, c.unit_hint)
            res: XBRLResolution = self.xbrl.resolve_metric(
                ticker=c.ticker,
                metric=c.metric,
                fiscal_year=c.fiscal_year,
                fiscal_period=c.fiscal_period,
            )

            tag = res.primary_fact.tag if res.primary_fact else None
            accn = res.primary_fact.accn if res.primary_fact else None
            sec_url = res.primary_fact.sec_url if res.primary_fact else None

            if res.status == "NOT_APPLICABLE_FOR_SECTOR":
                results.append(
                    AuditedClaimResult(
                        claim_id=c.claim_id,
                        slide_number=c.slide_number,
                        ticker=c.ticker,
                        metric=c.metric,
                        fiscal_year=c.fiscal_year,
                        fiscal_period=c.fiscal_period,
                        basis=c.basis,
                        verdict="NOT_APPLICABLE_FOR_SECTOR",
                        claimed_raw=c.claimed_raw,
                        claimed_value=claimed_val,
                        claimed_unit=claimed_unit,
                        xbrl_value=None,
                        xbrl_unit="N/A",
                        delta_abs=None,
                        delta_pct=None,
                        xbrl_status=res.status,
                        xbrl_tag=None,
                        xbrl_accn=None,
                        xbrl_sec_url=None,
                        xbrl_formula=None,
                        source_quote=c.source_quote,
                        explanation=res.note,
                    )
                )
                continue

            if res.value is None:
                # Check whether the claimed period is newer than the issuer's latest filed 10-Q/10-K XBRL
                verdict_missing = "UNVERIFIABLE"
                expl_missing = res.note
                sec_url_missing = sec_url
                accn_missing = accn
                try:
                    latest_fy, latest_fp = self.xbrl.get_latest_reported_period(c.ticker, prefer="latest")
                    if _period_rank(c.fiscal_year, c.fiscal_period) > _period_rank(latest_fy, latest_fp):
                        verdict_missing = "PRELIMINARY_AWAITING_FILING"
                        newer_8k = self.xbrl.get_newer_8k_release(c.ticker)
                        await_form = "10-K" if str(c.fiscal_period).upper() in {"Q4", "FY"} else "10-Q"
                        if newer_8k:
                            expl_missing = (
                                f"Preliminary — claimed FY{str(c.fiscal_year)[-2:]} {c.fiscal_period} is newer than latest filed "
                                f"SEC XBRL period (FY{str(latest_fy)[-2:]} {latest_fp}). Form {newer_8k['form']} (Item 2.02) "
                                f"filed {newer_8k['filing_date']}; awaiting {await_form} XBRL filing for tie-out."
                            )
                            sec_url_missing = newer_8k.get("url") or sec_url
                            accn_missing = newer_8k.get("accession_number") or accn
                        else:
                            expl_missing = (
                                f"Preliminary — claimed FY{str(c.fiscal_year)[-2:]} {c.fiscal_period} is newer than latest filed "
                                f"SEC XBRL period (FY{str(latest_fy)[-2:]} {latest_fp}); awaiting {await_form} XBRL filing."
                            )
                except Exception:
                    pass
                results.append(
                    AuditedClaimResult(
                        claim_id=c.claim_id,
                        slide_number=c.slide_number,
                        ticker=c.ticker,
                        metric=c.metric,
                        fiscal_year=c.fiscal_year,
                        fiscal_period=c.fiscal_period,
                        basis=c.basis,
                        verdict=verdict_missing,
                        claimed_raw=c.claimed_raw,
                        claimed_value=claimed_val,
                        claimed_unit=claimed_unit,
                        xbrl_value=None,
                        xbrl_unit=res.unit,
                        delta_abs=None,
                        delta_pct=None,
                        xbrl_status=res.status,
                        xbrl_tag=tag,
                        xbrl_accn=accn_missing,
                        xbrl_sec_url=sec_url_missing,
                        xbrl_formula=res.formula,
                        source_quote=c.source_quote,
                        explanation=expl_missing,
                    )
                )
                continue

            xbrl_val = float(res.value)
            delta_abs = round(claimed_val - xbrl_val, 4)
            delta_pct = round((delta_abs / abs(xbrl_val)) * 100.0, 4) if xbrl_val != 0 else 0.0

            is_exact, is_rounded = self._within_rounding(
                claimed_val, xbrl_val, res.unit, c.rounding_display_scale, c.claimed_raw
            )

            bridge = self._find_bridge(c, bridge_list)

            if c.basis.lower() == "non-gaap" or (
                c.basis.lower() == "unknown" and not is_rounded and bridge is not None
            ):
                if bridge is None:
                    results.append(
                        AuditedClaimResult(
                            claim_id=c.claim_id,
                            slide_number=c.slide_number,
                            ticker=c.ticker,
                            metric=c.metric,
                            fiscal_year=c.fiscal_year,
                            fiscal_period=c.fiscal_period,
                            basis="Non-GAAP",
                            verdict="NON_GAAP_UNRECONCILED_GAP",
                            claimed_raw=c.claimed_raw,
                            claimed_value=claimed_val,
                            claimed_unit=claimed_unit,
                            xbrl_value=xbrl_val,
                            xbrl_unit=res.unit,
                            delta_abs=delta_abs,
                            delta_pct=delta_pct,
                            xbrl_status=res.status,
                            xbrl_tag=tag,
                            xbrl_accn=accn,
                            xbrl_sec_url=sec_url,
                            xbrl_formula=res.formula,
                            reg_g_gaap_prominent=c.gaap_prominent_on_slide,
                            source_quote=c.source_quote,
                            explanation=(
                                (
                                    f"Non-GAAP {c.metric.replace('_', ' ')} differs from Derived XBRL (OCF − CapEx = {xbrl_val:g}) by {delta_pct:+.2f}%, "
                                    f"and no GAAP Operating Cash Flow reconciliation bridge was found in the deck."
                                )
                                if c.metric in {"free_cash_flow", "adjusted_free_cash_flow"} else
                                (
                                    f"Non-GAAP claim differs from SEC XBRL GAAP ({xbrl_val:g}) by {delta_pct:+.2f}%, "
                                    f"and no GAAP-to-Non-GAAP reconciliation bridge was found in the deck."
                                )
                            ),
                        )
                    )
                    continue

                def _fmt_money(v: float, unit: str) -> str:
                    sign = "-" if v < 0 else ""
                    a = abs(v)
                    if unit == "pct":
                        return f"{sign}{a:.2f}%"
                    if unit == "USD/shares":
                        return f"{sign}${a:,.2f}"
                    if a >= 1e6:
                        return f"{sign}${a / 1e6:,.1f}M"
                    return f"{sign}${a:,.0f}"

                b_gaap, _ = normalize_numeric_value(bridge.gaap_raw, bridge.unit_hint or c.unit_hint)
                b_nongaap, _ = normalize_numeric_value(bridge.non_gaap_raw, bridge.unit_hint or c.unit_hint)
                adj_sum = 0.0
                norm_adjs: List[Dict[str, Any]] = []
                for adj in bridge.adjustments:
                    av, au = normalize_numeric_value(adj["amount_raw"], bridge.unit_hint or c.unit_hint)
                    adj_sum += av
                    norm_adjs.append({"label": adj["label"], "amount": av, "unit": au})

                gaap_anchor_label = "GAAP"
                gaap_ties_xbrl = False
                if c.metric in {"free_cash_flow", "adjusted_free_cash_flow"}:
                    ocf_res = self.xbrl.resolve_metric(
                        ticker=c.ticker,
                        metric="operating_cash_flow",
                        fiscal_year=c.fiscal_year,
                        fiscal_period=c.fiscal_period,
                    )
                    if ocf_res.value is not None:
                        _, ocf_ties = self._within_rounding(
                            b_gaap, float(ocf_res.value), ocf_res.unit, c.rounding_display_scale, bridge.gaap_raw
                        )
                        if ocf_ties:
                            gaap_ties_xbrl = True
                            gaap_anchor_label = "GAAP Operating Cash Flow"
                    tag = "Derived XBRL (OCF − CapEx)"
                if not gaap_ties_xbrl:
                    _, gaap_ties_xbrl = self._within_rounding(
                        b_gaap, xbrl_val, res.unit, c.rounding_display_scale, bridge.gaap_raw
                    )
                _, bridge_ties_nongaap = self._within_rounding(
                    b_gaap + adj_sum, b_nongaap, res.unit, c.rounding_display_scale, bridge.non_gaap_raw
                )
                _, claim_ties_bridge = self._within_rounding(
                    claimed_val, b_nongaap, res.unit, c.rounding_display_scale, c.claimed_raw
                )

                if gaap_ties_xbrl and bridge_ties_nongaap and claim_ties_bridge:
                    prom_note = (
                        "Reconciliation tied out; GAAP anchor verified with equal/greater prominence."
                        if c.gaap_prominent_on_slide
                        else "WARNING: Non-GAAP headline lacks equal-prominence GAAP figure on same slide (Reg G prominence check)."
                    )
                    verdict = "VERIFIED_NON_GAAP_RECONCILED"
                    if norm_adjs:
                        adj_parts = []
                        for a in norm_adjs:
                            sign = "−" if a["amount"] < 0 else "+"
                            lbl = a["label"].replace("Less: ", "").replace("Add back: ", "")
                            adj_parts.append(f"{sign} {lbl} {_fmt_money(abs(a['amount']), res.unit)}")
                        bridge_str = f"{gaap_anchor_label} {_fmt_money(b_gaap, res.unit)} {' '.join(adj_parts)} = {_fmt_money(b_nongaap, res.unit)}"
                    else:
                        bridge_str = f"{gaap_anchor_label} {_fmt_money(b_gaap, res.unit)} = {_fmt_money(b_nongaap, res.unit)}"
                    expl = (
                        f"Reconciled to Slide {bridge.appendix_slide_number} bridge: "
                        f"{bridge_str} ({gaap_anchor_label} verified vs SEC XBRL). {prom_note}"
                    )
                else:
                    verdict = "NON_GAAP_UNRECONCILED_GAP"
                    expl = (
                        f"Bridge on Slide {bridge.appendix_slide_number} failed tie-out "
                        f"(gaap_ties_xbrl={gaap_ties_xbrl}, bridge_ties_nongaap={bridge_ties_nongaap}, claim_ties_bridge={claim_ties_bridge})."
                    )

                results.append(
                    AuditedClaimResult(
                        claim_id=c.claim_id,
                        slide_number=c.slide_number,
                        ticker=c.ticker,
                        metric=c.metric,
                        fiscal_year=c.fiscal_year,
                        fiscal_period=c.fiscal_period,
                        basis="Non-GAAP",
                        verdict=verdict,
                        claimed_raw=c.claimed_raw,
                        claimed_value=claimed_val,
                        claimed_unit=claimed_unit,
                        xbrl_value=xbrl_val,
                        xbrl_unit=res.unit,
                        delta_abs=delta_abs,
                        delta_pct=delta_pct,
                        xbrl_status=res.status,
                        xbrl_tag=tag,
                        xbrl_accn=accn,
                        xbrl_sec_url=sec_url,
                        xbrl_formula=res.formula,
                        reg_g_bridge_slide=bridge.appendix_slide_number,
                        reg_g_gaap_prominent=c.gaap_prominent_on_slide,
                        reg_g_adjustments=norm_adjs,
                        source_quote=c.source_quote,
                        explanation=expl,
                    )
                )
                continue

            if is_exact:
                verdict = "VERIFIED_GAAP"
                expl = f"Exact match to live SEC EDGAR XBRL ({tag}, accn {accn})."
            elif is_rounded:
                verdict = "VERIFIED_GAAP_ROUNDED"
                expl = (
                    f"Matches live SEC EDGAR XBRL within display rounding "
                    f"({delta_pct:+.3f}%, {tag}, accn {accn})."
                )
            else:
                verdict = "DISCREPANCY"
                expl = (
                    f"Material variance of {delta_pct:+.2f}% ({delta_abs:+g}) vs SEC EDGAR XBRL "
                    f"({tag}, accn {accn})."
                )

            results.append(
                AuditedClaimResult(
                    claim_id=c.claim_id,
                    slide_number=c.slide_number,
                    ticker=c.ticker,
                    metric=c.metric,
                    fiscal_year=c.fiscal_year,
                    fiscal_period=c.fiscal_period,
                    basis=c.basis,
                    verdict=verdict,
                    claimed_raw=c.claimed_raw,
                    claimed_value=claimed_val,
                    claimed_unit=claimed_unit,
                    xbrl_value=xbrl_val,
                    xbrl_unit=res.unit,
                    delta_abs=delta_abs,
                    delta_pct=delta_pct,
                    xbrl_status=res.status,
                    xbrl_tag=tag,
                    xbrl_accn=accn,
                    xbrl_sec_url=sec_url,
                    xbrl_formula=res.formula,
                    source_quote=c.source_quote,
                    explanation=expl,
                )
            )

        return results
