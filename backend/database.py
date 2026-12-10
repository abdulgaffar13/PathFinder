"""Database connection, schema initialization, and thread-safe transaction management.

Supports SQLite3 (default for local development and tests) and PostgreSQL
(when DATABASE_URL is configured for cloud deployments such as Render/Neon/Supabase).
"""

from __future__ import annotations

import re
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

from config import BACKEND_DIR, get_settings

SCHEMA_PATH = BACKEND_DIR / "database" / "schema.sql"


def _translate_qmark_to_percent(sql: str) -> str:
    """Convert SQLite-style '?' placeholders to PostgreSQL '%s' outside string literals."""
    out: list[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'" and not in_double:
            if in_single and i + 1 < n and sql[i + 1] == "'":
                out.append("''")
                i += 2
                continue
            in_single = not in_single
            out.append(ch)
        elif ch == '"' and not in_single:
            in_double = not in_double
            out.append(ch)
        elif ch == "?" and not in_single and not in_double:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _split_sql_statements(script: str) -> list[str]:
    """Split a SQL script into individual statements outside string literals/comments."""
    statements: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(script)
    while i < n:
        ch = script[i]
        if not in_single and not in_double and ch == "-" and i + 1 < n and script[i + 1] == "-":
            while i < n and script[i] != "\n":
                i += 1
            continue
        if ch == "'" and not in_double:
            if in_single and i + 1 < n and script[i + 1] == "'":
                buf.append("''")
                i += 2
                continue
            in_single = not in_single
            buf.append(ch)
        elif ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
        elif ch == ";" and not in_single and not in_double:
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def _sqlite_schema_to_postgres(sql_script: str) -> list[str]:
    """Adapt schema.sql DDL statements for PostgreSQL compatibility."""
    lines = [
        line
        for line in sql_script.splitlines()
        if not line.strip().upper().startswith("PRAGMA ")
    ]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\s+COLLATE\s+NOCASE", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bREAL\b", "DOUBLE PRECISION", cleaned)
    statements = _split_sql_statements(cleaned)
    statements.append(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower ON Users (LOWER(email))"
    )
    return statements


class _PgCursorWrapper:
    """Normalizes PostgreSQL cursor row outputs to plain Python dicts."""

    def __init__(self, cursor: Any, dict_rows_native: bool) -> None:
        self._cursor = cursor
        self._dict_rows_native = dict_rows_native

    @property
    def rowcount(self) -> int:
        return int(getattr(self._cursor, "rowcount", 0) or 0)

    def _to_dict(self, row: Any) -> dict[str, Any]:
        if isinstance(row, dict):
            return dict(row)
        cols = [desc[0] for desc in (self._cursor.description or ())]
        return dict(zip(cols, row))

    def fetchone(self) -> dict[str, Any] | None:
        row = self._cursor.fetchone()
        if row is None:
            return None
        return dict(row) if self._dict_rows_native else self._to_dict(row)

    def fetchall(self) -> list[dict[str, Any]]:
        rows = self._cursor.fetchall()
        if self._dict_rows_native:
            return [dict(r) for r in rows]
        return [self._to_dict(r) for r in rows]


class _PgConnectionWrapper:
    """Provides a sqlite3.Connection-compatible execute/commit/rollback/close interface."""

    def __init__(self, raw_conn: Any, driver_name: str, dict_rows_native: bool) -> None:
        self._conn = raw_conn
        self._driver_name = driver_name
        self._dict_rows_native = dict_rows_native

    def execute(self, query: str, params: Sequence[Any] = ()) -> _PgCursorWrapper:
        pg_sql = _translate_qmark_to_percent(query)
        cur = self._conn.cursor()
        if params:
            cur.execute(pg_sql, tuple(params))
        else:
            cur.execute(pg_sql)
        return _PgCursorWrapper(cur, self._dict_rows_native)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()


def _load_postgres_driver() -> tuple[str, Any, tuple[type[BaseException], ...]]:
    """Import an available PostgreSQL DBAPI driver (psycopg3, psycopg2, or pg8000)."""
    try:
        import psycopg
        from psycopg.rows import dict_row

        return ("psycopg", (psycopg, dict_row), (psycopg.IntegrityError,))
    except ImportError:
        pass

    try:
        import psycopg2
        import psycopg2.extras

        return (
            "psycopg2",
            (psycopg2, psycopg2.extras.RealDictCursor),
            (psycopg2.IntegrityError,),
        )
    except ImportError:
        pass

    try:
        import pg8000.dbapi

        return ("pg8000", pg8000.dbapi, (pg8000.dbapi.IntegrityError,))
    except ImportError as exc:
        raise RuntimeError(
            "DATABASE_URL is set to PostgreSQL, but no PostgreSQL driver (psycopg, psycopg2, or pg8000) is installed."
        ) from exc


