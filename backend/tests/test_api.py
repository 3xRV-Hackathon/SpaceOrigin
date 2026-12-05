"""End-to-end FastAPI integration tests for all 9 Module 5 + add-on endpoints."""

from __future__ import annotations

import io
import sys
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import database  # noqa: E402
import demo_fixtures  # noqa: E402
import main  # noqa: E402
import ocr_client  # noqa: E402
import weather_client  # noqa: E402


@pytest.fixture()
def isolated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Create a FastAPI TestClient backed by an isolated temporary SQLite DB."""
    db_file = tmp_path / "api_test.db"
    monkeypatch.setattr(database, "DEFAULT_DB_PATH", db_file)

    async def fake_weather(*args: Any, **kwargs: Any) -> dict[str, Any]:
        today_iso = weather_client.get_ist_today_iso()
        database.set_weather_cache(
            "Bengaluru", today_iso, [29.0] * 16, source="mock-open-meteo", db_path=db_file
        )
        return {
            "fetched_date": today_iso,
            "source": "mock-open-meteo",
            "daily_tmax_16d": [29.0] * 16,
        }

    monkeypatch.setattr(weather_client, "get_bengaluru_tmax_16d", fake_weather)

    with TestClient(main.app) as client:
        yield client


def test_health_and_weather_endpoints(isolated_client: TestClient) -> None:
    health = isolated_client.get("/api/v1/health")
    assert health.status_code == 200
    h_body = health.json()
    assert h_body["status"] == "ok"
    assert h_body["db_ready"] is True
    assert h_body["weather_cached"] is True
    assert set(h_body["providers_configured"].keys()) == {
        "gemini",
        "groq",
        "nvidia",
        "openrouter",
    }

    weather = isolated_client.get("/api/v1/weather/bengaluru")
    assert weather.status_code == 200
    w_body = weather.json()
    assert len(w_body["daily_tmax_16d"]) == 16


def test_all_five_bill_samples_and_audit_flow(isolated_client: TestClient) -> None:
    # 1. Nov 2026 valid slip
    ext_valid = isolated_client.post("/api/v1/extract-sample/nov_2026_valid")
    assert ext_valid.status_code == 200
    ev = ext_valid.json()
    assert ev["checksum"]["passed"] is True
    audit_valid = isolated_client.post("/api/v1/audit", json=ev["extracted"]).json()
    assert audit_valid["status"] == "VALID"
    assert audit_valid["reconciled_total"] == 767.69
    assert audit_valid["due_date_audit"]["status"] == "COMPLIANT"
    assert audit_valid["anomaly_card"]["unlocked"] is False
    assert len(audit_valid["line_items"]) == 12
    assert audit_valid["responsibility"]["primary_owner"] == "YOUR_SIDE"
    assert len(audit_valid["responsibility"]["kerc_policy_notes"]) >= 1

    # 2. Nov 2026 OCR typo caught -> 1-tap fix -> VALID
    ext_typo = isolated_client.post("/api/v1/extract-sample/nov_2026_typo").json()
    assert ext_typo["checksum"]["passed"] is False
    audit_halted = isolated_client.post("/api/v1/audit", json=ext_typo["extracted"]).json()
    assert audit_halted["status"] == "CHECKSUM_FAILED"
    assert audit_halted["reconciled_total"] is None

    # 3. 38-day delayed anomaly
    ext_38 = isolated_client.post("/api/v1/extract-sample/delayed_38d_anomaly").json()
    audit_38 = isolated_client.post("/api/v1/audit", json=ext_38["extracted"]).json()
    assert audit_38["status"] == "FLAGGED"
    assert audit_38["cliff_breached"] is True
    assert audit_38["anomaly_card"]["unlocked"] is True

    # 4. Negative IOD credit
    ext_iod = isolated_client.post("/api/v1/extract-sample/negative_iod_credit").json()
    audit_iod = isolated_client.post("/api/v1/audit", json=ext_iod["extracted"]).json()
    assert audit_iod["status"] == "VALID"
    assert audit_iod["is_credit_balance"] is True
    assert audit_iod["reconciled_total"] == -2981.28

    # 5. Late-issued post-due bill (KERC June 1, 2026 15-Clear-Day Guard)
    ext_late = isolated_client.post("/api/v1/extract-sample/late_issued_post_due").json()
    audit_late = isolated_client.post("/api/v1/audit", json=ext_late["extracted"]).json()
    assert audit_late["status"] == "FLAGGED"
    assert audit_late["due_date_audit"]["status"] == "ISSUED_AFTER_DUE"
    assert audit_late["due_date_audit"]["payment_window_days"] == -3
    assert audit_late["due_date_audit"]["lawful_min_due_date"] == "2026-12-03"
    assert audit_late["due_date_audit"]["contestable_interest_inr"] == 42.50
    assert audit_late["anomaly_card"]["unlocked"] is True
    assert "June 1, 2026" in audit_late["anomaly_card"]["aee_copy_text"]
    assert audit_late["responsibility"]["primary_owner"] == "BESCOM_ISSUE"
    assert any(
        item["code"] == "due_window" and item["status"] == "ERROR_BESCOM"
        for item in audit_late["line_items"]
    )

    # Unknown sample -> clean 404
    missing = isolated_client.post("/api/v1/extract-sample/unknown_id")
    assert missing.status_code == 404


def test_forecast_and_creep_endpoints(isolated_client: TestClient) -> None:
    heatwave = isolated_client.post(
        "/api/v1/forecast",
        json={
            "u_t": 120.0,
            "day_t": 18,
            "cycle_days": 30,
            "personal_cap": 150.0,
            "sanc_load_kw": 2.0,
            "fppca_rate": 0.38,
            "past_mean_tmax": 33.0,
            "heatwave_delta_c": 3.0,
            "ac_tweak_on": False,
            "geyser_tweak_on": False,
        },
    )
    assert heatwave.status_code == 200
    hw_body = heatwave.json()
    assert hw_body["projected_units"] > 200.0
    assert hw_body["cliff_breach_prob"] > 0.65
    assert hw_body["cliff_rupee_jump"] == 1371.90
    assert len(hw_body["daily_series"]) == 31
    assert hw_body["validation_mae"]["weather_tmax_ridge"] < hw_body["validation_mae"]["linear_run_rate"]

    tweaked = isolated_client.post(
        "/api/v1/forecast",
        json={
            "u_t": 120.0,
            "day_t": 18,
            "cycle_days": 30,
            "personal_cap": 150.0,
            "sanc_load_kw": 2.0,
            "fppca_rate": 0.38,
            "past_mean_tmax": 33.0,
            "heatwave_delta_c": 3.0,
            "ac_tweak_on": True,
            "geyser_tweak_on": True,
        },
    )
    assert tweaked.status_code == 200
    tw_body = tweaked.json()
    assert tw_body["projected_units"] < 200.0
    assert tw_body["cliff_breach_prob"] < 0.35

    creep = isolated_client.post(
        "/api/v1/creep",
        json={"reading_1": 49931.0, "reading_2": 49931.35, "hours_elapsed": 1.0, "fppca_rate": 0.20},
    )
    assert creep.status_code == 200
    assert creep.json() == {
        "hourly_kwh": 0.35,
        "monthly_phantom_units": 252.0,
        "monthly_cost_inr": 1731.74,
        "severity": "ELEVATED",
    }


def _make_sample_jpeg_bytes() -> bytes:
    """Create a valid non-blank textured JPEG image in memory for upload tests."""
    img = Image.new("RGB", (64, 64), (240, 240, 235))
    draw = ImageDraw.Draw(img)
    draw.rectangle([8, 8, 56, 56], outline=(20, 30, 40), width=3)
    draw.line([(10, 20), (54, 48)], fill=(10, 120, 110), width=2)
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def test_extract_upload_and_meter_read_routes(
    isolated_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_bill_ocr(**kwargs: Any) -> Any:
        bill = demo_fixtures.get_bill_sample("nov_2026_valid")
        assert bill is not None
        if kwargs.get("simulate_ocr_typo"):
            bill["pres_rdg"] = 49934.0
        return (
            bill,
            "gemini",
            "gemini-4-hydrogen",
            False,
            123.4,
            [
                ocr_client.PipelineStep(
                    layer="layer_1_gemini",
                    provider="gemini_key_1",
                    model="gemini-4-hydrogen",
                    status="success",
                    latency_ms=123.4,
                )
            ],
        )

    async def fake_meter_ocr(**kwargs: Any) -> Any:
        return (
            {
                "meter_reading_kwh": 50051.0,
                "raw_display_text": "050051.0 kWh",
                "confidence": "HIGH",
            },
            "gemini",
            "gemini-3.6-flash",
            False,
            420,
            [],
        )

    monkeypatch.setattr(ocr_client, "extract_bill_from_image", fake_bill_ocr)
    monkeypatch.setattr(ocr_client, "extract_meter_reading_with_fallback", fake_meter_ocr)

    valid_jpeg = _make_sample_jpeg_bytes()
    bill_resp = isolated_client.post(
        "/api/v1/extract",
        files={"file": ("bill.jpg", valid_jpeg, "image/jpeg")},
        data={"simulate_ocr_typo": "true"},
    )
    assert bill_resp.status_code == 200
    assert bill_resp.json()["checksum"]["passed"] is False
    assert bill_resp.json()["extracted"]["pres_rdg"] == 49934.0

    # Empty upload rejected cleanly with 400 INVALID_IMAGE_FILE
    empty_resp = isolated_client.post(
        "/api/v1/extract",
        files={"file": ("empty.jpg", b"", "image/jpeg")},
    )
    assert empty_resp.status_code == 400
    assert empty_resp.json()["error"] == "INVALID_IMAGE_FILE"

    # Live meter read route with prev_bill_reading computes units_used_so_far
    meter_resp = isolated_client.post(
        "/api/v1/meter-read",
        files={"file": ("meter.jpg", valid_jpeg, "image/jpeg")},
        data={"prev_bill_reading": "49931.0"},
    )
    assert meter_resp.status_code == 200
    m_body = meter_resp.json()
    assert m_body["meter_reading_kwh"] == 50051.0
    assert m_body["units_used_so_far"] == 120.0

    # Meter sample endpoints
    ms1 = isolated_client.post("/api/v1/meter-read-sample/day18_april")
    assert ms1.status_code == 200
    assert ms1.json()["units_used_so_far"] == 120.0

    ms2 = isolated_client.post("/api/v1/meter-read-sample/creep_t2")
    assert ms2.status_code == 200
    assert ms2.json()["meter_reading_kwh"] == 49931.35

    ms_404 = isolated_client.post("/api/v1/meter-read-sample/nope")
    assert ms_404.status_code == 404


def test_extract_exhausted_returns_offline_manual_fallback(
    isolated_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail_ocr(**kwargs: Any) -> Any:
        raise ocr_client.OCRProvidersExhaustedError(
            "Cloud OCR temporarily unreachable",
            [
                ocr_client.PipelineStep(
                    layer="layer_1_gemini",
                    provider="gemini",
                    model="gemini-4-hydrogen",
                    status="failed",
                    detail="429",
                )
            ],
        )

    monkeypatch.setattr(ocr_client, "extract_bill_from_image", fail_ocr)
    resp = isolated_client.post(
        "/api/v1/extract",
        files={"file": ("bill.jpg", _make_sample_jpeg_bytes(), "image/jpeg")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["provider_used"] == "offline_manual_fallback"
    assert body["checksum"]["passed"] is False
    assert len(body["pipeline_steps"]) == 1
