"""Tests for Module 3: 5-layer OCR cascade, JSON normalization, AQ. mode fallback, and SHA-256 caching."""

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
import ocr_client  # noqa: E402


SAMPLE_EXTRACTED_RAW: dict[str, Any] = {
    "bill_period_start": "2026-10-13",
    "bill_period_end": "2026-11-13",
    "cycle_days": "31 days",
    "sanc_load_kw": "3.0 kW",
    "recorded_md_kw": "1.0",
    "pres_rdg": "49,931",
    "prev_rdg": 49924,
    "constant": 1,
    "billed_units": "7.0 u",
    "gj_eligible_units": None,
    "fppca_rate": "0.20",
    "printed_tax": "Rs. 3.65",
    "fy25_true_up_ec": 247.33,
    "fy25_true_up_tax": 22.26,
    "arrears": "N/A",
    "iod_credit": "-0.00",
    "printed_net_payable": "₹768.00",
    "is_estimated_bill": False,
}


def test_extract_json_block_handles_fences_and_noise() -> None:
    fenced = 'Here is the extracted bill:\n```json\n{"pres_rdg": 49931, "note": "braces } inside"}\n```\nDone.'
    parsed = ocr_client._extract_json_block(fenced)
    assert parsed["pres_rdg"] == 49931
    assert parsed["note"] == "braces } inside"

    with pytest.raises(ValueError):
        ocr_client._extract_json_block("No json here at all")


def test_normalize_extracted_bill_coerces_and_rejects_all_zero() -> None:
    bill = ocr_client.normalize_extracted_bill(SAMPLE_EXTRACTED_RAW)
    assert bill.cycle_days == 31
    assert bill.sanc_load_kw == 3.0
    assert bill.pres_rdg == 49931.0
    assert bill.printed_tax == 3.65
    assert bill.arrears == 0.0
    assert bill.printed_net_payable == 768.0

    with pytest.raises(ValueError):
        ocr_client.normalize_extracted_bill({"sanc_load_kw": 0, "pres_rdg": 0})


