"""Small request-validation helpers shared by the routes."""
import uuid
from datetime import datetime, timezone
from typing import Mapping, Optional

from utils.errors import ApiError


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_int(value: Optional[str], name: str, default: int,
              minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if value is None or value == "":
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ApiError("INVALID_PARAMETER", f"'{name}' must be an integer.", 400)
    if (minimum is not None and number < minimum) or (maximum is not None and number > maximum):
        raise ApiError("INVALID_PARAMETER",
                       f"'{name}' must be between {minimum} and {maximum}.", 400)
    return number


def parse_float(value: Optional[str], name: str) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ApiError("INVALID_PARAMETER", f"'{name}' must be a number.", 400)


def parse_bool(value: Optional[str], default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def get_pagination(args: Mapping[str, str], default: int = 50, maximum: int = 200) -> tuple[int, int]:
    limit = parse_int(args.get("limit"), "limit", default, 1, maximum)
    offset = parse_int(args.get("offset"), "offset", 0, 0, None)
    return limit, offset


def validate_evidence_id(value: Optional[str], name: str = "evidence id") -> str:
    """Return the canonical UUID string or raise 400 for malformed input."""
    if not value:
        raise ApiError("MISSING_PARAMETER", f"'{name}' is required.", 400)
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise ApiError("INVALID_ID", f"'{name}' is not a valid evidence ID.", 400)
