"""Deterministic AlgebraicFiscalVerifier (DECIMAL 18,4, Mod-11, XML vs PDF, POP_B_119)."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

from mdf_engine.fiscal.decimal_utils import DECIMAL_SCALE, ZERO
from mdf_engine.fiscal.mod11 import validate_nfe_access_key
from mdf_engine.fiscal.models import (
    AlgebraicCheckResult,
    ExtractedFiscalDocument,
    SuframaStatus,
    SuframaZfmAudit,
    XmlPdfReconciliationResult,
)


class AlgebraicFiscalVerifier:
    """Executes zero-tolerance DECIMAL(18,4) algebraic and regulatory proofs."""

    def verify(
        self,
        doc: ExtractedFiscalDocument,
        reference_date: date | None = None,
    ) -> AlgebraicCheckResult:
        """Verify line items, invoice total, Mod-11 key, header consistency, and POP_B_119."""
        discrepancies: list[str] = []

        if doc.status == "REQUIRES_HITL" or doc.evidence_spans:
            discrepancies.append("Document contains low-confidence or illegible fields for HITL.")

        items_sum = ZERO
        for item in doc.items:
            expected_line = (item.quantity * item.unit_price - item.discount).quantize(
                DECIMAL_SCALE, rounding=ROUND_HALF_EVEN
            )
            if expected_line != item.line_total:
                discrepancies.append(
                    f"Item {item.item_number} delta: expected {expected_line}, "
                    f"got {item.line_total}."
                )
            items_sum = (items_sum + item.line_total).quantize(
                DECIMAL_SCALE, rounding=ROUND_HALF_EVEN
            )

        if doc.subtotal_items is None:
            items_subtotal_delta = ZERO
            discrepancies.append("Missing subtotal_items (cannot reconcile items sum).")
        else:
            items_subtotal_delta = (items_sum - doc.subtotal_items).quantize(
                DECIMAL_SCALE, rounding=ROUND_HALF_EVEN
            )
            if items_subtotal_delta != ZERO:
                discrepancies.append(f"Subtotal items delta != 0.0000: {items_subtotal_delta}.")

        if doc.subtotal_items is None or doc.invoice_total is None:
            invoice_total_delta = ZERO
            if doc.invoice_total is None:
                discrepancies.append("Missing invoice_total (requires HITL).")
        else:
            expected_total = (
                doc.subtotal_items
                + doc.freight
                + doc.insurance
                + doc.other_expenses
                + doc.ipi
                + doc.icms_st
                - doc.total_discounts
            ).quantize(DECIMAL_SCALE, rounding=ROUND_HALF_EVEN)
            invoice_total_delta = (expected_total - doc.invoice_total).quantize(
                DECIMAL_SCALE, rounding=ROUND_HALF_EVEN
            )
            if invoice_total_delta != ZERO:
                discrepancies.append(
                    f"Invoice total algebraic delta != 0.0000: {invoice_total_delta}."
                )

        access_key_valid, header_consistent = self._check_access_key(doc, discrepancies)
        suframa_status = self._evaluate_suframa(
            doc.suframa_zfm, doc.issue_date, reference_date or date.today(), discrepancies
        )

        return AlgebraicCheckResult(
            passed=len(discrepancies) == 0,
            items_subtotal_delta=items_subtotal_delta,
            invoice_total_delta=invoice_total_delta,
            access_key_valid=access_key_valid,
            header_key_consistent=header_consistent,
            suframa_status=suframa_status,
            discrepancies=tuple(discrepancies),
        )

    def reconcile_xml_vs_pdf(
        self,
        xml_doc: ExtractedFiscalDocument,
        pdf_doc: ExtractedFiscalDocument,
    ) -> XmlPdfReconciliationResult:
        """Cross-check NF-e XML ground truth against extracted DANFE PDF fields."""
        field_deltas: dict[str, str] = {}
        discrepancies: list[str] = []

        for field_name in ("access_key_44", "invoice_number", "issuer_cnpj", "recipient_cnpj"):
            x_val = getattr(xml_doc, field_name)
            p_val = getattr(pdf_doc, field_name)
            if x_val != p_val:
                field_deltas[field_name] = f"xml={x_val!r} vs pdf={p_val!r}"
                discrepancies.append(f"Mismatch on {field_name}: xml={x_val!r}, pdf={p_val!r}.")

        for dec_field in ("subtotal_items", "invoice_total"):
            x_dec: Decimal | None = getattr(xml_doc, dec_field)
            p_dec: Decimal | None = getattr(pdf_doc, dec_field)
            if x_dec is None or p_dec is None:
                field_deltas[dec_field] = f"xml={x_dec} vs pdf={p_dec}"
                discrepancies.append(f"Missing {dec_field} during XML-vs-PDF check.")
            else:
                delta = (x_dec - p_dec).quantize(DECIMAL_SCALE, rounding=ROUND_HALF_EVEN)
                if delta != ZERO:
                    field_deltas[dec_field] = str(delta)
                    discrepancies.append(f"Monetary delta on {dec_field}: {delta}.")

        return XmlPdfReconciliationResult(
            matched=len(discrepancies) == 0,
            field_deltas=field_deltas,
            discrepancies=tuple(discrepancies),
        )

    @staticmethod
    def _check_access_key(
        doc: ExtractedFiscalDocument,
        discrepancies: list[str],
    ) -> tuple[bool, bool]:
        if doc.document_type != "danfe_nfe":
            return True, True
        if not doc.access_key_44:
            discrepancies.append("Missing 44-digit NF-e access_key_44.")
            return False, False

        valid, parsed = validate_nfe_access_key(doc.access_key_44)
        if not valid or parsed is None:
            discrepancies.append("Invalid 44-digit NF-e access key (Mod-11 or structure failed).")
            return False, False

        consistent = True
        if doc.issuer_cnpj and doc.issuer_cnpj != parsed.issuer_cnpj:
            consistent = False
            discrepancies.append("Issuer CNPJ does not match NF-e access key.")
        if doc.series and doc.series.isdigit() and int(doc.series) != int(parsed.series):
            consistent = False
            discrepancies.append("Invoice series does not match NF-e access key.")
        if (
            doc.invoice_number
            and doc.invoice_number.isdigit()
            and int(doc.invoice_number) != int(parsed.invoice_number)
        ):
            consistent = False
            discrepancies.append("Invoice number does not match NF-e access key.")
        return True, consistent

    @staticmethod
    def _evaluate_suframa(
        audit: SuframaZfmAudit | None,
        issue_date: date | None,
        ref_date: date,
        discrepancies: list[str],
    ) -> SuframaStatus:
        if audit is None:
            return "NOT_APPLICABLE"
        has_incentive = (
            audit.is_zfm_applicable
            or audit.icms_desonerado > ZERO
            or audit.ipi_isento > ZERO
            or audit.pis_cofins_desonerado > ZERO
        )
        if not has_incentive:
            return "NOT_APPLICABLE"
        if not audit.pin_protocol:
            discrepancies.append("ZFM/Suframa tax exemption present without PIN protocol.")
            return "MISSING_PIN"
        if issue_date is None:
            return "WITHIN_WINDOW"
        elapsed_days = (ref_date - issue_date).days
        if elapsed_days > 120:
            discrepancies.append(
                f"POP_B_119 120-day internment deadline exceeded ({elapsed_days}d)."
            )
            return "EXPIRED_120D"
        if elapsed_days >= 90:
            return "CRITICAL_90D"
        if elapsed_days > 60:
            return "WARNING_60D"
        return "WITHIN_WINDOW"
