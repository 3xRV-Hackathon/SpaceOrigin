"""5-layer resilient Vision/OCR cascade for BESCOM LT-1 thermal slips.

Layer 0: Local SQLite SHA-256 cache (0 API calls on repeated images)
Layer 1: Google Gemini via google-genai SDK (auto-detects AQ. Vertex Express vs AIza)
Layer 2: GroqCloud OpenAI-compatible vision (qwen/qwen3.8-27b)
Layer 3: NVIDIA NIM OpenAI-compatible vision (nvidia/nemotron-3.5-super-vl-120b-a12b)
Layer 4: OpenRouter Free Vision Router (openrouter/free)
Layer 5: Caller/endpoint offline fixture fallback when all providers fail or offline mode is on.

AI strictly performs verbatim OCR extraction into JSON; AI never computes rupee totals.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import time
from typing import Any, Callable, Optional, TypeVar

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
import httpx

import database
from schemas import ExtractedBill, PipelineStep

logger = logging.getLogger(__name__)

# Load local backend/.env automatically if present (never raises if absent)
_ENV_PATH = Path(__file__).resolve().parent / ".env"
if _ENV_PATH.exists():
    load_dotenv(_ENV_PATH, override=False)

GEMINI_MODEL_CASCADE: tuple[str, ...] = (
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
)

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_VISION_MODEL = "qwen/qwen3.8-27b"

NVIDIA_API_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
NVIDIA_VISION_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"

OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_VISION_MODEL = "openrouter/free"

BESCOM_OCR_SYSTEM_PROMPT = """You are a precision OCR extractor for Bengaluru BESCOM LT-1 electricity bills (Kannada and English thermal slips or portal PDFs).

CRITICAL RULES:
1. Extract ONLY the printed values verbatim into a single valid JSON object.
2. NEVER calculate, adjust, round, or invent rupee totals, differences, or taxes.
3. Return ONLY raw JSON with NO markdown commentary and NO extra text.
4. Use 0.0 for missing numeric fields (1.0 for constant if unreadable, 30 for cycle_days if unreadable), "" for missing dates, and false for missing booleans.

BESCOM FIELD MAPPING GUIDE:
- bill_period_start: YYYY-MM-DD start date (from Reading Period / Bill Period)
- bill_period_end: YYYY-MM-DD end date (Reading Date / Bill Date)
- cycle_days: integer number of billing days (e.g., 30, 31, 38)
- sanc_load_kw: Sanctioned Load in kW (ಮಂಜೂರಾದ ಲೋಡ್, e.g., from "3KW+0HP" extract 3.0)
- recorded_md_kw: Recorded Maximum Demand / MD in kW (if printed, else 0.0)
- pres_rdg: Present Reading / ಇಂದಿನ ರೀಡಿಂಗ್ (verbatim integer/float)
- prev_rdg: Previous Reading / ಹಿಂದಿನ ರೀಡಿಂಗ್ (verbatim integer/float)
- constant: Meter Constant / MF (usually 1.0)
- billed_units: Consumption / Units / ಬಳಕೆ ಯೂನಿಟ್ (verbatim printed kWh units)
- gj_eligible_units: Gruha Jyothi printed Entitlement Units / ಅರ್ಹ ಯೂನಿಟ್ cap E (prefer "Entitlement Units"; fall back to "Eligible for subsidy" only if Entitlement Units is absent; 0.0 if non-GJ)
- fppca_rate: FPPCA rate per unit in Rs. (preserve sign, e.g., 0.20, 0.38, -0.35; else 0.0)
- printed_tax: Electricity Tax / Tax on chargeable Energy Charges in Rs. (if Units chargeable is 0 and Sub-Total-2 == Sub-Total-1, use 0.0; NOT FY25 True-Up Tax)
- fy25_true_up_ec: FY25 True-Up Energy / Adjustment charge in Rs. (if GJ SUB offset is also printed, use net EC = EC + GJ SUB; else 0.0)
- fy25_true_up_tax: FY25 True-Up Tax in Rs. (if GJ TAX offset is also printed, use net Tax = TAX + GJ TAX; else 0.0)
- arrears: Previous Arrears / ಬಾಕಿ in Rs. (else 0.0)
- iod_credit: Interest on Deposit (IOD) credit in Rs. (preserve negative sign if credit/deduction like -3500.00, else 0.0)
- interest_charged: Late-payment Interest / ಬಡ್ಡಿ charged on the bill in Rs. (if printed, else 0.0; NOT IOD credit)
- printed_net_payable: Net Payable / ಪಾವತಿಸಬೇಕಾದ ಮೊತ್ತ in Rs. (preserve negative sign if credit balance like -2981.00)
- is_estimated_bill: true if marked DL / Door Lock / Estimated / Provisional / Average bill, else false
- bill_issue_date: YYYY-MM-DD actual bill generation/issuance date (if printed, else null)
- due_date: YYYY-MM-DD printed payment due date / ಪಾವತಿಗೆ ಕಡೆಯ ದಿನಾಂಕ (if printed, else null)

