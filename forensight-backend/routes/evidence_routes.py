from flask import Blueprint, current_app, request, send_from_directory

from database.db import get_db, transaction
from services.file_processor import GENERIC_MIMETYPES
from services import comparison_service, custody_service, evidence_service
from services.image_processor import FORMAT_MIMETYPES
from utils.common import get_pagination, validate_evidence_id
from utils.admin_auth import verify_admin_password
from utils.errors import ApiError
from utils.responses import error_response, success_response

evidence_bp = Blueprint("evidence", __name__, url_prefix="/api/evidence")


@evidence_bp.post("/upload")
def upload_evidence():
    """Multipart upload. Field name: `files` (repeatable). `file` is also accepted."""
    cfg = current_app.config
    files = [f for f in request.files.getlist("files") + request.files.getlist("file") if f.filename]
    if not files:
        raise ApiError("NO_FILES", "No files uploaded. Send multipart/form-data with one or more "
                                   "'files' fields.", 400)
    if len(files) > cfg["MAX_FILES_PER_UPLOAD"]:
        raise ApiError("TOO_MANY_FILES",
                       f"At most {cfg['MAX_FILES_PER_UPLOAD']} files per upload.", 400)

    saved_ids, rejected = evidence_service.process_upload(files)
    if not saved_ids:
        return error_response("NO_VALID_FILES", "None of the uploaded files could be accepted.", 422,
                              details={"rejected": rejected})
    data = {
        "uploaded": evidence_service.get_saved_details(saved_ids),
        "rejected": rejected,
        "summary": {"received": len(files), "accepted": len(saved_ids), "rejected": len(rejected)},
    }
    return success_response(data, f"{len(saved_ids)} file(s) uploaded.", 201)


@evidence_bp.get("")
def list_evidence():
    status = request.args.get("status")
    if status and status not in comparison_service.STATUS_LABELS:
        raise ApiError("INVALID_PARAMETER",
                       "'status' must be one of: " + ", ".join(comparison_service.STATUS_LABELS), 400)
    limit, offset = get_pagination(request.args)
    items, total = evidence_service.list_evidence(
        get_db(), status=status, query=request.args.get("q"), limit=limit, offset=offset)
    return success_response({"items": items, "total": total, "limit": limit, "offset": offset})


@evidence_bp.get("/<evidence_id>")
def get_evidence(evidence_id: str):
    evidence_id = validate_evidence_id(evidence_id)
    db = get_db()
    row = evidence_service.get_evidence_row(db, evidence_id)
    if row is None:
        raise ApiError("EVIDENCE_NOT_FOUND", f"Evidence '{evidence_id}' not found.", 404)
    with transaction() as db:
        custody_service.record_activity(
            db, action_type=custody_service.FILE_VIEW,
            case_id=row["case_id"], evidence_id=evidence_id,
            details={"endpoint": "evidence_detail"})
    statuses = comparison_service.compute_statuses(db)
    return success_response(evidence_service.build_detail(db, row, statuses))


@evidence_bp.delete("/<evidence_id>")
def delete_evidence(evidence_id: str):
    evidence_id = validate_evidence_id(evidence_id)
    verify_admin_password()
    row = evidence_service.delete_evidence(evidence_id)
    if row is None:
        raise ApiError("EVIDENCE_NOT_FOUND", f"Evidence '{evidence_id}' not found.", 404)
    return success_response({
        "id": evidence_id,
        "original_filename": row["original_filename"],
    }, "Evidence deleted.")


@evidence_bp.get("/<evidence_id>/image")
def get_evidence_image(evidence_id: str):
    """Serve the stored image by ID only. The filename on disk comes from the database."""
    evidence_id = validate_evidence_id(evidence_id)
    row = evidence_service.get_evidence_row(get_db(), evidence_id)
    if row is None:
        raise ApiError("EVIDENCE_NOT_FOUND", f"Evidence '{evidence_id}' not found.", 404)
    mimetypes = {**FORMAT_MIMETYPES, **GENERIC_MIMETYPES}
    response = send_from_directory(
        current_app.config["EVIDENCE_DIR"], row["stored_filename"],
        mimetype=mimetypes.get(row["file_format"], "application/octet-stream"),
        conditional=True)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "private, max-age=3600"
    with transaction() as db:
        custody_service.record_activity(
            db, action_type=custody_service.FILE_DOWNLOAD,
            case_id=row["case_id"], evidence_id=evidence_id,
            details={"endpoint": "evidence_file", "file_format": row["file_format"]})
    return response
