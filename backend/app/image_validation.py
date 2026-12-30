"""Strict in-memory image upload validation and sanitization.

Uploaded images are validated and decoded strictly in memory and never written to disk.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from fastapi import UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import Settings
from app.security import AppError

ALLOWED_MIME_TYPES: frozenset[str] = frozenset({"image/jpeg", "image/png"})
_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_READ_CHUNK_BYTES = 64 * 1024


@dataclass(frozen=True)
class ValidatedImage:
    image: Image.Image
    format_name: str
    width: int
    height: int


def _detect_magic_format(data: bytes) -> str | None:
    if data.startswith(_JPEG_MAGIC):
        return "JPEG"
    if data.startswith(_PNG_MAGIC):
        return "PNG"
    return None


async def read_and_validate_upload(upload: UploadFile, settings: Settings) -> ValidatedImage:
    """Validate content type, byte size, magic bytes, dimensions, and full image decode."""
    declared_type = (upload.content_type or "").split(";")[0].strip().lower()
    if declared_type not in ALLOWED_MIME_TYPES:
        raise AppError(
            status_code=415,
            error_code="unsupported_media_type",
            message="Only JPEG and PNG images are supported.",
        )

    chunks: list[bytes] = []
    total_bytes = 0
    max_bytes = settings.max_upload_bytes
    while True:
        chunk = await upload.read(_READ_CHUNK_BYTES)
        if not chunk:
            break
        total_bytes += len(chunk)
        if total_bytes > max_bytes:
            limit_mb = max_bytes / (1024 * 1024)
            raise AppError(
                status_code=413,
                error_code="file_too_large",
                message=f"Image exceeds the maximum allowed size of {limit_mb:.1f} MB.",
            )
        chunks.append(chunk)

    raw_bytes = b"".join(chunks)
    if not raw_bytes:
        raise AppError(
            status_code=400,
            error_code="empty_file",
            message="The uploaded file is empty. Please choose a JPEG or PNG photo.",
        )

    magic_format = _detect_magic_format(raw_bytes)
    expected_format = "JPEG" if declared_type == "image/jpeg" else "PNG"
    if magic_format != expected_format:
        raise AppError(
            status_code=400,
            error_code="invalid_image_signature",
            message="The uploaded file does not match a valid JPEG or PNG image.",
        )

    previous_max_pixels = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = settings.max_image_pixels
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            if img.format != expected_format:
                raise AppError(
                    status_code=400,
                    error_code="invalid_image_format",
                    message="Image format could not be verified as JPEG or PNG.",
                )

            if getattr(img, "is_animated", False) or getattr(img, "n_frames", 1) > 1:
                raise AppError(
                    status_code=400,
                    error_code="animated_image_not_supported",
                    message="Animated images are not supported. Upload a single still photo.",
                )

            width, height = img.size
            if (
                width < settings.min_image_dimension
                or height < settings.min_image_dimension
            ):
                raise AppError(
                    status_code=400,
                    error_code="image_too_small",
                    message=(
                        f"Image is too small. Please upload a photo at least "
                        f"{settings.min_image_dimension}×{settings.min_image_dimension} pixels."
                    ),
                )
            if (
                width > settings.max_image_dimension
                or height > settings.max_image_dimension
                or width * height > settings.max_image_pixels
            ):
                raise AppError(
                    status_code=400,
                    error_code="image_dimensions_too_large",
                    message="Image resolution is too large. Please resize and try again.",
                )

            # Force full decode to catch truncated or malformed payloads.
            img.load()
            # Apply EXIF orientation in memory and drop metadata by building a fresh RGB image.
            transposed = ImageOps.exif_transpose(img)
            clean_rgb = transposed.convert("RGB").copy()
            final_width, final_height = clean_rgb.size
    except AppError:
        raise
    except Image.DecompressionBombError as exc:
        raise AppError(
            status_code=400,
            error_code="image_dimensions_too_large",
            message="Image dimensions exceed safety limits.",
        ) from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise AppError(
            status_code=400,
            error_code="malformed_image",
            message="Could not read that image. Please upload a valid, uncorrupted JPEG or PNG.",
        ) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous_max_pixels
        del raw_bytes
        chunks.clear()

    return ValidatedImage(
        image=clean_rgb,
        format_name=expected_format,
        width=final_width,
        height=final_height,
    )