Required JSON keys:
{
  "bill_period_start": "",
  "bill_period_end": "",
  "cycle_days": 30,
  "sanc_load_kw": 0.0,
  "recorded_md_kw": 0.0,
  "pres_rdg": 0.0,
  "prev_rdg": 0.0,
  "constant": 1.0,
  "billed_units": 0.0,
  "gj_eligible_units": 0.0,
  "fppca_rate": 0.0,
  "printed_tax": 0.0,
  "fy25_true_up_ec": 0.0,
  "fy25_true_up_tax": 0.0,
  "arrears": 0.0,
  "iod_credit": 0.0,
  "interest_charged": 0.0,
  "printed_net_payable": 0.0,
  "is_estimated_bill": false,
  "bill_issue_date": null,
  "due_date": null
}"""

BESCOM_OCR_USER_PROMPT = (
    "Extract all BESCOM LT-1 fields verbatim from this bill/meter image into the exact JSON schema."
)

METER_OCR_PROMPT = (
    "You are a strict electricity meter display reader. Read ONLY the cumulative kWh (energy) "
    "number shown on this BESCOM meter LCD/dial. Ignore voltage (V), current (A), MD (kW), "
    "date, or time screens. Return ONLY valid JSON: "
    '{"meter_reading_kwh": float, "raw_display_text": str, "confidence": "HIGH"|"MEDIUM"|"LOW"}.'
)

METER_OCR_USER_PROMPT = (
    "Read ONLY the cumulative kWh reading displayed on this electricity meter screen into JSON."
)


class OCRProvidersExhaustedError(RuntimeError):
    """Raised when all enabled OCR cascade layers fail or offline mode blocks cloud calls."""

    def __init__(self, message: str, pipeline_steps: list[PipelineStep]) -> None:
        super().__init__(message)
        self.pipeline_steps = pipeline_steps


def _is_configured_key(val: Optional[str]) -> bool:
    """Return True if an env var contains a real key rather than an empty/template value."""
    if not val:
        return False
    cleaned = val.strip()
    if not cleaned or cleaned.startswith("<") or "YOUR_" in cleaned:
        return False
    return True


def is_offline_demo_mode() -> bool:
    """Return True when OFFLINE_DEMO_MODE is enabled."""
    return os.getenv("OFFLINE_DEMO_MODE", "false").strip().lower() in {"1", "true", "yes"}


def _get_gemini_keys() -> list[str]:
    """Return deduplicated non-empty Gemini keys in priority order."""
    keys: list[str] = []
    for env_name in ("GEMINI_API_KEY_PRIMARY", "GEMINI_API_KEY_BACKUP"):
        raw = os.getenv(env_name, "").strip()
        if _is_configured_key(raw) and raw not in keys:
            keys.append(raw)
    return keys


def get_configured_providers() -> dict[str, bool]:
    """Report which vision AI providers have configured keys in environment."""
    return {
        "gemini": len(_get_gemini_keys()) > 0,
        "groq": _is_configured_key(os.getenv("GROQ_API_KEY")),
        "nvidia": _is_configured_key(os.getenv("NVIDIA_API_KEY")),
        "openrouter": _is_configured_key(os.getenv("OPENROUTER_API_KEY")),
    }


def _strip_markdown_fences(text: str) -> str:
    """Remove leading/trailing markdown code fences around JSON payloads."""
    cleaned = text.strip()
    fence_match = re.match(
        r"^```(?:json|JSON)?\s*\n?(.*?)\n?```$",
        cleaned,
        flags=re.DOTALL,
    )
    if fence_match:
        return fence_match.group(1).strip()
    return re.sub(r"```(?:json|JSON)?", "", cleaned).strip()


def _extract_json_block(raw_text: str) -> dict[str, Any]:
    """Extract and parse the outermost balanced JSON object from model output."""
    if not raw_text or not raw_text.strip():
        raise ValueError("Empty OCR response text")

    cleaned = _strip_markdown_fences(raw_text)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = cleaned.find("{")
    if start == -1:
        raise ValueError("No JSON object found in OCR response")

    depth = 0
    in_string = False
    escape = False
    end = -1
    for idx in range(start, len(cleaned)):
        ch = cleaned[idx]
        if escape:
            escape = False
            continue
        if ch == "\\" and in_string:
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if not in_string:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = idx
                    break

    if end == -1:
        raise ValueError("Unterminated JSON object in OCR response")

    candidate = cleaned[start : end + 1]
    parsed = json.loads(candidate)
    if not isinstance(parsed, dict):
        raise ValueError("Extracted JSON root is not an object")
    return parsed


def _coerce_float(val: Any, default: float = 0.0) -> float:
    """Coerce messy OCR numeric strings (currency symbols, units, commas) into float."""
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return float(val)
    text = str(val).strip()
    if not text or text.lower() in {"na", "n/a", "null", "none", "-"}:
        return default
    cleaned = text.replace(",", "")
    match = re.search(r"[-+]?\d+(?:\.\d+)?", cleaned)
    if not match:
        return default
    try:
        return float(match.group(0))
    except ValueError:
        return default


def _coerce_int(val: Any, default: int = 30, minimum: int = 1) -> int:
    """Coerce OCR integer field safely with a lower bound."""
    num = int(round(_coerce_float(val, float(default))))
    return max(minimum, num)


def _coerce_bool(val: Any) -> bool:
    """Coerce boolean or BESCOM DL/estimated indicators into bool."""
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        return val.strip().lower() in {"true", "1", "yes", "dl", "door lock", "estimated"}
    return False


def _coerce_optional_str(val: Any) -> Optional[str]:
    """Normalize optional date/string values, converting empty or null strings to None."""
    if val is None:
        return None
    cleaned = str(val).strip()
    if not cleaned or cleaned.lower() in {"null", "none", "na", "n/a", "-"}:
        return None
    return cleaned


def normalize_extracted_bill(raw: dict[str, Any]) -> ExtractedBill:
    """Normalize raw model JSON into a validated ExtractedBill schema."""
    constant_val = _coerce_float(raw.get("constant"), 1.0)
    if constant_val <= 0.0:
        constant_val = 1.0

    normalized = {
        "bill_period_start": str(raw.get("bill_period_start") or "").strip(),
        "bill_period_end": str(raw.get("bill_period_end") or "").strip(),
        "cycle_days": _coerce_int(raw.get("cycle_days"), default=30, minimum=1),
        "sanc_load_kw": max(0.0, _coerce_float(raw.get("sanc_load_kw"), 0.0)),
        "recorded_md_kw": max(0.0, _coerce_float(raw.get("recorded_md_kw"), 0.0)),
        "pres_rdg": max(0.0, _coerce_float(raw.get("pres_rdg"), 0.0)),
        "prev_rdg": max(0.0, _coerce_float(raw.get("prev_rdg"), 0.0)),
        "constant": constant_val,
        "billed_units": max(0.0, _coerce_float(raw.get("billed_units"), 0.0)),
        "gj_eligible_units": max(0.0, _coerce_float(raw.get("gj_eligible_units"), 0.0)),
        "fppca_rate": _coerce_float(raw.get("fppca_rate"), 0.0),
        "printed_tax": max(0.0, _coerce_float(raw.get("printed_tax"), 0.0)),
        "fy25_true_up_ec": _coerce_float(raw.get("fy25_true_up_ec"), 0.0),
        "fy25_true_up_tax": _coerce_float(raw.get("fy25_true_up_tax"), 0.0),
        "arrears": _coerce_float(raw.get("arrears"), 0.0),
        "iod_credit": _coerce_float(raw.get("iod_credit"), 0.0),
        "interest_charged": max(0.0, _coerce_float(raw.get("interest_charged"), 0.0)),
        "printed_net_payable": _coerce_float(raw.get("printed_net_payable"), 0.0),
        "is_estimated_bill": _coerce_bool(raw.get("is_estimated_bill")),
        "bill_issue_date": _coerce_optional_str(raw.get("bill_issue_date")),
        "due_date": _coerce_optional_str(raw.get("due_date")),
    }
    bill = ExtractedBill(**normalized)

    # Reject completely blank hallucinations where every key numerical field is zero.
    if (
        bill.sanc_load_kw == 0.0
        and bill.pres_rdg == 0.0
        and bill.prev_rdg == 0.0
        and bill.billed_units == 0.0
        and bill.printed_net_payable == 0.0
    ):
        raise ValueError("OCR extracted all-zero bill payload; failing over to next provider")
    return bill


def normalize_meter_reading(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize raw meter LCD OCR JSON into verified meter_reading_kwh payload."""
    if "meter_reading_kwh" not in raw or raw.get("meter_reading_kwh") is None:
        raise ValueError("Missing meter_reading_kwh in meter OCR output")

    raw_val = raw.get("meter_reading_kwh")
    reading = _coerce_float(raw_val, -1.0)
    if reading < 0.0:
        raise ValueError(f"Invalid negative/unreadable meter_reading_kwh: {raw_val!r}")

    raw_text = str(raw.get("raw_display_text") or f"{reading:g} kWh").strip()
    conf = str(raw.get("confidence") or "MEDIUM").strip().upper()
    if conf not in {"HIGH", "MEDIUM", "LOW"}:
        conf = "MEDIUM"

    return {
        "meter_reading_kwh": round(reading, 3),
        "raw_display_text": raw_text,
        "confidence": conf,
    }


