"""15-case KERC FY 2026-27 LT-1 truth suite (T01-T15) + creep/cliff verification."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from schemas import CreepRequest, ExtractedBill  # noqa: E402
from tariff_engine import (  # noqa: E402
    ENERGY_RATE_FLAT,
    TAX_RATE_EC_ONLY,
    analyze_creep,
    audit_bescom_bill,
    compute_cliff_jump,
)


def _make_bill(
    *,
    sanc_load_kw: float,
    billed_units: float,
    gj_eligible_units: float,
    fppca_rate: float,
    printed_net_payable: float,
    recorded_md_kw: float = 1.0,
    cycle_days: int = 30,
    fy25_true_up_ec: float = 0.0,
    fy25_true_up_tax: float = 0.0,
    arrears: float = 0.0,
    iod_credit: float = 0.0,
    interest_charged: float = 0.0,
    is_estimated_bill: bool = False,
    bill_issue_date: str | None = None,
    due_date: str | None = None,
    pres_rdg: float | None = None,
    prev_rdg: float = 10000.0,
    printed_tax: float | None = None,
) -> ExtractedBill:
    """Build a consistent ExtractedBill fixture for tariff truth-table testing."""
    actual_pres = prev_rdg + billed_units if pres_rdg is None else pres_rdg
    if printed_tax is None:
        if gj_eligible_units > 0.0 and billed_units <= gj_eligible_units and billed_units <= 200.0:
            chargeable = 0.0
        elif gj_eligible_units > 0.0 and gj_eligible_units < billed_units <= 200.0:
            chargeable = billed_units - gj_eligible_units
        else:
            chargeable = billed_units
        actual_tax = round(chargeable * ENERGY_RATE_FLAT * TAX_RATE_EC_ONLY, 2)
    else:
        actual_tax = printed_tax

    return ExtractedBill(
        bill_period_start="2026-10-13",
        bill_period_end="2026-11-13",
        cycle_days=cycle_days,
        sanc_load_kw=sanc_load_kw,
        recorded_md_kw=recorded_md_kw,
        pres_rdg=actual_pres,
        prev_rdg=prev_rdg,
        constant=1.0,
        billed_units=billed_units,
        gj_eligible_units=gj_eligible_units,
        fppca_rate=fppca_rate,
        printed_tax=actual_tax,
        fy25_true_up_ec=fy25_true_up_ec,
        fy25_true_up_tax=fy25_true_up_tax,
        arrears=arrears,
        iod_credit=iod_credit,
        interest_charged=interest_charged,
        printed_net_payable=printed_net_payable,
        is_estimated_bill=is_estimated_bill,
        bill_issue_date=bill_issue_date,
        due_date=due_date,
    )


def test_t01_real_nov_2026_slip() -> None:
    bill = _make_bill(
        sanc_load_kw=3.0,
        billed_units=7.0,
        gj_eligible_units=0.0,
        fppca_rate=0.20,
        cycle_days=31,
        recorded_md_kw=1.0,
        prev_rdg=49924.0,
        pres_rdg=49931.0,
        fy25_true_up_ec=247.33,
        fy25_true_up_tax=22.26,
        printed_net_payable=768.00,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.reconciled_total == 767.69
    assert res.delta_rupees == 0.31
    assert res.anomaly_card.unlocked is False
    assert [w.pct for w in res.waterfall] == [58.6, 35.1, 6.3]
    assert res.load_rightsizing.over_sanctioned is True
    assert res.load_rightsizing.excess_kw == 2.0
    assert res.load_rightsizing.annual_savings_min == 1800
    assert res.load_rightsizing.annual_savings_max == 3600


def test_t02_ocr_typo_caught_halts_audit() -> None:
    bill = _make_bill(
        sanc_load_kw=3.0,
        billed_units=7.0,
        gj_eligible_units=0.0,
        fppca_rate=0.20,
        prev_rdg=49924.0,
        pres_rdg=49934.0,  # Typo: 49934 - 49924 = 10 != 7
        printed_net_payable=768.00,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "CHECKSUM_FAILED"
    assert res.reconciled_total is None
    assert "10" in res.anomaly_card.triggers[0]
    assert res.anomaly_card.unlocked is False


def test_t03_gj_zero_bill() -> None:
    bill = _make_bill(
        sanc_load_kw=2.0,
        billed_units=120.0,
        gj_eligible_units=150.0,
        fppca_rate=0.38,
        printed_net_payable=0.0,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.reconciled_total == 0.00
    assert res.waterfall[0].amount == 0.00
    assert res.anomaly_card.unlocked is False


def test_t04_gj_exact_cap() -> None:
    bill = _make_bill(
        sanc_load_kw=2.0,
        billed_units=150.0,
        gj_eligible_units=150.0,
        fppca_rate=0.38,
        printed_net_payable=0.0,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.reconciled_total == 0.00
    assert res.anomaly_card.unlocked is False


def test_t05_gj_199_units_fixed_waived() -> None:
    bill = _make_bill(
        sanc_load_kw=2.0,
        billed_units=199.0,
        gj_eligible_units=150.0,
        fppca_rate=0.38,
        printed_net_payable=346.00,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.reconciled_total == 345.55
    assert res.waterfall[0].amount == 0.00
    assert res.cliff_breached is False


def test_t06_gj_200_unit_ceiling_fixed_waived() -> None:
    bill = _make_bill(
        sanc_load_kw=2.0,
        billed_units=200.0,
        gj_eligible_units=150.0,
        fppca_rate=0.38,
        printed_net_payable=353.00,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.reconciled_total == 352.60
    assert res.waterfall[0].amount == 0.00
    assert res.cliff_breached is False


def test_t07_201_unit_cliff_2kw() -> None:
    bill = _make_bill(
        sanc_load_kw=2.0,
        billed_units=201.0,
        gj_eligible_units=150.0,
        fppca_rate=0.38,
        printed_net_payable=1717.00,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.reconciled_total == 1717.45
    assert res.cliff_breached is True
    assert compute_cliff_jump(2.0, 150.0, 0.38) == 1371.90


def test_t08_201_unit_cliff_4kw() -> None:
    bill = _make_bill(
        sanc_load_kw=4.0,
        billed_units=201.0,
        gj_eligible_units=150.0,
        fppca_rate=0.38,
        printed_net_payable=2017.00,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.reconciled_total == 2017.45
    assert res.cliff_breached is True
    assert compute_cliff_jump(4.0, 150.0, 0.38) == 1671.90


def test_t09_negative_iod_credit() -> None:
    bill = _make_bill(
        sanc_load_kw=3.0,
        billed_units=10.0,
        gj_eligible_units=0.0,
        fppca_rate=0.20,
        iod_credit=-3500.00,
        printed_net_payable=-2981.00,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.reconciled_total == -2981.28
    assert res.is_credit_balance is True
    assert res.anomaly_card.unlocked is False


def test_t10_delayed_38_day_cycle_unlocks_aee_card() -> None:
    bill = _make_bill(
        sanc_load_kw=2.0,
        billed_units=215.0,
        gj_eligible_units=150.0,
        fppca_rate=0.38,
        cycle_days=38,
        recorded_md_kw=1.6,
        printed_net_payable=1816.00,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "FLAGGED"
    assert res.reconciled_total == 1816.18
    assert res.cliff_breached is True
    assert res.anomaly_card.unlocked is True
    assert res.anomaly_card.aee_copy_text is not None
    assert "Sec 56(1) Proviso" in res.anomaly_card.aee_copy_text


def test_t11_genuine_overbilling_flagged() -> None:
    bill = _make_bill(
        sanc_load_kw=2.0,
        billed_units=100.0,
        gj_eligible_units=0.0,
        fppca_rate=0.20,
        printed_net_payable=1250.00,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "FLAGGED"
    assert res.reconciled_total == 987.20
    assert res.delta_rupees == 262.80
    assert res.anomaly_card.unlocked is True
    assert "Sec 56(1) Proviso" in (res.anomaly_card.aee_copy_text or "")


def test_t12_estimated_door_lock_flagged() -> None:
    bill = _make_bill(
        sanc_load_kw=2.0,
        billed_units=180.0,
        gj_eligible_units=150.0,
        fppca_rate=0.38,
        is_estimated_bill=True,
        printed_net_payable=212.00,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "FLAGGED"
    assert res.reconciled_total == 211.56
    assert res.anomaly_card.unlocked is True


def test_t13_rounding_boundary_within_one_rupee() -> None:
    bill = _make_bill(
        sanc_load_kw=3.0,
        billed_units=10.0,
        gj_eligible_units=0.0,
        fppca_rate=0.20,
        printed_net_payable=519.00,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.reconciled_total == 518.72
    assert res.delta_rupees == 0.28
    assert res.anomaly_card.unlocked is False


def test_t14_non_gj_zero_usage_fixed_only() -> None:
    bill = _make_bill(
        sanc_load_kw=2.0,
        billed_units=0.0,
        gj_eligible_units=0.0,
        fppca_rate=0.20,
        printed_net_payable=300.00,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.reconciled_total == 300.00


def test_t15_optimal_load_check_not_over_sanctioned() -> None:
    bill = _make_bill(
        sanc_load_kw=2.0,
        billed_units=50.0,
        gj_eligible_units=0.0,
        fppca_rate=0.20,
        recorded_md_kw=1.8,
        printed_net_payable=644.00,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.reconciled_total == 643.60
    assert res.load_rightsizing.over_sanctioned is False
    assert res.load_rightsizing.excess_kw == 0.0


def test_creep_audit_elevated_preset() -> None:
    res = analyze_creep(
        CreepRequest(
            reading_1=49931.0,
            reading_2=49931.35,
            hours_elapsed=1.0,
            fppca_rate=0.20,
        )
    )
    assert res.hourly_kwh == 0.35
    assert res.monthly_phantom_units == 252.0
    assert res.monthly_cost_inr == 1731.74
    assert res.severity == "ELEVATED"


def test_t16_late_issued_bill_after_due_date_unlocks_kerc_aee_card() -> None:
    bill = _make_bill(
        sanc_load_kw=2.0,
        billed_units=140.0,
        gj_eligible_units=0.0,
        fppca_rate=0.20,
        cycle_days=30,
        prev_rdg=10000.0,
        pres_rdg=10140.0,
        interest_charged=42.50,
        printed_net_payable=1305.00,
        bill_issue_date="2026-11-18",
        due_date="2026-11-15",
    )
    res = audit_bescom_bill(bill)
    assert res.status == "FLAGGED"
    assert res.reconciled_total == 1304.58
    assert res.delta_rupees == 0.42
    assert res.due_date_audit.status == "ISSUED_AFTER_DUE"
    assert res.due_date_audit.payment_window_days == -3
    assert res.due_date_audit.lawful_min_due_date == "2026-12-03"
    assert res.due_date_audit.violation is True
    assert res.due_date_audit.contestable_interest_inr == 42.50
    assert res.anomaly_card.unlocked is True
    assert "June 1, 2026" in (res.anomaly_card.aee_copy_text or "")
    assert "2026-12-03" in (res.anomaly_card.aee_copy_text or "")
    assert "42.50" in (res.anomaly_card.aee_copy_text or "")


def test_t17_short_6_day_payment_window_unlocks_kerc_aee_card() -> None:
    bill = _make_bill(
        sanc_load_kw=2.0,
        billed_units=50.0,
        gj_eligible_units=0.0,
        fppca_rate=0.20,
        cycle_days=30,
        printed_net_payable=644.00,
        bill_issue_date="2026-11-18",
        due_date="2026-11-24",
    )
    res = audit_bescom_bill(bill)
    assert res.status == "FLAGGED"
    assert res.due_date_audit.status == "SHORT_WINDOW"
    assert res.due_date_audit.payment_window_days == 6
    assert res.due_date_audit.lawful_min_due_date == "2026-12-03"
    assert res.due_date_audit.violation is True
    assert res.anomaly_card.unlocked is True
    assert "June 1, 2026" in (res.anomaly_card.aee_copy_text or "")


def test_t18_compliant_15_clear_days_keeps_valid_bill_clean() -> None:
    bill = _make_bill(
        sanc_load_kw=3.0,
        billed_units=7.0,
        gj_eligible_units=0.0,
        fppca_rate=0.20,
        cycle_days=31,
        recorded_md_kw=1.0,
        prev_rdg=49924.0,
        pres_rdg=49931.0,
        fy25_true_up_ec=247.33,
        fy25_true_up_tax=22.26,
        printed_net_payable=768.00,
        bill_issue_date="2026-11-13",
        due_date="2026-11-28",
    )
    res = audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.due_date_audit.status == "COMPLIANT"
    assert res.due_date_audit.payment_window_days == 15
    assert res.due_date_audit.violation is False
    assert res.anomaly_card.unlocked is False


def test_t19_line_items_and_responsibility_on_nov_2026_slip() -> None:
    bill = _make_bill(
        sanc_load_kw=3.0,
        billed_units=7.0,
        gj_eligible_units=0.0,
        fppca_rate=0.20,
        cycle_days=31,
        recorded_md_kw=1.0,
        prev_rdg=49924.0,
        pres_rdg=49931.0,
        fy25_true_up_ec=247.33,
        fy25_true_up_tax=22.26,
        printed_net_payable=768.00,
        bill_issue_date="2026-11-13",
        due_date="2026-11-28",
    )
    res = audit_bescom_bill(bill)
    codes = [item.code for item in res.line_items]
    assert codes == [
        "meter_units",
        "fixed_charge",
        "energy_charge",
        "fppca",
        "pg_surcharge",
        "electricity_tax",
        "gj_subsidy",
        "fy25_true_up",
        "arrears",
        "iod_credit",
        "due_window",
        "net_reconciliation",
    ]
    assert all(item.meaning_en and item.meaning_kn for item in res.line_items)
    by_code = {item.code: item for item in res.line_items}
    assert by_code["fixed_charge"].expected_amount == 450.00
    assert by_code["fixed_charge"].status == "ACTION_USER"
    assert by_code["electricity_tax"].expected_amount == 3.65
    assert by_code["electricity_tax"].status == "OK"
    assert by_code["fy25_true_up"].expected_amount == 269.59
    assert by_code["fy25_true_up"].owner == "KERC_POLICY"

    assert res.responsibility.primary_owner == "YOUR_SIDE"
    assert res.responsibility.bescom_issues == []
    assert len(res.responsibility.user_side_actions) == 1
    assert res.responsibility.user_side_actions[0].impact_inr == 3600.0
    assert any(n.impact_inr == 269.59 for n in res.responsibility.kerc_policy_notes)


def test_t20_mixed_responsibility_bescom_and_user() -> None:
    bill = _make_bill(
        sanc_load_kw=3.0,
        billed_units=50.0,
        gj_eligible_units=0.0,
        fppca_rate=0.20,
        cycle_days=30,
        recorded_md_kw=1.0,
        printed_net_payable=1200.00,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "FLAGGED"
    assert res.responsibility.primary_owner == "MIXED"
    assert len(res.responsibility.bescom_issues) == 1
    assert len(res.responsibility.user_side_actions) == 1
    by_code = {item.code: item for item in res.line_items}
    assert by_code["net_reconciliation"].status == "ERROR_BESCOM"
    assert by_code["fixed_charge"].status == "ACTION_USER"


def test_t21_normal_cycle_201u_cliff_routes_to_your_side() -> None:
    bill = _make_bill(
        sanc_load_kw=2.0,
        billed_units=201.0,
        gj_eligible_units=150.0,
        fppca_rate=0.38,
        cycle_days=30,
        recorded_md_kw=1.6,
        printed_net_payable=1717.00,
    )
    res = audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.responsibility.primary_owner == "YOUR_SIDE"
    assert res.responsibility.bescom_issues == []
    assert any(a.impact_inr == 1371.90 for a in res.responsibility.user_side_actions)


def test_t22_iod_credit_with_optimal_load_routes_to_kerc_policy_valid() -> None:
    bill = _make_bill(
        sanc_load_kw=3.0,
        billed_units=10.0,
        gj_eligible_units=0.0,
        fppca_rate=0.20,
        recorded_md_kw=2.6,
        iod_credit=-3500.00,
        printed_net_payable=-2981.00,
        bill_issue_date="2026-11-13",
        due_date="2026-11-28",
    )
    res = audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.responsibility.primary_owner == "KERC_POLICY_VALID"
    assert res.responsibility.bescom_issues == []
    assert res.responsibility.user_side_actions == []
    assert any(n.impact_inr == 3500.0 for n in res.responsibility.kerc_policy_notes)


def test_t23_real_bill1_gj_excess_with_subtotal1_gross_tax_printed() -> None:
    bill = _make_bill(
        sanc_load_kw=2.0,
        billed_units=132.0,
        gj_eligible_units=95.0,
        fppca_rate=0.20,
        cycle_days=31,
        recorded_md_kw=1.0,
        prev_rdg=8770.0,
        pres_rdg=8902.0,
        printed_tax=68.90,  # Sub-Total-1 gross 9% tax (9% * 132 * 5.80) printed on real slip
        fy25_true_up_ec=30.19,
        fy25_true_up_tax=2.71,
        printed_net_payable=287.00,
        bill_issue_date="2026-11-05",
        due_date="2026-11-19",
    )
    res = audit_bescom_bill(bill)
    assert res.status == "FLAGGED"  # 14-day due window (1 day short of KERC 15-day rule)
    assert res.reconciled_total == 287.16
    assert res.delta_rupees == 0.16
    assert res.due_date_audit.status == "SHORT_WINDOW"
    assert res.due_date_audit.payment_window_days == 14
    assert res.due_date_audit.lawful_min_due_date == "2026-11-20"
    by_code = {item.code: item for item in res.line_items}
    assert by_code["electricity_tax"].status == "OK"
    assert by_code["electricity_tax"].diff_amount == 0.0
    assert by_code["fixed_charge"].expected_amount == 0.0
