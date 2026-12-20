"""Case/folder management API."""
from __future__ import annotations

from flask import Blueprint, current_app, request

from services import case_service, evidence_service
from utils.admin_auth import verify_admin_password
from utils.common import validate_evidence_id
from utils.errors import ApiError
from utils.responses import error_response, success_response

case_bp = Blueprint("cases", __name__, url_prefix="/api/cases")


def _case_id(value: str) -> str:
    return validate_evidence_id(value, "case id")


def _folder_id(value: str) -> str:
    return validate_evidence_id(value, "folder id")


def _body() -> dict:
    body = request.get_json(silent=True)
    if body is None:
        return {}
    if not isinstance(body, dict):
        raise ApiError("INVALID_PARAMETER", "Request body must be a JSON object.", 400)
    return body


def _ids(body: dict, name: str) -> list[str]:
    value = body.get(name, [])
    if not isinstance(value, list):
        raise ApiError("INVALID_PARAMETER", f"'{name}' must be an array.", 400)
    return [validate_evidence_id(item, name[:-1]) for item in value]


@case_bp.get("")
def list_cases():
    cases = case_service.list_cases()
    return success_response({"items": cases, "total": len(cases)})


@case_bp.post("")
def create_case():
    body = _body()
    case = case_service.create_case(body.get("name"))
    return success_response(case, "Case created.", 201)


@case_bp.get("/<case_id>/tree")
def get_case_tree(case_id: str):
    return success_response(case_service.get_case_tree(_case_id(case_id)))


@case_bp.patch("/<case_id>")
def rename_case(case_id: str):
    verify_admin_password()
    body = _body()
    case = case_service.rename_case(_case_id(case_id), body.get("name"))
    return success_response(case, "Case renamed.")


@case_bp.get("/<case_id>/impact")
def get_case_impact(case_id: str):
    return success_response(case_service.case_impact(_case_id(case_id)))


@case_bp.delete("/<case_id>")
def delete_case(case_id: str):
    verify_admin_password()
    result = case_service.delete_case(_case_id(case_id))
    return success_response(result, "Case deleted.")


@case_bp.post("/<case_id>/folders")
def create_folder(case_id: str):
    body = _body()
    parent_id = body.get("parent_id")
    if parent_id:
        parent_id = _folder_id(parent_id)
    folder = case_service.create_folder(_case_id(case_id), parent_id, body.get("name"))
    return success_response(folder, "Folder created.", 201)


@case_bp.patch("/<case_id>/folders/<folder_id>")
def rename_folder(case_id: str, folder_id: str):
    verify_admin_password()
    body = _body()
    folder = case_service.rename_folder(
        _case_id(case_id), _folder_id(folder_id), body.get("name"))
    return success_response(folder, "Folder renamed.")


@case_bp.get("/<case_id>/folders/<folder_id>/impact")
def get_folder_impact(case_id: str, folder_id: str):
    return success_response(case_service.folder_impact(
        _case_id(case_id), _folder_id(folder_id)))


@case_bp.delete("/<case_id>/folders/<folder_id>")
def delete_folder(case_id: str, folder_id: str):
    verify_admin_password()
    result = case_service.delete_folder(_case_id(case_id), _folder_id(folder_id))
    return success_response(result, "Folder deleted.")


@case_bp.post("/<case_id>/folders/<folder_id>/move")
def move_folder(case_id: str, folder_id: str):
    verify_admin_password()
    body = _body()
    destination = body.get("destination_folder_id")
    if destination:
        destination = _folder_id(destination)
    result = case_service.move_folder(
        _case_id(case_id), _folder_id(folder_id), destination)
    return success_response(result, "Folder moved.")


@case_bp.get("/<case_id>/contents")
def list_contents(case_id: str):
    folder_id = request.args.get("folder_id")
    if folder_id == "":
        folder_id = None
    elif folder_id:
        folder_id = _folder_id(folder_id)
    data = case_service.list_contents(
        _case_id(case_id), folder_id, request.args.get("q"))
    return success_response(data)


@case_bp.post("/<case_id>/upload")
def upload_to_case(case_id: str):
    case_id = _case_id(case_id)
    folder_id = request.form.get("folder_id")
    if folder_id:
        folder_id = _folder_id(folder_id)
    case_service.validate_placement(case_id, folder_id)
    files = [f for f in request.files.getlist("files") + request.files.getlist("file") if f.filename]
    if not files:
        raise ApiError("NO_FILES", "No files uploaded.", 400)
    if len(files) > current_app.config["MAX_FILES_PER_UPLOAD"]:
        raise ApiError("TOO_MANY_FILES",
                       f"At most {current_app.config['MAX_FILES_PER_UPLOAD']} files per upload.", 400)
    saved_ids, rejected = evidence_service.process_upload(
        files, case_id=case_id, folder_id=folder_id)
    if not saved_ids:
        return error_response("NO_VALID_FILES", "None of the uploaded files could be accepted.", 422,
                              details={"rejected": rejected})
    data = {
        "uploaded": evidence_service.get_saved_details(saved_ids),
        "rejected": rejected,
        "summary": {"received": len(files), "accepted": len(saved_ids),
                    "rejected": len(rejected)},
    }
    return success_response(data, f"{len(saved_ids)} file(s) uploaded.", 201)


@case_bp.patch("/<case_id>/files/<evidence_id>")
def rename_file(case_id: str, evidence_id: str):
    verify_admin_password()
    body = _body()
    result = case_service.rename_file(
        _case_id(case_id), validate_evidence_id(evidence_id), body.get("name"))
    return success_response(result, "File renamed.")


@case_bp.post("/<case_id>/files/<evidence_id>/move")
def move_file(case_id: str, evidence_id: str):
    verify_admin_password()
    body = _body()
    destination = body.get("destination_folder_id")
    if destination:
        destination = _folder_id(destination)
    result = case_service.move_file(
        _case_id(case_id), validate_evidence_id(evidence_id), destination)
    return success_response(result, "File moved.")


@case_bp.delete("/<case_id>/files/<evidence_id>")
def delete_file(case_id: str, evidence_id: str):
    verify_admin_password()
    result = case_service.delete_file(
        _case_id(case_id), validate_evidence_id(evidence_id))
    return success_response(result, "File deleted.")


@case_bp.post("/<case_id>/bulk")
def bulk(case_id: str):
    verify_admin_password()
    body = _body()
    evidence_ids = _ids(body, "evidence_ids")
    folder_ids = _ids(body, "folder_ids")
    destination = body.get("destination_folder_id")
    if destination:
        destination = _folder_id(destination)
    if not evidence_ids and not folder_ids:
        raise ApiError("NO_SELECTION", "Select at least one file or folder.", 400)
    result = case_service.bulk(
        _case_id(case_id), body.get("action"), evidence_ids, folder_ids, destination)
    return success_response(result, "Bulk operation completed.")
