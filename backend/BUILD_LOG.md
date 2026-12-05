# VidyuGuard BLR — Backend Module Build & Verification Log

## Module 0 — Monorepo Init, `.gitignore`, Python Venv & Vite `/api` Proxy
**Status:** Verified & Passing (with note on local Node.js)

### Files Created
- `.gitignore` — blocks `.env`, `.env.*` (except `.env.example`), `backend/.env`, `frontend/.env`, `*.key`, `__pycache__/`, `*.py[cod]`, `.venv/`, `venv/`, `*.db`, `*.sqlite3`, `node_modules/`, `frontend/dist/`.
- `backend/requirements.txt` — `fastapi`, `uvicorn[standard]`, `pydantic>=2.0`, `python-multipart`, `httpx`, `numpy`, `google-genai>=1.5.0`, `python-dotenv`, `pytest`.
- `backend/.env.example` — placeholder template (no real keys).
- `backend/.env` — local placeholder file created and verified ignored via `git check-ignore -v backend/.env`.
- `frontend/` (`package.json`, `vite.config.js`, `index.html`, `src/main.jsx`, `src/index.css`, `src/App.jsx`) — Vite + React 18 + Tailwind CSS v4 (`@tailwindcss/vite`) + `recharts` + `lucide-react`, with `/api` proxy to `http://127.0.0.1:8000` on port `5173`.

### Verification Results
- `git clone https://github.com/3xRV-Hackathon/SpaceOrigin.git` succeeded (empty repo cloned to `D:\3xRV\SpaceOrigin`).
- `backend\.venv` created with Python `3.14.10` and `pip install -r backend\requirements.txt` succeeded (`fastapi 0.165.1`, `pydantic 2.14.4`, `numpy 2.5.5`, `google-genai 3.7.0`, `httpx 0.29.0`, `pytest 9.2.0`).
- `git status --untracked-files=all --short` confirmed `backend/.env` and `backend/.venv/` are not staged/tracked.
- **Note:** `node` / `npm` is not installed on this Windows machine, so `npm install` was not executed locally; `frontend/package.json` and `frontend/vite.config.js` are ready for Tharun to run `npm install` and `npm run dev` immediately after `main` is pushed.

---

## Module 1 — SQLite Cache (`database.py`) & Pydantic v2 Contracts (`schemas.py`)
**Status:** Verified & Passing (`5/5` tests in `test_module1.py`)

### Files Created / Updated
- `backend/database.py` — SQLite WAL-mode persistence (`vidyuguard.db`) with `get_connection()`, `init_db()`, `get_ocr_cache()`, `set_ocr_cache()`, `get_weather_cache()`, `get_weather_cache_metadata()`, and `set_weather_cache()`.
- `backend/schemas.py` — Strict Pydantic v2 contracts (`ExtractedBill`, `ChecksumResult`, `PipelineStep`, `ExtractResponse`, `WaterfallItem`, `LoadRightsizing`, `AnomalyCard`, `AuditResponse`, `ForecastRequest`, `FittedParams`, `DailySeriesPoint`, `ValidationMAE`, `ForecastResponse`, `CreepRequest`, `CreepResponse`, `HealthResponse`, `WeatherResponse`), including `day_t <= cycle_days` validation.
- `backend/tests/test_module1.py` — Unit tests for WAL initialization, OCR/weather cache roundtrips + upserts + corrupt JSON resilience, locked Part 5 JSON contracts, and invalid-input rejection.
- `.gitignore` — Added `*.db-wal`, `*.db-shm`, `*.sqlite3-wal`, `*.sqlite3-shm` so SQLite WAL sidecar files are never committed.

### Verification Results
- `python -c "import sys; sys.path.insert(0, 'backend'); import database, schemas; database.init_db(); print('MODULE 1 OK')"` -> `MODULE 1 OK`.
- `pytest backend/tests/test_module1.py -v` -> `5 passed`.

---

## Module 2 — Deterministic KERC FY 2026–27 Tariff Engine (`tariff_engine.py`) & 15-Case Truth Suite (`test_tariff.py`)
**Status:** Verified & Passing (`16/16` tests in `test_tariff.py`, `21/21` total across `backend/tests`)

