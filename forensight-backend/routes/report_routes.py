import io

from flask import Blueprint, current_app, request, send_file

from database.db import get_db, transaction
from services import custody_service, export_service, report_service
from utils.errors import ApiError
from utils.common import parse_bool
from utils.responses import success_response

report_bp = Blueprint("reports", __name__, url_prefix="/api/reports")


@report_bp.get("/export")
def export_report():
    """JSON, PDF, or CSV investigation report."""
    export_format = request.args.get("format", "json").lower()
    if export_format not in {"json", "pdf", "csv"}:
        raise ApiError(
            "INVALID_PARAMETER", "'format' must be one of: json, pdf, csv.", 400)
    report = report_service.build_report(
        get_db(), current_app.config,
        include_no_match=parse_bool(request.args.get("include_no_match")))
    case_ids = sorted({
        evidence["case_id"] for evidence in report["evidence_metadata"]
        if evidence.get("case_id")
    }) or [None]
    report_activities = []
    with transaction() as db:
        for case_id in case_ids:
            report_activities.append(custody_service.record_activity(
                db, action_type=custody_service.REPORT_GENERATED,
                case_id=case_id,
                details={
                    "report_id": report["report_id"],
                    "format": export_format,
                    "include_no_match": parse_bool(request.args.get("include_no_match")),
                    "case_ids": case_ids,
                }))
    report["chain_of_custody"].extend(report_activities)
    report["chain_integrity"] = custody_service.verify_integrity(get_db())
    download = parse_bool(request.args.get("download"))
    if export_format == "pdf":
        data = export_service.build_pdf_report(get_db(), report)
        mimetype = "application/pdf"
        filename = f"forensight-report-{report['report_id']}.pdf"
    elif export_format == "csv":
        data = export_service.build_csv_report(report)
        mimetype = "text/csv"
        filename = f"forensight-report-{report['report_id']}.csv"
    elif export_format == "json":
        response, status = success_response(report, "Investigation report generated.")
        if download:
            response.headers["Content-Disposition"] = (
                f'attachment; filename="forensight-report-{report["report_id"]}.json"')
        return response, status
    response = send_file(
        io.BytesIO(data), mimetype=mimetype,
        as_attachment=download, download_name=filename)
    if download:
        response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
