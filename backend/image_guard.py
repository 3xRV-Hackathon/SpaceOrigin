"""Pillow-based image sanitization, EXIF auto-rotation, downscaling, and blank/corruption guard."""

from __future__ import annotations

import io
from typing import Any

from PIL import Image, ImageOps, ImageStat, UnidentifiedImageError

MAX_IMAGE_BYTES = 15 * 1024 * 1024  # 15 MB
MAX_DIMENSION_PX = 1600
JPEG_QUALITY = 85
MIN_PIXEL_STDDEV = 2.0


class InvalidImageError(ValueError):
    """Raised when an uploaded file is empty, oversized, blank, or not a valid image."""


def sanitize_uploaded_image(
    raw_bytes: bytes,
    max_bytes: int = MAX_IMAGE_BYTES,
    max_dim: int = MAX_DIMENSION_PX,
) -> tuple[bytes, str, dict[str, Any]]:
    """Validate, EXIF-orient, RGB-convert, resize, and JPEG-compress an uploaded bill/meter image."""
    if not raw_bytes:
        raise InvalidImageError("Uploaded file is empty. Please upload a valid JPG, PNG, or WEBP photo.")
    if len(raw_bytes) > max_bytes:
        raise InvalidImageError(
            f"Uploaded file exceeds the {max_bytes // (1024 * 1024)} MB maximum size limit."
        )

    # Allow clean PDF passthrough for BESCOM portal PDF downloads.
    if raw_bytes.lstrip().startswith(b"%PDF-"):
        return (
            raw_bytes,
            "application/pdf",
            {
                "original_bytes": len(raw_bytes),
                "sanitized_bytes": len(raw_bytes),
                "passthru": "pdf",
            },
        )

    try:
        with Image.open(io.BytesIO(raw_bytes)) as opened:
            opened.load()
            transposed = ImageOps.exif_transpose(opened)

            # Reject blank / single-color wall or empty white/black screenshots.
            gray = transposed.convert("L")
            stddev = float(ImageStat.Stat(gray).stddev[0])
            if stddev < MIN_PIXEL_STDDEV:
                raise InvalidImageError(
                    "Uploaded image appears blank or solid-colored and cannot be read."
                )

            # Composite alpha channels onto clean white paper background before JPEG encoding.
            if transposed.mode in ("RGBA", "LA") or (
                transposed.mode == "P" and "transparency" in transposed.info
            ):
                rgba = transposed.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[3])
                rgb = bg
            elif transposed.mode != "RGB":
                rgb = transposed.convert("RGB")
            else:
                rgb = transposed.copy()

            if max(rgb.size) > max_dim:
                rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

            out_buf = io.BytesIO()
            rgb.save(out_buf, format="JPEG", quality=JPEG_QUALITY, optimize=True)
            sanitized_bytes = out_buf.getvalue()
            w, h = rgb.size
    except InvalidImageError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise InvalidImageError(
            "Please upload a valid JPG, PNG, or WEBP photo (max 15 MB)."
        ) from exc

    return (
        sanitized_bytes,
        "image/jpeg",
        {
            "original_bytes": len(raw_bytes),
            "sanitized_bytes": len(sanitized_bytes),
            "width": w,
            "height": h,
        },
    )
