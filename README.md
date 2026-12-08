# multimodal-doc-fiscal-hitl-engine

> **Zero-Hallucination Multimodal Document & Fiscal Audit Engine:** Pre-model EXIF/GPS stripping, decoupled 2-stage perception/verification, `DECIMAL(18,4)` Modulo-11 algebraic proofs, durable `SQLite WAL` HITL review queue (`SHA-256` hash-chain), and an offline degraded-document evaluation harness (`USD 0.00` default).

> **Stateless Open-Core Guarantee:** Zero real client PII, zero real tax invoices, and zero secrets are stored in this repository. Runtime state stays outside the repository under `~/.mdf-engine/` via strict path-boundary isolation.

---

## 1. Architecture & Pipeline Flow

```mermaid
flowchart LR
    RAW["Raw PDF / Image / XML"] --> SHD["Zero-Trust Ingestion Shield (Magic-Byte, EXIF Strip, clamd)"]
    SHD --> PER["Stage 1 Perception OCR (Coordinate OcrTextBlocks)"]
    PER --> FIS["Stage 2 DECIMAL(18,4) Modulo-11 Fiscal Proof (NF-e / PIN)"]
    FIS --> HITL["SQLite WAL HITL Queue (SHA-256 Chain + FieldEvidenceSpan)"]
    HITL --> IFACE["SDK MultimodalFiscalEngine | CLI mdf | FastAPI | MCP mdf-mcp"]
```

### Core Capabilities

1. **Zero-Trust Ingestion Shield (`mdf_engine.shield`):** Magic-byte inspection (`PDF`, `PNG`, `JPEG`, `TIFF`, anti-XXE `XML`), anti-bomb limits (`<= 15 MB`, `<= 25` PDF pages, `<= 40 MP`), 100% in-memory EXIF/GPS/XMP removal, fail-closed `clamd` hook, and `<untrusted_document_content>` isolation.
2. **Stage 1 Perception (`mdf_engine.perception`):** Pluggable `PerceptionOcrAdapter` returning coordinate `OcrTextBlock` items (`DeterministicFixtureOcr` offline CI default at `USD 0.0000` + `VisionRouterAdapter` for multi-tier vision model routing).
3. **Stage 2 Fiscal Verification (`mdf_engine.fiscal`):** Strict `DECIMAL(18,4)` (`ROUND_HALF_EVEN`) rejecting binary `float`, 44-digit NF-e Modulo-11 validation, XML-vs-DANFE PDF cross-check, and ZFM/Suframa PIN 120-day rules.
4. **Zero-Hallucination & HITL (`mdf_engine.hitl`):** Low-confidence or occluded fields receive `None` + `FieldEvidenceSpan` and enqueue into `SQLite WAL` (`SHA-256` hash-chain) with mandatory algebraic re-verification before releasing `GoldFiscalRecord`.

---

## 2. Quickstart & Standardized Interfaces (`SDK == CLI == REST == MCP`)

```bash
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest -v --cov=mdf_engine --cov-fail-under=90
```

- **Python SDK:** `MultimodalFiscalEngine().ingest(raw_bytes, filename="danfe.pdf")`
- **CLI (`mdf`):** `mdf eval --json` | `mdf ingest danfe.pdf` | `mdf hitl list` | `mdf hitl verify-chain`
- **REST API (`127.0.0.1:8050`):** `uvicorn mdf_engine.api.app:create_app --factory --host 127.0.0.1 --port 8050`
- **MCP Server (`stdio`):** `mdf-mcp` (wraps tool outputs in `<untrusted_data>` and rejects nested `float` with `-32602`)

---

## 3. Repository Map

| Path | Purpose |
| :--- | :--- |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) & [`docs/adr/`](docs/adr/) | Architecture specification and Architecture Decision Records |
| [`catalog/`](catalog/) | Declarative fiscal validation rules and evaluation harness definitions |
| [`src/mdf_engine/`](src/mdf_engine/) | Core engine (`shield`, `perception`, `fiscal`, `hitl`, SDK, CLI, FastAPI, `mdf-mcp`) |
| [`scripts/`](scripts/) & [`tests/`](tests/) | Environment bootstrap utilities and offline verification `pytest` suite |
