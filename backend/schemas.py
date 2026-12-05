"""Strict Pydantic v2 request/response contracts locked to Part 5."""

from __future__ import annotations

import math
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, model_validator


def _assert_all_floats_finite(model: BaseModel) -> None:
    """Reject NaN or Inf values across numeric fields on an incoming Pydantic model."""
    for field_name in type(model).model_fields:
        val = getattr(model, field_name)
        if isinstance(val, float) and not math.isfinite(val):
            raise ValueError(f"{field_name} must be a finite number (got {val!r})")


class ExtractedBill(BaseModel):
    """Verbatim fields extracted from a BESCOM LT-1 or non-LT-1 slip (no AI math)."""

    bill_period_start: str = ""
    bill_period_end: str = ""
    cycle_days: int = Field(default=30, ge=1)
    utility_name: str = "BESCOM"
    tariff_category: str = "LT-1"
    sanc_load_kw: float = Field(default=2.0, ge=0.0)
    recorded_md_kw: float = Field(default=1.0, ge=0.0)
    pres_rdg: float = Field(default=0.0, ge=0.0)
    prev_rdg: float = Field(default=0.0, ge=0.0)
    constant: float = Field(default=1.0, gt=0.0)
    billed_units: float = Field(default=0.0, ge=0.0)
    gj_eligible_units: float = Field(default=0.0, ge=0.0)
    fppca_rate: float = Field(default=0.20)
    printed_tax: float = Field(default=0.0, ge=0.0)
    fy25_true_up_ec: float = Field(default=0.0)
    fy25_true_up_tax: float = Field(default=0.0)
    arrears: float = Field(default=0.0)
    iod_credit: float = Field(default=0.0)
    interest_charged: float = Field(default=0.0)
    ex_load_penalty: float = Field(default=0.0)
    md_penalty: float = Field(default=0.0)
    pf_penalty: float = Field(default=0.0)
    solar_rebate: float = Field(default=0.0)
    other_adjustments: list[dict[str, Any]] = Field(default_factory=list)
    printed_fixed_charge: Optional[float] = None
    printed_energy_charge: Optional[float] = None
    printed_fppca_charge: Optional[float] = None
    printed_pg_charge: Optional[float] = None
    printed_gj_subsidy: Optional[float] = None
    printed_fixed_rate: Optional[float] = None
    printed_energy_rate: Optional[float] = None
    printed_pg_rate: Optional[float] = None
    printed_net_payable: float = Field(default=0.0)
    is_estimated_bill: bool = False
    bill_issue_date: Optional[str] = None
    due_date: Optional[str] = None

    @model_validator(mode="after")
    def validate_finite_numbers(self) -> "ExtractedBill":
        """Reject NaN/Inf across all bill fields."""
        _assert_all_floats_finite(self)
        return self


class ChecksumResult(BaseModel):
    """Deterministic pre-audit arithmetic checksum gate result."""

    passed: bool
    computed_units: float
    units_match: bool
    tax_match: bool
    errors: list[str] = Field(default_factory=list)


class PipelineStep(BaseModel):
    """Telemetry entry for one stage of the 5-layer OCR cascade."""

    layer: str
    provider: str
    model: str
    status: str
    latency_ms: float = 0.0
    detail: Optional[str] = None


class ExtractResponse(BaseModel):
    """Response from POST /api/v1/extract and /api/v1/extract-sample/{sample_id}."""

    cache_hit: bool
    provider_used: str
    model_used: str
    latency_ms: float
    pipeline_steps: list[PipelineStep] = Field(default_factory=list)
    extracted: ExtractedBill
    checksum: ChecksumResult
    is_valid_document: bool = True
    detected_document_type: str = "BESCOM_ELECTRICITY_BILL"
    rejection_reason_en: Optional[str] = None
    rejection_reason_kn: Optional[str] = None


class WaterfallItem(BaseModel):
    """Single component row in the bill decomposition waterfall."""

    key: Literal["fixed_charge", "true_up", "actual_usage"]
    amount: float
    pct: float
    color: Literal["crimson", "amber", "teal"]


