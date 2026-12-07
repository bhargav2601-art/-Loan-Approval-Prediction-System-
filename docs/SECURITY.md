# Security Architecture & Hardening Status — SmartLoan AI

## 1. Implemented Security Controls

1. **Secret Key Management (`resolve_app_secret` in `app.py`):**
   - No hardcoded fallback secret is used.
   - When `APP_ENV` / `FLASK_ENV` is `production`, startup fails with `RuntimeError` if `APP_SECRET` is missing, shorter than 32 characters, or matches weak/placeholder strings.
   - In development, if `APP_SECRET` is unset, an ephemeral per-process `secrets.token_hex(32)` is generated.
2. **Debug Mode & Session Cookies:**
   - Flask `debug` is forced `False` when `IS_PRODUCTION` is `True`.
   - Cookies enforce `SESSION_COOKIE_HTTPONLY=True`, `SESSION_COOKIE_SAMESITE=Lax` (configurable), and `SESSION_COOKIE_SECURE=True` in production.
   - `session.clear()` is called before assigning `session["user_id"]` on registration, login, and OTP verification.
3. **CORS Origin Allowlist:**
   - Replaced wildcard/reflected origin headers with `get_allowed_cors_origins()` reading `CORS_ALLOWED_ORIGINS`.
   - Unlisted origins receive `Vary: Origin` without `Access-Control-Allow-Origin` or `Access-Control-Allow-Credentials`. In production with `CORS_ALLOWED_ORIGINS` unset, cross-origin credentialed requests are denied by default.
4. **Password Hashing & Admin Account Protection:**
   - Passwords are hashed with `werkzeug.security.generate_password_hash` and verified with `check_password_hash`.
   - `init_db()` never resets an existing administrator's password hash and never seeds default credentials in production.
5. **OTP Handling:**
   - 6-digit OTPs are generated via `secrets.randbelow`, invalidate prior unverified OTPs for the phone number, expire after 5 minutes, and are compared with `hmac.compare_digest`.
   - `dev_otp` is omitted from `/api/send_otp` responses in production (`IS_PRODUCTION=True`) and whenever `ALLOW_DEV_OTP=false`.
6. **Role-Based Access Control:**
   - `require_role("user")` and `require_role("admin")` enforce session authentication (`401`) and role isolation (`403`).
7. **Input Validation, Error Handling & Log Hygiene:**
   - Rejects `NaN`, `Inf`, negative debts/tenures, booleans in numeric fields, ambiguous tenure values, and out-of-range inputs with HTTP `400`.
   - Unexpected `500` responses return generic `{"error": "Internal server error"}` without exposing stack traces or exception strings.
   - `log_prediction_inputs` logs only `feature_count`, `loan_type`, and `employment_status`—never raw applicant income, credit score, loan amount, or `app.secret_key`.

---

## 2. Remaining Production Prerequisites

SmartLoan AI is **ready for controlled demonstration**, but the following must be completed before unrestricted public production deployment:

| Priority | Requirement | Current State |
|---|---|---|
| High | External SMS gateway in `/api/send_otp` | Production suppresses `dev_otp`, but an SMS provider (e.g., Twilio) is not yet wired to deliver OTPs. |
| High | Brute-force & rate limiting | `/api/login`, `/api/send_otp`, `/api/verify_otp`, and `/api/register` do not yet enforce per-IP/per-account throttling or lockout. |
| High | Production WSGI server & TLS termination | `python3 app.py` invokes Flask's built-in server; deploy behind Gunicorn/Waitress and HTTPS reverse proxy. |
| Medium | Multi-user database concurrency | SQLite (`loan.db`) is single-writer; migrate to PostgreSQL for concurrent multi-worker production workloads. |
| Low | Plaintext OTP storage at rest | `otp_logs.otp` stores short-lived 6-digit codes as text rather than HMAC/hashed digests. |
