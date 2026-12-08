"""Pydantic v2 fiscal contracts in strict DECIMAL(18,4) with zero-float enforcement."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from mdf_engine.fiscal.decimal_utils import (
    ZERO,
    to_fiscal_decimal,
    to_optional_fiscal_decimal,
)
from mdf_engine.perception.models import BoundingBox

DocumentType = Literal["danfe_nfe", "nfse", "boleto", "contract"]
FieldStatus = Literal["VERIFIED", "REQUIRES_HITL"]
SuframaStatus = Literal[
    "NOT_APPLICABLE",
    "WITHIN_WINDOW",
    "WARNING_60D",
    "CRITICAL_90D",
    "EXPIRED_120D",
    "MISSING_PIN",
]


class FieldEvidenceSpan(BaseModel):
    """Coordinate and OCR evidence explaining why a field was escalated to HITL."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    field_name: str
    page: int = Field(ge=1)
    bbox: BoundingBox
    raw_ocr_candidates: tuple[str, ...]
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str


class FiscalLineItem(BaseModel):
    """Single invoice item line with exact DECIMAL(18,4) quantities and amounts."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    item_number: int = Field(ge=1)
    description: str
    quantity: Decimal
    unit_price: Decimal
    discount: Decimal = ZERO
    line_total: Decimal

    @field_validator("quantity", "unit_price", "discount", "line_total", mode="before")
    @classmethod
    def _coerce_decimal(cls, value: object) -> Decimal:
        return to_fiscal_decimal(value)


class SuframaZfmAudit(BaseModel):
    """POP_B_119 ZFM/Suframa tax exemption and 120-day PIN internment metadata."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    is_zfm_applicable: bool = False
    icms_desonerado: Decimal = ZERO
    ipi_isento: Decimal = ZERO
    pis_cofins_desonerado: Decimal = ZERO
    pin_protocol: str | None = None
    internment_status: SuframaStatus = "NOT_APPLICABLE"

    @field_validator(
        "icms_desonerado",
        "ipi_isento",
        "pis_cofins_desonerado",
        mode="before",
    )
    @classmethod
    def _coerce_decimal(cls, value: object) -> Decimal:
        return to_fiscal_decimal(value)


class ExtractedFiscalDocument(BaseModel):
    """Structured Stage 2 fiscal document contract with explicit null on illegible fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    document_type: DocumentType = "danfe_nfe"
    document_sha256: str
    access_key_44: str | None = None
    invoice_number: str | None = None
    series: str | None = None
    issuer_cnpj: str | None = None
    recipient_cnpj: str | None = None
    issue_date: date | None = None
    items: tuple[FiscalLineItem, ...] = ()
    subtotal_items: Decimal | None = None
    freight: Decimal = ZERO
    insurance: Decimal = ZERO
    other_expenses: Decimal = ZERO
    ipi: Decimal = ZERO
    icms_st: Decimal = ZERO
    total_discounts: Decimal = ZERO
    invoice_total: Decimal | None = None
    suframa_zfm: SuframaZfmAudit | None = None
    status: FieldStatus = "VERIFIED"
    evidence_spans: tuple[FieldEvidenceSpan, ...] = ()
    untrusted_prompt_envelope: str = ""

    @field_validator("subtotal_items", "invoice_total", mode="before")
    @classmethod
    def _coerce_optional_decimal(cls, value: object) -> Decimal | None:
        return to_optional_fiscal_decimal(value)

    @field_validator(
        "freight",
        "insurance",
        "other_expenses",
        "ipi",
        "icms_st",
        "total_discounts",
        mode="before",
    )
    @classmethod
    def _coerce_decimal(cls, value: object) -> Decimal:
        return to_fiscal_decimal(value)


class AlgebraicCheckResult(BaseModel):
    """Deterministic Stage 2 algebraic and regulatory verification result."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    passed: bool
    items_subtotal_delta: Decimal
    invoice_total_delta: Decimal
    access_key_valid: bool
    header_key_consistent: bool
    suframa_status: SuframaStatus
    discrepancies: tuple[str, ...]

    @field_validator("items_subtotal_delta", "invoice_total_delta", mode="before")
    @classmethod
    def _coerce_decimal(cls, value: object) -> Decimal:
        return to_fiscal_decimal(value)


class XmlPdfReconciliationResult(BaseModel):
    """Cross-check result comparing NF-e XML against extracted DANFE PDF."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    matched: bool
    field_deltas: dict[str, str]
    discrepancies: tuple[str, ...]
