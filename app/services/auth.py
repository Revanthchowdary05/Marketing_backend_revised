"""Authentication, refresh token rotation, API keys, and audit logs."""

from __future__ import annotations

import hmac
import json
import sqlite3
from typing import Any

from app.core.clock import add_seconds, parse_utc, utcnow, utcnow_text
from app.core.config import Settings
from app.core.errors import APIError
from app.core.ids import new_id
from app.core.security import (
    hash_password,
    hash_token,
    new_api_key,
    new_refresh_token,
    sign_access_token,
    verify_access_token,
    verify_password,
)
from app.db.connection import Database
from app.repositories.auth import AuthRepository, api_key_dict, user_dict
from app.schemas.models import ApiKeyCreateInput, LoginInput, RegisterInput
from app.schemas.validators import require_role, require_str

repo = AuthRepository()


class AuthService:
    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    def register(self, data: dict[str, Any], actor: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = RegisterInput.validate(data)
        now = utcnow_text()
        user_id = new_id()
        password_hash = hash_password(payload.password)
        try:
            with self.db.transaction() as conn:
                existing_count = repo.count_users(conn)
                if existing_count == 0:
                    role = payload.role or "admin"
                else:
                    if payload.role is not None and payload.role != "viewer":
                        if not actor or actor.get("role") != "admin":
                            raise APIError(403, "forbidden", "Only an admin can assign elevated roles")
                        role = payload.role
                    else:
                        role = payload.role or "viewer"
                repo.insert_user(
                    conn,
                    {
                        "id": user_id,
                        "email": payload.email,
                        "full_name": payload.full_name,
                        "password_hash": password_hash,
                        "role": role,
                        "is_active": True,
                        "created_at": now,
                        "updated_at": now,
                    },
                )
                refresh_plain = new_refresh_token()
                repo.insert_refresh_token(
                    conn,
                    new_id(),
                    user_id,
                    hash_token(refresh_plain),
                    add_seconds(self.settings.refresh_ttl_seconds),
                    now,
                )
                row = repo.get_user_by_id(conn, user_id)
        except sqlite3.IntegrityError as exc:
            raise APIError(409, "conflict", "A user with this email already exists") from exc
        assert row is not None
        access = sign_access_token(
            self.settings.token_secret,
            user_id,
            role,
            self.settings.access_ttl_seconds,
        )
        return {
            "user": user_dict(row),
            "access_token": access,
            "refresh_token": refresh_plain,
            "token_type": "Bearer",
            "expires_in": self.settings.access_ttl_seconds,
        }

    def create_user(self, data: dict[str, Any]) -> dict[str, Any]:
        payload = RegisterInput.validate(data)
        role = payload.role or "viewer"
        now = utcnow_text()
        user_id = new_id()
        password_hash = hash_password(payload.password)
        try:
            with self.db.transaction() as conn:
                repo.insert_user(
                    conn,
                    {
                        "id": user_id,
                        "email": payload.email,
                        "full_name": payload.full_name,
                        "password_hash": password_hash,
                        "role": role,
                        "is_active": True,
                        "created_at": now,
                        "updated_at": now,
                    },
                )
                row = repo.get_user_by_id(conn, user_id)
        except sqlite3.IntegrityError as exc:
            raise APIError(409, "conflict", "A user with this email already exists") from exc
        assert row is not None
        return user_dict(row)

    def login(self, data: dict[str, Any]) -> dict[str, Any]:
        payload = LoginInput.validate(data)
        now = utcnow_text()
        with self.db.transaction() as conn:
            row = repo.get_user_by_email(conn, payload.email)
            if row is None or not row["is_active"] or not verify_password(payload.password, row["password_hash"]):
                raise APIError(401, "unauthorized", "Invalid email or password")
            refresh_plain = new_refresh_token()
            repo.insert_refresh_token(
                conn,
                new_id(),
                row["id"],
                hash_token(refresh_plain),
                add_seconds(self.settings.refresh_ttl_seconds),
                now,
            )
            user = user_dict(row)
        access = sign_access_token(
            self.settings.token_secret,
            user["id"],
            user["role"],
            self.settings.access_ttl_seconds,
        )
        return {
            "user": user,
            "access_token": access,
            "refresh_token": refresh_plain,
            "token_type": "Bearer",
            "expires_in": self.settings.access_ttl_seconds,
        }

    def refresh(self, data: dict[str, Any]) -> dict[str, Any]:
        token = require_str(data, "refresh_token", max_len=500)
        token_hash = hash_token(token)
        now = utcnow_text()
        with self.db.transaction() as conn:
            stored = repo.get_refresh_token_by_hash(conn, token_hash)
            if stored is None or stored["revoked_at"] is not None:
                raise APIError(401, "unauthorized", "Invalid or revoked refresh token")
            if parse_utc(stored["expires_at"]) <= utcnow():
                raise APIError(401, "unauthorized", "Refresh token has expired")
            user_row = repo.get_user_by_id(conn, stored["user_id"])
            if user_row is None or not user_row["is_active"]:
                raise APIError(401, "unauthorized", "User is inactive")
            revoked = repo.revoke_refresh_token(conn, stored["id"], now)
            if revoked == 0:
                raise APIError(401, "unauthorized", "Refresh token was already used")
            new_plain = new_refresh_token()
            repo.insert_refresh_token(
                conn,
                new_id(),
                user_row["id"],
                hash_token(new_plain),
                add_seconds(self.settings.refresh_ttl_seconds),
                now,
            )
            user = user_dict(user_row)
        access = sign_access_token(
            self.settings.token_secret,
            user["id"],
            user["role"],
            self.settings.access_ttl_seconds,
        )
        return {
            "user": user,
            "access_token": access,
            "refresh_token": new_plain,
            "token_type": "Bearer",
            "expires_in": self.settings.access_ttl_seconds,
        }

    def logout(self, data: dict[str, Any]) -> dict[str, Any]:
        token = require_str(data, "refresh_token", max_len=500)
        with self.db.transaction() as conn:
            repo.revoke_refresh_token_by_hash(conn, hash_token(token), utcnow_text())
        return {"revoked": True}

    def authenticate_headers(self, headers: dict[str, str]) -> dict[str, Any] | None:
        auth_header = headers.get("authorization", "")
        api_key = headers.get("x-api-key")
        if auth_header.lower().startswith("bearer "):
            token = auth_header.split(" ", 1)[1].strip()
            payload = verify_access_token(self.settings.token_secret, token)
            with self.db.connection() as conn:
                row = repo.get_user_by_id(conn, str(payload["sub"]))
                if row is None or not row["is_active"]:
                    return None
                return user_dict(row)
        if auth_header.lower().startswith("apikey "):
            api_key = auth_header.split(" ", 1)[1].strip()
        if api_key:
            return self._authenticate_api_key(api_key)
        return None

    def _authenticate_api_key(self, raw_key: str) -> dict[str, Any] | None:
        if len(raw_key) < 12:
            return None
        prefix = raw_key[:12]
        presented_hash = hash_token(raw_key)
        with self.db.transaction() as conn:
            candidates = repo.get_api_keys_by_prefix(conn, prefix)
            for candidate in candidates:
                if hmac.compare_digest(candidate["key_hash"], presented_hash):
                    user_row = repo.get_user_by_id(conn, candidate["owner_id"])
                    if user_row is None or not user_row["is_active"]:
                        return None
                    repo.touch_api_key(conn, candidate["id"], utcnow_text())
                    return user_dict(user_row)
        return None

    def list_users(self) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            return [user_dict(row) for row in repo.list_users(conn)]

    def update_user_role(self, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
        role = require_role(data)
        with self.db.transaction() as conn:
            if repo.update_user_role(conn, user_id, role, utcnow_text()) == 0:
                raise APIError(404, "not_found", "User not found")
            row = repo.get_user_by_id(conn, user_id)
        assert row is not None
        return user_dict(row)

    def create_api_key(self, owner_id: str, data: dict[str, Any]) -> dict[str, Any]:
        payload = ApiKeyCreateInput.validate(data)
        full_key, prefix, key_hash = new_api_key()
        key_id = new_id()
        now = utcnow_text()
        with self.db.transaction() as conn:
            repo.insert_api_key(conn, key_id, owner_id, payload.name, prefix, key_hash, now)
            row = repo.get_api_key(conn, key_id)
        assert row is not None
        result = api_key_dict(row)
        result["api_key"] = full_key
        return result

    def list_api_keys(self, owner_id: str) -> list[dict[str, Any]]:
        with self.db.connection() as conn:
            return [api_key_dict(row) for row in repo.list_api_keys(conn, owner_id)]

    def revoke_api_key(self, key_id: str, actor: dict[str, Any]) -> dict[str, Any]:
        with self.db.transaction() as conn:
            row = repo.get_api_key(conn, key_id)
            if row is None:
                raise APIError(404, "not_found", "API key not found")
            if row["owner_id"] != actor["id"] and actor["role"] != "admin":
                raise APIError(403, "forbidden", "You do not have permission to revoke this key")
            repo.revoke_api_key(conn, key_id, utcnow_text())
        return {"id": key_id, "revoked": True}

    def list_audit_logs(
        self,
        *,
        limit: int = 50,
        target_type: str | None = None,
        target_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if limit < 1 or limit > 200:
            raise APIError(400, "bad_request", "limit must be between 1 and 200")
        with self.db.connection() as conn:
            rows = repo.list_audit_logs(conn, limit=limit, target_type=target_type, target_id=target_id)
        return [
            {
                "id": row["id"],
                "actor_id": row["actor_id"],
                "action": row["action"],
                "target_type": row["target_type"],
                "target_id": row["target_id"],
                "metadata": json.loads(row["metadata"] or "{}"),
                "created_at": row["created_at"],
            }
            for row in rows
        ]
