"""Consistent JSON envelope.

Success: {"success": true,  "message": "...", "data": ...}
Error:   {"success": false, "error": {"code": "...", "message": "...", "details": ...}}
"""
from typing import Any

from flask import jsonify


def success_response(data: Any = None, message: str = "OK", status: int = 200):
    return jsonify({"success": True, "message": message, "data": data}), status


def error_response(code: str, message: str, status: int = 400, details: Any = None):
    body: dict[str, Any] = {"success": False, "error": {"code": code, "message": message}}
    if details is not None:
        body["error"]["details"] = details
    return jsonify(body), status
