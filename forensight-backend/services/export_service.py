"""PDF and CSV exporters built from the existing investigation report data."""
from __future__ import annotations

import csv
import io
import sqlite3

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    BaseDocTemplate, Frame, PageBreak, PageTemplate,
    Paragraph, Spacer, Table, TableStyle,
)


def _escape(value) -> str:
    return str(value if value is not None else "")


def build_csv_report(report: dict) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "Evidence ID", "Filename", "Format", "Size (bytes)", "SHA-256",
        "Duplicate Status", "Upload Timestamp", "Case ID", "Folder ID",
        "Comparison Evidence ID 1", "Comparison Filename 1",
        "Comparison Evidence ID 2", "Comparison Filename 2",
        "SHA-256 Match", "pHash Distance", "dHash Distance",
        "Similarity Score", "Classification",
    ])
    comparisons = report["similarity_comparisons"]["items"]
    by_evidence = {}
    for comparison in comparisons:
        by_evidence.setdefault(comparison["evidence_id_1"], []).append(comparison)
        by_evidence.setdefault(comparison["evidence_id_2"], []).append(comparison)
    for evidence in report["evidence_metadata"]:
        related = by_evidence.get(evidence["id"], [])
        if not related:
            writer.writerow([
                evidence["id"], evidence["original_filename"], evidence["file_format"],
                evidence["file_size"], evidence["sha256"], evidence["duplicate_status"],
                evidence["uploaded_at"], evidence.get("case_id"), evidence.get("folder_id"),
            ])
            continue
        for comparison in related:
            writer.writerow([
                evidence["id"], evidence["original_filename"], evidence["file_format"],
                evidence["file_size"], evidence["sha256"], evidence["duplicate_status"],
                evidence["uploaded_at"], evidence.get("case_id"), evidence.get("folder_id"),
                comparison["evidence_id_1"], comparison["filename_1"],
                comparison["evidence_id_2"], comparison["filename_2"],
                "Yes" if comparison["sha256_match"] else "No",
                comparison["phash_distance"], comparison["dhash_distance"],
                comparison["similarity_score"], comparison["classification"],
            ])
    return output.getvalue().encode("utf-8-sig")


def _case_details(db: sqlite3.Connection, report: dict) -> list[dict]:
    case_ids = sorted({e.get("case_id") for e in report["evidence_metadata"] if e.get("case_id")})
    if not case_ids:
        return []
    marks = ",".join("?" * len(case_ids))
    cases = db.execute(
        f"SELECT id, name, created_at FROM cases WHERE id IN ({marks}) ORDER BY created_at",
        case_ids).fetchall()
    folders = db.execute(
        f"SELECT id, case_id, parent_id, name FROM folders WHERE case_id IN ({marks})",
        case_ids).fetchall()
    folder_names = {row["id"]: row["name"] for row in folders}
    return [{
        "id": row["id"], "name": row["name"], "created_at": row["created_at"],
        "folders": sorted(
            [folder_names[f["id"]] for f in folders if f["case_id"] == row["id"]]),
    } for row in cases]


def _header_footer(canvas, doc):
    canvas.saveState()
    width, height = A4
    canvas.setFillColor(colors.HexColor("#2f5bea"))
    canvas.rect(0, height - 12 * mm, width, 12 * mm, fill=1, stroke=0)
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 10)
    canvas.drawString(18 * mm, height - 8 * mm, "FORENSIGHT AI")
    canvas.setFillColor(colors.HexColor("#667085"))
    canvas.setFont("Helvetica", 8)
    canvas.drawRightString(width - 18 * mm, 10 * mm, f"Page {doc.page}")
    canvas.restoreState()


def _table(data, widths, header=True):
    table = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    style = [
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8edff")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1a1d24")),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("LEADING", (0, 0), (-1, -1), 9),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    table.setStyle(TableStyle(style))
    return table


