"""Idempotent migration script: SQLite (loan.db) -> PostgreSQL."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from db import BASE_DIR, check_connection, db, init_schema, mask_database_url


def _parse_ts(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _normalize_employment(value: Any) -> str:
    text = str(value or "salaried").strip().lower()
    if text in {"self-employed", "self employed"}:
        return "business"
    return text or "salaried"


def _reset_sequence(conn, table: str) -> int:
    row = conn.execute(
        f"""
        SELECT setval(
            pg_get_serial_sequence('{table}', 'id'),
            GREATEST(COALESCE((SELECT MAX(id) FROM {table}), 1), 1),
            (SELECT COUNT(*) > 0 FROM {table})
        ) AS seq_val
        """
    ).fetchone()
    return int(row["seq_val"])


def migrate(sqlite_path: Path) -> dict[str, Any]:
    if not sqlite_path.exists():
        raise FileNotFoundError(f"SQLite file not found: {sqlite_path}")

    health = check_connection()
    if not health.get("ok"):
        raise RuntimeError(f"PostgreSQL is unreachable ({mask_database_url()}): {health}")

    sq = sqlite3.connect(sqlite_path)
    sq.row_factory = sqlite3.Row
    try:
        users = sq.execute(
            "SELECT id, email, password_hash, name, role, phone, created_at FROM users ORDER BY id"
        ).fetchall()
        otp_logs = sq.execute(
            "SELECT id, phone, otp, expires_at, verified, created_at FROM otp_logs ORDER BY id"
        ).fetchall()
        loans = sq.execute(
            """
            SELECT
                id, user_id, income, credit_score, employment_status, loan_amount, existing_loans,
                loan_type, property_ownership, previous_loan, previous_loan_amount,
                previous_loan_tenure, previous_emi_regular, age, monthly_emi, loan_tenure,
                interest_rate, dti_ratio, emi_to_income_ratio, credit_utilization,
                result, approval_probability, confidence_score, risk_score, risk_category,
                reasons, suggestions, fraud_flags, top_factors, created_at
            FROM loans
            ORDER BY id
            """
        ).fetchall()
    finally:
        sq.close()

    with db() as conn:
        init_schema(conn)

        users_inserted = 0
        for row in users:
            res = conn.execute(
                """
                INSERT INTO users (id, email, password_hash, name, role, phone, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, COALESCE(%s, CURRENT_TIMESTAMP), COALESCE(%s, CURRENT_TIMESTAMP))
                ON CONFLICT (id) DO NOTHING
                RETURNING id
                """,
                (
                    row["id"],
                    row["email"],
                    row["password_hash"] or "",
                    row["name"],
                    (row["role"] or "user").lower(),
                    row["phone"],
                    _parse_ts(row["created_at"]),
                    _parse_ts(row["created_at"]),
                ),
            ).fetchone()
            if res:
                users_inserted += 1

        otp_inserted = 0
        for row in otp_logs:
            res = conn.execute(
                """
                INSERT INTO otp_logs (id, phone, otp, expires_at, verified, created_at)
                VALUES (%s, %s, %s, %s, %s, COALESCE(%s, CURRENT_TIMESTAMP))
                ON CONFLICT (id) DO NOTHING
                RETURNING id
                """,
                (
                    row["id"],
                    row["phone"],
                    row["otp"],
                    _parse_ts(row["expires_at"]),
                    int(row["verified"] or 0),
                    _parse_ts(row["created_at"]),
                ),
            ).fetchone()
            if res:
                otp_inserted += 1

        loans_inserted = 0
        for row in loans:
            res = conn.execute(
                """
                INSERT INTO loans (
                    id, user_id, income, credit_score, employment_status, loan_amount, existing_loans,
                    loan_type, property_ownership, previous_loan, previous_loan_amount,
                    previous_loan_tenure, previous_emi_regular, age, monthly_emi, loan_tenure,
                    interest_rate, dti_ratio, emi_to_income_ratio, credit_utilization,
                    result, approval_probability, confidence_score, risk_score, risk_category,
                    reasons, suggestions, fraud_flags, top_factors, created_at, updated_at
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, COALESCE(%s, CURRENT_TIMESTAMP), COALESCE(%s, CURRENT_TIMESTAMP)
                )
                ON CONFLICT (id) DO NOTHING
                RETURNING id
                """,
                (
                    row["id"],
                    row["user_id"],
                    float(row["income"] or 0),
                    int(row["credit_score"] or 0),
                    _normalize_employment(row["employment_status"]),
                    float(row["loan_amount"] or 0),
                    float(row["existing_loans"] or 0),
                    row["loan_type"] or "Personal Loan",
                    row["property_ownership"] or "No Property",
                    row["previous_loan"] or "No",
                    float(row["previous_loan_amount"] or 0),
                    int(row["previous_loan_tenure"] or 0),
                    row["previous_emi_regular"] or "N/A",
                    int(row["age"] or 18),
                    float(row["monthly_emi"] or 0),
                    int(row["loan_tenure"] or 24),
                    float(row["interest_rate"] or 0),
                    float(row["dti_ratio"] or 0),
                    float(row["emi_to_income_ratio"] or 0),
                    float(row["credit_utilization"] or 0),
                    row["result"],
                    float(row["approval_probability"] or 0),
                    float(row["confidence_score"] or 0),
                    float(row["risk_score"] or 0),
                    row["risk_category"] or "Moderate",
                    row["reasons"] or "[]",
                    row["suggestions"] or "[]",
                    row["fraud_flags"] or "[]",
                    row["top_factors"] or "[]",
                    _parse_ts(row["created_at"]),
                    _parse_ts(row["created_at"]),
                ),
            ).fetchone()
            if res:
                loans_inserted += 1

        seq_users = _reset_sequence(conn, "users")
        seq_otp = _reset_sequence(conn, "otp_logs")
        seq_loans = _reset_sequence(conn, "loans")

        pg_users_count = conn.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]
        pg_otp_count = conn.execute("SELECT COUNT(*) AS count FROM otp_logs").fetchone()["count"]
        pg_loans_count = conn.execute("SELECT COUNT(*) AS count FROM loans").fetchone()["count"]
        orphan_loans = conn.execute(
            """
            SELECT COUNT(*) AS count
            FROM loans l
            LEFT JOIN users u ON u.id = l.user_id
            WHERE l.user_id IS NOT NULL AND u.id IS NULL
            """
        ).fetchone()["count"]

    return {
        "target_database": mask_database_url(),
        "sqlite_counts": {"users": len(users), "otp_logs": len(otp_logs), "loans": len(loans)},
        "inserted_now": {"users": users_inserted, "otp_logs": otp_inserted, "loans": loans_inserted},
        "postgres_counts": {"users": pg_users_count, "otp_logs": pg_otp_count, "loans": pg_loans_count},
        "sequences": {"users": seq_users, "otp_logs": seq_otp, "loans": seq_loans},
        "orphan_loans": orphan_loans,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate SmartLoan AI SQLite data into PostgreSQL.")
    parser.add_argument(
        "--sqlite-path",
        type=Path,
        default=BASE_DIR / "loan.db",
        help="Path to the source SQLite database file (default: loan.db)",
    )
    args = parser.parse_args()
    summary = migrate(args.sqlite_path)
    print("Migration completed successfully:")
    for key, value in summary.items():
        print(f"  {key}: {value}")
    if summary["orphan_loans"] != 0:
        raise SystemExit("ERROR: Foreign key integrity check failed (orphan loans detected).")


if __name__ == "__main__":
    main()
