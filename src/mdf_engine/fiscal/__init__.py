"""Stage 2 structured fiscal extraction and DECIMAL(18,4) algebraic verification."""

from mdf_engine.fiscal.decimal_utils import (
    DECIMAL_SCALE,
    MAX_ABS_DECIMAL,
    ZERO,
    to_fiscal_decimal,
    to_optional_fiscal_decimal,
)
from mdf_engine.fiscal.exceptions import FiscalError, FloatMonetaryViolationError
from mdf_engine.fiscal.extractor import StructuredFiscalExtractor
from mdf_engine.fiscal.mod11 import (
    ParsedAccessKey,
    compute_nfe_mod11_check_digit,
    validate_nfe_access_key,
)
from mdf_engine.fiscal.models import (
    AlgebraicCheckResult,
    DocumentType,
    ExtractedFiscalDocument,
    FieldEvidenceSpan,
    FieldStatus,
    FiscalLineItem,
    SuframaStatus,
    SuframaZfmAudit,
    XmlPdfReconciliationResult,
)
from mdf_engine.fiscal.verifier import AlgebraicFiscalVerifier

__all__ = [
    "DECIMAL_SCALE",
    "MAX_ABS_DECIMAL",
    "ZERO",
    "AlgebraicCheckResult",
    "AlgebraicFiscalVerifier",
    "DocumentType",
    "ExtractedFiscalDocument",
    "FieldEvidenceSpan",
    "FieldStatus",
    "FiscalError",
    "FiscalLineItem",
    "FloatMonetaryViolationError",
    "ParsedAccessKey",
    "StructuredFiscalExtractor",
    "SuframaStatus",
    "SuframaZfmAudit",
    "XmlPdfReconciliationResult",
    "compute_nfe_mod11_check_digit",
    "to_fiscal_decimal",
    "to_optional_fiscal_decimal",
    "validate_nfe_access_key",
]
