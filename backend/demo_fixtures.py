"""Instant pre-seeded BESCOM bill, meter LCD, and 12-month Bengaluru fixtures."""

from __future__ import annotations

import copy
from typing import Any

# 12-month Bengaluru LT-1 household history for Ridge fitting & live 3-baseline LOO MAE
BLR_12M_HISTORY: list[dict[str, Any]] = [
    {"month": "2025-12", "days": 30, "units": 135.0, "mean_tmax": 26.8},
    {"month": "2026-01", "days": 31, "units": 140.0, "mean_tmax": 27.3},
    {"month": "2026-02", "days": 28, "units": 148.0, "mean_tmax": 29.8},
    {"month": "2026-03", "days": 31, "units": 209.0, "mean_tmax": 33.4},
    {"month": "2026-04", "days": 30, "units": 170.0, "mean_tmax": 34.4},
    {"month": "2026-05", "days": 31, "units": 218.0, "mean_tmax": 34.1},
    {"month": "2026-06", "days": 30, "units": 142.0, "mean_tmax": 29.2},
    {"month": "2026-07", "days": 31, "units": 154.0, "mean_tmax": 27.5},
    {"month": "2026-08", "days": 31, "units": 106.0, "mean_tmax": 27.8},
    {"month": "2026-09", "days": 30, "units": 168.0, "mean_tmax": 28.0},
    {"month": "2026-10", "days": 31, "units": 112.0, "mean_tmax": 28.1},
    {"month": "2026-11", "days": 30, "units": 135.0, "mean_tmax": 27.2},
]

_NOV_2026_BASE: dict[str, Any] = {
    "bill_period_start": "2026-10-13",
    "bill_period_end": "2026-11-13",
    "cycle_days": 31,
    "bill_issue_date": "2026-11-13",
    "due_date": "2026-11-28",
    "sanc_load_kw": 3.0,
    "recorded_md_kw": 1.0,
    "pres_rdg": 49931.0,
    "prev_rdg": 49924.0,
    "constant": 1.0,
    "billed_units": 7.0,
    "gj_eligible_units": 0.0,
    "fppca_rate": 0.20,
    "printed_tax": 3.65,
    "fy25_true_up_ec": 247.33,
    "fy25_true_up_tax": 22.26,
    "arrears": 0.0,
    "iod_credit": 0.0,
    "interest_charged": 0.0,
    "printed_net_payable": 768.00,
    "is_estimated_bill": False,
}

BILL_SAMPLE_FIXTURES: dict[str, dict[str, Any]] = {
    "nov_2026_valid": dict(_NOV_2026_BASE),
    "nov_2026_typo": {
        **_NOV_2026_BASE,
        "pres_rdg": 49934.0,  # Deliberate OCR typo (true printed value is 49931)
    },
    "delayed_38d_anomaly": {
        "bill_period_start": "2026-05-01",
        "bill_period_end": "2026-06-08",
        "cycle_days": 38,
        "bill_issue_date": "2026-06-08",
        "due_date": "2026-06-23",
        "sanc_load_kw": 2.0,
        "recorded_md_kw": 1.6,
        "pres_rdg": 12215.0,
        "prev_rdg": 12000.0,
        "constant": 1.0,
        "billed_units": 215.0,
        "gj_eligible_units": 150.0,
        "fppca_rate": 0.38,
        "printed_tax": 112.23,
        "fy25_true_up_ec": 0.0,
        "fy25_true_up_tax": 0.0,
        "arrears": 0.0,
        "iod_credit": 0.0,
        "interest_charged": 0.0,
        "printed_net_payable": 1816.00,
        "is_estimated_bill": False,
    },
    "negative_iod_credit": {
        "bill_period_start": "2026-10-13",
        "bill_period_end": "2026-11-13",
        "cycle_days": 31,
        "bill_issue_date": "2026-11-13",
        "due_date": "2026-11-28",
        "sanc_load_kw": 3.0,
        "recorded_md_kw": 1.0,
        "pres_rdg": 49941.0,
        "prev_rdg": 49931.0,
        "constant": 1.0,
        "billed_units": 10.0,
        "gj_eligible_units": 0.0,
        "fppca_rate": 0.20,
        "printed_tax": 5.22,
        "fy25_true_up_ec": 0.0,
        "fy25_true_up_tax": 0.0,
        "arrears": 0.0,
        "iod_credit": -3500.00,
        "interest_charged": 0.0,
        "printed_net_payable": -2981.00,
        "is_estimated_bill": False,
    },
    "late_issued_post_due": {
        "bill_period_start": "2026-10-01",
        "bill_period_end": "2026-10-31",
        "cycle_days": 30,
        "bill_issue_date": "2026-11-18",
        "due_date": "2026-11-15",
        "sanc_load_kw": 2.0,
        "recorded_md_kw": 1.4,
        "pres_rdg": 10140.0,
        "prev_rdg": 10000.0,
        "constant": 1.0,
        "billed_units": 140.0,
        "gj_eligible_units": 0.0,
        "fppca_rate": 0.20,
        "printed_tax": 73.08,
        "fy25_true_up_ec": 0.0,
        "fy25_true_up_tax": 0.0,
        "arrears": 0.0,
        "iod_credit": 0.0,
        "interest_charged": 42.50,
        "printed_net_payable": 1305.00,
        "is_estimated_bill": False,
    },
}

METER_SAMPLE_FIXTURES: dict[str, dict[str, Any]] = {
    "day18_april": {
        "meter_reading_kwh": 50051.0,
        "raw_display_text": "050051.0 kWh",
        "confidence": "HIGH",
        "default_prev_bill_reading": 49931.0,
    },
    "creep_t1": {
        "meter_reading_kwh": 49931.0,
        "raw_display_text": "049931.0 kWh",
        "confidence": "HIGH",
        "default_prev_bill_reading": None,
    },
    "creep_t2": {
        "meter_reading_kwh": 49931.35,
        "raw_display_text": "049931.35 kWh",
        "confidence": "HIGH",
        "default_prev_bill_reading": None,
    },
}


def get_bill_sample(sample_id: str) -> dict[str, Any] | None:
    """Return a deep copy of a pre-seeded bill sample payload."""
    item = BILL_SAMPLE_FIXTURES.get(sample_id)
    return copy.deepcopy(item) if item is not None else None


def get_meter_sample(sample_id: str) -> dict[str, Any] | None:
    """Return a deep copy of a pre-seeded meter LCD sample payload."""
    item = METER_SAMPLE_FIXTURES.get(sample_id)
    return copy.deepcopy(item) if item is not None else None
