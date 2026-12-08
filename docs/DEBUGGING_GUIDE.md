# End-to-End Debugging Guide — SmartLoan AI

This guide explains how to debug issues across the **React Frontend**, **Flask Backend**, and **PostgreSQL Database** using correlation IDs, DevTools, structured logs, and `psql`.

---

## 1. Frontend Debugging (React + Browser DevTools)

All API requests pass through [frontend/src/apiClient.js](../frontend/src/apiClient.js), and unexpected React render errors are caught by [frontend/src/ErrorBoundary.jsx](../frontend/src/ErrorBoundary.jsx).

### Browser DevTools Workflow
1. **Console Tab:**
   - In development (`npm run dev`), `apiClient.js` logs `[SmartLoan API]` lines with `method`, `path`, `status`, `durationMs`, and `requestId` (never passwords or financial fields).
   - Run `window.__SMARTLOAN_DEBUG__.recentRequests()` in the DevTools Console to inspect the last 25 API calls and their `requestId` values.
2. **Network Tab:**
   - Filter by `Fetch/XHR` to inspect `/api/*` calls.
   - Check **Request Headers** (`X-Request-ID`) and **Response Headers** (`X-Request-ID`), **Status**, and **Response** JSON (`{ "error": "...", "request_id": "..." }`).
   - Verify Vite proxy routing (`http://localhost:5173/api/...` -> `http://127.0.0.1:5001/api/...` in [frontend/vite.config.js](../frontend/vite.config.js)).
3. **HTTP Status Meanings in `apiClient.js`:**
   - `400`: Malformed JSON or invalid numeric/tenure payload.
   - `401`: Unauthenticated or expired session cookie (triggers automatic redirect to login on protected routes).
   - `403`: Role/ownership violation (e.g., customer calling `/api/admin/stats` or editing another user's loan).
   - `404`: Missing or soft-deleted loan ID.
   - `409`: Duplicate email (`23505`) or FK delete restriction (`23503`).
   - `422`: Domain validation error on `PATCH /api/loans/<id>`.
   - `500` / `503`: Unhandled backend exception or PostgreSQL downtime (check `request_id` in `logs/app.log`).

---

## 2. Backend Debugging (Flask)

- Check `/api/health` to verify both PostgreSQL connectivity (`database.ok`, `latency_ms`, pool stats) and ML model readiness (`model_ready`):
  ```bash
  curl -i http://127.0.0.1:5001/api/health
  ```
- Inspect full stack traces and request timing in `logs/app.log` by grepping the `X-Request-ID` shown in Browser DevTools.

---

## 3. Database Debugging (PostgreSQL & `psql`)

### Development Query Diagnostics
In `.env` (non-production only):
```env
DB_LOG_QUERIES=true
SLOW_QUERY_MS=250
```
- Queries slower than `SLOW_QUERY_MS` emit `WARNING` logs with `event: "db_slow_query"`.
- PostgreSQL errors emit `ERROR` logs with `sqlstate`, `constraint`, `table`, and `column`.

### Common PostgreSQL Error Codes (`SQLSTATE`)
| SQLSTATE | Exception | Meaning & Fix |
|---|---|---|
| `23505` | `UniqueViolation` | Duplicate email in `users` — return `409 Conflict` |
| `23503` | `ForeignKeyViolation` | `loans.user_id` missing in `users`, or deleting a user with loans (`ON DELETE RESTRICT`) |
| `23502` | `NotNullViolation` | Required column missing a value in `INSERT`/`UPDATE` |
| `42P01` | `UndefinedTable` | Table missing — run `python3 db_setup.py` |
| `08006` / `PoolTimeout` | Connection failure | PostgreSQL stopped or wrong `DATABASE_URL` — run `pg_isready` / `brew services start postgresql@16` |

### `EXPLAIN` and `EXPLAIN ANALYZE`
Verify index usage in `psql`:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT * FROM loans
WHERE user_id = 3 AND deleted_at IS NULL
ORDER BY created_at DESC;
```
Look for `Index Scan using idx_loans_user_created` rather than a full `Seq Scan`.

### Inspect Active Connections
```sql
SELECT pid, usename, datname, state, query_start, left(query, 80) AS query
FROM pg_stat_activity
WHERE datname = 'smartloan_db';
```

---

## 4. End-to-End Request Trace Example

Tracing a single loan submission (`POST /api/predict`) across all 3 layers:

1. **React (`LoanForm` -> `apiClient.js`):** User submits form. `apiClient.js` attaches header `X-Request-ID: ui_a1b2c3d4e5f6` and logs in DevTools Console.
2. **Flask Middleware (`logging_config.py`):** `before_request` reads `X-Request-ID` into `g.request_id = 'ui_a1b2c3d4e5f6'`.
3. **Validation & ML (`app.py`):** `prediction_payload()` validates inputs, runs `risk_engine.engineer_features()`, Random Forest `predict_proba()`, and `underwriting_engine.evaluate()`, logging under `request_id: "ui_a1b2c3d4e5f6"`.
4. **SQLAlchemy/Psycopg (`db.py`):** `conn.execute("INSERT INTO loans(...) ... RETURNING id, created_at")` runs inside `with db() as conn:`, logging query duration under `request_id: "ui_a1b2c3d4e5f6"`.
5. **PostgreSQL:** Stores the row, updates `idx_loans_user_created`, commits transaction.
6. **Response & UI:** Flask returns HTTP `200` with `id`, `created_at`, and header `X-Request-ID: ui_a1b2c3d4e5f6`; React updates `latestResult`, refreshes `/api/history`, and renders the Result view.

Trace all logs for that single submission:
```bash
grep "ui_a1b2c3d4e5f6" logs/app.log
```
