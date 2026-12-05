"""SQLite persistence layer for OCR SHA-256 caching and daily Open-Meteo caching."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
from typing import Any, Iterator, Optional

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "vidyuguard.db"
VERCEL_TMP_DB_PATH = Path("/tmp/vidyuguard.db")


def _resolve_db_path(db_path: Optional[str | Path] = None) -> Path:
    """Resolve database path (use writable /tmp on Vercel while keeping local DB intact)."""
    if db_path is not None:
        return Path(db_path)
    if os.getenv("VERCEL"):
        if not VERCEL_TMP_DB_PATH.exists() and DEFAULT_DB_PATH.exists():
            try:
                shutil.copy2(DEFAULT_DB_PATH, VERCEL_TMP_DB_PATH)
            except OSError:
                pass
        return VERCEL_TMP_DB_PATH
    return DEFAULT_DB_PATH


@contextmanager
def get_connection(db_path: Optional[str | Path] = None) -> Iterator[sqlite3.Connection]:
    """Yield a WAL-configured SQLite connection with automatic commit/rollback."""
    resolved = _resolve_db_path(db_path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(resolved), timeout=15.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=10000;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Optional[str | Path] = None) -> Path:
    """Initialize SQLite tables for ocr_cache and weather_cache."""
    resolved = _resolve_db_path(db_path)
    with get_connection(resolved) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ocr_cache (
                sha256 TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                raw_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS weather_cache (
                city TEXT NOT NULL,
                fetched_date TEXT NOT NULL,
                temps_json TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'open-meteo',
                created_at TEXT NOT NULL,
                PRIMARY KEY (city, fetched_date)
            );
            """
        )
    return resolved


def get_ocr_cache(
    sha256: str,
    db_path: Optional[str | Path] = None,
) -> Optional[dict[str, Any]]:
    """Fetch a cached OCR extraction by image SHA-256 hash."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT sha256, provider, model, raw_json, created_at
            FROM ocr_cache
            WHERE sha256 = ?;
            """,
            (sha256,),
        ).fetchone()
    if row is None:
        return None
    try:
        parsed_json = json.loads(row["raw_json"])
    except json.JSONDecodeError:
        return None
    return {
        "sha256": row["sha256"],
        "provider": row["provider"],
        "model": row["model"],
        "raw_json": parsed_json,
        "created_at": row["created_at"],
    }


def set_ocr_cache(
    sha256: str,
    provider: str,
    model: str,
    raw_json: dict[str, Any] | str,
    db_path: Optional[str | Path] = None,
) -> None:
    """Insert or update an OCR extraction result keyed by SHA-256 hash."""
    payload = raw_json if isinstance(raw_json, str) else json.dumps(raw_json)
    created_at = datetime.now(timezone.utc).isoformat()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ocr_cache (sha256, provider, model, raw_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(sha256) DO UPDATE SET
                provider = excluded.provider,
                model = excluded.model,
                raw_json = excluded.raw_json,
                created_at = excluded.created_at;
            """,
            (sha256, provider, model, payload, created_at),
        )


def get_weather_cache(
    city: str,
    today_iso: str,
    db_path: Optional[str | Path] = None,
) -> Optional[list[float]]:
    """Fetch cached daily Tmax forecast list for city and ISO date (YYYY-MM-DD)."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT temps_json
            FROM weather_cache
            WHERE city = ? AND fetched_date = ?;
            """,
            (city, today_iso),
        ).fetchone()
    if row is None:
        return None
    try:
        temps = json.loads(row["temps_json"])
    except json.JSONDecodeError:
        return None
    if not isinstance(temps, list):
        return None
    return [float(x) for x in temps]


def get_weather_cache_metadata(
    city: str,
    today_iso: str,
    db_path: Optional[str | Path] = None,
) -> Optional[dict[str, Any]]:
    """Fetch cached weather forecast along with source metadata."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT city, fetched_date, temps_json, source, created_at
            FROM weather_cache
            WHERE city = ? AND fetched_date = ?;
            """,
            (city, today_iso),
        ).fetchone()
    if row is None:
        return None
    try:
        temps = [float(x) for x in json.loads(row["temps_json"])]
    except (json.JSONDecodeError, TypeError, ValueError):
        return None
    return {
        "city": row["city"],
        "fetched_date": row["fetched_date"],
        "source": row["source"],
        "daily_tmax_16d": temps,
        "created_at": row["created_at"],
    }


def set_weather_cache(
    city: str,
    today_iso: str,
    temps_list: list[float],
    source: str = "open-meteo",
    db_path: Optional[str | Path] = None,
) -> None:
    """Insert or update daily Tmax forecast temperatures for city and ISO date."""
    temps_payload = json.dumps([float(x) for x in temps_list])
    created_at = datetime.now(timezone.utc).isoformat()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO weather_cache (city, fetched_date, temps_json, source, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(city, fetched_date) DO UPDATE SET
                temps_json = excluded.temps_json,
                source = excluded.source,
                created_at = excluded.created_at;
            """,
            (city, today_iso, temps_payload, source, created_at),
        )
