"""Auth, refresh token, API key, and audit log SQL."""

from __future__ import annotations

import json
import sqlite3
from typing import Any


def user_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "full_name": row["full_name"],
        "role": row["role"],
        "is_active": bool(row["is_active"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def api_key_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "owner_id": row["owner_id"],
        "name": row["name"],
        "prefix": row["prefix"],
        "revoked_at": row["revoked_at"],
        "created_at": row["created_at"],
        "last_used_at": row["last_used_at"],
    }


class AuthRepository:
    def count_users(self, conn: sqlite3.Connection) -> int:
        row = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()
        return int(row["n"]) if row else 0

    def insert_user(self, conn: sqlite3.Connection, row: dict[str, Any]) -> None:
        conn.execute(
            """
            INSERT INTO users (id, email, full_name, password_hash, role, is_active, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["email"],
                row["full_name"],
                row["password_hash"],
                row["role"],
                1 if row.get("is_active", True) else 0,
                row["created_at"],
                row["updated_at"],
            ),
        )

    def get_user_by_id(self, conn: sqlite3.Connection, user_id: str) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

    def get_user_by_email(self, conn: sqlite3.Connection, email: str) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

    def list_users(self, conn: sqlite3.Connection) -> list[sqlite3.Row]:
        return list(conn.execute("SELECT * FROM users ORDER BY created_at ASC, id ASC"))

    def update_user_role(self, conn: sqlite3.Connection, user_id: str, role: str, updated_at: str) -> int:
        cur = conn.execute(
            "UPDATE users SET role = ?, updated_at = ? WHERE id = ?",
            (role, updated_at, user_id),
        )
        return cur.rowcount

    def insert_refresh_token(
        self,
        conn: sqlite3.Connection,
        token_id: str,
        user_id: str,
        token_hash: str,
        expires_at: str,
        created_at: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO refresh_tokens (id, user_id, token_hash, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (token_id, user_id, token_hash, expires_at, created_at),
        )

    def get_refresh_token_by_hash(self, conn: sqlite3.Connection, token_hash: str) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT * FROM refresh_tokens WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()

    def revoke_refresh_token(self, conn: sqlite3.Connection, token_id: str, revoked_at: str) -> int:
        cur = conn.execute(
            "UPDATE refresh_tokens SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
            (revoked_at, token_id),
        )
        return cur.rowcount

    def revoke_refresh_token_by_hash(self, conn: sqlite3.Connection, token_hash: str, revoked_at: str) -> int:
        cur = conn.execute(
            "UPDATE refresh_tokens SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
            (revoked_at, token_hash),
        )
        return cur.rowcount

    def insert_api_key(
        self,
        conn: sqlite3.Connection,
        key_id: str,
        owner_id: str,
        name: str,
        prefix: str,
        key_hash: str,
        created_at: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO api_keys (id, owner_id, name, prefix, key_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (key_id, owner_id, name, prefix, key_hash, created_at),
        )

    def get_api_keys_by_prefix(self, conn: sqlite3.Connection, prefix: str) -> list[sqlite3.Row]:
        return list(
            conn.execute(
                "SELECT * FROM api_keys WHERE prefix = ? AND revoked_at IS NULL",
                (prefix,),
            )
        )

    def list_api_keys(self, conn: sqlite3.Connection, owner_id: str) -> list[sqlite3.Row]:
        return list(
            conn.execute(
                "SELECT * FROM api_keys WHERE owner_id = ? ORDER BY created_at DESC",
                (owner_id,),
            )
        )

    def get_api_key(self, conn: sqlite3.Connection, key_id: str) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,)).fetchone()

    def revoke_api_key(self, conn: sqlite3.Connection, key_id: str, revoked_at: str) -> int:
        cur = conn.execute(
            "UPDATE api_keys SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
            (revoked_at, key_id),
        )
        return cur.rowcount

    def touch_api_key(self, conn: sqlite3.Connection, key_id: str, used_at: str) -> None:
        conn.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?", (used_at, key_id))

    def insert_audit_log(
        self,
        conn: sqlite3.Connection,
        log_id: str,
        actor_id: str | None,
        action: str,
        target_type: str,
        target_id: str,
        metadata: dict[str, Any] | None,
        created_at: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO audit_logs (id, actor_id, action, target_type, target_id, metadata, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                log_id,
                actor_id,
                action,
                target_type,
                target_id,
                json.dumps(metadata or {}, separators=(",", ":")),
                created_at,
            ),
        )

    def list_audit_logs(
        self,
        conn: sqlite3.Connection,
        *,
        limit: int = 50,
        target_type: str | None = None,
        target_id: str | None = None,
    ) -> list[sqlite3.Row]:
        where = []
        params: list[Any] = []
        if target_type:
            where.append("target_type = ?")
            params.append(target_type)
        if target_id:
            where.append("target_id = ?")
            params.append(target_id)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        params.append(limit)
        return list(
            conn.execute(
                f"SELECT * FROM audit_logs {clause} ORDER BY created_at DESC, id DESC LIMIT ?",
                params,
            )
        )
