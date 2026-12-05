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
    BillLineItem,
    ChecksumResult,
    CreepRequest,
    CreepResponse,
    DueDateCompliance,
    ExtractedBill,
    LoadRightsizing,
    ResponsibilityItem,
    ResponsibilitySummary,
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


def _build_line_items(
    bill: ExtractedBill,
    checksum: ChecksumResult,
    due_date_audit: DueDateCompliance,
    load_rightsizing: LoadRightsizing,
    *,
    effective_fixed: float,
    reconciled_total: Optional[float],
    delta_rupees: float,
    cliff_breached: bool,
    delayed_breach: bool,
) -> list[BillLineItem]:
    """Build deterministic EN/KN line-by-line bill ledger highlighting any offending row."""
    u = bill.billed_units
    e = bill.gj_eligible_units
    l_kw = bill.sanc_load_kw
    bundle = unit_bundle_rate(bill.fppca_rate)

    if e > 0.0 and u <= e and u <= GJ_HARD_CLIFF:
        chargeable_u = 0.0
        gj_saved = round(l_kw * FIXED_RATE_PER_KW + u * bundle, 2)
        gj_formula = f"Sub-Total-2 waives 100% of {u:g} u + Fixed (≤ {e:g} u cap)"
    elif e > 0.0 and e < u <= GJ_HARD_CLIFF:
        chargeable_u = max(0.0, u - e)
        gj_saved = round(l_kw * FIXED_RATE_PER_KW + e * bundle, 2)
        gj_formula = f"Sub-Total-2 waives Fixed + {e:g} u cap (pay {chargeable_u:g} u excess)"
    else:
        chargeable_u = u
        gj_saved = 0.0
        gj_formula = (
            "Reset to ₹0.00 (> 200 u Gruha Jyothi cliff)"
            if cliff_breached
            else "Non-Gruha Jyothi (0 u cap)"
        )

    ec_amt = round(chargeable_u * ENERGY_RATE_FLAT, 2)
    fppca_amt = round(chargeable_u * bill.fppca_rate, 2)
    pg_amt = round(chargeable_u * PG_SURCHARGE_RATE, 2)
    expected_tax = _expected_ec_tax(bill)
    tax_diff = round(abs(bill.printed_tax - expected_tax), 2)
    true_up_total = round(bill.fy25_true_up_ec + bill.fy25_true_up_tax, 2)

    units_diff = round(abs(checksum.computed_units - u), 2)
    units_error = (not checksum.units_match) or bill.is_estimated_bill or delayed_breach
    units_status: str = (
        "ERROR_BESCOM"
        if units_error
        else ("ACTION_USER" if (cliff_breached and bill.cycle_days <= NORMAL_CYCLE_MAX_DAYS) else "OK")
    )
    units_owner: str = (
        "BESCOM"
        if units_error
        else ("USER" if (cliff_breached and bill.cycle_days <= NORMAL_CYCLE_MAX_DAYS) else "OK")
    )

    fixed_waived = (e > 0.0) and (u <= GJ_HARD_CLIFF)
    fixed_formula = (
        f"{l_kw:g} kW × ₹{FIXED_RATE_PER_KW:.2f} (waived under GJ ≤ 200 u)"
        if fixed_waived
        else f"{l_kw:g} kW × ₹{FIXED_RATE_PER_KW:.2f}"
    )
    fixed_status = "ACTION_USER" if load_rightsizing.over_sanctioned else "OK"
    fixed_owner = "USER" if load_rightsizing.over_sanctioned else "OK"

    if due_date_audit.status == "UNKNOWN":
        due_formula = "Issue / Due date not provided"
        due_status = "OK"
        due_owner = "OK"
    elif due_date_audit.violation:
        due_formula = (
            f"Issued {due_date_audit.bill_issue_date} → Due {due_date_audit.printed_due_date} "
            f"({due_date_audit.payment_window_days}d < 15d; lawful {due_date_audit.lawful_min_due_date})"
        )
        due_status = "ERROR_BESCOM"
        due_owner = "BESCOM"
    else:
        due_formula = (
            f"Issued {due_date_audit.bill_issue_date} → Due {due_date_audit.printed_due_date} "
            f"({due_date_audit.payment_window_days} clear days ≥ 15d)"
        )
        due_status = "OK"
        due_owner = "OK"

    net_error = (not checksum.passed) or (delta_rupees > CHECKSUM_TOLERANCE)

    return [
        BillLineItem(
            code="meter_units",
            label_en="Meter Units Consumed",
            label_kn="ಮೀಟರ್ ಬಳಕೆ ಯೂನಿಟ್",
            formula_shown=(
                f"{bill.pres_rdg:g} - {bill.prev_rdg:g} = {checksum.computed_units:g} u"
                if abs(bill.constant - 1.0) < 1e-9
                else f"({bill.pres_rdg:g} - {bill.prev_rdg:g}) × {bill.constant:g} = {checksum.computed_units:g} u"
            ),
            expected_amount=checksum.computed_units,
            printed_amount=round(u, 2),
            diff_amount=units_diff,
            status=units_status,  # type: ignore[arg-type]
            owner=units_owner,  # type: ignore[arg-type]
            meaning_en="Total electricity units (kWh) your meter recorded this cycle.",
            meaning_kn="ಈ ತಿಂಗಳು ಮೀಟರ್‌ನಲ್ಲಿ ದಾಖಲಾದ ಒಟ್ಟು ವಿದ್ಯುತ್ ಯೂನಿಟ್‌ಗಳು.",
        ),
        BillLineItem(
            code="fixed_charge",
            label_en="Fixed Load Charge",
            label_kn="ನಿಗದಿತ ಲೋಡ್ ಶುಲ್ಕ",
            formula_shown=fixed_formula,
            expected_amount=effective_fixed,
            printed_amount=None,
            diff_amount=0.0,
            status=fixed_status,  # type: ignore[arg-type]
            owner=fixed_owner,  # type: ignore[arg-type]
            meaning_en="Monthly fee for your sanctioned load capacity—charged even at 0 units (waived under Gruha Jyothi ≤ 200 u).",
            meaning_kn="ಮಂಜೂರಾದ ಲೋಡ್‌ಗೆ ಮಾಸಿಕ ನಿಗದಿತ ಶುಲ್ಕ (ಗೃಹ ಜ್ಯೋತಿ ≤200 u ಇದ್ದರೆ ಮನ್ನಾ).",
        ),
        BillLineItem(
            code="energy_charge",
            label_en="Energy Charge (EC)",
            label_kn="ವಿದ್ಯುತ್ ಶುಲ್ಕ (EC)",
            formula_shown=f"{chargeable_u:g} u × ₹{ENERGY_RATE_FLAT:.2f}/u",
            expected_amount=ec_amt,
            printed_amount=None,
            diff_amount=0.0,
            status="OK",
            owner="OK",
            meaning_en="Base cost of actual electricity consumed at KERC's flat LT-1 rate.",
            meaning_kn="ಬಳಸಿದ ವಿದ್ಯುತ್‌ಗೆ KERC ನಿಗದಿಪಡಿಸಿದ ಮೂಲ ಶುಲ್ಕ (₹5.80/ಯೂನಿಟ್).",
        ),
        BillLineItem(
            code="fppca",
            label_en="FPPCA (Fuel Adjustment)",
            label_kn="ಇಂಧನ ಹೊಂದಾಣಿಕೆ (FPPCA)",
            formula_shown=f"{chargeable_u:g} u × ₹{bill.fppca_rate:.2f}/u",
            expected_amount=fppca_amt,
            printed_amount=None,
            diff_amount=0.0,
            status="POLICY_INFO" if fppca_amt != 0.0 else "OK",
            owner="KERC_POLICY" if fppca_amt != 0.0 else "OK",
            meaning_en="Monthly fuel & power purchase cost adjustment set by KERC.",
            meaning_kn="ಇಂಧನ ಮತ್ತು ವಿದ್ಯುತ್ ಖರೀದಿ ವೆಚ್ಚದ ಮಾಸಿಕ ಹೊಂದಾಣಿಕೆ (FPPCA).",
        ),
        BillLineItem(
            code="pg_surcharge",
            label_en="P&G Surcharge (GOK)",
            label_kn="ಪಿಂಚಣಿ ಮತ್ತು ಗ್ರಾಚ್ಯುಟಿ ಶುಲ್ಕ",
            formula_shown=f"{chargeable_u:g} u × ₹{PG_SURCHARGE_RATE:.2f}/u",
            expected_amount=pg_amt,
            printed_amount=None,
            diff_amount=0.0,
            status="POLICY_INFO" if pg_amt != 0.0 else "OK",
            owner="KERC_POLICY" if pg_amt != 0.0 else "OK",
            meaning_en="Government of Karnataka Pension & Gratuity surcharge per unit.",
            meaning_kn="ಕರ್ನಾಟಕ ಸರ್ಕಾರದ ಪಿಂಚಣಿ ಮತ್ತು ಗ್ರಾಚ್ಯುಟಿ ಶುಲ್ಕ (₹0.35/ಯೂನಿಟ್).",
        ),
        BillLineItem(
            code="electricity_tax",
            label_en="Electricity Tax (9%)",
            label_kn="ವಿದ್ಯುತ್ ತೆರಿಗೆ (9%)",
            formula_shown=f"9% × ₹{ec_amt:.2f} (EC only)",
            expected_amount=expected_tax,
            printed_amount=round(bill.printed_tax, 2),
            diff_amount=tax_diff,
            status="ERROR_BESCOM" if not checksum.tax_match else "OK",
            owner="BESCOM" if not checksum.tax_match else "OK",
            meaning_en="State tax applied strictly on Energy Charges—never on Fixed Load or surcharges.",
            meaning_kn="ಕೇವಲ ವಿದ್ಯುತ್ ಬಳಕೆ ಶುಲ್ಕದ (EC) ಮೇಲೆ ಮಾತ್ರ 9% ಸರ್ಕಾರಿ ತೆರಿಗೆ.",
        ),
        BillLineItem(
            code="gj_subsidy",
            label_en="Gruha Jyothi Subsidy",
            label_kn="ಗೃಹ ಜ್ಯೋತಿ ಸಬ್ಸಿಡಿ",
            formula_shown=gj_formula,
            expected_amount=round(-gj_saved, 2) if gj_saved > 0.0 else 0.0,
            printed_amount=None,
            diff_amount=0.0,
            status="POLICY_INFO" if (gj_saved > 0.0 or cliff_breached) else "OK",
            owner="KERC_POLICY" if (gj_saved > 0.0 or cliff_breached) else "OK",
            meaning_en="State subsidy covering your printed cap + 100% Fixed Load up to 200 u (resets to ₹0 above 200 u).",
            meaning_kn="200 ಯೂನಿಟ್ ಒಳಗಿದ್ದರೆ ನಿಗದಿತ ಶುಲ್ಕ + ಮಿತಿ ವರೆಗೆ ಗೃಹ ಜ್ಯೋತಿ ಸಬ್ಸಿಡಿ.",
        ),
        BillLineItem(
            code="fy25_true_up",
            label_en="FY25 True-Up (+9% Tax)",
            label_kn="FY25 ಟ್ರೂ-ಅಪ್ (+9% ತೆರಿಗೆ)",
            formula_shown=f"₹{bill.fy25_true_up_ec:.2f} + ₹{bill.fy25_true_up_tax:.2f}",
            expected_amount=true_up_total,
            printed_amount=true_up_total,
            diff_amount=0.0,
            status="POLICY_INFO" if true_up_total != 0.0 else "OK",
            owner="KERC_POLICY" if true_up_total != 0.0 else "OK",
            meaning_en="KERC-approved recovery for past FY24-25 utility costs, billed in monthly instalments—not from this month's usage.",
            meaning_kn="ಹಿಂದಿನ FY24-25 ವರ್ಷದ ವೆಚ್ಚ ವಸೂಲಾತಿ ಕಂತು—ಈ ತಿಂಗಳ ಬಳಕೆಯಲ್ಲ.",
        ),
        BillLineItem(
            code="arrears",
            label_en="Previous Arrears",
            label_kn="ಹಿಂದಿನ ಬಾಕಿ",
            formula_shown="Printed verbatim",
            expected_amount=round(bill.arrears, 2),
            printed_amount=round(bill.arrears, 2),
            diff_amount=0.0,
            status="ACTION_USER" if bill.arrears > 0.0 else "OK",
            owner="USER" if bill.arrears > 0.0 else "OK",
            meaning_en="Unpaid balance carried forward from earlier billing cycles.",
            meaning_kn="ಹಿಂದಿನ ತಿಂಗಳುಗಳಿಂದ ಬಾಕಿ ಇರುವ ಮೊತ್ತ.",
        ),
        BillLineItem(
            code="iod_credit",
            label_en="Deposit Interest (IOD)",
            label_kn="ಠೇವಣಿ ಬಡ್ಡಿ (IOD)",
            formula_shown="Printed verbatim",
            expected_amount=round(bill.iod_credit, 2),
            printed_amount=round(bill.iod_credit, 2),
            diff_amount=0.0,
            status="POLICY_INFO" if bill.iod_credit != 0.0 else "OK",
            owner="KERC_POLICY" if bill.iod_credit != 0.0 else "OK",
            meaning_en="Annual interest BESCOM pays on your security deposit—a negative bill means a credit, not a bug.",
            meaning_kn="ನಿಮ್ಮ ಠೇವಣಿಯ ಮೇಲೆ ಬೆಸ್ಕಾಂ ನೀಡುವ ವಾರ್ಷಿಕ ಬಡ್ಡಿ ಕ್ರೆಡಿಟ್.",
        ),
        BillLineItem(
            code="due_window",
            label_en="Payment Window & Late Interest",
            label_kn="ಪಾವತಿ ಅವಧಿ ಮತ್ತು ಬಡ್ಡಿ",
            formula_shown=due_formula,
            expected_amount=0.0,
            printed_amount=round(bill.interest_charged, 2),
            diff_amount=round(bill.interest_charged, 2) if due_date_audit.violation else 0.0,
            status=due_status,  # type: ignore[arg-type]
            owner=due_owner,  # type: ignore[arg-type]
            meaning_en="KERC June 2026 order mandates at least 15 clear days from the actual bill issue date.",
            meaning_kn="ಬಿಲ್ ನೀಡಿದ ದಿನಾಂಕದಿಂದ ಕನಿಷ್ಠ 15 ದಿನಗಳ ಪಾವತಿ ಅವಧಿ ಕಡ್ಡಾಯ (KERC ನಿಯಮ).",
        ),
        BillLineItem(
            code="net_reconciliation",
            label_en="Net Bill Reconciliation",
            label_kn="ಒಟ್ಟು ಬಿಲ್ ತಾಳೆ",
            formula_shown=(
                "Halted at Checksum Gate"
                if reconciled_total is None
                else f"Recomputed ₹{reconciled_total:,.2f} vs Printed ₹{bill.printed_net_payable:,.2f}"
            ),
            expected_amount=reconciled_total if reconciled_total is not None else 0.0,
            printed_amount=round(bill.printed_net_payable, 2),
            diff_amount=delta_rupees,
            status="ERROR_BESCOM" if net_error else "OK",
            owner="BESCOM" if net_error else "OK",
            meaning_en="Final sum of all valid charges within BESCOM's ₹1.00 nearest-rupee rounding window.",
            meaning_kn="ಎಲ್ಲಾ ಶುಲ್ಕಗಳ ಅಂತಿಮ ಮೊತ್ತ (₹1.00 ಪೂರ್ಣಾಂಕ ಮಿತಿ ಒಳಗೆ).",
        ),
    ]