def apply_ocr_typo_simulation(bill: ExtractedBill) -> ExtractedBill:
    """Perturb present reading slightly to demonstrate the Checksum Gate in action."""
    if bill.pres_rdg <= 0.0:
        return bill.model_copy(update={"pres_rdg": bill.prev_rdg + bill.billed_units + 3.0})
    return bill.model_copy(update={"pres_rdg": round(bill.pres_rdg + 3.0, 2)})


T = TypeVar("T")


async def _call_gemini_single(
    *,
    api_key: str,
    vertexai: bool,
    model_name: str,
    image_bytes: bytes,
    mime_type: str,
    system_prompt: str = BESCOM_OCR_SYSTEM_PROMPT,
    user_prompt: str = BESCOM_OCR_USER_PROMPT,
    timeout_s: float = 11.0,
) -> dict[str, Any]:
    """Call a single Gemini model via google-genai async context manager."""
    client_kwargs: dict[str, Any] = {
        "api_key": api_key,
        "http_options": genai_types.HttpOptions(timeout=int(timeout_s * 1000)),
    }
    if vertexai:
        client_kwargs["vertexai"] = True

    part = genai_types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
    config_kwargs: dict[str, Any] = {
        "system_instruction": system_prompt,
        "temperature": 0.0,
        "response_mime_type": "application/json",
        "max_output_tokens": 2048,
    }
    # Disable thinking tokens on thinking-capable Flash/Hydrogen models so OCR stays fast and never truncates JSON.
    if "lite" not in model_name.lower():
        config_kwargs["thinking_config"] = genai_types.ThinkingConfig(thinking_budget=0)

    config = genai_types.GenerateContentConfig(**config_kwargs)

    async def _invoke() -> str:
        async with genai.Client(**client_kwargs).aio as aclient:
            resp = await aclient.models.generate_content(
                model=model_name,
                contents=[user_prompt, part],
                config=config,
            )
            return resp.text or ""

    raw_text = await asyncio.wait_for(_invoke(), timeout=timeout_s + 2.0)
    return _extract_json_block(raw_text)


