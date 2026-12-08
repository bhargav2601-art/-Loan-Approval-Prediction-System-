# Logging Guide — SmartLoan AI

Centralized structured logging is configured in [logging_config.py](../logging_config.py) and wired into [app.py](../app.py) and [db.py](../db.py).

---

## 1. Architecture & Loggers

| Logger | Purpose |
|---|---|
| `app` (`app.logger`) | Application lifecycle, ML scoring summaries, validation/exception tracebacks |
| `smartloan.http` | HTTP request/response middleware (`method`, `path`, `status_code`, `duration_ms`, `request_id`) |
| `smartloan.db` | Pool initialization, dev query logs, slow-query warnings, SQLSTATE error diagnostics, rollbacks |

Logs are written simultaneously to:
1. **Standard output (`stdout`)** — structured JSON in production (`LOG_FORMAT=json`) or optional plain text in local development (`LOG_FORMAT=text`).
2. **Rotating log file (`logs/app.log`)** — always structured JSON (`5 MB` max size, `3` backups).

---

## 2. Log Levels

Set `LOG_LEVEL` in `.env`:

- `DEBUG`: Incoming request metadata and development-only sanitized SQL queries (`DB_LOG_QUERIES=true`).
- `INFO`: Normal HTTP request completion, DB pool initialization, prediction scoring summary.
- `WARNING`: `4xx` HTTP responses, slow SQL queries (`duration_ms >= SLOW_QUERY_MS`), transaction rollbacks.
- `ERROR`: `5xx` responses, unhandled exceptions with tracebacks, PostgreSQL query/constraint errors.
- `CRITICAL`: Fatal startup failures (e.g., invalid `APP_SECRET` in production).

---

## 3. Correlation IDs (`X-Request-ID`)

Every HTTP request gets a correlation ID via `register_request_logging(app)`:
- If the frontend (or `curl`) sends an `X-Request-ID` header (e.g. `ui_8f3a1c2d9b0e`), the backend adopts it.
- Otherwise Flask generates `req_<12-hex>`.
- Every backend log line (`smartloan.http`, `app`, `smartloan.db`) automatically includes `request_id`, and the HTTP response echoes `X-Request-ID` back to the client.

---

## 4. Security & Sensitive Data Redaction

SmartLoan AI enforces strict log hygiene:
- Passwords (`password`, `password_hash`), secrets (`APP_SECRET`), OTPs (`otp`), and tokens are masked as `***REDACTED***`.
- PostgreSQL URLs are masked via `mask_database_url()` (`postgresql://smartloan_user:***@127.0.0.1:5432/smartloan_db`).
- SQL parameter logging redacts queries touching `password_hash` or `otp_logs`.
- Prediction logs only record non-PII metadata (`feature_count`, `loan_type`, `employment_status`, probabilities, final status) — never raw `income`, `credit_score`, or `loan_amount`.

---

## 5. Viewing & Searching Logs

```bash
# Follow live JSON logs
tail -f logs/app.log

# Trace a single request end-to-end by its X-Request-ID
grep "ui_8f3a1c2d9b0e" logs/app.log

# Pretty-print error logs using jq (if installed)
grep '"level": "ERROR"' logs/app.log | jq .
```