### Files Created
- `backend/tariff_engine.py` — Deterministic KERC FY 2026–27 LT-1 tariff constants and functions: `unit_bundle_rate()`, `run_checksum_gate()`, `compute_cliff_jump()`, `audit_bescom_bill()`, and `analyze_creep()`.
- `backend/tests/test_tariff.py` — All 15 mandatory KERC truth-table cases (`T01`–`T15`) plus `test_creep_audit_elevated_preset` (`49931.0 -> 49931.35` in `1 hr` -> `₹1,731.74/month`, `ELEVATED`).

### Verification Results
- `pytest backend\tests\test_tariff.py -v` -> `16 passed`.
- `pytest backend\tests -v` -> `21 passed`.

---

## Module 3 — 5-Layer Vision/OCR Failover Client (`ocr_client.py`)
**Status:** Verified & Passing (`6/6` tests in `test_ocr.py`, `27/27` total across `backend/tests`, live-verified across Gemini, Groq, NVIDIA NIM, and OpenRouter)

### Files Created
- `backend/ocr_client.py` — 5-layer vision OCR cascade (`SHA-256 SQLite cache -> Gemini cascade -> Groq qwen/qwen3.8-27b -> NVIDIA nvidia/nemotron-3.5-super-vl-120b-a12b -> OpenRouter openrouter/free`), `get_configured_providers()`, `test_all_providers_health()`, balanced JSON extractor `_extract_json_block()`, and schema normalizer `normalize_extracted_bill()`.
- `backend/tests/test_ocr.py` — Unit tests for markdown/brace JSON extraction, noisy-string coercion + all-zero rejection, SHA-256 cache hits + non-destructive typo simulation, `AQ.` Vertex Express -> AI Studio fallback + multi-layer failover, `OFFLINE_DEMO_MODE` gating, and automatic HTTP 400 retry without `extra_body`.

### Engineering Fixes Found & Resolved During Live Testing
1. **Gemini minimum deadline (`400 INVALID_ARGUMENT`):** `_ping_gemini()` initially used `HttpOptions(timeout=8000)`, which Gemini rejects because its minimum allowed deadline is `10s`; raised to `12000 ms` (`test_all_providers_health()` now reports `ok: true` across all 5 configured keys).
2. **`AQ.` key mode fallback (`403 PERMISSION_DENIED` on Vertex Express):** Removed early exit on non-401/403 Vertex errors so `AQ.` keys cleanly try `vertexai=True` first and fall back to `genai.Client(api_key=key)`.
3. **Thinking-token latency & truncation across Flash/Nemotron models:**
   - Passed `ThinkingConfig(thinking_budget=0)` and `max_output_tokens=2048` for `gemini-4-hydrogen` / `gemini-3.8-flash` / `gemini-3.6-flash` (omitted on `gemini-3.5-flash-lite` which rejects `thinking_budget`), cutting live extraction latency from ~50s to `9.15s` (`gemini-4-hydrogen`) and `1.94s` (`gemini-3.6-flash`).
   - Passed `max_tokens=4096` plus `chat_template_kwargs={"enable_thinking": False}` (NVIDIA) and `reasoning={"effort": "none"}` (OpenRouter) with automatic plain retry on HTTP 400, eliminating empty-content `finish_reason: length` failures and cutting NVIDIA/OpenRouter latency to `2.65s` and `4.14s`.

### Verification Results
- `pytest backend\tests -v` -> `27 passed in 0.49s`.
- Live `test_all_providers_health()` -> `gemini_1`, `gemini_2`, `groq`, `nvidia`, `openrouter` all `"ok": true`.
- Live BESCOM slip OCR (`high-electricity-bill-since-last-month-v0-wkzjj7z1ma5i1.webp`):
  - Cold call -> `gemini / gemini-4-hydrogen`, `cache_hit=False`, `9150.2 ms`, `pres_rdg=14000.0`, `printed_net_payable=335.0`.
  - Repeat call -> `sqlite_cache / gemini-4-hydrogen`, `cache_hit=True`, `1.6 ms`, 0 cloud API calls.

---

## Module 3+ Add-Ons — Meter LCD Photo OCR & KERC June 1, 2026 15-Clear-Day Due-Date Guard
**Status:** Verified & Passing (`32/32` total across `backend/tests`)

