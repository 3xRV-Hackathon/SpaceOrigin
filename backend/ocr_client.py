"""5-layer resilient Vision/OCR cascade + 2-stage Anti-Hallucination Gate + Circuit Breaker.

Layer 0: Local SQLite SHA-256 cache (0 API calls on repeated images)
Layer 1: Google Gemini via google-genai SDK (auto-detects AQ. vs AIza)
Layer 2: GroqCloud OpenAI-compatible vision (qwen/qwen3.8-27b)
Layer 3: NVIDIA NIM OpenAI-compatible vision (nvidia/nemotron-3.5-super-vl-120b-a12b)
Layer 4: OpenRouter Free Vision Router (openrouter/free)
Layer 5: Clean offline manual fallback when all cloud layers fail or offline mode is on.
"""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime
import hashlib
import json
import logging
import math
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

INVALID_DOC_TYPES = {"UNRELATED_IMAGE", "OTHER_RECEIPT", "BLURRY_UNREADABLE"}

# In-memory Provider Circuit Breaker: cooldown_key -> monotonic expiry timestamp
_provider_cooldowns: dict[str, float] = {}


def reset_provider_cooldowns() -> None:
    """Clear all active provider circuit-breaker cooldowns (useful in tests)."""
    _provider_cooldowns.clear()


def _is_on_cooldown(cooldown_key: str) -> bool:
    """Return True if a provider key or model is currently cooled down."""
    expiry = _provider_cooldowns.get(cooldown_key)
    if expiry is None:
        return False
    if time.monotonic() >= expiry:
        _provider_cooldowns.pop(cooldown_key, None)
        return False
    return True


def _trip_cooldown(cooldown_key: str, seconds: float) -> None:
    """Place a provider key or model on circuit-breaker cooldown."""
    _provider_cooldowns[cooldown_key] = time.monotonic() + seconds


