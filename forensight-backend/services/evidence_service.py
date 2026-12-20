"""Evidence persistence, upload pipeline and serialisation (internal paths are never exposed)."""
from __future__ import annotations

import os
import sqlite3
import uuid
from typing import Optional

from flask import current_app

from database.db import get_db, transaction
from services import clustering_service, comparison_service, custody_service
from services.file_processor import file_category, validate_generic_file
from services.fingerprint_service import FingerprintError, compute_generic_fingerprint
from services.hash_service import compute_perceptual_hashes, sha256_hex
from services.image_processor import (
    ImageValidationError, get_extension, sanitize_filename, validate_image,
)
from utils.common import utc_now_iso


def row_to_summary(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "original_filename": row["original_filename"],
        "case_id": row["case_id"] if "case_id" in row.keys() else None,
        "folder_id": row["folder_id"] if "folder_id" in row.keys() else None,
        "file_format": row["file_format"],
        "category": file_category(row["file_format"]),
        "file_size": row["file_size"],
        "width": row["width"],
        "height": row["height"],
        "uploaded_at": row["uploaded_at"],
        "sha256": row["sha256"],
        "phash": row["phash"],
        "dhash": row["dhash"],
        "image_url": f"/api/evidence/{row['id']}/image",
    }


def get_evidence_row(db: sqlite3.Connection, evidence_id: str) -> Optional[sqlite3.Row]:
    return db.execute("SELECT * FROM evidence WHERE id = ?", (evidence_id,)).fetchone()


def delete_evidence(evidence_id: str) -> Optional[sqlite3.Row]:
    """Delete evidence and its comparisons, rebuild clusters, then remove the stored image."""
    db = get_db()
    row = get_evidence_row(db, evidence_id)
    if row is None:
        return None

    with transaction() as db:
        delete_evidence_rows_tx(db, [evidence_id])

    _remove_stored_files([row])
    return row


def delete_evidence_rows_tx(db: sqlite3.Connection, evidence_ids: list[str]) -> list[sqlite3.Row]:
    """Delete evidence rows in the caller's transaction and rebuild clusters."""
    if not evidence_ids:
        return []
    marks = ",".join("?" * len(evidence_ids))
    rows = db.execute(
        f"SELECT * FROM evidence WHERE id IN ({marks})", evidence_ids).fetchall()
    for row in rows:
        custody_service.record_activity(
            db, action_type=custody_service.FILE_DELETE,
            case_id=row["case_id"], evidence_id=row["id"],
            original_value=row["original_filename"],
            details={"folder_id": row["folder_id"], "stored_filename": row["stored_filename"]})
    db.execute(f"DELETE FROM evidence WHERE id IN ({marks})", evidence_ids)
    clustering_service.rebuild_clusters(
        db, current_app.config["CLUSTER_INCLUDE_POTENTIAL"])
    return rows


def _remove_stored_files(rows: list[sqlite3.Row]) -> None:
    evidence_dir = current_app.config["EVIDENCE_DIR"]
    for row in rows:
        path = os.path.join(evidence_dir, row["stored_filename"])
        try:
            os.remove(path)
        except FileNotFoundError:
            current_app.logger.warning("Stored evidence file was already absent: %s", path)


def get_related(db: sqlite3.Connection, evidence_id: str) -> list[dict]:
    rows = db.execute(
        """SELECT c.*, e1.original_filename AS filename_1, e2.original_filename AS filename_2
           FROM comparisons c JOIN evidence e1 ON e1.id = c.evidence_id_1
           JOIN evidence e2 ON e2.id = c.evidence_id_2
           WHERE (c.evidence_id_1 = ? OR c.evidence_id_2 = ?) AND c.classification != 'No Match'
           ORDER BY c.similarity_score DESC""", (evidence_id, evidence_id)).fetchall()
    related = []
    for r in rows:
        first = r["evidence_id_1"] == evidence_id
        related.append({
            "evidence_id": r["evidence_id_2"] if first else r["evidence_id_1"],
            "original_filename": r["filename_2"] if first else r["filename_1"],
            "classification": r["classification"],
            "sha256_match": bool(r["sha256_match"]),
            "phash_distance": r["phash_distance"],
            "dhash_distance": r["dhash_distance"],
            "similarity_score": r["similarity_score"],
        })
    return related


def build_detail(db: sqlite3.Connection, row: sqlite3.Row, statuses: dict) -> dict:
    detail = row_to_summary(row)
    status = statuses.get(row["id"], {"status": "unique", "status_label": "Unique", "duplicate_of": None})
    related = get_related(db, row["id"])
    cluster = db.execute("SELECT cluster_id FROM cluster_members WHERE evidence_id = ?", (row["id"],)).fetchone()
    detail.update({
        "duplicate_status": status["status"],
        "duplicate_status_label": status["status_label"],
        "duplicate_of": status["duplicate_of"],
        "cluster_id": cluster["cluster_id"] if cluster else None,
        "related_evidence_ids": [r["evidence_id"] for r in related],
        "related_evidence": related,
    })
    return detail


def list_evidence(db: sqlite3.Connection, *, status: Optional[str], query: Optional[str],
                  limit: int, offset: int) -> tuple[list[dict], int]:
    statuses = comparison_service.compute_statuses(db)
    rows = db.execute(
        """SELECT e.*, cm.cluster_id FROM evidence e
           LEFT JOIN cluster_members cm ON cm.evidence_id = e.id ORDER BY e.rowid DESC""").fetchall()
    q = query.lower() if query else None
    items = []
    for r in rows:
        st = statuses[r["id"]]
        if status and st["status"] != status:
            continue
        if q and q not in r["original_filename"].lower():
            continue
        item = row_to_summary(r)
        item.update({"duplicate_status": st["status"], "duplicate_status_label": st["status_label"],
                     "duplicate_of": st["duplicate_of"], "cluster_id": r["cluster_id"]})
        items.append(item)
    return items[offset: offset + limit], len(items)


