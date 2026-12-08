# Architecture (`SPEC v1.0`)

```mermaid
flowchart TD
    DOC["PDF / Image / XML Input"] --> SAN["IngestionSanitizer (Magic Bytes + EXIF/GPS Zero + Anti-Bomb)"]
    SAN --> STG1["Stage 1: PerceptionOcrAdapter (BBoxes + Confidence + Telemetry)"]
    STG1 --> STG2["Stage 2: StructuredFiscalExtractor (<untrusted_document_content> + Pydantic v2)"]
    STG2 --> ALG{"AlgebraicFiscalVerifier (DECIMAL 18,4 + Mod-11 + Confidence Gate)"}
    ALG -- "100% Verified" --> GOLD["Signed GoldFiscalRecord"]
    ALG -- "Illegible or Delta != 0.0000" --> HITL["HitlReviewQueue (SQLite WAL + SHA-256 Hash-Chain)"]
    HITL -- "Human Correction + Re-Verification" --> GOLD
    GOLD --> IFACES["MultimodalFiscalEngine (SDK = CLI mdf = FastAPI 127.0.0.1:8050 = mdf-mcp)"]
```

## Module Map

- `src/mdf_engine/shield/` — `ClientPathShield`, `MagicByteGuard`, `BombGuard`, `ExifGpsStripper`, `IngestionSanitizer`.
- `src/mdf_engine/perception/` — `PerceptionOcrAdapter`, `DeterministicFixtureOcr`, `VisionRouterAdapter`, `TelemetryLogger`.
- `src/mdf_engine/fiscal/` — `StructuredFiscalExtractor`, `AlgebraicFiscalVerifier`, `decimal_utils`, `mod11`.
- `src/mdf_engine/hitl/` — `HitlReviewQueue` (`SQLite WAL`, `BEGIN IMMEDIATE`, `SHA-256` hash-chain).
- `src/mdf_engine/evals/` — `DegradedDocEvalSuite` (`>= 40` degraded cases, `core/scripts/evals/engine.py` JSON export).
- `src/mdf_engine/sdk.py`, `cli.py`, `api/app.py`, `mcp/server.py` — 4-interface parity layer.