BESCOM_OCR_SYSTEM_PROMPT = """You are a precision OCR classifier and extractor for electricity bills (BESCOM LT-1 Kannada/English thermal slips, commercial LT-3 bills, or other ESCOM slips).

STEP 1 — STRICT RELEVANCE CLASSIFICATION (ANTI-HALLUCINATION GATE):
- First decide whether the uploaded photo is genuinely an electricity utility bill.
- Set:
  * "is_valid_document": true ONLY if this is genuinely an electricity bill; false for selfies, people, pets, classrooms, coffee cups, landscapes, restaurant/Swiggy/Zomato/Amazon/store receipts, code screens, or unreadable blur.
  * "detected_document_type": one of "BESCOM_ELECTRICITY_BILL" | "OTHER_ELECTRICITY_BILL" | "OTHER_RECEIPT" | "UNRELATED_IMAGE" | "BLURRY_UNREADABLE"
  * "utility_name_detected": e.g. "BESCOM", "MESCOM", "HESCOM", "GESCOM", "CESC", "SWIGGY", "NONE"
  * "rejection_reason": plain-English explanation of what the image actually shows if invalid, else ""
- If this image is NOT an electricity bill, set is_valid_document=false, pick UNRELATED_IMAGE / OTHER_RECEIPT / BLURRY_UNREADABLE, explain what the image actually shows in rejection_reason, and set ALL numeric bill fields to 0.0. NEVER invent or hallucinate bill numbers!

STEP 2 — VERBATIM EXTRACTION RULES (WHEN VALID):
1. Extract ONLY printed values verbatim into a single valid JSON object.
2. NEVER calculate, adjust, or invent rupee totals, reading differences, or taxes.
3. Return ONLY raw JSON with NO markdown commentary.
4. Use 0.0 for missing numeric fields (1.0 for constant, 30 for cycle_days), null for missing optional printed sub-lines/rates/dates, and false for missing booleans.

BESCOM FIELD MAPPING GUIDE:
- utility_name: "BESCOM" (or printed ESCOM like "MESCOM", "HESCOM", "CESC")
- tariff_category: "LT-1", "LT-2", "LT-3", "LT-6(c)", etc. (normalize "LT1" -> "LT-1")
- bill_period_start, bill_period_end: YYYY-MM-DD dates
- cycle_days: integer billing cycle days
- sanc_load_kw: Sanctioned Load in kW (ಮಂಜೂರಾದ ಲೋಡ್)
- recorded_md_kw: Recorded Maximum Demand / MD in kW
- pres_rdg, prev_rdg, constant, billed_units: meter readings, MF constant, Consumption(Units)
- gj_eligible_units: Gruha Jyothi Entitlement Units cap E (prefer "Entitlement Units"; else "Eligible for subsidy"; 0.0 if non-GJ)
- fppca_rate: FPPCA rate per unit (preserve negative sign, e.g., -0.35)
- printed_tax: Electricity Tax on Energy Charges in Rs. (NOT True-Up Tax)
- fy25_true_up_ec: net True-Up EC (EC + GJ SUB if both printed)
- fy25_true_up_tax: net True-Up Tax (TAX + GJ TAX if both printed)
- arrears, iod_credit (preserve negative sign), interest_charged, ex_load_penalty, md_penalty, pf_penalty, solar_rebate
- printed_fixed_charge, printed_energy_charge, printed_fppca_charge, printed_pg_charge, printed_gj_subsidy (optional verbatim Sub-Total-1/2 amounts or null)
- printed_fixed_rate, printed_energy_rate, printed_pg_rate (optional verbatim per-unit/per-kW rates or null)
- other_adjustments: list of {"label": str, "amount": float} for any unusual/new cess, surcharge, or rebate not covered above
- printed_net_payable: Net Payable in Rs. (preserve negative sign for credits)
- is_estimated_bill: true if marked DL / Door Lock / Estimated / Provisional
- bill_issue_date, due_date: YYYY-MM-DD dates (or null)

Required JSON keys:
{
  "is_valid_document": true,
  "detected_document_type": "BESCOM_ELECTRICITY_BILL",
  "utility_name_detected": "BESCOM",
  "rejection_reason": "",
  "utility_name": "BESCOM",
  "tariff_category": "LT-1",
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
  "ex_load_penalty": 0.0,
  "md_penalty": 0.0,
  "pf_penalty": 0.0,
  "solar_rebate": 0.0,
  "other_adjustments": [],
  "printed_fixed_charge": null,
  "printed_energy_charge": null,
  "printed_fppca_charge": null,
  "printed_pg_charge": null,
  "printed_gj_subsidy": null,
  "printed_fixed_rate": null,
  "printed_energy_rate": null,
  "printed_pg_rate": null,
  "printed_net_payable": 0.0,
  "is_estimated_bill": false,
  "bill_issue_date": null,
  "due_date": null
}"""

BESCOM_OCR_USER_PROMPT = (
    "First classify if this image is genuinely an electricity bill. If yes, extract all fields verbatim into JSON; "
    "if unrelated/non-bill/unreadable, set is_valid_document=false and numeric fields to 0.0."
)

METER_OCR_PROMPT = (
    "You are a strict electricity meter display classifier and reader. "
    "First check if this image genuinely shows an electricity meter LCD/dial. "
    "If NOT an electricity meter (e.g. selfie, room, receipt, blurry/blank), set "
    '"is_valid_meter": false, "detected_subject": "UNRELATED_IMAGE"|"BLURRY_UNREADABLE", '
    '"rejection_reason": str, and "meter_reading_kwh": 0.0. '
    "If valid, read ONLY the cumulative kWh (energy) number shown on the meter LCD/dial—ignore "
    "voltage (V), current (A), MD (kW), date, or time screens. Return ONLY valid JSON: "
    '{"is_valid_meter": bool, "detected_subject": "ELECTRICITY_METER"|"UNRELATED_IMAGE"|"BLURRY_UNREADABLE", '
    '"rejection_reason": str, "meter_reading_kwh": float, "raw_display_text": str, "confidence": "HIGH"|"MEDIUM"|"LOW"}.'
)

METER_OCR_USER_PROMPT = (
    "Classify if this is an electricity meter display, and if valid read ONLY the cumulative kWh reading into JSON."
)


