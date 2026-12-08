"""Anti-PDF-Bomb and Anti-Image-Bomb physical resource limits."""

from __future__ import annotations

import io
import warnings
from dataclasses import dataclass
from typing import Any

from PIL import Image
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from mdf_engine.shield.exceptions import DocumentBombError
from mdf_engine.shield.magic_bytes import AllowedMime


@dataclass(frozen=True, slots=True)
class BombLimits:
    """Hard physical limits enforced prior to Stage 1 inference."""

    max_file_bytes: int = 15 * 1024 * 1024
    max_pdf_pages: int = 25
    max_pdf_nesting_depth: int = 50
    max_image_pixels: int = 40_000_000


class BombGuard:
    """Rejects oversized files, deep PDF object graphs, and high-megapixel image bombs."""

    def __init__(self, limits: BombLimits | None = None) -> None:
        self._limits = limits or BombLimits()

    @property
    def limits(self) -> BombLimits:
        """Return configured physical safety limits."""
        return self._limits

    def validate(self, data: bytes, mime: AllowedMime) -> dict[str, int]:
        """Validate byte size and format-specific resource limits."""
        byte_size = len(data)
        if byte_size == 0 or byte_size > self._limits.max_file_bytes:
            raise DocumentBombError(
                f"Payload size {byte_size} bytes exceeds limit {self._limits.max_file_bytes}."
            )

        if mime == "application/pdf":
            return self._validate_pdf(data, byte_size)
        if mime in {"image/png", "image/jpeg", "image/tiff"}:
            return self._validate_image(data, byte_size)
        return {"byte_size": byte_size}

    def _validate_pdf(self, data: bytes, byte_size: int) -> dict[str, int]:
        try:
            reader = PdfReader(io.BytesIO(data), strict=False)
            page_count = len(reader.pages)
        except (PdfReadError, Exception) as exc:
            raise DocumentBombError(f"Malformed or unreadable PDF payload: {exc}") from exc

        if page_count > self._limits.max_pdf_pages:
            raise DocumentBombError(
                f"PDF page count {page_count} exceeds limit {self._limits.max_pdf_pages}."
            )

        depth = self._measure_object_depth(reader.trailer)
        if depth > self._limits.max_pdf_nesting_depth:
            raise DocumentBombError(
                f"PDF object nesting depth {depth} exceeds limit "
                f"{self._limits.max_pdf_nesting_depth}."
            )
        return {"byte_size": byte_size, "page_count": page_count, "nesting_depth": depth}

    def _measure_object_depth(self, root: Any) -> int:
        max_depth = 0
        stack: list[tuple[Any, int]] = [(root, 1)]
        visited: set[int] = set()
        limit = self._limits.max_pdf_nesting_depth
        while stack:
            node, depth = stack.pop()
            if depth > max_depth:
                max_depth = depth
            if depth > limit:
                return depth
            obj_id = id(node)
            if obj_id in visited:
                continue
            visited.add(obj_id)
            if isinstance(node, dict):
                for val in node.values():
                    stack.append((val, depth + 1))
            elif isinstance(node, list):
                for item in node:
                    stack.append((item, depth + 1))
        return max_depth

    def _validate_image(self, data: bytes, byte_size: int) -> dict[str, int]:
        prev_limit = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = self._limits.max_image_pixels
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data)) as img:
                    width, height = img.size
                    pixels = width * height
                    if pixels > self._limits.max_image_pixels:
                        raise DocumentBombError(
                            f"Image pixel area {pixels} exceeds limit "
                            f"{self._limits.max_image_pixels}."
                        )
                    img.verify()
        except DocumentBombError:
            raise
        except (Image.DecompressionBombError, Image.DecompressionBombWarning, Exception) as exc:
            raise DocumentBombError(f"Image bomb or corrupt image rejected: {exc}") from exc
        finally:
            Image.MAX_IMAGE_PIXELS = prev_limit
        return {"byte_size": byte_size, "pixels": pixels}
