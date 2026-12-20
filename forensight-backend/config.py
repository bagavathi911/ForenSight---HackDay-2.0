"""Central configuration. Every value comes from an environment variable with a safe default."""
import os
from pathlib import Path

from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _resolve_path(value: str) -> str:
    path = Path(value)
    return str(path if path.is_absolute() else BASE_DIR / path)


def _split_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def _bool(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


class Config:
    APP_NAME = "ForenSight AI"
    APP_VERSION = "1.0.0"

    DEBUG = _bool("DEBUG")
    HOST = os.getenv("HOST", "0.0.0.0")
    PORT = int(os.getenv("PORT", "5000"))

    DATABASE_PATH = _resolve_path(os.getenv("DATABASE_PATH", "forensight.db"))
    EVIDENCE_DIR = _resolve_path(os.getenv("EVIDENCE_DIR", "storage/evidence"))

    # Upload limits
    MAX_FILE_SIZE_MB = int(os.getenv("MAX_FILE_SIZE_MB", "15"))
    MAX_FILES_PER_UPLOAD = int(os.getenv("MAX_FILES_PER_UPLOAD", "20"))
    MAX_IMAGE_DIMENSION = int(os.getenv("MAX_IMAGE_DIMENSION", "10000"))
    MIN_IMAGE_DIMENSION = int(os.getenv("MIN_IMAGE_DIMENSION", "16"))
    MAX_IMAGE_PIXELS = int(os.getenv("MAX_IMAGE_PIXELS", "50000000"))
    # Flask rejects any request body bigger than this with HTTP 413
    MAX_CONTENT_LENGTH = MAX_FILE_SIZE_MB * MAX_FILES_PER_UPLOAD * 1024 * 1024
    IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "bmp", "tif", "tiff", "gif"}
    GENERIC_EXTENSIONS = {
        "pdf", "docx", "doc", "txt", "mp3", "wav", "aac", "flac", "mp4", "avi", "mov", "mkv",
        "zip", "rar", "7z", "xlsx", "xls", "csv",
    }
    ALLOWED_EXTENSIONS = IMAGE_EXTENSIONS | GENERIC_EXTENSIONS

    # Similarity thresholds (Hamming distance on 64-bit hashes)
    HIGH_SIMILARITY_MAX_DISTANCE = int(os.getenv("HIGH_SIMILARITY_MAX_DISTANCE", "5"))
    POTENTIAL_MATCH_MAX_DISTANCE = int(os.getenv("POTENTIAL_MATCH_MAX_DISTANCE", "10"))
    CLUSTER_INCLUDE_POTENTIAL = _bool("CLUSTER_INCLUDE_POTENTIAL")

    CORS_ORIGINS = _split_csv(os.getenv("CORS_ORIGINS", "*"))

    # Default demo password is "admin". Override with ADMIN_PASSWORD_HASH in production.
    ADMIN_PASSWORD_HASH = os.getenv("ADMIN_PASSWORD_HASH", generate_password_hash("admin"))
