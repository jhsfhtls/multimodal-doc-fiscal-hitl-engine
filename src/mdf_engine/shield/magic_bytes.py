"""Binary magic-byte validation and extension anti-spoofing guard."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Literal

from mdf_engine.shield.exceptions import MimeSpoofingDetectedError

AllowedMime = Literal[
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/tiff",
    "application/xml",
]

_BINARY_SIGNATURES: tuple[tuple[bytes, AllowedMime], ...] = (
    (b"%PDF-", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"II*\x00", "image/tiff"),
    (b"MM\x00*", "image/tiff"),
)

_EXTENSION_MIME_MAP: dict[str, AllowedMime] = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".xml": "application/xml",
}

_FORBIDDEN_XML_DECL = re.compile(r"<!\s*(DOCTYPE|ENTITY)\b", re.IGNORECASE)


class MagicByteGuard:
    """Validates actual file headers in memory and rejects MIME/extension spoofing."""

    @classmethod
    def detect_and_validate(
        cls,
        data: bytes,
        filename: str | None = None,
    ) -> AllowedMime:
        """Inspect binary buffer magic bytes and cross-check filename extension."""
        if not data:
            raise MimeSpoofingDetectedError("Empty payload cannot be ingested.")

        detected: AllowedMime | None = None
        for prefix, mime in _BINARY_SIGNATURES:
            if data.startswith(prefix):
                detected = mime
                break

        if detected is None and cls._is_safe_xml(data):
            detected = "application/xml"

        if detected is None:
            raise MimeSpoofingDetectedError(
                "Unsupported or spoofed file signature (magic bytes check failed)."
            )

        if filename is not None:
            suffix = Path(filename).suffix.lower()
            if suffix:
                expected = _EXTENSION_MIME_MAP.get(suffix)
                if expected != detected:
                    raise MimeSpoofingDetectedError(
                        f"Extension '{suffix}' does not match binary signature '{detected}'."
                    )

        return detected

    @staticmethod
    def _is_safe_xml(data: bytes) -> bool:
        """Verify payload is well-formed UTF-8 XML without DOCTYPE/ENTITY (anti-XXE)."""
        try:
            text = data.decode("utf-8-sig").lstrip()
        except UnicodeDecodeError:
            return False

        if not text.startswith("<"):
            return False
        if _FORBIDDEN_XML_DECL.search(text):
            raise MimeSpoofingDetectedError(
                "Forbidden DTD/ENTITY declaration detected in XML payload (XXE blocked)."
            )
        try:
            ET.fromstring(text)  # noqa: S314 - DOCTYPE/ENTITY explicitly rejected above
        except ET.ParseError:
            return False
        return True
