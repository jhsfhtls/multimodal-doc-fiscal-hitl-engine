# ADR-003: Invariante Alucinacao Zero e Fila HITL Duravel (SQLite WAL Hash-Chain)

- **Status:** Accepted
- **References:** `POP_T_173`, `POP_T_190`, `POP_T_192`

## Context
Guessing illegible digits on blurred, skewed, or stamped documents silently corrupts ERP ledgers. Blocking worker threads waiting for human input breaks throughput and durability.

## Decision
Enforce fail-closed extraction: any field with `confidence < threshold`, illegible occlusion, or algebraic delta `!= Decimal("0.0000")` is set to `None` (`status="REQUIRES_HITL"`) with a `FieldEvidenceSpan` (`page`, `bbox`, `raw_ocr_candidates`). Tasks persist asynchronously in `~/.mdf-engine/hitl/review_queue.db` (`SQLite WAL`, `BEGIN IMMEDIATE`) using a `SHA-256` hash-chain (`entry_hash = SHA256(canonical_payload || prev_hash)`). Human corrections must pass `AlgebraicFiscalVerifier` before final release.

## Consequences
- `MonetaryHallucinationRate == 0.0%` by construction.
- Full tamper-evident audit trail for every human override.
