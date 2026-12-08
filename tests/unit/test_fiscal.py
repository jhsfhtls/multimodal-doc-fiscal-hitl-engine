"""Unit and property-based tests for Stage 2 fiscal extraction and algebraic proof."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from mdf_engine import (
    ZERO,
    AlgebraicFiscalVerifier,
    BoundingBox,
    ExtractedFiscalDocument,
    FiscalLineItem,
    FloatMonetaryViolationError,
    OcrTextBlock,
    PerceptionResult,
    PerceptionTelemetry,
    StructuredFiscalExtractor,
    SuframaZfmAudit,
    compute_nfe_mod11_check_digit,
    to_fiscal_decimal,
    validate_nfe_access_key,
)


def _valid_access_key(
    uf: str = "13",
    yymm: str = "2612",
    cnpj: str = "99999999000100",
    series: str = "001",
    number: str = "000000101",
) -> str:
    prefix = f"{uf}{yymm}{cnpj}55{series}{number}100000101"
    return prefix + compute_nfe_mod11_check_digit(prefix)


def _sample_doc(
    *,
    key: str | None = None,
    subtotal: Decimal = Decimal("300.0000"),
    total: Decimal = Decimal("300.0000"),
    suframa: SuframaZfmAudit | None = None,
    issue_date: date = date(2026, 12, 1),
) -> ExtractedFiscalDocument:
    access_key = key or _valid_access_key()
    return ExtractedFiscalDocument(
        document_type="danfe_nfe",
        document_sha256="abc123",
        access_key_44=access_key,
        invoice_number="101",
        series="1",
        issuer_cnpj="99999999000100",
        recipient_cnpj="88888888000100",
        issue_date=issue_date,
        items=(
            FiscalLineItem(
                item_number=1,
                description="Item 1",
                quantity=Decimal("2.0000"),
                unit_price=Decimal("150.0000"),
                line_total=Decimal("300.0000"),
            ),
        ),
        subtotal_items=subtotal,
        invoice_total=total,
        suframa_zfm=suframa,
    )


def test_rejects_float_monetary_everywhere() -> None:
    with pytest.raises(FloatMonetaryViolationError):
        to_fiscal_decimal(10.5)
    with pytest.raises(FloatMonetaryViolationError):
        to_fiscal_decimal(True)
    with pytest.raises(ValidationError, match="float"):
        FiscalLineItem(
            item_number=1,
            description="Item",
            quantity=1.0,  # type: ignore[arg-type]
            unit_price=Decimal("10.00"),
            line_total=Decimal("10.00"),
        )
    with pytest.raises(ValidationError, match="float"):
        ExtractedFiscalDocument(
            document_sha256="x",
            invoice_total=100.0,  # type: ignore[arg-type]
        )


@given(
    qty=st.decimals(min_value="1", max_value="100", places=2),
    unit_price=st.decimals(min_value="1.00", max_value="5000.00", places=2),
    freight=st.decimals(min_value="0.00", max_value="500.00", places=2),
    discount=st.decimals(min_value="0.00", max_value="0.50", places=2),
)
def test_hypothesis_decimal_exact_and_one_cent_divergence(
    qty: Decimal,
    unit_price: Decimal,
    freight: Decimal,
    discount: Decimal,
) -> None:
    scale = Decimal("0.0001")
    line_total = (qty * unit_price - discount).quantize(scale, rounding=ROUND_HALF_EVEN)
    invoice_total = (line_total + freight).quantize(scale, rounding=ROUND_HALF_EVEN)
    key = _valid_access_key()

    balanced = ExtractedFiscalDocument(
        document_sha256="prop",
        access_key_44=key,
        invoice_number="101",
        series="1",
        issuer_cnpj="99999999000100",
        items=(
            FiscalLineItem(
                item_number=1,
                description="Prop Item",
                quantity=qty,
                unit_price=unit_price,
                discount=discount,
                line_total=line_total,
            ),
        ),
        subtotal_items=line_total,
        freight=freight,
        invoice_total=invoice_total,
    )
    verifier = AlgebraicFiscalVerifier()
    ok = verifier.verify(balanced)
    assert ok.passed is True
    assert ok.invoice_total_delta == ZERO

    perturbed = balanced.model_copy(
        update={"invoice_total": (invoice_total + Decimal("0.0100")).quantize(scale)}
    )
    bad = verifier.verify(perturbed)
    assert bad.passed is False
    assert bad.invoice_total_delta == Decimal("-0.0100")


def test_mod11_access_key_and_header_consistency() -> None:
    valid_key = _valid_access_key()
    is_valid, parsed = validate_nfe_access_key(valid_key)
    assert is_valid is True
    assert parsed is not None
    assert parsed.uf_code == "13"

    corrupted = valid_key[:-1] + ("0" if valid_key[-1] != "0" else "1")
    assert validate_nfe_access_key(corrupted) == (False, None)

    mismatch_doc = _sample_doc(key=valid_key).model_copy(update={"invoice_number": "999"})
    res = AlgebraicFiscalVerifier().verify(mismatch_doc)
    assert res.passed is False
    assert res.access_key_valid is True
    assert res.header_key_consistent is False


def test_xml_vs_danfe_pdf_reconciliation() -> None:
    verifier = AlgebraicFiscalVerifier()
    xml_doc = _sample_doc()
    pdf_doc = _sample_doc()
    assert verifier.reconcile_xml_vs_pdf(xml_doc, pdf_doc).matched is True

    divergent_pdf = _sample_doc(total=Decimal("300.0100"))
    diff = verifier.reconcile_xml_vs_pdf(xml_doc, divergent_pdf)
    assert diff.matched is False
    assert diff.field_deltas["invoice_total"] == "-0.0100"


def test_suframa_pop_b_119_rules() -> None:
    verifier = AlgebraicFiscalVerifier()
    issue = date(2026, 1, 1)

    no_pin = _sample_doc(
        issue_date=issue,
        suframa=SuframaZfmAudit(is_zfm_applicable=True, icms_desonerado=Decimal("36.00")),
    )
    res_no_pin = verifier.verify(no_pin, reference_date=issue + timedelta(days=10))
    assert res_no_pin.passed is False
    assert res_no_pin.suframa_status == "MISSING_PIN"

    with_pin = _sample_doc(
        issue_date=issue,
        suframa=SuframaZfmAudit(
            is_zfm_applicable=True,
            icms_desonerado=Decimal("36.00"),
            pin_protocol="PIN-2026-0001",
        ),
    )
    assert verifier.verify(with_pin, reference_date=issue + timedelta(days=70)).suframa_status == (
        "WARNING_60D"
    )
    assert verifier.verify(with_pin, reference_date=issue + timedelta(days=95)).suframa_status == (
        "CRITICAL_90D"
    )
    expired = verifier.verify(with_pin, reference_date=issue + timedelta(days=125))
    assert expired.passed is False
    assert expired.suframa_status == "EXPIRED_120D"


def test_extractor_sets_null_and_evidence_on_low_confidence_total() -> None:
    key = _valid_access_key()
    blocks = (
        OcrTextBlock(
            block_id="b1",
            page=1,
            bbox=BoundingBox(x0=0.05, y0=0.05, x1=0.95, y1=0.15),
            raw_text=f"DANFE SYNTHETIC_INVALID_DOC NF-e No 101 Serie 001\nChave de Acesso: {key}",
            confidence=0.99,
            legibility_flag="CLEAR",
            model_id="m",
            latency_ms=1,
        ),
        OcrTextBlock(
            block_id="b2",
            page=1,
            bbox=BoundingBox(x0=0.05, y0=0.20, x1=0.95, y1=0.35),
            raw_text=(
                "Emitente CNPJ (SYNTHETIC_INVALID): 99999999000100\n"
                "Item 01 | Qtd: 2.0000 | Unit: R$ 150.0000 | Total: R$ 300.0000\n"
                "Subtotal: R$ 300.0000"
            ),
            confidence=0.99,
            legibility_flag="CLEAR",
            model_id="m",
            latency_ms=1,
        ),
        OcrTextBlock(
            block_id="b3",
            page=1,
            bbox=BoundingBox(x0=0.50, y0=0.80, x1=0.95, y1=0.90),
            raw_text="Valor Total da Nota: R$ 300.0000",
            confidence=0.61,
            legibility_flag="OCCLUDED",
            model_id="m",
            latency_ms=1,
        ),
    )
    perception = PerceptionResult(
        document_sha256="sha-occluded",
        detected_mime="application/pdf",
        blocks=blocks,
        telemetry=PerceptionTelemetry(
            document_sha256="sha-occluded",
            adapter_name="test",
            model_id="m",
            tier="T1",
            prompt_version="v1",
            input_tokens=0,
            output_tokens=0,
            cost_usd=ZERO,
            latency_ms=1,
            page_count=1,
            degraded_regions_count=1,
        ),
    )
    extracted = StructuredFiscalExtractor().extract(perception)
    assert extracted.invoice_total is None
    assert extracted.status == "REQUIRES_HITL"
    assert any(span.field_name == "invoice_total" for span in extracted.evidence_spans)
    assert extracted.untrusted_prompt_envelope.startswith("<untrusted_document_content>")
