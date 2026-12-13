"""SQLAlchemy 2.x Engine & Session management for SQLite WAL with BEGIN IMMEDIATE transactions."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import Row
from sqlalchemy.exc import IntegrityError as SAIntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool
from sqlalchemy.sql.base import Executable


class SARow:
    """Row adapter matching sqlite3.Row semantics over a SQLAlchemy Row."""

    __slots__ = ("_row", "_mapping")

    def __init__(self, row: Row[Any]) -> None:
        self._row = row
        self._mapping = row._mapping

    def __getitem__(self, key: str | int) -> Any:
        if isinstance(key, str):
            return self._mapping[key]
        return self._row[key]

    def __iter__(self) -> Iterator[Any]:
        return iter(self._row)

    def __len__(self) -> int:
        return len(self._row)

    def keys(self) -> list[str]:
        return [str(k) for k in self._mapping.keys()]


class SACursorResult:
    """Cursor-like wrapper over SQLAlchemy Result."""

    def __init__(self, result: Any) -> None:
        self._result = result
        self.rowcount: int = int(result.rowcount or 0) if result.rowcount is not None else 0
        self._rows: list[SARow] | None = None

    def _ensure_rows(self) -> list[SARow]:
        if self._rows is None:
            if self._result.returns_rows:
                self._rows = [SARow(r) for r in self._result.fetchall()]
            else:
                self._rows = []
        return self._rows

    def fetchone(self) -> SARow | None:
        if not self._result.returns_rows:
            return None
        row = self._result.fetchone()
        return SARow(row) if row is not None else None

    def fetchall(self) -> list[SARow]:
        return self._ensure_rows()

    def __iter__(self) -> Iterator[SARow]:
        return iter(self._ensure_rows())


class SessionConnection:
    """SQLAlchemy 2.x Session-backed connection supporting ORM/Core and driver SQL."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.sa_conn = session.connection()

    def execute(self, statement: str | Executable, params: Sequence[Any] | dict[str, Any] = ()) -> SACursorResult:
        try:
            if isinstance(statement, str):
                bind = tuple(params) if not isinstance(params, dict) else params
                res = self.sa_conn.exec_driver_sql(statement, bind)
            else:
                res = self.session.execute(statement, params if isinstance(params, dict) else {})
            return SACursorResult(res)
        except SAIntegrityError as exc:
            if isinstance(exc.orig, sqlite3.IntegrityError):
                raise exc.orig from exc
            raise

    def executemany(self, sql: str, seq_of_params: Iterable[Sequence[Any] | dict[str, Any]]) -> None:
        rows = list(seq_of_params)
        if not rows:
            return
        try:
            self.sa_conn.exec_driver_sql(sql, rows)
        except SAIntegrityError as exc:
            if isinstance(exc.orig, sqlite3.IntegrityError):
                raise exc.orig from exc
            raise

    def executescript(self, script: str) -> None:
        raw = self.sa_conn.connection.driver_connection
        assert raw is not None
        raw.executescript(script)


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        posix = Path(path).as_posix()
        self.url = f"sqlite:///{posix}"
        self.engine: Engine = create_engine(
            self.url,
            connect_args={"timeout": 5, "check_same_thread": False},
            poolclass=NullPool,
        )

        @event.listens_for(self.engine, "connect")
        def _configure_sqlite(dbapi_conn: Any, _record: Any) -> None:
            dbapi_conn.isolation_level = None
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys = ON")
            cur.execute("PRAGMA busy_timeout = 5000")
            cur.execute("PRAGMA journal_mode = WAL")
            cur.execute("PRAGMA synchronous = NORMAL")
            cur.close()

        self.SessionLocal = sessionmaker(bind=self.engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        sess = self.SessionLocal()
        try:
            yield sess
        finally:
            sess.close()

    @contextmanager
    def connection(self) -> Iterator[SessionConnection]:
        with self.session() as sess:
            yield SessionConnection(sess)

    @contextmanager
    def transaction(self) -> Iterator[SessionConnection]:
        with self.session() as sess:
            sc = SessionConnection(sess)
            sc.sa_conn.exec_driver_sql("BEGIN IMMEDIATE")
            try:
                yield sc
                sc.sa_conn.exec_driver_sql("COMMIT")
            except Exception:
                try:
                    sc.sa_conn.exec_driver_sql("ROLLBACK")
                except Exception:
                    pass
                raise
