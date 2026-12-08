"""POP_T_158 routed Vision/OCR adapter with T1 fast-path and T2 escalation."""

from __future__ import annotations

from decimal import Decimal
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

from mdf_engine.perception.adapter import ensure_sanitized_asset
from mdf_engine.perception.models import (
    OcrTextBlock,
    PerceptionResult,
    PerceptionTelemetry,
    RoutingTier,
    _validate_decimal_usd,
)
from mdf_engine.perception.telemetry import TelemetryLogger
from mdf_engine.shield.sanitizer import SanitizedAsset


class VisionRouteConfig(BaseModel):
    """POP_T_158 model routing policy for Stage 1 perception."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    t1_model_id: str = "gemini-4-hydrogen-low"
    t2_model_id: str = "gemini-4-neon-low"
    prompt_version: str = "vision-ocr-v1"
    escalation_confidence_threshold: float = Field(default=0.90, ge=0.0, le=1.0)


class VisionBackendResponse(BaseModel):
    """Response returned by an injected VisionBackendClient."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    blocks: tuple[OcrTextBlock, ...]
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost_usd: Decimal
    latency_ms: int = Field(ge=0)
    page_count: int = Field(default=1, ge=1)

    @field_validator("cost_usd", mode="before")
    @classmethod
    def _coerce_cost_usd(cls, value: object) -> Decimal:
        return _validate_decimal_usd(value)


class VisionBackendClient(Protocol):
    """Injectable transport protocol decoupling VisionRouterAdapter from SDK/HTTP clients."""

    def run_vision(
        self,
        asset: SanitizedAsset,
        model_id: str,
        prompt_version: str,
    ) -> VisionBackendResponse:
        """Execute visual OCR inference for a sanitized asset and model_id."""


class VisionRouterAdapter:
    """Stage 1 adapter routing T1 -> T2 on degraded or low-confidence regions."""

    def __init__(
        self,
        client: VisionBackendClient,
        config: VisionRouteConfig | None = None,
        telemetry_logger: TelemetryLogger | None = None,
        force_tier: RoutingTier | None = None,
    ) -> None:
        self._client = client
        self._config = config or VisionRouteConfig()
        self._telemetry_logger = telemetry_logger
        self._force_tier = force_tier

    @property
    def adapter_name(self) -> str:
        """Canonical adapter name."""
        return "vision_router_adapter"

    def extract(self, asset: SanitizedAsset) -> PerceptionResult:
        """Run T1 perception and escalate to T2 when confidence or legibility degrades."""
        safe_asset = ensure_sanitized_asset(asset)

        if self._force_tier == "T2":
            chosen_tier: RoutingTier = "T2"
            chosen_model = self._config.t2_model_id
            resp = self._client.run_vision(safe_asset, chosen_model, self._config.prompt_version)
            total_in = resp.input_tokens
            total_out = resp.output_tokens
            total_cost = resp.cost_usd
            total_latency = resp.latency_ms
        else:
            chosen_tier = "T1"
            chosen_model = self._config.t1_model_id
            resp = self._client.run_vision(safe_asset, chosen_model, self._config.prompt_version)
            total_in = resp.input_tokens
            total_out = resp.output_tokens
            total_cost = resp.cost_usd
            total_latency = resp.latency_ms

            if self._needs_escalation(resp.blocks):
                chosen_tier = "T2"
                chosen_model = self._config.t2_model_id
                escalated = self._client.run_vision(
                    safe_asset, chosen_model, self._config.prompt_version
                )
                total_in += escalated.input_tokens
                total_out += escalated.output_tokens
                total_cost += escalated.cost_usd
                total_latency += escalated.latency_ms
                resp = escalated

        degraded = sum(1 for blk in resp.blocks if blk.legibility_flag != "CLEAR")
        telemetry = PerceptionTelemetry(
            document_sha256=safe_asset.sanitized_sha256,
            adapter_name=self.adapter_name,
            model_id=chosen_model,
            tier=chosen_tier,
            prompt_version=self._config.prompt_version,
            input_tokens=total_in,
            output_tokens=total_out,
            cost_usd=total_cost,
            latency_ms=total_latency,
            page_count=resp.page_count,
            degraded_regions_count=degraded,
        )
        if self._telemetry_logger is not None:
            self._telemetry_logger.record(telemetry)

        return PerceptionResult(
            document_sha256=safe_asset.sanitized_sha256,
            detected_mime=safe_asset.detected_mime,
            blocks=resp.blocks,
            telemetry=telemetry,
        )

    def _needs_escalation(self, blocks: tuple[OcrTextBlock, ...]) -> bool:
        if not blocks:
            return True
        threshold = self._config.escalation_confidence_threshold
        return any(blk.confidence < threshold or blk.legibility_flag != "CLEAR" for blk in blocks)