async def _try_gemini_cascade(
    image_bytes: bytes,
    mime_type: str,
    steps: list[PipelineStep],
    *,
    system_prompt: str = BESCOM_OCR_SYSTEM_PROMPT,
    user_prompt: str = BESCOM_OCR_USER_PROMPT,
    normalizer: Callable[[dict[str, Any]], T] = normalize_extracted_bill,  # type: ignore[assignment]
) -> Optional[tuple[T, str, str]]:
    """Layer 1: Try all configured Gemini keys and model cascade."""
    keys = _get_gemini_keys()
    for key_idx, key in enumerate(keys):
        key_label = f"gemini_key_{key_idx + 1}"
        # AQ. keys are Vertex Express Mode first, then standard fallback.
        modes = (True, False) if key.startswith("AQ.") else (False,)

        for vertex_mode in modes:
            mode_label = "vertex_express" if vertex_mode else "ai_studio"

            for model_name in GEMINI_MODEL_CASCADE:
                t0 = time.perf_counter()
                try:
                    raw_dict = await _call_gemini_single(
                        api_key=key,
                        vertexai=vertex_mode,
                        model_name=model_name,
                        image_bytes=image_bytes,
                        mime_type=mime_type,
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                    )
                    parsed_obj = normalizer(raw_dict)
                    latency = round((time.perf_counter() - t0) * 1000.0, 1)
                    steps.append(
                        PipelineStep(
                            layer="layer_1_gemini",
                            provider=f"{key_label}:{mode_label}",
                            model=model_name,
                            status="success",
                            latency_ms=latency,
                        )
                    )
                    return parsed_obj, "gemini", model_name
                except genai_errors.APIError as exc:
                    latency = round((time.perf_counter() - t0) * 1000.0, 1)
                    code = getattr(exc, "code", None)
                    msg = f"APIError({code}): {str(exc)[:140]}"
                    steps.append(
                        PipelineStep(
                            layer="layer_1_gemini",
                            provider=f"{key_label}:{mode_label}",
                            model=model_name,
                            status="failed",
                            latency_ms=latency,
                            detail=msg,
                        )
                    )
                    if code in (401, 403):
                        break
                except Exception as exc:
                    latency = round((time.perf_counter() - t0) * 1000.0, 1)
                    steps.append(
                        PipelineStep(
                            layer="layer_1_gemini",
                            provider=f"{key_label}:{mode_label}",
                            model=model_name,
                            status="failed",
                            latency_ms=latency,
                            detail=f"{type(exc).__name__}: {str(exc)[:140]}",
                        )
                    )

    return None


