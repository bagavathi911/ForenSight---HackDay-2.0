"""SQLite access layer: per-request connection, schema init, and a transaction helper."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import click
from flask import Flask, current_app, g

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE_PATH"], timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(_exception=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db() -> None:
    db = get_db()
    db.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    columns = {row["name"] for row in db.execute("PRAGMA table_info(evidence)")}
    if "case_id" not in columns:
        db.execute("ALTER TABLE evidence ADD COLUMN case_id TEXT REFERENCES cases(id) ON DELETE CASCADE")
    if "folder_id" not in columns:
        db.execute(
            "ALTER TABLE evidence ADD COLUMN folder_id TEXT REFERENCES folders(id) ON DELETE CASCADE")
    db.execute("CREATE INDEX IF NOT EXISTS idx_evidence_case ON evidence(case_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_evidence_folder ON evidence(folder_id)")
    db.commit()


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """Commit on success, roll back on any exception."""
    db = get_db()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise


def init_app(app: Flask) -> None:
    app.teardown_appcontext(close_db)

    @app.cli.command("init-db")
    def init_db_command():
        init_db()
        click.echo("Database initialised.")

    with app.app_context():
        init_db()
