"""FastAPI server for VidyuGuard BLR (Fortress-hardened 4-layer Immune KERC Engine & 5-Layer OCR)."""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from pathlib import Path
import sys
import time
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

_BACKEND_DIR = str(Path(__file__).resolve().parent)
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

import database
import demo_fixtures
import forecaster
import image_guard
import ocr_client
import schemas
import tariff_engine
import weather_client

logger = logging.getLogger("vidyuguard")

_ENV_PATH = Path(__file__).resolve().parent / ".env"
if _ENV_PATH.exists():
    load_dotenv(_ENV_PATH, override=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize SQLite WAL DB, fit Ridge model, and pre-warm daily Bengaluru weather."""
    database.init_db()
    app.state.fitted_ridge_model = forecaster.fit_ridge_cooling_model(
        demo_fixtures.BLR_12M_HISTORY
    )
    try:
        await weather_client.get_bengaluru_tmax_16d()
    except Exception as exc:
        logger.warning("Startup weather pre-warm fell back cleanly: %s", exc)
    yield


app = FastAPI(
    title="VidyuGuard BLR API",
    version="1.1.0",
    description="Fortress-hardened, checksum-gated BESCOM audit & weather-adjusted Gruha Jyothi cliff forecaster.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(image_guard.InvalidImageError)
async def invalid_image_exception_handler(
    request: Request, exc: image_guard.InvalidImageError
) -> JSONResponse:
    """Return structured HTTP 400 JSON for empty, oversized, blank, or corrupt uploads."""
    return JSONResponse(
        status_code=400,
        content={"error": "INVALID_IMAGE_FILE", "message": str(exc)},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Global exception shield: log traceback locally, return safe structured JSON."""
    logger.exception("Unhandled error on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=500,
        content={
            "error": "INTERNAL_SAFE_GUARD",
            "message": "Request could not be processed safely. Please check inputs or retry.",
        },
    )


async def _read_and_sanitize_upload(file: UploadFile) -> tuple[bytes, str]:
    """Read upload and sanitize via Pillow EXIF/resize/blank/corruption guard."""
    raw = await file.read()
    sanitized_bytes, mime_type, _ = image_guard.sanitize_uploaded_image(raw)
    return sanitized_bytes, mime_type


@app.get("/health", response_model=schemas.HealthResponse, include_in_schema=False)
@app.get("/api/v1/health", response_model=schemas.HealthResponse)
async def health_check() -> schemas.HealthResponse:
    """Report SQLite readiness, configured AI providers, weather cache status, and offline mode."""
    db_ready = False
    weather_cached = False
    try:
        with database.get_connection() as conn:
            conn.execute("SELECT 1;").fetchone()
        db_ready = True
        today_iso = weather_client.get_ist_today_iso()
        weather_cached = (
            database.get_weather_cache(weather_client.BENGALURU_CITY, today_iso) is not None
        )
    except Exception as exc:
        logger.warning("Health DB check failed: %s", exc)

    return schemas.HealthResponse(
        status="ok" if db_ready else "degraded",
        db_ready=db_ready,
        providers_configured=ocr_client.get_configured_providers(),
        weather_cached=weather_cached,
        offline_demo_mode=ocr_client.is_offline_demo_mode(),
    )


@app.post("/api/v1/extract", response_model=schemas.ExtractResponse)
async def extract_bill(
    file: UploadFile = File(...),
    simulate_ocr_typo: bool = Form(False),
) -> schemas.ExtractResponse:
    """Extract bill fields via Pillow guard + 5-layer OCR + 2-stage Anti-Hallucination Gate."""
    image_bytes, mime_type = await _read_and_sanitize_upload(file)
    t0 = time.perf_counter()
    try:
        extracted_dict, provider_used, model_used, cache_hit, latency_ms, steps = (
            await ocr_client.extract_bill_from_image(
                image_bytes=image_bytes,
                mime_type=mime_type,
                simulate_ocr_typo=simulate_ocr_typo,
            )
        )
    except ocr_client.OCRProvidersExhaustedError as exc:
        lat = round((time.perf_counter() - t0) * 1000.0, 1)
        return schemas.ExtractResponse(
            cache_hit=False,
            provider_used="offline_manual_fallback",
            model_used="manual_checksum_gate",
            latency_ms=lat,
            pipeline_steps=exc.pipeline_steps,
            extracted=schemas.ExtractedBill(
                sanc_load_kw=0.0,
                recorded_md_kw=0.0,
                fppca_rate=0.0,
            ),
            checksum=schemas.ChecksumResult(
                passed=False,
                computed_units=0.0,
                units_match=False,
                tax_match=False,
                errors=[
                    "Cloud OCR temporarily unreachable — edit fields manually or use a cached sample."
                ],
            ),
            is_valid_document=True,
            detected_document_type="OFFLINE_FALLBACK",
            rejection_reason_en=None,
            rejection_reason_kn=None,
        )

    doc_meta = extracted_dict.pop("_validation", None) or {}
    is_valid_doc = bool(doc_meta.get("is_valid_document", True))
    detected_type = str(doc_meta.get("detected_document_type", "BESCOM_ELECTRICITY_BILL"))
    rej_en = doc_meta.get("rejection_reason_en")
    rej_kn = doc_meta.get("rejection_reason_kn")

    extracted_bill = schemas.ExtractedBill(**extracted_dict)
    if not is_valid_doc:
        checksum = schemas.ChecksumResult(
            passed=False,
            computed_units=0.0,
            units_match=False,
            tax_match=False,
            errors=[rej_en or "Uploaded photo is not a valid electricity bill."],
        )
    else:
        checksum = tariff_engine.run_checksum_gate(extracted_bill)

    return schemas.ExtractResponse(
        cache_hit=cache_hit,
        provider_used=provider_used,
        model_used=model_used,
        latency_ms=latency_ms,
        pipeline_steps=steps,
        extracted=extracted_bill,
        checksum=checksum,
        is_valid_document=is_valid_doc,
        detected_document_type=detected_type,
        rejection_reason_en=rej_en,
        rejection_reason_kn=rej_kn,
    )


@app.post("/api/v1/extract-sample/{sample_id}", response_model=schemas.ExtractResponse)
async def extract_sample(sample_id: str) -> schemas.ExtractResponse:
    """Return an instant pre-seeded BESCOM sample payload + live Checksum Gate result."""
    t0 = time.perf_counter()
    sample = demo_fixtures.get_bill_sample(sample_id)
    if sample is None:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown sample_id '{sample_id}'. Available: {list(demo_fixtures.BILL_SAMPLE_FIXTURES.keys())}",
        )

    extracted_bill = schemas.ExtractedBill(**sample)
    checksum = tariff_engine.run_checksum_gate(extracted_bill)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    step = schemas.PipelineStep(
        layer="layer_5_offline",
        provider="demo_fixture",
        model="preseeded-kerc-fy26-27",
        status="hit",
        latency_ms=latency_ms,
        detail=f"sample_id={sample_id}",
    )
    return schemas.ExtractResponse(
        cache_hit=True,
        provider_used="demo_fixture",
        model_used="preseeded-kerc-fy26-27",
        latency_ms=latency_ms,
        pipeline_steps=[step],
        extracted=extracted_bill,
        checksum=checksum,
        is_valid_document=True,
        detected_document_type="BESCOM_ELECTRICITY_BILL",
    )


