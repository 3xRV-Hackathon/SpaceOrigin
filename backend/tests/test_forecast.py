"""Tests for Module 4: Open-Meteo Bengaluru daily weather cache and Ridge forecaster."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import database  # noqa: E402
import forecaster  # noqa: E402
import schemas  # noqa: E402
import weather_client  # noqa: E402


def test_unified_april_targets_and_schema_contract() -> None:
    params = {
        "b0": 4.5,
        "beta_hat": 0.25,
        "sigma_u": 22.5,
        "validation_mae": {
            "naive_last_cycle": 18.4,
            "linear_run_rate": 11.2,
            "weather_tmax_ridge": 7.9,
        },
    }

    normal = forecaster.forecast_mid_month(120, 18, 30, 33.0, [33.0] * 16, params)
    assert normal["projected_units"] == 196.8
    assert normal["uncertainty_band"] == 9.0
    assert 0.34 <= normal["cliff_breach_prob"] <= 0.38

    heatwave = forecaster.forecast_mid_month(
        120, 18, 30, 33.0, [33.0] * 16, params, heatwave_delta_c=3.0
    )
    assert heatwave["projected_units"] == 205.8
    assert heatwave["uncertainty_band"] == 9.0
    assert heatwave["cliff_breach_prob"] == 0.74
    assert heatwave["safe_daily_budget_cap"] == 2.50
    assert heatwave["safe_daily_budget_cliff"] == 6.67
    assert heatwave["cliff_rupee_jump"] == 1371.90
    assert len(heatwave["daily_series"]) == 31
    assert heatwave["daily_series"][0]["day"] == 0
    assert heatwave["daily_series"][18] == {
        "day": 18,
        "actual": 120.0,
        "forecast": 120.0,
        "hi": 120.0,
        "lo": 120.0,
    }
    assert heatwave["daily_series"][30]["forecast"] == 205.8

    # Validates cleanly against Pydantic v2 ForecastResponse contract
    validated = schemas.ForecastResponse(**heatwave)
    assert validated.projected_units == 205.8

    tweaked = forecaster.forecast_mid_month(
        120,
        18,
        30,
        33.0,
        [33.0] * 16,
        params,
        heatwave_delta_c=3.0,
        ac_tweak_on=True,
        geyser_tweak_on=True,
    )
    assert tweaked["projected_units"] == 193.4
    assert tweaked["cliff_breach_prob"] == 0.23


def test_ridge_fit_and_three_baseline_loo_mae() -> None:
    fitted = forecaster.fit_ridge_cooling_model()
    assert fitted["b0"] > 4.0
    assert fitted["beta_hat"] > 0.0
    assert fitted["sigma_u"] > 10.0

    mae = fitted["validation_mae"]
    assert mae["weather_tmax_ridge"] < mae["linear_run_rate"]
    assert mae["weather_tmax_ridge"] < mae["naive_last_cycle"]


def test_forecaster_edge_cases() -> None:
    # Hot-only history exercises 25th percentile b0 fallback
    hot_only = [
        {"days": 30, "units": 180.0, "mean_tmax": 32.0},
        {"days": 30, "units": 210.0, "mean_tmax": 35.0},
        {"days": 30, "units": 195.0, "mean_tmax": 33.5},
    ]
    hot_fit = forecaster.fit_ridge_cooling_model(hot_only)
    assert hot_fit["b0"] > 0.0
    assert hot_fit["beta_hat"] >= 0.0

    # End-of-cycle (day_t == cycle_days): 0 remaining days, sigma_rem == 0, no ZeroDivisionError
    end_cycle = forecaster.forecast_mid_month(
        205.0, 30, 30, 33.0, [], hot_fit, personal_cap=0.0
    )
    assert end_cycle["projected_units"] == 205.0
    assert end_cycle["uncertainty_band"] == 0.0
    assert end_cycle["cap_breach_prob"] == 0.0
    assert end_cycle["cliff_breach_prob"] == 1.0


def test_weather_client_cache_hit_fetch_and_offline_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "weather_test.db"
    database.init_db(db_file)
    monkeypatch.setenv("OFFLINE_DEMO_MODE", "false")

    calls = {"http": 0}

    class FakeResp:
        def __init__(self, body: dict[str, Any]) -> None:
            self._body = body

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return self._body

    class FakeAsyncClient:
        def __init__(self, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, url: str) -> FakeResp:
            calls["http"] += 1
            return FakeResp({"daily": {"temperature_2m_max": [32.4] * 16}})

    monkeypatch.setattr(weather_client.httpx, "AsyncClient", FakeAsyncClient)

    first = asyncio.run(weather_client.get_bengaluru_tmax_16d(db_path=db_file))
    assert calls["http"] == 1
    assert first["source"] == "open-meteo"
    assert len(first["daily_tmax_16d"]) == 16
    assert first["daily_tmax_16d"][0] == 32.4

    # Same IST day -> hits SQLite cache without network call
    second = asyncio.run(weather_client.get_bengaluru_tmax_16d(db_path=db_file))
    assert calls["http"] == 1
    assert second["daily_tmax_16d"] == first["daily_tmax_16d"]

    # On failure with cache miss (different DB), degrades gracefully to [33.0]*16
    class FailingAsyncClient(FakeAsyncClient):
        async def get(self, url: str) -> FakeResp:
            raise RuntimeError("Simulated DNS error")

    monkeypatch.setattr(weather_client.httpx, "AsyncClient", FailingAsyncClient)
    miss_db = tmp_path / "weather_fail.db"
    database.init_db(miss_db)
    fallback = asyncio.run(weather_client.get_bengaluru_tmax_16d(db_path=miss_db))
    assert fallback["source"] == "fallback"
    assert fallback["daily_tmax_16d"] == [33.0] * 16
