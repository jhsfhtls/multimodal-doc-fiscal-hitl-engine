"""Stage 1 decoupled visual perception and OCR telemetry."""

from mdf_engine.perception.adapter import (
    PerceptionError,
    PerceptionOcrAdapter,
    UnsanitizedInputError,
    ensure_sanitized_asset,
)
from mdf_engine.perception.fixture_ocr import DeterministicFixtureOcr
from mdf_engine.perception.models import (
    BoundingBox,
    LegibilityFlag,
    OcrTextBlock,
    PerceptionResult,
    PerceptionTelemetry,
    RoutingTier,
)
from mdf_engine.perception.telemetry import TelemetryLogger
from mdf_engine.perception.vision_router import (
    VisionBackendClient,
    VisionBackendResponse,
    VisionRouteConfig,
    VisionRouterAdapter,
)

__all__ = [
    "BoundingBox",
    "DeterministicFixtureOcr",
    "LegibilityFlag",
    "OcrTextBlock",
    "PerceptionError",
    "PerceptionOcrAdapter",
    "PerceptionResult",
    "PerceptionTelemetry",
    "RoutingTier",
    "TelemetryLogger",
    "UnsanitizedInputError",
    "VisionBackendClient",
    "VisionBackendResponse",
    "VisionRouteConfig",
    "VisionRouterAdapter",
    "ensure_sanitized_asset",
]
