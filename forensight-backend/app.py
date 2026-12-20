import logging
import os
from typing import Optional

from flask import Flask, send_from_directory
from flask_cors import CORS
from werkzeug.exceptions import HTTPException

from config import Config
from database import db
from routes.cluster_routes import cluster_bp
from routes.case_routes import case_bp
from routes.custody_routes import custody_bp
from routes.dashboard_routes import dashboard_bp
from routes.duplicate_routes import duplicate_bp
from routes.evidence_routes import evidence_bp
from routes.health_routes import health_bp
from routes.report_routes import report_bp
from services.comparison_service import get_thresholds, validate_thresholds
from utils.errors import ApiError
from utils.responses import error_response


def create_app(config_overrides: Optional[dict] = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if config_overrides:
        app.config.update(config_overrides)

    validate_thresholds(get_thresholds(app.config))
    logging.basicConfig(level=logging.DEBUG if app.config["DEBUG"] else logging.INFO)
    os.makedirs(app.config["EVIDENCE_DIR"], exist_ok=True)

    CORS(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}})

    db.init_app(app)
    for bp in (health_bp, evidence_bp, dashboard_bp, duplicate_bp, cluster_bp,
               report_bp, case_bp, custody_bp):
        app.register_blueprint(bp)
    register_error_handlers(app)

    frontend_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frontend")

    @app.get("/")
    def frontend():
        """Serve the bundled single-page frontend (same origin as the API)."""
        response = send_from_directory(frontend_dir, "index.html")
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
        response.headers["X-Frontend-Version"] = "folder-upload-fix-2"
        return response

    return app


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(ApiError)
    def handle_api_error(exc: ApiError):
        return error_response(exc.code, exc.message, exc.status, exc.details)

    @app.errorhandler(HTTPException)
    def handle_http_exception(exc: HTTPException):
        codes = {400: "BAD_REQUEST", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED",
                 413: "PAYLOAD_TOO_LARGE", 415: "UNSUPPORTED_MEDIA_TYPE"}
        return error_response(codes.get(exc.code, "HTTP_ERROR"), exc.description or exc.name, exc.code or 500)

    @app.errorhandler(Exception)
    def handle_unexpected_error(exc: Exception):
        app.logger.exception("Unhandled error: %s", exc)
        return error_response("INTERNAL_ERROR", "An unexpected server error occurred.", 500)


app = create_app()

if __name__ == "__main__":
    app.run(host=app.config["HOST"], port=app.config["PORT"], debug=app.config["DEBUG"])
