"""Per-request administrator password verification."""
from __future__ import annotations

from flask import current_app, request
from werkzeug.security import check_password_hash

from utils.errors import ApiError


def verify_admin_password() -> None:
    body = request.get_json(silent=True)
    password = request.headers.get("X-Admin-Password")
    if password is None and isinstance(body, dict):
        password = body.get("password")
    if password is None:
        password = request.form.get("password")
    if not password:
        raise ApiError("ADMIN_PASSWORD_REQUIRED", "Administrator password is required.", 401)

    password_hash = current_app.config.get("ADMIN_PASSWORD_HASH")
    if not password_hash:
        raise ApiError(
            "ADMIN_PASSWORD_NOT_CONFIGURED",
            "Administrator password protection is not configured.", 503)
    if not check_password_hash(password_hash, str(password)):
        raise ApiError("ADMIN_PASSWORD_INVALID", "Administrator password is incorrect.", 403)
