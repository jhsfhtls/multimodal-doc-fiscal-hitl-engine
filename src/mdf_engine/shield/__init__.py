"""Zero-Trust ingestion sanitization and POP_T_154 path shielding."""

from mdf_engine.shield.bomb_guard import BombGuard, BombLimits
from mdf_engine.shield.exceptions import (
    AntivirusRejectedError,
    DocumentBombError,
    MimeSpoofingDetectedError,
    ShieldError,
    UnsafeClientPathError,
)
from mdf_engine.shield.exif_stripper import ExifGpsStripper
from mdf_engine.shield.magic_bytes import AllowedMime, MagicByteGuard
from mdf_engine.shield.path_shield import ClientPathShield
from mdf_engine.shield.sanitizer import (
    AntivirusScanner,
    ClamdSocketScanner,
    IngestionSanitizer,
    NoOpAntivirusScanner,
    SanitizedAsset,
    wrap_untrusted_document_content,
)

__all__ = [
    "AllowedMime",
    "AntivirusRejectedError",
    "AntivirusScanner",
    "BombGuard",
    "BombLimits",
    "ClamdSocketScanner",
    "ClientPathShield",
    "DocumentBombError",
    "ExifGpsStripper",
    "IngestionSanitizer",
    "MagicByteGuard",
    "MimeSpoofingDetectedError",
    "NoOpAntivirusScanner",
    "SanitizedAsset",
    "ShieldError",
    "UnsafeClientPathError",
    "wrap_untrusted_document_content",
]
