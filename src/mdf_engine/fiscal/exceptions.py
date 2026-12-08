"""Typed exceptions for Stage 2 fiscal extraction and algebraic verification."""


class FiscalError(Exception):
    """Base exception for Stage 2 fiscal domain errors."""


class FloatMonetaryViolationError(FiscalError, ValueError):
    """Raised when a binary float or bool is passed to a monetary or rate field."""