async def _call_openai_compat_vision(
    *,
    layer: str,
    provider_name: str,
    url: str,
    api_key: str,
    model_name: str,
    image_bytes: bytes,
    mime_type: str,
    timeout_s: float,
    extra_headers: Optional[dict[str, str]] = None,
    extra_body: Optional[dict[str, Any]] = None,
    system_prompt: str = BESCOM_OCR_SYSTEM_PROMPT,
    user_prompt: str = BESCOM_OCR_USER_PROMPT,
    normalizer: Callable[[dict[str, Any]], T] = normalize_extracted_bill,  # type: ignore[assignment]
    steps: list[PipelineStep],
) -> Optional[tuple[T, str, str]]:
    """Call an OpenAI-compatible vision endpoint (Groq, NVIDIA NIM, OpenRouter)."""
    b64 = base64.b64encode(image_bytes).decode("ascii")
    data_uri = f"data:{mime_type};base64,{b64}"

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)

    base_payload: dict[str, Any] = {
        "model": model_name,
        "temperature": 0.0,
        "max_tokens": 4096,
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_prompt},
                    {"type": "image_url", "image_url": {"url": data_uri}},
                ],
            },
        ],
    }

    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            payload = {**base_payload, **(extra_body or {})}
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code == 400 and extra_body:
                # Some dynamically routed models reject provider-specific reasoning flags; retry plain payload.
                resp = await client.post(url, headers=headers, json=base_payload)
            resp.raise_for_status()
            body = resp.json()

        choices = body.get("choices") or []
        if not choices:
            raise ValueError("Empty choices array in vision response")
        content = choices[0].get("message", {}).get("content", "")
        if isinstance(content, list):
            content = "".join(
                str(chunk.get("text", ""))
                for chunk in content
                if isinstance(chunk, dict)
            )
        raw_dict = _extract_json_block(str(content))
        parsed_obj = normalizer(raw_dict)
        used_model = str(body.get("model") or model_name)
        latency = round((time.perf_counter() - t0) * 1000.0, 1)
        steps.append(
            PipelineStep(
                layer=layer,
                provider=provider_name,
                model=used_model,
                status="success",
                latency_ms=latency,
            )
        )
        return parsed_obj, provider_name, used_model
    except Exception as exc:
        latency = round((time.perf_counter() - t0) * 1000.0, 1)
        detail = f"{type(exc).__name__}: {str(exc)[:140]}"
        if isinstance(exc, httpx.HTTPStatusError):
            detail = f"HTTP {exc.response.status_code}: {exc.response.text[:140]}"
        steps.append(
            PipelineStep(
                layer=layer,
                provider=provider_name,
                model=model_name,
                status="failed",
                latency_ms=latency,
                detail=detail,
            )
        )
        return None