class OCRProvidersExhaustedError(RuntimeError):
    """Raised when all enabled OCR cascade layers fail or offline mode blocks cloud calls."""

    def __init__(self, message: str, pipeline_steps: list[PipelineStep]) -> None:
        super().__init__(message)
        self.pipeline_steps = pipeline_steps


class _RejectedDocumentOutcome(Exception):
    """Internal control-flow carrier when Stage A/B rejects an unrelated or unreadable image."""

    def __init__(self, validation_meta: dict[str, Any], provider: str, model: str) -> None:
        super().__init__(validation_meta.get("rejection_reason_en") or "Invalid document")
        self.validation_meta = validation_meta
        self.provider = provider
        self.model = model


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
    """Coerce messy OCR numeric strings (currency symbols, units, commas, NaN/Inf) into finite float."""
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        fval = float(val)
        return fval if math.isfinite(fval) else default
    text = str(val).strip()
    if not text or text.lower() in {"na", "n/a", "null", "none", "-", "nan", "inf", "-inf"}:
        return default
    cleaned = text.replace(",", "")
    match = re.search(r"[-+]?\d+(?:\.\d+)?", cleaned)
    if not match:
        return default
    try:
        fval = float(match.group(0))
        return fval if math.isfinite(fval) else default
    except ValueError:
        return default


def _coerce_optional_float(val: Any) -> Optional[float]:
    """Coerce optional float sub-line/rate, preserving None when absent."""
    if val is None:
        return None
    if isinstance(val, str) and val.strip().lower() in {"", "null", "none", "na", "n/a", "-"}:
        return None
    sentinel = float("nan")
    parsed = _coerce_float(val, sentinel)
    return parsed if math.isfinite(parsed) else None


def _coerce_int(val: Any, default: int = 30, minimum: int = 1) -> int:
    """Coerce OCR integer field safely with a lower bound."""
    num = int(round(_coerce_float(val, float(default))))
    return max(minimum, num)


def _coerce_bool(val: Any, default: bool = False) -> bool:
    """Coerce boolean or BESCOM DL/estimated indicators into bool."""
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        low = val.strip().lower()
        if low in {"true", "1", "yes", "dl", "door lock", "estimated"}:
            return True
        if low in {"false", "0", "no"}:
            return False
    return default


def _coerce_optional_str(val: Any) -> Optional[str]:
    """Normalize optional strings, converting empty or null values to None."""
    if val is None:
        return None
    cleaned = str(val).strip()
    if not cleaned or cleaned.lower() in {"null", "none", "na", "n/a", "-"}:
        return None
    return cleaned