class LoadRightsizing(BaseModel):
    """Sanctioned load vs recorded MD right-sizing audit output."""

    over_sanctioned: bool
    sanc_kw: float
    recorded_md_kw: float
    excess_kw: float
    annual_savings_min: int
    annual_savings_max: int


class AnomalyCard(BaseModel):
    """Conditional AEE evidence card (unlocked only for real anomalies)."""

    unlocked: bool
    triggers: list[str] = Field(default_factory=list)
    aee_copy_text: Optional[str] = None


class DueDateCompliance(BaseModel):
    """KERC June 1, 2026 15-Clear-Day Due-Date compliance evaluation."""

    status: Literal["COMPLIANT", "SHORT_WINDOW", "ISSUED_AFTER_DUE", "UNKNOWN"]
    bill_issue_date: Optional[str] = None
    printed_due_date: Optional[str] = None
    lawful_min_due_date: Optional[str] = None
    payment_window_days: Optional[int] = None
    issue_delay_days: int = 0
    violation: bool = False
    contestable_interest_inr: float = 0.0
    explanation: str = ""


class BillLineItem(BaseModel):
    """Single explained line item in the BESCOM LT-1 bill ledger."""

    code: str
    label_en: str
    label_kn: str
    formula_shown: str
    expected_amount: float
    printed_amount: Optional[float] = None
    diff_amount: float = 0.0
    status: Literal["OK", "ERROR_BESCOM", "ACTION_USER", "POLICY_INFO"]
    owner: Literal["BESCOM", "USER", "KERC_POLICY", "OK"]
    meaning_en: str
    meaning_kn: str


class ResponsibilityItem(BaseModel):
    """Actionable responsibility bullet for BESCOM, User, or KERC Policy."""

    title_en: str
    title_kn: str
    detail_en: str
    detail_kn: str
    impact_inr: Optional[float] = None
    action_en: str
    action_kn: str


class ResponsibilitySummary(BaseModel):
    """3-way responsibility router separating BESCOM errors, user savings, and KERC policy."""

    primary_owner: Literal["BESCOM_ISSUE", "YOUR_SIDE", "KERC_POLICY_VALID", "MIXED"]
    headline_en: str
    headline_kn: str
    bescom_issues: list[ResponsibilityItem] = Field(default_factory=list)
    user_side_actions: list[ResponsibilityItem] = Field(default_factory=list)
    kerc_policy_notes: list[ResponsibilityItem] = Field(default_factory=list)


class AuditResponse(BaseModel):
    """Response from POST /api/v1/audit."""

    status: Literal["VALID", "FLAGGED", "CHECKSUM_FAILED"]
    reconciled_total: Optional[float] = None
    printed_net_payable: float
    delta_rupees: float
    is_credit_balance: bool
    cliff_breached: bool
    waterfall: list[WaterfallItem] = Field(default_factory=list)
    load_rightsizing: LoadRightsizing
    anomaly_card: AnomalyCard
    due_date_audit: DueDateCompliance = Field(
        default_factory=lambda: DueDateCompliance(
            status="UNKNOWN",
            explanation="Issue or due date not provided; KERC 15-clear-day check skipped.",
        )
    )
    line_items: list[BillLineItem] = Field(default_factory=list)
    responsibility: ResponsibilitySummary = Field(
        default_factory=lambda: ResponsibilitySummary(
            primary_owner="KERC_POLICY_VALID",
            headline_en="Bill verified.",
            headline_kn="ಬಿಲ್ ಪರಿಶೀಲಿಸಲಾಗಿದೆ.",
        )
    )
    audit_mode: str = "KERC_LT1_FULL"
    tariff_fy_used: str = "FY2026-27"
    tariff_source: str = "KERC_REGISTRY"
    accounting_identity_passed: bool = True