async def _run_vision_cascade(
    *,
    image_bytes: bytes,
    mime_type: str,
    cache_key: str,
    system_prompt: str,
    user_prompt: str,
    normalizer: Callable[[dict[str, Any]], T],
    serializer: Callable[[T], dict[str, Any]],
    db_path: Optional[str | Path] = None,
) -> tuple[T, str, str, bool, float, list[PipelineStep]]:
    """Execute the shared 5-layer OCR cascade for either BESCOM bills or meter LCDs."""
    if not image_bytes:
        raise ValueError("Uploaded image is empty")

    start_total = time.perf_counter()
    steps: list[PipelineStep] = []

    # Layer 0: SQLite SHA-256 Cache
    t_cache = time.perf_counter()
    cached = database.get_ocr_cache(cache_key, db_path=db_path)
    if cached is not None:
        try:
            parsed_obj = normalizer(cached["raw_json"])
            cache_lat = round((time.perf_counter() - t_cache) * 1000.0, 1)
            steps.append(
                PipelineStep(
                    layer="layer_0_cache",
                    provider="sqlite",
                    model=cached["model"],
                    status="hit",
                    latency_ms=cache_lat,
                    detail=f"key={cache_key[:18]}... (cached from {cached['provider']})",
                )
            )
            total_lat = round((time.perf_counter() - start_total) * 1000.0, 1)
            return (
                parsed_obj,
                "sqlite_cache",
                str(cached["model"]),
                True,
                total_lat,
                steps,
            )
        except Exception as exc:
            logger.warning("Ignoring invalid cached OCR row for %s: %s", cache_key[:18], exc)

    steps.append(
        PipelineStep(
            layer="layer_0_cache",
            provider="sqlite",
            model="sha256",
            status="miss",
            latency_ms=round((time.perf_counter() - t_cache) * 1000.0, 1),
            detail=f"key={cache_key[:18]}...",
        )
    )

    if is_offline_demo_mode():
        steps.append(
            PipelineStep(
                layer="layer_5_offline",
                provider="local",
                model="offline_demo_mode",
                status="blocked_cloud",
                latency_ms=0.0,
                detail="OFFLINE_DEMO_MODE=true; use sample preset endpoints",
            )
        )
        raise OCRProvidersExhaustedError(
            "OFFLINE_DEMO_MODE is enabled and image is not in SQLite cache.",
            steps,
        )

    result: Optional[tuple[T, str, str]] = None

    # Layer 1: Google Gemini Cascade
    if _get_gemini_keys():
        result = await _try_gemini_cascade(
            image_bytes,
            mime_type,
            steps,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            normalizer=normalizer,
        )

    # Layer 2: GroqCloud Vision
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if result is None and _is_configured_key(groq_key):
        result = await _call_openai_compat_vision(
            layer="layer_2_groq",
            provider_name="groq",
            url=GROQ_API_URL,
            api_key=groq_key,
            model_name=GROQ_VISION_MODEL,
            image_bytes=image_bytes,
            mime_type=mime_type,
            timeout_s=20.0,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            normalizer=normalizer,
            steps=steps,
        )

    # Layer 3: NVIDIA NIM Vision
    nvidia_key = os.getenv("NVIDIA_API_KEY", "").strip()
    if result is None and _is_configured_key(nvidia_key):
        result = await _call_openai_compat_vision(
            layer="layer_3_nvidia",
            provider_name="nvidia",
            url=NVIDIA_API_URL,
            api_key=nvidia_key,
            model_name=NVIDIA_VISION_MODEL,
            image_bytes=image_bytes,
            mime_type=mime_type,
            timeout_s=25.0,
            extra_body={"chat_template_kwargs": {"enable_thinking": False}},
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            normalizer=normalizer,
            steps=steps,
        )

    # Layer 4: OpenRouter Free Vision Router
    openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if result is None and _is_configured_key(openrouter_key):
        result = await _call_openai_compat_vision(
            layer="layer_4_openrouter",
            provider_name="openrouter",
            url=OPENROUTER_API_URL,
            api_key=openrouter_key,
            model_name=OPENROUTER_VISION_MODEL,
            image_bytes=image_bytes,
            mime_type=mime_type,
            timeout_s=25.0,
            extra_headers={
                "HTTP-Referer": "https://github.com/3xRV-Hackathon/SpaceOrigin",
                "X-Title": "VidyuGuard BLR",
            },
            extra_body={"reasoning": {"effort": "none"}},
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            normalizer=normalizer,
            steps=steps,
        )

    if result is None:
        raise OCRProvidersExhaustedError(
            "All configured Vision/OCR providers failed. Use manual Checksum Gate edit or sample presets.",
            steps,
        )

    parsed_obj, provider_used, model_used = result
    database.set_ocr_cache(
        sha256=cache_key,
        provider=provider_used,
        model=model_used,
        raw_json=serializer(parsed_obj),
        db_path=db_path,
    )

    total_lat = round((time.perf_counter() - start_total) * 1000.0, 1)
    return parsed_obj, provider_used, model_used, False, total_lat, steps


