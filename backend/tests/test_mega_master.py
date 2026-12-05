"""Mega Master Verification Suite: comprehensive zero-API tests across GJ, Non-GJ, OCR, Dates, and API."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import database  # noqa: E402
import demo_fixtures  # noqa: E402
import forecaster  # noqa: E402
import main  # noqa: E402
import ocr_client  # noqa: E402
import schemas  # noqa: E402
import tariff_engine  # noqa: E402
import weather_client  # noqa: E402


def _bill(**kwargs: object) -> schemas.ExtractedBill:
    defaults: dict[str, object] = {
        "bill_period_start": "2026-10-01",
        "bill_period_end": "2026-10-31",
        "cycle_days": 30,
        "sanc_load_kw": 2.0,
        "recorded_md_kw": 1.2,
        "prev_rdg": 10000.0,
        "pres_rdg": 10000.0,
        "constant": 1.0,
        "billed_units": 0.0,
        "gj_eligible_units": 0.0,
        "fppca_rate": 0.20,
        "printed_tax": 0.0,
        "fy25_true_up_ec": 0.0,
        "fy25_true_up_tax": 0.0,
        "arrears": 0.0,
        "iod_credit": 0.0,
        "interest_charged": 0.0,
        "ex_load_penalty": 0.0,
        "printed_net_payable": 0.0,
        "is_estimated_bill": False,
        "bill_issue_date": "2026-10-31",
        "due_date": "2026-11-15",
    }
    defaults.update(kwargs)
    if "pres_rdg" not in kwargs and "billed_units" in kwargs and not defaults["is_estimated_bill"]:
        defaults["pres_rdg"] = float(defaults["prev_rdg"]) + float(defaults["billed_units"]) / float(defaults["constant"])
    return schemas.ExtractedBill(**defaults)  # type: ignore[arg-type]


# =====================================================================
# 1. GRUHA JYOTHI (GJ) COMPREHENSIVE MATRIX
# =====================================================================
@pytest.mark.parametrize(
    "case_id, bill_kw, exp_status, exp_reconciled, exp_owner, exp_cliff",
    [
        # GJ 0 units consumed
        (
            "GJ_ZERO_USAGE",
            {"sanc_load_kw": 2.0, "billed_units": 0.0, "gj_eligible_units": 95.0, "printed_tax": 0.0, "printed_net_payable": 0.0},
            "VALID",
            0.00,
            "KERC_POLICY_VALID",
            False,
        ),
        # GJ under-cap with Sub-Total-1 gross tax printed (Dec 2026 real slip pattern, negative FPPCA + MD penalty + ₹1 interest)
        (
            "GJ_UNDER_CAP_GROSS_TAX_AND_MD_PENALTY",
            {
                "sanc_load_kw": 1.0,
                "recorded_md_kw": 2.13,
                "billed_units": 37.0,
                "gj_eligible_units": 65.0,
                "fppca_rate": -0.35,
                "printed_tax": 19.31,
                "fy25_true_up_ec": 48.07,
                "fy25_true_up_tax": 4.32,
                "ex_load_penalty": 281.25,
                "interest_charged": 1.00,
                "printed_net_payable": 335.00,
                "bill_issue_date": "2026-12-02",
                "due_date": "2026-12-17",  # compliant 15 days
            },
            "VALID",
            334.64,
            "YOUR_SIDE",
            False,
        ),
        # GJ excess-zone with Sub-Total-1 gross tax printed (bill1.jpeg compliant due-date variant)
        (
            "GJ_EXCESS_SUBTOTAL1_TAX_COMPLIANT",
            {
                "sanc_load_kw": 2.0,
                "recorded_md_kw": 1.0,
                "billed_units": 132.0,
                "gj_eligible_units": 95.0,
                "fppca_rate": 0.20,
                "printed_tax": 68.90,
                "fy25_true_up_ec": 30.19,
                "fy25_true_up_tax": 2.71,
                "printed_net_payable": 287.00,
                "bill_issue_date": "2026-11-05",
                "due_date": "2026-11-20",
            },
            "VALID",
            287.16,
            "KERC_POLICY_VALID",
            False,
        ),
        # GJ excess-zone with net tax printed
        (
            "GJ_EXCESS_NET_TAX",
            {
                "sanc_load_kw": 2.0,
                "billed_units": 132.0,
                "gj_eligible_units": 95.0,
                "fppca_rate": 0.20,
                "printed_tax": 19.31,
                "fy25_true_up_ec": 30.19,
                "fy25_true_up_tax": 2.71,
                "printed_net_payable": 287.00,
            },
            "VALID",
            287.16,
            "KERC_POLICY_VALID",
            False,
        ),
        # GJ 200 u boundary with high FPPCA 0.38 and 5 kW load (fixed still waived!)
        (
            "GJ_200U_CEILING_5KW",
            {
                "sanc_load_kw": 5.0,
                "recorded_md_kw": 2.0,
                "billed_units": 200.0,
                "gj_eligible_units": 120.0,
                "fppca_rate": 0.38,
                "printed_tax": round(80 * 5.80 * 0.09, 2),
                "printed_net_payable": 564.00,
            },
            "VALID",
            564.16,
            "KERC_POLICY_VALID",
            False,
        ),
        # GJ 201 u cliff on 3 kW home (normal 30d -> YOUR_SIDE)
        (
            "GJ_201U_CLIFF_3KW_NORMAL_CYCLE",
            {
                "sanc_load_kw": 3.0,
                "recorded_md_kw": 2.5,
                "billed_units": 201.0,
                "gj_eligible_units": 150.0,
                "fppca_rate": 0.38,
                "printed_tax": round(201 * 5.80 * 0.09, 2),
                "printed_net_payable": 1867.00,
            },
            "VALID",
            1867.45,
            "YOUR_SIDE",
            True,
        ),
        # GJ delayed 35-day cycle breaching cap (even <= 200 u!) -> BESCOM_ISSUE
        (
            "GJ_DELAYED_35D_CAP_BREACH_UNDER_200",
            {
                "sanc_load_kw": 2.0,
                "cycle_days": 35,
                "billed_units": 165.0,
                "gj_eligible_units": 150.0,
                "fppca_rate": 0.20,
                "printed_tax": round(15 * 5.80 * 0.09, 2),
                "printed_net_payable": 103.00,
            },
            "FLAGGED",
            103.08,
            "BESCOM_ISSUE",
            False,
        ),
        # GJ Door-Lock estimated bill where Pres == Prev (must NOT halt at Checksum!)
        (
            "GJ_DOOR_LOCK_UNCHANGED_METER_READING",
            {
                "sanc_load_kw": 2.0,
                "prev_rdg": 12000.0,
                "pres_rdg": 12000.0,
                "billed_units": 180.0,
                "gj_eligible_units": 150.0,
                "fppca_rate": 0.38,
                "printed_tax": round(30 * 5.80 * 0.09, 2),
                "printed_net_payable": 212.00,
                "is_estimated_bill": True,
            },
            "FLAGGED",
            211.56,
            "BESCOM_ISSUE",
            False,
        ),
        # GJ decimal meter reading truncation (132.4 computed vs 132 billed) -> passes Checksum!
        (
            "GJ_DECIMAL_ROUNDING_PASSES_CHECKSUM",
            {
                "sanc_load_kw": 2.0,
                "prev_rdg": 8770.0,
                "pres_rdg": 8902.4,
                "billed_units": 132.0,
                "gj_eligible_units": 95.0,
                "fppca_rate": 0.20,
                "printed_tax": 68.90,
                "printed_net_payable": 254.00,
            },
            "VALID",
            254.26,
            "KERC_POLICY_VALID",
            False,
        ),
        # GJ Multiplying Factor constant=2.0
        (
            "GJ_CONSTANT_2X_METER",
            {
                "sanc_load_kw": 3.0,
                "recorded_md_kw": 2.2,
                "prev_rdg": 5000.0,
                "pres_rdg": 5080.0,
                "constant": 2.0,
                "billed_units": 160.0,
                "gj_eligible_units": 120.0,
                "fppca_rate": 0.20,
                "printed_tax": round(40 * 5.80 * 0.09, 2),
                "printed_net_payable": 275.00,
            },
            "VALID",
            274.88,
            "KERC_POLICY_VALID",
            False,
        ),
    ],
)
def test_mega_gruha_jyothi_matrix(
    case_id: str,
    bill_kw: dict[str, object],
    exp_status: str,
    exp_reconciled: float,
    exp_owner: str,
    exp_cliff: bool,
) -> None:
    bill = _bill(**bill_kw)
    res = tariff_engine.audit_bescom_bill(bill)
    assert res.status == exp_status, case_id
    assert res.reconciled_total == exp_reconciled, case_id
    assert res.responsibility.primary_owner == exp_owner, case_id
    assert res.cliff_breached is exp_cliff, case_id


# =====================================================================
# 2. NON-GRUHA JYOTHI (NON-GJ) COMPREHENSIVE MATRIX
# =====================================================================
@pytest.mark.parametrize(
    "case_id, bill_kw, exp_status, exp_reconciled, exp_owner",
    [
        # Non-GJ 0 units, 5 kW commercial/large home -> Fixed only, over-sanctioned if MD=1.5
        (
            "NONGJ_ZERO_USAGE_5KW_OVER_SANCTIONED",
            {
                "sanc_load_kw": 5.0,
                "recorded_md_kw": 1.5,
                "billed_units": 0.0,
                "gj_eligible_units": 0.0,
                "printed_tax": 0.0,
                "printed_net_payable": 750.00,
            },
            "VALID",
            750.00,
            "YOUR_SIDE",
        ),
        # Non-GJ missing Recorded MD (0.0) -> must NOT hallucinate load-reduction tip
        (
            "NONGJ_MISSING_RECORDED_MD_NO_FALSE_TIP",
            {
                "sanc_load_kw": 3.0,
                "recorded_md_kw": 0.0,
                "billed_units": 50.0,
                "gj_eligible_units": 0.0,
                "fppca_rate": 0.20,
                "printed_tax": round(50 * 5.80 * 0.09, 2),
                "printed_net_payable": 794.00,
            },
            "VALID",
            793.60,
            "KERC_POLICY_VALID",
        ),
        # Non-GJ negative FPPCA (-0.35) cleanly cancels +0.35 P&G surcharge
        (
            "NONGJ_NEGATIVE_FPPCA_CANCELS_PG",
            {
                "sanc_load_kw": 2.0,
                "recorded_md_kw": 1.8,
                "billed_units": 100.0,
                "gj_eligible_units": 0.0,
                "fppca_rate": -0.35,
                "printed_tax": round(100 * 5.80 * 0.09, 2),
                "printed_net_payable": 932.00,
            },
            "VALID",
            932.20,
            "KERC_POLICY_VALID",
        ),
        # Non-GJ high usage (420 u, 4 kW, optimal MD 3.4 kW)
        (
            "NONGJ_HIGH_USAGE_420U_4KW",
            {
                "sanc_load_kw": 4.0,
                "recorded_md_kw": 3.4,
                "billed_units": 420.0,
                "gj_eligible_units": 0.0,
                "fppca_rate": 0.38,
                "printed_tax": round(420 * 5.80 * 0.09, 2),
                "fy25_true_up_ec": 235.20,
                "fy25_true_up_tax": 21.17,
                "printed_net_payable": 3818.00,
            },
            "VALID",
            3818.21,
            "KERC_POLICY_VALID",
        ),
        # Non-GJ Door-Lock estimated bill with unchanged reading -> must NOT halt at Checksum!
        (
            "NONGJ_DOOR_LOCK_UNCHANGED_READING",
            {
                "sanc_load_kw": 2.0,
                "recorded_md_kw": 1.5,
                "prev_rdg": 45000.0,
                "pres_rdg": 45000.0,
                "billed_units": 80.0,
                "gj_eligible_units": 0.0,
                "fppca_rate": 0.20,
                "printed_tax": round(80 * 5.80 * 0.09, 2),
                "printed_net_payable": 850.00,
                "is_estimated_bill": True,
            },
            "FLAGGED",
            849.76,
            "BESCOM_ISSUE",
        ),
        # Non-GJ with previous arrears + MD penalty (reconciles cleanly, YOUR_SIDE action)
        (
            "NONGJ_ARREARS_AND_MD_PENALTY",
            {
                "sanc_load_kw": 2.0,
                "recorded_md_kw": 2.8,
                "billed_units": 100.0,
                "gj_eligible_units": 0.0,
                "fppca_rate": 0.20,
                "printed_tax": round(100 * 5.80 * 0.09, 2),
                "arrears": 400.0,
                "ex_load_penalty": 250.0,
                "printed_net_payable": 1637.00,
            },
            "VALID",
            1637.20,
            "YOUR_SIDE",
        ),
        # Non-GJ genuine overbilling + over-sanctioned load -> MIXED
        (
            "NONGJ_OVERBILLING_PLUS_OVERSANCTIONED_MIXED",
            {
                "sanc_load_kw": 4.0,
                "recorded_md_kw": 1.2,
                "billed_units": 60.0,
                "gj_eligible_units": 0.0,
                "fppca_rate": 0.20,
                "printed_tax": round(60 * 5.80 * 0.09, 2),
                "printed_net_payable": 1250.00,
            },
            "FLAGGED",
            1012.32,
            "MIXED",
        ),
    ],
)
def test_mega_non_gruha_jyothi_matrix(
    case_id: str,
    bill_kw: dict[str, object],
    exp_status: str,
    exp_reconciled: float,
    exp_owner: str,
) -> None:
    bill = _bill(**bill_kw)
    res = tariff_engine.audit_bescom_bill(bill)
    assert res.status == exp_status, case_id
    assert res.reconciled_total == exp_reconciled, case_id
    assert res.responsibility.primary_owner == exp_owner, case_id


# =====================================================================
# 3. CHECKSUM GATE SAFETY: REAL TYPOS & WRONG TAX MUST ALWAYS HALT
# =====================================================================
@pytest.mark.parametrize(
    "case_id, bill_kw, exp_units_match, exp_tax_match",
    [
        # 1-digit units typo (49932 vs 49931)
        (
            "TYPO_ONE_UNIT_OFF",
            {"prev_rdg": 49924.0, "pres_rdg": 49932.0, "billed_units": 7.0, "printed_tax": 3.65},
            False,
            True,
        ),
        # Wrong 9% tax charged on Fixed + EC instead of EC only
        (
            "WRONG_TAX_ON_FIXED_PLUS_EC",
            {"sanc_load_kw": 3.0, "billed_units": 7.0, "printed_tax": 44.15},
            True,
            False,
        ),
        # Non-GJ bill with completely bogus high tax
        (
            "NONGJ_BOGUS_TAX",
            {"sanc_load_kw": 2.0, "billed_units": 100.0, "printed_tax": 95.00},
            True,
            False,
        ),
        # GJ bill where printed_tax is neither net nor gross EC tax
        (
            "GJ_BOGUS_TAX_NEITHER_NET_NOR_GROSS",
            {"sanc_load_kw": 2.0, "billed_units": 132.0, "gj_eligible_units": 95.0, "printed_tax": 110.00},
            True,
            False,
        ),
    ],
)
def test_mega_checksum_catches_real_errors(
    case_id: str,
    bill_kw: dict[str, object],
    exp_units_match: bool,
    exp_tax_match: bool,
) -> None:
    bill = _bill(**bill_kw)
    chk = tariff_engine.run_checksum_gate(bill)
    assert chk.passed is False, case_id
    assert chk.units_match is exp_units_match, case_id
    assert chk.tax_match is exp_tax_match, case_id
    audit = tariff_engine.audit_bescom_bill(bill)
    assert audit.status == "CHECKSUM_FAILED", case_id
    assert audit.reconciled_total is None, case_id


# =====================================================================
# 4. DATE PARSING & KERC 15-CLEAR-DAY DUE-DATE MATRIX
# =====================================================================
@pytest.mark.parametrize(
    "issue_str, due_str, period_end_str, exp_status, exp_days, exp_lawful",
    [
        ("05/11/2026", "20/11/2026", "05/11/2026", "COMPLIANT", 15, "2026-11-20"),
        ("05.11.2026", "19.11.2026", "05.11.2026", "SHORT_WINDOW", 14, "2026-11-20"),
        ("18-Nov-2026", "15-Nov-2026", "31-Oct-2026", "ISSUED_AFTER_DUE", -3, "2026-12-03"),
        ("2026-11-18T12:42:00", "2026-11-18", "2026-10-31", "ISSUED_AFTER_DUE", 0, "2026-12-03"),
        ("02/12/26", "16/12/26", "02/12/26", "SHORT_WINDOW", 14, "2026-12-17"),
        # Missing bill_issue_date falls back cleanly to bill_period_end when due_date is present
        (None, "19/11/2026", "05/11/2026", "SHORT_WINDOW", 14, "2026-11-20"),
        (None, None, "05/11/2026", "UNKNOWN", None, None),
    ],
)
def test_mega_due_date_formats_and_kerc_guard(
    issue_str: str | None,
    due_str: str | None,
    period_end_str: str,
    exp_status: str,
    exp_days: int | None,
    exp_lawful: str | None,
) -> None:
    bill = _bill(
        sanc_load_kw=2.0,
        billed_units=50.0,
        printed_tax=round(50 * 5.80 * 0.09, 2),
        printed_net_payable=644.0,
        bill_issue_date=issue_str,
        due_date=due_str,
        bill_period_end=period_end_str,
    )
    dd = tariff_engine.check_due_date_compliance(bill)
    assert dd.status == exp_status
    assert dd.payment_window_days == exp_days
    assert dd.lawful_min_due_date == exp_lawful


# =====================================================================
# 5. OCR COERCION, CYCLE INFERENCE, FORECASTER & CREEP EDGE CASES
# =====================================================================
def test_mega_ocr_coercion_and_cycle_inference() -> None:
    raw = {
        "bill_period_start": "01/05/2026",
        "bill_period_end": "08/06/2026",
        "cycle_days": None,  # omitted -> inferred 38 days
        "sanc_load_kw": "2.0 kW",
        "recorded_md_kw": "1.6",
        "pres_rdg": "12,215",
        "prev_rdg": "12,000",
        "constant": "0",  # bad zero constant -> coerced to 1.0
        "billed_units": "215 u",
        "gj_eligible_units": "150",
        "fppca_rate": "0.38",
        "printed_tax": "112.23",
        "ex_load_penalty": "₹0.00",
        "printed_net_payable": "₹1,816.00",
        "is_estimated_bill": "false",
    }
    bill = ocr_client.normalize_extracted_bill(raw)
    assert bill.cycle_days == 38
    assert bill.constant == 1.0
    assert bill.pres_rdg == 12215.0
    assert bill.ex_load_penalty == 0.0


def test_mega_forecaster_and_creep_boundaries() -> None:
    # Cool spell & zero-usage mid-month edge case
    fitted = forecaster.fit_ridge_cooling_model(demo_fixtures.BLR_12M_HISTORY)
    zero_f = forecaster.forecast_mid_month(
        0.0, 1, 30, 26.0, [26.0] * 16, fitted, personal_cap=150.0, heatwave_delta_c=-2.0
    )
    assert zero_f["projected_units"] > 0.0
    assert 0.0 <= zero_f["cap_breach_prob"] <= 1.0
    assert 0.0 <= zero_f["cliff_breach_prob"] <= 1.0

    # Creep severity bands: NORMAL, ELEVATED, SEVERE, and backward reading rejected
    c_norm = tariff_engine.analyze_creep(schemas.CreepRequest(reading_1=100.0, reading_2=100.10, hours_elapsed=1.0))
    c_elev = tariff_engine.analyze_creep(schemas.CreepRequest(reading_1=100.0, reading_2=100.35, hours_elapsed=1.0))
    c_sev = tariff_engine.analyze_creep(schemas.CreepRequest(reading_1=100.0, reading_2=100.60, hours_elapsed=1.0))
    assert c_norm.severity == "NORMAL"
    assert c_elev.severity == "ELEVATED"
    assert c_sev.severity == "SEVERE"
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        schemas.CreepRequest(reading_1=200.0, reading_2=190.0, hours_elapsed=1.0)


def test_mega_api_all_presets_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "mega_api.db"
    monkeypatch.setattr(database, "DEFAULT_DB_PATH", db_file)

    async def fake_weather(*args: object, **kwargs: object) -> dict[str, object]:
        today_iso = weather_client.get_ist_today_iso()
        database.set_weather_cache("Bengaluru", today_iso, [33.0] * 16, source="mock", db_path=db_file)
        return {"fetched_date": today_iso, "source": "mock", "daily_tmax_16d": [33.0] * 16}

    monkeypatch.setattr(weather_client, "get_bengaluru_tmax_16d", fake_weather)

    with TestClient(main.app) as client:
        for sample_id in demo_fixtures.BILL_SAMPLE_FIXTURES:
            ext = client.post(f"/api/v1/extract-sample/{sample_id}")
            assert ext.status_code == 200
            audit = client.post("/api/v1/audit", json=ext.json()["extracted"])
            assert audit.status_code == 200
            body = audit.json()
            assert len(body["line_items"]) >= 12
            assert body["responsibility"]["headline_en"]
            assert body["responsibility"]["headline_kn"]

        for meter_id in demo_fixtures.METER_SAMPLE_FIXTURES:
            mr = client.post(f"/api/v1/meter-read-sample/{meter_id}")
            assert mr.status_code == 200
            assert mr.json()["meter_reading_kwh"] > 0
