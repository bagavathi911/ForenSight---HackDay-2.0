"""Case/folder hierarchy, placement, movement and deletion."""
from __future__ import annotations

import os
import sqlite3
import uuid
from typing import Optional

from flask import current_app

from database.db import get_db, transaction
from services import clustering_service, comparison_service, custody_service, evidence_service
from utils.common import utc_now_iso
from utils.errors import ApiError


def _name(value: Optional[str], label: str) -> str:
    name = (value or "").strip()
    if not name:
        raise ApiError("MISSING_PARAMETER", f"'{label}' is required.", 400)
    if len(name) > 200:
        raise ApiError("INVALID_PARAMETER", f"'{label}' is too long.", 400)
    return name


def _case(db: sqlite3.Connection, case_id: str) -> sqlite3.Row:
    row = db.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
    if row is None:
        raise ApiError("CASE_NOT_FOUND", f"Case '{case_id}' not found.", 404)
    return row


def validate_placement(case_id: str, folder_id: Optional[str]) -> None:
    db = get_db()
    _case(db, case_id)
    if folder_id:
        _folder(db, case_id, folder_id)


def _folder(db: sqlite3.Connection, case_id: str, folder_id: str) -> sqlite3.Row:
    row = db.execute(
        "SELECT * FROM folders WHERE id = ? AND case_id = ?", (folder_id, case_id)).fetchone()
    if row is None:
        raise ApiError("FOLDER_NOT_FOUND", f"Folder '{folder_id}' not found.", 404)
    return row


def _folder_ids(db: sqlite3.Connection, case_id: str, folder_ids: list[str]) -> list[str]:
    result = []
    for folder_id in folder_ids:
        _folder(db, case_id, folder_id)
        if folder_id not in result:
            result.append(folder_id)
    return result


def _evidence_ids(db: sqlite3.Connection, case_id: str, evidence_ids: list[str]) -> list[str]:
    result = []
    for evidence_id in evidence_ids:
        row = db.execute(
            "SELECT id FROM evidence WHERE id = ? AND case_id = ?", (evidence_id, case_id)).fetchone()
        if row is None:
            raise ApiError(
                "EVIDENCE_NOT_FOUND", f"Evidence '{evidence_id}' not found in this case.", 404)
        if evidence_id not in result:
            result.append(evidence_id)
    return result


def _descendant_ids(db: sqlite3.Connection, folder_ids: list[str]) -> list[str]:
    if not folder_ids:
        return []
    marks = ",".join("?" * len(folder_ids))
    rows = db.execute(
        f"""WITH RECURSIVE descendants(id) AS (
              SELECT id FROM folders WHERE id IN ({marks})
              UNION ALL
              SELECT f.id FROM folders f JOIN descendants d ON f.parent_id = d.id
            )
            SELECT id FROM descendants""", folder_ids).fetchall()
    return [row["id"] for row in rows]


def _folder_impact(db: sqlite3.Connection, case_id: str, folder_id: str) -> dict:
    _folder(db, case_id, folder_id)
    descendants = _descendant_ids(db, [folder_id])
    marks = ",".join("?" * len(descendants))
    file_count = db.execute(
        f"SELECT COUNT(*) FROM evidence WHERE folder_id IN ({marks})", descendants).fetchone()[0]
    return {
        "folder_count": len(descendants),
        "subfolder_count": len(descendants) - 1,
        "file_count": file_count,
    }


def _case_impact(db: sqlite3.Connection, case_id: str) -> dict:
    _case(db, case_id)
    folder_count = db.execute(
        "SELECT COUNT(*) FROM folders WHERE case_id = ?", (case_id,)).fetchone()[0]
    file_count = db.execute(
        "SELECT COUNT(*) FROM evidence WHERE case_id = ?", (case_id,)).fetchone()[0]
    return {"folder_count": folder_count, "subfolder_count": folder_count,
            "file_count": file_count}


def _remove_files(rows: list[sqlite3.Row]) -> None:
    evidence_dir = current_app.config["EVIDENCE_DIR"]
    for row in rows:
        path = os.path.join(evidence_dir, row["stored_filename"])
        try:
            os.remove(path)
        except FileNotFoundError:
            current_app.logger.warning("Stored evidence file was already absent: %s", path)


