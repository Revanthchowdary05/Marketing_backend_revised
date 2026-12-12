"""Apply numbered SQL files once and record them in schema_migrations."""

from __future__ import annotations

from pathlib import Path

from app.core.clock import utcnow_text
from app.db.connection import Database


def migrations_dir(root: str | None = None) -> Path:
    if root:
        return Path(root) / "migrations"
    return Path(__file__).resolve().parents[2] / "migrations"


def migrate(db: Database, root: str | None = None) -> list[str]:
    applied: list[str] = []
    with db.connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )
        existing = {row["version"] for row in conn.execute("SELECT version FROM schema_migrations")}
        folder = migrations_dir(root)
        for path in sorted(folder.glob("*.sql")):
            version = path.name.split("_", 1)[0]
            if version in existing:
                continue
            script = path.read_text(encoding="utf-8")
            conn.executescript(script)
            conn.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (version, utcnow_text()),
            )
            applied.append(path.name)
    return applied