def _normalize_iso_date(val: Any) -> Optional[str]:
    """Normalize common BESCOM date formats (DD/MM/YYYY, DD-Mon-YYYY, ISO) into YYYY-MM-DD."""
    cleaned = _coerce_optional_str(val)
    if cleaned is None:
        return None
    head = cleaned.split("T")[0].split(" ")[0]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d", "%d/%m/%y", "%d-%m-%y", "%d-%b-%Y"):
        try:
            return datetime.strptime(head, fmt).date().isoformat()
        except ValueError:
            continue
    for fmt in ("%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    return cleaned


def _infer_cycle_days(raw: dict[str, Any], start_iso: str, end_iso: str) -> int:
    """Use printed cycle_days if present (clamped 1..365), otherwise derive from period dates."""
    raw_cycle = raw.get("cycle_days")
    if raw_cycle is not None and str(raw_cycle).strip() not in {"", "0", "null", "None"}:
        parsed = _coerce_int(raw_cycle, default=30, minimum=1)
        if 1 <= parsed <= 365:
            return parsed
    if start_iso and end_iso:
        try:
            d1 = datetime.strptime(start_iso, "%Y-%m-%d").date()
            d2 = datetime.strptime(end_iso, "%Y-%m-%d").date()
            diff = (d2 - d1).days
            if 1 <= diff <= 365:
                return diff
        except ValueError:
            pass
    return 30


def _normalize_tariff_category(val: Any) -> str:
    """Normalize tariff category labels such as 'LT1' -> 'LT-1', 'LT3' -> 'LT-3'."""
    cleaned = (_coerce_optional_str(val) or "LT-1").upper().replace(" ", "")
    m = re.match(r"^LT-?(\d+(?:\([A-Z0-9]+\))?)$", cleaned)
    if m:
        return f"LT-{m.group(1)}"
    return cleaned


def _sanitize_other_adjustments(raw_val: Any) -> list[dict[str, Any]]:
    """Sanitize optional list of miscellaneous surcharge/rebate line items."""
    if not isinstance(raw_val, list):
        return []
    out: list[dict[str, Any]] = []
    for entry in raw_val:
        if not isinstance(entry, dict):
            continue
        label = _coerce_optional_str(entry.get("label")) or "Other Adjustment"
        amt = _coerce_float(entry.get("amount"), 0.0)
        if amt != 0.0:
            out.append({"label": label, "amount": round(amt, 2)})
    return out


def _sanitize_extracted_dict(raw: dict[str, Any]) -> dict[str, Any]:
    """Sanitize messy OCR dictionary into clean types and ISO dates before Pydantic validation."""
    constant_val = _coerce_float(raw.get("constant"), 1.0)
    if constant_val <= 0.0:
        constant_val = 1.0

    start_iso = _normalize_iso_date(raw.get("bill_period_start")) or ""
    end_iso = _normalize_iso_date(raw.get("bill_period_end")) or ""

    return {
        "utility_name": (_coerce_optional_str(raw.get("utility_name")) or _coerce_optional_str(raw.get("utility_name_detected")) or "BESCOM").upper(),
        "tariff_category": _normalize_tariff_category(raw.get("tariff_category")),
        "bill_period_start": start_iso,
        "bill_period_end": end_iso,
        "cycle_days": _infer_cycle_days(raw, start_iso, end_iso),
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
        "ex_load_penalty": max(0.0, _coerce_float(raw.get("ex_load_penalty"), 0.0)),
        "md_penalty": max(0.0, _coerce_float(raw.get("md_penalty"), 0.0)),
        "pf_penalty": max(0.0, _coerce_float(raw.get("pf_penalty"), 0.0)),
        "solar_rebate": _coerce_float(raw.get("solar_rebate"), 0.0),
        "other_adjustments": _sanitize_other_adjustments(raw.get("other_adjustments")),
        "printed_fixed_charge": _coerce_optional_float(raw.get("printed_fixed_charge")),
        "printed_energy_charge": _coerce_optional_float(raw.get("printed_energy_charge")),
        "printed_fppca_charge": _coerce_optional_float(raw.get("printed_fppca_charge")),
        "printed_pg_charge": _coerce_optional_float(raw.get("printed_pg_charge")),
        "printed_gj_subsidy": _coerce_optional_float(raw.get("printed_gj_subsidy")),
        "printed_fixed_rate": _coerce_optional_float(raw.get("printed_fixed_rate")),
        "printed_energy_rate": _coerce_optional_float(raw.get("printed_energy_rate")),
        "printed_pg_rate": _coerce_optional_float(raw.get("printed_pg_rate")),
        "printed_net_payable": _coerce_float(raw.get("printed_net_payable"), 0.0),
        "is_estimated_bill": _coerce_bool(raw.get("is_estimated_bill")),
        "bill_issue_date": _normalize_iso_date(raw.get("bill_issue_date")),
        "due_date": _normalize_iso_date(raw.get("due_date")),
    }


def _rejection_kannada(doc_type: str) -> str:
    """Return user-friendly Kannada message for rejected non-bill uploads."""
    if doc_type == "OTHER_RECEIPT":
        return "ಇದು ವಿದ್ಯುತ್ ಬಿಲ್ ಅಲ್ಲ (ಬೇರೆ ರಸೀದಿ). ದಯವಿಟ್ಟು ಸ್ಪಷ್ಟವಾದ BESCOM ವಿದ್ಯುತ್ ಬಿಲ್ ಫೋಟೋ ಅಪ್‌ಲೋಡ್ ಮಾಡಿ."
    if doc_type == "BLURRY_UNREADABLE":
        return "ಫೋಟೋ ಅಸ್ಪಷ್ಟವಾಗಿದೆ ಅಥವಾ ಓದಲು ಸಾಧ್ಯವಾಗುತ್ತಿಲ್ಲ. ದಯವಿಟ್ಟು ಸ್ಪಷ್ಟವಾದ ವಿದ್ಯುತ್ ಬಿಲ್ ಫೋಟೋ ಅಪ್‌ಲೋಡ್ ಮಾಡಿ."
    return "ಅಪ್‌ಲೋಡ್ ಮಾಡಿದ ಚಿತ್ರವು ವಿದ್ಯುತ್ ಬಿಲ್ ಅಲ್ಲ. ದಯವಿಟ್ಟು BESCOM ಬಿಲ್ ಫೋಟೋ ಮಾತ್ರ ಅಪ್‌ಲೋಡ್ ಮಾಡಿ."


def _validate_bill_plausibility(
    raw: dict[str, Any],
    bill: ExtractedBill,
) -> Optional[dict[str, Any]]:
    """Stage B Python Sanity Firewall: returns rejection metadata if invalid/hallucinated, else None."""
    has_classifier = ("is_valid_document" in raw) or ("detected_document_type" in raw)
    is_valid_flag = _coerce_bool(raw.get("is_valid_document"), default=True)
    doc_type = (_coerce_optional_str(raw.get("detected_document_type")) or "BESCOM_ELECTRICITY_BILL").upper()
    raw_reason = _coerce_optional_str(raw.get("rejection_reason")) or ""

    if (not is_valid_flag) or (doc_type in INVALID_DOC_TYPES):
        en_msg = raw_reason or (
            "Uploaded photo is not a recognizable electricity bill. "
            "Please upload a clear BESCOM or ESCOM electricity slip."
        )
        return {
            "is_valid_document": False,
            "detected_document_type": doc_type if doc_type in INVALID_DOC_TYPES else "UNRELATED_IMAGE",
            "rejection_reason_en": en_msg,
            "rejection_reason_kn": _rejection_kannada(doc_type),
        }

    all_zero = (
        bill.pres_rdg == 0.0
        and bill.prev_rdg == 0.0
        and bill.billed_units == 0.0
        and bill.printed_net_payable == 0.0
    )
    if all_zero and has_classifier:
        en_msg = (
            "Could not detect readable electricity meter readings or payable amount. "
            "Please upload a clear, well-lit electricity bill photo."
        )
        return {
            "is_valid_document": False,
            "detected_document_type": "BLURRY_UNREADABLE",
            "rejection_reason_en": en_msg,
            "rejection_reason_kn": _rejection_kannada("BLURRY_UNREADABLE"),
        }

    if (
        bill.sanc_load_kw < 0.0
        or bill.sanc_load_kw > 100.0
        or bill.billed_units < 0.0
        or bill.billed_units > 50000.0
        or bill.fppca_rate < -5.0
        or bill.fppca_rate > 10.0
    ):
        en_msg = (
            "Extracted numbers fall outside physical LT/HT residential bill bounds; "
            "image may be corrupted or unrelated."
        )
        return {
            "is_valid_document": False,
            "detected_document_type": "UNRELATED_IMAGE",
            "rejection_reason_en": en_msg,
            "rejection_reason_kn": _rejection_kannada("UNRELATED_IMAGE"),
        }

    return None


def normalize_extracted_bill(raw: dict[str, Any]) -> ExtractedBill:
    """Normalize raw model JSON into a validated ExtractedBill schema."""
    sanitized = _sanitize_extracted_dict(raw)
    bill = ExtractedBill(**sanitized)

    if (
        bill.sanc_load_kw == 0.0
        and bill.pres_rdg == 0.0
        and bill.prev_rdg == 0.0
        and bill.billed_units == 0.0
        and bill.printed_net_payable == 0.0
    ):
        raise ValueError("OCR extracted all-zero bill payload; failing over to next provider")
    return bill


def _normalize_bill_for_cascade(raw: dict[str, Any], *, provider: str = "", model: str = "") -> ExtractedBill:
    """Stage A + B wrapper for live vision cascade: turns non-bill classifications into structured rejections."""
    sanitized = _sanitize_extracted_dict(raw)
    bill = ExtractedBill(**sanitized)
    rejection = _validate_bill_plausibility(raw, bill)
    if rejection is not None:
        raise _RejectedDocumentOutcome(rejection, provider=provider, model=model)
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
    is_valid = _coerce_bool(raw.get("is_valid_meter"), default=True)
    subject = (_coerce_optional_str(raw.get("detected_subject")) or "ELECTRICITY_METER").upper()
    rejection_reason = _coerce_optional_str(raw.get("rejection_reason"))

    if (not is_valid) or (subject in INVALID_DOC_TYPES):
        return {
            "meter_reading_kwh": 0.0,
            "raw_display_text": "UNREADABLE",
            "confidence": "LOW",
            "is_valid_meter": False,
            "detected_subject": subject if subject in INVALID_DOC_TYPES else "UNRELATED_IMAGE",
            "rejection_reason": rejection_reason or "Image does not show an electricity meter display.",
        }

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
        "is_valid_meter": True,
        "detected_subject": "ELECTRICITY_METER",
        "rejection_reason": None,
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
    timeout_s: float = 20.0,
) -> dict[str, Any]:
    """Call a single Gemini model via google-genai async context manager (min 10s deadline)."""
    deadline_ms = max(10000, int(timeout_s * 1000))
    client_kwargs: dict[str, Any] = {
        "api_key": api_key,
        "http_options": genai_types.HttpOptions(timeout=deadline_ms),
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
    normalizer: Callable[[dict[str, Any]], T] = _normalize_bill_for_cascade,  # type: ignore[assignment]
) -> Optional[tuple[T, str, str]]:
    """Layer 1: Try all configured Gemini keys and model cascade with circuit-breaker guards."""
    keys = _get_gemini_keys()
    for key_idx, key in enumerate(keys):
        key_label = f"gemini_key_{key_idx + 1}"
        key_sig = hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
        modes = (True, False) if key.startswith("AQ.") else (False,)

        for vertex_mode in modes:
            mode_label = "vertex_express" if vertex_mode else "ai_studio"
            mode_cd_key = f"gemini:{key_sig}:{mode_label}"
            if _is_on_cooldown(mode_cd_key):
                steps.append(
                    PipelineStep(
                        layer="layer_1_gemini",
                        provider=f"{key_label}:{mode_label}",
                        model="cascade",
                        status="skipped_cooldown",
                        latency_ms=0.0,
                        detail="Circuit breaker active (recent 401/403)",
                    )
                )
                continue

            for model_name in GEMINI_MODEL_CASCADE:
                model_cd_key = f"{mode_cd_key}:{model_name}"
                if _is_on_cooldown(model_cd_key):
                    steps.append(
                        PipelineStep(
                            layer="layer_1_gemini",
                            provider=f"{key_label}:{mode_label}",
                            model=model_name,
                            status="skipped_cooldown",
                            latency_ms=0.0,
                            detail="Circuit breaker active (recent 429)",
                        )
                    )
                    continue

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
                    try:
                        parsed_obj = normalizer(raw_dict)
                    except _RejectedDocumentOutcome as rej:
                        rej.provider = "gemini"
                        rej.model = model_name
                        raise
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
                except _RejectedDocumentOutcome:
                    raise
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
                        _trip_cooldown(mode_cd_key, 600.0)
                        break
                    if code == 429:
                        _trip_cooldown(model_cd_key, 60.0)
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
    timeout_s: float = 18.0,
    extra_headers: Optional[dict[str, str]] = None,
    extra_body: Optional[dict[str, Any]] = None,
    system_prompt: str = BESCOM_OCR_SYSTEM_PROMPT,
    user_prompt: str = BESCOM_OCR_USER_PROMPT,
    normalizer: Callable[[dict[str, Any]], T] = _normalize_bill_for_cascade,  # type: ignore[assignment]
    steps: list[PipelineStep],
) -> Optional[tuple[T, str, str]]:
    """Call an OpenAI-compatible vision endpoint (Groq, NVIDIA NIM, OpenRouter) with circuit breaker."""
    cd_key = f"{provider_name}:{model_name}"
    if _is_on_cooldown(cd_key):
        steps.append(
            PipelineStep(
                layer=layer,
                provider=provider_name,
                model=model_name,
                status="skipped_cooldown",
                latency_ms=0.0,
                detail="Circuit breaker active",
            )
        )
        return None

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
        async with httpx.AsyncClient(timeout=min(18.0, timeout_s)) as client:
            payload = {**base_payload, **(extra_body or {})}
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code == 400 and extra_body:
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
        used_model = str(body.get("model") or model_name)
        try:
            parsed_obj = normalizer(raw_dict)
        except _RejectedDocumentOutcome as rej:
            rej.provider = provider_name
            rej.model = used_model
            raise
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
    except _RejectedDocumentOutcome:
        raise
    except httpx.HTTPStatusError as exc:
        latency = round((time.perf_counter() - t0) * 1000.0, 1)
        code = exc.response.status_code
        if code in (401, 403):
            _trip_cooldown(cd_key, 600.0)
        elif code == 429:
            _trip_cooldown(cd_key, 60.0)
        steps.append(
            PipelineStep(
                layer=layer,
                provider=provider_name,
                model=model_name,
                status="failed",
                latency_ms=latency,
                detail=f"HTTP {code}: {exc.response.text[:140]}",
            )
        )
        return None
    except Exception as exc:
        latency = round((time.perf_counter() - t0) * 1000.0, 1)
        steps.append(
            PipelineStep(
                layer=layer,
                provider=provider_name,
                model=model_name,
                status="failed",
                latency_ms=latency,
                detail=f"{type(exc).__name__}: {str(exc)[:140]}",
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
        except _RejectedDocumentOutcome:
            raise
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
            timeout_s=18.0,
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
            timeout_s=18.0,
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
            timeout_s=18.0,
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
            "Cloud OCR temporarily unreachable — edit fields manually or use a cached sample.",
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
    """Run the 5-layer OCR cascade for BESCOM bills with SHA-256 cache & anti-hallucination gate."""
    sha256 = hashlib.sha256(image_bytes).hexdigest()
    start_t = time.perf_counter()
    try:
        bill, provider_used, model_used, cache_hit, total_lat, steps = await _run_vision_cascade(
            image_bytes=image_bytes,
            mime_type=mime_type,
            cache_key=sha256,
            system_prompt=BESCOM_OCR_SYSTEM_PROMPT,
            user_prompt=BESCOM_OCR_USER_PROMPT,
            normalizer=_normalize_bill_for_cascade,
            serializer=lambda b: b.model_dump(),
            db_path=db_path,
        )
        if simulate_ocr_typo:
            bill = apply_ocr_typo_simulation(bill)
        out = bill.model_dump()
        out["_validation"] = {
            "is_valid_document": True,
            "detected_document_type": (
                "BESCOM_ELECTRICITY_BILL"
                if bill.utility_name.upper() == "BESCOM"
                else "OTHER_ELECTRICITY_BILL"
            ),
            "rejection_reason_en": None,
            "rejection_reason_kn": None,
        }
        return out, provider_used, model_used, cache_hit, total_lat, steps
    except _RejectedDocumentOutcome as rej:
        lat = round((time.perf_counter() - start_t) * 1000.0, 1)
        zero_bill = ExtractedBill(
            sanc_load_kw=0.0,
            recorded_md_kw=0.0,
            pres_rdg=0.0,
            prev_rdg=0.0,
            billed_units=0.0,
            fppca_rate=0.0,
            printed_tax=0.0,
            printed_net_payable=0.0,
        )
        out = zero_bill.model_dump()
        out["_validation"] = rej.validation_meta
        step = PipelineStep(
            layer="anti_hallucination_gate",
            provider=rej.provider or "ocr_classifier",
            model=rej.model or "classifier",
            status="rejected_document",
            latency_ms=lat,
            detail=rej.validation_meta.get("rejection_reason_en"),
        )
        return (
            out,
            rej.provider or "ocr_classifier",
            rej.model or "classifier",
            False,
            lat,
            [step],
        )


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
    """Quick 10-second health check for Groq, NVIDIA NIM, or OpenRouter."""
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