async def extract_bill_from_image(
    image_bytes: bytes,
    mime_type: str = "image/jpeg",
    simulate_ocr_typo: bool = False,
    db_path: Optional[str | Path] = None,
) -> tuple[dict[str, Any], str, str, bool, float, list[PipelineStep]]:
    """Run the 5-layer OCR cascade for BESCOM bills with SHA-256 SQLite caching."""
    sha256 = hashlib.sha256(image_bytes).hexdigest()
    bill, provider_used, model_used, cache_hit, total_lat, steps = await _run_vision_cascade(
        image_bytes=image_bytes,
        mime_type=mime_type,
        cache_key=sha256,
        system_prompt=BESCOM_OCR_SYSTEM_PROMPT,
        user_prompt=BESCOM_OCR_USER_PROMPT,
        normalizer=normalize_extracted_bill,
        serializer=lambda b: b.model_dump(),
        db_path=db_path,
    )
    if simulate_ocr_typo:
        bill = apply_ocr_typo_simulation(bill)
    return bill.model_dump(), provider_used, model_used, cache_hit, total_lat, steps


async def extract_meter_reading_with_fallback(
    image_bytes: bytes,
    mime_type: str = "image/jpeg",
    db_path: Optional[str | Path] = None,
) -> tuple[dict[str, Any], str, str, bool, int, list[PipelineStep]]:
    """Run the 5-layer OCR cascade for BESCOM meter LCD photos under 'meter:' cache namespace."""
    sha256 = hashlib.sha256(image_bytes).hexdigest()
    meter_data, provider_used, model_used, cache_hit, total_lat, steps = await _run_vision_cascade(
        image_bytes=image_bytes,
        mime_type=mime_type,
        cache_key=f"meter:{sha256}",
        system_prompt=METER_OCR_PROMPT,
        user_prompt=METER_OCR_USER_PROMPT,
        normalizer=normalize_meter_reading,
        serializer=lambda d: d,
        db_path=db_path,
    )
    return meter_data, provider_used, model_used, cache_hit, int(round(total_lat)), steps