def build_pdf_report(db: sqlite3.Connection, report: dict) -> bytes:
    output = io.BytesIO()
    doc = BaseDocTemplate(
        output, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=22 * mm, bottomMargin=18 * mm,
        title=f"ForenSight AI Investigation Report {report['report_id']}",
        author="ForenSight AI",
    )
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height)
    doc.addPageTemplates(PageTemplate(id="report", frames=frame, onPage=_header_footer))
    styles = getSampleStyleSheet()
    title = ParagraphStyle(
        "ReportTitle", parent=styles["Title"], fontName="Helvetica-Bold",
        fontSize=24, leading=30, textColor=colors.HexColor("#1a1d24"),
        alignment=TA_CENTER,
    )
    heading = ParagraphStyle(
        "ReportHeading", parent=styles["Heading2"], fontName="Helvetica-Bold",
        fontSize=13, leading=17, textColor=colors.HexColor("#2f5bea"),
        spaceBefore=10, spaceAfter=6,
    )
    body = ParagraphStyle(
        "ReportBody", parent=styles["BodyText"], fontName="Helvetica",
        fontSize=9, leading=13, textColor=colors.HexColor("#1a1d24"),
    )
    small = ParagraphStyle(
        "ReportSmall", parent=body, fontSize=7, leading=9,
    )

    story = [
        Spacer(1, 35 * mm),
        Paragraph("FORENSIGHT AI", title),
        Paragraph("Investigation Report", ParagraphStyle(
            "CoverSubtitle", parent=styles["Heading1"], alignment=TA_CENTER,
            textColor=colors.HexColor("#667085"), fontSize=16, leading=20)),
        Spacer(1, 18 * mm),
        _table([
            ["Report ID", report["report_id"]],
            ["Generated", report["generated_at"]],
            ["Tool", f"{report['tool']['name']} {report['tool']['version']}"],
        ], [45 * mm, 115 * mm], header=False),
        Spacer(1, 12 * mm),
        Paragraph("This report contains only findings available in the current evidence database.",
                  body),
        PageBreak(),
    ]

    story += [Paragraph("Case Details", heading)]
    cases = _case_details(db, report)
    if cases:
        case_rows = [["Case ID", "Case Name", "Created", "Folders"]]
        for case in cases:
            case_rows.append([
                case["id"], case["name"], case["created_at"],
                ", ".join(case["folders"]) if case["folders"] else "None",
            ])
        story.append(_table(case_rows, [42 * mm, 40 * mm, 48 * mm, 40 * mm]))
    else:
        story.append(Paragraph("No case assignment data is available.", body))

    summary = report["summary"]
    story += [Paragraph("Investigation Summary", heading)]
    story.append(_table([
        ["Metric", "Count"],
        ["Total evidence", summary["total_evidence"]],
        ["Unique files", summary["unique_evidence_count"]],
        ["Exact duplicates", summary["exact_duplicate_count"]],
        ["Near duplicates", summary["near_duplicate_count"]],
        ["Potential-match pairs", summary["potential_match_pair_count"]],
    ], [120 * mm, 40 * mm]))

    story += [Paragraph("Evidence Metadata", heading)]
    evidence_rows = [["Filename", "Format", "Size", "SHA-256"]]
    for evidence in report["evidence_metadata"]:
        evidence_rows.append([
            evidence["original_filename"], evidence["file_format"],
            f"{evidence['file_size']} bytes", evidence["sha256"],
        ])
    story.append(_table(evidence_rows, [55 * mm, 22 * mm, 27 * mm, 66 * mm]))

    story += [Paragraph("Exact Duplicate Groups", heading)]
    exact_rows = [["SHA-256", "Filenames"]]
    for group in report["exact_duplicate_groups"]:
        exact_rows.append([
            group["sha256"],
            ", ".join(e["original_filename"] for e in group["evidence"]),
        ])
    story.append(_table(exact_rows, [75 * mm, 95 * mm]) if len(exact_rows) > 1
                  else Paragraph("No exact duplicate groups were found.", body))

    story += [Paragraph("Near-Duplicate and Potential-Match Results", heading)]
    comparison_rows = [["Files", "Classification", "Score", "pHash", "dHash"]]
    for comparison in report["similarity_comparisons"]["items"]:
        if comparison["classification"] not in {"Near Duplicate", "Potential Match"}:
            continue
        comparison_rows.append([
            f"{comparison['filename_1']} ↔ {comparison['filename_2']}",
            comparison["classification"], f"{comparison['similarity_score']:.1f}",
            comparison["phash_distance"], comparison["dhash_distance"],
        ])
    story.append(_table(comparison_rows, [85 * mm, 35 * mm, 22 * mm, 14 * mm, 14 * mm])
                  if len(comparison_rows) > 1
                  else Paragraph("No near-duplicate or potential-match findings were found.", body))

    thresholds = report["thresholds"]
    story += [Paragraph("Methodology and Thresholds", heading)]
    story.append(Paragraph(
        f"Near-duplicate threshold: {thresholds['near_duplicate_max_mean_distance']} mean Hamming "
        f"distance. Potential-match threshold: "
        f"{thresholds['potential_match_max_mean_distance']} mean Hamming distance. "
        f"{thresholds['rule']}", body))

    story += [Paragraph("Technical Limitations and Forensic Disclaimer", heading)]
    for limitation in report["limitations"]:
        story.append(Paragraph(f"• {_escape(limitation)}", small))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(report["disclaimer"], body))

    story += [Paragraph("Chain of Custody", heading)]
    chain = report.get("chain_of_custody", [])
    if chain:
        chain_rows = [["Timestamp", "Action", "Case / Evidence", "User", "Details"]]
        for activity in chain:
            chain_rows.append([
                activity["occurred_at"],
                activity["action_type"],
                f"{activity.get('case_id') or '-'} / "
                f"{activity.get('evidence_id') or '-'}",
                activity["user_identity"],
                Paragraph(_escape(activity["details"]), small),
            ])
        story.append(_table(chain_rows, [31 * mm, 31 * mm, 43 * mm, 24 * mm, 41 * mm]))
        integrity = report.get("chain_integrity", {})
        story.append(Paragraph(
            f"Hash-chain integrity: {'VALID' if integrity.get('valid') else 'INVALID'} "
            f"({integrity.get('entries_checked', 0)} entries checked).", body))
        story.append(Paragraph(
            "Hash chaining detects changed entries only when the stored records and "
            "verification process are trusted. It does not by itself guarantee tamper-proof "
            "storage; use protected database backups, write-protected storage and independent "
            "verification for forensic assurance.", body))
    else:
        story.append(Paragraph("No chain-of-custody activities were recorded.", body))

    doc.build(story)
    return output.getvalue()
