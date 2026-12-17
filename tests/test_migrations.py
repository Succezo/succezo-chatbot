"""Migration tests: 001 + 002 SQL must create a usable schema, and
create_all must not fail on a DB built from those SQL files."""

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _apply(db_path: Path, name: str) -> None:
    sql = (ROOT / "app" / "db" / "migrations" / name).read_text()
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(sql)
    finally:
        conn.close()


def test_migrations_001_and_002_create_schema(tmp_path):
    # Real upgrade order: 001 SQL, then one startup (create_all adds the
    # v1.1 tables + audit_log), then 002 SQL for the indexes.
    db_path = tmp_path / "app.db"
    _apply(db_path, "001_init.sql")
    from app.db import repo

    repo.init_db(f"sqlite:///{db_path}")
    _apply(db_path, "002_v12.sql")
    conn = sqlite3.connect(db_path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "audit_log" in tables
        assert "sessions" in tables
        assert "escalations" in tables
        # Indexes from 002 exist.
        indexes = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert "ix_sessions_updated_at" in indexes
    finally:
        conn.close()


def test_create_all_is_idempotent_on_migrated_db(tmp_path):
    db_path = tmp_path / "app.db"
    _apply(db_path, "001_init.sql")
    from app.db import repo

    repo.init_db(f"sqlite:///{db_path}")
    repo.ensure_indexes()
    _apply(db_path, "002_v12.sql")
    db = repo.get_session()
    try:
        assert repo.create_session(db).id
    finally:
        db.close()
