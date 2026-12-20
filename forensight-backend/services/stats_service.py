"""Dashboard counts with explicit, consistent definitions."""
from __future__ import annotations

import sqlite3

from services.comparison_service import POTENTIAL, compute_statuses, get_thresholds

DEFINITIONS = {
    "total_evidence": "Every stored evidence file, including exact copies.",
    "exact_duplicate_count": "Files whose SHA-256 matches a file uploaded earlier (redundant copies).",
    "near_duplicate_count": "Files that are not exact copies but are a Near Duplicate "
                            "(perceptual hashes within threshold) of an earlier upload.",
    "unique_evidence_count": "Files that are not a duplicate of any earlier upload (first-seen originals "
                             "and unrelated files). total = unique + exact + near.",
    "exact_duplicate_group_count": "Distinct SHA-256 values shared by 2+ files.",
    "similarity_group_count": "Clusters of 2+ files linked by exact/near-duplicate relationships.",
    "potential_match_pair_count": "File pairs classified 'Potential Match' (weaker, needs review).",
}


def get_summary(db: sqlite3.Connection) -> dict:
    statuses = compute_statuses(db)
    counts = {"exact_duplicate": 0, "near_duplicate": 0, "unique": 0}
    for s in statuses.values():
        counts[s["status"]] += 1
    exact_groups = db.execute(
        "SELECT COUNT(*) FROM (SELECT sha256 FROM evidence GROUP BY sha256 HAVING COUNT(*) > 1)").fetchone()[0]
    clusters = db.execute("SELECT COUNT(*) FROM clusters").fetchone()[0]
    potential = db.execute("SELECT COUNT(*) FROM comparisons WHERE classification = ?", (POTENTIAL,)).fetchone()[0]
    return {
        "total_evidence": len(statuses),
        "unique_evidence_count": counts["unique"],
        "exact_duplicate_count": counts["exact_duplicate"],
        "near_duplicate_count": counts["near_duplicate"],
        "exact_duplicate_group_count": exact_groups,
        "similarity_group_count": clusters,
        "potential_match_pair_count": potential,
    }


def thresholds_dict(config) -> dict:
    t = get_thresholds(config)
    return {
        "near_duplicate_max_mean_distance": t.high,
        "potential_match_max_mean_distance": t.potential,
        "hash_bits": 64,
        "rule": "Mean of pHash and dHash Hamming distances: <= near threshold -> Near Duplicate; "
                "<= potential threshold -> Potential Match; otherwise No Match. "
                "Identical SHA-256 -> Exact Duplicate.",
    }