@app.post("/api/v1/audit", response_model=schemas.AuditResponse)
async def audit_bill(bill: schemas.ExtractedBill) -> schemas.AuditResponse:
    """Run 4-layer immune audit, load right-sizing, due-date guard, ledger, and responsibility router."""
    return tariff_engine.audit_bescom_bill(bill)


@app.post("/api/v1/forecast", response_model=schemas.ForecastResponse)
async def forecast_usage(req: schemas.ForecastRequest) -> schemas.ForecastResponse:
    """Project cycle-end units, cliff risk, safe budgets, and LOO MAE using Ridge + Open-Meteo."""
    weather_info = await weather_client.get_bengaluru_tmax_16d()
    live_temps = weather_info.get("daily_tmax_16d") or list(weather_client.OFFLINE_FALLBACK_TMAX)

    if req.forecast_mode == "april_scenario":
        forecast_temps = [req.past_mean_tmax] * 16
    elif req.forecast_mode == "live_open_meteo":
        forecast_temps = live_temps
    else:
        live_mean = sum(live_temps) / float(len(live_temps))
        if req.past_mean_tmax >= 32.0 and live_mean < 31.5:
            shift = req.past_mean_tmax - live_mean
            forecast_temps = [round(t + shift, 1) for t in live_temps]
        else:
            forecast_temps = live_temps

    fitted_model = getattr(app.state, "fitted_ridge_model", None)
    if fitted_model is None:
        fitted_model = forecaster.fit_ridge_cooling_model(demo_fixtures.BLR_12M_HISTORY)
        app.state.fitted_ridge_model = fitted_model

    result = forecaster.forecast_mid_month(
        u_t=req.u_t,
        day_t=req.day_t,
        cycle_days=req.cycle_days,
        past_mean_tmax=req.past_mean_tmax,
        forecast_tmax_list=forecast_temps,
        fitted_model=fitted_model,
        personal_cap=req.personal_cap,
        sanc_load_kw=req.sanc_load_kw,
        fppca_rate=req.fppca_rate,
        heatwave_delta_c=req.heatwave_delta_c,
        ac_tweak_on=req.ac_tweak_on,
        geyser_tweak_on=req.geyser_tweak_on,
    )
    return schemas.ForecastResponse(**result)