def list_cases() -> list[dict]:
    db = get_db()
    rows = db.execute(
        """SELECT c.*, COUNT(DISTINCT f.id) AS folder_count,
                  COUNT(DISTINCT e.id) AS file_count
           FROM cases c
           LEFT JOIN folders f ON f.case_id = c.id
           LEFT JOIN evidence e ON e.case_id = c.id
           GROUP BY c.id ORDER BY c.created_at, c.rowid""").fetchall()
    return [{**dict(row), "folder_count": row["folder_count"], "file_count": row["file_count"]}
            for row in rows]


def create_case(name: str) -> dict:
    name = _name(name, "case name")
    case_id = str(uuid.uuid4())
    with transaction() as db:
        db.execute(
            "INSERT INTO cases (id, name, created_at) VALUES (?, ?, ?)",
            (case_id, name, utc_now_iso()))
    return {"id": case_id, "name": name, "folder_count": 0, "file_count": 0}


def rename_case(case_id: str, name: str) -> dict:
    name = _name(name, "case name")
    with transaction() as db:
        _case(db, case_id)
        db.execute("UPDATE cases SET name = ? WHERE id = ?", (name, case_id))
    return {"id": case_id, "name": name}


def get_case_tree(case_id: str) -> dict:
    db = get_db()
    case = _case(db, case_id)
    rows = db.execute(
        """SELECT f.*, COUNT(e.id) AS file_count
           FROM folders f LEFT JOIN evidence e ON e.folder_id = f.id
           WHERE f.case_id = ? GROUP BY f.id ORDER BY f.created_at, f.rowid""",
        (case_id,)).fetchall()
    by_id = {row["id"]: {
        "id": row["id"], "name": row["name"], "parent_id": row["parent_id"],
        "created_at": row["created_at"], "file_count": row["file_count"], "subfolders": [],
    } for row in rows}
    roots = []
    for folder in by_id.values():
        parent = by_id.get(folder["parent_id"])
        if parent:
            parent["subfolders"].append(folder)
        else:
            roots.append(folder)
    return {"id": case["id"], "name": case["name"], "created_at": case["created_at"],
            "folders": roots}


