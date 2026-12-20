"""Image validation and normalisation.

Validates uploads by their actual content (not just the extension), rejects corrupted
or oversized images, sanitises the original filename (kept as metadata only), and
produces a normalised grayscale image used for perceptual hashing.
"""
from __future__ import annotations

import io
import os
import unicodedata
from dataclasses import dataclass
from typing import Iterable

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

ALLOWED_PIL_FORMATS = ["JPEG", "PNG", "WEBP", "BMP", "TIFF", "GIF"]
FORMAT_EXTENSIONS = {
    "JPEG": "jpg", "PNG": "png", "WEBP": "webp", "BMP": "bmp", "TIFF": "tiff", "GIF": "gif",
}
FORMAT_MIMETYPES = {
    "JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp",
    "BMP": "image/bmp", "TIFF": "image/tiff", "GIF": "image/gif",
}
NORMALIZED_SIZE = 256  # every image is reduced to 256x256 grayscale before hashing


class ImageValidationError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ProcessedImage:
    file_format: str          # real format detected from content, e.g. "JPEG"
    extension: str            # extension used for the stored file, e.g. "jpg"
    width: int
    height: int
    normalized: Image.Image   # 256x256 grayscale, ready for hashing


def sanitize_filename(name: str | None) -> str:
    """Make an original filename safe to store as *metadata* (it is never used as a path)."""
    name = (name or "").replace("\\", "/").split("/")[-1]
    name = unicodedata.normalize("NFC", name)
    name = "".join(ch for ch in name if ch.isprintable())
    name = name.strip(" .")
    if len(name) > 200:
        stem, ext = os.path.splitext(name)
        name = stem[: 200 - len(ext)] + ext
    return name or "unnamed"


def get_extension(filename: str) -> str:
    return os.path.splitext(filename)[1].lower().lstrip(".")


def normalize_for_hashing(img: Image.Image) -> Image.Image:
    """EXIF-orient, flatten transparency on white, convert to grayscale, resize to 256x256."""
    img = ImageOps.exif_transpose(img)

    if img.mode in ("I;16", "I", "F"):
        arr = np.asarray(img, dtype=np.float64)
        span = arr.max() - arr.min()
        arr = (arr - arr.min()) / span * 255 if span > 0 else np.zeros_like(arr)
        gray = arr.astype(np.uint8)
    else:
        if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            background = Image.new("RGB", rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.split()[3])
            img = background
        rgb = np.asarray(img.convert("RGB"))
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    resized = cv2.resize(gray, (NORMALIZED_SIZE, NORMALIZED_SIZE), interpolation=cv2.INTER_AREA)
    return Image.fromarray(resized)


def validate_image(
    data: bytes,
    filename: str,
    *,
    allowed_extensions: Iterable[str],
    max_size_bytes: int,
    max_dimension: int,
    min_dimension: int,
    max_pixels: int,
) -> ProcessedImage:
    if not data:
        raise ImageValidationError("EMPTY_FILE", "The file is empty.")
    if len(data) > max_size_bytes:
        raise ImageValidationError(
            "FILE_TOO_LARGE", f"File exceeds the {max_size_bytes // (1024 * 1024)} MB limit.")

    ext = get_extension(filename)
    if ext not in set(allowed_extensions):
        raise ImageValidationError(
            "UNSUPPORTED_EXTENSION",
            f"Extension '.{ext}' is not supported. Allowed: "
            + ", ".join(sorted(allowed_extensions)) + ".")

    try:
        img = Image.open(io.BytesIO(data), formats=ALLOWED_PIL_FORMATS)
    except Image.DecompressionBombError:
        raise ImageValidationError("IMAGE_TOO_LARGE", "Image has too many pixels.")
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise ImageValidationError(
            "INVALID_IMAGE", "File is not a valid image of a supported format "
            "(JPEG, PNG, WEBP, BMP, TIFF, GIF).")

    file_format = img.format or ""
    width, height = img.size
    if file_format not in FORMAT_EXTENSIONS:
        raise ImageValidationError("UNSUPPORTED_FORMAT", f"Image format '{file_format}' is not supported.")
    if width > max_dimension or height > max_dimension or width * height > max_pixels:
        raise ImageValidationError(
            "IMAGE_TOO_LARGE", f"Image dimensions {width}x{height} exceed the allowed limit.")
    if width < min_dimension or height < min_dimension:
        raise ImageValidationError(
            "IMAGE_TOO_SMALL", f"Image must be at least {min_dimension}x{min_dimension} pixels.")

    # Full decode proves the file is not truncated or corrupted.
    try:
        img.verify()
        img = Image.open(io.BytesIO(data), formats=ALLOWED_PIL_FORMATS)
        img.load()
    except Exception:
        raise ImageValidationError("CORRUPTED_IMAGE", "Image data is corrupted or truncated.")

    try:
        normalized = normalize_for_hashing(img)
    except Exception:
        raise ImageValidationError("CORRUPTED_IMAGE", "Image could not be processed.")

    return ProcessedImage(file_format, FORMAT_EXTENSIONS[file_format], width, height, normalized)
