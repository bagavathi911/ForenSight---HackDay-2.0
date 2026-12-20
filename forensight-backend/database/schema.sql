PRAGMA foreign_keys = ON;

-- Cases and their hierarchical folder structure.
CREATE TABLE IF NOT EXISTS cases (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS folders (
    id         TEXT PRIMARY KEY,
    case_id    TEXT NOT NULL,
    parent_id  TEXT,
    name       TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (case_id) REFERENCES cases(id) ON DELETE CASCADE,
    FOREIGN KEY (parent_id) REFERENCES folders(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_folders_case ON folders(case_id);
CREATE INDEX IF NOT EXISTS idx_folders_parent ON folders(parent_id);

-- One row per uploaded evidence file.
CREATE TABLE IF NOT EXISTS evidence (
    id                TEXT PRIMARY KEY,
    original_filename TEXT NOT NULL,               -- metadata only, never used as a path
    stored_filename   TEXT NOT NULL UNIQUE,        -- generated safe name on disk
    file_format       TEXT NOT NULL,               -- real format detected from content
    file_size         INTEGER NOT NULL,
    width             INTEGER NOT NULL,
    height            INTEGER NOT NULL,
    sha256            TEXT NOT NULL,               -- NOT unique: exact duplicates are kept
    phash             TEXT NOT NULL,
    dhash             TEXT NOT NULL,
    uploaded_at       TEXT NOT NULL,
    case_id           TEXT REFERENCES cases(id) ON DELETE CASCADE,
    folder_id         TEXT REFERENCES folders(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_evidence_sha256 ON evidence(sha256);
CREATE INDEX IF NOT EXISTS idx_evidence_uploaded_at ON evidence(uploaded_at);

-- One row per unordered pair. evidence_id_1 < evidence_id_2 prevents A-B / B-A duplicates
-- and self comparisons.
CREATE TABLE IF NOT EXISTS comparisons (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    evidence_id_1    TEXT NOT NULL,
    evidence_id_2    TEXT NOT NULL,
    sha256_match     INTEGER NOT NULL DEFAULT 0,
    phash_distance   INTEGER NOT NULL,
    dhash_distance   INTEGER NOT NULL,
    similarity_score REAL NOT NULL,                -- 0-100 heuristic, NOT a probability
    classification   TEXT NOT NULL CHECK (classification IN
                     ('Exact Duplicate', 'Near Duplicate', 'Potential Match', 'No Match')),
    created_at       TEXT NOT NULL,
    FOREIGN KEY (evidence_id_1) REFERENCES evidence(id) ON DELETE CASCADE,
    FOREIGN KEY (evidence_id_2) REFERENCES evidence(id) ON DELETE CASCADE,
    CHECK (evidence_id_1 < evidence_id_2),
    UNIQUE (evidence_id_1, evidence_id_2)
);
CREATE INDEX IF NOT EXISTS idx_comparisons_e1 ON comparisons(evidence_id_1);
CREATE INDEX IF NOT EXISTS idx_comparisons_e2 ON comparisons(evidence_id_2);
CREATE INDEX IF NOT EXISTS idx_comparisons_class ON comparisons(classification);

CREATE TABLE IF NOT EXISTS clusters (
    id           TEXT PRIMARY KEY,
    cluster_name TEXT NOT NULL,
    created_at   TEXT NOT NULL
);

-- An evidence file belongs to at most one cluster.
CREATE TABLE IF NOT EXISTS cluster_members (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    cluster_id  TEXT NOT NULL,
    evidence_id TEXT NOT NULL UNIQUE,
    FOREIGN KEY (cluster_id)  REFERENCES clusters(id)  ON DELETE CASCADE,
    FOREIGN KEY (evidence_id) REFERENCES evidence(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_members_cluster ON cluster_members(cluster_id);

-- Append-only chain-of-custody records. case_id/evidence_id intentionally have no
-- foreign keys so audit entries survive deletion of their source records.
CREATE TABLE IF NOT EXISTS custody_activities (
    id            TEXT PRIMARY KEY,
    case_id       TEXT,
    evidence_id   TEXT,
    action_type   TEXT NOT NULL CHECK (action_type IN (
                  'FILE_UPLOAD', 'FILE_VIEW', 'FILE_DOWNLOAD', 'FILE_RENAME',
                  'FILE_MOVE', 'FILE_DELETE', 'DUPLICATE_DETECTION',
                  'DUPLICATE_COMPARISON', 'REPORT_GENERATED')),
    original_value TEXT,
    new_value      TEXT,
    user_identity  TEXT NOT NULL,
    occurred_at    TEXT NOT NULL,
    details        TEXT NOT NULL,
    previous_hash  TEXT,
    entry_hash     TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS idx_custody_case_time
    ON custody_activities(case_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_custody_evidence
    ON custody_activities(evidence_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_custody_action
    ON custody_activities(action_type, occurred_at);

CREATE TRIGGER IF NOT EXISTS custody_activities_no_update
BEFORE UPDATE ON custody_activities
BEGIN
    SELECT RAISE(ABORT, 'custody activities are append-only');
END;

CREATE TRIGGER IF NOT EXISTS custody_activities_no_delete
BEFORE DELETE ON custody_activities
BEGIN
    SELECT RAISE(ABORT, 'custody activities are append-only');
END;