### Files Updated
- `backend/schemas.py` — Added `bill_issue_date`, `due_date`, `interest_charged` to `ExtractedBill`; added `DueDateCompliance` + `due_date_audit` to `AuditResponse`; added `MeterReadResponse`.
- `backend/tariff_engine.py` — Added `check_due_date_compliance()` enforcing KERC's May 2026 (eff. June 1, 2026) 15-clear-day payment-window mandate (`ISSUED_AFTER_DUE`, `SHORT_WINDOW`, `COMPLIANT`, `UNKNOWN`), added `interest_charged` to `reconciled_total`, and updated `_build_aee_copy_text()` to cite KERC's June 1, 2026 order + corrected lawful due date + interest-waiver request.
- `backend/ocr_client.py` — Refactored shared `_run_vision_cascade()` helper, updated `BESCOM_OCR_SYSTEM_PROMPT` & `normalize_extracted_bill()` for `bill_issue_date`, `due_date`, and `interest_charged`, and added `METER_OCR_PROMPT`, `normalize_meter_reading()`, and `extract_meter_reading_with_fallback()` using `"meter:" + sha256` SQLite cache namespace isolation.
- `backend/tests/test_tariff.py` — Added `T16` (`ISSUED_AFTER_DUE`, `-3` days, `₹42.50` contestable interest), `T17` (`SHORT_WINDOW`, `6` days), and `T18` (`COMPLIANT`, `15` clear days).
- `backend/tests/test_ocr.py` & `backend/tests/test_module1.py` — Added Meter LCD OCR + cache namespace isolation tests and `MeterReadResponse` / `DueDateCompliance` schema checks.
- *(Note: `POST /api/v1/meter-read`, `POST /api/v1/meter-read-sample/{sample_id}`, and `late_issued_post_due` demo fixture will be wired into `main.py` and `demo_fixtures.py` in Module 5.)*

---

## Module 4 — Open-Meteo Weather Client (`weather_client.py`) & 1-Param Ridge Forecaster (`forecaster.py`)
**Status:** Verified & Passing (`4/4` tests in `test_forecast.py`, `36/36` total across `backend/tests`, live Open-Meteo API verified)

### Files Created
- `backend/weather_client.py` — Async `httpx` client fetching Bengaluru (`12.9716, 77.5946`) 16-day `temperature_2m_max` from Open-Meteo once per IST day into SQLite `weather_cache`, with `[33.0] * 16` offline fallback.
- `backend/forecaster.py` — Closed-form 1-parameter non-negative Ridge cooling model (`> 27.0°C`) with cool-month median `b0`, damped mid-month drift (`alpha = t / N`), period-scaled uncertainty cone (`sigma_rem = sigma_u * (N - t) / N`), `math.erf` breach probabilities, AC (`-8.4 u`) & Geyser (`-4.0 u`) what-if toggles, Day `0..30` Recharts `daily_series`, and live Leave-One-Out MAE comparison across `naive_last_cycle`, `linear_run_rate`, and `weather_tmax_ridge`.
- `backend/tests/test_forecast.py` — Unit tests verifying unified April targets (`196.8`, `205.8`, `193.4`, `74%` -> `23%` cliff risk, `₹1,371.90` jump), `ForecastResponse` schema conformance, LOO MAE model ordering, end-of-cycle edge cases, and Open-Meteo daily caching + failure fallback.

### Verification Results
- `pytest backend\tests -v` -> `36 passed in 0.62s`.
- Unified April targets: `Normal: 196.8`, `Heatwave: 205.8`, `Tweaked: 193.4`.
- Live Open-Meteo Bengaluru check: `2026-12-05 open-meteo 16 [28.7, 28.8, 29.3, 30.0, 29.8] CACHE MATCH: True`.

---

## Module 5 — Demo Fixtures (`demo_fixtures.py`) & FastAPI Server (`main.py`)
**Status:** Verified & Passing (`5/5` tests in `test_api.py`, `41/41` total across `backend/tests`, live `uvicorn` HTTP server probe passing across all endpoints + Swagger `/docs`)