@app.post("/api/v1/creep", response_model=schemas.CreepResponse)
async def creep_audit(req: schemas.CreepRequest) -> schemas.CreepResponse:
    """Compute hourly phantom draw and 30-day standby/fault waste."""
    return tariff_engine.analyze_creep(req)


@app.get("/api/v1/weather/bengaluru", response_model=schemas.WeatherResponse)
async def get_bengaluru_weather() -> schemas.WeatherResponse:
    """Return Bengaluru's cached 16-day Tmax forecast from Open-Meteo / SQLite."""
    data = await weather_client.get_bengaluru_tmax_16d()
    return schemas.WeatherResponse(**data)


@app.post("/api/v1/meter-read", response_model=schemas.MeterReadResponse)
async def read_meter_photo(
    file: UploadFile = File(...),
    prev_bill_reading: Optional[float] = Form(None),
) -> schemas.MeterReadResponse:
    """Extract cumulative kWh from a meter LCD photo via Pillow guard + 5-layer OCR cascade."""
    image_bytes, mime_type = await _read_and_sanitize_upload(file)
    try:
        meter_data, provider_used, model_used, cache_hit, latency_ms, _ = (
            await ocr_client.extract_meter_reading_with_fallback(
                image_bytes=image_bytes,
                mime_type=mime_type,
            )
        )
    except ocr_client.OCRProvidersExhaustedError:
        return schemas.MeterReadResponse(
            cache_hit=False,
            provider_used="offline_manual_fallback",
            model_used="manual_entry",
            latency_ms=0,
            meter_reading_kwh=0.0,
            raw_display_text="OFFLINE",
            confidence="LOW",
            units_used_so_far=None,
            is_valid_meter=False,
            detected_subject="OFFLINE_FALLBACK",
            rejection_reason="Cloud OCR temporarily unreachable — enter meter reading manually or use a sample.",
        )

    is_valid_meter = bool(meter_data.get("is_valid_meter", True))
    reading = float(meter_data["meter_reading_kwh"])
    units_used_so_far = (
        round(max(0.0, reading - prev_bill_reading), 1)
        if (is_valid_meter and prev_bill_reading is not None)
        else None
    )
    return schemas.MeterReadResponse(
        cache_hit=cache_hit,
        provider_used=provider_used,
        model_used=model_used,
        latency_ms=latency_ms,
        meter_reading_kwh=reading,
        raw_display_text=str(meter_data["raw_display_text"]),
        confidence=meter_data["confidence"],
        units_used_so_far=units_used_so_far,
        is_valid_meter=is_valid_meter,
        detected_subject=str(meter_data.get("detected_subject", "ELECTRICITY_METER")),
        rejection_reason=meter_data.get("rejection_reason"),
    )


@app.post("/api/v1/meter-read-sample/{sample_id}", response_model=schemas.MeterReadResponse)
async def read_meter_sample(
    sample_id: str,
    prev_bill_reading: Optional[float] = Query(None),
) -> schemas.MeterReadResponse:
    """Return an instant offline meter LCD reading sample for Tab 2 / Tab 3 demos."""
    t0 = time.perf_counter()
    sample = demo_fixtures.get_meter_sample(sample_id)
    if sample is None:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown sample_id '{sample_id}'. Available: {list(demo_fixtures.METER_SAMPLE_FIXTURES.keys())}",
        )

    reading = float(sample["meter_reading_kwh"])
    ref_prev = (
        prev_bill_reading
        if prev_bill_reading is not None
        else sample.get("default_prev_bill_reading")
    )
    units_used_so_far = (
        round(max(0.0, reading - float(ref_prev)), 1)
        if ref_prev is not None
        else None
    )
    latency_ms = int(round((time.perf_counter() - t0) * 1000.0))
    return schemas.MeterReadResponse(
        cache_hit=True,
        provider_used="demo_fixture",
        model_used="preseeded-meter-lcd",
        latency_ms=latency_ms,
        meter_reading_kwh=reading,
        raw_display_text=str(sample["raw_display_text"]),
        confidence=sample["confidence"],
        units_used_so_far=units_used_so_far,
        is_valid_meter=True,
        detected_subject="ELECTRICITY_METER",
    )
