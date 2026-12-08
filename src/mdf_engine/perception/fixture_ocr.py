"""Offline deterministic Stage 1 OCR adapter for zero-cost CI execution."""

from __future__ import annotations

import io
import time
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from decimal import Decimal

from pypdf import PdfReader

from mdf_engine.perception.adapter import ensure_sanitized_asset
from mdf_engine.perception.models import (
    BoundingBox,
    OcrTextBlock,
    PerceptionResult,
    PerceptionTelemetry,
)
from mdf_engine.perception.telemetry import TelemetryLogger
from mdf_engine.shield.sanitizer import SanitizedAsset


class DeterministicFixtureOcr:
    """Zero-cost offline OCR adapter for synthetic PDF, XML, and fixture-backed images."""

    _MODEL_ID = "deterministic-fixture-ocr-v1"
    _PROMPT_VERSION = "offline-deterministic-v1"

    def __init__(
        self,
        fixture_registry: Mapping[str, tuple[OcrTextBlock, ...]] | None = None,
        telemetry_logger: TelemetryLogger | None = None,
    ) -> None:
        self._fixture_registry = dict(fixture_registry or {})
        self._telemetry_logger = telemetry_logger

    @property
    def adapter_name(self) -> str:
        """Canonical adapter name."""
        return "deterministic_fixture_ocr"

    def extract(self, asset: SanitizedAsset) -> PerceptionResult:
        """Extract deterministic blocks from sanitized PDF, XML, or fixture-backed raster."""
        safe_asset = ensure_sanitized_asset(asset)
        start = time.perf_counter()

        if safe_asset.sanitized_sha256 in self._fixture_registry:
            blocks = self._fixture_registry[safe_asset.sanitized_sha256]
            page_count = max((blk.page for blk in blocks), default=1)
        elif safe_asset.detected_mime == "application/pdf":
            blocks, page_count = self._extract_pdf(safe_asset.content)
        elif safe_asset.detected_mime == "application/xml":
            blocks, page_count = self._extract_xml(safe_asset.content)
        else:
            blocks = (
                OcrTextBlock(
                    block_id="p1-b0",
                    page=1,
                    bbox=BoundingBox(x0=0.0, y0=0.0, x1=1.0, y1=1.0),
                    raw_text="",
                    confidence=0.0,
                    legibility_flag="ILLEGIBLE",
                    model_id=self._MODEL_ID,
                    latency_ms=0,
                ),
            )
            page_count = 1

        elapsed_ms = max(0, int((time.perf_counter() - start) * 1000))
        degraded = sum(1 for blk in blocks if blk.legibility_flag != "CLEAR")
        telemetry = PerceptionTelemetry(
            document_sha256=safe_asset.sanitized_sha256,
            adapter_name=self.adapter_name,
            model_id=self._MODEL_ID,
            tier="T1",
            prompt_version=self._PROMPT_VERSION,
            input_tokens=0,
            output_tokens=0,
            cost_usd=Decimal("0.0000"),
            latency_ms=elapsed_ms,
            page_count=page_count,
            degraded_regions_count=degraded,
        )
        if self._telemetry_logger is not None:
            self._telemetry_logger.record(telemetry)

        return PerceptionResult(
            document_sha256=safe_asset.sanitized_sha256,
            detected_mime=safe_asset.detected_mime,
            blocks=blocks,
            telemetry=telemetry,
        )

    def _extract_pdf(self, data: bytes) -> tuple[tuple[OcrTextBlock, ...], int]:
        reader = PdfReader(io.BytesIO(data), strict=False)
        blocks: list[OcrTextBlock] = []
        for page_idx, page in enumerate(reader.pages, start=1):
            raw = page.extract_text() or ""
            lines = [line.strip() for line in raw.splitlines() if line.strip()]
            total_lines = max(len(lines), 1)
            for line_idx, line in enumerate(lines):
                y0 = round(line_idx / total_lines, 4)
                y1 = round(min(1.0, (line_idx + 1) / total_lines), 4)
                blocks.append(
                    OcrTextBlock(
                        block_id=f"p{page_idx}-b{line_idx}",
                        page=page_idx,
                        bbox=BoundingBox(x0=0.05, y0=y0, x1=0.95, y1=y1),
                        raw_text=line,
                        confidence=0.99,
                        legibility_flag="CLEAR",
                        model_id=self._MODEL_ID,
                        latency_ms=0,
                    )
                )
        return tuple(blocks), max(len(reader.pages), 1)

    def _extract_xml(self, data: bytes) -> tuple[tuple[OcrTextBlock, ...], int]:
        text = data.decode("utf-8-sig")
        # MagicByteGuard already blocked <!DOCTYPE and <!ENTITY on ingestion.
        root = ET.fromstring(text)  # noqa: S314
        leaves: list[tuple[str, str]] = []
        for elem in root.iter():
            val = (elem.text or "").strip()
            if val:
                leaves.append((elem.tag, val))
        total = max(len(leaves), 1)
        blocks: list[OcrTextBlock] = []
        for idx, (tag, val) in enumerate(leaves):
            y0 = round(idx / total, 4)
            y1 = round(min(1.0, (idx + 1) / total), 4)
            blocks.append(
                OcrTextBlock(
                    block_id=f"xml-b{idx}",
                    page=1,
                    bbox=BoundingBox(x0=0.0, y0=y0, x1=1.0, y1=y1),
                    raw_text=f"{tag}: {val}",
                    confidence=1.0,
                    legibility_flag="CLEAR",
                    model_id=self._MODEL_ID,
                    latency_ms=0,
                )
            )
        return tuple(blocks), 1