class MeterReadResponse(BaseModel):
    """Response from POST /api/v1/meter-read and /api/v1/meter-read-sample/{sample_id}."""

    cache_hit: bool
    provider_used: str
    model_used: str
    latency_ms: int
    meter_reading_kwh: float
    raw_display_text: str
    confidence: Literal["HIGH", "MEDIUM", "LOW"]
    units_used_so_far: Optional[float] = None
    is_valid_meter: bool = True
    detected_subject: str = "ELECTRICITY_METER"
    rejection_reason: Optional[str] = None


class ForecastRequest(BaseModel):
    """Request payload for POST /api/v1/forecast."""

    u_t: float = Field(default=120.0, ge=0.0)
    day_t: int = Field(default=18, ge=0, le=31)
    cycle_days: int = Field(default=30, ge=1, le=45)
    personal_cap: float = Field(default=150.0, ge=0.0)
    sanc_load_kw: float = Field(default=2.0, ge=0.0)
    fppca_rate: float = Field(default=0.38)
    past_mean_tmax: float = Field(default=33.0)
    heatwave_delta_c: float = Field(default=0.0)
    ac_tweak_on: bool = False
    geyser_tweak_on: bool = False
    forecast_mode: Literal["auto", "live_open_meteo", "april_scenario"] = "auto"

    @model_validator(mode="after")
    def validate_day_within_cycle(self) -> "ForecastRequest":
        """Ensure mid-month reading day does not exceed billing cycle length and values are finite."""
        _assert_all_floats_finite(self)
        if self.day_t > self.cycle_days:
            raise ValueError(f"day_t ({self.day_t}) cannot exceed cycle_days ({self.cycle_days})")
        return self


class FittedParams(BaseModel):
    """Fitted 1-parameter Ridge cooling model summary."""

    b0: float
    beta_hat: float
    sigma_rem: float


class DailySeriesPoint(BaseModel):
    """Single day point for Recharts ComposedChart rendering."""

    day: int
    actual: Optional[float] = None
    forecast: Optional[float] = None
    hi: Optional[float] = None
    lo: Optional[float] = None


class ValidationMAE(BaseModel):
    """Leave-One-Out MAE across 3 competing forecasting baselines."""

    naive_last_cycle: float
    linear_run_rate: float
    weather_tmax_ridge: float


class ForecastResponse(BaseModel):
    """Response from POST /api/v1/forecast."""

    fitted_params: FittedParams
    projected_units: float
    uncertainty_band: float
    cap_breach_prob: float
    cliff_breach_prob: float
    safe_daily_budget_cap: float
    safe_daily_budget_cliff: float
    cliff_rupee_jump: float
    daily_series: list[DailySeriesPoint]
    validation_mae: ValidationMAE


class CreepRequest(BaseModel):
    """Request payload for POST /api/v1/creep."""

    reading_1: float = Field(..., ge=0.0)
    reading_2: float = Field(..., ge=0.0)
    hours_elapsed: float = Field(default=1.0, gt=0.0)
    fppca_rate: float = Field(default=0.20)

    @model_validator(mode="after")
    def validate_creep_readings(self) -> "CreepRequest":
        """Ensure meter reading did not decrease and all inputs are finite."""
        _assert_all_floats_finite(self)
        if self.reading_2 < self.reading_1:
            raise ValueError("Second meter reading cannot be lower than the first reading.")
        return self


class CreepResponse(BaseModel):
    """Response from POST /api/v1/creep."""

    hourly_kwh: float
    monthly_phantom_units: float
    monthly_cost_inr: float
    severity: Literal["NORMAL", "ELEVATED", "SEVERE"]


class HealthResponse(BaseModel):
    """Response from GET /api/v1/health."""

    status: str
    db_ready: bool
    providers_configured: dict[str, bool]
    weather_cached: bool
    offline_demo_mode: bool


class WeatherResponse(BaseModel):
    """Response from GET /api/v1/weather/bengaluru."""

    fetched_date: str
    source: str
    daily_tmax_16d: list[float]
