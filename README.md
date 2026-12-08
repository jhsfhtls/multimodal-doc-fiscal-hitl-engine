# multimodal-doc-fiscal-hitl-engine

**Zero-Hallucination Multimodal Document & Fiscal Audit Engine** with pre-model EXIF/GPS stripping, decoupled 2-stage perception/verification, `DECIMAL(18,4)` Modulo-11 algebraic proofs, durable SQLite WAL HITL review queue (`SHA-256` hash-chain), and an offline degraded-document evaluation harness (`USD 0.00`).

> **Stateless Open-Core:** Zero real client PII, zero real tax invoices, and zero secrets are stored in this repository. Runtime state lives exclusively under `~/.mdf-engine/` via `ClientPathShield`.

## Architecture Overview

1. **Zero-Trust Ingestion Shield (`mdf_engine.shield`):** Magic-byte inspection (`PDF`, `PNG`, `JPEG`, `TIFF`, anti-XXE `XML`), anti-bomb limits (`<= 15 MB`, `<= 25` PDF pages, `<= 40 MP`), 100% in-memory EXIF/GPS/XMP removal, fail-closed `clamd` hook, and `<untrusted_document_content>` isolation.
2. **Stage 1 Perception (`mdf_engine.perception`):** Pluggable `PerceptionOcrAdapter` returning coordinate `OcrTextBlock`s (`DeterministicFixtureOcr` offline CI default at `USD 0.0000` + `VisionRouterAdapter` for `T1 -> T2` routing).
3. **Stage 2 Fiscal Verification (`mdf_engine.fiscal`):** Strict `DECIMAL(18,4)` (`ROUND_HALF_EVEN`) rejecting `float`, 44-digit NF-e Modulo-11 validation, XML-vs-DANFE PDF cross-check, and ZFM/Suframa PIN 120-day rules.
4. **Zero-Hallucination & HITL (`mdf_engine.hitl`):** Low-confidence or occluded fields receive `None` + `FieldEvidenceSpan` and enqueue into `SQLite WAL` (`SHA-256` hash-chain) with mandatory algebraic re-verification before releasing `GoldFiscalRecord`.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/adr/](docs/adr/).

## Quickstart (4-Interface Parity)

```bash
uv venv .venv --python 3.12
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"
pytest -v --cov=mdf_engine --cov-fail-under=90
```

- **Python SDK:** `MultimodalFiscalEngine().ingest(raw_bytes, filename="danfe.pdf")`
- **CLI (`mdf`):** `mdf eval --json` | `mdf ingest danfe.pdf` | `mdf hitl list` | `mdf hitl verify-chain`
- **REST API (`127.0.0.1:8050`):** `uvicorn mdf_engine.api.app:create_app --factory --host 127.0.0.1 --port 8050`
- **MCP Server (`stdio`):** `mdf-mcp` (wraps tool outputs in `<untrusted_data>` and rejects nested `float` with `-32602`)
