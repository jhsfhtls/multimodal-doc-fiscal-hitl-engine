"""Stage 2 StructuredFiscalExtractor enforcing POP_T_173 Zero-Hallucination."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from mdf_engine.fiscal.decimal_utils import ZERO, to_fiscal_decimal
from mdf_engine.fiscal.models import (
    ExtractedFiscalDocument,
    FieldEvidenceSpan,
    FieldStatus,
    FiscalLineItem,
    SuframaZfmAudit,
)
from mdf_engine.perception.models import OcrTextBlock, PerceptionResult
from mdf_engine.shield.sanitizer import wrap_untrusted_document_content

_KEY_RE = re.compile(r"Chave\s+de\s+Acesso:\s*([0-9?_\s]{10,60})", re.IGNORECASE)
_INVOICE_SERIE_RE = re.compile(r"NF-e\s+No\s+(\S+)\s+Serie\s+(\S+)", re.IGNORECASE)
_EMIT_CNPJ_RE = re.compile(r"Emitente\s+CNPJ[^:]*:\s*(\S+)", re.IGNORECASE)
_DEST_CNPJ_RE = re.compile(r"Destinatario\s+CNPJ[^:]*:\s*(\S+)", re.IGNORECASE)
_ITEM_RE = re.compile(
    r"Item\s+(\d+)\s*\|\s*Qtd:\s*([0-9.,?_]+)\s*\|\s*Unit:\s*R\$\s*([0-9.,?_]+)\s*"
    r"\|\s*Total:\s*R\$\s*([0-9.,?_]+)",
    re.IGNORECASE,
)
_SUBTOTAL_RE = re.compile(r"(?:Subtotal|Valor\s+Total\s+dos\s+Produtos):\s*R\$\s*(\S+)", re.I)
_TOTAL_RE = re.compile(r"Valor\s+Total\s+da\s+Nota:\s*R\$\s*(\S+)", re.IGNORECASE)
_PIN_RE = re.compile(r"PIN\s+Suframa:\s*(\S+)", re.IGNORECASE)
_ICMS_DESON_RE = re.compile(r"ICMS\s+Desonerado:\s*R\$\s*(\S+)", re.IGNORECASE)
_DATE_RE = re.compile(r"Data\s+Emissao:\s*(\d{4}-\d{2}-\d{2})", re.IGNORECASE)


class StructuredFiscalExtractor:
    """Converts Stage 1 PerceptionResult into a verified or HITL-flagged fiscal schema."""

    def __init__(
        self,
        monetary_threshold: float = 0.92,
        fiscal_key_threshold: float = 0.95,
        tax_id_threshold: float = 0.92,
    ) -> None:
        self._monetary_threshold = monetary_threshold
        self._fiscal_key_threshold = fiscal_key_threshold
        self._tax_id_threshold = tax_id_threshold

    def extract(self, perception: PerceptionResult) -> ExtractedFiscalDocument:
        """Parse Stage 1 blocks into ExtractedFiscalDocument; set illegible fields to None."""
        envelope = wrap_untrusted_document_content(
            "\n".join(blk.raw_text for blk in perception.blocks if blk.raw_text)
        )
        if perception.detected_mime == "application/xml":
            return self._extract_xml_blocks(perception, envelope)
        return self._extract_text_blocks(perception, envelope)

    def _is_reliable(self, blk: OcrTextBlock, threshold: float) -> bool:
        if blk.legibility_flag != "CLEAR" or blk.confidence < threshold:
            return False
        return "___" not in blk.raw_text and "???" not in blk.raw_text

    def _escalate(
        self,
        spans: list[FieldEvidenceSpan],
        field_name: str,
        blk: OcrTextBlock,
        reason: str,
    ) -> None:
        spans.append(
            FieldEvidenceSpan(
                field_name=field_name,
                page=blk.page,
                bbox=blk.bbox,
                raw_ocr_candidates=(blk.raw_text,),
                confidence=blk.confidence,
                reason=reason,
            )
        )

    def _extract_text_blocks(
        self, perception: PerceptionResult, envelope: str
    ) -> ExtractedFiscalDocument:
        spans: list[FieldEvidenceSpan] = []
        access_key: str | None = None
        invoice_number: str | None = None
        series: str | None = None
        issuer_cnpj: str | None = None
        recipient_cnpj: str | None = None
        issue_date: date | None = None
        items: list[FiscalLineItem] = []
        subtotal_items: Decimal | None = None
        invoice_total: Decimal | None = None
        pin_protocol: str | None = None
        icms_deson = ZERO

        for blk in perception.blocks:
            text = blk.raw_text.strip()
            if not text:
                if blk.legibility_flag != "CLEAR":
                    self._escalate(spans, "document_region", blk, f"Flag={blk.legibility_flag}")
                continue

            if m := _KEY_RE.search(text):
                if self._is_reliable(blk, self._fiscal_key_threshold):
                    access_key = m.group(1).replace(" ", "")
                else:
                    self._escalate(spans, "access_key_44", blk, "Low confidence or illegible key.")
            if m := _INVOICE_SERIE_RE.search(text):
                if self._is_reliable(blk, self._tax_id_threshold):
                    invoice_number, series = m.group(1), m.group(2)
                else:
                    self._escalate(spans, "invoice_number", blk, "Low confidence header.")
            if m := _EMIT_CNPJ_RE.search(text):
                if self._is_reliable(blk, self._tax_id_threshold):
                    issuer_cnpj = m.group(1)
                else:
                    self._escalate(spans, "issuer_cnpj", blk, "Low confidence issuer CNPJ.")
            if m := _DEST_CNPJ_RE.search(text):
                if self._is_reliable(blk, self._tax_id_threshold):
                    recipient_cnpj = m.group(1)
                else:
                    self._escalate(spans, "recipient_cnpj", blk, "Low confidence recipient CNPJ.")
            if m := _DATE_RE.search(text):
                issue_date = date.fromisoformat(m.group(1))
            if m := _ITEM_RE.search(text):
                if self._is_reliable(blk, self._monetary_threshold):
                    items.append(
                        FiscalLineItem(
                            item_number=int(m.group(1)),
                            description=f"Item {m.group(1)}",
                            quantity=to_fiscal_decimal(m.group(2)),
                            unit_price=to_fiscal_decimal(m.group(3)),
                            line_total=to_fiscal_decimal(m.group(4)),
                        )
                    )
                else:
                    self._escalate(spans, f"item_{m.group(1)}", blk, "Illegible item values.")
            if m := _SUBTOTAL_RE.search(text):
                if self._is_reliable(blk, self._monetary_threshold):
                    subtotal_items = to_fiscal_decimal(m.group(1))
                else:
                    self._escalate(spans, "subtotal_items", blk, "Illegible subtotal.")
            if m := _TOTAL_RE.search(text):
                if self._is_reliable(blk, self._monetary_threshold):
                    invoice_total = to_fiscal_decimal(m.group(1))
                else:
                    self._escalate(spans, "invoice_total", blk, "Illegible or occluded total.")
            if m := _PIN_RE.search(text):
                pin_protocol = m.group(1)
            if (m := _ICMS_DESON_RE.search(text)) and self._is_reliable(
                blk, self._monetary_threshold
            ):
                icms_deson = to_fiscal_decimal(m.group(1))

        suframa = (
            SuframaZfmAudit(
                is_zfm_applicable=True,
                icms_desonerado=icms_deson,
                pin_protocol=pin_protocol,
            )
            if (pin_protocol is not None or icms_deson > ZERO)
            else None
        )
        status: FieldStatus = "REQUIRES_HITL" if (spans or invoice_total is None) else "VERIFIED"
        return ExtractedFiscalDocument(
            document_type="danfe_nfe",
            document_sha256=perception.document_sha256,
            access_key_44=access_key,
            invoice_number=invoice_number,
            series=series,
            issuer_cnpj=issuer_cnpj,
            recipient_cnpj=recipient_cnpj,
            issue_date=issue_date,
            items=tuple(items),
            subtotal_items=subtotal_items,
            invoice_total=invoice_total,
            suframa_zfm=suframa,
            status=status,
            evidence_spans=tuple(spans),
            untrusted_prompt_envelope=envelope,
        )

    def _extract_xml_blocks(
        self, perception: PerceptionResult, envelope: str
    ) -> ExtractedFiscalDocument:
        cnpjs: list[str] = []
        invoice_number: str | None = None
        series: str | None = None
        q_com: Decimal | None = None
        v_un: Decimal | None = None
        v_prod_item: Decimal | None = None
        subtotal_items: Decimal | None = None
        invoice_total: Decimal | None = None

        for blk in perception.blocks:
            tag, _, val = blk.raw_text.partition(":")
            tag = tag.strip()
            val = val.strip()
            if tag == "nNF":
                invoice_number = val
            elif tag == "serie":
                series = val
            elif tag == "CNPJ":
                cnpjs.append(val)
            elif tag == "qCom":
                q_com = to_fiscal_decimal(val)
            elif tag == "vUnCom":
                v_un = to_fiscal_decimal(val)
            elif tag == "vProd":
                dec_val = to_fiscal_decimal(val)
                if v_prod_item is None:
                    v_prod_item = dec_val
                else:
                    subtotal_items = dec_val
            elif tag == "vNF":
                invoice_total = to_fiscal_decimal(val)

        items: tuple[FiscalLineItem, ...] = ()
        if q_com is not None and v_un is not None and v_prod_item is not None:
            items = (
                FiscalLineItem(
                    item_number=1,
                    description="Item 1",
                    quantity=q_com,
                    unit_price=v_un,
                    line_total=v_prod_item,
                ),
            )
        if subtotal_items is None and v_prod_item is not None:
            subtotal_items = v_prod_item

        return ExtractedFiscalDocument(
            document_type="danfe_nfe",
            document_sha256=perception.document_sha256,
            invoice_number=invoice_number,
            series=series,
            issuer_cnpj=cnpjs[0] if len(cnpjs) >= 1 else None,
            recipient_cnpj=cnpjs[1] if len(cnpjs) >= 2 else None,
            items=items,
            subtotal_items=subtotal_items,
            invoice_total=invoice_total,
            status="REQUIRES_HITL" if invoice_total is None else "VERIFIED",
            untrusted_prompt_envelope=envelope,
        )
