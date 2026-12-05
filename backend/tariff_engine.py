"""Deterministic KERC FY 2026-27 LT-1 tariff engine, checksum gate, and load/creep audits.

Zero AI involvement: all rupee totals, taxes, subsidies, and anomaly triggers
are computed strictly from verified KERC LT-1 rules.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
import math
from typing import Any, Optional

from schemas import (
    AnomalyCard,
    AuditResponse,
    ChecksumResult,
    CreepRequest,
    CreepResponse,
    DueDateCompliance,
    ExtractedBill,
    LoadRightsizing,
    WaterfallItem,
)

# Immutable KERC FY 2026-27 LT-1 Tariff Constants
FIXED_RATE_PER_KW: float = 150.00
ENERGY_RATE_FLAT: float = 5.80
PG_SURCHARGE_RATE: float = 0.35
TAX_RATE_EC_ONLY: float = 0.09
GJ_HARD_CLIFF: float = 200.0
CHECKSUM_TOLERANCE: float = 1.00
NORMAL_CYCLE_MAX_DAYS: int = 31


def unit_bundle_rate(fppca_rate: float) -> float:
    """Return total per-unit variable charge (EC + FPPCA + P&G + 9% EC-only tax)."""
    return ENERGY_RATE_FLAT + fppca_rate + PG_SURCHARGE_RATE + (TAX_RATE_EC_ONLY * ENERGY_RATE_FLAT)


def _expected_ec_tax(bill: ExtractedBill) -> float:
    """Compute expected 9% electricity tax strictly on chargeable Energy Charges."""
    u = bill.billed_units
    e = bill.gj_eligible_units
    if e > 0.0 and u <= e and u <= GJ_HARD_CLIFF:
        chargeable_units = 0.0
    elif e > 0.0 and e < u <= GJ_HARD_CLIFF:
        chargeable_units = u - e
    else:
        chargeable_units = u
    return round(chargeable_units * ENERGY_RATE_FLAT * TAX_RATE_EC_ONLY, 2)


def run_checksum_gate(bill: ExtractedBill) -> ChecksumResult:
    """Verify reading arithmetic and EC-only 9% tax before running tariff audit."""
    computed_units = round((bill.pres_rdg - bill.prev_rdg) * bill.constant, 2)
    units_match = abs(computed_units - bill.billed_units) <= 0.1

    expected_tax = _expected_ec_tax(bill)
    tax_match = abs(bill.printed_tax - expected_tax) <= 0.50

    errors: list[str] = []
    if not units_match:
        if abs(bill.constant - 1.0) < 1e-9:
            errors.append(
                f"OCR mismatch: {bill.pres_rdg:g} - {bill.prev_rdg:g} = {computed_units:g} u, "
                f"but billed consumption is {bill.billed_units:g} u. Apply 1-tap fix."
            )
        else:
            errors.append(
                f"OCR mismatch: ({bill.pres_rdg:g} - {bill.prev_rdg:g}) x {bill.constant:g} = "
                f"{computed_units:g} u, but billed consumption is {bill.billed_units:g} u. Apply 1-tap fix."
            )

    if not tax_match:
        errors.append(
            f"Tax mismatch: printed tax Rs. {bill.printed_tax:.2f} != expected 9% EC-only tax Rs. {expected_tax:.2f}."
        )

    return ChecksumResult(
        passed=units_match and tax_match,
        computed_units=computed_units,
        units_match=units_match,
        tax_match=tax_match,
        errors=errors,
    )


def compute_cliff_jump(
    sanc_load_kw: float,
    gj_eligible_units: float,
    fppca_rate: float,
) -> float:
    """Compute overnight rupee jump from 199 u (GJ excess) to 201 u (GJ cliff breach)."""
    bundle = unit_bundle_rate(fppca_rate)
    cost_199 = round(max(0.0, 199.0 - gj_eligible_units) * bundle, 2)
    cost_201 = round(sanc_load_kw * FIXED_RATE_PER_KW + 201.0 * bundle, 2)
    return round(cost_201 - cost_199, 2)


def _compute_load_rightsizing(
    sanc_load_kw: float,
    recorded_md_kw: float,
    effective_fixed: float,
) -> LoadRightsizing:
    """Detect unused sanctioned load capacity and quantify annual fixed-charge savings."""
    excess_kw = max(0.0, round(sanc_load_kw - math.ceil(max(0.5, recorded_md_kw)), 2))
    over_sanctioned = (excess_kw >= 1.0) and (effective_fixed > 0.0)
    if over_sanctioned:
        annual_savings_min = 1800
        annual_savings_max = int(round(excess_kw * FIXED_RATE_PER_KW * 12))
    else:
        annual_savings_min = 0
        annual_savings_max = 0

    return LoadRightsizing(
        over_sanctioned=over_sanctioned,
        sanc_kw=sanc_load_kw,
        recorded_md_kw=recorded_md_kw,
        excess_kw=excess_kw,
        annual_savings_min=annual_savings_min,
        annual_savings_max=annual_savings_max,
    )


KERC_MIN_CLEAR_DAYS: int = 15


def _parse_bill_date(raw: Optional[str]) -> Optional[date]:
    """Parse ISO or common BESCOM DD/MM/YYYY date strings into a date object."""
    if not raw:
        return None
    cleaned = raw.strip().split(" ")[0]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def check_due_date_compliance(data: ExtractedBill | dict[str, Any]) -> DueDateCompliance:
    """Enforce KERC May 2026 (eff. June 1, 2026) 15-Clear-Day payment-window mandate."""
    bill = data if isinstance(data, ExtractedBill) else ExtractedBill(**data)
    issue_dt = _parse_bill_date(bill.bill_issue_date)
    due_dt = _parse_bill_date(bill.due_date)
    period_end_dt = _parse_bill_date(bill.bill_period_end)
    interest_amt = round(max(0.0, bill.interest_charged), 2)

    if issue_dt is None or due_dt is None:
        return DueDateCompliance(
            status="UNKNOWN",
            bill_issue_date=bill.bill_issue_date,
            printed_due_date=bill.due_date,
            lawful_min_due_date=None,
            payment_window_days=None,
            issue_delay_days=0,
            violation=False,
            contestable_interest_inr=interest_amt,
            explanation="Issue or due date not provided; KERC 15-clear-day check skipped.",
        )

    payment_window_days = (due_dt - issue_dt).days
    lawful_min_due_dt = issue_dt + timedelta(days=KERC_MIN_CLEAR_DAYS)
    lawful_min_due_str = lawful_min_due_dt.isoformat()
    issue_delay_days = max(0, (issue_dt - period_end_dt).days) if period_end_dt else 0

    if payment_window_days <= 0:
        days_past = abs(payment_window_days)
        interest_note = (
            f" Late-payment interest of Rs. {interest_amt:.2f} is contestable for waiver."
            if interest_amt > 0.0
            else ""
        )
        return DueDateCompliance(
            status="ISSUED_AFTER_DUE",
            bill_issue_date=issue_dt.isoformat(),
            printed_due_date=due_dt.isoformat(),
            lawful_min_due_date=lawful_min_due_str,
            payment_window_days=payment_window_days,
            issue_delay_days=issue_delay_days,
            violation=True,
            contestable_interest_inr=interest_amt,
            explanation=(
                f"Critical KERC June 1, 2026 violation: bill issued on {issue_dt.isoformat()} "
                f"({days_past} day(s) {'on/after' if days_past == 0 else 'after'} printed due date "
                f"{due_dt.isoformat()}). Lawful minimum due date is {lawful_min_due_str} "
                f"(15 clear days from issue).{interest_note}"
            ),
        )

    if payment_window_days < KERC_MIN_CLEAR_DAYS:
        shortfall = KERC_MIN_CLEAR_DAYS - payment_window_days
        interest_note = (
            f" Late-payment interest of Rs. {interest_amt:.2f} is contestable for waiver."
            if interest_amt > 0.0
            else ""
        )
        return DueDateCompliance(
            status="SHORT_WINDOW",
            bill_issue_date=issue_dt.isoformat(),
            printed_due_date=due_dt.isoformat(),
            lawful_min_due_date=lawful_min_due_str,
            payment_window_days=payment_window_days,
            issue_delay_days=issue_delay_days,
            violation=True,
            contestable_interest_inr=interest_amt,
            explanation=(
                f"KERC June 1, 2026 violation: only {payment_window_days} clear day(s) granted "
                f"({shortfall} day(s) short of mandatory 15 clear days from issue {issue_dt.isoformat()}). "
                f"Lawful minimum due date is {lawful_min_due_str}.{interest_note}"
            ),
        )

    return DueDateCompliance(
        status="COMPLIANT",
        bill_issue_date=issue_dt.isoformat(),
        printed_due_date=due_dt.isoformat(),
        lawful_min_due_date=lawful_min_due_str,
        payment_window_days=payment_window_days,
        issue_delay_days=issue_delay_days,
        violation=False,
        contestable_interest_inr=0.0,
        explanation=(
            f"Compliant with KERC June 1, 2026 order ({payment_window_days} clear days from "
            f"issue date {issue_dt.isoformat()} to due date {due_dt.isoformat()})."
        ),
    )


def _build_aee_copy_text(
    bill: ExtractedBill,
    reconciled_total: float,
    triggers: list[str],
    due_date_audit: Optional[DueDateCompliance] = None,
) -> str:
    """Format an evidence-backed AEE representation citing Sec 56(1) Proviso and KERC orders."""
    reason_lines = "; ".join(triggers)
    kerc_due_clause = ""
    if due_date_audit and due_date_audit.violation:
        interest_clause = (
            f" Requesting waiver of Rs. {due_date_audit.contestable_interest_inr:.2f} late-payment interest."
            if due_date_audit.contestable_interest_inr > 0.0
            else ""
        )
        kerc_due_clause = (
            f"\nRegulatory Mandate: KERC Order (May 2026, effective June 1, 2026) mandates at least "
            f"15 clear days from actual bill issuance ({due_date_audit.bill_issue_date}). "
            f"Corrected lawful due date: {due_date_audit.lawful_min_due_date} "
            f"(printed: {due_date_audit.printed_due_date}).{interest_clause}"
        )

    return (
        "To: The Assistant Executive Engineer (AEE), BESCOM Sub-Division\n"
        f"Subject: Request for LT-1 Bill Verification ({bill.cycle_days}-Day Cycle)\n"
        f"Readings: {bill.billed_units:g} u billed across {bill.cycle_days} days | "
        f"Printed Net: Rs. {bill.printed_net_payable:,.2f} | "
        f"Recomputed KERC LT-1: Rs. {reconciled_total:,.2f}\n"
        f"Flagged Reason: {reason_lines}{kerc_due_clause}\n"
        "Note: Submitting under Electricity Act, 2003 Sec 56(1) Proviso ('Pay Under Protest' / "
        "15 clear days' written notice before disconnection) pending formal BESCOM / CGRF review "
        "(arithmetic audit aid only, not legal advice)."
    )


def audit_bescom_bill(bill: ExtractedBill) -> AuditResponse:
    """Run checksum gate, KERC LT-1 demand math, due-date guard, load audit, and conditional AEE card."""
    due_date_audit = check_due_date_compliance(bill)
    checksum = run_checksum_gate(bill)
    if not checksum.passed:
        return AuditResponse(
            status="CHECKSUM_FAILED",
            reconciled_total=None,
            printed_net_payable=round(bill.printed_net_payable, 2),
            delta_rupees=0.0,
            is_credit_balance=bill.printed_net_payable < 0.0,
            cliff_breached=False,
            waterfall=[],
            load_rightsizing=LoadRightsizing(
                over_sanctioned=False,
                sanc_kw=bill.sanc_load_kw,
                recorded_md_kw=bill.recorded_md_kw,
                excess_kw=0.0,
                annual_savings_min=0,
                annual_savings_max=0,
            ),
            anomaly_card=AnomalyCard(
                unlocked=False,
                triggers=checksum.errors,
                aee_copy_text=None,
            ),
            due_date_audit=due_date_audit,
        )

    u = bill.billed_units
    e = bill.gj_eligible_units
    l_kw = bill.sanc_load_kw
    bundle = unit_bundle_rate(bill.fppca_rate)

    if e > 0.0 and u <= e and u <= GJ_HARD_CLIFF:
        effective_fixed = 0.00
        effective_usage = 0.00
        cur_demand = 0.00
    elif e > 0.0 and e < u <= GJ_HARD_CLIFF:
        effective_fixed = 0.00
        effective_usage = round((u - e) * bundle, 2)
        cur_demand = effective_usage
    else:
        effective_fixed = round(l_kw * FIXED_RATE_PER_KW, 2)
        effective_usage = round(u * bundle, 2)
        cur_demand = round(effective_fixed + effective_usage, 2)

    true_up_total = round(bill.fy25_true_up_ec + bill.fy25_true_up_tax, 2)
    reconciled_total = round(
        cur_demand + true_up_total + bill.arrears + bill.iod_credit + bill.interest_charged,
        2,
    )
    delta_rupees = round(abs(bill.printed_net_payable - reconciled_total), 2)
    is_credit_balance = (reconciled_total < 0.0) or (bill.printed_net_payable < 0.0)
    cliff_breached = (e > 0.0) and (u > GJ_HARD_CLIFF)

    gross_total = effective_fixed + true_up_total + effective_usage
    if gross_total > 0.0:
        pct_fixed = round((effective_fixed / gross_total) * 100.0, 1)
        pct_true_up = round((true_up_total / gross_total) * 100.0, 1)
        pct_usage = round((effective_usage / gross_total) * 100.0, 1)
    else:
        pct_fixed = pct_true_up = pct_usage = 0.0

    waterfall = [
        WaterfallItem(key="fixed_charge", amount=effective_fixed, pct=pct_fixed, color="crimson"),
        WaterfallItem(key="true_up", amount=true_up_total, pct=pct_true_up, color="amber"),
        WaterfallItem(key="actual_usage", amount=effective_usage, pct=pct_usage, color="teal"),
    ]

    load_rightsizing = _compute_load_rightsizing(
        sanc_load_kw=l_kw,
        recorded_md_kw=bill.recorded_md_kw,
        effective_fixed=effective_fixed,
    )

    triggers: list[str] = []
    if delta_rupees > CHECKSUM_TOLERANCE:
        triggers.append(
            f"Overbilling discrepancy of Rs. {delta_rupees:.2f} (> Rs. 1.00 tolerance): "
            f"printed Rs. {bill.printed_net_payable:.2f} vs KERC LT-1 Rs. {reconciled_total:.2f}."
        )
    if (bill.cycle_days > NORMAL_CYCLE_MAX_DAYS) and (
        cliff_breached or (e > 0.0 and u > e)
    ):
        triggers.append(
            f"Delayed {bill.cycle_days}-day billing cycle (>31 days) pushed usage past "
            f"Gruha Jyothi {'200-unit cliff' if cliff_breached else 'eligible cap'}."
        )
    if bill.is_estimated_bill:
        triggers.append(
            "Door-lock / estimated billing detected; actual meter reading audit required."
        )
    if due_date_audit.violation:
        triggers.append(due_date_audit.explanation)

    if triggers:
        status = "FLAGGED"
        anomaly_card = AnomalyCard(
            unlocked=True,
            triggers=triggers,
            aee_copy_text=_build_aee_copy_text(bill, reconciled_total, triggers, due_date_audit),
        )
    else:
        status = "VALID"
        anomaly_card = AnomalyCard(unlocked=False, triggers=[], aee_copy_text=None)

    return AuditResponse(
        status=status,
        reconciled_total=reconciled_total,
        printed_net_payable=round(bill.printed_net_payable, 2),
        delta_rupees=delta_rupees,
        is_credit_balance=is_credit_balance,
        cliff_breached=cliff_breached,
        waterfall=waterfall,
        load_rightsizing=load_rightsizing,
        anomaly_card=anomaly_card,
        due_date_audit=due_date_audit,
    )


def analyze_creep(req: CreepRequest) -> CreepResponse:
    """Compute hourly phantom draw, 30-day projected waste, and severity band."""
    hourly_kwh = round(max(0.0, req.reading_2 - req.reading_1) / max(0.1, req.hours_elapsed), 3)
    monthly_phantom_units = round(hourly_kwh * 24.0 * 30.0, 1)
    monthly_cost_inr = round(monthly_phantom_units * unit_bundle_rate(req.fppca_rate), 2)

    if hourly_kwh < 0.15:
        severity = "NORMAL"
    elif hourly_kwh <= 0.40:
        severity = "ELEVATED"
    else:
        severity = "SEVERE"

    return CreepResponse(
        hourly_kwh=hourly_kwh,
        monthly_phantom_units=monthly_phantom_units,
        monthly_cost_inr=monthly_cost_inr,
        severity=severity,
    )
