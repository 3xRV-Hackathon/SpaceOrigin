"""Tests for Module 1: SQLite WAL caching (database.py) and Pydantic v2 contracts (schemas.py)."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import database  # noqa: E402
import schemas  # noqa: E402


def test_init_db_creates_tables_and_wal(tmp_path: Path) -> None:
    db_file = tmp_path / "test_vidyuguard.db"
    database.init_db(db_file)
    assert db_file.exists()

    conn = sqlite3.connect(str(db_file))
    try:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table';"
            ).fetchall()
        }
    finally:
        conn.close()

    assert mode.lower() == "wal"
    assert {"ocr_cache", "weather_cache"}.issubset(tables)


def test_ocr_cache_roundtrip_upsert_and_corrupt(tmp_path: Path) -> None:
    db_file = tmp_path / "test_ocr.db"
    database.init_db(db_file)

    assert database.get_ocr_cache("missing_hash", db_file) is None

    payload = {"pres_rdg": 49931, "prev_rdg": 49924, "billed_units": 7.0}
    database.set_ocr_cache("abc123", "gemini", "gemini-4-hydrogen", payload, db_file)
    cached = database.get_ocr_cache("abc123", db_file)
    assert cached is not None
    assert cached["provider"] == "gemini"
    assert cached["model"] == "gemini-4-hydrogen"
    assert cached["raw_json"] == payload

    updated = {"pres_rdg": 49934, "prev_rdg": 49924, "billed_units": 7.0}
    database.set_ocr_cache("abc123", "groq", "qwen/qwen3.8-27b", updated, db_file)
    cached_2 = database.get_ocr_cache("abc123", db_file)
    assert cached_2 is not None
    assert cached_2["provider"] == "groq"
    assert cached_2["raw_json"] == updated

    # Corrupted JSON should degrade cleanly to None instead of raising
    database.set_ocr_cache("badjson", "gemini", "test", "{not-valid-json", db_file)
    assert database.get_ocr_cache("badjson", db_file) is None


def test_weather_cache_roundtrip_and_upsert(tmp_path: Path) -> None:
    db_file = tmp_path / "test_weather.db"
    database.init_db(db_file)

    assert database.get_weather_cache("Bengaluru", "2026-12-05", db_file) is None

    temps = [33.0 + i * 0.1 for i in range(16)]
    database.set_weather_cache("Bengaluru", "2026-12-05", temps, db_path=db_file)
    loaded = database.get_weather_cache("Bengaluru", "2026-12-05", db_file)
    assert loaded == temps

    meta = database.get_weather_cache_metadata("Bengaluru", "2026-12-05", db_file)
    assert meta is not None
    assert meta["source"] == "open-meteo"
    assert meta["daily_tmax_16d"] == temps

    fallback_temps = [34.5] * 16
    database.set_weather_cache(
        "Bengaluru", "2026-12-05", fallback_temps, source="fallback", db_path=db_file
    )
    meta_2 = database.get_weather_cache_metadata("Bengaluru", "2026-12-05", db_file)
    assert meta_2 is not None
    assert meta_2["source"] == "fallback"
    assert meta_2["daily_tmax_16d"] == fallback_temps


def test_schemas_match_part5_locked_contracts() -> None:
    extract_resp = schemas.ExtractResponse(
        cache_hit=True,
        provider_used="sqlite_cache",
        model_used="gemini-3.8-flash",
        latency_ms=4.2,
        pipeline_steps=[
            schemas.PipelineStep(
                layer="layer_0_cache",
                provider="sqlite",
                model="sha256",
                status="hit",
                latency_ms=4.2,
            )
        ],
        extracted=schemas.ExtractedBill(
            bill_period_start="2026-10-13",
            bill_period_end="2026-11-13",
            cycle_days=31,
            sanc_load_kw=3.0,
            recorded_md_kw=1.0,
            pres_rdg=49934,
            prev_rdg=49924,
            constant=1,
            billed_units=7.0,
            gj_eligible_units=0.0,
            fppca_rate=0.20,
            printed_tax=3.65,
            fy25_true_up_ec=247.33,
            fy25_true_up_tax=22.26,
            arrears=0.0,
            iod_credit=0.0,
            printed_net_payable=768.00,
            is_estimated_bill=False,
        ),
        checksum=schemas.ChecksumResult(
            passed=False,
            computed_units=10.0,
            units_match=False,
            tax_match=True,
            errors=[
                "OCR mismatch: 49934 - 49924 = 10 u, but billed consumption is 7 u. Apply 1-tap fix."
            ],
        ),
    )
    assert extract_resp.checksum.passed is False

    audit_valid = schemas.AuditResponse(
        status="VALID",
        reconciled_total=767.69,
        printed_net_payable=768.00,
        delta_rupees=0.31,
        is_credit_balance=False,
        cliff_breached=False,
        waterfall=[
            schemas.WaterfallItem(key="fixed_charge", amount=450.00, pct=58.6, color="crimson"),
            schemas.WaterfallItem(key="true_up", amount=269.59, pct=35.1, color="amber"),
            schemas.WaterfallItem(key="actual_usage", amount=48.10, pct=6.3, color="teal"),
        ],
        load_rightsizing=schemas.LoadRightsizing(
            over_sanctioned=True,
            sanc_kw=3.0,
            recorded_md_kw=1.0,
            excess_kw=2.0,
            annual_savings_min=1800,
            annual_savings_max=3600,
        ),
        anomaly_card=schemas.AnomalyCard(unlocked=False, triggers=[], aee_copy_text=None),
    )
    assert audit_valid.status == "VALID"

    forecast_resp = schemas.ForecastResponse(
        fitted_params=schemas.FittedParams(b0=4.5, beta_hat=0.25, sigma_rem=9.0),
        projected_units=205.8,
        uncertainty_band=9.0,
        cap_breach_prob=0.99,
        cliff_breach_prob=0.74,
        safe_daily_budget_cap=2.50,
        safe_daily_budget_cliff=6.67,
        cliff_rupee_jump=1371.90,
        daily_series=[
            schemas.DailySeriesPoint(day=0, actual=0, forecast=None, hi=None, lo=None),
            schemas.DailySeriesPoint(day=18, actual=120, forecast=120, hi=120, lo=120),
            schemas.DailySeriesPoint(day=30, actual=None, forecast=205.8, hi=214.8, lo=196.8),
        ],
        validation_mae=schemas.ValidationMAE(
            naive_last_cycle=18.4,
            linear_run_rate=11.2,
            weather_tmax_ridge=7.9,
        ),
    )
    assert forecast_resp.projected_units == 205.8

    creep_resp = schemas.CreepResponse(
        hourly_kwh=0.35,
        monthly_phantom_units=252.0,
        monthly_cost_inr=1731.74,
        severity="ELEVATED",
    )
    assert creep_resp.severity == "ELEVATED"

    health = schemas.HealthResponse(
        status="ok",
        db_ready=True,
        providers_configured={"gemini": True, "groq": True, "nvidia": True, "openrouter": True},
        weather_cached=True,
        offline_demo_mode=False,
    )
    assert health.db_ready is True

    weather = schemas.WeatherResponse(
        fetched_date="2026-12-05",
        source="open-meteo",
        daily_tmax_16d=[33.0] * 16,
    )
    assert len(weather.daily_tmax_16d) == 16

    meter_read = schemas.MeterReadResponse(
        cache_hit=False,
        provider_used="gemini",
        model_used="gemini-3.8-flash",
        latency_ms=840,
        meter_reading_kwh=50051.0,
        raw_display_text="050051.0 kWh",
        confidence="HIGH",
        units_used_so_far=120.0,
    )
    assert meter_read.units_used_so_far == 120.0
    assert audit_valid.due_date_audit.status == "UNKNOWN"


def test_schema_validation_rejects_invalid_inputs() -> None:
    with pytest.raises(ValidationError):
        schemas.ExtractedBill(constant=0.0)

    with pytest.raises(ValidationError):
        schemas.ForecastRequest(day_t=25, cycle_days=20)

    with pytest.raises(ValidationError):
        schemas.CreepRequest(reading_1=100.0, reading_2=100.5, hours_elapsed=0.0)
