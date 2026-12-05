"""Open-Meteo daily Tmax client for Bengaluru with once-per-day SQLite caching."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import os
from pathlib import Path
from typing import Any, Optional

import httpx

import database

logger = logging.getLogger(__name__)

BENGALURU_CITY = "Bengaluru"
OPEN_METEO_BLR_URL = (
    "https://api.open-meteo.com/v1/forecast"
    "?latitude=12.9716&longitude=77.5946"
    "&daily=temperature_2m_max&timezone=Asia%2FKolkata&forecast_days=16"
)
IST_TIMEZONE = timezone(timedelta(hours=5, minutes=30))
OFFLINE_FALLBACK_TMAX: list[float] = [33.0] * 16


def get_ist_today_iso() -> str:
    """Return today's date string (YYYY-MM-DD) in IST (Asia/Kolkata)."""
    return datetime.now(IST_TIMEZONE).date().isoformat()


def _normalize_16d_temps(raw_list: Any) -> list[float]:
    """Coerce Open-Meteo daily Tmax array to exactly 16 float values."""
    if not isinstance(raw_list, list) or not raw_list:
        return list(OFFLINE_FALLBACK_TMAX)
    cleaned: list[float] = []
    for item in raw_list[:16]:
        try:
            cleaned.append(round(float(item), 1))
        except (TypeError, ValueError):
            cleaned.append(cleaned[-1] if cleaned else 33.0)
    while len(cleaned) < 16:
        cleaned.append(cleaned[-1] if cleaned else 33.0)
    return cleaned


async def get_bengaluru_tmax_16d(
    db_path: Optional[str | Path] = None,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Return Bengaluru's 16-day Tmax forecast, cached once per IST day in SQLite."""
    today_iso = get_ist_today_iso()

    if not force_refresh:
        cached = database.get_weather_cache_metadata(BENGALURU_CITY, today_iso, db_path=db_path)
        if cached is not None and cached.get("daily_tmax_16d"):
            return {
                "fetched_date": cached["fetched_date"],
                "source": cached["source"],
                "daily_tmax_16d": _normalize_16d_temps(cached["daily_tmax_16d"]),
            }

    offline_mode = os.getenv("OFFLINE_DEMO_MODE", "false").strip().lower() in {"1", "true", "yes"}
    if offline_mode:
        return {
            "fetched_date": today_iso,
            "source": "offline_fallback",
            "daily_tmax_16d": list(OFFLINE_FALLBACK_TMAX),
        }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(OPEN_METEO_BLR_URL)
            resp.raise_for_status()
            payload = resp.json()

        raw_temps = (payload.get("daily") or {}).get("temperature_2m_max")
        if not isinstance(raw_temps, list) or not raw_temps:
            raise ValueError("Missing daily.temperature_2m_max in Open-Meteo payload")

        temps = _normalize_16d_temps(raw_temps)
        database.set_weather_cache(
            BENGALURU_CITY,
            today_iso,
            temps,
            source="open-meteo",
            db_path=db_path,
        )
        return {
            "fetched_date": today_iso,
            "source": "open-meteo",
            "daily_tmax_16d": temps,
        }
    except Exception as exc:
        logger.warning("Open-Meteo fetch failed, using offline fallback [33.0]*16: %s", exc)
        return {
            "fetched_date": today_iso,
            "source": "fallback",
            "daily_tmax_16d": list(OFFLINE_FALLBACK_TMAX),
        }