async def _ping_gemini(key: str, label: str) -> dict[str, Any]:
    """Quick text health check for a Gemini key across vertexai/ai_studio and active cascade."""
    modes = (True, False) if key.startswith("AQ.") else (False,)
    last_err = "unattempted"
    for vertex_mode in modes:
        mode_name = "vertex_express" if vertex_mode else "ai_studio"
        for model_name in GEMINI_MODEL_CASCADE:
            t0 = time.perf_counter()
            try:
                kwargs: dict[str, Any] = {
                    "api_key": key,
                    "http_options": genai_types.HttpOptions(timeout=12000),
                }
                if vertex_mode:
                    kwargs["vertexai"] = True

                async def _ping() -> str:
                    async with genai.Client(**kwargs).aio as aclient:
                        resp = await aclient.models.generate_content(
                            model=model_name,
                            contents="Reply with OK",
                            config=genai_types.GenerateContentConfig(
                                temperature=0.0,
                                max_output_tokens=8,
                            ),
                        )
                        return resp.text or ""

                await asyncio.wait_for(_ping(), timeout=14.0)
                return {
                    "provider": label,
                    "configured": True,
                    "ok": True,
                    "mode": mode_name,
                    "model": model_name,
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                    "detail": "ok",
                }
            except genai_errors.APIError as exc:
                code = getattr(exc, "code", None)
                last_err = f"{mode_name}/{model_name}: APIError({code})"
                if code in (401, 403):
                    break
            except Exception as exc:
                last_err = f"{mode_name}/{model_name}: {type(exc).__name__}: {str(exc)[:80]}"
    return {
        "provider": label,
        "configured": True,
        "ok": False,
        "model": GEMINI_MODEL_CASCADE[0],
        "latency_ms": 0.0,
        "detail": last_err,
    }


async def _ping_openai_compat(
    *,
    name: str,
    url: str,
    api_key: str,
    model_name: str,
    extra_headers: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    """Quick 8-second health check for Groq, NVIDIA NIM, or OpenRouter."""
    if not _is_configured_key(api_key):
        return {
            "provider": name,
            "configured": False,
            "ok": False,
            "model": model_name,
            "latency_ms": 0.0,
            "detail": "not_configured",
        }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)
    payload = {
        "model": model_name,
        "max_tokens": 8,
        "temperature": 0.0,
        "messages": [{"role": "user", "content": "Reply with OK"}],
    }
    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            body = resp.json()
        return {
            "provider": name,
            "configured": True,
            "ok": True,
            "model": str(body.get("model") or model_name),
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "detail": "ok",
        }
    except httpx.HTTPStatusError as exc:
        return {
            "provider": name,
            "configured": True,
            "ok": False,
            "model": model_name,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "detail": f"HTTP {exc.response.status_code}: {exc.response.text[:90]}",
        }
    except Exception as exc:
        return {
            "provider": name,
            "configured": True,
            "ok": False,
            "model": model_name,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "detail": f"{type(exc).__name__}: {str(exc)[:90]}",
        }


async def test_all_providers_health() -> dict[str, dict[str, Any]]:
    """Verify live connectivity across all configured vision providers in parallel."""
    tasks = []
    gemini_keys = _get_gemini_keys()
    if gemini_keys:
        for idx, key in enumerate(gemini_keys):
            tasks.append(_ping_gemini(key, f"gemini_{idx + 1}"))
    else:
        async def _unconf() -> dict[str, Any]:
            return {
                "provider": "gemini_1",
                "configured": False,
                "ok": False,
                "model": GEMINI_MODEL_CASCADE[0],
                "latency_ms": 0.0,
                "detail": "not_configured",
            }
        tasks.append(_unconf())

    tasks.append(
        _ping_openai_compat(
            name="groq",
            url=GROQ_API_URL,
            api_key=os.getenv("GROQ_API_KEY", "").strip(),
            model_name=GROQ_VISION_MODEL,
        )
    )
    tasks.append(
        _ping_openai_compat(
            name="nvidia",
            url=NVIDIA_API_URL,
            api_key=os.getenv("NVIDIA_API_KEY", "").strip(),
            model_name=NVIDIA_VISION_MODEL,
        )
    )
    tasks.append(
        _ping_openai_compat(
            name="openrouter",
            url=OPENROUTER_API_URL,
            api_key=os.getenv("OPENROUTER_API_KEY", "").strip(),
            model_name=OPENROUTER_VISION_MODEL,
            extra_headers={
                "HTTP-Referer": "https://github.com/3xRV-Hackathon/SpaceOrigin",
                "X-Title": "VidyuGuard BLR",
            },
        )
    )

    results = await asyncio.gather(*tasks)
    return {item["provider"]: item for item in results}
