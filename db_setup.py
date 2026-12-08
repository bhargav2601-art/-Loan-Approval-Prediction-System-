from app import init_db
from db import check_connection


if __name__ == "__main__":
    init_db()
    status = check_connection()
    if status.get("ok"):
        print(
            f"PostgreSQL database '{status['database']}' is ready "
            f"({status['version']}, latency={status['latency_ms']}ms)."
        )
    else:
        raise SystemExit(f"Database check failed: {status}")
