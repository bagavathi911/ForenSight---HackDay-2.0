from flask import Blueprint, current_app

from database.db import get_db
from utils.common import utc_now_iso
from utils.responses import success_response

health_bp = Blueprint("health", __name__, url_prefix="/api")


@health_bp.get("/health")
def health_check():
    try:
        get_db().execute("SELECT 1").fetchone()
        db_status = "ok"
    except Exception:
        db_status = "error"
    return success_response({
        "status": "healthy" if db_status == "ok" else "degraded",
        "service": current_app.config["APP_NAME"],
        "version": current_app.config["APP_VERSION"],
        "database": db_status,
        "timestamp": utc_now_iso(),
    })
