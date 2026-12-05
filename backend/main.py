"""FastAPI server for VidyuGuard BLR (KERC FY 2026-27 audit, 5-layer OCR, and Ridge forecaster)."""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path
import time
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import database
import demo_fixtures
import forecaster
import ocr_client
import schemas
import tariff_engine
import weather_client

logger = logging.getLogger("vidyuguard")

_ENV_PATH = Path(__file__).resolve().parent / ".env"
if _ENV_PATH.exists():
    load_dotenv(_ENV_PATH, override=False)

MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB guard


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
    version="1.0.0",
    description="Checksum-gated BESCOM LT-1 bill X-ray and weather-adjusted Gruha Jyothi cliff forecaster.",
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


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Prevent raw Python stack traces from leaking out of unexpected errors."""
    logger.exception("Unhandled error on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error while processing VidyuGuard request."},
    )


def _infer_upload_mime(file: UploadFile) -> str:
    """Resolve uploaded media mime type safely for vision providers."""
    ct = (file.content_type or "").strip().lower()
    if ct.startswith("image/") or ct == "application/pdf":
        return ct
    name = (file.filename or "").lower()
    if name.endswith(".png"):
        return "image/png"
    if name.endswith(".webp"):
        return "image/webp"
    if name.endswith(".pdf"):
        return "application/pdf"
    return "image/jpeg"


async def _read_validated_upload(file: UploadFile) -> tuple[bytes, str]:
    """Read and validate uploaded image bytes and mime type."""
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded file exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.",
        )
    return raw, _infer_upload_mime(file)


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
    """Extract BESCOM LT-1 bill fields via 5-layer OCR cascade and run Checksum Gate."""
    image_bytes, mime_type = await _read_validated_upload(file)
    try:
        extracted_dict, provider_used, model_used, cache_hit, latency_ms, steps = (
            await ocr_client.extract_bill_from_image(
                image_bytes=image_bytes,
                mime_type=mime_type,
                simulate_ocr_typo=simulate_ocr_typo,
            )
        )
    except ocr_client.OCRProvidersExhaustedError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "message": str(exc),
                "pipeline_steps": [s.model_dump() for s in exc.pipeline_steps],
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    extracted_bill = schemas.ExtractedBill(**extracted_dict)
    checksum = tariff_engine.run_checksum_gate(extracted_bill)
    return schemas.ExtractResponse(
        cache_hit=cache_hit,
        provider_used=provider_used,
        model_used=model_used,
        latency_ms=latency_ms,
        pipeline_steps=steps,
        extracted=extracted_bill,
        checksum=checksum,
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
    )


@app.post("/api/v1/audit", response_model=schemas.AuditResponse)
async def audit_bill(bill: schemas.ExtractedBill) -> schemas.AuditResponse:
    """Run deterministic KERC FY 2026-27 LT-1 bill audit, load right-sizing, and due-date guard."""
    return tariff_engine.audit_bescom_bill(bill)


@app.post("/api/v1/forecast", response_model=schemas.ForecastResponse)
async def forecast_usage(req: schemas.ForecastRequest) -> schemas.ForecastResponse:
    """Project cycle-end units, cliff risk, safe budgets, and LOO MAE using Ridge + Open-Meteo."""
    weather_info = await weather_client.get_bengaluru_tmax_16d()
    live_temps = weather_info.get("daily_tmax_16d") or list(weather_client.OFFLINE_FALLBACK_TMAX)

    # Anchor daily Open-Meteo pattern to summer scenario baseline when demonstrating April heatwaves in winter.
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
    """Extract cumulative kWh from a BESCOM meter LCD photo via the 5-layer OCR cascade."""
    image_bytes, mime_type = await _read_validated_upload(file)
    try:
        meter_data, provider_used, model_used, cache_hit, latency_ms, _ = (
            await ocr_client.extract_meter_reading_with_fallback(
                image_bytes=image_bytes,
                mime_type=mime_type,
            )
        )
    except ocr_client.OCRProvidersExhaustedError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "message": str(exc),
                "pipeline_steps": [s.model_dump() for s in exc.pipeline_steps],
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    reading = float(meter_data["meter_reading_kwh"])
    units_used_so_far = (
        round(max(0.0, reading - prev_bill_reading), 1)
        if prev_bill_reading is not None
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
    )
