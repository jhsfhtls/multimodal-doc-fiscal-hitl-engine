# ADR-002: Matematica Fiscal DECIMAL(18,4) Zero-Float

- **Status:** Accepted
- **References:** `POP_B_180`, `POP_B_119`

## Context
IEEE 754 binary `float` introduces rounding drift in centavos, tax rates, and line-item reconciliations, breaking double-entry accounting and Suframa/NF-e tax audits.

## Decision
Use `decimal.Decimal` quantized to `DECIMAL(18,4)` with `ROUND_HALF_EVEN` for all monetary fields and rates. Explicitly reject binary `float` inputs (`FloatMonetaryViolationError`) across models, extractors, and API boundaries. Verify NF-e 44-digit access keys with exact Modulo-11 check digits.

## Consequences
- Zero centavo drift across item totals, taxes, discounts, and XML-vs-DANFE reconciliation.
- Every monetary mismatch `>= R$ 0.0001` is deterministically detected and routed to HITL.
