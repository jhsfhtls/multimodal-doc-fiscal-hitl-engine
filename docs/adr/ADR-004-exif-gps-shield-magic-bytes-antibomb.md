# ADR-004: EXIF/GPS Shield, Magic Bytes e Anti-Bomb Pre-Modelo

- **Status:** Accepted
- **References:** `POP_T_175`, `POP_T_195`

## Context
Field-captured document photos carry sensitive EXIF/GPS coordinates (LGPD), files can spoof extensions (`MIME spoofing`), compressed payloads can trigger decompression/image bombs or XXE, and footers can embed visual prompt injections.

## Decision
All uploads pass through `IngestionSanitizer` before touching staging or Stage 1:
1. `MagicByteGuard` validates real binary headers (`PDF`, `PNG`, `JPEG`, `TIFF`, safe `XML` without `<!DOCTYPE`/`<!ENTITY`).
2. `AntivirusScanner` hook (`NoOpAntivirusScanner` default offline, `ClamdSocketScanner` opt-in fail-closed).
3. `BombGuard` enforces byte size (`<= 15 MB`), PDF page count (`<= 25`) & nesting depth, and image pixel area (`<= 40 MP`).
4. `ExifGpsStripper` re-encodes images in memory from raw pixel data, removing 100% of EXIF/GPS/IPTC/XMP tags.
5. Extracted text is enclosed in `<untrusted_document_content>` with closing-tag escaping.

## Consequences
- Zero GPS/EXIF leakage and deterministic DoS/spoofing rejection prior to model inference.
