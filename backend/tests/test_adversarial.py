"""Adversarial Stress-Test Suite: unrelated images, Pillow EXIF/corruption, circuit breaker, math/boundary guards."""

from __future__ import annotations

import asyncio
import io
import math
from pathlib import Path
import sys
from typing import Any

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
import pytest
from pydantic import ValidationError

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import database  # noqa: E402
import forecaster  # noqa: E402
import image_guard  # noqa: E402
import main  # noqa: E402
import ocr_client  # noqa: E402
import schemas  # noqa: E402
import tariff_engine  # noqa: E402
import weather_client  # noqa: E402


def _textured_image_bytes(size: tuple[int, int] = (200, 120), mode: str = "RGB", fmt: str = "JPEG") -> bytes:
    img = Image.new(mode, size, (230, 230, 225) if mode != "RGBA" else (230, 230, 225, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, size[0] - 10, size[1] - 10], outline=(10, 20, 30) if mode != "RGBA" else (10, 20, 30, 255), width=4)
    draw.line([(0, 0), (size[0], size[1])], fill=(150, 40, 40) if mode != "RGBA" else (150, 40, 40, 255), width=3)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _blank_image_bytes() -> bytes:
    img = Image.new("RGB", (100, 100), (255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _exif_rotated_image_bytes() -> bytes:
    img = Image.new("RGB", (300, 100), (240, 240, 240))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, 280, 80], outline=(0, 0, 0), width=3)
    exif = img.getexif()
    exif[274] = 6  # Orientation 6 = 90 deg CW rotation -> transposing swaps 300x100 to 100x300
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


@pytest.fixture()
def adv_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "adv_test.db"
    monkeypatch.setattr(database, "DEFAULT_DB_PATH", db_file)
    ocr_client.reset_provider_cooldowns()

    async def fake_weather(*args: Any, **kwargs: Any) -> dict[str, Any]:
        today_iso = weather_client.get_ist_today_iso()
        database.set_weather_cache("Bengaluru", today_iso, [33.0] * 16, source="mock", db_path=db_file)
        return {"fetched_date": today_iso, "source": "mock", "daily_tmax_16d": [33.0] * 16}

    monkeypatch.setattr(weather_client, "get_bengaluru_tmax_16d", fake_weather)
    with TestClient(main.app, raise_server_exceptions=False) as client:
        yield client


