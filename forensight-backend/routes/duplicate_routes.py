from flask import Blueprint, current_app, request

from database.db import get_db, transaction
from services import comparison_service as cs, custody_service
from services import evidence_service
from utils.common import (get_pagination, parse_bool, parse_float, validate_evidence_id)
from utils.errors import ApiError
from utils.responses import success_response

duplicate_bp = Blueprint("duplicates", __name__, url_prefix="/api")

SCORE_NOTE = ("similarity_score is a heuristic from 0 to 100 (100 x (1 - mean Hamming distance / 64)). "
              "It is not a probability and not proof of identical or related evidence.")


@duplicate_bp.get("/duplicates")
def get_duplicates():
    """Exact duplicate groups (same SHA-256) and near-duplicate pairs."""
    limit, offset = get_pagination(request.args)
    db = get_db()
    groups = cs.get_exact_duplicate_groups(db)
    pairs, total = cs.list_comparisons(db, classification=cs.NEAR, limit=limit, offset=offset)
    return success_response({
        "exact_duplicate_groups": groups,
        "near_duplicate_pairs": {"items": pairs, "total": total, "limit": limit, "offset": offset},
        "note": SCORE_NOTE,
    })


@duplicate_bp.get("/similarities")
def get_similarities():
    """Stored pairwise comparisons. 'No Match' pairs are hidden unless requested."""
    classification = request.args.get("classification")
    if classification and classification not in cs.CLASSIFICATIONS:
        raise ApiError("INVALID_PARAMETER",
                       "'classification' must be one of: " + ", ".join(cs.CLASSIFICATIONS), 400)
    evidence_id = request.args.get("evidence_id")
    if evidence_id:
        evidence_id = validate_evidence_id(evidence_id, "evidence_id")
    limit, offset = get_pagination(request.args)
    items, total = cs.list_comparisons(
        get_db(), classification=classification, min_score=parse_float(request.args.get("min_score"), "min_score"),
        evidence_id=evidence_id, include_no_match=parse_bool(request.args.get("include_no_match")),
        limit=limit, offset=offset)
    return success_response({"items": items, "total": total, "limit": limit, "offset": offset,
                             "note": SCORE_NOTE})


@duplicate_bp.get("/compare")
def compare_two():
    """Live comparison of two evidence files using the current thresholds."""
    id1 = validate_evidence_id(request.args.get("evidence_id_1"), "evidence_id_1")
    id2 = validate_evidence_id(request.args.get("evidence_id_2"), "evidence_id_2")
    if id1 == id2:
        raise ApiError("SAME_EVIDENCE", "An evidence file cannot be compared with itself.", 400)
    db = get_db()
    a, b = (evidence_service.get_evidence_row(db, i) for i in (id1, id2))
    for ev_id, row in ((id1, a), (id2, b)):
        if row is None:
            raise ApiError("EVIDENCE_NOT_FOUND", f"Evidence '{ev_id}' not found.", 404)
    result = cs.compare_hashes(a, b, cs.get_thresholds(current_app.config))
    with transaction() as db:
        custody_service.record_activity(
            db, action_type=custody_service.DUPLICATE_COMPARISON,
            case_id=a["case_id"], evidence_id=id1,
            details={
                "evidence_id_1": id1,
                "evidence_id_2": id2,
                "classification": result["classification"],
                "similarity_score": result["similarity_score"],
                "sha256_match": result["sha256_match"],
            })
    return success_response({
        "evidence_id_1": id1, "evidence_id_2": id2,
        "filename_1": a["original_filename"], "filename_2": b["original_filename"],
        **result, "note": SCORE_NOTE})
