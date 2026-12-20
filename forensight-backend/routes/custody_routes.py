"""Protected chain-of-custody API."""
from __future__ import annotations

from flask import Blueprint, request

from database.db import get_db
from services import case_service, custody_service
from utils.admin_auth import verify_admin_password
from utils.common import validate_evidence_id
from utils.errors import ApiError
from utils.responses import success_response

custody_bp = Blueprint("custody", __name__, url_prefix="/api/cases")


@custody_bp.get("/<case_id>/custody")
def get_custody(case_id: str):
    verify_admin_password()
    case_id = validate_evidence_id(case_id, "case id")
    case_service.get_case_tree(case_id)
    evidence_id = request.args.get("evidence_id", "").strip()
    if evidence_id:
        try:
            evidence_id = validate_evidence_id(evidence_id, "evidence_id")
        except ApiError as exc:
            if exc.code != "INVALID_ID":
                raise
            rows = get_db().execute(
                "SELECT id FROM evidence WHERE case_id = ? AND original_filename = ?",
                (case_id, evidence_id)).fetchall()
            if len(rows) != 1:
                raise ApiError(
                    "EVIDENCE_NOT_FOUND",
                    "Evidence filter must be a valid evidence ID or an exact filename "
                    "unique within this case.", 404)
            evidence_id = rows[0]["id"]
    action_type = request.args.get("action_type")
    if action_type and action_type not in custody_service.ACTION_TYPES:
        raise ApiError(
            "INVALID_PARAMETER",
            "'action_type' must be one of: " + ", ".join(custody_service.ACTION_TYPES),
            400)
    try:
        items = custody_service.list_activities(
            get_db(), case_id=case_id, evidence_id=evidence_id,
            action_type=action_type, date_from=request.args.get("date_from"),
            date_to=request.args.get("date_to"))
    except ValueError as exc:
        raise ApiError("INVALID_PARAMETER", str(exc), 400)
    return success_response({
        "items": items,
        "total": len(items),
        "integrity": custody_service.verify_integrity(get_db(), case_id=case_id),
    })
