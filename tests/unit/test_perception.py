"""Unit tests for Stage 1 PerceptionOcrAdapter, POP_T_158 routing, and telemetry."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from mdf_engine import (
    BoundingBox,
    ClientPathShield,
    DeterministicFixtureOcr,
    IngestionSanitizer,
    OcrTextBlock,
    PerceptionOcrAdapter,
    PerceptionResult,
    PerceptionTelemetry,
    SanitizedAsset,
    TelemetryLogger,
    UnsanitizedInputError,
    VisionBackendResponse,
    VisionRouteConfig,
    VisionRouterAdapter,
)
from scripts.generate_synthetic_docs import build_synthetic_nfe_bundle


class _FakeVisionClient:
    def __init__(self, responses_by_model: dict[str, VisionBackendResponse]) -> None:
        self._responses = responses_by_model
        self.calls: list[str] = []

    def run_vision(
        self,
        asset: SanitizedAsset,
        model_id: str,
        prompt_version: str,
    ) -> VisionBackendResponse:
        _ = (asset, prompt_version)
        self.calls.append(model_id)
        return self._responses[model_id]


def _run_stage1(adapter: PerceptionOcrAdapter, asset: SanitizedAsset) -> PerceptionResult:
    return adapter.extract(asset)


def test_deterministic_fixture_ocr_extracts_pdf_and_xml_at_zero_cost(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / "mdf-home")
    sanitizer = IngestionSanitizer(path_shield=shield)
    logger = TelemetryLogger(path_shield=shield)
    adapter = DeterministicFixtureOcr(telemetry_logger=logger)
    bundle = build_synthetic_nfe_bundle(seed=42)

    pdf_asset = sanitizer.sanitize(bundle.pdf_bytes, filename="danfe.pdf")
    xml_asset = sanitizer.sanitize(bundle.xml_bytes, filename="nfe.xml")

    pdf_res = _run_stage1(adapter, pdf_asset)
    xml_res = _run_stage1(adapter, xml_asset)

    assert pdf_res.telemetry.cost_usd == Decimal("0.0000")
    assert pdf_res.telemetry.tier == "T1"
    assert any("SYNTHETIC_INVALID" in blk.raw_text for blk in pdf_res.blocks)
    assert any("ICMSTot" in blk.raw_text or "vNF:" in blk.raw_text for blk in xml_res.blocks)

    records = logger.read_records()
    assert len(records) == 2
    assert records[0]["cost_usd"] == "0.0000"
    raw_log = logger.log_path.read_text(encoding="utf-8")
    assert "DANFE" not in raw_log
    assert "vNF" not in raw_log


def test_unregistered_raster_fails_closed_as_illegible(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / "mdf-home")
    sanitizer = IngestionSanitizer(path_shield=shield)
    bundle = build_synthetic_nfe_bundle(seed=42)
    png_asset = sanitizer.sanitize(bundle.png_bytes, filename="danfe.png")

    result = DeterministicFixtureOcr().extract(png_asset)
    assert len(result.blocks) == 1
    assert result.blocks[0].legibility_flag == "ILLEGIBLE"
    assert result.blocks[0].confidence == 0.0
    assert result.blocks[0].raw_text == ""
    assert result.telemetry.degraded_regions_count == 1


def test_adapter_swap_and_pop_t_158_t1_to_t2_escalation(tmp_path: Path) -> None:
    shield = ClientPathShield(home_dir=tmp_path / "mdf-home")
    sanitizer = IngestionSanitizer(path_shield=shield)
    logger = TelemetryLogger(path_shield=shield)
    bundle = build_synthetic_nfe_bundle(seed=42)
    png_asset = sanitizer.sanitize(bundle.png_bytes, filename="danfe.png")

    cfg = VisionRouteConfig(
        t1_model_id="gemini-4-hydrogen-low",
        t2_model_id="gemini-4-neon-low",
        escalation_confidence_threshold=0.92,
    )
    t1_blur = OcrTextBlock(
        block_id="p1-b0",
        page=1,
        bbox=BoundingBox(x0=0.1, y0=0.1, x1=0.8, y1=0.2),
        raw_text="TOTAL: R$ 300.00",
        confidence=0.68,
        legibility_flag="BLURRED",
        model_id=cfg.t1_model_id,
        latency_ms=45,
    )
    t2_clear = OcrTextBlock(
        block_id="p1-b0",
        page=1,
        bbox=BoundingBox(x0=0.1, y0=0.1, x1=0.8, y1=0.2),
        raw_text="TOTAL: R$ 300.00",
        confidence=0.98,
        legibility_flag="CLEAR",
        model_id=cfg.t2_model_id,
        latency_ms=110,
    )
    client = _FakeVisionClient(
        {
            cfg.t1_model_id: VisionBackendResponse(
                blocks=(t1_blur,),
                input_tokens=120,
                output_tokens=30,
                cost_usd=Decimal("0.0002"),
                latency_ms=45,
            ),
            cfg.t2_model_id: VisionBackendResponse(
                blocks=(t2_clear,),
                input_tokens=180,
                output_tokens=35,
                cost_usd=Decimal("0.0011"),
                latency_ms=110,
            ),
        }
    )

    vision_adapter = VisionRouterAdapter(client=client, config=cfg, telemetry_logger=logger)
    fixture_adapter = DeterministicFixtureOcr(
        fixture_registry={png_asset.sanitized_sha256: (t2_clear,)}
    )

    assert isinstance(vision_adapter, PerceptionOcrAdapter)
    assert isinstance(fixture_adapter, PerceptionOcrAdapter)

    vision_out = _run_stage1(vision_adapter, png_asset)
    fixture_out = _run_stage1(fixture_adapter, png_asset)

    assert client.calls == [cfg.t1_model_id, cfg.t2_model_id]
    assert vision_out.telemetry.tier == "T2"
    assert vision_out.telemetry.cost_usd == Decimal("0.0013")
    assert vision_out.telemetry.latency_ms == 155
    assert vision_out.blocks == fixture_out.blocks


def test_rejects_unsanitized_raw_bytes_and_float_cost(tmp_path: Path) -> None:
    _ = tmp_path
    adapter = DeterministicFixtureOcr()
    with pytest.raises(UnsanitizedInputError):
        adapter.extract(b"%PDF-1.7 raw")  # type: ignore[arg-type]

    with pytest.raises(ValidationError, match="float"):
        PerceptionTelemetry(
            document_sha256="abc",
            adapter_name="test",
            model_id="m",
            tier="T1",
            prompt_version="v1",
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.01,  # type: ignore[arg-type]
            latency_ms=1,
            page_count=1,
            degraded_regions_count=0,
        )