def _build_responsibility(
    bill: ExtractedBill,
    checksum: ChecksumResult,
    due_date_audit: DueDateCompliance,
    load_rightsizing: LoadRightsizing,
    *,
    reconciled_total: Optional[float],
    delta_rupees: float,
    cliff_breached: bool,
    delayed_breach: bool,
    true_up_total: float,
    chargeable_units: float,
) -> ResponsibilitySummary:
    """Classify audit findings into BESCOM Side, Your Side, and KERC Policy."""
    bescom_issues: list[ResponsibilityItem] = []
    user_side_actions: list[ResponsibilityItem] = []
    kerc_policy_notes: list[ResponsibilityItem] = []

    if not checksum.passed:
        bescom_issues.append(
            ResponsibilityItem(
                title_en="Checksum Gate Halted — Verify Slip Reading or Tax",
                title_kn="ಲೆಕ್ಕಾಚಾರ ತಾಳೆ ತಡೆಹಿಡಿಯಲಾಗಿದೆ — ರೀಡಿಂಗ್/ತೆರಿಗೆ ಪರಿಶೀಲಿಸಿ",
                detail_en="; ".join(checksum.errors),
                detail_kn="ಮೀಟರ್ ರೀಡಿಂಗ್ ವ್ಯತ್ಯಾಸ ಅಥವಾ 9% ತೆರಿಗೆ ವ್ಯತ್ಯಾಸ ಕಂಡುಬಂದಿದೆ.",
                impact_inr=None,
                action_en="Use 1-Tap Fix to confirm the printed Present Reading or Tax before escalating.",
                action_kn="ದೂರು ಸಲ್ಲಿಸುವ ಮೊದಲು 1-ಟ್ಯಾಪ್ ಸರಿಪಡಿಸಿ ಬಟನ್ ಬಳಸಿ ರೀಡಿಂಗ್ ಖಚಿತಪಡಿಸಿ.",
            )
        )

    if checksum.passed and delta_rupees > CHECKSUM_TOLERANCE and reconciled_total is not None:
        bescom_issues.append(
            ResponsibilityItem(
                title_en=f"Arithmetic Overcharge of ₹{delta_rupees:.2f}",
                title_kn=f"₹{delta_rupees:.2f} ಹೆಚ್ಚುವರಿ ಬಿಲ್ ವ್ಯತ್ಯಾಸ",
                detail_en=(
                    f"Printed Net Payable is ₹{bill.printed_net_payable:,.2f}, whereas KERC LT-1 "
                    f"recomputation gives ₹{reconciled_total:,.2f} (gap ₹{delta_rupees:.2f} > ₹1.00 tolerance)."
                ),
                detail_kn=f"ಮುದ್ರಿತ ಮೊತ್ತ ₹{bill.printed_net_payable:,.2f} ಮತ್ತು KERC ಲೆಕ್ಕಾಚಾರ ₹{reconciled_total:,.2f} ನಡುವೆ ವ್ಯತ್ಯಾಸವಿದೆ.",
                impact_inr=delta_rupees,
                action_en="Copy the AEE Evidence Summary and pay under Electricity Act Sec 56(1) Proviso ('Pay Under Protest').",
                action_kn="AEE ಪುರಾವೆ ಕಾರ್ಡ್ ನಕಲಿಸಿ Sec 56(1) ಅಡಿಯಲ್ಲಿ ಪ್ರತಿಭಟನೆಯೊಂದಿಗೆ ಪಾವತಿಸಿ.",
            )
        )

    if due_date_audit.violation:
        bescom_issues.append(
            ResponsibilityItem(
                title_en="KERC 15-Clear-Day Due-Date Violation",
                title_kn="KERC 15-ದಿನ ಪಾವತಿ ಅವಧಿ ನಿಯಮ ಉಲ್ಲಂಘನೆ",
                detail_en=due_date_audit.explanation,
                detail_kn=f"ಬಿಲ್ ನೀಡಿದ ದಿನಾಂಕದಿಂದ ಕನಿಷ್ಠ 15 ದಿನಗಳ ಅವಧಿ ನೀಡಿಲ್ಲ (ಕಾನೂನುಬದ್ಧ ದಿನಾಂಕ: {due_date_audit.lawful_min_due_date}).",
                impact_inr=due_date_audit.contestable_interest_inr,
                action_en=(
                    f"Cite KERC June 1, 2026 Order for revised due date {due_date_audit.lawful_min_due_date} "
                    "and request waiver of late interest."
                ),
                action_kn=f"ಜೂನ್ 1, 2026 KERC ಆದೇಶ ಉಲ್ಲೇಖಿಸಿ {due_date_audit.lawful_min_due_date} ದಿನಾಂಕ ಹಾಗೂ ಬಡ್ಡಿ ಮನ್ನಾ ಕೋರಿ.",
            )
        )

    if delayed_breach:
        cliff_jump = (
            compute_cliff_jump(bill.sanc_load_kw, bill.gj_eligible_units, bill.fppca_rate)
            if cliff_breached
            else None
        )
        bescom_issues.append(
            ResponsibilityItem(
                title_en=f"Delayed {bill.cycle_days}-Day Cycle Broke Gruha Jyothi Threshold",
                title_kn=f"{bill.cycle_days} ದಿನಗಳ ವಿಳಂಬಿತ ಬಿಲ್ ಚಕ್ರದಿಂದ ಗೃಹ ಜ್ಯೋತಿ ನಷ್ಟ",
                detail_en=(
                    f"Billing period stretched to {bill.cycle_days} days (>31 normal cycle), pushing "
                    f"cumulative reading to {bill.billed_units:g} u."
                ),
                detail_kn=f"ಬಿಲ್ ಅವಧಿ {bill.cycle_days} ದಿನಗಳಿಗೆ ವಿಸ್ತರಿಸಿದ್ದರಿಂದ {bill.billed_units:g} ಯೂನಿಟ್ ಮೀರಿದೆ.",
                impact_inr=cliff_jump,
                action_en="Request pro-rata adjustment from BESCOM AEE using the unlocked Sec 56(1) Evidence Card.",
                action_kn="AEE ಕಾರ್ಡ್ ಬಳಸಿ 30-ದಿನ ಪ್ರಮಾಣಾನುಗುಣ ಹೊಂದಾಣಿಕೆಗೆ ಅರ್ಜಿ ಸಲ್ಲಿಸಿ.",
            )
        )

    if bill.is_estimated_bill:
        bescom_issues.append(
            ResponsibilityItem(
                title_en="Door-Lock / Estimated Billing Detected",
                title_kn="ಬಾಗಿಲು ಮುಚ್ಚಿದ / ಅಂದಾಜು ಬಿಲ್ (DL) ಪತ್ತೆಯಾಗಿದೆ",
                detail_en="Meter was not physically read; provisional average billing applied.",
                detail_kn="ಮೀಟರ್ ರೀಡಿಂಗ್ ತೆಗೆದುಕೊಳ್ಳದೆ ಅಂದಾಜು ಬಿಲ್ ನೀಡಲಾಗಿದೆ.",
                impact_inr=None,
                action_en="Submit current meter LCD photo via BESCOM Mitra / AEE card for actual-reading revision.",
                action_kn="ನಿಜವಾದ ಮೀಟರ್ ಫೋಟೋ ಸಲ್ಲಿಸಿ ಬಿಲ್ ತಿದ್ದುಪಡಿ ಮಾಡಿಸಿ.",
            )
        )

    # User-Side Actions
    if load_rightsizing.over_sanctioned:
        user_side_actions.append(
            ResponsibilityItem(
                title_en=f"Reduce Unused Sanctioned Load ({load_rightsizing.sanc_kw:g} kW → {max(1.0, load_rightsizing.sanc_kw - load_rightsizing.excess_kw):g} kW)",
                title_kn=f"ಮಂಜೂರಾದ ಲೋಡ್ ಕಡಿತ ({load_rightsizing.sanc_kw:g} kW → {max(1.0, load_rightsizing.sanc_kw - load_rightsizing.excess_kw):g} kW)",
                detail_en=(
                    f"Your flat pays fixed charges for {load_rightsizing.sanc_kw:g} kW, while peak recorded MD "
                    f"was {load_rightsizing.recorded_md_kw:g} kW—{load_rightsizing.excess_kw:g} kW excess capacity."
                ),
                detail_kn=f"ನೀವು {load_rightsizing.sanc_kw:g} kW ಗೆ ನಿಗದಿತ ಶುಲ್ಕ ಪಾವತಿಸುತ್ತಿದ್ದೀರಿ, ಆದರೆ ಗರಿಷ್ಠ ಬಳಕೆ {load_rightsizing.recorded_md_kw:g} kW ಮಾತ್ರ.",
                impact_inr=float(load_rightsizing.annual_savings_max),
                action_en=(
                    f"Apply for BESCOM online Load Reduction to save ₹{load_rightsizing.annual_savings_min:,}–"
                    f"₹{load_rightsizing.annual_savings_max:,}/year permanently."
                ),
                action_kn=f"ಆನ್‌ಲೈನ್ ಲೋಡ್ ಕಡಿತ ಅರ್ಜಿಯಿಂದ ವರ್ಷಕ್ಕೆ ₹{load_rightsizing.annual_savings_min:,}–₹{load_rightsizing.annual_savings_max:,} ಉಳಿಸಿ.",
            )
        )

    if cliff_breached and bill.cycle_days <= NORMAL_CYCLE_MAX_DAYS:
        jump = compute_cliff_jump(bill.sanc_load_kw, bill.gj_eligible_units, bill.fppca_rate)
        user_side_actions.append(
            ResponsibilityItem(
                title_en="Normal-Cycle Usage Crossed 200-Unit Gruha Jyothi Cliff",
                title_kn="ಸಾಮಾನ್ಯ ಅವಧಿಯಲ್ಲಿ ಬಳಕೆ 200 ಯೂನಿಟ್ ಮಿತಿಯನ್ನು ಮೀರಿದೆ",
                detail_en=(
                    f"{bill.billed_units:g} u in a normal {bill.cycle_days}-day cycle reset Sub-Total-2 subsidy "
                    f"to ₹0, adding ₹{jump:,.2f} overnight."
                ),
                detail_kn=f"{bill.cycle_days} ದಿನಗಳಲ್ಲಿ {bill.billed_units:g} ಯೂನಿಟ್ ಬಳಸಿದ್ದರಿಂದ ಸಬ್ಸಿಡಿ ₹0 ಗೆ ಇಳಿದಿದೆ.",
                impact_inr=jump,
                action_en="Use Tab 2 Weather Forecaster & Tab 3 Creep Audit to keep next cycle safely ≤ 200 u.",
                action_kn="ಮುಂದಿನ ತಿಂಗಳು ≤200 u ಒಳಗೆ ಇರಲು ಟ್ಯಾಬ್ 2 ಮತ್ತು ಟ್ಯಾಬ್ 3 ಬಳಸಿ.",
            )
        )

    # KERC Policy Notes
    if true_up_total > 0.0:
        kerc_policy_notes.append(
            ResponsibilityItem(
                title_en=f"KERC-Approved FY25 True-Up Recovery (₹{true_up_total:,.2f})",
                title_kn=f"KERC ಅನುಮೋದಿತ FY25 ಟ್ರೂ-ಅಪ್ ವಸೂಲಾತಿ (₹{true_up_total:,.2f})",
                detail_en="Retrospective FY24-25 BESCOM cost recovery approved by KERC (billed May 2026–Apr 2027)—not from this month's meter units.",
                detail_kn="ಇದು 2 ವರ್ಷಗಳ ಹಿಂದಿನ FY24-25 KERC ಅನುಮೋದಿತ ವೆಚ್ಚ ವಸೂಲಾತಿ—ಈ ತಿಂಗಳ ಬಳಕೆಯಲ್ಲ.",
                impact_inr=true_up_total,
                action_en="Valid regulatory charge; no BESCOM dispute required.",
                action_kn="ಇದು ಅಧಿಕೃತ ನಿಯಂತ್ರಕ ಶುಲ್ಕ—ದೂರು ಅಗತ್ಯವಿಲ್ಲ.",
            )
        )

    if bill.iod_credit < 0.0:
        iod_abs = round(abs(bill.iod_credit), 2)
        kerc_policy_notes.append(
            ResponsibilityItem(
                title_en=f"Deposit-Interest (IOD) Credit Applied (-₹{iod_abs:,.2f})",
                title_kn=f"ಠೇವಣಿ ಬಡ್ಡಿ (IOD) ಕ್ರೆಡಿಟ್ (-₹{iod_abs:,.2f})",
                detail_en="BESCOM credited annual interest on your security deposit. A negative Net Payable is a credit balance, not an error.",
                detail_kn="ಬೆಸ್ಕಾಂ ನಿಮ್ಮ ಭದ್ರತಾ ಠೇವಣಿಯ ಮೇಲೆ ವಾರ್ಷಿಕ ಬಡ್ಡಿ ನೀಡಿದೆ—ಮೈನಸ್ ಬಿಲ್ ದೋಷವಲ್ಲ.",
                impact_inr=iod_abs,
                action_en="Pay ₹0.00 if Net Payable is negative; credit rolls into future bills.",
                action_kn="ನಿವ್ವಳ ಮೊತ್ತ ಮೈನಸ್ ಇದ್ದರೆ ₹0.00 ಪಾವತಿಸಿ; ಮುಂದಿನ ಬಿಲ್‌ನಲ್ಲಿ ಹೊಂದಾಣಿಕೆಯಾಗುತ್ತದೆ.",
            )
        )

    if chargeable_units > 0.0 and (bill.fppca_rate != 0.0 or PG_SURCHARGE_RATE > 0.0):
        reg_pass_through = round(chargeable_units * (bill.fppca_rate + PG_SURCHARGE_RATE), 2)
        kerc_policy_notes.append(
            ResponsibilityItem(
                title_en=f"FPPCA & GOK P&G Pass-Through (₹{reg_pass_through:,.2f})",
                title_kn=f"FPPCA ಮತ್ತು P&G ನಿಯಂತ್ರಕ ಶುಲ್ಕ (₹{reg_pass_through:,.2f})",
                detail_en=(
                    f"KERC monthly fuel adjustment (₹{bill.fppca_rate:.2f}/u) and GOK P&G surcharge "
                    f"(₹{PG_SURCHARGE_RATE:.2f}/u) applied on {chargeable_units:g} chargeable units."
                ),
                detail_kn=f"{chargeable_units:g} ಯೂನಿಟ್‌ಗಳಿಗೆ KERC FPPCA ಮತ್ತು ಸರ್ಕಾರಿ P&G ಶುಲ್ಕ ಅನ್ವಯವಾಗಿದೆ.",
                impact_inr=reg_pass_through,
                action_en="Standard tariff pass-through; verify only if total deviates by > ₹1.00.",
                action_kn="ಪ್ರಮಾಣಿತ ನಿಯಂತ್ರಕ ಶುಲ್ಕ—ದೂರು ಅಗತ್ಯವಿಲ್ಲ.",
            )
        )

    if bescom_issues and user_side_actions:
        primary_owner = "MIXED"
        headline_en = "BESCOM Issue Flagged + Actionable Home Savings Found"
        headline_kn = "ಬೆಸ್ಕಾಂ ಲೋಪ ಮತ್ತು ನಿಮ್ಮ ಕಡೆಯ ಉಳಿತಾಯ ಎರಡೂ ಪತ್ತೆಯಾಗಿವೆ"
    elif bescom_issues:
        primary_owner = "BESCOM_ISSUE"
        headline_en = "Problem on BESCOM's Side — Contestable With Evidence"
        headline_kn = "ಬೆಸ್ಕಾಂ ಕಡೆಯಿಂದ ವ್ಯತ್ಯಾಸ ಪತ್ತೆಯಾಗಿದೆ — AEE ವರದಿ ಸಿದ್ಧವಾಗಿದೆ"
    elif user_side_actions:
        primary_owner = "YOUR_SIDE"
        if load_rightsizing.over_sanctioned:
            headline_en = (
                f"No BESCOM Error — Valid Bill (Save ₹{load_rightsizing.annual_savings_min:,}"
                f"–₹{load_rightsizing.annual_savings_max:,}/yr on Your Side)"
            )
            headline_kn = (
                f"ಬೆಸ್ಕಾಂ ದೋಷವಿಲ್ಲ — ಬಿಲ್ ಸರಿಯಾಗಿದೆ (ನಿಮ್ಮ ಕಡೆಯಿಂದ ವರ್ಷಕ್ಕೆ "
                f"₹{load_rightsizing.annual_savings_min:,}–₹{load_rightsizing.annual_savings_max:,} ಉಳಿಸಬಹುದು)"
            )
        else:
            headline_en = "No BESCOM Error — Usage Crossed 200-Unit Cliff on Your Side"
            headline_kn = "ಬೆಸ್ಕಾಂ ದೋಷವಿಲ್ಲ — ನಿಮ್ಮ ಬಳಕೆ 200 ಯೂನಿಟ್ ಮಿತಿಯನ್ನು ಮೀರಿದೆ"
    else:
        primary_owner = "KERC_POLICY_VALID"
        headline_en = "No BESCOM Error — Valid KERC Policy Bill"
        headline_kn = "ಬೆಸ್ಕಾಂ ದೋಷವಿಲ್ಲ — KERC ನಿಯಮದ ಪ್ರಕಾರ ಬಿಲ್ ಸರಿಯಾಗಿದೆ"

    return ResponsibilitySummary(
        primary_owner=primary_owner,  # type: ignore[arg-type]
        headline_en=headline_en,
        headline_kn=headline_kn,
        bescom_issues=bescom_issues,
        user_side_actions=user_side_actions,
        kerc_policy_notes=kerc_policy_notes,
    )