### Files Created / Updated
- `backend/demo_fixtures.py` — 5 instant bill sample payloads (`nov_2026_valid`, `nov_2026_typo`, `delayed_38d_anomaly`, `negative_iod_credit`, `late_issued_post_due`), 3 instant meter LCD sample payloads (`day18_april`, `creep_t1`, `creep_t2`), and `BLR_12M_HISTORY`.
- `backend/main.py` — FastAPI server with CORS (`localhost:5173`, `127.0.0.1:5173`), lifespan startup (SQLite WAL init, Ridge fitting, Open-Meteo pre-warm), global unhandled-exception handler, upload validation (`15 MB` limit, mime inference), and 9 endpoints:
  - `GET /api/v1/health`
  - `POST /api/v1/extract`
  - `POST /api/v1/extract-sample/{sample_id}`
  - `POST /api/v1/audit`
  - `POST /api/v1/forecast` (auto-anchors April scenario temperature pattern when simulating April heatwaves during December while using live Open-Meteo data)
  - `POST /api/v1/creep`
  - `GET /api/v1/weather/bengaluru`
  - `POST /api/v1/meter-read`
  - `POST /api/v1/meter-read-sample/{sample_id}`
- `backend/schemas.py` — Added `forecast_mode` (`"auto" | "live_open_meteo" | "april_scenario"`) to `ForecastRequest`.
- `backend/tests/test_api.py` — End-to-end `TestClient` suite covering all 9 routes, 5 bill samples, 3 meter samples, 404/400/503 error paths, KERC 15-clear-day violation, and Ridge forecast + creep outputs.

### Verification Results
- `pytest backend\tests -v` -> `41 passed in 1.05s`.
- Live `uvicorn` HTTP probe on `http://127.0.0.1:8000`: `/api/v1/health` (`200`), `/api/v1/weather/bengaluru` (`200`, `open-meteo`, 16 days), `/api/v1/extract-sample/nov_2026_typo` (`checksum.passed=False`), `/api/v1/extract-sample/late_issued_post_due` -> `/api/v1/audit` (`FLAGGED`, `ISSUED_AFTER_DUE`, `lawful_min_due_date=2026-12-03`), `/api/v1/forecast` (`207.4 ± 8.5 u`, `cliff_prob=0.81`), `/api/v1/creep` (`ELEVATED`, `1731.74`), `/api/v1/meter-read-sample/day18_april` (`50051.0 kWh`, `120.0` used), and `/docs` (`200`).
- Live `uvicorn --reload` stress test: verified WatchFiles does not reload-loop on SQLite WAL writes, tuned Gemini per-model `timeout_s=11.0` in `ocr_client.py` for faster failover, and verified real `.webp` multipart `POST /api/v1/extract` (`200`, `sqlite_cache`, `1.0 ms`, `checksum_passed=True`) -> `POST /api/v1/audit` (`200`, `FLAGGED`, `SHORT_WINDOW`, `unlocked=True`).

---

## Module 5+ Add-On — Line-by-Line Bill Explainer & 3-Way Responsibility Router
**Status:** Verified & Passing (`45/45` total across `backend/tests`)

### Files Updated
- `backend/schemas.py` — Added `BillLineItem`, `ResponsibilityItem`, `ResponsibilitySummary`, and attached `line_items` + `responsibility` to `AuditResponse` (preserving all prior keys).
- `backend/tariff_engine.py` — Added `_build_line_items()` (12 bilingual EN/KN ledger lines covering meter units, fixed load, EC, FPPCA, P&G, 9% EC-only tax, GJ subsidy, FY25 true-up, arrears, IOD credit, payment window, and net reconciliation, highlighting offending lines with `ERROR_BESCOM` or user savings with `ACTION_USER`) and `_build_responsibility()` (`BESCOM_ISSUE`, `YOUR_SIDE`, `KERC_POLICY_VALID`, `MIXED`).
- `backend/tests/test_tariff.py` & `backend/tests/test_api.py` — Added `T19`–`T22` verifying the Nov 2026 ledger/router (`YOUR_SIDE`, `₹3,600` savings, `₹269.59` KERC policy), `MIXED`, 201u normal-cycle `YOUR_SIDE`, `KERC_POLICY_VALID`, and live FastAPI `/audit` assertions.








