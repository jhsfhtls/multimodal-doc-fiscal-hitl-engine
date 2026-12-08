"""Deterministic in-memory EXIF, GPS, IPTC, and XMP metadata removal."""

from __future__ import annotations

import io

from PIL import ExifTags, Image

from mdf_engine.shield.magic_bytes import AllowedMime

_PIL_FORMAT_BY_MIME: dict[str, str] = {
    "image/png": "PNG",
    "image/jpeg": "JPEG",
    "image/tiff": "TIFF",
}

_GPS_IFD_TAG = 0x8825


class ExifGpsStripper:
    """Re-encodes image pixel buffers from raw bytes, stripping 100% of metadata."""

    @classmethod
    def strip(cls, data: bytes, mime: AllowedMime) -> tuple[bytes, list[str]]:
        """Strip all EXIF/GPS/IPTC/XMP/info metadata from supported image formats."""
        target_format = _PIL_FORMAT_BY_MIME.get(mime)
        if target_format is None:
            return data, []

        with Image.open(io.BytesIO(data)) as src:
            stripped_keys = cls._collect_metadata_keys(src)
            normalized = cls._normalize_mode(src, target_format)
            clean = Image.frombytes(normalized.mode, normalized.size, normalized.tobytes())
            out = io.BytesIO()
            save_kwargs: dict[str, object] = {"format": target_format}
            if target_format == "JPEG":
                save_kwargs["quality"] = 95
            clean.save(out, **save_kwargs)  # type: ignore[arg-type]
            return out.getvalue(), stripped_keys

    @staticmethod
    def _normalize_mode(img: Image.Image, target_format: str) -> Image.Image:
        if target_format == "JPEG" and img.mode not in {"RGB", "L"}:
            return img.convert("RGB")
        if img.mode == "P":
            return img.convert("RGBA")
        return img

    @staticmethod
    def _collect_metadata_keys(img: Image.Image) -> list[str]:
        keys: set[str] = {str(k) for k in img.info}
        exif = img.getexif()
        for tag_id in exif:
            name = ExifTags.TAGS.get(tag_id, f"EXIF_{tag_id}")
            keys.add(str(name))
        gps_ifd = exif.get_ifd(_GPS_IFD_TAG)
        for gps_tag_id in gps_ifd:
            gps_name = ExifTags.GPSTAGS.get(gps_tag_id, f"GPS_{gps_tag_id}")
            keys.add(f"GPS:{gps_name}")
        return sorted(keys)
