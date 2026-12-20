"""Investigation report (JSON). Results are preliminary indicators, not proof."""
from __future__ import annotations

import sqlite3
import uuid

from services import clustering_service, comparison_service, custody_service, stats_service
from services.evidence_service import row_to_summary
from utils.common import utc_now_iso

DISCLAIMER = (
    "Automated similarity results in this report are PRELIMINARY INDICATORS only. They do not "
    "prove that files share an origin, are authentic, or have been tampered with. All findings "
    "require verification by a qualified human investigator."
)
LIMITATIONS = [
    "Resizing and compression usually keep perceptual hashes similar, but this is not guaranteed.",
    "Cropping, rotation, overlays, colour edits and other major modifications can defeat detection.",
    "Similarity scores are heuristic values (100 x (1 - mean Hamming distance / 64)); they are not probabilities.",
    "Visually similar images from different sources can be flagged; different-looking images can still be related.",
    "Clusters use transitive grouping, so two members of a cluster may be linked only through a third.",
]


def build_report(db: sqlite3.Connection, config, include_no_match: bool = False) -> dict:
    statuses = comparison_service.compute_statuses(db)
    evidence = []
    for r in db.execute("SELECT * FROM evidence ORDER BY rowid"):
        item = row_to_summary(r)
        st = statuses[r["id"]]
        item.update({"duplicate_status": st["status"], "duplicate_of": st["duplicate_of"]})
        evidence.append(item)

    comparisons, comparison_total = comparison_service.list_comparisons(
        db, include_no_match=include_no_match, limit=-1, offset=0)
    near_groups = [c for c in clustering_service.get_clusters(db) if c["distinct_sha256_count"] > 1]

    return {
        "report_id": str(uuid.uuid4()),
        "generated_at": utc_now_iso(),
        "tool": {"name": config["APP_NAME"], "version": config["APP_VERSION"]},
        "disclaimer": DISCLAIMER,
        "limitations": LIMITATIONS,
        "thresholds": stats_service.thresholds_dict(config),
        "summary": stats_service.get_summary(db),
        "exact_duplicate_groups": comparison_service.get_exact_duplicate_groups(db),
        "near_duplicate_groups": near_groups,
        "similarity_comparisons": {
            "includes_no_match": include_no_match,
            "total": comparison_total,
            "items": comparisons,
        },
        "evidence_metadata": evidence,
        "chain_of_custody": custody_service.list_activities(db),
        "chain_integrity": custody_service.verify_integrity(db),
    }
