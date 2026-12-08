# ADR-005: Arquitetura Stateless e ClientPathShield (POP_T_154)

- **Status:** Accepted
- **References:** `POP_T_154`, `POP_B_180`

## Context
Open-Core repositories must remain 100% free of real client PII, real tax invoices, and credentials while still allowing local execution on real documents stored outside the public repository.

## Decision
`ClientPathShield` blocks writing staging artifacts, HITL queues, telemetry, or outputs inside the engine repository or `../core`. Runtime state defaults exclusively to `~/.mdf-engine/` (or an explicit safe external directory). Public fixtures and synthetic generators (`seed=42`) use strictly invalid tax IDs marked `SYNTHETIC_INVALID`.

## Consequences
- Zero risk of committing client PII or secrets into public Open-Core history.
