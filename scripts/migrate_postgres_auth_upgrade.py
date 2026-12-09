"""Idempotent PostgreSQL schema migration for SmartLoan AI unified auth, profiles, and recovery."""
from __future__ import annotations

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from db import check_connection, db, init_schema  # noqa: E402


def run_migration() -> dict[str, object]:
    """Apply idempotent PostgreSQL schema upgrades and verify resulting tables."""
    with db() as conn:
        init_schema(conn)
        tables = conn.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
            ORDER BY table_name
            """
        ).fetchall()
    status = check_connection()
    return {
        "database": status.get("database"),
        "ok": bool(status.get("ok")),
        "tables": [row["table_name"] for row in tables],
    }


if __name__ == "__main__":
    summary = run_migration()
    print(f"PostgreSQL migration complete on '{summary['database']}': tables={summary['tables']}")
