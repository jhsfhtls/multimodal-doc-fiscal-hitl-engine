# ADR-001: Pipeline Desacoplado em 2 Estagios (Zero-RAG / Zero-Fine-Tuning)

- **Status:** Accepted
- **References:** `POP_T_158`, `POP_T_167`, `POP_T_192`

## Context
Coupling visual perception (OCR/Vision) and fiscal rule reasoning inside a single monolithic prompt blocks independent model routing by cost/latency (`T1`/`T2`), degrades deterministic testability, and invites hallucinated digits on noisy scans.

## Decision
Separate the pipeline into two strict typed stages:
1. **Stage 1 (`PerceptionOcrAdapter`):** produces `OcrTextBlock` items with coordinates (`bbox`) and per-region `confidence`, defaulting to `DeterministicFixtureOcr` (`USD 0.00`) in offline CI.
2. **Stage 2 (`StructuredFiscalExtractor` + `AlgebraicFiscalVerifier`):** maps sanitized text blocks into closed Pydantic v2 contracts and runs deterministic algebraic verification. No RAG or fine-tuning is used where deterministic arithmetic provides 100% precision.

## Consequences
- Vision/OCR providers can be swapped or cost-routed without changing fiscal contracts.
- Stage 2 can be verified independently with property-based tests and synthetic degraded fixtures.
