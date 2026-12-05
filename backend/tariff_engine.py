"""4-Layer Immune KERC Calculation Engine (exact Decimal ROUND_HALF_UP, FY25-28 registry, Dual-Proof Ledger)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import lru_cache
import json
import math
from pathlib import Path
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

# Canonical FY 2026-27 LT-1 Constants (retained for direct imports & tests)
FIXED_RATE_PER_KW: float = 150.00
ENERGY_RATE_FLAT: float = 5.80
PG_SURCHARGE_RATE: float = 0.35
TAX_RATE_EC_ONLY: float = 0.09
GJ_HARD_CLIFF: float = 200.0
CHECKSUM_TOLERANCE: float = 1.00
NORMAL_CYCLE_MAX_DAYS: int = 31
KERC_MIN_CLEAR_DAYS: int = 15

PENNY = Decimal("0.01")
ZERO_D = Decimal("0.00")
SCHEDULES_PATH = Path(__file__).resolve().parent / "tariff_schedules.json"


def _d(val: Any) -> Decimal:
    """Convert numeric input to exact Decimal cleanly without float drift."""
    if val is None or isinstance(val, bool):
        return ZERO_D
    try:
        dec = Decimal(str(val))
        return dec if dec.is_finite() else ZERO_D
    except (InvalidOperation, ValueError):
        return ZERO_D


def _q(val: Any) -> Decimal:
    """Quantize a Decimal/numeric value to 2 decimal places using ROUND_HALF_UP."""
    return _d(val).quantize(PENNY, rounding=ROUND_HALF_UP)


def round_half_up_inr(val: Any) -> float:
    """Public helper returning exact paisa-rounded rupee float via Decimal ROUND_HALF_UP."""
    return float(_q(val))


def _parse_bill_date(raw: Optional[str]) -> Optional[date]:
    """Parse ISO or common BESCOM DD/MM/YYYY, dot, or month-name date strings safely."""
    if not raw:
        return None
    cleaned = raw.strip().split("T")[0].split(" ")[0]
    for fmt in (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d.%m.%Y",
        "%Y/%m/%d",
        "%d/%m/%y",
        "%d-%m-%y",
        "%d-%b-%Y",
    ):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    for fmt in ("%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(raw.strip(), fmt).date()
        except ValueError:
            continue
    return None


@lru_cache(maxsize=1)
def load_tariff_schedules() -> dict[str, Any]:
    """Load multi-year KERC tariff schedules from external JSON registry."""
    if not SCHEDULES_PATH.exists():
        return {
            "default_fy": "FY2026-27",
            "schedules": [
                {
                    "fy": "FY2026-27",
                    "start_date": "2026-04-01",
                    "end_date": "2027-03-31",
                    "fixed_per_kw": FIXED_RATE_PER_KW,
                    "energy_flat": ENERGY_RATE_FLAT,
                    "pg_per_unit": PG_SURCHARGE_RATE,
                    "tax_rate": TAX_RATE_EC_ONLY,
                    "gj_cliff_units": GJ_HARD_CLIFF,
                    "solar_rebate_per_kw": 25.00,
                }
            ],
        }
    return json.loads(SCHEDULES_PATH.read_text(encoding="utf-8"))


def resolve_tariff_schedule(
    bill_period_end: Optional[str],
    overrides: Optional[ExtractedBill | dict[str, Any]] = None,
) -> dict[str, Any]:
    """Select exact KERC FY schedule from bill_period_end and apply any explicit slip-rate overrides."""
    registry = load_tariff_schedules()
    schedules = registry.get("schedules", [])
    default_fy = registry.get("default_fy", "FY2026-27")

    selected = next((s for s in schedules if s["fy"] == default_fy), schedules[0])
    end_dt = _parse_bill_date(bill_period_end)
    if end_dt is not None:
        for sched in schedules:
            s_dt = _parse_bill_date(sched["start_date"])
            e_dt = _parse_bill_date(sched["end_date"])
            if s_dt and e_dt and s_dt <= end_dt <= e_dt:
                selected = sched
                break

    resolved = {
        "fy": str(selected["fy"]),
        "tariff_source": "KERC_REGISTRY",
        "fixed_per_kw": _d(selected["fixed_per_kw"]),
        "energy_flat": _d(selected["energy_flat"]),
        "pg_per_unit": _d(selected["pg_per_unit"]),
        "tax_rate": _d(selected["tax_rate"]),
        "gj_cliff_units": float(selected.get("gj_cliff_units", GJ_HARD_CLIFF)),
        "solar_rebate_per_kw": _d(selected.get("solar_rebate_per_kw", 25.00)),
    }

    if overrides is not None:
        get_val = (
            (lambda k: getattr(overrides, k, None))
            if isinstance(overrides, ExtractedBill)
            else overrides.get
        )
        ov_fixed = get_val("printed_fixed_rate")
        ov_energy = get_val("printed_energy_rate")
        ov_pg = get_val("printed_pg_rate")
        overridden = False
        if ov_fixed is not None:
            resolved["fixed_per_kw"] = _d(ov_fixed)
            overridden = True
        if ov_energy is not None:
            resolved["energy_flat"] = _d(ov_energy)
            overridden = True
        if ov_pg is not None:
            resolved["pg_per_unit"] = _d(ov_pg)
            overridden = True
        if overridden:
            resolved["tariff_source"] = "SLIP_PRINTED_OVERRIDE"

    return resolved


def unit_bundle_rate(
    fppca_rate: float,
    *,
    energy_flat: float = ENERGY_RATE_FLAT,
    pg_rate: float = PG_SURCHARGE_RATE,
    tax_rate: float = TAX_RATE_EC_ONLY,
) -> float:
    """Return total per-unit variable charge (EC + FPPCA + P&G + EC-only tax)."""
    e_d = _d(energy_flat)
    total = e_d + _d(fppca_rate) + _d(pg_rate) + (_d(tax_rate) * e_d)
    return float(total)


def _is_lt1_bescom(bill: ExtractedBill) -> bool:
    """Return True if the bill belongs to BESCOM residential LT-1 tariff."""
    cat = (bill.tariff_category or "LT-1").strip().upper().replace(" ", "")
    util = (bill.utility_name or "BESCOM").strip().upper()
    return cat in {"LT-1", "LT1"} and util == "BESCOM"


def _effective_cycle_days(bill: ExtractedBill) -> tuple[int, Optional[str]]:
    """Clamp out-of-range cycle_days safely to 30 with an optional warning note."""
    if 1 <= bill.cycle_days <= 365:
        return bill.cycle_days, None
    return 30, f"Invalid cycle_days ({bill.cycle_days}) clamped safely to 30 days."


def _effective_gj_cap(bill: ExtractedBill, cliff_units: float = GJ_HARD_CLIFF) -> float:
    """Clamp Gruha Jyothi entitlement units safely within [0.0, 200.0]."""
    return min(cliff_units, max(0.0, bill.gj_eligible_units))


def _expected_ec_tax_decimal(
    bill: ExtractedBill,
    sched: dict[str, Any],
) -> Decimal:
    """Compute expected net 9% electricity tax strictly on chargeable Energy Charges."""
    u = bill.billed_units
    cliff = float(sched["gj_cliff_units"])
    e = _effective_gj_cap(bill, cliff)
    if e > 0.0 and u <= e and u <= cliff:
        chargeable_u = ZERO_D
    elif e > 0.0 and e < u <= cliff:
        chargeable_u = _d(u) - _d(e)
    else:
        chargeable_u = _d(u)
    return _q(chargeable_u * sched["energy_flat"] * sched["tax_rate"])


def _expected_gross_ec_tax_decimal(bill: ExtractedBill, sched: dict[str, Any]) -> Decimal:
    """Compute Sub-Total-1 gross EC tax before Gruha Jyothi Sub-Total-2 deduction."""
    return _q(_d(bill.billed_units) * sched["energy_flat"] * sched["tax_rate"])


def run_checksum_gate(bill: ExtractedBill) -> ChecksumResult:
    """Verify meter subtraction (with rollover guard) and EC-only tax before auditing."""
    errors: list[str] = []
    computed_units = float(_q((_d(bill.pres_rdg) - _d(bill.prev_rdg)) * _d(bill.constant)))

    is_provisional_dl = (
        bill.is_estimated_bill
        and bill.billed_units > 0.0
        and (abs(bill.pres_rdg - bill.prev_rdg) <= 0.5 or bill.pres_rdg == 0.0)
    )

    if bill.pres_rdg < bill.prev_rdg and not is_provisional_dl:
        units_match = False
        errors.append(
            f"Checksum Error: Present reading ({bill.pres_rdg:g}) is lower than Previous reading "
            f"({bill.prev_rdg:g}) — verify meter digits or meter rollover/replacement."
        )
    else:
        units_match = (abs(computed_units - bill.billed_units) <= 0.5) or is_provisional_dl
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

    if not _is_lt1_bescom(bill):
        # Universal Ledger mode for Commercial LT-3 / non-BESCOM bills does not enforce LT-1 ₹5.80 tax rate.
        tax_match = bill.printed_tax >= 0.0
    else:
        sched = resolve_tariff_schedule(bill.bill_period_end, bill)
        expected_net_tax = _expected_ec_tax_decimal(bill, sched)
        expected_gross_tax = _expected_gross_ec_tax_decimal(bill, sched)
        cliff = float(sched["gj_cliff_units"])
        e = _effective_gj_cap(bill, cliff)
        is_gj_within_cliff = (e > 0.0) and (bill.billed_units <= cliff)

        printed_tax_d = _q(bill.printed_tax)
        tol = Decimal("0.50")
        tax_match = (abs(printed_tax_d - expected_net_tax) <= tol) or (
            is_gj_within_cliff and abs(printed_tax_d - expected_gross_tax) <= tol
        )
        if not tax_match:
            errors.append(
                f"Tax mismatch: printed tax Rs. {float(printed_tax_d):.2f} != expected 9% EC-only tax "
                f"Rs. {float(expected_net_tax):.2f}."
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
    *,
    fixed_per_kw: float = FIXED_RATE_PER_KW,
    energy_flat: float = ENERGY_RATE_FLAT,
    pg_per_unit: float = PG_SURCHARGE_RATE,
    tax_rate: float = TAX_RATE_EC_ONLY,
) -> float:
    """Compute exact Decimal overnight rupee jump from 199 u (GJ excess) to 201 u (cliff breach)."""
    e_d = _d(energy_flat)
    bundle = e_d + _d(fppca_rate) + _d(pg_per_unit) + (_d(tax_rate) * e_d)
    eff_cap = min(GJ_HARD_CLIFF, max(0.0, gj_eligible_units))
    cost_199 = _q(_d(max(0.0, 199.0 - eff_cap)) * bundle)
    billable_kw = _d(max(1.0, sanc_load_kw)) if sanc_load_kw > 0.0 else ZERO_D
    cost_201 = _q(billable_kw * _d(fixed_per_kw) + _d(201) * bundle)
    return float(_q(cost_201 - cost_199))


def _compute_load_rightsizing(
    sanc_load_kw: float,
    recorded_md_kw: float,
    effective_fixed: float,
    *,
    fixed_per_kw: float = FIXED_RATE_PER_KW,
) -> LoadRightsizing:
    """Detect unused sanctioned load capacity and quantify annual fixed-charge savings."""
    if recorded_md_kw <= 0.0:
        return LoadRightsizing(
            over_sanctioned=False,
            sanc_kw=sanc_load_kw,
            recorded_md_kw=recorded_md_kw,
            excess_kw=0.0,
            annual_savings_min=0,
            annual_savings_max=0,
        )

    excess_kw = max(0.0, round(sanc_load_kw - math.ceil(max(0.5, recorded_md_kw)), 2))
    over_sanctioned = (excess_kw >= 1.0) and (effective_fixed > 0.0)
    if over_sanctioned:
        annual_savings_min = int(round(fixed_per_kw * 12))
        annual_savings_max = int(round(excess_kw * fixed_per_kw * 12))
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


def check_due_date_compliance(data: ExtractedBill | dict[str, Any]) -> DueDateCompliance:
    """Enforce KERC May 2026 (eff. June 1, 2026) 15-Clear-Day payment-window mandate."""
    bill = data if isinstance(data, ExtractedBill) else ExtractedBill(**data)
    due_dt = _parse_bill_date(bill.due_date)
    period_end_dt = _parse_bill_date(bill.bill_period_end)
    issue_dt = _parse_bill_date(bill.bill_issue_date)
    if issue_dt is None and due_dt is not None:
        issue_dt = period_end_dt
    interest_amt = float(_q(max(0.0, bill.interest_charged)))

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
    lawful_min_due_str = (issue_dt + timedelta(days=KERC_MIN_CLEAR_DAYS)).isoformat()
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


def _resolve_total_penalty(bill: ExtractedBill) -> Decimal:
    """Compute non-double-counted MD/PF/excess-load penalty in Decimal."""
    md_pf = _d(max(0.0, bill.md_penalty)) + _d(max(0.0, bill.pf_penalty))
    if md_pf > ZERO_D:
        return _q(md_pf)
    return _q(max(0.0, bill.ex_load_penalty))


def _resolve_other_adjustments_sum(bill: ExtractedBill) -> Decimal:
    """Sum miscellaneous adjustments safely using Decimal ROUND_HALF_UP."""
    total = ZERO_D
    for adj in bill.other_adjustments:
        if isinstance(adj, dict):
            total += _d(adj.get("amount", 0.0))
    return _q(total)


def _compute_printed_line_sum(
    bill: ExtractedBill,
    *,
    solar_deduction: Decimal,
    total_penalty: Decimal,
    true_up_total: Decimal,
    other_sum: Decimal,
) -> Optional[Decimal]:
    """Compute Check A: internal accounting sum of printed sub-lines when available."""
    if bill.printed_fixed_charge is None and bill.printed_energy_charge is None:
        return None
    gross_lines = (
        _d(bill.printed_fixed_charge)
        + _d(bill.printed_energy_charge)
        + _d(bill.printed_fppca_charge)
        + _d(bill.printed_pg_charge)
        + _d(bill.printed_tax)
    )
    gj_sub = abs(_d(bill.printed_gj_subsidy)) if bill.printed_gj_subsidy is not None else ZERO_D
    return _q(
        gross_lines
        - gj_sub
        - solar_deduction
        + total_penalty
        + _d(bill.interest_charged)
        + true_up_total
        + _d(bill.arrears)
        + _d(bill.iod_credit)
        + other_sum
    )


def _build_aee_copy_text(
    bill: ExtractedBill,
    reconciled_total: float,
    triggers: list[str],
    due_date_audit: Optional[DueDateCompliance] = None,
    cycle_days: int = 30,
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
        f"To: The Assistant Executive Engineer (AEE), {bill.utility_name} Sub-Division\n"
        f"Subject: Request for {bill.tariff_category} Bill Verification ({cycle_days}-Day Cycle)\n"
        f"Readings: {bill.billed_units:g} u billed across {cycle_days} days | "
        f"Printed Net: Rs. {bill.printed_net_payable:,.2f} | "
        f"Recomputed: Rs. {reconciled_total:,.2f}\n"
        f"Flagged Reason: {reason_lines}{kerc_due_clause}\n"
        "Note: Submitting under Electricity Act, 2003 Sec 56(1) Proviso ('Pay Under Protest' / "
        "15 clear days' written notice before disconnection) pending formal CGRF / utility review "
        "(arithmetic audit aid only, not legal advice)."
    )


def _build_line_items(
    bill: ExtractedBill,
    checksum: ChecksumResult,
    due_date_audit: DueDateCompliance,
    load_rightsizing: LoadRightsizing,
    sched: dict[str, Any],
    *,
    effective_fixed: float,
    reconciled_total: Optional[float],
    delta_rupees: float,
    cliff_breached: bool,
    delayed_breach: bool,
    pro_rata_applied: bool,
    cycle_days: int,
    audit_mode: str,
    accounting_identity_passed: bool,
) -> list[BillLineItem]:
    """Build deterministic EN/KN line-by-line bill ledger highlighting any offending row."""
    u = bill.billed_units
    cliff = float(sched["gj_cliff_units"])
    e = _effective_gj_cap(bill, cliff)
    l_kw = bill.sanc_load_kw
    fixed_rate = float(sched["fixed_per_kw"])
    energy_rate = float(sched["energy_flat"])
    pg_rate = float(sched["pg_per_unit"])
    tax_rate = float(sched["tax_rate"])
    bundle_d = _d(energy_rate) + _d(bill.fppca_rate) + _d(pg_rate) + (_d(tax_rate) * _d(energy_rate))

    if audit_mode == "UNIVERSAL_LEDGER_NON_LT1":
        chargeable_u = u
        gj_saved = 0.0
        gj_formula = f"Universal Ledger mode ({bill.utility_name} {bill.tariff_category})"
        ec_amt = float(_q(bill.printed_energy_charge)) if bill.printed_energy_charge is not None else 0.0
        fppca_amt = float(_q(bill.printed_fppca_charge)) if bill.printed_fppca_charge is not None else 0.0
        pg_amt = float(_q(bill.printed_pg_charge)) if bill.printed_pg_charge is not None else 0.0
        expected_tax_line = float(_q(bill.printed_tax))
        tax_formula = f"Printed tax on {bill.tariff_category} bill"
        tax_diff = 0.0
        fixed_formula = f"{l_kw:g} kW ({bill.tariff_category})"
        fixed_amt_line = float(_q(bill.printed_fixed_charge)) if bill.printed_fixed_charge is not None else effective_fixed
    else:
        if e > 0.0 and u <= e and u <= cliff:
            chargeable_u = 0.0
            billable_kw = max(1.0, l_kw) if l_kw > 0.0 else 0.0
            gj_saved = float(_q(_d(billable_kw) * _d(fixed_rate) + _d(u) * bundle_d))
            gj_formula = f"Sub-Total-2 waives 100% of {u:g} u + Fixed (≤ {e:g} u cap)"
        elif e > 0.0 and e < u <= cliff:
            chargeable_u = max(0.0, u - e)
            billable_kw = max(1.0, l_kw) if l_kw > 0.0 else 0.0
            gj_saved = float(_q(_d(billable_kw) * _d(fixed_rate) + _d(e) * bundle_d))
            gj_formula = f"Sub-Total-2 waives Fixed + {e:g} u cap (pay {chargeable_u:g} u excess)"
        else:
            chargeable_u = u
            gj_saved = 0.0
            gj_formula = (
                "Reset to ₹0.00 (> 200 u Gruha Jyothi cliff)"
                if cliff_breached
                else "Non-Gruha Jyothi (0 u cap)"
            )

        ec_amt = float(_q(_d(chargeable_u) * _d(energy_rate)))
        fppca_amt = float(_q(_d(chargeable_u) * _d(bill.fppca_rate)))
        pg_amt = float(_q(_d(chargeable_u) * _d(pg_rate)))
        expected_net_tax = float(_expected_ec_tax_decimal(bill, sched))
        expected_gross_tax = float(_expected_gross_ec_tax_decimal(bill, sched))
        is_gj_gross_tax_printed = (
            (e > 0.0)
            and (u <= cliff)
            and (abs(bill.printed_tax - expected_gross_tax) <= 0.50)
            and (abs(bill.printed_tax - expected_net_tax) > 0.50)
        )
        if is_gj_gross_tax_printed:
            expected_tax_line = expected_gross_tax
            tax_formula = (
                f"{int(round(tax_rate * 100))}% × ₹{float(_q(_d(u) * _d(energy_rate))):.2f} "
                f"(Sub-Total-1 gross EC; net ₹{expected_net_tax:.2f} after GJ)"
            )
        else:
            expected_tax_line = expected_net_tax
            tax_formula = f"{int(round(tax_rate * 100))}% × ₹{ec_amt:.2f} (EC only)"
        tax_diff = float(_q(abs(_d(bill.printed_tax) - _d(expected_tax_line))))
        fixed_waived = (e > 0.0) and (u <= cliff)
        if fixed_waived:
            fixed_formula = f"{l_kw:g} kW × ₹{fixed_rate:.2f} (waived under GJ ≤ 200 u)"
        elif pro_rata_applied:
            fixed_formula = f"{l_kw:g} kW × ₹{fixed_rate:.2f} × ({cycle_days}/30 pro-rata)"
        else:
            fixed_formula = f"{l_kw:g} kW × ₹{fixed_rate:.2f}"
        fixed_amt_line = effective_fixed

    true_up_total = float(_q(_d(bill.fy25_true_up_ec) + _d(bill.fy25_true_up_tax)))
    units_diff = float(_q(abs(_d(checksum.computed_units) - _d(u))))
    units_error = (not checksum.units_match) or bill.is_estimated_bill or delayed_breach
    units_status: str = (
        "ERROR_BESCOM"
        if units_error
        else ("ACTION_USER" if (cliff_breached and cycle_days <= NORMAL_CYCLE_MAX_DAYS) else "OK")
    )
    units_owner: str = (
        "BESCOM"
        if units_error
        else ("USER" if (cliff_breached and cycle_days <= NORMAL_CYCLE_MAX_DAYS) else "OK")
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

    net_error = (
        (not checksum.passed)
        or (delta_rupees > CHECKSUM_TOLERANCE)
        or (not accounting_identity_passed)
    )

    if bill.is_estimated_bill and (abs(bill.pres_rdg - bill.prev_rdg) <= 0.5 or bill.pres_rdg == 0.0):
        units_formula = f"Door-Lock / Provisional Estimate ({u:g} u billed)"
    elif abs(bill.constant - 1.0) < 1e-9:
        units_formula = f"{bill.pres_rdg:g} - {bill.prev_rdg:g} = {checksum.computed_units:g} u"
    else:
        units_formula = (
            f"({bill.pres_rdg:g} - {bill.prev_rdg:g}) × {bill.constant:g} = {checksum.computed_units:g} u"
        )

    items: list[BillLineItem] = [
        BillLineItem(
            code="meter_units",
            label_en="Meter Units Consumed",
            label_kn="ಮೀಟರ್ ಬಳಕೆ ಯೂನಿಟ್",
            formula_shown=units_formula,
            expected_amount=checksum.computed_units,
            printed_amount=round_half_up_inr(u),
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
            expected_amount=fixed_amt_line,
            printed_amount=round_half_up_inr(bill.printed_fixed_charge) if bill.printed_fixed_charge is not None else None,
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
            formula_shown=f"{chargeable_u:g} u × ₹{energy_rate:.2f}/u" if audit_mode == "KERC_LT1_FULL" else f"{bill.tariff_category} printed EC",
            expected_amount=ec_amt,
            printed_amount=round_half_up_inr(bill.printed_energy_charge) if bill.printed_energy_charge is not None else None,
            diff_amount=0.0,
            status="OK",
            owner="OK",
            meaning_en="Base cost of actual electricity consumed.",
            meaning_kn="ಬಳಸಿದ ವಿದ್ಯುತ್‌ಗೆ ಮೂಲ ವಿದ್ಯುತ್ ಶುಲ್ಕ.",
        ),
        BillLineItem(
            code="fppca",
            label_en="FPPCA (Fuel Adjustment)",
            label_kn="ಇಂಧನ ಹೊಂದಾಣಿಕೆ (FPPCA)",
            formula_shown=f"{chargeable_u:g} u × ₹{bill.fppca_rate:.2f}/u",
            expected_amount=fppca_amt,
            printed_amount=round_half_up_inr(bill.printed_fppca_charge) if bill.printed_fppca_charge is not None else None,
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
            formula_shown=f"{chargeable_u:g} u × ₹{pg_rate:.2f}/u",
            expected_amount=pg_amt,
            printed_amount=round_half_up_inr(bill.printed_pg_charge) if bill.printed_pg_charge is not None else None,
            diff_amount=0.0,
            status="POLICY_INFO" if pg_amt != 0.0 else "OK",
            owner="KERC_POLICY" if pg_amt != 0.0 else "OK",
            meaning_en="Government of Karnataka Pension & Gratuity surcharge per unit.",
            meaning_kn="ಕರ್ನಾಟಕ ಸರ್ಕಾರದ ಪಿಂಚಣಿ ಮತ್ತು ಗ್ರಾಚ್ಯುಟಿ ಶುಲ್ಕ.",
        ),
        BillLineItem(
            code="electricity_tax",
            label_en="Electricity Tax (9%)",
            label_kn="ವಿದ್ಯುತ್ ತೆರಿಗೆ (9%)",
            formula_shown=tax_formula,
            expected_amount=expected_tax_line,
            printed_amount=round_half_up_inr(bill.printed_tax),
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
            expected_amount=-gj_saved if gj_saved > 0.0 else 0.0,
            printed_amount=round_half_up_inr(bill.printed_gj_subsidy) if bill.printed_gj_subsidy is not None else None,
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
            expected_amount=round_half_up_inr(bill.arrears),
            printed_amount=round_half_up_inr(bill.arrears),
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
            expected_amount=round_half_up_inr(bill.iod_credit),
            printed_amount=round_half_up_inr(bill.iod_credit),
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
            printed_amount=round_half_up_inr(bill.interest_charged),
            diff_amount=round_half_up_inr(bill.interest_charged) if due_date_audit.violation else 0.0,
            status=due_status,  # type: ignore[arg-type]
            owner=due_owner,  # type: ignore[arg-type]
            meaning_en="KERC June 2026 order mandates at least 15 clear days from the actual bill issue date.",
            meaning_kn="ಬಿಲ್ ನೀಡಿದ ದಿನಾಂಕದಿಂದ ಕನಿಷ್ಠ 15 ದಿನಗಳ ಪಾವತಿ ಅವಧಿ ಕಡ್ಡಾಯ (KERC ನಿಯಮ).",
        ),
    ]

    if bill.solar_rebate != 0.0:
        solar_abs = float(_q(abs(_d(bill.solar_rebate))))
        items.append(
            BillLineItem(
                code="solar_rebate",
                label_en="Rooftop Solar (SRTPV) Rebate",
                label_kn="ಸೌರಶಕ್ತಿ (SRTPV) ರಿಯಾಯಿತಿ",
                formula_shown=f"Printed solar rebate (-₹{solar_abs:.2f})",
                expected_amount=-solar_abs,
                printed_amount=-solar_abs,
                diff_amount=0.0,
                status="POLICY_INFO",
                owner="KERC_POLICY",
                meaning_en="KERC rooftop solar rebate / net-metering credit deducted from demand.",
                meaning_kn="ಮೇಲ್ಛಾವಣಿ ಸೌರಶಕ್ತಿ ಬಳಕೆದಾರರಿಗೆ ನೀಡುವ ರಿಯಾಯಿತಿ / ಕ್ರೆಡಿಟ್.",
            )
        )

    total_pen = float(_resolve_total_penalty(bill))
    if total_pen > 0.0:
        items.append(
            BillLineItem(
                code="ex_load_penalty",
                label_en="Excess Load / MD / PF Penalty",
                label_kn="ಹೆಚ್ಚುವರಿ ಲೋಡ್ / PF ದಂಡ",
                formula_shown=f"Recorded MD {bill.recorded_md_kw:g} kW vs Sanctioned {l_kw:g} kW",
                expected_amount=total_pen,
                printed_amount=total_pen,
                diff_amount=0.0,
                status="ACTION_USER",
                owner="USER",
                meaning_en="Penalty charged when peak recorded demand (MD) exceeds sanctioned kW or PF drops.",
                meaning_kn="ಮಂಜೂರಾದ ಲೋಡ್‌ಗಿಂತ ಹೆಚ್ಚು ವಿದ್ಯುತ್ ಬಳಸಿದಾಗ ಅಥವಾ PF ಕಡಿಮೆಯಾದಾಗ ವಿಧಿಸುವ ದಂಡ.",
            )
        )

    for idx, adj in enumerate(bill.other_adjustments):
        if not isinstance(adj, dict):
            continue
        amt = round_half_up_inr(adj.get("amount", 0.0))
        if amt == 0.0:
            continue
        lbl = str(adj.get("label") or f"Adjustment #{idx + 1}")
        items.append(
            BillLineItem(
                code=f"other_adj_{idx + 1}",
                label_en=lbl,
                label_kn=lbl,
                formula_shown="Printed adjustment line",
                expected_amount=amt,
                printed_amount=amt,
                diff_amount=0.0,
                status="POLICY_INFO",
                owner="KERC_POLICY",
                meaning_en=f"Additional printed regulatory/cess adjustment ({lbl}); verify against slip text.",
                meaning_kn=f"ಬಿಲ್‌ನಲ್ಲಿ ಮುದ್ರಿತವಾದ ಹೆಚ್ಚುವರಿ ಶುಲ್ಕ/ರಿಯಾಯಿತಿ ({lbl}).",
            )
        )

    items.append(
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
            printed_amount=round_half_up_inr(bill.printed_net_payable),
            diff_amount=delta_rupees,
            status="ERROR_BESCOM" if net_error else "OK",
            owner="BESCOM" if net_error else "OK",
            meaning_en="Final sum of all valid charges within ₹1.00 nearest-rupee rounding window.",
            meaning_kn="ಎಲ್ಲಾ ಶುಲ್ಕಗಳ ಅಂತಿಮ ಮೊತ್ತ (₹1.00 ಪೂರ್ಣಾಂಕ ಮಿತಿ ಒಳಗೆ).",
        )
    )
    return items


def _build_responsibility(
    bill: ExtractedBill,
    checksum: ChecksumResult,
    due_date_audit: DueDateCompliance,
    load_rightsizing: LoadRightsizing,
    sched: dict[str, Any],
    *,
    reconciled_total: Optional[float],
    delta_rupees: float,
    cliff_breached: bool,
    delayed_breach: bool,
    true_up_total: float,
    chargeable_units: float,
    cycle_days: int,
    audit_mode: str,
    accounting_identity_passed: bool,
    pro_rata_applied: bool,
    extra_warnings: list[str],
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

    if checksum.passed and (delta_rupees > CHECKSUM_TOLERANCE or not accounting_identity_passed) and reconciled_total is not None:
        title_suffix = (
            "Printed Sub-Lines Do Not Sum to Net Payable"
            if not accounting_identity_passed
            else f"Arithmetic Overcharge of ₹{delta_rupees:.2f}"
        )
        bescom_issues.append(
            ResponsibilityItem(
                title_en=title_suffix,
                title_kn=f"₹{delta_rupees:.2f} ಹೆಚ್ಚುವರಿ ಬಿಲ್ ವ್ಯತ್ಯಾಸ",
                detail_en=(
                    f"Printed Net Payable is ₹{bill.printed_net_payable:,.2f}, whereas verified "
                    f"recomputation gives ₹{reconciled_total:,.2f} (gap ₹{delta_rupees:.2f} > ₹1.00 tolerance)."
                ),
                detail_kn=f"ಮುದ್ರಿತ ಮೊತ್ತ ₹{bill.printed_net_payable:,.2f} ಮತ್ತು ಪರಿಶೀಲಿತ ಲೆಕ್ಕಾಚಾರ ₹{reconciled_total:,.2f} ನಡುವೆ ವ್ಯತ್ಯಾಸವಿದೆ.",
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
            compute_cliff_jump(
                bill.sanc_load_kw,
                bill.gj_eligible_units,
                bill.fppca_rate,
                fixed_per_kw=float(sched["fixed_per_kw"]),
                energy_flat=float(sched["energy_flat"]),
                pg_per_unit=float(sched["pg_per_unit"]),
                tax_rate=float(sched["tax_rate"]),
            )
            if cliff_breached
            else None
        )
        bescom_issues.append(
            ResponsibilityItem(
                title_en=f"Delayed {cycle_days}-Day Cycle Broke Gruha Jyothi Threshold",
                title_kn=f"{cycle_days} ದಿನಗಳ ವಿಳಂಬಿತ ಬಿಲ್ ಚಕ್ರದಿಂದ ಗೃಹ ಜ್ಯೋತಿ ನಷ್ಟ",
                detail_en=(
                    f"Billing period stretched to {cycle_days} days (>31 normal cycle), pushing "
                    f"cumulative reading to {bill.billed_units:g} u."
                ),
                detail_kn=f"ಬಿಲ್ ಅವಧಿ {cycle_days} ದಿನಗಳಿಗೆ ವಿಸ್ತರಿಸಿದ್ದರಿಂದ {bill.billed_units:g} ಯೂನಿಟ್ ಮೀರಿದೆ.",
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

    if cliff_breached and cycle_days <= NORMAL_CYCLE_MAX_DAYS:
        jump = compute_cliff_jump(
            bill.sanc_load_kw,
            bill.gj_eligible_units,
            bill.fppca_rate,
            fixed_per_kw=float(sched["fixed_per_kw"]),
            energy_flat=float(sched["energy_flat"]),
            pg_per_unit=float(sched["pg_per_unit"]),
            tax_rate=float(sched["tax_rate"]),
        )
        user_side_actions.append(
            ResponsibilityItem(
                title_en="Normal-Cycle Usage Crossed 200-Unit Gruha Jyothi Cliff",
                title_kn="ಸಾಮಾನ್ಯ ಅವಧಿಯಲ್ಲಿ ಬಳಕೆ 200 ಯೂನಿಟ್ ಮಿತಿಯನ್ನು ಮೀರಿದೆ",
                detail_en=(
                    f"{bill.billed_units:g} u in a normal {cycle_days}-day cycle reset Sub-Total-2 subsidy "
                    f"to ₹0, adding ₹{jump:,.2f} overnight."
                ),
                detail_kn=f"{cycle_days} ದಿನಗಳಲ್ಲಿ {bill.billed_units:g} ಯೂನಿಟ್ ಬಳಸಿದ್ದರಿಂದ ಸಬ್ಸಿಡಿ ₹0 ಗೆ ಇಳಿದಿದೆ.",
                impact_inr=jump,
                action_en="Use Tab 2 Weather Forecaster & Tab 3 Creep Audit to keep next cycle safely ≤ 200 u.",
                action_kn="ಮುಂದಿನ ತಿಂಗಳು ≤200 u ಒಳಗೆ ಇರಲು ಟ್ಯಾಬ್ 2 ಮತ್ತು ಟ್ಯಾಬ್ 3 ಬಳಸಿ.",
            )
        )

    total_pen = float(_resolve_total_penalty(bill))
    if total_pen > 0.0:
        user_side_actions.append(
            ResponsibilityItem(
                title_en=f"Excess Load / MD / PF Penalty Charged (₹{total_pen:,.2f})",
                title_kn=f"ಹೆಚ್ಚುವರಿ ಲೋಡ್ / MD / PF ದಂಡ ವಿಧಿಸಲಾಗಿದೆ (₹{total_pen:,.2f})",
                detail_en=(
                    f"Recorded MD ({bill.recorded_md_kw:g} kW) or Power Factor incurred ₹{total_pen:,.2f} penalty."
                ),
                detail_kn=f"ದಾಖಲಾದ ಬೇಡಿಕೆ ({bill.recorded_md_kw:g} kW) ಅಥವಾ PF ಕಾರಣದಿಂದ ₹{total_pen:,.2f} ದಂಡ ವಿಧಿಸಲಾಗಿದೆ.",
                impact_inr=total_pen,
                action_en="Avoid running geyser + AC + induction simultaneously, or apply online to upgrade Sanctioned kW.",
                action_kn="ಗೀಸರ್ + ಎಸಿ ಒಟ್ಟಿಗೆ ಬಳಸುವುದನ್ನು ತಪ್ಪಿಸಿ ಅಥವಾ ಆನ್‌ಲೈನ್ ಮೂಲಕ ಲೋಡ್ ಹೆಚ್ಚಿಸಿ.",
            )
        )

    if audit_mode == "UNIVERSAL_LEDGER_NON_LT1":
        kerc_policy_notes.append(
            ResponsibilityItem(
                title_en=f"Commercial / Non-LT-1 Bill ({bill.utility_name} {bill.tariff_category}) — Universal Ledger",
                title_kn=f"ವಾಣಿಜ್ಯ / LT-1 ಅಲ್ಲದ ಬಿಲ್ ({bill.utility_name} {bill.tariff_category})",
                detail_en=(
                    "Verified via Universal Accounting Ledger (meter subtraction + printed sub-line sum + "
                    "KERC 15-day due window) without applying domestic LT-1 ₹5.80 rates."
                ),
                detail_kn="ಗೃಹ ಬಳಕೆ LT-1 ದರಗಳನ್ನು ಹೇರದೆ ಸಾರ್ವತ್ರಿಕ ಲೆಕ್ಕಾಚಾರದ ಮೂಲಕ ಪರಿಶೀಲಿಸಲಾಗಿದೆ.",
                impact_inr=None,
                action_en="Check line-by-line sum above; escalate only if arithmetic or due window fails.",
                action_kn="ಮೇಲಿನ ಸಾಲುಗಳ ಮೊತ್ತ ಮತ್ತು ಪಾವತಿ ಅವಧಿಯನ್ನು ಪರಿಶೀಲಿಸಿ.",
            )
        )

    if pro_rata_applied:
        kerc_policy_notes.append(
            ResponsibilityItem(
                title_en=f"Pro-Rata Fixed Charge Applied ({cycle_days}/30 Days)",
                title_kn=f"ಪ್ರಮಾಣಾನುಗುಣ ನಿಗದಿತ ಶುಲ್ಕ ({cycle_days}/30 ದಿನಗಳು)",
                detail_en=f"BESCOM billed fixed load proportionally for this {cycle_days}-day partial/extended cycle.",
                detail_kn=f"{cycle_days} ದಿನಗಳ ಅವಧಿಗೆ ಪ್ರಮಾಣಾನುಗುಣ ನಿಗದಿತ ಶುಲ್ಕ ವಿಧಿಸಲಾಗಿದೆ.",
                impact_inr=None,
                action_en="Valid pro-rata calculation.",
                action_kn="ಸರಿಯಾದ ಪ್ರಮಾಣಾನುಗುಣ ಲೆಕ್ಕಾಚಾರ.",
            )
        )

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

    if bill.solar_rebate != 0.0:
        solar_abs = float(_q(abs(_d(bill.solar_rebate))))
        kerc_policy_notes.append(
            ResponsibilityItem(
                title_en=f"Rooftop Solar (SRTPV) Rebate (-₹{solar_abs:,.2f})",
                title_kn=f"ಸೌರಶಕ್ತಿ (SRTPV) ರಿಯಾಯಿತಿ (-₹{solar_abs:,.2f})",
                detail_en="Solar rooftop generation rebate deducted from current demand.",
                detail_kn="ಸೌರಶಕ್ತಿ ಉತ್ಪಾದನೆ ರಿಯಾಯಿತಿಯನ್ನು ಬಿಲ್‌ನಿಂದ ಕಳೆಯಲಾಗಿದೆ.",
                impact_inr=solar_abs,
                action_en="Verify rebate matches your net-metering agreement.",
                action_kn="ನಿಮ್ಮ ಸೌರಶಕ್ತಿ ರಿಯಾಯಿತಿಯನ್ನು ಪರಿಶೀಲಿಸಿ.",
            )
        )

    if bill.iod_credit < 0.0:
        iod_abs = float(_q(abs(_d(bill.iod_credit))))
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

    pg_rate = float(sched["pg_per_unit"])
    if audit_mode == "KERC_LT1_FULL" and chargeable_units > 0.0 and (bill.fppca_rate != 0.0 or pg_rate > 0.0):
        reg_pass_through = float(_q(_d(chargeable_units) * (_d(bill.fppca_rate) + _d(pg_rate))))
        kerc_policy_notes.append(
            ResponsibilityItem(
                title_en=(
                    "FPPCA Credit Offsets GOK P&G (Net ₹0.00)"
                    if reg_pass_through == 0.0
                    else f"FPPCA & GOK P&G Pass-Through (₹{reg_pass_through:,.2f})"
                ),
                title_kn=(
                    "FPPCA ಕ್ರೆಡಿಟ್ ಮತ್ತು P&G ಸಮತೋಲನ (₹0.00)"
                    if reg_pass_through == 0.0
                    else f"FPPCA ಮತ್ತು P&G ನಿಯಂತ್ರಕ ಶುಲ್ಕ (₹{reg_pass_through:,.2f})"
                ),
                detail_en=(
                    f"KERC monthly fuel adjustment (₹{bill.fppca_rate:.2f}/u) and GOK P&G surcharge "
                    f"(₹{pg_rate:.2f}/u) applied on {chargeable_units:g} chargeable units."
                ),
                detail_kn=f"{chargeable_units:g} ಯೂನಿಟ್‌ಗಳಿಗೆ KERC FPPCA ಮತ್ತು ಸರ್ಕಾರಿ P&G ಶುಲ್ಕ ಅನ್ವಯವಾಗಿದೆ.",
                impact_inr=reg_pass_through,
                action_en="Standard tariff pass-through; verify only if total deviates by > ₹1.00.",
                action_kn="ಪ್ರಮಾಣಿತ ನಿಯಂತ್ರಕ ಶುಲ್ಕ—ದೂರು ಅಗತ್ಯವಿಲ್ಲ.",
            )
        )

    for warn in extra_warnings:
        kerc_policy_notes.append(
            ResponsibilityItem(
                title_en="Input Boundary Clamped Safely",
                title_kn="ಇನ್‌ಪುಟ್ ಮಿತಿ ಸುರಕ್ಷಿತವಾಗಿ ಸರಿಹೊಂದಿಸಲಾಗಿದೆ",
                detail_en=warn,
                detail_kn=warn,
                impact_inr=None,
                action_en="Review printed cycle days on the slip if needed.",
                action_kn="ಅಗತ್ಯವಿದ್ದರೆ ಬಿಲ್ ಮೇಲಿನ ದಿನಗಳನ್ನು ಪರಿಶೀಲಿಸಿ.",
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
            headline_en = "No BESCOM Error — Actionable Usage/Load Item on Your Side"
            headline_kn = "ಬೆಸ್ಕಾಂ ದೋಷವಿಲ್ಲ — ನಿಮ್ಮ ಬಳಕೆ/ಲೋಡ್ ಕಡೆ ಗಮನಿಸಿ"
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
    """Run 4-layer immune audit: checksum gate, Decimal FY schedule/universal ledger, due-date guard, and router."""
    cycle_days, cycle_warn = _effective_cycle_days(bill)
    extra_warnings = [cycle_warn] if cycle_warn else []
    sched = resolve_tariff_schedule(bill.bill_period_end, bill)
    due_date_audit = check_due_date_compliance(bill)
    checksum = run_checksum_gate(bill)
    is_lt1 = _is_lt1_bescom(bill)
    audit_mode = "KERC_LT1_FULL" if is_lt1 else "UNIVERSAL_LEDGER_NON_LT1"
    tariff_source = str(sched["tariff_source"]) if is_lt1 else "UNIVERSAL_PRINTED_SUM"

    true_up_total_d = _q(_d(bill.fy25_true_up_ec) + _d(bill.fy25_true_up_tax))
    solar_ded_d = _q(abs(_d(bill.solar_rebate)))
    penalty_d = _resolve_total_penalty(bill)
    other_sum_d = _resolve_other_adjustments_sum(bill)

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
            sched,
            effective_fixed=0.0,
            reconciled_total=None,
            delta_rupees=0.0,
            cliff_breached=False,
            delayed_breach=False,
            pro_rata_applied=False,
            cycle_days=cycle_days,
            audit_mode=audit_mode,
            accounting_identity_passed=True,
        )
        responsibility = _build_responsibility(
            bill,
            checksum,
            due_date_audit,
            empty_load,
            sched,
            reconciled_total=None,
            delta_rupees=0.0,
            cliff_breached=False,
            delayed_breach=False,
            true_up_total=float(true_up_total_d),
            chargeable_units=bill.billed_units,
            cycle_days=cycle_days,
            audit_mode=audit_mode,
            accounting_identity_passed=True,
            pro_rata_applied=False,
            extra_warnings=extra_warnings,
        )
        return AuditResponse(
            status="CHECKSUM_FAILED",
            reconciled_total=None,
            printed_net_payable=round_half_up_inr(bill.printed_net_payable),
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
            audit_mode=audit_mode,
            tariff_fy_used=str(sched["fy"]),
            tariff_source=tariff_source,
            accounting_identity_passed=True,
        )

    u = bill.billed_units
    cliff = float(sched["gj_cliff_units"])
    e = _effective_gj_cap(bill, cliff)
    l_kw = bill.sanc_load_kw
    fixed_rate_d = sched["fixed_per_kw"]
    energy_rate_d = sched["energy_flat"]
    pg_rate_d = sched["pg_per_unit"]
    tax_rate_d = sched["tax_rate"]
    bundle_d = energy_rate_d + _d(bill.fppca_rate) + pg_rate_d + (tax_rate_d * energy_rate_d)
    pro_rata_applied = False

    printed_sum_d = _compute_printed_line_sum(
        bill,
        solar_deduction=solar_ded_d,
        total_penalty=penalty_d,
        true_up_total=true_up_total_d,
        other_sum=other_sum_d,
    )

    if not is_lt1:
        # Universal Ledger mode (Commercial LT-3 / Institutional / other ESCOMs)
        effective_fixed_d = _q(bill.printed_fixed_charge) if bill.printed_fixed_charge is not None else ZERO_D
        if printed_sum_d is not None:
            reconciled_d = printed_sum_d
            effective_usage_d = _q(
                _d(bill.printed_energy_charge)
                + _d(bill.printed_fppca_charge)
                + _d(bill.printed_pg_charge)
                + _d(bill.printed_tax)
            )
        else:
            reconciled_d = _q(bill.printed_net_payable)
            effective_usage_d = max(ZERO_D, reconciled_d - true_up_total_d)
        chargeable_units = u
        cliff_breached = False
        delayed_breach = False
    else:
        if e > 0.0 and u <= e and u <= cliff:
            effective_fixed_d = ZERO_D
            effective_usage_d = ZERO_D
            cur_demand_d = ZERO_D
            chargeable_units = 0.0
        elif e > 0.0 and e < u <= cliff:
            effective_fixed_d = ZERO_D
            chargeable_units = u - e
            effective_usage_d = _q(_d(chargeable_units) * bundle_d)
            cur_demand_d = effective_usage_d
        else:
            billable_kw = _d(max(1.0, l_kw)) if l_kw > 0.0 else ZERO_D
            std_fixed_d = _q(billable_kw * fixed_rate_d)
            effective_fixed_d = std_fixed_d
            if cycle_days != 30 and bill.printed_fixed_charge is not None and std_fixed_d > ZERO_D:
                pro_rata_d = _q(billable_kw * fixed_rate_d * Decimal(cycle_days) / Decimal(30))
                if abs(_d(bill.printed_fixed_charge) - pro_rata_d) <= Decimal("1.00") and abs(_d(bill.printed_fixed_charge) - std_fixed_d) > Decimal("1.00"):
                    effective_fixed_d = pro_rata_d
                    pro_rata_applied = True
            chargeable_units = u
            effective_usage_d = _q(_d(u) * bundle_d)
            cur_demand_d = _q(effective_fixed_d + effective_usage_d)

        reconciled_d = _q(
            cur_demand_d
            - solar_ded_d
            + penalty_d
            + _d(bill.interest_charged)
            + true_up_total_d
            + _d(bill.arrears)
            + _d(bill.iod_credit)
            + other_sum_d
        )
        cliff_breached = (e > 0.0) and (u > cliff)
        delayed_breach = (cycle_days > NORMAL_CYCLE_MAX_DAYS) and (
            cliff_breached or (e > 0.0 and u > e)
        )

    printed_net_d = _q(bill.printed_net_payable)
    delta_d = _q(abs(printed_net_d - reconciled_d))
    reconciled_total = float(reconciled_d)
    delta_rupees = float(delta_d)

    # Check A: Internal Printed-Line Accounting Identity
    if printed_sum_d is not None:
        accounting_identity_passed = abs(printed_sum_d - printed_net_d) <= Decimal("1.00")
    else:
        accounting_identity_passed = True

    is_credit_balance = (reconciled_d < ZERO_D) or (printed_net_d < ZERO_D)
    effective_fixed = float(effective_fixed_d)
    effective_usage = float(effective_usage_d)
    true_up_total = float(true_up_total_d)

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
        fixed_per_kw=float(fixed_rate_d),
    )

    triggers: list[str] = []
    if not accounting_identity_passed and printed_sum_d is not None:
        gap = float(_q(abs(printed_sum_d - printed_net_d)))
        triggers.append(
            f"Internal addition error of Rs. {gap:.2f}: printed sub-lines sum to Rs. {float(printed_sum_d):.2f} "
            f"but printed Net Payable is Rs. {float(printed_net_d):.2f}."
        )
    elif delta_rupees > CHECKSUM_TOLERANCE:
        triggers.append(
            f"Overbilling discrepancy of Rs. {delta_rupees:.2f} (> Rs. 1.00 tolerance): "
            f"printed Rs. {float(printed_net_d):.2f} vs recomputed Rs. {reconciled_total:.2f}."
        )
    if delayed_breach:
        triggers.append(
            f"Delayed {cycle_days}-day billing cycle (>31 days) pushed usage past "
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
            aee_copy_text=_build_aee_copy_text(
                bill, reconciled_total, triggers, due_date_audit, cycle_days=cycle_days
            ),
        )
    else:
        status = "VALID"
        anomaly_card = AnomalyCard(unlocked=False, triggers=[], aee_copy_text=None)

    line_items = _build_line_items(
        bill,
        checksum,
        due_date_audit,
        load_rightsizing,
        sched,
        effective_fixed=effective_fixed,
        reconciled_total=reconciled_total,
        delta_rupees=delta_rupees,
        cliff_breached=cliff_breached,
        delayed_breach=delayed_breach,
        pro_rata_applied=pro_rata_applied,
        cycle_days=cycle_days,
        audit_mode=audit_mode,
        accounting_identity_passed=accounting_identity_passed,
    )
    responsibility = _build_responsibility(
        bill,
        checksum,
        due_date_audit,
        load_rightsizing,
        sched,
        reconciled_total=reconciled_total,
        delta_rupees=delta_rupees,
        cliff_breached=cliff_breached,
        delayed_breach=delayed_breach,
        true_up_total=true_up_total,
        chargeable_units=chargeable_units,
        cycle_days=cycle_days,
        audit_mode=audit_mode,
        accounting_identity_passed=accounting_identity_passed,
        pro_rata_applied=pro_rata_applied,
        extra_warnings=extra_warnings,
    )

    return AuditResponse(
        status=status,
        reconciled_total=reconciled_total,
        printed_net_payable=float(printed_net_d),
        delta_rupees=delta_rupees,
        is_credit_balance=is_credit_balance,
        cliff_breached=cliff_breached,
        waterfall=waterfall,
        load_rightsizing=load_rightsizing,
        anomaly_card=anomaly_card,
        due_date_audit=due_date_audit,
        line_items=line_items,
        responsibility=responsibility,
        audit_mode=audit_mode,
        tariff_fy_used=str(sched["fy"]),
        tariff_source=tariff_source,
        accounting_identity_passed=accounting_identity_passed,
    )


def analyze_creep(req: CreepRequest) -> CreepResponse:
    """Compute hourly phantom draw, 30-day projected waste, and severity band."""
    hourly_kwh = round(max(0.0, req.reading_2 - req.reading_1) / max(0.1, req.hours_elapsed), 3)
    monthly_phantom_units = round(hourly_kwh * 24.0 * 30.0, 1)
    monthly_cost_inr = float(_q(_d(monthly_phantom_units) * _d(unit_bundle_rate(req.fppca_rate))))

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
