"""Pillow-based image preprocessing: EXIF normalization, smart scaling, contrast & sharpen."""

import io
from dataclasses import dataclass

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from app.modules.rag.exceptions import DocumentValidationError

_MAX_IMAGE_EDGE = 2400
_MIN_READABLE_SHORT_EDGE = 960


@dataclass(frozen=True, slots=True)
class PreprocessedImage:
    """Normalized PNG bytes and original image geometry metadata."""

    png_bytes: bytes
    width: int
    height: int
    was_resized: bool
    warnings: list[str]


def preprocess_image_for_ocr(image_bytes: bytes) -> PreprocessedImage:
    """Orient, upscale small images cleanly, normalize contrast, sharpen lightly, and export PNG."""
    warnings: list[str] = []
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            oriented = ImageOps.exif_transpose(img)
            rgb = oriented.convert("RGB")
            orig_w, orig_h = rgb.size
            width, height = orig_w, orig_h
            if width < 64 or height < 64:
                warnings.append("Very low image resolution may reduce OCR accuracy.")

            was_resized = False
            if max(width, height) > _MAX_IMAGE_EDGE:
                rgb.thumbnail((_MAX_IMAGE_EDGE, _MAX_IMAGE_EDGE), Image.Resampling.LANCZOS)
                width, height = rgb.size
                was_resized = True
            elif min(width, height) < _MIN_READABLE_SHORT_EDGE and max(width, height) > 0:
                # Upscale small receipts/screenshots so commas and currency marks stay crisp.
                scale = min(
                    2.0,
                    _MIN_READABLE_SHORT_EDGE / float(min(width, height)),
                    _MAX_IMAGE_EDGE / float(max(width, height)),
                )
                if scale > 1.05:
                    new_size = (
                        max(1, int(round(width * scale))),
                        max(1, int(round(height * scale))),
                    )
                    rgb = rgb.resize(new_size, Image.Resampling.LANCZOS)
                    width, height = rgb.size
                    was_resized = True

            # Mild autocontrast + gentle sharpening without clipping crisp typography
            enhanced = ImageOps.autocontrast(rgb, cutoff=0.5)
            enhanced = ImageEnhance.Contrast(enhanced).enhance(1.06)
            enhanced = enhanced.filter(ImageFilter.SHARPEN)

            buf = io.BytesIO()
            enhanced.save(buf, format="PNG", optimize=True)
            return PreprocessedImage(
                png_bytes=buf.getvalue(),
                width=width,
                height=height,
                was_resized=was_resized,
                warnings=warnings,
            )
    except Exception as exc:
        raise DocumentValidationError(f"Unable to decode image for OCR: {exc}") from exc