def create_folder(case_id: str, parent_id: Optional[str], name: str) -> dict:
    name = _name(name, "folder name")
    folder_id = str(uuid.uuid4())
    with transaction() as db:
        _case(db, case_id)
        if parent_id:
            _folder(db, case_id, parent_id)
        existing = db.execute(
            "SELECT id FROM folders WHERE case_id = ? AND parent_id IS ? AND name = ?",
            (case_id, parent_id, name)).fetchone()
        if existing:
            raise ApiError("FOLDER_EXISTS", "A folder with this name already exists.", 409)
        db.execute(
            "INSERT INTO folders (id, case_id, parent_id, name, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (folder_id, case_id, parent_id, name, utc_now_iso()))
    return {"id": folder_id, "case_id": case_id, "parent_id": parent_id,
            "name": name, "file_count": 0, "subfolders": []}


def rename_folder(case_id: str, folder_id: str, name: str) -> dict:
    name = _name(name, "folder name")
    with transaction() as db:
        folder = _folder(db, case_id, folder_id)
        existing = db.execute(
            "SELECT id FROM folders WHERE case_id = ? AND parent_id IS ? AND name = ? AND id != ?",
            (case_id, folder["parent_id"], name, folder_id)).fetchone()
        if existing:
            raise ApiError("FOLDER_EXISTS", "A folder with this name already exists.", 409)
        db.execute("UPDATE folders SET name = ? WHERE id = ?", (name, folder_id))
    return {"id": folder_id, "name": name}


def rename_file(case_id: str, evidence_id: str, name: str) -> dict:
    name = _name(name, "file name")
    with transaction() as db:
        row = db.execute(
            "SELECT id, original_filename, folder_id FROM evidence "
            "WHERE id = ? AND case_id = ?", (evidence_id, case_id)).fetchone()
        if row is None:
            raise ApiError("EVIDENCE_NOT_FOUND", "Evidence not found in this case.", 404)
        db.execute(
            "UPDATE evidence SET original_filename = ? WHERE id = ?", (name, evidence_id))
        custody_service.record_activity(
            db, action_type=custody_service.FILE_RENAME,
            case_id=case_id, evidence_id=evidence_id,
            original_value=row["original_filename"], new_value=name,
            details={"folder_id": row["folder_id"]})
    return {"id": evidence_id, "original_filename": name}


def list_contents(case_id: str, folder_id: Optional[str], query: Optional[str] = None) -> dict:
    db = get_db()
    _case(db, case_id)
    if folder_id:
        _folder(db, case_id, folder_id)
    q = query.lower() if query else None
    folder_rows = db.execute(
        "SELECT * FROM folders WHERE case_id = ? AND parent_id IS ? ORDER BY name",
        (case_id, folder_id)).fetchall()
    evidence_rows = db.execute(
        "SELECT e.*, cm.cluster_id FROM evidence e "
        "LEFT JOIN cluster_members cm ON cm.evidence_id = e.id "
        "WHERE e.case_id = ? AND e.folder_id IS ? ORDER BY e.rowid DESC",
        (case_id, folder_id)).fetchall()
    statuses = comparison_service.compute_statuses(db)
    folders = []
    for row in folder_rows:
        if q and q not in row["name"].lower():
            continue
        folders.append({
            "id": row["id"], "name": row["name"], "parent_id": row["parent_id"],
            "created_at": row["created_at"], "type": "folder",
        })
    files = []
    for row in evidence_rows:
        if q and q not in row["original_filename"].lower():
            continue
        item = evidence_service.row_to_summary(row)
        status = statuses[row["id"]]
        item.update({
            "type": "file", "duplicate_status": status["status"],
            "duplicate_status_label": status["status_label"],
            "duplicate_of": status["duplicate_of"], "cluster_id": row["cluster_id"],
        })
        files.append(item)
    return {"case_id": case_id, "folder_id": folder_id, "folders": folders,
            "files": files, "folder_count": len(folders), "file_count": len(files)}


def move_file(case_id: str, evidence_id: str, destination_folder_id: Optional[str]) -> dict:
    with transaction() as db:
        _case(db, case_id)
        _evidence_ids(db, case_id, [evidence_id])
        row = db.execute(
            "SELECT folder_id FROM evidence WHERE id = ?", (evidence_id,)).fetchone()
        if destination_folder_id:
            _folder(db, case_id, destination_folder_id)
        db.execute(
            "UPDATE evidence SET folder_id = ? WHERE id = ?", (destination_folder_id, evidence_id))
        custody_service.record_activity(
            db, action_type=custody_service.FILE_MOVE,
            case_id=case_id, evidence_id=evidence_id,
            original_value=row["folder_id"], new_value=destination_folder_id,
            details={"destination_folder_id": destination_folder_id})
    return {"id": evidence_id, "folder_id": destination_folder_id}


def move_folder(case_id: str, folder_id: str, destination_folder_id: Optional[str]) -> dict:
    with transaction() as db:
        _case(db, case_id)
        _folder(db, case_id, folder_id)
        if destination_folder_id:
            _folder(db, case_id, destination_folder_id)
        if destination_folder_id:
            descendants = _descendant_ids(db, [folder_id])
            if destination_folder_id in descendants:
                raise ApiError(
                    "INVALID_MOVE", "A folder cannot be moved into itself or a child folder.", 400)
        db.execute(
            "UPDATE folders SET parent_id = ? WHERE id = ?", (destination_folder_id, folder_id))
    return {"id": folder_id, "parent_id": destination_folder_id}


def folder_impact(case_id: str, folder_id: str) -> dict:
    return _folder_impact(get_db(), case_id, folder_id)


def case_impact(case_id: str) -> dict:
    return _case_impact(get_db(), case_id)


def _delete_folders_tx(db: sqlite3.Connection, case_id: str, folder_ids: list[str]) -> list[sqlite3.Row]:
    folder_ids = _folder_ids(db, case_id, folder_ids)
    descendants = _descendant_ids(db, folder_ids)
    marks = ",".join("?" * len(descendants))
    evidence_rows = db.execute(
        f"SELECT * FROM evidence WHERE folder_id IN ({marks})", descendants).fetchall()
    evidence_service.delete_evidence_rows_tx(db, [row["id"] for row in evidence_rows])
    db.execute(
        f"DELETE FROM folders WHERE case_id = ? AND id IN ({marks})",
        [case_id] + descendants)
    clustering_service.rebuild_clusters(db, current_app.config["CLUSTER_INCLUDE_POTENTIAL"])
    return evidence_rows


def delete_folder(case_id: str, folder_id: str) -> dict:
    with transaction() as db:
        impact = _folder_impact(db, case_id, folder_id)
        rows = _delete_folders_tx(db, case_id, [folder_id])
    _remove_files(rows)
    return {"id": folder_id, "impact": impact}


def delete_file(case_id: str, evidence_id: str) -> dict:
    with transaction() as db:
        _case(db, case_id)
        _evidence_ids(db, case_id, [evidence_id])
        rows = evidence_service.delete_evidence_rows_tx(db, [evidence_id])
    _remove_files(rows)
    return {"id": evidence_id, "original_filename": rows[0]["original_filename"]}


def delete_case(case_id: str) -> dict:
    with transaction() as db:
        impact = _case_impact(db, case_id)
        rows = db.execute(
            "SELECT * FROM evidence WHERE case_id = ?", (case_id,)).fetchall()
        evidence_service.delete_evidence_rows_tx(db, [row["id"] for row in rows])
        db.execute("DELETE FROM cases WHERE id = ?", (case_id,))
        clustering_service.rebuild_clusters(db, current_app.config["CLUSTER_INCLUDE_POTENTIAL"])
    _remove_files(rows)
    return {"id": case_id, "impact": impact}


def bulk(case_id: str, action: str, evidence_ids: list[str],
         folder_ids: list[str], destination_folder_id: Optional[str]) -> dict:
    if action not in {"delete", "move"}:
        raise ApiError("INVALID_PARAMETER", "'action' must be delete or move.", 400)
    with transaction() as db:
        _case(db, case_id)
        evidence_ids = _evidence_ids(db, case_id, evidence_ids)
        folder_ids = _folder_ids(db, case_id, folder_ids)
        if action == "delete":
            rows = []
            if evidence_ids:
                rows.extend(evidence_service.delete_evidence_rows_tx(db, evidence_ids))
            if folder_ids:
                rows.extend(_delete_folders_tx(db, case_id, folder_ids))
            clustering_service.rebuild_clusters(
                db, current_app.config["CLUSTER_INCLUDE_POTENTIAL"])
        else:
            if destination_folder_id:
                _folder(db, case_id, destination_folder_id)
            if evidence_ids:
                for evidence_id in evidence_ids:
                    row = db.execute(
                        "SELECT folder_id FROM evidence WHERE id = ?", (evidence_id,)).fetchone()
                    custody_service.record_activity(
                        db, action_type=custody_service.FILE_MOVE,
                        case_id=case_id, evidence_id=evidence_id,
                        original_value=row["folder_id"], new_value=destination_folder_id,
                        details={"destination_folder_id": destination_folder_id,
                                 "bulk": True})
                db.executemany(
                    "UPDATE evidence SET folder_id = ? WHERE id = ?",
                    [(destination_folder_id, evidence_id) for evidence_id in evidence_ids])
            if folder_ids:
                descendants = _descendant_ids(db, folder_ids)
                if destination_folder_id and destination_folder_id in descendants:
                    raise ApiError(
                        "INVALID_MOVE", "A folder cannot be moved into itself or a child folder.", 400)
                db.executemany(
                    "UPDATE folders SET parent_id = ? WHERE id = ?",
                    [(destination_folder_id, folder_id) for folder_id in folder_ids])
            rows = []
    if action == "delete":
        _remove_files(rows)
    return {
        "action": action, "evidence_count": len(evidence_ids),
        "folder_count": len(folder_ids), "destination_folder_id": destination_folder_id,
    }