def test_sha256_cache_hit_and_non_destructive_typo_simulation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "ocr_cache_test.db"
    database.init_db(db_file)

    monkeypatch.setenv("GEMINI_API_KEY_PRIMARY", "AIzaFakeTestKeyForMock123")
    monkeypatch.delenv("GEMINI_API_KEY_BACKUP", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OFFLINE_DEMO_MODE", "false")

    calls = {"count": 0}

    async def fake_gemini_single(**kwargs: Any) -> dict[str, Any]:
        calls["count"] += 1
        return dict(SAMPLE_EXTRACTED_RAW)

    monkeypatch.setattr(ocr_client, "_call_gemini_single", fake_gemini_single)

    img = b"fake-bescom-slip-bytes-nov-2026"

    # First call: hits mocked Gemini and saves clean record in SQLite
    ext1, prov1, mod1, hit1, _, steps1 = asyncio.run(
        ocr_client.extract_bill_from_image(img, simulate_ocr_typo=True, db_path=db_file)
    )
    assert calls["count"] == 1
    assert hit1 is False
    assert prov1 == "gemini"
    assert mod1 == "gemini-4-hydrogen"
    assert ext1["pres_rdg"] == 49934.0  # Typo applied only to returned copy

    # Second call: hits Layer 0 SQLite cache with 0 API calls; clean reading preserved
    ext2, prov2, mod2, hit2, _, steps2 = asyncio.run(
        ocr_client.extract_bill_from_image(img, simulate_ocr_typo=False, db_path=db_file)
    )
    assert calls["count"] == 1
    assert hit2 is True
    assert prov2 == "sqlite_cache"
    assert mod2 == "gemini-4-hydrogen"
    assert ext2["pres_rdg"] == 49931.0
    assert steps2[0].status == "hit"


def test_aq_prefix_vertex_express_fallback_and_multilayer_failover(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "failover_test.db"
    database.init_db(db_file)

    monkeypatch.setenv("GEMINI_API_KEY_PRIMARY", "AQ.FakeVertexExpressKey")
    monkeypatch.delenv("GEMINI_API_KEY_BACKUP", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_groq")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-fake-nvidia")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-fake-openrouter")
    monkeypatch.setenv("OFFLINE_DEMO_MODE", "false")

    seen_gemini_modes: list[bool] = []

    async def failing_gemini(**kwargs: Any) -> dict[str, Any]:
        seen_gemini_modes.append(bool(kwargs["vertexai"]))
        raise RuntimeError("Simulated 429 quota exhausted")

    seen_http_urls: list[str] = []

    async def fake_openai_compat(
        *,
        layer: str,
        provider_name: str,
        url: str,
        model_name: str,
        steps: list[Any],
        **kwargs: Any,
    ) -> Any:
        seen_http_urls.append(provider_name)
        if provider_name in ("groq", "nvidia"):
            steps.append(
                ocr_client.PipelineStep(
                    layer=layer,
                    provider=provider_name,
                    model=model_name,
                    status="failed",
                    detail="Simulated HTTP 503",
                )
            )
            return None
        bill = ocr_client.normalize_extracted_bill(SAMPLE_EXTRACTED_RAW)
        steps.append(
            ocr_client.PipelineStep(
                layer=layer,
                provider=provider_name,
                model=model_name,
                status="success",
            )
        )
        return bill, provider_name, model_name

    monkeypatch.setattr(ocr_client, "_call_gemini_single", failing_gemini)
    monkeypatch.setattr(ocr_client, "_call_openai_compat_vision", fake_openai_compat)

    ext, prov, mod, hit, _, steps = asyncio.run(
        ocr_client.extract_bill_from_image(b"unique-bytes-failover", db_path=db_file)
    )

    # AQ. key must try vertexai=True first, then fallback to vertexai=False
    assert seen_gemini_modes[:4] == [True, True, True, True]
    assert seen_gemini_modes[4:] == [False, False, False, False]
    assert seen_http_urls == ["groq", "nvidia", "openrouter"]
    assert hit is False
    assert prov == "openrouter"
    assert mod == "openrouter/free"
    assert ext["printed_net_payable"] == 768.0
    assert any(s.layer == "layer_4_openrouter" and s.status == "success" for s in steps)


def test_offline_mode_blocks_cloud_on_miss_and_exhausted_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "offline_test.db"
    database.init_db(db_file)

    monkeypatch.setenv("OFFLINE_DEMO_MODE", "true")
    with pytest.raises(ocr_client.OCRProvidersExhaustedError) as exc_info:
        asyncio.run(ocr_client.extract_bill_from_image(b"uncached-image", db_path=db_file))
    assert any(s.layer == "layer_5_offline" for s in exc_info.value.pipeline_steps)

    monkeypatch.setenv("OFFLINE_DEMO_MODE", "false")
    monkeypatch.delenv("GEMINI_API_KEY_PRIMARY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY_BACKUP", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    with pytest.raises(ocr_client.OCRProvidersExhaustedError):
        asyncio.run(ocr_client.extract_bill_from_image(b"no-keys-image", db_path=db_file))


def test_openai_compat_retries_without_extra_body_on_400(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_payloads: list[dict[str, Any]] = []

    class FakeResp:
        def __init__(self, status_code: int, body: dict[str, Any], text: str = "") -> None:
            self.status_code = status_code
            self._body = body
            self.text = text

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self) -> dict[str, Any]:
            return self._body

    class FakeAsyncClient:
        def __init__(self, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, url: str, headers: dict[str, str], json: dict[str, Any]) -> FakeResp:
            seen_payloads.append(json)
            if "reasoning" in json:
                return FakeResp(400, {"error": "unsupported reasoning field"}, "400")
            import json as json_mod
            return FakeResp(
                200,
                {
                    "model": "free-vision-fallback",
                    "choices": [{"message": {"content": json_mod.dumps(SAMPLE_EXTRACTED_RAW)}}],
                },
            )

    monkeypatch.setattr(ocr_client.httpx, "AsyncClient", FakeAsyncClient)

    steps: list[ocr_client.PipelineStep] = []
    res = asyncio.run(
        ocr_client._call_openai_compat_vision(
            layer="layer_4_openrouter",
            provider_name="openrouter",
            url=ocr_client.OPENROUTER_API_URL,
            api_key="sk-or-test",
            model_name="openrouter/free",
            image_bytes=b"img",
            mime_type="image/jpeg",
            timeout_s=10.0,
            extra_body={"reasoning": {"effort": "none"}},
            steps=steps,
        )
    )
    assert res is not None
    assert len(seen_payloads) == 2
    assert "reasoning" in seen_payloads[0]
    assert "reasoning" not in seen_payloads[1]
    assert res[2] == "free-vision-fallback"


def test_meter_lcd_ocr_and_cache_namespace_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "meter_cache_test.db"
    database.init_db(db_file)

    monkeypatch.setenv("GEMINI_API_KEY_PRIMARY", "AIzaFakeMeterKey123")
    monkeypatch.delenv("GEMINI_API_KEY_BACKUP", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OFFLINE_DEMO_MODE", "false")

    calls = {"bill": 0, "meter": 0}

    async def fake_gemini_single(**kwargs: Any) -> dict[str, Any]:
        if kwargs.get("system_prompt") == ocr_client.METER_OCR_PROMPT:
            calls["meter"] += 1
            return {
                "meter_reading_kwh": 50051.0,
                "raw_display_text": "050051.0 kWh",
                "confidence": "HIGH",
            }
        calls["bill"] += 1
        return dict(SAMPLE_EXTRACTED_RAW)

    monkeypatch.setattr(ocr_client, "_call_gemini_single", fake_gemini_single)

    same_bytes = b"identical-image-bytes-for-namespace-test"

    # First: extract as meter photo -> cached under "meter:<sha256>"
    m1, prov1, mod1, hit1, lat1, _ = asyncio.run(
        ocr_client.extract_meter_reading_with_fallback(same_bytes, db_path=db_file)
    )
    assert hit1 is False
    assert prov1 == "gemini"
    assert mod1 == "gemini-4-hydrogen"
    assert isinstance(lat1, int)
    assert m1["meter_reading_kwh"] == 50051.0
    assert m1["raw_display_text"] == "050051.0 kWh"
    assert m1["confidence"] == "HIGH"
    assert m1["is_valid_meter"] is True

    # Repeat meter call -> hits "meter:<sha256>" cache (0 API calls)
    m2, prov2, _, hit2, _, _ = asyncio.run(
        ocr_client.extract_meter_reading_with_fallback(same_bytes, db_path=db_file)
    )
    assert hit2 is True
    assert prov2 == "sqlite_cache"
    assert m2["meter_reading_kwh"] == 50051.0
    assert calls["meter"] == 1

    # Extracting the same bytes as a BESCOM bill must NOT collide with meter cache
    b1, prov_b, _, hit_b, _, _ = asyncio.run(
        ocr_client.extract_bill_from_image(same_bytes, db_path=db_file)
    )
    assert hit_b is False
    assert prov_b == "gemini"
    assert b1["printed_net_payable"] == 768.0
    assert calls["bill"] == 1


def test_normalize_meter_reading_validation() -> None:
    norm = ocr_client.normalize_meter_reading(
        {"meter_reading_kwh": "49,931.35 kWh", "raw_display_text": "49931.35", "confidence": "high"}
    )
    assert norm["meter_reading_kwh"] == 49931.35
    assert norm["raw_display_text"] == "49931.35"
    assert norm["confidence"] == "HIGH"
    assert norm["is_valid_meter"] is True

    with pytest.raises(ValueError):
        ocr_client.normalize_meter_reading({"raw_display_text": "ERR"})

    with pytest.raises(ValueError):
        ocr_client.normalize_meter_reading({"meter_reading_kwh": -5.0})
