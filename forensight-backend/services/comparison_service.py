"""Pairwise comparison, classification, duplicate status and comparison queries."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Mapping, Optional

from services.hash_service import MAX_DISTANCE, hamming_distance, similarity_score
from services.file_processor import file_category
from utils.common import utc_now_iso

EXACT = "Exact Duplicate"
NEAR = "Near Duplicate"
POTENTIAL = "Potential Match"
NO_MATCH = "No Match"
CLASSIFICATIONS = [EXACT, NEAR, POTENTIAL, NO_MATCH]

STATUS_LABELS = {
    "exact_duplicate": "Exact Duplicate",
    "near_duplicate": "Near Duplicate",
    "unique": "Unique",
}


@dataclass(frozen=True)
class Thresholds:
    high: int        # mean Hamming distance <= high      -> Near Duplicate
    potential: int   # mean Hamming distance <= potential -> Potential Match


def get_thresholds(config: Mapping[str, Any]) -> Thresholds:
    return Thresholds(int(config["HIGH_SIMILARITY_MAX_DISTANCE"]),
                      int(config["POTENTIAL_MATCH_MAX_DISTANCE"]))


def validate_thresholds(t: Thresholds) -> None:
    if not (0 <= t.high <= t.potential <= MAX_DISTANCE):
        raise ValueError(
            f"Thresholds must satisfy 0 <= HIGH ({t.high}) <= POTENTIAL ({t.potential}) <= {MAX_DISTANCE}.")


def classify(sha_match: bool, phash_d: int, dhash_d: int, t: Thresholds) -> str:
    """SHA-256 match -> Exact. Otherwise classify by the mean of pHash and dHash distances."""
    if sha_match:
        return EXACT
    mean_distance = (phash_d + dhash_d) / 2
    if mean_distance <= t.high:
        return NEAR
    if mean_distance <= t.potential:
        return POTENTIAL
    return NO_MATCH


def compare_hashes(a: Mapping[str, Any], b: Mapping[str, Any], t: Thresholds) -> dict:
    """Compare two evidence rows (needs sha256, phash, dhash)."""
    sha_match = a["sha256"] == b["sha256"]
    a_format = a["file_format"] if "file_format" in a.keys() else "PNG"
    b_format = b["file_format"] if "file_format" in b.keys() else "PNG"
    if sha_match:
        p = d = 0
    elif file_category(a_format) == file_category(b_format):
        p = hamming_distance(a["phash"], b["phash"])
        d = hamming_distance(a["dhash"], b["dhash"])
    else:
        p = d = MAX_DISTANCE
    return {
        "sha256_match": sha_match,
        "phash_distance": p,
        "dhash_distance": d,
        "similarity_score": similarity_score(p, d),
        "classification": classify(
            sha_match, p, d,
            Thresholds(max(t.high, 12), max(t.potential, 20))
            if file_category(a_format) != "image" else t),
    }


def compare_and_store(db: sqlite3.Connection, new: Mapping[str, Any],
                      existing: list[Mapping[str, Any]], t: Thresholds) -> int:
    """Compare a new evidence row with every existing one and store one row per pair."""
    now = utc_now_iso()
    rows = []
    for other in existing:
        if other["id"] == new["id"]:
            continue
        a, b = (new, other) if new["id"] < other["id"] else (other, new)
        r = compare_hashes(a, b, t)
        rows.append((a["id"], b["id"], int(r["sha256_match"]), r["phash_distance"],
                     r["dhash_distance"], r["similarity_score"], r["classification"], now))
    db.executemany(
        """INSERT INTO comparisons (evidence_id_1, evidence_id_2, sha256_match, phash_distance,
           dhash_distance, similarity_score, classification, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", rows)
    return len(rows)


def reclassify_all(db: sqlite3.Connection, t: Thresholds) -> int:
    """Re-apply the current thresholds to every stored comparison. Returns rows changed."""
    updates = []
    for row in db.execute(
            "SELECT c.id, c.sha256_match, c.phash_distance, c.dhash_distance, "
            "c.classification, e1.file_format AS format_1, e2.file_format AS format_2 "
            "FROM comparisons c JOIN evidence e1 ON e1.id = c.evidence_id_1 "
            "JOIN evidence e2 ON e2.id = c.evidence_id_2"):
        category_t = (Thresholds(max(t.high, 12), max(t.potential, 20))
                      if file_category(row["format_1"]) != "image" else t)
        new_class = classify(
            bool(row["sha256_match"]), row["phash_distance"], row["dhash_distance"], category_t)
        if new_class != row["classification"]:
            updates.append((new_class, row["id"]))
    db.executemany("UPDATE comparisons SET classification = ? WHERE id = ?", updates)
    return len(updates)


def comparison_row_to_dict(row: sqlite3.Row) -> dict:
    return {
        "evidence_id_1": row["evidence_id_1"],
        "evidence_id_2": row["evidence_id_2"],
        "filename_1": row["filename_1"],
        "filename_2": row["filename_2"],
        "sha256_match": bool(row["sha256_match"]),
        "phash_distance": row["phash_distance"],
        "dhash_distance": row["dhash_distance"],
        "similarity_score": row["similarity_score"],
        "classification": row["classification"],
        "created_at": row["created_at"],
    }


def list_comparisons(db: sqlite3.Connection, *, classification: Optional[str] = None,
                     min_score: Optional[float] = None, evidence_id: Optional[str] = None,
                     include_no_match: bool = False, limit: int = 50,
                     offset: int = 0) -> tuple[list[dict], int]:
    """Return (items, total). limit=-1 means no limit."""
    where, params = [], []
    if classification:
        where.append("c.classification = ?")
        params.append(classification)
    elif not include_no_match:
        where.append("c.classification != 'No Match'")
    if min_score is not None:
        where.append("c.similarity_score >= ?")
        params.append(min_score)
    if evidence_id:
        where.append("(c.evidence_id_1 = ? OR c.evidence_id_2 = ?)")
        params += [evidence_id, evidence_id]
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    base = ("FROM comparisons c JOIN evidence e1 ON e1.id = c.evidence_id_1 "
            "JOIN evidence e2 ON e2.id = c.evidence_id_2 " + clause)
    total = db.execute("SELECT COUNT(*) " + base, params).fetchone()[0]
    rows = db.execute(
        "SELECT c.*, e1.original_filename AS filename_1, e2.original_filename AS filename_2 "
        + base + " ORDER BY c.similarity_score DESC, c.id LIMIT ? OFFSET ?",
        params + [limit, offset]).fetchall()
    return [comparison_row_to_dict(r) for r in rows], total


def compute_statuses(db: sqlite3.Connection) -> dict[str, dict]:
    """Duplicate status per evidence file, judged against EARLIER uploads (upload order).

    exact_duplicate: an earlier upload has the same SHA-256.
    near_duplicate : not an exact copy, but an earlier upload is a 'Near Duplicate' of it.
    unique         : neither (the first-seen original of its group, or unrelated).
    Every file has exactly one status, so the three counts always sum to the total.
    """
    rows = db.execute("SELECT id, sha256 FROM evidence ORDER BY rowid").fetchall()
    order = {r["id"]: i for i, r in enumerate(rows)}
    ids = [r["id"] for r in rows]
    statuses = {r["id"]: {"status": "unique", "duplicate_of": None} for r in rows}

    first_by_sha: dict[str, str] = {}
    for r in rows:
        if r["sha256"] in first_by_sha:
            statuses[r["id"]] = {"status": "exact_duplicate", "duplicate_of": first_by_sha[r["sha256"]]}
        else:
            first_by_sha[r["sha256"]] = r["id"]

    earliest_near: dict[str, str] = {}
    for p in db.execute("SELECT evidence_id_1, evidence_id_2 FROM comparisons WHERE classification = ?",
                        (NEAR,)):
        a, b = p["evidence_id_1"], p["evidence_id_2"]
        earlier, later = (a, b) if order[a] < order[b] else (b, a)
        if later not in earliest_near or order[earlier] < order[earliest_near[later]]:
            earliest_near[later] = earlier
    for later, earlier in earliest_near.items():
        if statuses[later]["status"] == "unique":
            statuses[later] = {"status": "near_duplicate", "duplicate_of": earlier}

    for eid in ids:
        statuses[eid]["status_label"] = STATUS_LABELS[statuses[eid]["status"]]
    return statuses


def get_exact_duplicate_groups(db: sqlite3.Connection) -> list[dict]:
    """Groups of 2+ files sharing a SHA-256, in upload order."""
    groups: dict[str, list[sqlite3.Row]] = {}
    for r in db.execute("SELECT id, original_filename, sha256, uploaded_at FROM evidence ORDER BY rowid"):
        groups.setdefault(r["sha256"], []).append(r)
    result = []
    for sha, members in groups.items():
        if len(members) > 1:
            result.append({
                "sha256": sha,
                "count": len(members),
                "evidence": [{"evidence_id": m["id"], "original_filename": m["original_filename"],
                              "uploaded_at": m["uploaded_at"]} for m in members],
            })
    return result
