"""12-Case 4-Layer Immune Calculation Architecture Tests (FY25-28, Overrides, Commercial, Dual-Proof)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import schemas  # noqa: E402
import tariff_engine  # noqa: E402


def test_imm01_fy2025_26_historical_bill_auto_schedule() -> None:
    # FY 2025-26: fixed=145, energy=5.80, pg=0.36, tax=9% EC
    # bundle = 5.80 + 0.20 + 0.36 + 0.522 = 6.882
    # 2 kW * 145 + 100 * 6.882 = 290 + 688.20 = 978.20
    bill = schemas.ExtractedBill(
        bill_period_start="2025-12-15",
        bill_period_end="2026-01-15",
        cycle_days=31,
        sanc_load_kw=2.0,
        recorded_md_kw=1.6,
        prev_rdg=1000.0,
        pres_rdg=1100.0,
        billed_units=100.0,
        gj_eligible_units=0.0,
        fppca_rate=0.20,
        printed_tax=52.20,
        printed_net_payable=978.00,
    )
    res = tariff_engine.audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.tariff_fy_used == "FY2025-26"
    assert res.tariff_source == "KERC_REGISTRY"
    assert res.reconciled_total == 978.20


def test_imm02_fy2027_28_future_bill_auto_schedule() -> None:
    # FY 2027-28: fixed=160, energy=5.75, pg=0.34, tax=9% EC (0.5175)
    # bundle = 5.75 + 0.20 + 0.34 + 0.5175 = 6.8075
    # 2 kW * 160 + 100 * 6.8075 = 320 + 680.75 = 1000.75
    # EC tax = 100 * 5.75 * 0.09 = 51.75
    bill = schemas.ExtractedBill(
        bill_period_start="2027-05-15",
        bill_period_end="2027-06-15",
        cycle_days=31,
        sanc_load_kw=2.0,
        recorded_md_kw=1.6,
        prev_rdg=2000.0,
        pres_rdg=2100.0,
        billed_units=100.0,
        gj_eligible_units=0.0,
        fppca_rate=0.20,
        printed_tax=51.75,
        printed_net_payable=1001.00,
    )
    res = tariff_engine.audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.tariff_fy_used == "FY2027-28"
    assert res.tariff_source == "KERC_REGISTRY"
    assert res.reconciled_total == 1000.75


def test_imm03_future_2029_slip_printed_rate_override() -> None:
    # Slip prints explicit future rates: fixed=175, energy=6.20, pg=0.35
    # bundle = 6.20 + 0.25 + 0.35 + (0.09*6.20 = 0.558) = 7.358
    # 2 * 175 + 50 * 7.358 = 350 + 367.90 = 717.90
    # tax = 50 * 6.20 * 0.09 = 27.90
    bill = schemas.ExtractedBill(
        bill_period_start="2029-05-01",
        bill_period_end="2029-06-01",
        cycle_days=31,
        sanc_load_kw=2.0,
        recorded_md_kw=1.5,
        prev_rdg=5000.0,
        pres_rdg=5050.0,
        billed_units=50.0,
        fppca_rate=0.25,
        printed_fixed_rate=175.0,
        printed_energy_rate=6.20,
        printed_pg_rate=0.35,
        printed_tax=27.90,
        printed_net_payable=718.00,
    )
    res = tariff_engine.audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.tariff_source == "SLIP_PRINTED_OVERRIDE"
    assert res.reconciled_total == 717.90


def test_imm04_unknown_other_adjustments_surcharge_itemized() -> None:
    # Nov 2026 base: 3 kW * 150 + 10 * 6.872 = 450 + 68.72 = 518.72 + 35.00 Green Energy Cess = 553.72
    bill = schemas.ExtractedBill(
        bill_period_start="2026-10-01",
        bill_period_end="2026-11-01",
        cycle_days=31,
        sanc_load_kw=3.0,
        recorded_md_kw=2.5,
        prev_rdg=1000.0,
        pres_rdg=1010.0,
        billed_units=10.0,
        fppca_rate=0.20,
        printed_tax=5.22,
        other_adjustments=[{"label": "Green Energy Cess", "amount": 35.00}],
        printed_net_payable=554.00,
    )
    res = tariff_engine.audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.reconciled_total == 553.72
    assert any(item.label_en == "Green Energy Cess" and item.expected_amount == 35.00 for item in res.line_items)


def test_imm05_rooftop_solar_srtpv_rebate_deducted() -> None:
    # 3 kW * 150 + 50 * 6.872 = 450 + 343.60 = 793.60 - 75.00 solar rebate = 718.60
    bill = schemas.ExtractedBill(
        bill_period_start="2026-10-01",
        bill_period_end="2026-11-01",
        cycle_days=31,
        sanc_load_kw=3.0,
        recorded_md_kw=2.5,
        prev_rdg=3000.0,
        pres_rdg=3050.0,
        billed_units=50.0,
        fppca_rate=0.20,
        printed_tax=26.10,
        solar_rebate=75.00,
        printed_net_payable=719.00,
    )
    res = tariff_engine.audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.reconciled_total == 718.60
    assert any(item.code == "solar_rebate" and item.expected_amount == -75.00 for item in res.line_items)


def test_imm06_md_and_pf_penalties_reconciled_and_routed_to_user() -> None:
    # 2 kW * 150 + 100 * 6.872 + 200 MD + 50 PF = 300 + 687.20 + 250 = 1237.20
    bill = schemas.ExtractedBill(
        bill_period_start="2026-10-01",
        bill_period_end="2026-11-01",
        cycle_days=31,
        sanc_load_kw=2.0,
        recorded_md_kw=2.9,
        prev_rdg=4000.0,
        pres_rdg=4100.0,
        billed_units=100.0,
        fppca_rate=0.20,
        printed_tax=52.20,
        md_penalty=200.00,
        pf_penalty=50.00,
        printed_net_payable=1237.00,
    )
    res = tariff_engine.audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.reconciled_total == 1237.20
    assert res.responsibility.primary_owner == "YOUR_SIDE"
    assert any(a.impact_inr == 250.0 for a in res.responsibility.user_side_actions)


def test_imm07_pro_rata_18_day_new_connection_fixed_charge() -> None:
    # 2 kW * 150 * (18 / 30) = 180.00 pro-rata fixed + 30 * 6.872 (206.16) = 386.16
    bill = schemas.ExtractedBill(
        bill_period_start="2026-10-13",
        bill_period_end="2026-10-31",
        cycle_days=18,
        sanc_load_kw=2.0,
        recorded_md_kw=1.5,
        prev_rdg=0.0,
        pres_rdg=30.0,
        billed_units=30.0,
        fppca_rate=0.20,
        printed_fixed_charge=180.00,
        printed_energy_charge=174.00,
        printed_fppca_charge=6.00,
        printed_pg_charge=10.50,
        printed_tax=15.66,
        printed_net_payable=386.00,
    )
    res = tariff_engine.audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.reconciled_total == 386.16
    assert res.accounting_identity_passed is True
    assert any("pro-rata" in n.title_en.lower() for n in res.responsibility.kerc_policy_notes)


def test_imm08_commercial_lt3_auto_switches_to_universal_ledger() -> None:
    # Commercial LT-3 at ₹8.50/u (must NOT apply ₹5.80 LT-1 rate!)
    bill = schemas.ExtractedBill(
        utility_name="BESCOM",
        tariff_category="LT-3",
        bill_period_start="2026-10-01",
        bill_period_end="2026-10-31",
        cycle_days=30,
        sanc_load_kw=5.0,
        recorded_md_kw=4.2,
        prev_rdg=10000.0,
        pres_rdg=10200.0,
        billed_units=200.0,
        printed_fixed_charge=1050.00,
        printed_energy_charge=1700.00,
        printed_fppca_charge=40.00,
        printed_pg_charge=70.00,
        printed_tax=153.00,
        printed_net_payable=3013.00,
        bill_issue_date="2026-10-31",
        due_date="2026-11-15",
    )
    res = tariff_engine.audit_bescom_bill(bill)
    assert res.status == "VALID"
    assert res.audit_mode == "UNIVERSAL_LEDGER_NON_LT1"
    assert res.tariff_source == "UNIVERSAL_PRINTED_SUM"
    assert res.accounting_identity_passed is True
    assert res.reconciled_total == 3013.00


def test_imm09_indisputable_printed_addition_error_caught_in_both_modes() -> None:
    # Case A: LT-1 slip whose printed sub-lines sum to 900.00, but printed_net_payable says 1150.00
    lt1_bad = schemas.ExtractedBill(
        tariff_category="LT-1",
        bill_period_end="2026-11-01",
        sanc_load_kw=2.0,
        prev_rdg=1000.0,
        pres_rdg=1087.31,
        billed_units=87.31,
        fppca_rate=0.20,
        printed_fixed_charge=300.00,
        printed_energy_charge=506.40,
        printed_fppca_charge=17.46,
        printed_pg_charge=30.56,
        printed_tax=45.58,
        printed_net_payable=1150.00,
    )
    res_lt1 = tariff_engine.audit_bescom_bill(lt1_bad)
    assert res_lt1.accounting_identity_passed is False
    assert res_lt1.status == "FLAGGED"
    assert res_lt1.anomaly_card.unlocked is True

    # Case B: Commercial LT-3 slip whose lines sum to 900.00, but printed Net Payable says 1150.00
    lt3_bad = schemas.ExtractedBill(
        tariff_category="LT-3",
        prev_rdg=1000.0,
        pres_rdg=1100.0,
        billed_units=100.0,
        printed_fixed_charge=250.00,
        printed_energy_charge=550.00,
        printed_tax=100.00,
        printed_net_payable=1150.00,
    )
    res_lt3 = tariff_engine.audit_bescom_bill(lt3_bad)
    assert res_lt3.audit_mode == "UNIVERSAL_LEDGER_NON_LT1"
    assert res_lt3.accounting_identity_passed is False
    assert res_lt3.reconciled_total == 900.00
    assert res_lt3.delta_rupees == 250.00
    assert res_lt3.status == "FLAGGED"
    assert res_lt3.anomaly_card.unlocked is True


def test_imm10_decimal_round_half_up_precision() -> None:
    # Binary float round(2.675, 2) gives 2.67 in Python; ROUND_HALF_UP must return 2.68
    assert round(2.675, 2) == 2.67
    assert tariff_engine.round_half_up_inr(Decimal("2.675")) == 2.68


def test_imm11_gj_cliff_jumps_across_three_financial_years() -> None:
    # Verify exact cliff jumps across FY25-26, FY26-27, FY27-28 schedules
    j_25 = tariff_engine.compute_cliff_jump(
        2.0, 150.0, 0.38, fixed_per_kw=145.0, energy_flat=5.80, pg_per_unit=0.36
    )
    j_26 = tariff_engine.compute_cliff_jump(
        2.0, 150.0, 0.38, fixed_per_kw=150.0, energy_flat=5.80, pg_per_unit=0.35
    )
    j_27 = tariff_engine.compute_cliff_jump(
        2.0, 150.0, 0.38, fixed_per_kw=160.0, energy_flat=5.75, pg_per_unit=0.34
    )
    assert j_26 == 1371.90
    assert j_25 < j_26 < j_27


def test_imm12_mescom_non_bescom_routes_to_universal_ledger() -> None:
    bill = schemas.ExtractedBill(
        utility_name="MESCOM",
        tariff_category="LT-1",
        prev_rdg=500.0,
        pres_rdg=560.0,
        billed_units=60.0,
        printed_fixed_charge=125.0,
        printed_energy_charge=348.0,
        printed_tax=31.32,
        printed_net_payable=504.0,
    )
    res = tariff_engine.audit_bescom_bill(bill)
    assert res.audit_mode == "UNIVERSAL_LEDGER_NON_LT1"
    assert res.status == "VALID"
    assert res.reconciled_total == 504.32
