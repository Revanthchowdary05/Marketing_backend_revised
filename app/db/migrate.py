"""Run Alembic migrations against the configured SQLite database."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.db.connection import Database


def migrations_dir(root: str | None = None) -> Path:
    root_path = Path(root) if root else Path(__file__).resolve().parents[2]
    return root_path / "alembic"


def _alembic_config(db: Database, root: str | None = None) -> Config:
    root_path = Path(root) if root else Path(__file__).resolve().parents[2]
    ini_path = root_path / "alembic.ini"
    cfg = Config(str(ini_path))
    cfg.set_main_option("script_location", str(root_path / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db.url)
    return cfg


def migrate(db: Database, root: str | None = None) -> list[str]:
    cfg = _alembic_config(db, root)
    with db.engine.connect() as conn:
        inspector = inspect(conn)
        tables = set(inspector.get_table_names())
        if "alembic_version" not in tables and "schema_migrations" in tables:
            # Stamp legacy pre-Alembic databases cleanly without losing seeded rows.
            command.stamp(cfg, "head")
            return ["stamped:head"]

    command.upgrade(cfg, "head")
    with db.connection() as conn:
        rows = conn.execute("SELECT version_num FROM alembic_version").fetchall()
    return [str(r["version_num"]) for r in rows]
