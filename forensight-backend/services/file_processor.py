"""Generic file validation and format metadata for non-image evidence."""
from __future__ import annotations

from services.image_processor import ImageValidationError, get_extension

GENERIC_FORMAT_CATEGORIES = {
    "PDF": "Documents", "DOCX": "Documents", "DOC": "Documents", "TXT": "Documents",
    "MP3": "Audio", "WAV": "Audio", "AAC": "Audio", "FLAC": "Audio",
    "MP4": "Videos", "AVI": "Videos", "MOV": "Videos", "MKV": "Videos",
    "ZIP": "Archives", "RAR": "Archives", "7Z": "Archives",
    "XLSX": "Spreadsheets", "XLS": "Spreadsheets", "CSV": "Spreadsheets",
}

GENERIC_MIMETYPES = {
    "PDF": "application/pdf",
    "DOCX": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "DOC": "application/msword",
    "TXT": "text/plain",
    "MP3": "audio/mpeg",
    "WAV": "audio/wav",
    "AAC": "audio/aac",
    "FLAC": "audio/flac",
    "MP4": "video/mp4",
    "AVI": "video/x-msvideo",
    "MOV": "video/quicktime",
    "MKV": "video/x-matroska",
    "ZIP": "application/zip",
    "RAR": "application/vnd.rar",
    "7Z": "application/x-7z-compressed",
    "XLSX": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "XLS": "application/vnd.ms-excel",
    "CSV": "text/csv",
}

GENERIC_EXTENSIONS = {ext.lower() for ext in GENERIC_FORMAT_CATEGORIES}
GENERIC_HASH = "0" * 16


def validate_generic_file(data: bytes, filename: str, *,
                         allowed_extensions: set[str], max_size_bytes: int) -> str:
    if not data:
        raise ImageValidationError("EMPTY_FILE", "The file is empty.")
    if len(data) > max_size_bytes:
        raise ImageValidationError(
            "FILE_TOO_LARGE", f"File exceeds the {max_size_bytes // (1024 * 1024)} MB limit.")

    ext = get_extension(filename)
    if ext not in allowed_extensions:
        raise ImageValidationError(
            "UNSUPPORTED_EXTENSION",
            f"Extension '.{ext}' is not supported. Allowed: "
            + ", ".join(sorted(allowed_extensions)) + ".")
    return ext


def file_category(file_format: str) -> str:
    if file_format in {"JPEG", "PNG", "WEBP", "BMP", "TIFF", "GIF"}:
        return "image"
    return GENERIC_FORMAT_CATEGORIES.get(file_format, "Other")
