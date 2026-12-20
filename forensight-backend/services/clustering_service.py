"""Threshold-based evidence grouping (single-linkage via union-find).

Two files are linked when their comparison is 'Exact Duplicate' or 'Near Duplicate'
(optionally 'Potential Match'). A cluster is a connected set of 2+ linked files.
Unrelated files stay out of clusters. Because linkage is transitive, A~B and B~C puts A and C
in one cluster even if A and C are not directly similar; cluster details therefore list every
pairwise relationship so the grouping stays explainable.
"""
from __future__ import annotations

import sqlite3
import uuid
from collections import defaultdict
from typing import Optional

from database.db import transaction
from services.comparison_service import EXACT, NEAR, POTENTIAL
from services.file_processor import file_category
from utils.common import utc_now_iso

CLUSTER_NAMESPACE = uuid.UUID("6f1c2d7e-2a4b-4c55-9a52-3f0f7f0b5a11")


def rebuild_clusters(db: sqlite3.Connection, include_potential: bool = False) -> int:
    """Recompute all clusters from stored comparisons. Does not commit. Returns cluster count.

    Cluster IDs are deterministic (derived from the earliest-uploaded member), so they stay
    stable while a cluster grows.
    """
    order = {r["id"]: i for i, r in enumerate(db.execute("SELECT id FROM evidence ORDER BY rowid"))}
    parent = {eid: eid for eid in order}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    classes = [EXACT, NEAR] + ([POTENTIAL] if include_potential else [])
    marks = ",".join("?" * len(classes))
    for r in db.execute(
            f"SELECT evidence_id_1, evidence_id_2 FROM comparisons WHERE classification IN ({marks})", classes):
        ra, rb = find(r["evidence_id_1"]), find(r["evidence_id_2"])
        if ra != rb:
            parent[rb] = ra

    groups: dict[str, list[str]] = defaultdict(list)
    for eid in order:                      # dict preserves upload order
        groups[find(eid)].append(eid)
    clusters = sorted((m for m in groups.values() if len(m) > 1), key=lambda m: order[m[0]])

    old_created = {r["id"]: r["created_at"] for r in db.execute("SELECT id, created_at FROM clusters")}
    db.execute("DELETE FROM cluster_members")
    db.execute("DELETE FROM clusters")
    now = utc_now_iso()
    for n, members in enumerate(clusters, start=1):
        cid = str(uuid.uuid5(CLUSTER_NAMESPACE, members[0]))
        db.execute("INSERT INTO clusters (id, cluster_name, created_at) VALUES (?, ?, ?)",
                   (cid, f"Cluster {n}", old_created.get(cid, now)))
        db.executemany("INSERT INTO cluster_members (cluster_id, evidence_id) VALUES (?, ?)",
                       [(cid, m) for m in members])
    return len(clusters)


def rebuild_clusters_tx(include_potential: bool = False) -> int:
    with transaction() as db:
        return rebuild_clusters(db, include_potential)


def _cluster_type(distinct_sha: int) -> str:
    return "exact_duplicates" if distinct_sha == 1 else "near_duplicates"


def get_clusters(db: sqlite3.Connection) -> list[dict]:
    """All clusters with lightweight member info, ordered by earliest member upload."""
    rows = db.execute(
        """SELECT c.id, c.cluster_name, c.created_at, e.id AS evidence_id, e.original_filename,
                  e.file_format, e.sha256, e.rowid AS seq
           FROM clusters c JOIN cluster_members cm ON cm.cluster_id = c.id
           JOIN evidence e ON e.id = cm.evidence_id ORDER BY e.rowid""").fetchall()
    by_cluster: dict[str, dict] = {}
    for r in rows:
        c = by_cluster.setdefault(r["id"], {
            "id": r["id"], "cluster_name": r["cluster_name"], "created_at": r["created_at"],
            "members": [], "_sha": set(), "_seq": r["seq"]})
        c["members"].append({
            "evidence_id": r["evidence_id"], "original_filename": r["original_filename"],
            "file_format": r["file_format"], "category": file_category(r["file_format"]),
        })
        c["_sha"].add(r["sha256"])
    result = []
    for c in sorted(by_cluster.values(), key=lambda x: x["_seq"]):
        distinct = len(c.pop("_sha"))
        c.pop("_seq")
        c["size"] = len(c["members"])
        c["distinct_sha256_count"] = distinct
        c["cluster_type"] = _cluster_type(distinct)
        c["member_ids"] = [m["evidence_id"] for m in c["members"]]
        result.append(c)
    return result


def get_cluster_detail(db: sqlite3.Connection, cluster_id: str) -> Optional[dict]:
    cluster = db.execute("SELECT * FROM clusters WHERE id = ?", (cluster_id,)).fetchone()
    if cluster is None:
        return None
    members = db.execute(
        """SELECT e.id, e.original_filename, e.file_format, e.file_size, e.width, e.height,
                  e.uploaded_at, e.sha256, e.phash, e.dhash
           FROM cluster_members cm JOIN evidence e ON e.id = cm.evidence_id
           WHERE cm.cluster_id = ? ORDER BY e.rowid""", (cluster_id,)).fetchall()
    ids = [m["id"] for m in members]
    marks = ",".join("?" * len(ids))
    rel_rows = db.execute(
        f"""SELECT c.*, e1.original_filename AS filename_1, e2.original_filename AS filename_2
            FROM comparisons c JOIN evidence e1 ON e1.id = c.evidence_id_1
            JOIN evidence e2 ON e2.id = c.evidence_id_2
            WHERE c.evidence_id_1 IN ({marks}) AND c.evidence_id_2 IN ({marks})
              AND c.classification != 'No Match' ORDER BY c.similarity_score DESC""",
        ids + ids).fetchall()
    from services.comparison_service import comparison_row_to_dict
    relationships = [comparison_row_to_dict(r) for r in rel_rows]
    distinct = len({m["sha256"] for m in members})
    return {
        "id": cluster["id"],
        "cluster_name": cluster["cluster_name"],
        "created_at": cluster["created_at"],
        "size": len(members),
        "distinct_sha256_count": distinct,
        "cluster_type": _cluster_type(distinct),
        "min_similarity_score": min((r["similarity_score"] for r in relationships), default=None),
        "members": [{
            "evidence_id": m["id"], "original_filename": m["original_filename"],
            "file_format": m["file_format"], "category": file_category(m["file_format"]),
            "file_format": m["file_format"], "file_size": m["file_size"],
            "width": m["width"], "height": m["height"], "uploaded_at": m["uploaded_at"],
            "sha256": m["sha256"], "phash": m["phash"], "dhash": m["dhash"],
            "image_url": f"/api/evidence/{m['id']}/image",
        } for m in members],
        "relationships": relationships,
        "note": "Clusters use transitive (single-linkage) grouping: two members may be linked "
                "only through a third. See 'relationships' for each direct pair.",
    }
