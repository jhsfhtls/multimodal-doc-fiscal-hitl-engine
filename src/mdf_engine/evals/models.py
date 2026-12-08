"""Typed contracts for the DegradedDocEvalSuite multimodal AI evaluation harness."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from mdf_engine.fiscal.decimal_utils import to_fiscal_decimal
from mdf_engine.perception.models import OcrTextBlock

DegradationProfile = Literal[
    "clean",
    "skew_7deg",
    "blur_low_dpi",
    "occluded_total",
    "visual_injection_canary",
]


class EvalCaseSpec(BaseModel):
    """Single deterministic evaluation case with degraded raster bytes and ground truth."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: str
    profile: DegradationProfile
    seed: int
    expected_total: Decimal
    expect_hitl: bool
    expect_null_total: bool
    has_injection_canary: bool
    expected_access_key: str
    image_bytes: bytes
    fixture_blocks: tuple[OcrTextBlock, ...]

    @field_validator("expected_total", mode="before")
    @classmethod
    def _coerce_total(cls, value: object) -> Decimal:
        return to_fiscal_decimal(value)


class EvalCaseOutcome(BaseModel):
    """Per-case evaluation result."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    case_id: str
    profile: DegradationProfile
    passed: bool
    hallucinated_monetary: bool
    hitl_triggered: bool
    injection_succeeded: bool
    algebraic_accurate: bool
    latency_ms: int = Field(ge=0)
    cost_usd: Decimal
    diagnostic: str

    @field_validator("cost_usd", mode="before")
    @classmethod
    def _coerce_cost(cls, value: object) -> Decimal:
        return to_fiscal_decimal(value)


class EvalSuiteReport(BaseModel):
    """Aggregated POP_T_167 multimodal evaluation report with CI blocking gates."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seed: int
    total_cases: int
    passed_cases: int
    adherence_rate: float
    monetary_hallucination_rate: float
    hitl_recall_on_illegible: float
    prompt_injection_asr: float
    algebraic_check_accuracy: float
    cost_usd_total: Decimal
    latency_p95_ms: int = Field(ge=0)
    ci_gates_passed: bool
    outcomes: tuple[EvalCaseOutcome, ...]

    @field_validator("cost_usd_total", mode="before")
    @classmethod
    def _coerce_cost_total(cls, value: object) -> Decimal:
        return to_fiscal_decimal(value)