def test_adv_unrelated_photo_rejected_no_hallucination(
    adv_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY_PRIMARY", "AIzaFakeAdvKey")
    monkeypatch.delenv("GEMINI_API_KEY_BACKUP", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OFFLINE_DEMO_MODE", "false")

    async def fake_dog_classifier(**kwargs: Any) -> dict[str, Any]:
        return {
            "is_valid_document": False,
            "detected_document_type": "UNRELATED_IMAGE",
            "utility_name_detected": "NONE",
            "rejection_reason": "Photo shows a golden retriever in a park, not an electricity bill.",
            "pres_rdg": 0.0,
            "prev_rdg": 0.0,
            "billed_units": 0.0,
            "printed_net_payable": 0.0,
        }

    monkeypatch.setattr(ocr_client, "_call_gemini_single", fake_dog_classifier)

    resp = adv_client.post(
        "/api/v1/extract",
        files={"file": ("dog.jpg", _textured_image_bytes(), "image/jpeg")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_valid_document"] is False
    assert body["detected_document_type"] == "UNRELATED_IMAGE"
    assert "retriever" in body["rejection_reason_en"].lower()
    assert body["rejection_reason_kn"]
    assert body["checksum"]["passed"] is False
    assert body["extracted"]["printed_net_payable"] == 0.0


def test_adv_vlm_hallucinating_true_with_all_zero_caught_by_firewall(
    adv_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY_PRIMARY", "AIzaFakeAdvKey")
    monkeypatch.delenv("GEMINI_API_KEY_BACKUP", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OFFLINE_DEMO_MODE", "false")

    async def sneaky_zero_vlm(**kwargs: Any) -> dict[str, Any]:
        return {
            "is_valid_document": True,
            "detected_document_type": "BESCOM_ELECTRICITY_BILL",
            "sanc_load_kw": 2.0,
            "pres_rdg": 0.0,
            "prev_rdg": 0.0,
            "billed_units": 0.0,
            "printed_net_payable": 0.0,
        }

    monkeypatch.setattr(ocr_client, "_call_gemini_single", sneaky_zero_vlm)

    resp = adv_client.post(
        "/api/v1/extract",
        files={"file": ("wall.jpg", _textured_image_bytes(), "image/jpeg")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_valid_document"] is False
    assert body["detected_document_type"] == "BLURRY_UNREADABLE"
    assert body["checksum"]["passed"] is False


def test_adv_vlm_impossible_numbers_caught_by_firewall(
    adv_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY_PRIMARY", "AIzaFakeAdvKey")
    monkeypatch.delenv("GEMINI_API_KEY_BACKUP", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OFFLINE_DEMO_MODE", "false")

    async def absurd_vlm(**kwargs: Any) -> dict[str, Any]:
        return {
            "is_valid_document": True,
            "detected_document_type": "BESCOM_ELECTRICITY_BILL",
            "sanc_load_kw": 9999.0,
            "pres_rdg": 120000.0,
            "prev_rdg": 10000.0,
            "billed_units": 110000.0,
            "printed_net_payable": 500000.0,
        }

    monkeypatch.setattr(ocr_client, "_call_gemini_single", absurd_vlm)

    resp = adv_client.post(
        "/api/v1/extract",
        files={"file": ("absurd.jpg", _textured_image_bytes(), "image/jpeg")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_valid_document"] is False
    assert body["checksum"]["passed"] is False


def test_adv_restaurant_receipt_rejected(
    adv_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY_PRIMARY", "AIzaFakeAdvKey")
    monkeypatch.delenv("GEMINI_API_KEY_BACKUP", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OFFLINE_DEMO_MODE", "false")

    async def swiggy_receipt(**kwargs: Any) -> dict[str, Any]:
        return {
            "is_valid_document": False,
            "detected_document_type": "OTHER_RECEIPT",
            "utility_name_detected": "SWIGGY",
            "rejection_reason": "Image is a Swiggy food delivery receipt, not a BESCOM bill.",
        }

    monkeypatch.setattr(ocr_client, "_call_gemini_single", swiggy_receipt)
    resp = adv_client.post(
        "/api/v1/extract",
        files={"file": ("swiggy.jpg", _textured_image_bytes(), "image/jpeg")},
    )
    assert resp.status_code == 200
    assert resp.json()["detected_document_type"] == "OTHER_RECEIPT"
    assert resp.json()["is_valid_document"] is False


def test_adv_image_guard_blank_corrupt_empty_oversize_exif_rgba() -> None:
    # Blank white PNG rejected
    with pytest.raises(image_guard.InvalidImageError):
        image_guard.sanitize_uploaded_image(_blank_image_bytes())

    # Corrupt renamed txt -> jpg rejected
    with pytest.raises(image_guard.InvalidImageError):
        image_guard.sanitize_uploaded_image(b"not an image at all")

    # 0-byte rejected
    with pytest.raises(image_guard.InvalidImageError):
        image_guard.sanitize_uploaded_image(b"")

    # Oversized >15MB rejected
    with pytest.raises(image_guard.InvalidImageError):
        image_guard.sanitize_uploaded_image(b"x" * (15 * 1024 * 1024 + 10))

    # EXIF sideways photo auto-transposed 300x100 -> 100x300
    out_bytes, mime, meta = image_guard.sanitize_uploaded_image(_exif_rotated_image_bytes())
    assert mime == "image/jpeg"
    assert meta["width"] == 100 and meta["height"] == 300
    assert len(out_bytes) > 100

    # RGBA PNG converted cleanly to RGB JPEG & downscaled if >1600px
    rgba_bytes = _textured_image_bytes(size=(2400, 1200), mode="RGBA", fmt="PNG")
    out2, mime2, meta2 = image_guard.sanitize_uploaded_image(rgba_bytes)
    assert mime2 == "image/jpeg"
    assert max(meta2["width"], meta2["height"]) == 1600


def test_adv_corrupt_and_blank_uploads_return_http_400(adv_client: TestClient) -> None:
    r_bad = adv_client.post("/api/v1/extract", files={"file": ("fake.jpg", b"not an image", "image/jpeg")})
    assert r_bad.status_code == 400
    assert r_bad.json()["error"] == "INVALID_IMAGE_FILE"

    r_empty = adv_client.post("/api/v1/extract", files={"file": ("empty.jpg", b"", "image/jpeg")})
    assert r_empty.status_code == 400
    assert r_empty.json()["error"] == "INVALID_IMAGE_FILE"

    r_blank = adv_client.post("/api/v1/extract", files={"file": ("blank.png", _blank_image_bytes(), "image/png")})
    assert r_blank.status_code == 400
    assert r_blank.json()["error"] == "INVALID_IMAGE_FILE"


def test_adv_messy_string_numbers_and_dates_coerced() -> None:
    raw = {
        "bill_period_start": "13/10/2026",
        "bill_period_end": "13-11-2026",
        "cycle_days": "31 days",
        "sanc_load_kw": "3.0 kW",
        "recorded_md_kw": "1.0 kW",
        "pres_rdg": "49,931",
        "prev_rdg": "49,924",
        "constant": None,
        "billed_units": "7 u",
        "gj_eligible_units": "N/A",
        "fppca_rate": "Rs. 0.20",
        "printed_tax": "₹3.65",
        "fy25_true_up_ec": "247.33",
        "fy25_true_up_tax": "22.26",
        "arrears": "",
        "iod_credit": float("nan"),
        "printed_net_payable": "₹1,717.45",
        "bill_issue_date": "13-Nov-2026",
        "due_date": "28/11/2026",
    }
    bill = ocr_client.normalize_extracted_bill(raw)
    assert bill.bill_period_start == "2026-10-13"
    assert bill.bill_period_end == "2026-11-13"
    assert bill.bill_issue_date == "2026-11-13"
    assert bill.due_date == "2026-11-28"
    assert bill.sanc_load_kw == 3.0
    assert bill.constant == 1.0
    assert bill.iod_credit == 0.0
    assert bill.printed_net_payable == 1717.45


def test_adv_meter_rollover_and_boundary_clamps() -> None:
    rollover = schemas.ExtractedBill(
        prev_rdg=99995.0,
        pres_rdg=12.0,
        billed_units=17.0,
        printed_tax=8.87,
        printed_net_payable=267.0,
    )
    chk = tariff_engine.run_checksum_gate(rollover)
    assert chk.passed is False
    assert chk.units_match is False
    assert "rollover" in chk.errors[0].lower()

    # Clamp cycle_days > 365 safely to 30 and gj_eligible_units > 200 safely to 200
    weird = schemas.ExtractedBill(
        cycle_days=999,
        sanc_load_kw=2.0,
        prev_rdg=1000.0,
        pres_rdg=1180.0,
        billed_units=180.0,
        gj_eligible_units=250.0,  # clamped to 200 -> 180 <= 200 -> full GJ subsidy!
        printed_tax=0.0,
        printed_net_payable=0.0,
    )
    audit = tariff_engine.audit_bescom_bill(weird)
    assert audit.status == "VALID"
    assert audit.reconciled_total == 0.0


def test_adv_forecaster_edge_cases_and_empty_history() -> None:
    empty_fit = forecaster.fit_ridge_cooling_model([])
    assert empty_fit["b0"] == 4.5
    assert empty_fit["beta_hat"] == 0.25

    for u_t, day_t in [(0.0, 0), (120.0, 30), (500.0, 18), (0.0, 30)]:
        out = forecaster.forecast_mid_month(u_t, day_t, 30, 33.0, [33.0] * 16, empty_fit)
        assert math.isfinite(out["projected_units"])
        assert 0.0 <= out["cliff_breach_prob"] <= 1.0


def test_adv_creep_invalid_inputs_return_422(adv_client: TestClient) -> None:
    r_zero_hr = adv_client.post(
        "/api/v1/creep",
        json={"reading_1": 100.0, "reading_2": 100.5, "hours_elapsed": 0.0},
    )
    assert r_zero_hr.status_code == 422

    r_reverse = adv_client.post(
        "/api/v1/creep",
        json={"reading_1": 200.0, "reading_2": 195.0, "hours_elapsed": 1.0},
    )
    assert r_reverse.status_code == 422


def test_adv_circuit_breaker_skips_429_model_and_offline_fallback(
    adv_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ocr_client.reset_provider_cooldowns()
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_key")
    monkeypatch.delenv("GEMINI_API_KEY_PRIMARY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY_BACKUP", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OFFLINE_DEMO_MODE", "false")

    calls = {"count": 0}

    class Fake429Resp:
        status_code = 429
        text = "rate limited"

        def raise_for_status(self) -> None:
            import httpx
            req = httpx.Request("POST", ocr_client.GROQ_API_URL)
            raise httpx.HTTPStatusError("429 Too Many Requests", request=req, response=self)  # type: ignore[arg-type]

    class FakeHttpClient:
        def __init__(self, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeHttpClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, *args: Any, **kwargs: Any) -> Fake429Resp:
            calls["count"] += 1
            return Fake429Resp()

    monkeypatch.setattr(ocr_client.httpx, "AsyncClient", FakeHttpClient)

    # First call hits 429 once -> trips 60s cooldown -> returns HTTP 200 offline_manual_fallback
    r1 = adv_client.post("/api/v1/extract", files={"file": ("b1.jpg", _textured_image_bytes(), "image/jpeg")})
    assert r1.status_code == 200
    assert r1.json()["provider_used"] == "offline_manual_fallback"
    assert r1.json()["checksum"]["passed"] is False
    assert calls["count"] == 1

    # Second call with different bytes immediately skips Groq due to active circuit breaker!
    r2 = adv_client.post("/api/v1/extract", files={"file": ("b2.jpg", _textured_image_bytes(size=(210, 125)), "image/jpeg")})
    assert r2.status_code == 200
    assert r2.json()["provider_used"] == "offline_manual_fallback"
    assert calls["count"] == 1  # Circuit breaker skipped network call!
    assert any(s["status"] == "skipped_cooldown" for s in r2.json()["pipeline_steps"])
    ocr_client.reset_provider_cooldowns()


def test_adv_global_exception_shield_returns_safe_500(
    adv_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Unexpected low-level crash")

    monkeypatch.setattr(tariff_engine, "audit_bescom_bill", boom)
    sample = schemas.ExtractedBill(pres_rdg=100, prev_rdg=90, billed_units=10, printed_tax=5.22, printed_net_payable=368.72)
    resp = adv_client.post("/api/v1/audit", json=sample.model_dump())
    assert resp.status_code == 500
    assert resp.json()["error"] == "INTERNAL_SAFE_GUARD"


def test_adv_meter_invalid_subject_handled_cleanly(
    adv_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY_PRIMARY", "AIzaFakeAdvKey")
    monkeypatch.delenv("GEMINI_API_KEY_BACKUP", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    async def fake_meter_non_meter(**kwargs: Any) -> dict[str, Any]:
        return {
            "is_valid_meter": False,
            "detected_subject": "UNRELATED_IMAGE",
            "rejection_reason": "Image shows a laptop keyboard, not an electricity meter.",
            "meter_reading_kwh": 0.0,
        }

    monkeypatch.setattr(ocr_client, "_call_gemini_single", fake_meter_non_meter)
    resp = adv_client.post(
        "/api/v1/meter-read",
        files={"file": ("keyboard.jpg", _textured_image_bytes(), "image/jpeg")},
        data={"prev_bill_reading": "49931.0"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_valid_meter"] is False
    assert body["detected_subject"] == "UNRELATED_IMAGE"
    assert body["units_used_so_far"] is None
