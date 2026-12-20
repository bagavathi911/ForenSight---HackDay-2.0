from flask import Blueprint, current_app, request

from database.db import get_db
from services import evidence_service, stats_service
from utils.common import parse_int
from utils.responses import success_response

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/api/dashboard")


@dashboard_bp.get("/stats")
def dashboard_stats():
    recent = parse_int(request.args.get("recent"), "recent", 5, 1, 50)
    db = get_db()
    data = stats_service.get_summary(db)
    data["recent_uploads"] = evidence_service.recent_uploads(db, recent)
    data["thresholds"] = stats_service.thresholds_dict(current_app.config)
    data["definitions"] = stats_service.DEFINITIONS
    return success_response(data)
