"""Typed exceptions for the ingestion shield layer."""


class ShieldError(Exception):
    """Base exception for all Zero-Trust ingestion shield failures."""


class MimeSpoofingDetectedError(ShieldError):
    """Raised when binary magic bytes fail validation or mismatch file extension."""


class DocumentBombError(ShieldError):
    """Raised when a document violates size, page, nesting, or pixel limits."""


class UnsafeClientPathError(ShieldError):
    """Raised when a path targets protected Open-Core or C.O.R.E. repositories."""


class AntivirusRejectedError(ShieldError):
    """Raised when the configured antivirus scanner rejects or cannot verify input."""