def audit_bescom_bill(bill: ExtractedBill) -> AuditResponse:
    """Run checksum gate, KERC LT-1 demand math, due-date guard, load audit, ledger, and router."""
    due_date_audit = check_due_date_compliance(bill)
    checksum = run_checksum_gate(bill)
    if not checksum.passed:
        empty_load = LoadRightsizing(
            over_sanctioned=False,
            sanc_kw=bill.sanc_load_kw,
            recorded_md_kw=bill.recorded_md_kw,
            excess_kw=0.0,
            annual_savings_min=0,
            annual_savings_max=0,
        )
        line_items = _build_line_items(
            bill,
            checksum,
            due_date_audit,
            empty_load,
            effective_fixed=0.0,
            reconciled_total=None,
            delta_rupees=0.0,
            cliff_breached=False,
            delayed_breach=False,
        )
        responsibility = _build_responsibility(
            bill,
            checksum,
            due_date_audit,
            empty_load,
            reconciled_total=None,
            delta_rupees=0.0,
            cliff_breached=False,
            delayed_breach=False,
            true_up_total=round(bill.fy25_true_up_ec + bill.fy25_true_up_tax, 2),
            chargeable_units=bill.billed_units,
        )
        return AuditResponse(
            status="CHECKSUM_FAILED",
            reconciled_total=None,
            printed_net_payable=round(bill.printed_net_payable, 2),
            delta_rupees=0.0,
            is_credit_balance=bill.printed_net_payable < 0.0,
            cliff_breached=False,
            waterfall=[],
            load_rightsizing=empty_load,
            anomaly_card=AnomalyCard(
                unlocked=False,
                triggers=checksum.errors,
                aee_copy_text=None,
            ),
            due_date_audit=due_date_audit,
            line_items=line_items,
            responsibility=responsibility,
        )

    u = bill.billed_units
    e = bill.gj_eligible_units
    l_kw = bill.sanc_load_kw
    bundle = unit_bundle_rate(bill.fppca_rate)

    if e > 0.0 and u <= e and u <= GJ_HARD_CLIFF:
        effective_fixed = 0.00
        effective_usage = 0.00
        cur_demand = 0.00
        chargeable_units = 0.0
    elif e > 0.0 and e < u <= GJ_HARD_CLIFF:
        effective_fixed = 0.00
        chargeable_units = u - e
        effective_usage = round(chargeable_units * bundle, 2)
        cur_demand = effective_usage
    else:
        effective_fixed = round(l_kw * FIXED_RATE_PER_KW, 2)
        chargeable_units = u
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
    delayed_breach = (bill.cycle_days > NORMAL_CYCLE_MAX_DAYS) and (
        cliff_breached or (e > 0.0 and u > e)
    )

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
    if delayed_breach:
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

    line_items = _build_line_items(
        bill,
        checksum,
        due_date_audit,
        load_rightsizing,
        effective_fixed=effective_fixed,
        reconciled_total=reconciled_total,
        delta_rupees=delta_rupees,
        cliff_breached=cliff_breached,
        delayed_breach=delayed_breach,
    )
    responsibility = _build_responsibility(
        bill,
        checksum,
        due_date_audit,
        load_rightsizing,
        reconciled_total=reconciled_total,
        delta_rupees=delta_rupees,
        cliff_breached=cliff_breached,
        delayed_breach=delayed_breach,
        true_up_total=true_up_total,
        chargeable_units=chargeable_units,
    )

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
        line_items=line_items,
        responsibility=responsibility,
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
