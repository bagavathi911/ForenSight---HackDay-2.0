"""Append-only chain-of-custody persistence and integrity verification."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Optional

from flask import has_request_context, request

from utils.common import utc_now_iso

FILE_UPLOAD = "FILE_UPLOAD"
FILE_VIEW = "FILE_VIEW"
FILE_DOWNLOAD = "FILE_DOWNLOAD"
FILE_RENAME = "FILE_RENAME"
FILE_MOVE = "FILE_MOVE"
FILE_DELETE = "FILE_DELETE"
DUPLICATE_DETECTION = "DUPLICATE_DETECTION"
DUPLICATE_COMPARISON = "DUPLICATE_COMPARISON"
REPORT_GENERATED = "REPORT_GENERATED"

ACTION_TYPES = (
    FILE_UPLOAD, FILE_VIEW, FILE_DOWNLOAD, FILE_RENAME, FILE_MOVE, FILE_DELETE,
    DUPLICATE_DETECTION, DUPLICATE_COMPARISON, REPORT_GENERATED,
)


def current_user_identity() -> str:
    if not has_request_context():
        return "anonymous"
    body = request.get_json(silent=True)
    if isinstance(body, dict) and "password" in body:
        return "administrator"
    if request.headers.get("X-Admin-Password"):
        return "administrator"
    return "anonymous"


def _details_json(details: Optional[dict]) -> str:
    return json.dumps(details or {}, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True)


def _entry_hash(activity_id: str, case_id: Optional[str], evidence_id: Optional[str],
                action_type: str, original_value: Optional[str],
                new_value: Optional[str], user_identity: str,
                occurred_at: str, details: str, previous_hash: Optional[str]) -> str:
    payload = {
        "id": activity_id,
        "case_id": case_id,
        "evidence_id": evidence_id,
        "action_type": action_type,
        "original_value": original_value,
        "new_value": new_value,
        "user_identity": user_identity,
        "occurred_at": occurred_at,
        "details": details,
        "previous_hash": previous_hash,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def record_activity(db: sqlite3.Connection, *, action_type: str,
                    case_id: Optional[str] = None,
                    evidence_id: Optional[str] = None,
                    original_value: Optional[str] = None,
                    new_value: Optional[str] = None,
                    details: Optional[dict] = None,
                    user_identity: Optional[str] = None) -> dict:
    if action_type not in ACTION_TYPES:
        raise ValueError(f"Unsupported custody action: {action_type}")
    activity_id = str(uuid.uuid4())
    occurred_at = utc_now_iso()
    identity = user_identity or current_user_identity()
    details_json = _details_json(details)
    previous = db.execute(
        "SELECT entry_hash FROM custody_activities WHERE case_id IS ? "
        "ORDER BY rowid DESC LIMIT 1", (case_id,)).fetchone()
    previous_hash = previous["entry_hash"] if previous else None
    entry_hash = _entry_hash(
        activity_id, case_id, evidence_id, action_type, original_value,
        new_value, identity, occurred_at, details_json, previous_hash)
    db.execute(
        """INSERT INTO custody_activities
           (id, case_id, evidence_id, action_type, original_value, new_value,
            user_identity, occurred_at, details, previous_hash, entry_hash)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (activity_id, case_id, evidence_id, action_type, original_value,
         new_value, identity, occurred_at, details_json, previous_hash, entry_hash))
    return {
        "activity_id": activity_id,
        "case_id": case_id,
        "evidence_id": evidence_id,
        "action_type": action_type,
        "original_value": original_value,
        "new_value": new_value,
        "user_identity": identity,
        "occurred_at": occurred_at,
        "details": details or {},
        "previous_hash": previous_hash,
        "entry_hash": entry_hash,
    }


def _row_to_dict(row: sqlite3.Row) -> dict:
    details = json.loads(row["details"])
    return {
        "activity_id": row["id"],
        "case_id": row["case_id"],
        "evidence_id": row["evidence_id"],
        "action_type": row["action_type"],
        "original_value": row["original_value"],
        "new_value": row["new_value"],
        "user_identity": row["user_identity"],
        "occurred_at": row["occurred_at"],
        "details": details,
        "previous_hash": row["previous_hash"],
        "entry_hash": row["entry_hash"],
    }


def _parse_bound(value: Optional[str], name: str, end: bool = False) -> Optional[str]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        if len(value) == 10:
            parsed = parsed.replace(
                hour=23, minute=59, second=59, microsecond=999999) if end else parsed.replace(
                    hour=0, minute=0, second=0, microsecond=0)
        return parsed.astimezone(timezone.utc).isoformat()
    except ValueError:
        raise ValueError(f"'{name}' must be an ISO-8601 date or timestamp.")


def list_activities(db: sqlite3.Connection, *, case_id: Optional[str] = None,
                    evidence_id: Optional[str] = None,
                    action_type: Optional[str] = None,
                    date_from: Optional[str] = None,
                    date_to: Optional[str] = None) -> list[dict]:
    where, params = [], []
    if case_id is not None:
        where.append("case_id = ?")
        params.append(case_id)
    if evidence_id:
        where.append("evidence_id = ?")
        params.append(evidence_id)
    if action_type:
        where.append("action_type = ?")
        params.append(action_type)
    start = _parse_bound(date_from, "date_from")
    finish = _parse_bound(date_to, "date_to", end=True)
    if start:
        where.append("occurred_at >= ?")
        params.append(start)
    if finish:
        where.append("occurred_at <= ?")
        params.append(finish)
    clause = " WHERE " + " AND ".join(where) if where else ""
    rows = db.execute(
        "SELECT * FROM custody_activities" + clause +
        " ORDER BY occurred_at ASC, rowid ASC", params).fetchall()
    return [_row_to_dict(row) for row in rows]


def _chain_integrity(rows: list[sqlite3.Row]) -> tuple[bool, Optional[str]]:
    previous_hash = None
    for row in rows:
        expected = _entry_hash(
            row["id"], row["case_id"], row["evidence_id"], row["action_type"],
            row["original_value"], row["new_value"], row["user_identity"],
            row["occurred_at"], row["details"], row["previous_hash"])
        if row["previous_hash"] != previous_hash or row["entry_hash"] != expected:
            return False, row["id"]
        previous_hash = row["entry_hash"]
    return True, None


def verify_integrity(db: sqlite3.Connection,
                     case_id: Optional[str] = None) -> dict:
    if case_id is not None:
        case_ids = [case_id]
    else:
        case_ids = [row["case_id"] for row in db.execute(
            "SELECT DISTINCT case_id FROM custody_activities ORDER BY case_id")]
    checked = 0
    valid = True
    first_broken_id = None
    for current_case_id in case_ids:
        rows = db.execute(
            "SELECT * FROM custody_activities WHERE case_id IS ? "
            "ORDER BY rowid ASC", (current_case_id,)).fetchall()
        checked += len(rows)
        chain_valid, broken_id = _chain_integrity(rows)
        if not chain_valid:
            valid = False
            first_broken_id = broken_id
            break
    return {
        "valid": valid,
        "entries_checked": checked,
        "first_broken_id": first_broken_id,
    }
