"""IngestionSanitizer pipeline, antivirus hook, and untrusted XML wrapper."""

from __future__ import annotations

import hashlib
import re
import socket
import struct
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from mdf_engine.shield.bomb_guard import BombGuard, BombLimits
from mdf_engine.shield.exceptions import AntivirusRejectedError
from mdf_engine.shield.exif_stripper import ExifGpsStripper
from mdf_engine.shield.magic_bytes import AllowedMime, MagicByteGuard
from mdf_engine.shield.path_shield import ClientPathShield

_CLOSING_TAG_RE = re.compile(r"</\s*untrusted_document_content\s*>", re.IGNORECASE)


def wrap_untrusted_document_content(raw_text: str) -> str:
    """Wrap extracted document text in an escaped <untrusted_document_content> envelope."""
    escaped = _CLOSING_TAG_RE.sub("&lt;/untrusted_document_content&gt;", raw_text)
    return f"<untrusted_document_content>\n{escaped}\n</untrusted_document_content>"


class AntivirusScanner(Protocol):
    """Protocol for pre-model malware scanning hooks."""

    def scan(self, data: bytes) -> None:
        """Scan raw bytes and raise AntivirusRejectedError if unsafe."""


class NoOpAntivirusScanner:
    """Offline CI default scanner when clamd daemon is not configured."""

    def scan(self, data: bytes) -> None:
        """Accept payload without external daemon calls."""
        _ = data


class ClamdSocketScanner:
    """Opt-in fail-closed clamd INSTREAM scanner over TCP socket."""

    def __init__(self, host: str = "127.0.0.1", port: int = 3310, timeout: float = 5.0) -> None:
        self._host = host
        self._port = port
        self._timeout = timeout

    def scan(self, data: bytes) -> None:
        """Stream bytes to clamd INSTREAM and fail closed on threat or daemon failure."""
        try:
            with socket.create_connection((self._host, self._port), timeout=self._timeout) as sock:
                sock.sendall(b"zINSTREAM\x00")
                chunk_size = 65536
                for idx in range(0, len(data), chunk_size):
                    chunk = data[idx : idx + chunk_size]
                    sock.sendall(struct.pack("!I", len(chunk)) + chunk)
                sock.sendall(struct.pack("!I", 0))
                reply = sock.recv(4096).decode("utf-8", errors="replace").strip("\x00\r\n ")
        except OSError as exc:
            raise AntivirusRejectedError(f"clamd unreachable (fail-closed): {exc}") from exc

        if "FOUND" in reply or not reply.endswith("OK"):
            raise AntivirusRejectedError(f"clamd rejected payload: {reply}")


class SanitizedAsset(BaseModel):
    """Immutable sanitized document asset ready for Stage 1 perception."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    filename: str | None
    detected_mime: AllowedMime
    original_sha256: str
    sanitized_sha256: str
    byte_size: int
    stripped_metadata_keys: tuple[str, ...]
    content: bytes
    staged_path: str | None = None


class IngestionSanitizer:
    """Orchestrates MagicByteGuard, AV hook, BombGuard, ExifGpsStripper, and staging."""

    def __init__(
        self,
        path_shield: ClientPathShield | None = None,
        bomb_limits: BombLimits | None = None,
        antivirus: AntivirusScanner | None = None,
    ) -> None:
        self._path_shield = path_shield or ClientPathShield()
        self._bomb_guard = BombGuard(limits=bomb_limits)
        self._antivirus: AntivirusScanner = antivirus or NoOpAntivirusScanner()

    def sanitize(
        self,
        data: bytes,
        filename: str | None = None,
        persist_staging: bool = False,
    ) -> SanitizedAsset:
        """Validate, scan, strip metadata, and optionally stage sanitized bytes."""
        original_sha256 = hashlib.sha256(data).hexdigest()
        mime = MagicByteGuard.detect_and_validate(data, filename=filename)
        self._antivirus.scan(data)
        self._bomb_guard.validate(data, mime)
        clean_bytes, stripped_keys = ExifGpsStripper.strip(data, mime)
        sanitized_sha256 = hashlib.sha256(clean_bytes).hexdigest()

        staged_path: str | None = None
        if persist_staging:
            ext = mime.split("/")[-1]
            target_name = filename or f"{sanitized_sha256[:16]}.{ext}"
            staged_path = str(self._path_shield.stage_bytes(target_name, clean_bytes))

        return SanitizedAsset(
            filename=filename,
            detected_mime=mime,
            original_sha256=original_sha256,
            sanitized_sha256=sanitized_sha256,
            byte_size=len(clean_bytes),
            stripped_metadata_keys=tuple(stripped_keys),
            content=clean_bytes,
            staged_path=staged_path,
        )