class DatabaseManager:
    """Thread-safe SQLite3 / PostgreSQL helper enforcing foreign keys and atomic transactions."""

    def __init__(self, db_path: Path | str | None = None, database_url: str | None = None) -> None:
        raw_url = (database_url if database_url is not None else get_settings().database_url).strip()
        if raw_url.startswith("postgres://"):
            raw_url = "postgresql://" + raw_url[len("postgres://") :]

        self.database_url = raw_url
        self.is_postgres = self.database_url.startswith("postgresql://")
        self.backend_name = "postgresql" if self.is_postgres else "sqlite"
        self._write_lock = threading.RLock()

        if self.is_postgres:
            self.db_path = None
            driver_name, driver_obj, pg_integrity = _load_postgres_driver()
            self._pg_driver_name = driver_name
            self._pg_driver = driver_obj
            self.integrity_errors: tuple[type[BaseException], ...] = (
                sqlite3.IntegrityError,
                *pg_integrity,
            )
        else:
            self.db_path = Path(db_path) if db_path is not None else get_settings().db_path
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._pg_driver_name = ""
            self._pg_driver = None
            self.integrity_errors = (sqlite3.IntegrityError,)

    def get_connection(self) -> Any:
        """Open a SQLite or PostgreSQL connection configured with dict-compatible rows."""
        if self.is_postgres:
            if self._pg_driver_name == "psycopg":
                psycopg_mod, dict_row = self._pg_driver
                raw_conn = psycopg_mod.connect(
                    self.database_url,
                    row_factory=dict_row,
                    connect_timeout=15,
                )
                return _PgConnectionWrapper(raw_conn, "psycopg", True)
            if self._pg_driver_name == "psycopg2":
                psycopg2_mod, real_dict_cursor = self._pg_driver
                raw_conn = psycopg2_mod.connect(
                    self.database_url,
                    cursor_factory=real_dict_cursor,
                    connect_timeout=15,
                )
                return _PgConnectionWrapper(raw_conn, "psycopg2", True)
            raw_conn = self._pg_driver.connect(self.database_url)
            return _PgConnectionWrapper(raw_conn, "pg8000", False)

        conn = sqlite3.connect(str(self.db_path), timeout=20.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 15000;")
        return conn

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        """Context manager providing serialized (SQLite) or MVCC (Postgres) commit/rollback semantics."""
        if self.is_postgres:
            conn = self.get_connection()
            try:
                yield conn
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise
            finally:
                conn.close()
            return

        with self._write_lock:
            conn = self.get_connection()
            try:
                yield conn
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
                raise
            finally:
                conn.close()

    def init_schema(self, schema_file: Path | None = None) -> None:
        """Create all normalized database tables and indexes."""
        path = schema_file or SCHEMA_PATH
        sql_script = path.read_text(encoding="utf-8")
        if self.is_postgres:
            statements = _sqlite_schema_to_postgres(sql_script)
            with self.transaction() as conn:
                for stmt in statements:
                    conn.execute(stmt)
            return

        with self._write_lock:
            conn = self.get_connection()
            try:
                conn.execute("PRAGMA journal_mode = WAL;")
                conn.execute("PRAGMA synchronous = NORMAL;")
                conn.executescript(sql_script)
                conn.commit()
            finally:
                conn.close()

    def fetch_one(self, query: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        """Execute a parameterized SELECT and return one row as a dict, or None."""
        conn = self.get_connection()
        try:
            cur = conn.execute(query, params)
            row = cur.fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def fetch_all(self, query: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        """Execute a parameterized SELECT and return all rows as dicts."""
        conn = self.get_connection()
        try:
            cur = conn.execute(query, params)
            return [dict(row) for row in cur.fetchall()]
        finally:
            conn.close()

    def execute(self, query: str, params: Sequence[Any] = ()) -> int:
        """Execute a single parameterized write statement inside a transaction."""
        with self.transaction() as conn:
            cur = conn.execute(query, params)
            return cur.rowcount
