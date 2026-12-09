from __future__ import annotations

import atexit
import logging
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse

import psycopg
from psycopg import errors as pg_errors
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional fallback if python-dotenv absent
    def load_dotenv(*_args, **_kwargs):
        return False

from logging_config import redact_text

BASE_DIR = Path(__file__).resolve().parent
if os.getenv("APP_ENV", os.getenv("FLASK_ENV", "development")).strip().lower() not in {"prod", "production"}:
    load_dotenv(BASE_DIR / ".env", override=False)

db_logger = logging.getLogger("smartloan.db")

_SENSITIVE_SQL_RE = re.compile(
    r"\b(password_hash|otp_logs|otp|password_reset_tokens|token_hash|answer_hash|user_recovery_questions|email_change_requests)\b",
    re.IGNORECASE,
)


class CompatRow(dict):
    """Dict row that also supports integer indexing (row[0]) like sqlite3.Row."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(key)


def compat_row_factory(cursor):
    """Psycopg row factory returning CompatRow instances."""
    base_factory = dict_row(cursor)

    def make_row(values):
        return CompatRow(base_factory(values))

    return make_row


def get_database_url(env: dict[str, str] | None = None, *, for_tests: bool = False) -> str:
    """Resolve the PostgreSQL connection URL from environment variables."""
    source = os.environ if env is None else env
    if for_tests:
        test_url = str(source.get("TEST_DATABASE_URL") or "").strip()
        if test_url:
            return test_url
    direct_url = str(source.get("DATABASE_URL") or "").strip()
    if direct_url:
        return direct_url

    host = str(source.get("PGHOST") or "127.0.0.1").strip()
    port = str(source.get("PGPORT") or "5432").strip()
    database = str(source.get("PGDATABASE") or ("smartloan_test" if for_tests else "smartloan_db")).strip()
    user = str(source.get("PGUSER") or "smartloan_user").strip()
    password = str(source.get("PGPASSWORD") or "").strip()

    user_q = quote_plus(user)
    if password:
        return f"postgresql://{user_q}:{quote_plus(password)}@{host}:{port}/{database}"
    return f"postgresql://{user_q}@{host}:{port}/{database}"


def mask_database_url(url: str | None = None) -> str:
    """Return a credential-safe PostgreSQL URL for logs and health responses."""
    return redact_text(url or get_database_url())


def _is_production() -> bool:
    app_env = os.getenv("APP_ENV", os.getenv("FLASK_ENV", "development")).strip().lower()
    return app_env in {"prod", "production"}


def _should_log_queries() -> bool:
    if _is_production():
        return False
    return os.getenv("DB_LOG_QUERIES", "false").strip().lower() == "true"


def _slow_query_threshold_ms() -> float:
    try:
        return float(os.getenv("SLOW_QUERY_MS", "250"))
    except ValueError:
        return 250.0


def _sanitize_sql_params(sql: str, params: Any) -> Any:
    if params is None:
        return None
    if _SENSITIVE_SQL_RE.search(sql):
        return "***REDACTED_PARAMS***"
    if isinstance(params, (list, tuple)):
        return [
            "***LONG_TEXT***" if isinstance(v, str) and len(v) > 200 else v
            for v in params
        ]
    return params


def _extract_pg_error_details(exc: psycopg.Error) -> dict[str, Any]:
    diag = getattr(exc, "diag", None)
    return {
        "sqlstate": getattr(exc, "sqlstate", None),
        "error_type": type(exc).__name__,
        "table": getattr(diag, "table_name", None) if diag else None,
        "column": getattr(diag, "column_name", None) if diag else None,
        "constraint": getattr(diag, "constraint_name", None) if diag else None,
    }


class DBConnectionProxy:
    """Thin proxy over psycopg.Connection providing timing, diagnostics, and safe query logging."""

    def __init__(self, raw_conn: psycopg.Connection):
        self._conn = raw_conn

    def execute(self, sql: str, params: Any = None):
        start = time.perf_counter()
        compact_sql = " ".join(sql.split())
        try:
            cursor = self._conn.execute(sql, params)
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            slow_threshold = _slow_query_threshold_ms()
            if duration_ms >= slow_threshold:
                db_logger.warning(
                    "Slow PostgreSQL query (%.2fms)",
                    duration_ms,
                    extra={
                        "event": "db_slow_query",
                        "duration_ms": duration_ms,
                        "sql": compact_sql[:300],
                    },
                )
            elif _should_log_queries():
                db_logger.debug(
                    "SQL executed (%.2fms): %s",
                    duration_ms,
                    compact_sql[:300],
                    extra={
                        "event": "db_query",
                        "duration_ms": duration_ms,
                        "params": _sanitize_sql_params(compact_sql, params),
                    },
                )
            return cursor
        except psycopg.Error as exc:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            details = _extract_pg_error_details(exc)
            db_logger.error(
                "PostgreSQL query failed (%s / sqlstate=%s): %s",
                details["error_type"],
                details["sqlstate"],
                redact_text(str(exc).splitlines()[0] if str(exc) else ""),
                extra={
                    "event": "db_query_error",
                    "duration_ms": duration_ms,
                    "sql": compact_sql[:300],
                    **details,
                },
            )
            raise

    def cursor(self, *args, **kwargs):
        return self._conn.cursor(*args, **kwargs)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def explain_query(self, sql: str, params: Any = None, *, analyze: bool = False) -> list[str]:
        """Return PostgreSQL EXPLAIN (or EXPLAIN ANALYZE) plan lines for diagnostics."""
        prefix = "EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT)" if analyze else "EXPLAIN (FORMAT TEXT)"
        rows = self.execute(f"{prefix} {sql}", params).fetchall()
        return [row[0] for row in rows]


_POOL: ConnectionPool | None = None
_POOL_KEY: tuple[str, int, int, int] | None = None
_ACTIVE_DATABASE_URL: str | None = None


def reconfigure_database(database_url: str | None = None) -> None:
    """Override the active database URL and close any previous connection pool."""
    global _ACTIVE_DATABASE_URL
    _ACTIVE_DATABASE_URL = database_url
    close_pool()


def active_database_url() -> str:
    return _ACTIVE_DATABASE_URL or get_database_url()


def get_pool() -> ConnectionPool:
    """Return a lazily initialized psycopg connection pool."""
    global _POOL, _POOL_KEY
    url = active_database_url()
    min_size = max(1, int(os.getenv("DB_POOL_MIN", "1")))
    max_size = max(min_size, int(os.getenv("DB_POOL_MAX", "10")))
    timeout = max(1, int(os.getenv("DB_CONNECT_TIMEOUT", "5")))
    key = (url, min_size, max_size, timeout)

    if _POOL is not None and _POOL_KEY == key:
        return _POOL

    close_pool()
    db_logger.info(
        "Initializing PostgreSQL connection pool",
        extra={
            "event": "db_pool_init",
            "database_url": mask_database_url(url),
            "min_size": min_size,
            "max_size": max_size,
        },
    )
    _POOL = ConnectionPool(
        conninfo=url,
        min_size=min_size,
        max_size=max_size,
        timeout=timeout,
        kwargs={"row_factory": compat_row_factory, "connect_timeout": timeout},
        open=True,
    )
    _POOL_KEY = key
    return _POOL


def close_pool() -> None:
    """Close the active PostgreSQL connection pool cleanly."""
    global _POOL, _POOL_KEY
    if _POOL is not None:
        try:
            _POOL.close(timeout=2.0)
        except Exception:
            db_logger.exception("Failed while closing PostgreSQL pool")
        _POOL = None
        _POOL_KEY = None


atexit.register(close_pool)


@contextmanager
def db():
    """Yield a pooled PostgreSQL connection wrapped in a transaction."""
    pool = get_pool()
    with pool.connection() as raw_conn:
        proxy = DBConnectionProxy(raw_conn)
        try:
            yield proxy
            raw_conn.commit()
        except Exception as exc:
            try:
                raw_conn.rollback()
            except Exception:
                db_logger.exception("Rollback failed after database error")
            db_logger.warning(
                "PostgreSQL transaction rolled back: %s",
                type(exc).__name__,
                extra={"event": "db_transaction_rollback", "error_type": type(exc).__name__},
            )
            raise


def check_connection() -> dict[str, Any]:
    """Run a PostgreSQL connectivity check and return safe diagnostic metadata."""
    url = active_database_url()
    parsed = urlparse(url)
    start = time.perf_counter()
    try:
        pool = get_pool()
        with db() as conn:
            row = conn.execute(
                "SELECT version() AS version, current_database() AS database_name, current_user AS db_user"
            ).fetchone()
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        stats = pool.get_stats()
        return {
            "ok": True,
            "database": row["database_name"],
            "user": row["db_user"],
            "host": parsed.hostname or "127.0.0.1",
            "port": parsed.port or 5432,
            "version": row["version"].split(",")[0] if row and row["version"] else "PostgreSQL",
            "latency_ms": latency_ms,
            "pool": {
                "pool_size": stats.get("pool_size"),
                "pool_available": stats.get("pool_available"),
                "requests_waiting": stats.get("requests_waiting"),
            },
        }
    except Exception as exc:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        db_logger.error(
            "PostgreSQL health check failed: %s",
            redact_text(str(exc)),
            extra={"event": "db_health_error", "latency_ms": latency_ms},
        )
        return {
            "ok": False,
            "host": parsed.hostname or "127.0.0.1",
            "port": parsed.port or 5432,
            "database": (parsed.path or "/").lstrip("/"),
            "latency_ms": latency_ms,
            "error": type(exc).__name__,
        }


def init_schema(conn: DBConnectionProxy) -> None:
    """Create PostgreSQL tables, constraints, and indexes idempotently."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL DEFAULT '',
            name TEXT,
            full_name TEXT,
            role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
            phone TEXT,
            age INTEGER CHECK (age IS NULL OR (age >= 18 AND age <= 120)),
            date_of_birth DATE,
            bank_name TEXT,
            account_holder_name TEXT,
            profile_picture TEXT,
            session_version INTEGER NOT NULL DEFAULT 1,
            recovery_failed_attempts INTEGER NOT NULL DEFAULT 0,
            recovery_locked_until TIMESTAMPTZ NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS otp_logs (
            id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            phone TEXT NOT NULL,
            otp TEXT NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            verified INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS loans (
            id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            user_id BIGINT REFERENCES users(id) ON DELETE RESTRICT,
            income DOUBLE PRECISION NOT NULL,
            credit_score INTEGER NOT NULL,
            employment_status TEXT NOT NULL,
            loan_amount DOUBLE PRECISION NOT NULL,
            existing_loans DOUBLE PRECISION NOT NULL DEFAULT 0,
            loan_type TEXT NOT NULL DEFAULT 'Personal Loan',
            property_ownership TEXT DEFAULT 'No Property',
            previous_loan TEXT DEFAULT 'No',
            previous_loan_amount DOUBLE PRECISION DEFAULT 0,
            previous_loan_tenure INTEGER DEFAULT 0,
            previous_emi_regular TEXT DEFAULT 'N/A',
            age INTEGER DEFAULT 18,
            monthly_emi DOUBLE PRECISION DEFAULT 0,
            loan_tenure INTEGER DEFAULT 24,
            interest_rate DOUBLE PRECISION DEFAULT 0,
            dti_ratio DOUBLE PRECISION DEFAULT 0,
            emi_to_income_ratio DOUBLE PRECISION DEFAULT 0,
            credit_utilization DOUBLE PRECISION DEFAULT 0,
            result TEXT NOT NULL,
            approval_probability DOUBLE PRECISION NOT NULL DEFAULT 0,
            confidence_score DOUBLE PRECISION DEFAULT 0,
            risk_score DOUBLE PRECISION NOT NULL,
            risk_category TEXT NOT NULL DEFAULT 'Moderate',
            reasons TEXT NOT NULL DEFAULT '[]',
            suggestions TEXT NOT NULL DEFAULT '[]',
            fraud_flags TEXT NOT NULL DEFAULT '[]',
            top_factors TEXT NOT NULL DEFAULT '[]',
            review_notes TEXT DEFAULT '',
            reviewed_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            deleted_at TIMESTAMPTZ NULL
        )
        """
    )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS auth_sessions (
            id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            session_id TEXT NOT NULL UNIQUE,
            user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at TIMESTAMPTZ NOT NULL,
            revoked_at TIMESTAMPTZ NULL,
            user_agent TEXT DEFAULT '',
            ip_address TEXT DEFAULT '',
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL UNIQUE,
            expires_at TIMESTAMPTZ NOT NULL,
            used_at TIMESTAMPTZ NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_recovery_questions (
            id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            question_key TEXT NOT NULL,
            question_text TEXT NOT NULL,
            answer_hash TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (user_id, question_key)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS email_change_requests (
            id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            new_email TEXT NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            expires_at TIMESTAMPTZ NOT NULL,
            verified_at TIMESTAMPTZ NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # Idempotent column upgrades for pre-existing PostgreSQL tables
    alter_statements = (
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS phone TEXT",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS full_name TEXT",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS age INTEGER",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS date_of_birth DATE",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS bank_name TEXT",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS account_holder_name TEXT",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_picture TEXT",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS session_version INTEGER NOT NULL DEFAULT 1",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS recovery_failed_attempts INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS recovery_locked_until TIMESTAMPTZ NULL",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP",
        "UPDATE users SET full_name = name WHERE full_name IS NULL AND name IS NOT NULL",
        "ALTER TABLE loans ADD COLUMN IF NOT EXISTS property_ownership TEXT DEFAULT 'No Property'",
        "ALTER TABLE loans ADD COLUMN IF NOT EXISTS previous_loan_tenure INTEGER DEFAULT 0",
        "ALTER TABLE loans ADD COLUMN IF NOT EXISTS previous_emi_regular TEXT DEFAULT 'N/A'",
        "ALTER TABLE loans ADD COLUMN IF NOT EXISTS age INTEGER DEFAULT 18",
        "ALTER TABLE loans ADD COLUMN IF NOT EXISTS confidence_score DOUBLE PRECISION DEFAULT 0",
        "ALTER TABLE loans ADD COLUMN IF NOT EXISTS interest_rate DOUBLE PRECISION DEFAULT 0",
        "ALTER TABLE loans ADD COLUMN IF NOT EXISTS dti_ratio DOUBLE PRECISION DEFAULT 0",
        "ALTER TABLE loans ADD COLUMN IF NOT EXISTS emi_to_income_ratio DOUBLE PRECISION DEFAULT 0",
        "ALTER TABLE loans ADD COLUMN IF NOT EXISTS credit_utilization DOUBLE PRECISION DEFAULT 0",
        "ALTER TABLE loans ADD COLUMN IF NOT EXISTS top_factors TEXT NOT NULL DEFAULT '[]'",
        "ALTER TABLE loans ADD COLUMN IF NOT EXISTS fraud_flags TEXT NOT NULL DEFAULT '[]'",
        "ALTER TABLE loans ADD COLUMN IF NOT EXISTS review_notes TEXT DEFAULT ''",
        "ALTER TABLE loans ADD COLUMN IF NOT EXISTS reviewed_by BIGINT REFERENCES users(id) ON DELETE SET NULL",
        "ALTER TABLE loans ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP",
        "ALTER TABLE loans ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ NULL",
    )
    for stmt in alter_statements:
        conn.execute(stmt)

    # Performance & lookup indexes
    index_statements = (
        "CREATE INDEX IF NOT EXISTS idx_users_lower_email ON users (lower(email))",
        "CREATE INDEX IF NOT EXISTS idx_users_phone_role ON users (phone, role)",
        "CREATE INDEX IF NOT EXISTS idx_otp_logs_lookup ON otp_logs (phone, verified, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_auth_sessions_user_active ON auth_sessions (user_id, expires_at DESC) WHERE revoked_at IS NULL",
        "CREATE INDEX IF NOT EXISTS idx_password_reset_user ON password_reset_tokens (user_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_recovery_questions_user ON user_recovery_questions (user_id)",
        "CREATE INDEX IF NOT EXISTS idx_email_change_user ON email_change_requests (user_id, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_loans_user_created ON loans (user_id, created_at DESC) WHERE deleted_at IS NULL",
        "CREATE INDEX IF NOT EXISTS idx_loans_result_created ON loans (result, created_at DESC) WHERE deleted_at IS NULL",
        "CREATE INDEX IF NOT EXISTS idx_loans_deleted_at ON loans (deleted_at)",
    )
    for stmt in index_statements:
        conn.execute(stmt)


__all__ = [
    "CompatRow",
    "DBConnectionProxy",
    "active_database_url",
    "check_connection",
    "close_pool",
    "db",
    "get_database_url",
    "get_pool",
    "init_schema",
    "mask_database_url",
    "pg_errors",
    "reconfigure_database",
]