def recent_uploads(db: sqlite3.Connection, limit: int) -> list[dict]:
    statuses = comparison_service.compute_statuses(db)
    rows = db.execute("SELECT * FROM evidence ORDER BY rowid DESC LIMIT ?", (limit,)).fetchall()
    return [{**row_to_summary(r), "duplicate_status": statuses[r["id"]]["status"],
             "duplicate_status_label": statuses[r["id"]]["status_label"]} for r in rows]


def process_upload(files, *, case_id: Optional[str] = None,
                   folder_id: Optional[str] = None) -> tuple[list[str], list[dict]]:
    """Validate, hash, store and compare each file. Returns (saved_ids, rejected).

    Each file is handled independently: a bad file is rejected without affecting the others.
    The image is written to disk first (never overwriting), then the DB rows are committed in
    one transaction; if the DB step fails the stored file is removed again.
    """
    cfg = current_app.config
    max_bytes = cfg["MAX_FILE_SIZE_MB"] * 1024 * 1024
    thresholds = comparison_service.get_thresholds(cfg)
    saved: list[str] = []
    rejected: list[dict] = []

    for fs in files:
        original = sanitize_filename(fs.filename)
        stored_path: Optional[str] = None
        try:
            data = fs.read(max_bytes + 1)
            ext = get_extension(original)
            if ext in cfg["IMAGE_EXTENSIONS"]:
                processed = validate_image(
                    data, original,
                    allowed_extensions=cfg["IMAGE_EXTENSIONS"], max_size_bytes=max_bytes,
                    max_dimension=cfg["MAX_IMAGE_DIMENSION"],
                    min_dimension=cfg["MIN_IMAGE_DIMENSION"],
                    max_pixels=cfg["MAX_IMAGE_PIXELS"])
                phash, dhash = compute_perceptual_hashes(processed.normalized)
                file_format = processed.file_format
                width, height = processed.width, processed.height
                stored_ext = processed.extension
            elif ext in cfg["GENERIC_EXTENSIONS"]:
                validate_generic_file(
                    data, original, allowed_extensions=cfg["GENERIC_EXTENSIONS"],
                    max_size_bytes=max_bytes)
                file_format = ext.upper()
                width = height = 0
                phash = dhash = compute_generic_fingerprint(data, file_format)
                stored_ext = ext
            else:
                raise ImageValidationError(
                    "UNSUPPORTED_EXTENSION",
                    f"Extension '.{ext}' is not supported. Allowed: "
                    + ", ".join(sorted(cfg["ALLOWED_EXTENSIONS"])) + ".")

            evidence_id = str(uuid.uuid4())
            stored_filename = f"{evidence_id}.{stored_ext}"
            stored_path = os.path.join(cfg["EVIDENCE_DIR"], stored_filename)
            with open(stored_path, "xb") as fh:          # "x" = never overwrite
                fh.write(data)

            new_row = {
                "id": evidence_id, "sha256": sha256_hex(data), "phash": phash, "dhash": dhash,
                "file_format": file_format,
            }
            with transaction() as db:
                existing = db.execute(
                    "SELECT id, sha256, phash, dhash, file_format FROM evidence").fetchall()
                db.execute(
                    """INSERT INTO evidence (id, original_filename, stored_filename, file_format,
                       file_size, width, height, sha256, phash, dhash, uploaded_at, case_id, folder_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (evidence_id, original, stored_filename, file_format, len(data),
                     width, height, new_row["sha256"], phash, dhash, utc_now_iso(),
                     case_id, folder_id))
                comparison_count = comparison_service.compare_and_store(
                    db, new_row, existing, thresholds)
                custody_service.record_activity(
                    db, action_type=custody_service.FILE_UPLOAD,
                    case_id=case_id, evidence_id=evidence_id,
                    original_value=original, new_value=evidence_id,
                    details={
                        "filename": original,
                        "file_format": file_format,
                        "file_size": len(data),
                        "folder_id": folder_id,
                    })
                comparison_rows = db.execute(
                    """SELECT evidence_id_1, evidence_id_2, classification,
                              similarity_score FROM comparisons
                       WHERE evidence_id_1 = ? OR evidence_id_2 = ?
                       ORDER BY id""", (evidence_id, evidence_id)).fetchall()
                custody_service.record_activity(
                    db, action_type=custody_service.DUPLICATE_DETECTION,
                    case_id=case_id, evidence_id=evidence_id,
                    details={
                        "comparison_count": comparison_count,
                        "comparisons": [dict(row) for row in comparison_rows],
                    })
            saved.append(evidence_id)
        except (ImageValidationError, FingerprintError) as exc:
            rejected.append({"filename": original, "code": exc.code, "message": exc.message})
        except Exception:
            current_app.logger.exception("Upload failed for %s", original)
            if stored_path and os.path.exists(stored_path):
                os.remove(stored_path)
            rejected.append({"filename": original, "code": "UPLOAD_FAILED",
                             "message": "The file could not be processed."})

    if saved:
        clustering_service.rebuild_clusters_tx(cfg["CLUSTER_INCLUDE_POTENTIAL"])
    return saved, rejected


def get_saved_details(evidence_ids: list[str]) -> list[dict]:
    db = get_db()
    statuses = comparison_service.compute_statuses(db)
    return [build_detail(db, get_evidence_row(db, eid), statuses) for eid in evidence_ids]
