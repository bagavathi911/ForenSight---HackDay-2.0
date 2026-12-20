from flask import Blueprint, current_app

from database.db import get_db, transaction
from services import clustering_service, comparison_service
from utils.common import validate_evidence_id
from utils.errors import ApiError
from utils.responses import success_response

cluster_bp = Blueprint("clusters", __name__, url_prefix="/api/clusters")


@cluster_bp.get("")
def list_clusters():
    clusters = clustering_service.get_clusters(get_db())
    return success_response({"items": clusters, "total": len(clusters)})


@cluster_bp.get("/<cluster_id>")
def get_cluster(cluster_id: str):
    cluster_id = validate_evidence_id(cluster_id, "cluster id")
    detail = clustering_service.get_cluster_detail(get_db(), cluster_id)
    if detail is None:
        raise ApiError("CLUSTER_NOT_FOUND", f"Cluster '{cluster_id}' not found.", 404)
    return success_response(detail)


@cluster_bp.post("/rebuild")
def rebuild_clusters():
    """Re-apply the current thresholds to all stored comparisons and rebuild clusters."""
    cfg = current_app.config
    with transaction() as db:
        changed = comparison_service.reclassify_all(db, comparison_service.get_thresholds(cfg))
        count = clustering_service.rebuild_clusters(db, cfg["CLUSTER_INCLUDE_POTENTIAL"])
    return success_response({"comparisons_reclassified": changed, "cluster_count": count},
                            "Comparisons reclassified and clusters rebuilt.")
