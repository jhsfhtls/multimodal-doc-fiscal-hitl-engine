"""Exact DECIMAL(18,4) ROUND_HALF_EVEN helpers prohibiting IEEE 754 float."""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

from mdf_engine.fiscal.exceptions import FloatMonetaryViolationError

DECIMAL_SCALE = Decimal("0.0001")
ZERO = Decimal("0.0000")
MAX_ABS_DECIMAL = Decimal("99999999999999.9999")


def to_fiscal_decimal(value: object) -> Decimal:
    """Coerce int, str, or Decimal into DECIMAL(18,4), rejecting binary float/bool."""
    if isinstance(value, (float, bool)):
        raise FloatMonetaryViolationError(
            f"Binary float/bool is prohibited in fiscal arithmetic: {value!r}"
        )
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, str)):
        raw = value.strip() if isinstance(value, str) else value
        if isinstance(raw, str):
            raw = raw.replace(" ", "")
        try:
            dec = Decimal(raw)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid fiscal decimal literal: {value!r}") from exc
    else:
        raise TypeError(f"Unsupported monetary type {type(value).__name__}; expected Decimal/str.")

    if not dec.is_finite():
        raise ValueError(f"Non-finite monetary value is prohibited: {value!r}")
    quantized = dec.quantize(DECIMAL_SCALE, rounding=ROUND_HALF_EVEN)
    if abs(quantized) > MAX_ABS_DECIMAL:
        raise ValueError(f"Value {quantized} exceeds DECIMAL(18,4) bounds.")
    return quantized


def to_optional_fiscal_decimal(value: object) -> Decimal | None:
    """Coerce optional monetary input while rejecting float/bool."""
    if value is None:
        return None
    return to_fiscal_decimal(value)
