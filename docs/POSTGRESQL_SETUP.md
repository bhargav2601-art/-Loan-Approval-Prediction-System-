# PostgreSQL Setup Guide — SmartLoan AI

SmartLoan AI uses **PostgreSQL 16** via `psycopg` (v3) and `psycopg_pool` ([db.py](../db.py), [app.py](../app.py)).

---

## 1. Install & Start PostgreSQL (macOS Homebrew)

```bash
# Install PostgreSQL 16 (if not already installed)
brew install postgresql@16

# Start PostgreSQL background service
brew services start postgresql@16

# Verify the server is accepting connections
pg_isready -h 127.0.0.1 -p 5432
```

---

## 2. Create Role and Databases

Create a dedicated application role (`smartloan_user`) and separate development (`smartloan_db`) and test (`smartloan_test`) databases:

```bash
psql -U "$USER" -d postgres -c "CREATE ROLE smartloan_user WITH LOGIN PASSWORD 'change-me';"
psql -U "$USER" -d postgres -c "CREATE DATABASE smartloan_db OWNER smartloan_user;"
psql -U "$USER" -d postgres -c "CREATE DATABASE smartloan_test OWNER smartloan_user;"
```

---

## 3. Configure `.env` (Never Commit Credentials)

Copy `.env.example` to `.env` and fill in your local PostgreSQL credentials:

```bash
cp .env.example .env
```

Key database settings in `.env`:

```env
DATABASE_URL=postgresql://smartloan_user:change-me@127.0.0.1:5432/smartloan_db
TEST_DATABASE_URL=postgresql://smartloan_user:change-me@127.0.0.1:5432/smartloan_test
DB_POOL_MIN=1
DB_POOL_MAX=10
DB_CONNECT_TIMEOUT=5
DB_LOG_QUERIES=true
SLOW_QUERY_MS=250
```

> **Security Note:** `.env` is excluded in `.gitignore`. In production (`APP_ENV=production`), `db.py` skips loading `.env` and requires real environment variables.

---

## 4. Initialize Schema & Migrate Existing SQLite Data

```bash
# 1. Create tables, constraints, and indexes in PostgreSQL
python3 db_setup.py

# 2. Migrate existing users, otp_logs, and loans from loan.db (idempotent)
python3 scripts/migrate_sqlite_to_postgres.py
```

The migration script:
- Preserves original primary keys (`id`) and `user_id` foreign keys.
- Normalizes legacy `self-employed` / `self employed` strings to `business`.
- Resets PostgreSQL identity sequences (`setval(pg_get_serial_sequence(...))`) so new inserts continue cleanly after the highest migrated ID.
- Verifies zero orphan loan rows.

---

## 5. Essential `psql` Commands

Connect to the SmartLoan AI database:

```bash
psql "postgresql://smartloan_user:change-me@127.0.0.1:5432/smartloan_db"
```

Useful interactive commands inside `psql`:

| Command | Purpose |
|---|---|
| `\l` | List all databases |
| `\dt` | List all tables in the current database |
| `\d users` | Inspect columns, constraints, and indexes on `users` |
| `\d loans` | Inspect columns, foreign keys, and partial indexes on `loans` |
| `\di` | List all indexes |
| `\x` | Toggle expanded vertical display for wide rows |
| `\q` | Exit `psql` |

Quick verification query:

```sql
SELECT
  (SELECT COUNT(*) FROM users) AS users_count,
  (SELECT COUNT(*) FROM otp_logs) AS otp_count,
  (SELECT COUNT(*) FROM loans) AS loans_count;
```
