"""Typed contracts for Stage 1 visual perception and OCR telemetry."""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from mdf_engine.shield.magic_bytes import AllowedMime

LegibilityFlag = Literal["CLEAR", "BLURRED", "OCCLUDED", "SKEWED", "ILLEGIBLE"]
RoutingTier = Literal["T1", "T2"]

_USD_SCALE = Decimal("0.0001")


def _validate_decimal_usd(value: object) -> Decimal:
    """Reject binary float values and quantize USD cost to DECIMAL(18,4)."""
    if isinstance(value, (float, bool)):
        raise ValueError("Binary float/bool is prohibited for monetary cost_usd; use Decimal.")
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if not dec.is_finite() or dec < Decimal("0"):
        raise ValueError("cost_usd must be a finite non-negative Decimal.")
    return dec.quantize(_USD_SCALE, rounding=ROUND_HALF_EVEN)


class BoundingBox(BaseModel):
    """Normalized page coordinates [0.0, 1.0]."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    x0: float = Field(ge=0.0, le=1.0)
    y0: float = Field(ge=0.0, le=1.0)
    x1: float = Field(ge=0.0, le=1.0)
    y1: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _validate_bounds(self) -> BoundingBox:
        if self.x0 > self.x1 or self.y0 > self.y1:
            raise ValueError("BoundingBox requires x0 <= x1 and y0 <= y1.")
        return self


class OcrTextBlock(BaseModel):
    """Single extracted text region with bounding box, confidence, and legibility."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    block_id: str
    page: int = Field(ge=1)
    bbox: BoundingBox
    raw_text: str
    confidence: float = Field(ge=0.0, le=1.0)
    legibility_flag: LegibilityFlag = "CLEAR"
    model_id: str
    latency_ms: int = Field(ge=0)


class PerceptionTelemetry(BaseModel):
    """Structured cost, latency, and routing telemetry for Stage 1 execution."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    document_sha256: str
    adapter_name: str
    model_id: str
    tier: RoutingTier
    prompt_version: str
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost_usd: Decimal
    latency_ms: int = Field(ge=0)
    page_count: int = Field(ge=1)
    degraded_regions_count: int = Field(ge=0)

    @field_validator("cost_usd", mode="before")
    @classmethod
    def _coerce_cost_usd(cls, value: object) -> Decimal:
        return _validate_decimal_usd(value)


class PerceptionResult(BaseModel):
    """Stage 1 output consumed by Stage 2 fiscal extraction."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    document_sha256: str
    detected_mime: AllowedMime
    blocks: tuple[OcrTextBlock, ...]
    telemetry: PerceptionTelemetry
