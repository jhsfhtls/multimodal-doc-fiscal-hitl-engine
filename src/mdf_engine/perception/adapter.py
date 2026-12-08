"""Pluggable Stage 1 PerceptionOcrAdapter protocol and sanitization guard."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from mdf_engine.perception.models import PerceptionResult
from mdf_engine.shield.sanitizer import SanitizedAsset


class PerceptionError(Exception):
    """Base exception for Stage 1 visual perception failures."""


class UnsanitizedInputError(PerceptionError):
    """Raised when Stage 1 receives raw bytes or unvalidated input instead of SanitizedAsset."""


def ensure_sanitized_asset(asset: object) -> SanitizedAsset:
    """Enforce that only IngestionSanitizer-produced SanitizedAsset enters Stage 1."""
    if not isinstance(asset, SanitizedAsset):
        raise UnsanitizedInputError(
            "Stage 1 PerceptionOcrAdapter requires a SanitizedAsset from IngestionSanitizer."
        )
    return asset


@runtime_checkable
class PerceptionOcrAdapter(Protocol):
    """Contract for Stage 1 perception adapters (OCR / Vision models)."""

    @property
    def adapter_name(self) -> str:
        """Canonical adapter identifier for telemetry."""

    def extract(self, asset: SanitizedAsset) -> PerceptionResult:
        """Extract ordered OcrTextBlock regions and telemetry from a SanitizedAsset."""
