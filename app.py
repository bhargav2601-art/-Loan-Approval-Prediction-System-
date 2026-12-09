import hashlib
import hmac
import json
import logging
import math
import os
import pickle
import re
import secrets
import smtplib
import threading
import time
from email.message import EmailMessage
from pathlib import Path
from datetime import date, datetime, timedelta, timezone

import bcrypt
import numpy as np
import pandas as pd
from flask import Flask, g, jsonify, request, send_from_directory, session, url_for
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash

from db import check_connection, db, init_schema, pg_errors, reconfigure_database
from logging_config import configure_logging, register_request_logging

from risk_engine import (
    LOAN_TYPE_BASE_RATES,
    calculate_eligible_monthly_income,
    calculate_emi,
    engineer_features,
    normalize_loan_type,
    normalize_loan_tenure_months,
    normalize_previous_loan,
    tenure_years,
)
from underwriting_engine import (
    evaluate as evaluate_underwriting,
    normalize_employment_status,
    validate_age,
    validate_employment_profile,
)

BASE_DIR = Path(__file__).resolve().parent
MODELS_DIR = BASE_DIR / "models"
LATEST_MODEL_PATH = MODELS_DIR / "model_latest.pkl"
MODEL_PATH = BASE_DIR / "model.pkl"
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"

APP_ENV = os.getenv("APP_ENV", os.getenv("FLASK_ENV", "development")).strip().lower()
IS_PRODUCTION = APP_ENV in {"prod", "production"}
DEFAULT_DEV_CORS_ORIGINS = (
    "http://127.0.0.1:5001",
    "http://localhost:5001",
    "http://127.0.0.1:5173",
    "http://localhost:5173",
)
_INSECURE_SECRETS = {
    "smartloan-dev-secret",
    "changeme",
    "secret",
    "dev-secret",
    "default",
    "password",
}


def resolve_app_secret(env=None, is_production=None):
    source = os.environ if env is None else env
    prod = IS_PRODUCTION if is_production is None else bool(is_production)
    secret = str(source.get("APP_SECRET") or "").strip()
    if prod:
        lowered = secret.lower()
        if (
            not secret
            or len(secret) < 32
            or lowered in _INSECURE_SECRETS
            or any(marker in lowered for marker in ("replace", "placeholder", "example"))
        ):
            raise RuntimeError(
                "APP_SECRET must be set to a strong secret (>= 32 characters) in production."
            )
        return secret
    return secret or secrets.token_hex(32)


def get_allowed_cors_origins(env=None, is_production=None):
    source = os.environ if env is None else env
    prod = IS_PRODUCTION if is_production is None else bool(is_production)
    raw = source.get("CORS_ALLOWED_ORIGINS")
    if raw is not None:
        return tuple(origin.strip() for origin in raw.split(",") if origin.strip())
    return () if prod else DEFAULT_DEV_CORS_ORIGINS


def allow_dev_otp(env=None, is_production=None):
    source = os.environ if env is None else env
    prod = IS_PRODUCTION if is_production is None else bool(is_production)
    if prod:
        return False
    return str(source.get("ALLOW_DEV_OTP", "true")).strip().lower() == "true"


def resolve_session_lifetime_hours(env=None):
    source = os.environ if env is None else env
    try:
        hours = int(str(source.get("SESSION_LIFETIME_HOURS") or "8").strip())
    except ValueError:
        hours = 8
    return max(1, min(168, hours))


app = Flask(__name__, static_folder=None)
app.secret_key = resolve_app_secret()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE=os.getenv("SESSION_COOKIE_SAMESITE", "Lax"),
    SESSION_COOKIE_SECURE=IS_PRODUCTION or os.getenv("SESSION_COOKIE_SECURE", "false").strip().lower() == "true",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=resolve_session_lifetime_hours()),
)
configure_logging(app, is_production=IS_PRODUCTION)
register_request_logging(app)


def load_model_bundle():
    model_candidate = LATEST_MODEL_PATH if LATEST_MODEL_PATH.exists() else MODEL_PATH
    if not model_candidate.exists():
        raise FileNotFoundError("No trained model found. Run: python3 train_model.py")
    with model_candidate.open("rb") as file:
        bundle = pickle.load(file)
    if not isinstance(bundle, dict):
        raise ValueError(f"{model_candidate.name} is invalid. Expected a bundle dictionary.")
    if "model" not in bundle or bundle["model"] is None:
        raise KeyError(f"{model_candidate.name} is missing the trained model object.")
    required_keys = {
        "artifact_version",
        "model",
        "scaler",
        "raw_features",
        "model_features",
        "categorical_features",
        "numeric_features",
        "class_labels",
        "label_mapping",
        "decision_threshold",
    }
    if not required_keys.issubset(bundle):
        raise ValueError(f"{model_candidate.name} is outdated or incomplete. Run: python3 train_model.py")
    return bundle

MODEL_LOAD_ERROR = None
MODEL_BUNDLE = {}
MODEL = None
SCALER = None
MODEL_FEATURES = []
NUMERIC_FEATURES = []
CLASS_LABELS = []
LABEL_MAPPING = {}
APPROVED_CLASS = None
APPROVED_CLASS_INDEX = 0
DECISION_THRESHOLD = 0.7

try:
    MODEL_BUNDLE = load_model_bundle()
    MODEL = MODEL_BUNDLE["model"]
    SCALER = MODEL_BUNDLE["scaler"]
    MODEL_FEATURES = MODEL_BUNDLE["model_features"]
    NUMERIC_FEATURES = MODEL_BUNDLE["numeric_features"]
    CLASS_LABELS = [int(value) for value in MODEL_BUNDLE["class_labels"]]
    LABEL_MAPPING = MODEL_BUNDLE["label_mapping"]
    APPROVED_CLASS = int(LABEL_MAPPING["Approved"])
    APPROVED_CLASS_INDEX = CLASS_LABELS.index(APPROVED_CLASS)
    DECISION_THRESHOLD = float(MODEL_BUNDLE.get("decision_threshold", 0.7))
except Exception as exc:
    MODEL_LOAD_ERROR = str(exc)
    app.logger.exception("Model initialization failed: %s", exc)


def init_db():
    with db() as conn:
        init_schema(conn)

        legacy_employment_values = ("self" + "-employed", "self" + " employed")
        conn.execute(
            "UPDATE loans SET employment_status='business' WHERE lower(employment_status) IN (%s, %s)",
            legacy_employment_values,
        )

        admin_email = os.getenv("ADMIN_EMAIL", "").strip().lower()
        admin_password = os.getenv("ADMIN_PASSWORD", "")
        if admin_email and admin_password:
            has_any_admin = conn.execute("SELECT 1 FROM users WHERE role='admin' LIMIT 1").fetchone()
            existing_admin = conn.execute("SELECT id FROM users WHERE lower(email)=lower(%s)", (admin_email,)).fetchone()
            if not has_any_admin and not existing_admin:
                if IS_PRODUCTION and len(admin_password) < 12:
                    raise RuntimeError("Bootstrap ADMIN_PASSWORD must be at least 12 characters in production.")
                conn.execute(
                    "INSERT INTO users(email, password_hash, name, full_name, role) VALUES(%s,%s,%s,%s,%s)",
                    (admin_email, hash_password(admin_password), "Bank Officer", "Bank Officer", "admin"),
                )

        if not IS_PRODUCTION and os.getenv("SEED_DEMO_USERS", "false").strip().lower() == "true":
            demo_email = os.getenv("DEMO_CUSTOMER_EMAIL", "").strip().lower()
            demo_password = os.getenv("DEMO_CUSTOMER_PASSWORD", "")
            if demo_email and demo_password:
                existing_customer = conn.execute("SELECT id FROM users WHERE lower(email)=lower(%s)", (demo_email,)).fetchone()
                if not existing_customer:
                    conn.execute(
                        "INSERT INTO users(email, password_hash, name, full_name, role, phone) VALUES(%s,%s,%s,%s,%s,%s)",
                        (demo_email, hash_password(demo_password), "Demo Customer", "Demo Customer", "user", "9876543210"),
                    )


@app.after_request
def cors(response):
    origin = request.headers.get("Origin")
    allowed = get_allowed_cors_origins()
    response.headers["Vary"] = "Origin"
    if origin and origin in allowed:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-Request-ID, X-CSRF-Token"
        response.headers["Access-Control-Allow-Methods"] = "GET,POST,PUT,PATCH,DELETE,OPTIONS"
        response.headers["Access-Control-Expose-Headers"] = "X-Request-ID"
    return response


def wants_json_error():
    return request.path.startswith("/api/") or request.path in {
        "/predict",
        "/login",
        "/register",
        "/logout",
        "/send_otp",
        "/verify_otp",
    }


@app.errorhandler(HTTPException)
def handle_http_exception(error):
    if not wants_json_error():
        return error
    app.logger.warning(
        "HTTP %s on %s: %s",
        error.code,
        request.path,
        error.description,
        extra={"event": "http_exception", "status_code": error.code},
    )
    return jsonify({
        "error": error.description or "Request failed",
        "request_id": getattr(g, "request_id", None),
    }), error.code


@app.errorhandler(pg_errors.Error)
def handle_database_exception(error):
    app.logger.exception("PostgreSQL error on %s", request.path)
    if wants_json_error():
        return jsonify({
            "error": "Database operation failed.",
            "code": getattr(error, "sqlstate", None),
            "request_id": getattr(g, "request_id", None),
        }), 500
    return ("Database operation failed", 500)


@app.errorhandler(Exception)
def handle_unexpected_exception(error):
    app.logger.exception("Unhandled server error on %s", request.path)
    if wants_json_error():
        return jsonify({
            "error": "Internal server error",
            "request_id": getattr(g, "request_id", None),
        }), 500
    return ("Internal server error", 500)


@app.route("/api/<path:_>", methods=["OPTIONS"])
def options(_):
    return ("", 204)


EMAIL_REGEX = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
FORBIDDEN_BANK_KEYS = {
    "pin",
    "atm_pin",
    "upi_pin",
    "cvv",
    "cvc",
    "card_number",
    "debit_card",
    "credit_card",
    "bank_password",
    "netbanking_password",
    "account_pin",
    "mpin",
}
RECOVERY_QUESTION_CATALOG = (
    {"key": "favourite_colour", "text": "What is your favourite colour?"},
    {"key": "favourite_celebrity", "text": "Who is your favourite celebrity?"},
    {"key": "favourite_dress", "text": "What is your favourite dress or clothing style?"},
    {"key": "favourite_person", "text": "Who is your favourite person?"},
    {"key": "favourite_movie", "text": "What is your favourite movie?"},
    {"key": "childhood_nickname", "text": "What is your favourite childhood nickname?"},
)
RECOVERY_QUESTION_MAP = {item["key"]: item["text"] for item in RECOVERY_QUESTION_CATALOG}


def hash_password(password: str) -> str:
    """Hash a password or recovery answer using salted bcrypt."""
    return bcrypt.hashpw(str(password).encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(stored_hash: str, candidate: str) -> bool:
    """Verify bcrypt hashes and retain backward compatibility with legacy Werkzeug hashes."""
    if not stored_hash or candidate is None:
        return False
    if stored_hash.startswith(("$2a$", "$2b$", "$2y$")):
        try:
            return bcrypt.checkpw(str(candidate).encode("utf-8"), stored_hash.encode("utf-8"))
        except ValueError:
            return False
    return check_password_hash(stored_hash, str(candidate))


def validate_password_strength(password: str) -> str | None:
    """Enforce strong password rules (>= 8 chars, upper, lower, digit, special char)."""
    if not isinstance(password, str) or len(password) < 8:
        return "Password must be at least 8 characters long."
    if len(password) > 128:
        return "Password must be 128 characters or fewer."
    if not re.search(r"[A-Z]", password):
        return "Password must contain at least one uppercase letter."
    if not re.search(r"[a-z]", password):
        return "Password must contain at least one lowercase letter."
    if not re.search(r"\d", password):
        return "Password must contain at least one number."
    if not re.search(r"[^A-Za-z0-9]", password):
        return "Password must contain at least one special character."
    return None


def hash_token(raw_token: str) -> str:
    """Compute SHA-256 hex digest for single-use reset and verification tokens."""
    return hashlib.sha256(str(raw_token or "").encode("utf-8")).hexdigest()


def normalize_recovery_answer(answer: str) -> str:
    return " ".join(str(answer or "").strip().lower().split())


def hash_recovery_answer(answer: str) -> str:
    return hash_password(normalize_recovery_answer(answer))


def verify_recovery_answer(stored_hash: str, candidate: str) -> bool:
    normalized = normalize_recovery_answer(candidate)
    if not normalized:
        return False
    return verify_password(stored_hash, normalized)


class SlidingWindowRateLimiter:
    """Thread-safe sliding-window rate limiter for auth and recovery endpoints."""

    def __init__(self):
        self._lock = threading.Lock()
        self._hits: dict[tuple[str, str], list[float]] = {}

    def allow(self, bucket: str, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        composite = (bucket, key)
        with self._lock:
            entries = [ts for ts in self._hits.get(composite, []) if ts > cutoff]
            if len(entries) >= limit:
                retry_after = max(1, int(math.ceil(entries[0] + window_seconds - now)))
                self._hits[composite] = entries
                return False, retry_after
            entries.append(now)
            self._hits[composite] = entries
            return True, 0

    def reset(self, bucket: str | None = None) -> None:
        with self._lock:
            if bucket is None:
                self._hits.clear()
            else:
                self._hits = {k: v for k, v in self._hits.items() if k[0] != bucket}


RATE_LIMITER = SlidingWindowRateLimiter()


def reset_rate_limits() -> None:
    RATE_LIMITER.reset()


def client_ip() -> str:
    forwarded = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    return forwarded or request.remote_addr or "unknown"


def check_rate_limit(bucket: str, key: str, limit: int, window_seconds: int):
    allowed, retry_after = RATE_LIMITER.allow(bucket, key, limit, window_seconds)
    if allowed:
        return None
    resp = jsonify({"error": "Too many attempts. Please wait and try again later.", "retry_after_seconds": retry_after})
    resp.status_code = 429
    resp.headers["Retry-After"] = str(retry_after)
    return resp


def smtp_configured(env=None) -> bool:
    source = os.environ if env is None else env
    host = str(source.get("SMTP_HOST") or "").strip()
    sender = str(source.get("SMTP_FROM") or source.get("SMTP_USER") or "").strip()
    return bool(host and sender)


def send_security_email(to_email: str, subject: str, body_text: str) -> bool:
    """Send transactional security emails when SMTP is configured; never fake delivery."""
    if not smtp_configured():
        return False
    host = str(os.getenv("SMTP_HOST") or "").strip()
    port = int(str(os.getenv("SMTP_PORT") or "587").strip())
    smtp_user = str(os.getenv("SMTP_USER") or "").strip()
    smtp_password = str(os.getenv("SMTP_PASSWORD") or "")
    sender = str(os.getenv("SMTP_FROM") or smtp_user).strip()
    use_tls = str(os.getenv("SMTP_USE_TLS", "true")).strip().lower() == "true"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(body_text)

    try:
        with smtplib.SMTP(host, port, timeout=10) as server:
            if use_tls:
                server.starttls()
            if smtp_user and smtp_password:
                server.login(smtp_user, smtp_password)
            server.send_message(msg)
        return True
    except Exception:
        app.logger.warning("SMTP email delivery failed", extra={"event": "smtp_delivery_error"})
        return False


def app_base_url() -> str:
    return str(os.getenv("APP_BASE_URL") or "http://127.0.0.1:5001").rstrip("/")


def create_authenticated_session(user) -> str:
    """Create a database-backed authenticated session and rotate CSRF token."""
    sid = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + app.config["PERMANENT_SESSION_LIFETIME"]
    ua = str(request.headers.get("User-Agent") or "")[:300]
    ip = client_ip()[:100]
    with db() as conn:
        conn.execute(
            """
            INSERT INTO auth_sessions(session_id, user_id, expires_at, user_agent, ip_address)
            VALUES(%s, %s, %s, %s, %s)
            """,
            (sid, user["id"], expires_at, ua, ip),
        )
    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    session["sid"] = sid
    session["sv"] = int(user.get("session_version") or 1)
    session["csrf_token"] = csrf_token
    return csrf_token


def invalidate_user_sessions(conn, user_id: int, except_sid: str | None = None) -> int:
    """Increment user session_version and revoke active DB-backed sessions."""
    row = conn.execute(
        "UPDATE users SET session_version = session_version + 1, updated_at = CURRENT_TIMESTAMP WHERE id = %s RETURNING session_version",
        (user_id,),
    ).fetchone()
    if except_sid:
        conn.execute(
            "UPDATE auth_sessions SET revoked_at = CURRENT_TIMESTAMP WHERE user_id = %s AND session_id != %s AND revoked_at IS NULL",
            (user_id, except_sid),
        )
    else:
        conn.execute(
            "UPDATE auth_sessions SET revoked_at = CURRENT_TIMESTAMP WHERE user_id = %s AND revoked_at IS NULL",
            (user_id,),
        )
    return int(row["session_version"]) if row else 1


_CSRF_EXEMPT_PATHS = {
    "/api/login",
    "/login",
    "/api/register",
    "/register",
    "/api/forgot-password",
    "/api/reset-password",
    "/api/recovery-questions/challenge",
    "/api/recovery-questions/verify",
    "/api/send_otp",
    "/send_otp",
    "/api/verify_otp",
    "/verify_otp",
}


@app.before_request
def enforce_csrf_for_authenticated_mutations():
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return None
    if request.path in _CSRF_EXEMPT_PATHS:
        return None
    if not session.get("user_id"):
        return None
    expected = session.get("csrf_token")
    provided = request.headers.get("X-CSRF-Token")
    if not expected or not provided or not hmac.compare_digest(str(expected), str(provided)):
        return jsonify({"error": "Invalid or missing CSRF token."}), 403
    return None


def current_user():
    user_id = session.get("user_id")
    sid = session.get("sid")
    sv = session.get("sv")
    if not user_id or not sid:
        return None
    now = datetime.now(timezone.utc)
    with db() as conn:
        user = conn.execute(
            """
            SELECT u.*
            FROM users u
            JOIN auth_sessions s ON s.user_id = u.id
            WHERE u.id = %s
              AND s.session_id = %s
              AND s.revoked_at IS NULL
              AND s.expires_at > %s
              AND u.session_version = %s
            """,
            (user_id, sid, now, int(sv or 1)),
        ).fetchone()
    if not user:
        session.clear()
        return None
    return user


def require_user():
    user = current_user()
    if not user:
        return None, (jsonify({"error": "Authentication required"}), 401)
    return user, None


def require_role(role):
    user, error = require_user()
    if error:
        return None, error
    if user["role"] != role:
        return None, (jsonify({"error": "Access Denied – Unauthorized Role"}), 403)
    return user, None


def user_to_dict(user):
    email = user["email"] or ""
    full_name = (user.get("full_name") or user.get("name") or (email.split("@")[0] if email else "Customer")).strip()
    return {
        "id": user["id"],
        "name": full_name,
        "full_name": full_name,
        "email": email,
        "phone": user["phone"] if "phone" in user.keys() else "",
        "role": user["role"] or "user",
        "age": user.get("age"),
        "date_of_birth": user["date_of_birth"].isoformat() if hasattr(user.get("date_of_birth"), "isoformat") else user.get("date_of_birth"),
        "bank_name": user.get("bank_name") or "",
        "account_holder_name": user.get("account_holder_name") or "",
        "profile_picture": user.get("profile_picture") or "",
        "created_at": _serialize_timestamp(user.get("created_at")),
        "updated_at": _serialize_timestamp(user.get("updated_at")),
    }


def normalize_email(email):
    return str(email or "").strip().lower()


def valid_email(email):
    return bool(email and len(email) <= 254 and EMAIL_REGEX.match(email))


def normalize_phone(phone):
    return "".join(ch for ch in str(phone or "") if ch.isdigit())


def _parse_exact_int(value, field_name):
    if isinstance(value, bool):
        raise ValueError(f"Invalid integer value for {field_name}.")
    num = _finite_float(value, field_name)
    if not num.is_integer():
        raise ValueError(f"{field_name} must be a whole number.")
    return int(num)


def parse_input_loan_tenure(value):
    """Parse legacy `loan_tenure` values strictly without guessing ambiguous units."""
    if value in (None, "") or isinstance(value, bool):
        raise ValueError("Missing fields: loan_tenure")

    if isinstance(value, (int, float)):
        months = _parse_exact_int(value, "loan_tenure")
        if 1 <= months < 12:
            raise ValueError(
                "Ambiguous loan_tenure value; use loan_tenure_months (12-360), loan_tenure_years (1-30), or include 'years'/'months'."
            )
        if not 12 <= months <= 360:
            raise ValueError("Loan tenure must be between 12 and 360 months.")
        return months

    text = str(value).strip().lower()
    if not text:
        raise ValueError("Missing fields: loan_tenure")

    parts = text.split()
    if len(parts) == 2 and parts[1] in {"year", "years"}:
        years = _parse_exact_int(parts[0], "loan_tenure")
        if not 1 <= years <= 30:
            raise ValueError("Loan tenure must be between 1 and 30 years.")
        return years * 12
    if len(parts) == 2 and parts[1] in {"month", "months"}:
        months = _parse_exact_int(parts[0], "loan_tenure")
        if not 12 <= months <= 360:
            raise ValueError("Loan tenure must be between 12 and 360 months.")
        return months

    months = _parse_exact_int(text, "loan_tenure")
    if 1 <= months < 12:
        raise ValueError(
            "Ambiguous loan_tenure value; use loan_tenure_months (12-360), loan_tenure_years (1-30), or include 'years'/'months'."
        )
    if not 12 <= months <= 360:
        raise ValueError("Loan tenure must be between 12 and 360 months.")
    return months


def resolve_loan_tenure_months(data):
    """Resolve tenure from `loan_tenure_months` (preferred), `loan_tenure_years`, or `loan_tenure`."""
    candidates = []
    if data.get("loan_tenure_months") not in (None, ""):
        months = _parse_exact_int(data["loan_tenure_months"], "loan_tenure_months")
        if not 12 <= months <= 360:
            raise ValueError("loan_tenure_months must be between 12 and 360.")
        candidates.append(months)
    if data.get("loan_tenure_years") not in (None, ""):
        years = _parse_exact_int(data["loan_tenure_years"], "loan_tenure_years")
        if not 1 <= years <= 30:
            raise ValueError("loan_tenure_years must be between 1 and 30.")
        candidates.append(years * 12)
    if data.get("loan_tenure") not in (None, ""):
        candidates.append(parse_input_loan_tenure(data["loan_tenure"]))

    if not candidates:
        raise ValueError("Missing fields: loan_tenure_months")
    if len(set(candidates)) > 1:
        raise ValueError("Conflicting loan tenure fields provided.")
    return candidates[0]


def risk_category(score):
    if score < 35:
        return "Low Risk"
    if score < 68:
        return "Medium Risk"
    return "High Risk"


def underwriting_decision_tier(features):
    dti_ratio = float(features["dti_ratio"])
    if dti_ratio <= 0.4:
        return "Approved"
    if dti_ratio <= 0.6:
        return "Risky"
    return "Rejected"


FACTOR_COPY = {
    "credit_score": {
        "negative": (
            "Credit score is below the preferred lending range",
            "Improve repayment discipline and keep credit card utilization low to move closer to 700+.",
        ),
        "positive": (
            "Credit score supports stronger pricing and approval odds",
            "Keep current repayment behavior steady to preserve this advantage.",
        ),
    },
    "dti_ratio": {
        "negative": (
            "Debt-to-income ratio is stretching affordability",
            "Reduce existing obligations or choose a smaller EMI before reapplying.",
        ),
        "positive": (
            "Debt-to-income ratio is within a healthier underwriting band",
            "Maintaining low recurring debt will keep affordability strong.",
        ),
    },
    "emi_to_income_ratio": {
        "negative": (
            "Projected EMI takes too much of monthly income",
            "A longer tenure or lower loan amount can improve monthly affordability.",
        ),
        "positive": (
            "Projected EMI is manageable for the declared income",
            "This affordability signal supports faster credit review.",
        ),
    },
    "credit_utilization": {
        "negative": (
            "Current credit utilization is elevated",
            "Pay down revolving balances and reduce leverage before the next application.",
        ),
        "positive": (
            "Credit utilization looks controlled",
            "Continue keeping total borrowing well below income capacity.",
        ),
    },
    "income_stability_factor": {
        "negative": (
            "Income profile appears less stable for this loan request",
            "Add verified income continuity or a co-applicant to strengthen stability.",
        ),
        "positive": (
            "Income stability supports repayment confidence",
            "Stable documented income remains one of the strongest approval signals.",
        ),
    },
    "loan_type_risk_weight": {
        "negative": (
            "The selected loan type is assessed with a higher risk weight",
            "Secured borrowing usually receives better pricing and approval treatment than unsecured loans.",
        ),
        "positive": (
            "The selected loan type sits in a lower risk bucket",
            "Secured or policy-favored products often benefit from more generous affordability treatment.",
        ),
    },
    "previous_loan_impact": {
        "negative": (
            "Previous loan exposure is heavy relative to income",
            "Reduce older balances or show strong repayment closure before taking fresh credit.",
        ),
        "positive": (
            "Previous borrowing history is helping rather than hurting this case",
            "Keeping prior loans well-managed builds trust in future repayment behavior.",
        ),
    },
    "loan_to_income_ratio": {
        "negative": (
            "Requested loan amount is high relative to income",
            "Reduce the ticket size or stretch tenure carefully to improve fit.",
        ),
        "positive": (
            "Requested loan amount is proportionate to income",
            "This improves the overall affordability profile for approval review.",
        ),
    },
    "interest_rate": {
        "negative": (
            "The priced interest rate is higher because the profile carries more risk",
            "Improving credit quality and lowering leverage can unlock better pricing.",
        ),
        "positive": (
            "The quoted rate reflects a relatively healthier risk profile",
            "Stronger credit and lower leverage are helping the pricing outcome.",
        ),
    },
}

GENERAL_CHAT_KNOWLEDGE = {
    "emi": "EMI means Equated Monthly Instalment. It is the fixed monthly amount you pay toward your loan principal and interest. Lower EMI usually comes from a smaller loan amount, lower rate, or longer tenure.",
    "dti": "DTI means debt-to-income ratio. It compares your total monthly debt obligations with your monthly income. Lower DTI is healthier because it shows you have enough repayment capacity after current obligations.",
    "credit score": "A credit score summarizes repayment behavior and borrowing discipline. Higher scores usually improve approval odds, lower interest rates, and access to larger loan amounts.",
    "interest rate": "Interest rate is the cost of borrowing. It depends on loan type, credit score, debt burden, repayment profile, and sometimes employment stability or collateral quality.",
    "home loan": "Home loans usually carry lower rates than unsecured loans because the property acts as collateral. Lenders focus on credit score, income stability, down payment strength, and repayment capacity.",
    "personal loan": "Personal loans are unsecured, so lenders usually apply stricter risk checks and higher interest rates than secured products like home or vehicle loans.",
    "education loan": "Education loan approval usually considers co-applicant strength, institution quality, expected earning potential, credit behavior, and repayment support.",
    "vehicle loan": "Vehicle loans are secured by the vehicle, so rates are often lower than personal loans. Approval still depends on income, credit profile, and total monthly debt load.",
    "secured": "A secured loan is backed by collateral such as a house, vehicle, or deposit. Because lender risk is lower, secured loans often get better pricing and easier approval than unsecured loans.",
    "unsecured": "An unsecured loan has no collateral. Because lender risk is higher, approval standards and rates are usually stricter than for secured loans.",
    "banking": "In retail banking, loan decisions typically balance credit score, affordability, income stability, existing obligations, product risk, tenure, and policy cutoffs like DTI or EMI-to-income limits.",
}

CHAT_QUICK_GUIDE = (
    "Ask me about EMI, DTI, credit score, interest rates, home loans, personal loans, "
    "education loans, vehicle loans, secured vs unsecured loans, approval chances, or ways to improve eligibility."
)


def _finite_float(value, field_name):
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid numeric value for {field_name}.") from exc
    if not math.isfinite(num):
        raise ValueError(f"Invalid numeric value for {field_name}.")
    return num


def _finite_int(value, field_name):
    num = _finite_float(value, field_name)
    return int(num)


def validate_prediction_input(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid request payload.")
    required = ["age", "credit_score", "employment_status", "loan_amount", "loan_type", "previous_loan"]
    missing = [field for field in required if data.get(field) in (None, "")]
    if missing:
        raise ValueError(f"Missing fields: {', '.join(missing)}")

    loan_tenure = normalize_loan_tenure_months(resolve_loan_tenure_months(data))
    age = _finite_int(data["age"], "age")
    credit_score = _finite_int(data["credit_score"], "credit_score")
    loan_amount = _finite_float(data["loan_amount"], "loan_amount")
    existing_loans = _finite_float(data.get("existing_loans") if data.get("existing_loans") not in (None, "") else 0, "existing_loans")
    previous_loan = normalize_previous_loan(data.get("previous_loan"))
    previous_loan_amount = _finite_float(data.get("previous_loan_amount") if data.get("previous_loan_amount") not in (None, "") else 0, "previous_loan_amount")
    employment_status = normalize_employment_status(data.get("employment_status"))
    loan_type = normalize_loan_type(data.get("loan_type"))
    employment_profile = validate_employment_profile(data, employment_status)
    reported_income = _finite_float(data.get("income") if data.get("income") not in (None, "") else 0, "income")
    rental_income = float(employment_profile.get("rental_income") or 0.0)
    income_was_derived = False

    if employment_status == "student" and employment_profile.get("student_earning") == "No":
        income = float(employment_profile.get("parent_guardian_income") or 0)
        income_was_derived = True
    elif employment_status == "unemployed" and data.get("income") in (None, "") and rental_income > 0:
        income = 0.0
    else:
        if data.get("income") in (None, ""):
            raise ValueError("Missing fields: income")
        income = reported_income

    validate_age(age)
    eligible_income = calculate_eligible_monthly_income(income, rental_income)
    if eligible_income <= 0 or loan_amount <= 0:
        raise ValueError("Income and loan amount must be greater than zero.")
    if not 300 <= credit_score <= 900:
        raise ValueError("Credit score must be between 300 and 900.")
    if existing_loans < 0 or previous_loan_amount < 0:
        raise ValueError("Debt values cannot be negative.")
    if eligible_income > 1000000:
        raise ValueError("Monthly income entered is unrealistically high for instant approval.")
    if loan_amount > 100000000:
        raise ValueError("Loan amount entered is unrealistically high.")
    if previous_loan == "Yes" and previous_loan_amount <= 0:
        raise ValueError("Please enter your previous loan amount.")

    return {
        "age": age,
        "income": income,
        "rental_income": rental_income,
        "eligible_income": eligible_income,
        "reported_income": reported_income,
        "income_was_derived": income_was_derived,
        "credit_score": credit_score,
        "employment_status": employment_status,
        "employment_profile": employment_profile,
        "loan_amount": loan_amount,
        "existing_loans": existing_loans,
        "loan_type": loan_type,
        "previous_loan": previous_loan,
        "previous_loan_amount": previous_loan_amount,
        "loan_tenure": loan_tenure,
        "loan_tenure_months": loan_tenure,
    }


def pre_model_policy_validation(features, employment_profile=None):
    reasons = []
    suggestions = []
    effective_income = max(float(features["income"]), 1.0)
    monthly_emi = float(features["monthly_emi"])
    existing_loans = float(features["existing_loans"])
    loan_amount = float(features["loan_amount"])
    loan_tenure = int(features["loan_tenure"])

    if existing_loans > effective_income:
        reasons.append("Existing EMI obligations are higher than monthly income")
        suggestions.append("Reduce current EMI burden before applying for additional credit.")
    if monthly_emi > effective_income * 0.5:
        reasons.append("EMI to income ratio is above 50%")
        suggestions.append("Choose a longer tenure or lower loan amount to bring EMI below 50% of income.")
    if loan_amount >= 1500000 and loan_tenure <= 24:
        reasons.append("Loan tenure is too short for the requested large loan amount")
        suggestions.append("Use a longer tenure for large-ticket borrowing so affordability stays realistic.")
    if loan_amount >= 800000 and loan_tenure <= 12:
        reasons.append("One-year tenure is too short for this loan size")
        suggestions.append("Select a more realistic repayment term for this borrowing amount.")

    return list(dict.fromkeys(reasons)), list(dict.fromkeys(suggestions))


def risky_case_guidance(features):
    reasons = []
    suggestions = []

    if features["dti_ratio"] > 0.4:
        reasons.append("Debt-to-income ratio is above the preferred approval band")
        suggestions.append("Reduce existing EMIs or lower the requested amount to bring DTI below 40%.")
    if features["emi_to_income_ratio"] > 0.55:
        reasons.append("Projected EMI exceeds the bank policy limit")
        suggestions.append("Lower the loan amount or extend the tenure so EMI falls below 55% of income.")
    if features["emi_to_income_ratio"] > 0.4:
        reasons.append("Projected EMI is above the bank's comfortable income share")
        suggestions.append("Increase tenure moderately or reduce the loan amount so EMI stays below 40% of income.")
    if features["credit_score"] < 650:
        reasons.append("Credit score is below the bank's clean approval threshold")
        suggestions.append("Improve credit behavior and repayment history to move the score above 650.")
    if features["emi_to_income_ratio"] > 0.35:
        reasons.append("Projected EMI is high relative to monthly income")
        suggestions.append("Choose a slightly longer tenure or smaller loan amount to improve affordability.")
    if features["credit_utilization"] > 0.35:
        reasons.append("Existing credit utilization leaves limited repayment buffer")
        suggestions.append("Pay down current balances before final underwriting review.")

    if not reasons:
        reasons.append("Application falls into a conditional approval band and needs additional review")
    if not suggestions:
        suggestions.append("Strengthen affordability or add supporting income documents before final approval.")

    return list(dict.fromkeys(reasons))[:4], list(dict.fromkeys(suggestions))[:4]


def conceptual_risk_signals(features):
    return {
        "credit_score": max(0.0, min(1.0, (700 - features["credit_score"]) / 300)),
        "dti_ratio": max(0.0, min(1.0, features["dti_ratio"] / 0.75)),
        "emi_to_income_ratio": max(0.0, min(1.0, features["emi_to_income_ratio"] / 0.55)),
        "credit_utilization": max(0.0, min(1.0, features["credit_utilization"] / 0.9)),
        "income_stability_factor": max(0.0, min(1.0, (0.9 - features["income_stability_factor"]) / 0.7)),
        "loan_type_risk_weight": max(0.0, min(1.0, (features["loan_type_risk_weight"] - 0.85) / 0.4)),
        "previous_loan_impact": max(0.0, min(1.0, (0.35 - features["previous_loan_impact"]) / 0.75)),
        "loan_to_income_ratio": max(0.0, min(1.0, (features["loan_to_income_ratio"] / 12.0) / 6.0)),
        "interest_rate": max(0.0, min(1.0, (features["interest_rate"] - 8.0) / 8.0)),
    }


def feature_factor_summary(features):
    signals = conceptual_risk_signals(features)
    importance = MODEL_BUNDLE.get("feature_importance") or {}
    ranked = []
    for key, signal in signals.items():
        weight = float(importance.get(key, 0.04))
        severity = signal * max(weight, 0.04)
        direction = "negative" if signal >= 0.52 else "positive"
        title, suggestion = FACTOR_COPY[key][direction]
        ranked.append(
            {
                "feature": key,
                "signal": round(signal, 3),
                "weight": round(weight, 4),
                "impact": round(severity if direction == "negative" else -severity, 4),
                "direction": direction,
                "title": title,
                "suggestion": suggestion,
            }
        )
    ranked.sort(key=lambda item: abs(item["impact"]), reverse=True)
    return ranked


def model_insights_payload():
    metrics = MODEL_BUNDLE.get("model_insights") or MODEL_BUNDLE.get("metrics") or {}
    confusion = MODEL_BUNDLE.get("confusion_matrix")
    threshold_metrics = MODEL_BUNDLE.get("threshold_metrics") or metrics.get("threshold_metrics") or []
    validation_metrics = MODEL_BUNDLE.get("validation_metrics") or {}
    static_image = BASE_DIR / "static" / "confusion_matrix.png"
    image_url = ""
    if static_image.exists():
        cache_bust = int(static_image.stat().st_mtime)
        image_url = f"{url_for('serve_static_file', filename='confusion_matrix.png')}?v={cache_bust}"
    elif metrics.get("image_url"):
        image_url = metrics["image_url"]
    return {
        "accuracy": metrics.get("accuracy"),
        "precision": metrics.get("precision"),
        "recall": metrics.get("recall"),
        "f1_score": metrics.get("f1_score"),
        "roc_auc": metrics.get("roc_auc"),
        "decision_threshold": MODEL_BUNDLE.get("decision_threshold", DECISION_THRESHOLD),
        "validation_metrics": validation_metrics,
        "threshold_metrics": threshold_metrics,
        "confusion_matrix": confusion if isinstance(confusion, list) else [],
        "image_url": image_url,
        "available": bool(metrics) or bool(confusion),
    }


@app.get("/static/<path:filename>")
def serve_static_file(filename):
    return send_from_directory(BASE_DIR / "static", filename)


def normalize_chat_message(message):
    return " ".join(str(message or "").strip().lower().split())


def general_loan_chat_response(message):
    if not message:
        return f"Ask me any loan or banking question. {CHAT_QUICK_GUIDE}"

    if any(term in message for term in ("hello", "hi", "hey", "good morning", "good evening")):
        return f"Hi, I am your SmartLoan assistant. I can answer loan and banking questions and also explain your latest application. {CHAT_QUICK_GUIDE}"

    if any(term in message for term in ("emi", "monthly installment", "monthly instalment")):
        return GENERAL_CHAT_KNOWLEDGE["emi"]
    if any(term in message for term in ("dti", "debt to income", "debt-to-income")):
        return GENERAL_CHAT_KNOWLEDGE["dti"]
    if any(term in message for term in ("credit score", "cibil", "score improve", "improve score")):
        return GENERAL_CHAT_KNOWLEDGE["credit score"] + " To improve it, pay dues on time, avoid overusing credit lines, and keep borrowing stable."
    if any(term in message for term in ("interest rate", "rate of interest", "loan rate")):
        return GENERAL_CHAT_KNOWLEDGE["interest rate"]
    if "home loan" in message or "mortgage" in message:
        return GENERAL_CHAT_KNOWLEDGE["home loan"]
    if "personal loan" in message:
        return GENERAL_CHAT_KNOWLEDGE["personal loan"]
    if "education loan" in message or "student loan" in message:
        return GENERAL_CHAT_KNOWLEDGE["education loan"]
    if "vehicle loan" in message or "car loan" in message or "auto loan" in message:
        return GENERAL_CHAT_KNOWLEDGE["vehicle loan"]
    if "secured" in message and "unsecured" in message:
        return f"{GENERAL_CHAT_KNOWLEDGE['secured']} {GENERAL_CHAT_KNOWLEDGE['unsecured']}"
    if "secured" in message:
        return GENERAL_CHAT_KNOWLEDGE["secured"]
    if "unsecured" in message:
        return GENERAL_CHAT_KNOWLEDGE["unsecured"]
    if any(term in message for term in ("loan eligibility", "eligible", "eligibility", "can i get a loan", "approval chance")):
        return (
            "Loan eligibility usually depends on income, credit score, current EMIs, loan amount, tenure, employment stability, "
            "and loan type. Strong eligibility usually means lower DTI, manageable EMI, stable income, and healthier credit history."
        )
    if any(term in message for term in ("bank", "banking", "loan process", "underwriting")):
        return GENERAL_CHAT_KNOWLEDGE["banking"]
    if any(term in message for term in ("documents", "paperwork", "what documents")):
        return (
            "Common loan documents include identity proof, address proof, income proof, bank statements, employment or business proof, "
            "and product-specific documents like property or vehicle papers."
        )
    if any(term in message for term in ("tenure", "loan duration", "repayment period")):
        return (
            "Longer tenure usually reduces EMI but increases total interest paid. Shorter tenure raises EMI but reduces overall interest cost."
        )
    if any(term in message for term in ("down payment", "margin money")):
        return (
            "A stronger down payment reduces the financed amount, improves affordability, and can strengthen approval odds for secured loans."
        )
    if any(term in message for term in ("how to improve", "improve approval", "improve eligibility")):
        return (
            "To improve approval chances, reduce existing EMIs, request a smaller amount, increase tenure carefully, improve your credit score, "
            "and maintain stable documented income."
        )

    return f"I can help with loan and banking topics, but I did not fully understand that one. {CHAT_QUICK_GUIDE}"


def ensure_model_ready():
    if MODEL_LOAD_ERROR:
        raise RuntimeError(f"Model unavailable: {MODEL_LOAD_ERROR}")
    if MODEL is None:
        raise RuntimeError("Model unavailable: trained model is not loaded.")
    if SCALER is None:
        raise RuntimeError("Model unavailable: scaler is not loaded.")
    if not MODEL_FEATURES or not NUMERIC_FEATURES:
        raise RuntimeError("Model unavailable: feature metadata is missing.")
    if APPROVED_CLASS is None or not CLASS_LABELS:
        raise RuntimeError("Model unavailable: class metadata is missing.")


def approval_by_threshold(probability, features):
    if float(features["dti_ratio"]) > 0.55:
        return False
    return float(probability) > DECISION_THRESHOLD


def get_preprocess_step():
    preprocess = getattr(MODEL, "named_steps", {}).get("preprocess")
    if preprocess is None:
        raise RuntimeError("Model pipeline is missing the 'preprocess' step.")
    return preprocess


def get_classifier_step():
    named_steps = getattr(MODEL, "named_steps", {})
    classifier = named_steps.get("classifier") or named_steps.get("clf")
    if classifier is None:
        raise RuntimeError("Model pipeline is missing the classifier step.")
    return classifier


def explain_decision(features, approval_probability, status):
    factor_summary = feature_factor_summary(features)
    reasons = []
    suggestions = []
    primary_reason = ""
    primary_suggestion = ""

    if status == "Approved":
        primary_reason = "Debt-to-income ratio is within safe limits"
        primary_suggestion = "Current total debt obligations are within a healthy affordability range."
    elif status in {"Manual Approval", "Manual Review"}:
        primary_reason = "Application is in a borderline or review band and requires manual approval"
        primary_suggestion = "Upload stronger income, business, or support documents for underwriter review."
    else:
        primary_reason = "Debt-to-income ratio exceeds the bank policy limit"
        primary_suggestion = "Lower total monthly debt obligations before reapplying."

    reasons.append(primary_reason)
    suggestions.append(primary_suggestion)

    for factor in factor_summary:
        if factor["feature"] == "previous_loan_impact":
            continue
        if factor["direction"] == "negative" and len(reasons) < 4 and status != "Approved":
            reasons.append(factor["title"])
            suggestions.append(factor["suggestion"])

    if status == "Approved":
        positives = [item["title"] for item in factor_summary if item["direction"] == "positive"][:3]
        if positives:
            reasons.extend([title for title in positives if title != primary_reason])
        if not suggestions:
            suggestions.append("Profile looks healthy. Keep leverage and repayment behavior stable to preserve pricing.")
    elif not reasons:
        reasons.append("Portfolio review is balanced, but the case still needs stronger affordability signals.")
        suggestions.append("Improve either leverage, credit quality, or requested amount to build a clearer approval margin.")

    unique_reasons = list(dict.fromkeys(reasons))[:4]
    unique_suggestions = list(dict.fromkeys(suggestions))[:4]
    top_factors = factor_summary[:5]
    return unique_reasons, unique_suggestions, top_factors


def model_confidence(row, approval_probability):
    preprocess = get_preprocess_step()
    classifier = get_classifier_step()
    preprocessed = preprocess.transform(row)
    margin = abs(approval_probability - 0.5) * 2

    if hasattr(classifier, "estimators_"):
        estimator_probabilities = [estimator.predict_proba(preprocessed)[0][APPROVED_CLASS_INDEX] for estimator in classifier.estimators_]
        spread = pd.Series(estimator_probabilities).std() if estimator_probabilities else 0
        agreement = max(0.0, min(1.0, 1 - (float(spread) / 0.5)))
        confidence = (margin * 0.58) + (agreement * 0.42)
    else:
        confidence = 0.62 + (margin * 0.38)

    return round(confidence * 100, 1)


def build_prediction_row(features):
    missing = [column for column in MODEL_FEATURES if column not in features]
    if missing:
        raise ValueError(f"Prediction features missing from engineered payload: {', '.join(missing)}")
    ordered_payload = {column: features[column] for column in MODEL_FEATURES}
    row = pd.DataFrame([ordered_payload], columns=MODEL_FEATURES)
    return ordered_payload, row


def log_prediction_inputs(ordered_payload, row):
    app.logger.info(
        "Prediction scored: feature_count=%d loan_type=%s tenure_months=%s",
        len(MODEL_FEATURES),
        ordered_payload.get("loan_type"),
        ordered_payload.get("employment_status"),
    )


def affordability_probability(features):
    years = tenure_years(features["loan_tenure"])
    short_tenure_penalty = max(0.0, (5.0 - years) / 4.0)
    optimal_tenure_bonus = max(0.0, 1.0 - abs(years - 13.0) / 7.5)
    long_tenure_penalty = max(0.0, (years - 25.0) / 8.0)
    score = (
        2.45
        + ((features["credit_score"] - 700) / 115)
        + ((features["income_stability_factor"] - 0.7) * 1.1)
        + (features["previous_loan_impact"] * 0.45)
        - (features["emi_to_income_ratio"] * 4.6)
        - (features["dti_ratio"] * 4.1)
        - (features["credit_utilization"] * 1.15)
        - (max(0.0, (features["loan_to_income_ratio"] / 12.0) - 3.5) * 0.32)
        - ((features["loan_type_risk_weight"] - 1.0) * 0.9)
        - (short_tenure_penalty * 0.42)
        + (optimal_tenure_bonus * 0.18)
        - (long_tenure_penalty * 0.22)
    )
    probability = 1 / (1 + np.exp(-score))
    return max(0.01, min(0.99, float(probability)))


def stabilized_probability(features, model_probability):
    affordability = affordability_probability(features)
    gap = abs(model_probability - affordability)
    affordability_weight = 0.65 if gap <= 0.12 else 0.82
    blended = (model_probability * (1 - affordability_weight)) + (affordability * affordability_weight)
    return round(float(blended), 6), round(affordability, 6)


def _build_triggered_rules(rules: dict) -> list[dict]:
    """Build a structured list of triggered underwriting rules for display."""
    triggered = []
    severity_order = {"reject": 0, "review": 1, "warning": 2, "positive": 3}

    for reason in rules.get("negative_reasons", []):
        triggered.append({"rule": reason, "severity": "reject", "label": "Hard Reject Rule"})
    for reason in rules.get("review_reasons", []):
        triggered.append({"rule": reason, "severity": "review", "label": "Manual Review"})
    for reason in rules.get("inconsistencies", []):
        if not any(t["rule"] == reason for t in triggered):
            triggered.append({"rule": reason, "severity": "review", "label": "Consistency Flag"})
    for reason in rules.get("risk_factors", []):
        triggered.append({"rule": reason, "severity": "warning", "label": "Risk Factor"})
    for reason in rules.get("positive_reasons", []):
        triggered.append({"rule": reason, "severity": "positive", "label": "Positive Signal"})

    triggered.sort(key=lambda x: severity_order.get(x["severity"], 9))
    return triggered[:10]


def _build_recommendations(rules: dict, features: dict) -> list[dict]:
    """Generate prioritised, actionable recommendations from underwriting output."""
    recs = []
    ratios = rules.get("financial_ratios", {})
    income = float(features.get("income") or 1)
    loan_amount = float(features.get("loan_amount") or 0)
    emi = float(features.get("monthly_emi") or 0)
    credit = int(features.get("credit_score") or 0)
    existing = float(features.get("existing_loans") or 0)
    dti = ratios.get("debt_to_income", 0)
    emi_ratio = ratios.get("emi_ratio", 0)
    affordability = ratios.get("affordability_score", 100)

    if emi_ratio > 0.4:
        reduced = round(income * 0.35 / (emi / max(loan_amount, 1)), -3) if emi > 0 else loan_amount
        recs.append({
            "title": "Reduce Loan Amount",
            "description": f"Your EMI is {emi_ratio*100:.0f}% of income. Reducing the loan to ≈₹{int(reduced):,} would bring EMI below 35%.",
            "impact": "High",
            "icon": "arrow-down",
        })

    if credit < 700:
        recs.append({
            "title": "Improve Credit Score",
            "description": f"Your score ({credit}) is below the preferred 700+. Paying dues on time for 3–6 months can improve approval chances significantly.",
            "impact": "High",
            "icon": "trending-up",
        })

    if dti > 0.45:
        recs.append({
            "title": "Reduce Existing Loans",
            "description": f"Current debt obligations consume {dti*100:.0f}% of income. Clearing ₹{int(existing*0.3):,} of existing EMIs would improve your debt profile.",
            "impact": "High",
            "icon": "minus-circle",
        })

    if emi_ratio > 0.30:
        recs.append({
            "title": "Increase Loan Tenure",
            "description": "Extending your loan tenure reduces monthly EMI and improves the EMI-to-income ratio, making repayment more comfortable.",
            "impact": "Medium",
            "icon": "calendar",
        })

    if affordability < 50:
        recs.append({
            "title": "Add a Co-Applicant",
            "description": "Adding a co-applicant with stable income significantly improves your debt-to-income ratio and overall affordability score.",
            "impact": "High",
            "icon": "user-plus",
        })

    if ratios.get("savings_ratio", 1) < 0.10:
        recs.append({
            "title": "Build Savings",
            "description": "Maintaining savings of at least 10–20% of the loan amount demonstrates financial discipline and reduces perceived risk.",
            "impact": "Medium",
            "icon": "piggy-bank",
        })

    if not recs:
        recs.append({
            "title": "Maintain Your Profile",
            "description": "Your financial profile is strong. Continue maintaining your credit score and keeping debt obligations low.",
            "impact": "Low",
            "icon": "shield-check",
        })

    return recs[:5]


def prediction_payload(data):

    ensure_model_ready()
    validated = validate_prediction_input(data)
    features = engineer_features(validated)
    features["age"] = validated["age"]
    validation_reasons, validation_suggestions = pre_model_policy_validation(
        features,
        validated.get("employment_profile"),
    )

    if validation_reasons:
        fraud_messages = fraud_flags(features)
        reasons = validation_reasons + fraud_messages[:1]
        suggestions = validation_suggestions or ["Correct the affordability issues before retrying this application."]
        return {
            "status": "Rejected",
            "approval_probability": 0.0,
            "risk_score": 99.0,
            "confidence_score": 100.0,
            "risk_category": "High Risk",
            "reasons": list(dict.fromkeys(reasons))[:4],
            "suggestions": list(dict.fromkeys(suggestions))[:4],
            "top_factors": [],
            "fraud_flags": fraud_messages,
            "fraud_flag": bool(fraud_messages),
            "warning_message": fraud_messages[0] if fraud_messages else "Application failed affordability validation before model scoring.",
            "inputs": features,
            "underwriting": {
                "penalty_points": 0,
                "review_reasons": [],
                "warnings": [],
                "inconsistencies": [],
                "manual_review": False,
                "financial_ratios": {},
                "field_feedback": {},
            },
            "calculated_emi": features["monthly_emi"],
            "interest_rate": features["interest_rate"],
            "metrics": {
                "dti_ratio": round(features["dti_ratio"] * 100, 1),
                "emi_to_income_ratio": round(features["emi_to_income_ratio"] * 100, 1),
                "credit_utilization": round(features["credit_utilization"] * 100, 1),
                "income_stability_factor": round(features["income_stability_factor"] * 100, 1),
                "loan_to_income_ratio": round(features["loan_to_income_ratio"], 2),
                "annual_income": round(features["income"] * 12.0, 2),
                "loan_to_annual_income": round(features["loan_amount"] / max(features["income"] * 12.0, 1.0), 2),
            },
            "model_metrics": MODEL_BUNDLE.get("metrics", {}),
        }

    ordered_payload, row = build_prediction_row(features)
    log_prediction_inputs(ordered_payload, row)
    model_probability = float(MODEL.predict_proba(row)[0][APPROVED_CLASS_INDEX])
    probability, affordability_prob = stabilized_probability(features, model_probability)
    rules = evaluate_underwriting({
        **validated,
        "features": features,
        "ml_probability": probability,
    })
    probability = float(rules["adjusted_probability"])
    status = rules["final_status"]
    confidence_score = model_confidence(row, model_probability)
    risk_score = rules["risk_score"]
    reasons, suggestions, top_factors = explain_decision(features, probability, status)
    if status == "Approved":
        reasons = rules["positive_reasons"] + reasons
    else:
        reasons = rules["negative_reasons"] + rules["review_reasons"] + rules["risk_factors"] + reasons
    suggestions = rules["suggestions"] + suggestions
    fraud_messages = fraud_flags(features)
    app.logger.info(
        "Prediction probabilities: model=%s affordability=%s stabilized=%s final_status=%s",
        round(model_probability, 6),
        affordability_prob,
        probability,
        status,
    )

    if status in {"Manual Approval", "Manual Review", "Rejected"}:
        risky_reasons, risky_suggestions = risky_case_guidance(features)
        reasons = risky_reasons + reasons
        suggestions = risky_suggestions + suggestions

    return {
        "status": status,
        "approval_probability": round(probability * 100, 1),
        "risk_score": risk_score,
        "confidence_score": confidence_score,
        "risk_category": rules["risk_category"],
        "reasons": list(dict.fromkeys(reasons))[:4],
        "suggestions": list(dict.fromkeys(suggestions))[:4],
        "top_factors": top_factors,
        "fraud_flags": fraud_messages,
        "fraud_flag": bool(fraud_messages),
        "warning_message": (rules["warnings"] or fraud_messages or [""])[0],
        "underwriting": {
            "penalty_points": rules["rule_points"],
            "financial_points": rules.get("financial_points", 0),
            "consistency_points": rules["consistency_points"],
            "stability_points": rules.get("stability_points", 0),
            "review_reasons": rules["review_reasons"],
            "warnings": rules["warnings"],
            "inconsistencies": rules["inconsistencies"],
            "manual_review": rules["manual_review"],
            "financial_ratios": rules["financial_ratios"],
            "field_feedback": rules["field_feedback"],
            "positive_reasons": rules["positive_reasons"],
            "risk_factors": rules["risk_factors"],
            "triggered_rules": _build_triggered_rules(rules),
            "recommendations": _build_recommendations(rules, features),
        },
        "inputs": features,
        "calculated_emi": features["monthly_emi"],
        "interest_rate": features["interest_rate"],
        "metrics": {
            "dti_ratio": round(features["dti_ratio"] * 100, 1),
            "emi_to_income_ratio": round(features["emi_to_income_ratio"] * 100, 1),
            "credit_utilization": round(features["credit_utilization"] * 100, 1),
            "income_stability_factor": round(features["income_stability_factor"] * 100, 1),
            "loan_to_income_ratio": round(features["loan_to_income_ratio"], 2),
            "annual_income": rules["financial_ratios"].get("annual_income", round(features["income"] * 12.0, 2)),
            "loan_to_annual_income": rules["financial_ratios"].get("loan_to_annual_income", round(features["loan_amount"] / max(features["income"] * 12.0, 1.0), 2)),
        },
        "model_metrics": {
            **MODEL_BUNDLE.get("metrics", {}),
            "decision_threshold": DECISION_THRESHOLD,
        },
    }


def fraud_flags(features):
    flags = []
    income = float(features["income"])
    loan_amount = float(features["loan_amount"])
    credit_score = int(features["credit_score"])
    existing_loans = float(features["existing_loans"])
    monthly_emi = float(features["monthly_emi"])
    previous_loan = str(features.get("previous_loan", "No"))
    previous_loan_amount = float(features.get("previous_loan_amount", 0))

    if income > 500000:
        flags.append("Unrealistic income entered for instant verification")
    if loan_amount > income * 12 * 6:
        flags.append("Loan amount exceeds 6x annual income and needs verification")
    if existing_loans > income:
        flags.append("Existing EMI obligations already exceed monthly income")
    if existing_loans > income * 8:
        flags.append("Existing loan exposure is unusually high")
    if credit_score < 350 and income > 200000:
        flags.append("High income with extremely low score needs manual review")
    if monthly_emi > income * 0.8:
        flags.append("Projected EMI is extremely high compared with monthly income")
    if monthly_emi > income:
        flags.append("Projected EMI is higher than declared monthly income")
    if loan_amount >= 1500000 and features["loan_tenure"] <= 12:
        flags.append("Large loan with ultra-short tenure looks unrealistic")
    if previous_loan == "Yes" and previous_loan_amount > income * 5:
        flags.append("Previous loan amount is very high compared to income")
    return flags


@app.post("/api/register")
@app.post("/register")
def register():
    limited = check_rate_limit("register_ip", client_ip(), limit=15, window_seconds=900)
    if limited:
        return limited

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid request payload."}), 400

    if "role" in payload and payload.get("role") not in (None, "", "user"):
        return jsonify({"error": "Public registration cannot assign roles."}), 403

    full_name = str(payload.get("full_name") or payload.get("name") or "").strip()
    email = normalize_email(payload.get("email"))
    password = str(payload.get("password") or "")
    confirm_password = payload.get("confirm_password")

    if not full_name or len(full_name) < 2 or len(full_name) > 100:
        return jsonify({"error": "Enter your full name (2–100 characters)."}), 400
    if not valid_email(email):
        return jsonify({"error": "Enter a valid email address."}), 400
    if confirm_password is None or str(confirm_password) == "":
        return jsonify({"error": "Please confirm your password."}), 400
    if password != str(confirm_password):
        return jsonify({"error": "Passwords do not match."}), 400
    strength_error = validate_password_strength(password)
    if strength_error:
        return jsonify({"error": strength_error}), 400

    password_hash = hash_password(password)
    try:
        with db() as conn:
            existing = conn.execute("SELECT id FROM users WHERE lower(email)=lower(%s)", (email,)).fetchone()
            if existing:
                return jsonify({"error": "An account already exists for this email."}), 409
            user = conn.execute(
                """
                INSERT INTO users(email, password_hash, name, full_name, role)
                VALUES(%s, %s, %s, %s, 'user')
                RETURNING *
                """,
                (email, password_hash, full_name, full_name),
            ).fetchone()
    except pg_errors.UniqueViolation:
        return jsonify({"error": "An account already exists for this email."}), 409

    return (
        jsonify(
            {
                "message": "Account created successfully. Please sign in.",
                "user": user_to_dict(user),
            }
        ),
        201,
    )


@app.post("/api/login")
@app.post("/login")
def login():
    limited_ip = check_rate_limit("login_ip", client_ip(), limit=20, window_seconds=900)
    if limited_ip:
        return limited_ip

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid request payload."}), 400

    email = normalize_email(payload.get("email"))
    password = str(payload.get("password") or "")
    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    limited_email = check_rate_limit("login_email", email, limit=10, window_seconds=900)
    if limited_email:
        return limited_email

    with db() as conn:
        user = conn.execute("SELECT * FROM users WHERE lower(email)=lower(%s)", (email,)).fetchone()

    if not user or not user["password_hash"] or not verify_password(user["password_hash"], password):
        return jsonify({"error": "Invalid email or password."}), 401

    csrf_token = create_authenticated_session(user)
    user_payload = user_to_dict(user)
    return jsonify(
        {
            "user": user_payload,
            "csrf_token": csrf_token,
            "redirect_to": "/admin" if user_payload["role"] == "admin" else "/dashboard",
        }
    )


@app.post("/api/send_otp")
@app.post("/send_otp")
def send_otp():
    limited = check_rate_limit("send_otp_ip", client_ip(), limit=15, window_seconds=900)
    if limited:
        return limited

    payload = request.get_json(force=True)
    phone = normalize_phone(payload.get("phone"))
    if len(phone) < 10:
        return jsonify({"error": "Enter a valid phone number."}), 400

    otp = f"{secrets.randbelow(900000) + 100000}"
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)

    with db() as conn:
        conn.execute("UPDATE otp_logs SET verified=-1 WHERE phone=%s AND verified=0", (phone,))
        conn.execute(
            "INSERT INTO otp_logs(phone, otp, expires_at) VALUES(%s,%s,%s)",
            (phone, otp, expires_at),
        )

    response_payload = {
        "message": "OTP sent successfully.",
        "expires_in_seconds": 300,
    }
    if allow_dev_otp():
        response_payload["dev_otp"] = otp
    return jsonify(response_payload)


@app.post("/api/verify_otp")
@app.post("/verify_otp")
def verify_otp():
    limited = check_rate_limit("verify_otp_ip", client_ip(), limit=20, window_seconds=900)
    if limited:
        return limited

    payload = request.get_json(force=True)
    phone = normalize_phone(payload.get("phone"))
    otp = str(payload.get("otp") or "").strip()
    if len(phone) < 10 or len(otp) != 6 or not otp.isdigit():
        return jsonify({"error": "Invalid phone number or OTP."}), 400

    now = datetime.now(timezone.utc)
    with db() as conn:
        otp_row = conn.execute(
            """
            SELECT * FROM otp_logs
            WHERE phone=%s AND verified=0 AND expires_at >= %s
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (phone, now),
        ).fetchone()
        if not otp_row or not hmac.compare_digest(str(otp_row["otp"]), otp):
            return jsonify({"error": "Invalid OTP or OTP expired."}), 401

        conn.execute("UPDATE otp_logs SET verified=1 WHERE id=%s", (otp_row["id"],))
        user = conn.execute(
            "SELECT * FROM users WHERE phone=%s AND role='user' ORDER BY id DESC LIMIT 1",
            (phone,),
        ).fetchone()
        if not user:
            email = f"{phone}@otp.smartloan.local"
            label = f"Customer {phone[-4:]}"
            user = conn.execute(
                "INSERT INTO users(email, password_hash, name, full_name, role, phone) VALUES(%s,%s,%s,%s,%s,%s) RETURNING *",
                (email, "", label, label, "user", phone),
            ).fetchone()

    csrf_token = create_authenticated_session(user)
    return jsonify({"user": user_to_dict(user), "csrf_token": csrf_token})


@app.post("/api/logout")
@app.post("/logout")
def logout():
    sid = session.get("sid")
    if sid:
        with db() as conn:
            conn.execute(
                "UPDATE auth_sessions SET revoked_at = CURRENT_TIMESTAMP WHERE session_id = %s AND revoked_at IS NULL",
                (sid,),
            )
    session.clear()
    return jsonify({"message": "Logged out"})


@app.get("/api/me")
def me():
    user = current_user()
    if not user:
        return jsonify({"user": None, "csrf_token": None})
    return jsonify({"user": user_to_dict(user), "csrf_token": session.get("csrf_token")})


@app.get("/api/csrf")
def get_csrf():
    user = current_user()
    if not user:
        return jsonify({"csrf_token": None}), 401
    return jsonify({"csrf_token": session.get("csrf_token")})


def _validate_profile_picture(value: str | None) -> str:
    if not value:
        return ""
    pic = str(value).strip()
    if len(pic) > 350_000:
        raise ValueError("Profile picture payload is too large (max ~250KB).")
    if pic.startswith(("https://", "/static/")):
        return pic
    if re.match(r"^data:image/(png|jpeg|jpg|webp);base64,[A-Za-z0-9+/=]+$", pic, re.IGNORECASE):
        return pic
    raise ValueError("Profile picture must be an HTTPS URL, /static/ path, or PNG/JPEG/WEBP data URI.")


def _profile_payload(conn, user_row) -> dict:
    payload = user_to_dict(user_row)
    rec_count = conn.execute(
        "SELECT COUNT(*) AS count FROM user_recovery_questions WHERE user_id = %s",
        (user_row["id"],),
    ).fetchone()["count"]
    pending = conn.execute(
        """
        SELECT new_email, expires_at
        FROM email_change_requests
        WHERE user_id = %s AND verified_at IS NULL AND expires_at > CURRENT_TIMESTAMP
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (user_row["id"],),
    ).fetchone()
    payload["recovery_questions_count"] = int(rec_count or 0)
    payload["has_recovery_questions"] = payload["recovery_questions_count"] >= 3
    payload["pending_email"] = pending["new_email"] if pending else None
    payload["email_delivery_configured"] = smtp_configured()
    return payload


@app.get("/api/profile")
def get_profile():
    user, error = require_user()
    if error:
        return error
    with db() as conn:
        return jsonify({"profile": _profile_payload(conn, user)})


@app.route("/api/profile", methods=["PUT", "PATCH"])
def update_profile():
    user, error = require_user()
    if error:
        return error

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not payload:
        return jsonify({"error": "Request body must be a non-empty JSON object."}), 400

    if any(k in payload for k in ("role", "permissions", "is_admin", "session_version", "password_hash")):
        return jsonify({"error": "Role and security permissions cannot be modified."}), 403

    lowered_keys = {str(k).strip().lower() for k in payload.keys()}
    if lowered_keys & FORBIDDEN_BANK_KEYS:
        return jsonify({"error": "Do not submit bank passwords, PINs, CVVs, or card credentials."}), 400

    if "email" in payload and normalize_email(payload.get("email")) != normalize_email(user["email"]):
        return jsonify({"error": "Use the verified email change workflow to update your email address."}), 400

    full_name = str(
        payload.get("full_name") if "full_name" in payload else payload.get("name", user.get("full_name") or user.get("name") or "")
    ).strip()
    if not full_name or len(full_name) < 2 or len(full_name) > 100:
        return jsonify({"error": "Full name must be between 2 and 100 characters."}), 400

    age_val = user.get("age")
    if "age" in payload:
        raw_age = payload.get("age")
        if raw_age in (None, ""):
            age_val = None
        else:
            try:
                age_val = _parse_exact_int(raw_age, "age")
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
            if not 18 <= age_val <= 100:
                return jsonify({"error": "Age must be between 18 and 100."}), 400

    dob_val = user.get("date_of_birth")
    if "date_of_birth" in payload:
        raw_dob = str(payload.get("date_of_birth") or "").strip()
        if not raw_dob:
            dob_val = None
        else:
            try:
                parsed_dob = date.fromisoformat(raw_dob)
            except ValueError:
                return jsonify({"error": "Date of birth must use YYYY-MM-DD format."}), 400
            today = datetime.now(timezone.utc).date()
            if parsed_dob >= today:
                return jsonify({"error": "Date of birth must be in the past."}), 400
            computed_age = today.year - parsed_dob.year - ((today.month, today.day) < (parsed_dob.month, parsed_dob.day))
            if not 18 <= computed_age <= 100:
                return jsonify({"error": "Member must be between 18 and 100 years old."}), 400
            dob_val = parsed_dob

    bank_name = str(payload.get("bank_name", user.get("bank_name") or "") or "").strip()
    if len(bank_name) > 100:
        return jsonify({"error": "Bank name must be 100 characters or fewer."}), 400

    account_holder_name = str(payload.get("account_holder_name", user.get("account_holder_name") or "") or "").strip()
    if len(account_holder_name) > 100:
        return jsonify({"error": "Account holder name must be 100 characters or fewer."}), 400

    try:
        profile_picture = (
            _validate_profile_picture(payload.get("profile_picture"))
            if "profile_picture" in payload
            else (user.get("profile_picture") or "")
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    with db() as conn:
        updated = conn.execute(
            """
            UPDATE users
            SET full_name = %s,
                name = %s,
                age = %s,
                date_of_birth = %s,
                bank_name = %s,
                account_holder_name = %s,
                profile_picture = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = %s
            RETURNING *
            """,
            (full_name, full_name, age_val, dob_val, bank_name, account_holder_name, profile_picture, user["id"]),
        ).fetchone()
        return jsonify({"message": "Profile updated successfully.", "profile": _profile_payload(conn, updated)})


@app.post("/api/profile/request-email-change")
def request_email_change():
    user, error = require_user()
    if error:
        return error

    limited = check_rate_limit("email_change_req", str(user["id"]), limit=5, window_seconds=900)
    if limited:
        return limited

    payload = request.get_json(silent=True) or {}
    current_password = str(payload.get("current_password") or "")
    new_email = normalize_email(payload.get("new_email"))

    if not current_password or not verify_password(user["password_hash"], current_password):
        return jsonify({"error": "Current password is incorrect."}), 401
    if not valid_email(new_email):
        return jsonify({"error": "Enter a valid email address."}), 400
    if new_email == normalize_email(user["email"]):
        return jsonify({"error": "New email must differ from your current email."}), 400

    raw_token = secrets.token_urlsafe(32)
    token_digest = hash_token(raw_token)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=30)

    with db() as conn:
        taken = conn.execute(
            "SELECT id FROM users WHERE lower(email)=lower(%s) AND id != %s",
            (new_email, user["id"]),
        ).fetchone()
        if taken:
            return jsonify({"error": "This email address is already registered to another account."}), 409

        conn.execute(
            "UPDATE email_change_requests SET verified_at = CURRENT_TIMESTAMP WHERE user_id = %s AND verified_at IS NULL",
            (user["id"],),
        )
        conn.execute(
            "INSERT INTO email_change_requests(user_id, new_email, token_hash, expires_at) VALUES(%s, %s, %s, %s)",
            (user["id"], new_email, token_digest, expires_at),
        )

    verify_link = f"{app_base_url()}/?email_verify_token={raw_token}"
    sent = send_security_email(
        new_email,
        "Verify your SmartLoan AI email change",
        f"Open the following link within 30 minutes to confirm your new email address:\n\n{verify_link}\n",
    )
    if not sent:
        return jsonify(
            {
                "message": "Email change request created, but SMTP email delivery is not configured on this server.",
                "email_sent": False,
                "email_delivery_configured": False,
                "pending_email": new_email,
            }
        )
    return jsonify(
        {
            "message": "Verification email sent to your new email address.",
            "email_sent": True,
            "email_delivery_configured": True,
            "pending_email": new_email,
        }
    )


@app.post("/api/profile/verify-email-change")
def verify_email_change():
    user, error = require_user()
    if error:
        return error

    payload = request.get_json(silent=True) or {}
    raw_token = str(payload.get("token") or "").strip()
    if not raw_token:
        return jsonify({"error": "Verification token is required."}), 400

    token_digest = hash_token(raw_token)
    now = datetime.now(timezone.utc)
    with db() as conn:
        req_row = conn.execute(
            """
            SELECT * FROM email_change_requests
            WHERE user_id = %s AND token_hash = %s AND verified_at IS NULL AND expires_at > %s
            LIMIT 1
            """,
            (user["id"], token_digest, now),
        ).fetchone()
        if not req_row:
            return jsonify({"error": "Invalid or expired email verification token."}), 400

        taken = conn.execute(
            "SELECT id FROM users WHERE lower(email)=lower(%s) AND id != %s",
            (req_row["new_email"], user["id"]),
        ).fetchone()
        if taken:
            return jsonify({"error": "This email address is already registered to another account."}), 409

        conn.execute(
            "UPDATE email_change_requests SET verified_at = CURRENT_TIMESTAMP WHERE id = %s",
            (req_row["id"],),
        )
        updated = conn.execute(
            "UPDATE users SET email = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s RETURNING *",
            (req_row["new_email"], user["id"]),
        ).fetchone()
        return jsonify({"message": "Email address updated successfully.", "profile": _profile_payload(conn, updated)})


@app.post("/api/change-password")
def change_password():
    user, error = require_user()
    if error:
        return error

    payload = request.get_json(silent=True) or {}
    current_password = str(payload.get("current_password") or "")
    new_password = str(payload.get("new_password") or "")
    confirm_password = str(payload.get("confirm_password") or "")

    if not current_password or not verify_password(user["password_hash"], current_password):
        return jsonify({"error": "Current password is incorrect."}), 401
    if new_password != confirm_password:
        return jsonify({"error": "New passwords do not match."}), 400
    if new_password == current_password:
        return jsonify({"error": "New password must be different from your current password."}), 400
    strength_error = validate_password_strength(new_password)
    if strength_error:
        return jsonify({"error": strength_error}), 400

    new_hash = hash_password(new_password)
    with db() as conn:
        conn.execute(
            "UPDATE users SET password_hash = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s",
            (new_hash, user["id"]),
        )
        invalidate_user_sessions(conn, user["id"])
        refreshed_user = conn.execute("SELECT * FROM users WHERE id = %s", (user["id"],)).fetchone()

    csrf_token = create_authenticated_session(refreshed_user)
    return jsonify(
        {
            "message": "Password changed successfully. Other active sessions were signed out.",
            "csrf_token": csrf_token,
        }
    )


@app.post("/api/forgot-password")
def forgot_password():
    limited_ip = check_rate_limit("forgot_pw_ip", client_ip(), limit=8, window_seconds=900)
    if limited_ip:
        return limited_ip

    payload = request.get_json(silent=True) or {}
    email = normalize_email(payload.get("email"))
    if not valid_email(email):
        return jsonify({"error": "Enter a valid email address."}), 400

    limited_email = check_rate_limit("forgot_pw_email", email, limit=5, window_seconds=900)
    if limited_email:
        return limited_email

    is_smtp_ready = smtp_configured()
    raw_token = secrets.token_urlsafe(32)
    token_digest = hash_token(raw_token)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=30)

    with db() as conn:
        user = conn.execute("SELECT id, email FROM users WHERE lower(email)=lower(%s)", (email,)).fetchone()
        if user:
            conn.execute(
                "UPDATE password_reset_tokens SET used_at = CURRENT_TIMESTAMP WHERE user_id = %s AND used_at IS NULL",
                (user["id"],),
            )
            conn.execute(
                "INSERT INTO password_reset_tokens(user_id, token_hash, expires_at) VALUES(%s, %s, %s)",
                (user["id"], token_digest, expires_at),
            )

    if user:
        if is_smtp_ready:
            reset_link = f"{app_base_url()}/?reset_token={raw_token}"
            send_security_email(
                user["email"],
                "SmartLoan AI Password Reset",
                f"Use the single-use link below within 30 minutes to reset your password:\n\n{reset_link}\n\nIf you did not request this, you can safely ignore this message.",
            )
        else:
            app.logger.warning(
                "Password reset requested while SMTP email delivery is not configured.",
                extra={"event": "password_reset_smtp_unconfigured"},
            )

    generic_msg = (
        "If an account with that email exists, a password reset link has been sent."
        if is_smtp_ready
        else "If an account with that email exists, a reset request was recorded, but email delivery (SMTP) is not configured on this server."
    )
    return jsonify(
        {
            "message": generic_msg,
            "email_delivery_configured": is_smtp_ready,
        }
    )


@app.post("/api/reset-password")
def reset_password():
    limited = check_rate_limit("reset_pw_ip", client_ip(), limit=10, window_seconds=900)
    if limited:
        return limited

    payload = request.get_json(silent=True) or {}
    raw_token = str(payload.get("token") or "").strip()
    new_password = str(payload.get("new_password") or "")
    confirm_password = str(payload.get("confirm_password") or "")

    if not raw_token:
        return jsonify({"error": "Reset token is required."}), 400
    if new_password != confirm_password:
        return jsonify({"error": "Passwords do not match."}), 400
    strength_error = validate_password_strength(new_password)
    if strength_error:
        return jsonify({"error": strength_error}), 400

    token_digest = hash_token(raw_token)
    now = datetime.now(timezone.utc)
    with db() as conn:
        token_row = conn.execute(
            """
            SELECT * FROM password_reset_tokens
            WHERE token_hash = %s AND used_at IS NULL AND expires_at > %s
            LIMIT 1
            """,
            (token_digest, now),
        ).fetchone()
        if not token_row:
            return jsonify({"error": "Invalid or expired password reset token."}), 400

        conn.execute(
            "UPDATE password_reset_tokens SET used_at = CURRENT_TIMESTAMP WHERE id = %s",
            (token_row["id"],),
        )
        conn.execute(
            "UPDATE users SET password_hash = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s",
            (hash_password(new_password), token_row["user_id"]),
        )
        invalidate_user_sessions(conn, token_row["user_id"])

    return jsonify({"message": "Password reset successfully. Please sign in with your new password."})


@app.get("/api/recovery-questions/catalog")
def recovery_question_catalog():
    return jsonify({"questions": list(RECOVERY_QUESTION_CATALOG)})


@app.get("/api/profile/recovery-questions")
def get_my_recovery_questions():
    user, error = require_user()
    if error:
        return error

    with db() as conn:
        rows = conn.execute(
            """
            SELECT question_key, question_text, updated_at
            FROM user_recovery_questions
            WHERE user_id = %s
            ORDER BY id ASC
            """,
            (user["id"],),
        ).fetchall()

    return jsonify(
        {
            "catalog": list(RECOVERY_QUESTION_CATALOG),
            "configured_questions": [
                {
                    "question_key": row["question_key"],
                    "question_text": row["question_text"],
                    "updated_at": _serialize_timestamp(row["updated_at"]),
                }
                for row in rows
            ],
            "count": len(rows),
        }
    )


@app.put("/api/profile/recovery-questions")
def save_my_recovery_questions():
    user, error = require_user()
    if error:
        return error

    payload = request.get_json(silent=True) or {}
    current_password = str(payload.get("current_password") or "")
    items = payload.get("questions")

    if not current_password or not verify_password(user["password_hash"], current_password):
        return jsonify({"error": "Current password is required to update recovery questions."}), 401
    if not isinstance(items, list) or len(items) < 3:
        return jsonify({"error": "Select and answer at least 3 recovery questions."}), 400

    seen_keys = set()
    prepared = []
    for item in items:
        if not isinstance(item, dict):
            return jsonify({"error": "Invalid recovery question entry."}), 400
        key = str(item.get("question_key") or "").strip()
        answer = str(item.get("answer") or "")
        if key not in RECOVERY_QUESTION_MAP:
            return jsonify({"error": f"Unknown recovery question: {key}"}), 400
        if key in seen_keys:
            return jsonify({"error": "Duplicate recovery questions are not allowed."}), 400
        if len(normalize_recovery_answer(answer)) < 2:
            return jsonify({"error": "Each recovery answer must be at least 2 characters."}), 400
        seen_keys.add(key)
        prepared.append((key, RECOVERY_QUESTION_MAP[key], hash_recovery_answer(answer)))

    with db() as conn:
        conn.execute("DELETE FROM user_recovery_questions WHERE user_id = %s", (user["id"],))
        for key, text, answer_digest in prepared:
            conn.execute(
                """
                INSERT INTO user_recovery_questions(user_id, question_key, question_text, answer_hash)
                VALUES(%s, %s, %s, %s)
                """,
                (user["id"], key, text, answer_digest),
            )
        conn.execute(
            "UPDATE users SET recovery_failed_attempts = 0, recovery_locked_until = NULL, updated_at = CURRENT_TIMESTAMP WHERE id = %s",
            (user["id"],),
        )

    return jsonify({"message": "Recovery questions saved securely.", "count": len(prepared)})


@app.post("/api/recovery-questions/verify")
def verify_recovery_questions():
    limited = check_rate_limit("recovery_verify_ip", client_ip(), limit=15, window_seconds=900)
    if limited:
        return limited

    payload = request.get_json(silent=True) or {}
    auth_user = current_user()
    if auth_user:
        target_user = auth_user
    else:
        email = normalize_email(payload.get("email"))
        if not valid_email(email):
            return jsonify({"error": "Enter a valid email address."}), 400
        with db() as conn:
            target_user = conn.execute("SELECT * FROM users WHERE lower(email)=lower(%s)", (email,)).fetchone()
        if not target_user:
            return jsonify({"error": "Recovery verification failed."}), 401

    now = datetime.now(timezone.utc)
    locked_until = target_user.get("recovery_locked_until")
    if locked_until and locked_until > now:
        return jsonify({"error": "Too many failed recovery attempts. Account recovery is temporarily locked."}), 429

    answers = payload.get("answers")
    if not isinstance(answers, dict) or not answers:
        return jsonify({"error": "Provide answers to all configured recovery questions."}), 400

    with db() as conn:
        rows = conn.execute(
            "SELECT question_key, answer_hash FROM user_recovery_questions WHERE user_id = %s",
            (target_user["id"],),
        ).fetchall()
        if len(rows) < 3:
            return jsonify({"error": "Recovery verification failed."}), 401

        all_match = all(
            verify_recovery_answer(row["answer_hash"], answers.get(row["question_key"], ""))
            for row in rows
        )
        if not all_match:
            next_attempts = int(target_user.get("recovery_failed_attempts") or 0) + 1
            lock_time = now + timedelta(minutes=15) if next_attempts >= 5 else None
            conn.execute(
                "UPDATE users SET recovery_failed_attempts = %s, recovery_locked_until = %s WHERE id = %s",
                (next_attempts, lock_time, target_user["id"]),
            )
            if lock_time is not None:
                return jsonify({"error": "Too many failed recovery attempts. Account recovery is temporarily locked."}), 429
            return jsonify({"error": "Recovery verification failed. One or more answers do not match."}), 401

        conn.execute(
            "UPDATE users SET recovery_failed_attempts = 0, recovery_locked_until = NULL WHERE id = %s",
            (target_user["id"],),
        )

    return jsonify(
        {
            "verified": True,
            "message": "Recovery answers verified. Use email-based password reset for account recovery.",
        }
    )


@app.post("/api/predict")
@app.post("/predict")
def predict():
    user, error = require_role("user")
    if error:
        return error
    try:
        result = prediction_payload(request.get_json(force=True))
    except ValueError as exc:
        app.logger.exception("Prediction validation failed")
        return jsonify({"error": str(exc)}), 400
    except Exception:
        app.logger.exception("Prediction failed")
        return jsonify({"error": "Internal server error"}), 500

    with db() as conn:
        inserted = conn.execute(
            """
            INSERT INTO loans(
                user_id, income, credit_score, employment_status, loan_amount, existing_loans,
                loan_type, previous_loan, previous_loan_amount, age, monthly_emi, loan_tenure, interest_rate,
                dti_ratio, emi_to_income_ratio, credit_utilization,
                result, approval_probability, confidence_score, risk_score, risk_category,
                reasons, suggestions, fraud_flags, top_factors
            ) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            RETURNING id, created_at
            """,
            (
                user["id"],
                result["inputs"]["income"],
                result["inputs"]["credit_score"],
                result["inputs"]["employment_status"],
                result["inputs"]["loan_amount"],
                result["inputs"]["existing_loans"],
                result["inputs"]["loan_type"],
                result["inputs"]["previous_loan"],
                result["inputs"]["previous_loan_amount"],
                result["inputs"].get("age", 30),
                result["inputs"]["monthly_emi"],
                result["inputs"]["loan_tenure"],
                result["inputs"]["interest_rate"],
                result["inputs"]["dti_ratio"],
                result["inputs"]["emi_to_income_ratio"],
                result["inputs"]["credit_utilization"],
                result["status"],
                result["approval_probability"],
                result["confidence_score"],
                result["risk_score"],
                result["risk_category"],
                json.dumps(result["reasons"]),
                json.dumps(result["suggestions"]),
                json.dumps(result["fraud_flags"]),
                json.dumps(result["top_factors"]),
            ),
        ).fetchone()
    result["id"] = inserted["id"]
    result["created_at"] = (
        inserted["created_at"].isoformat()
        if hasattr(inserted["created_at"], "isoformat")
        else inserted["created_at"]
    )

    return jsonify(result)


@app.post("/api/simulate")
def simulate():
    user, error = require_role("user")
    if error:
        return error
    try:
        result = prediction_payload(request.get_json(force=True))
    except ValueError as exc:
        app.logger.exception("Simulation validation failed")
        return jsonify({"error": str(exc)}), 400
    except Exception:
        app.logger.exception("Simulation failed")
        return jsonify({"error": "Internal server error"}), 500
    return jsonify(result)


@app.post("/api/suggestions")
def get_suggestions():
    """Generate smart suggestions by varying loan parameters"""
    user, error = require_role("user")
    if error:
        return error
    
    try:
        data = request.get_json(force=True)
        current_result = prediction_payload(data)
    except ValueError as exc:
        app.logger.exception("Suggestions validation failed")
        return jsonify({"error": str(exc)}), 400
    except Exception:
        app.logger.exception("Suggestions generation failed")
        return jsonify({"error": "Internal server error"}), 500
    
    current_approval = current_result["approval_probability"]
    income = float(current_result["inputs"]["income"])
    loan_amount = float(current_result["inputs"]["loan_amount"])
    loan_tenure = int(resolve_loan_tenure_months(data))
    existing_loans = float(data.get("existing_loans") or 0)
    
    suggestions = []
    
    # Suggestion 1: Increase tenure
    if loan_tenure < 360:
        new_tenure = min(360, loan_tenure + 60)  # Add 5 years
        try:
            test_data = dict(data)
            test_data["loan_tenure_months"] = new_tenure
            test_data.pop("loan_tenure", None)
            test_data.pop("loan_tenure_years", None)
            test_result = prediction_payload(test_data)
            improvement = test_result["approval_probability"] - current_approval
            new_emi = test_result["calculated_emi"]
            suggestions.append({
                "type": "increase_tenure",
                "title": "Increase Loan Tenure",
                "description": "Extend repayment period to lower monthly EMI",
                "suggested_value": new_tenure,
                "current_value": loan_tenure,
                "unit": "months",
                "current_approval_prob": current_approval,
                "new_approval_prob": test_result["approval_probability"],
                "improvement_percent": round(improvement, 1),
                "new_emi": round(new_emi, 2),
                "current_emi": round(current_result["calculated_emi"], 2),
                "emi_reduction": round(current_result["calculated_emi"] - new_emi, 2),
            })
        except:
            pass
    
    # Suggestion 2: Reduce loan amount
    if loan_amount > income * 2:
        new_amount = max(income * 2, loan_amount * 0.85)  # Reduce by 15%
        try:
            test_data = dict(data)
            test_data["loan_amount"] = new_amount
            test_result = prediction_payload(test_data)
            improvement = test_result["approval_probability"] - current_approval
            suggestions.append({
                "type": "reduce_loan_amount",
                "title": "Reduce Loan Amount",
                "description": "Request a smaller loan amount to improve approval odds",
                "suggested_value": round(new_amount, 2),
                "current_value": round(loan_amount, 2),
                "unit": "₹",
                "current_approval_prob": current_approval,
                "new_approval_prob": test_result["approval_probability"],
                "improvement_percent": round(improvement, 1),
                "new_emi": round(test_result["calculated_emi"], 2),
                "current_emi": round(current_result["calculated_emi"], 2),
                "emi_reduction": round(current_result["calculated_emi"] - test_result["calculated_emi"], 2),
            })
        except:
            pass
    
    # Suggestion 3: Reduce existing loans (if applicable)
    if existing_loans > 0 and existing_loans > income * 0.5:
        new_existing = max(0, existing_loans * 0.8)  # Reduce by 20%
        try:
            test_data = dict(data)
            test_data["existing_loans"] = new_existing
            test_result = prediction_payload(test_data)
            improvement = test_result["approval_probability"] - current_approval
            suggestions.append({
                "type": "reduce_existing_loans",
                "title": "Reduce Existing Debt",
                "description": "Pay down current EMIs to improve debt-to-income ratio",
                "suggested_value": round(new_existing, 2),
                "current_value": round(existing_loans, 2),
                "unit": "₹",
                "current_approval_prob": current_approval,
                "new_approval_prob": test_result["approval_probability"],
                "improvement_percent": round(improvement, 1),
                "new_emi": round(test_result["calculated_emi"], 2),
                "current_emi": round(current_result["calculated_emi"], 2),
            })
        except:
            pass
    
    # If no custom suggestions, generate tenure-based trend
    if not suggestions:
        tenures = [12, 24, 36, 60, 84, 120]
        try:
            test_data = dict(data)
            for tenure in tenures:
                test_data["loan_tenure_months"] = tenure
                test_data.pop("loan_tenure", None)
                test_data.pop("loan_tenure_years", None)
                test_result = prediction_payload(test_data)
                improvement = test_result["approval_probability"] - current_approval
                if improvement > 5:
                    suggestions.append({
                        "type": "tenure_option",
                        "suggested_value": tenure,
                        "current_approval_prob": current_approval,
                        "new_approval_prob": test_result["approval_probability"],
                        "improvement_percent": round(improvement, 1),
                    })
                    break
        except:
            pass
    
    # Sort by improvement and take top 3
    suggestions.sort(key=lambda x: x.get("improvement_percent", 0), reverse=True)
    
    return jsonify({
        "current_approval_probability": current_approval,
        "suggestions": suggestions[:3],
        "best_suggestion": suggestions[0] if suggestions else None,
    })


@app.get("/api/model-insights")
def get_model_insights():
    user, error = require_role("admin")
    if error:
        return error

    try:
        payload = model_insights_payload()
        if not payload["available"]:
            return jsonify(
                {
                    "accuracy": None,
                    "precision": None,
                    "recall": None,
                    "f1_score": None,
                    "roc_auc": None,
                    "confusion_matrix": [],
                    "image_url": "",
                    "error": "Model insights are not available yet. Retrain the model to generate evaluation artifacts.",
                }
            ), 404
        return jsonify(payload)
    except Exception as exc:
        app.logger.exception("Failed to load model insights")
        return jsonify(
            {
                "accuracy": None,
                "precision": None,
                "recall": None,
                "f1_score": None,
                "roc_auc": None,
                "confusion_matrix": [],
                "image_url": "",
                "error": str(exc),
            }
        ), 500


def _serialize_timestamp(value):
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def loan_to_dict(row):
    return {
        "id": row["id"],
        "income": row["income"],
        "credit_score": row["credit_score"],
        "employment_status": row["employment_status"],
        "loan_amount": row["loan_amount"],
        "existing_loans": row["existing_loans"],
        "loan_type": row["loan_type"],
        "previous_loan": row["previous_loan"],
        "previous_loan_amount": row["previous_loan_amount"],
        "monthly_emi": row["monthly_emi"],
        "loan_tenure": row["loan_tenure"],
        "interest_rate": row["interest_rate"] if "interest_rate" in row.keys() else LOAN_TYPE_BASE_RATES.get(row["loan_type"], 12.0),
        "status": row["result"],
        "approval_probability": row["approval_probability"],
        "confidence_score": row["confidence_score"] if "confidence_score" in row.keys() else 0,
        "risk_score": row["risk_score"],
        "risk_category": row["risk_category"],
        "metrics": {
            "dti_ratio": round((row["dti_ratio"] if "dti_ratio" in row.keys() else 0) * 100, 1),
            "emi_to_income_ratio": round((row["emi_to_income_ratio"] if "emi_to_income_ratio" in row.keys() else 0) * 100, 1),
            "credit_utilization": round((row["credit_utilization"] if "credit_utilization" in row.keys() else 0) * 100, 1),
        },
        "reasons": json.loads(row["reasons"]),
        "suggestions": json.loads(row["suggestions"]),
        "fraud_flags": json.loads(row["fraud_flags"] or "[]"),
        "top_factors": json.loads(row["top_factors"] or "[]") if "top_factors" in row.keys() else [],
        "review_notes": row.get("review_notes") or "",
        "created_at": _serialize_timestamp(row["created_at"]),
        "updated_at": _serialize_timestamp(row.get("updated_at")),
        "deleted_at": _serialize_timestamp(row.get("deleted_at")),
    }


@app.get("/api/health")
def health():
    db_status = check_connection()
    model_ready = MODEL is not None and MODEL_LOAD_ERROR is None
    ok = bool(db_status.get("ok")) and model_ready
    return jsonify({
        "status": "ok" if ok else "degraded",
        "database": db_status,
        "model_ready": model_ready,
        "environment": APP_ENV,
        "request_id": getattr(g, "request_id", None),
    }), (200 if ok else 503)


@app.get("/api/history")
@app.get("/history")
@app.get("/api/user-loans")
@app.get("/user-loans")
def history():
    user, error = require_role("user")
    if error:
        return error

    status_filter = (request.args.get("status") or "").strip()
    sort_key = (request.args.get("sort") or "newest").strip().lower()
    order_map = {
        "newest": "created_at DESC, id DESC",
        "oldest": "created_at ASC, id ASC",
        "risk_desc": "risk_score DESC, created_at DESC",
        "amount_desc": "loan_amount DESC, created_at DESC",
    }
    if sort_key not in order_map:
        return jsonify({"error": "Invalid sort option."}), 400

    limit_raw = request.args.get("limit")
    offset_raw = request.args.get("offset", "0")
    try:
        offset = max(0, int(offset_raw))
        limit = max(1, min(500, int(limit_raw))) if limit_raw is not None else None
    except ValueError:
        return jsonify({"error": "limit and offset must be integers."}), 400

    clauses = ["user_id=%s", "deleted_at IS NULL"]
    params: list = [user["id"]]
    if status_filter:
        clauses.append("result=%s")
        params.append(status_filter)

    sql = f"SELECT * FROM loans WHERE {' AND '.join(clauses)} ORDER BY {order_map[sort_key]}"
    if limit is not None:
        sql += " LIMIT %s OFFSET %s"
        params.extend([limit, offset])

    with db() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    loans = [loan_to_dict(row) for row in rows]
    approved = sum(1 for item in loans if item["status"] in {"Approved", "Low Risk"})
    risky = sum(1 for item in loans if item["status"] in {"Manual Approval", "Manual Review", "Risky", "Medium Risk"})
    rejected = sum(1 for item in loans if item["status"] in {"Rejected", "Reject", "High Risk"})
    avg_confidence = round(sum(item["confidence_score"] for item in loans) / len(loans), 1) if loans else 0
    avg_risk = round(sum(item["risk_score"] for item in loans) / len(loans), 1) if loans else 0
    return jsonify({"loans": loans, "stats": {"total": len(loans), "approved": approved, "risky": risky, "rejected": rejected, "avg_confidence": avg_confidence, "avg_risk": avg_risk}})


def _fetch_loan_with_owner(conn, loan_id: int):
    return conn.execute(
        """
        SELECT l.*, u.email AS user_email, u.name AS user_name
        FROM loans l
        LEFT JOIN users u ON u.id = l.user_id
        WHERE l.id=%s
        """,
        (loan_id,),
    ).fetchone()


@app.get("/api/loans/<int:loan_id>")
def get_loan(loan_id: int):
    user, error = require_user()
    if error:
        return error

    with db() as conn:
        row = _fetch_loan_with_owner(conn, loan_id)

    if not row or (user["role"] != "admin" and row["deleted_at"] is not None):
        return jsonify({"error": "Loan application not found."}), 404
    if user["role"] != "admin" and row["user_id"] != user["id"]:
        return jsonify({"error": "Access Denied – Unauthorized Role"}), 403

    payload = loan_to_dict(row)
    payload["user_id"] = row["user_id"]
    payload["user_email"] = row.get("user_email") or "legacy-user"
    payload["user_name"] = row.get("user_name") or "Customer"
    return jsonify({"loan": payload})


@app.route("/api/loans/<int:loan_id>", methods=["PATCH", "PUT"])
def update_loan(loan_id: int):
    user, error = require_user()
    if error:
        return error

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not payload:
        return jsonify({"error": "Request body must be a non-empty JSON object."}), 400

    with db() as conn:
        existing = _fetch_loan_with_owner(conn, loan_id)
        if not existing or existing["deleted_at"] is not None:
            return jsonify({"error": "Loan application not found."}), 404
        if user["role"] != "admin" and existing["user_id"] != user["id"]:
            return jsonify({"error": "Access Denied – Unauthorized Role"}), 403

        if user["role"] == "admin":
            allowed_statuses = {"Approved", "Manual Approval", "Rejected"}
            next_status = payload.get("status")
            next_notes = payload.get("review_notes")
            if next_status is None and next_notes is None:
                return jsonify({"error": "Provide 'status' or 'review_notes' to update."}), 422
            if next_status is not None and next_status not in allowed_statuses:
                return jsonify({"error": f"Invalid status. Allowed: {sorted(allowed_statuses)}"}), 422

            updated = conn.execute(
                """
                UPDATE loans
                SET result = COALESCE(%s, result),
                    review_notes = COALESCE(%s, review_notes),
                    reviewed_by = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s AND deleted_at IS NULL
                RETURNING *
                """,
                (next_status, str(next_notes).strip() if next_notes is not None else None, user["id"], loan_id),
            ).fetchone()
            return jsonify({"loan": loan_to_dict(updated), "message": "Loan review updated."})

        # Customer update: allow updating review_notes and/or re-evaluating loan fields atomically
        recalc_keys = {
            "income", "credit_score", "employment_status", "loan_amount", "existing_loans",
            "loan_type", "previous_loan", "previous_loan_amount", "loan_tenure",
            "loan_tenure_months", "loan_tenure_years", "age", "company_name", "work_experience",
        }
        has_recalc = any(k in payload for k in recalc_keys)
        next_notes = str(payload["review_notes"]).strip() if "review_notes" in payload else existing.get("review_notes") or ""

        if not has_recalc and "review_notes" not in payload:
            return jsonify({"error": "No editable loan fields provided."}), 422

        if not has_recalc:
            updated = conn.execute(
                """
                UPDATE loans
                SET review_notes = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s AND user_id = %s AND deleted_at IS NULL
                RETURNING *
                """,
                (next_notes, loan_id, user["id"]),
            ).fetchone()
            return jsonify({"loan": loan_to_dict(updated), "message": "Loan note updated."})

        existing_age = existing.get("age")
        fallback_age = existing_age if existing_age and existing_age >= 20 else 30
        merged_input = {
            "age": payload.get("age", fallback_age),
            "income": payload.get("income", existing["income"]),
            "credit_score": payload.get("credit_score", existing["credit_score"]),
            "employment_status": payload.get("employment_status", existing["employment_status"]),
            "loan_amount": payload.get("loan_amount", existing["loan_amount"]),
            "existing_loans": payload.get("existing_loans", existing["existing_loans"]),
            "loan_type": payload.get("loan_type", existing["loan_type"]),
            "previous_loan": payload.get("previous_loan", existing["previous_loan"]),
            "previous_loan_amount": payload.get("previous_loan_amount", existing["previous_loan_amount"]),
        }
        if any(k in payload for k in ("loan_tenure", "loan_tenure_months", "loan_tenure_years")):
            for k in ("loan_tenure", "loan_tenure_months", "loan_tenure_years"):
                if k in payload:
                    merged_input[k] = payload[k]
        else:
            merged_input["loan_tenure_months"] = existing["loan_tenure"]

        if merged_input["employment_status"] == "salaried":
            merged_input.setdefault("company_name", payload.get("company_name", "Verified Employer"))
            merged_input.setdefault("work_experience", payload.get("work_experience", 3))

        try:
            recalculated = prediction_payload(merged_input)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 422

        updated = conn.execute(
            """
            UPDATE loans
            SET income=%s, credit_score=%s, employment_status=%s, loan_amount=%s, existing_loans=%s,
                loan_type=%s, previous_loan=%s, previous_loan_amount=%s, age=%s, monthly_emi=%s, loan_tenure=%s,
                interest_rate=%s, dti_ratio=%s, emi_to_income_ratio=%s, credit_utilization=%s,
                result=%s, approval_probability=%s, confidence_score=%s, risk_score=%s, risk_category=%s,
                reasons=%s, suggestions=%s, fraud_flags=%s, top_factors=%s, review_notes=%s,
                updated_at=CURRENT_TIMESTAMP
            WHERE id=%s AND user_id=%s AND deleted_at IS NULL
            RETURNING *
            """,
            (
                recalculated["inputs"]["income"],
                recalculated["inputs"]["credit_score"],
                recalculated["inputs"]["employment_status"],
                recalculated["inputs"]["loan_amount"],
                recalculated["inputs"]["existing_loans"],
                recalculated["inputs"]["loan_type"],
                recalculated["inputs"]["previous_loan"],
                recalculated["inputs"]["previous_loan_amount"],
                recalculated["inputs"].get("age", fallback_age),
                recalculated["inputs"]["monthly_emi"],
                recalculated["inputs"]["loan_tenure"],
                recalculated["inputs"]["interest_rate"],
                recalculated["inputs"]["dti_ratio"],
                recalculated["inputs"]["emi_to_income_ratio"],
                recalculated["inputs"]["credit_utilization"],
                recalculated["status"],
                recalculated["approval_probability"],
                recalculated["confidence_score"],
                recalculated["risk_score"],
                recalculated["risk_category"],
                json.dumps(recalculated["reasons"]),
                json.dumps(recalculated["suggestions"]),
                json.dumps(recalculated["fraud_flags"]),
                json.dumps(recalculated["top_factors"]),
                next_notes,
                loan_id,
                user["id"],
            ),
        ).fetchone()
    return jsonify({"loan": loan_to_dict(updated), "message": "Loan application updated and re-scored."})


@app.delete("/api/loans/<int:loan_id>")
def delete_loan(loan_id: int):
    user, error = require_user()
    if error:
        return error

    hard_delete = request.args.get("hard", "false").strip().lower() == "true"
    if hard_delete and user["role"] != "admin":
        return jsonify({"error": "Only administrators can permanently hard-delete loan records."}), 403

    with db() as conn:
        existing = conn.execute("SELECT id, user_id, deleted_at FROM loans WHERE id=%s", (loan_id,)).fetchone()
        if not existing:
            return jsonify({"error": "Loan application not found."}), 404
        if user["role"] != "admin" and existing["user_id"] != user["id"]:
            return jsonify({"error": "Access Denied – Unauthorized Role"}), 403

        if hard_delete:
            deleted = conn.execute("DELETE FROM loans WHERE id=%s RETURNING id", (loan_id,)).fetchone()
            return jsonify({"message": "Loan permanently deleted.", "deleted_id": deleted["id"], "mode": "hard"})

        if existing["deleted_at"] is not None:
            return jsonify({"error": "Loan application not found."}), 404

        soft_deleted = conn.execute(
            """
            UPDATE loans
            SET deleted_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
            WHERE id = %s AND deleted_at IS NULL
            RETURNING id, deleted_at
            """,
            (loan_id,),
        ).fetchone()
        return jsonify({
            "message": "Loan moved to archive (soft-deleted).",
            "deleted_id": soft_deleted["id"],
            "deleted_at": _serialize_timestamp(soft_deleted["deleted_at"]),
            "mode": "soft",
        })


@app.patch("/api/loans/<int:loan_id>/restore")
def restore_loan(loan_id: int):
    user, error = require_user()
    if error:
        return error

    with db() as conn:
        existing = conn.execute("SELECT id, user_id, deleted_at FROM loans WHERE id=%s", (loan_id,)).fetchone()
        if not existing or existing["deleted_at"] is None:
            return jsonify({"error": "Archived loan application not found."}), 404
        if user["role"] != "admin" and existing["user_id"] != user["id"]:
            return jsonify({"error": "Access Denied – Unauthorized Role"}), 403

        restored = conn.execute(
            """
            UPDATE loans
            SET deleted_at = NULL, updated_at = CURRENT_TIMESTAMP
            WHERE id = %s
            RETURNING *
            """,
            (loan_id,),
        ).fetchone()
    return jsonify({"loan": loan_to_dict(restored), "message": "Loan application restored."})


@app.post("/api/chat")
@app.post("/chat")
def chat():
    user, error = require_role("user")
    if error:
        return error

    message = normalize_chat_message(request.get_json(force=True).get("message", ""))
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM loans WHERE user_id=%s AND deleted_at IS NULL ORDER BY created_at DESC LIMIT 1",
            (user["id"],),
        ).fetchone()

    if not row:
        reply = general_loan_chat_response(message)
        return jsonify({"reply": reply, "response": reply})

    latest = loan_to_dict(row)
    reasons = ", ".join(latest["reasons"])
    suggestions = " ".join(latest["suggestions"])
    factor_titles = ", ".join(item["title"] for item in latest.get("top_factors", [])[:3])

    if any(term in message for term in ("latest application", "my application", "my loan", "decision")):
        response = (
            f"Your latest application is {latest['status']} with {latest['approval_probability']}% approval probability, "
            f"{latest['confidence_score']}% model confidence, and risk score {latest['risk_score']}/100."
        )
    elif "why" in message or "rejected" in message or "reason" in message:
        response = f"Your latest application was {latest['status']} with {latest['approval_probability']}% approval probability and {latest['confidence_score']}% model confidence. Main drivers: {factor_titles or reasons}. {suggestions}"
    elif "improve" in message or "chance" in message or "suggest" in message:
        response = suggestions
    elif "risk" in message or "score" in message:
        response = f"Your current risk score is {latest['risk_score']}/100, categorized as {latest['risk_category']} risk. DTI is {latest['metrics']['dti_ratio']}% and EMI to income is {latest['metrics']['emi_to_income_ratio']}%."
    elif "confidence" in message or "probability" in message:
        response = f"The model sees {latest['approval_probability']}% approval probability with {latest['confidence_score']}% confidence based on the consistency of the random forest ensemble."
    elif any(term in message for term in ("emi", "dti", "credit score", "cibil", "interest rate", "home loan", "personal loan", "education loan", "vehicle loan", "secured", "unsecured", "banking", "documents", "tenure", "eligibility")):
        response = general_loan_chat_response(message)
    else:
        response = (
            f"{general_loan_chat_response(message)} "
            f"If you want case-specific help, ask about your rejection reasons, approval probability, risk score, EMI, or how to improve your latest application."
        )

    return jsonify({"reply": response, "response": response})


@app.get("/api/admin/stats")
@app.get("/api/admin-data")
@app.get("/admin-data")
def admin_stats():
    user, error = require_role("admin")
    if error:
        return error

    with db() as conn:
        total_users = conn.execute("SELECT COUNT(*) AS count FROM users WHERE role='user'").fetchone()["count"]
        rows = conn.execute(
            """
            SELECT l.*, u.email, u.name
            FROM loans l
            LEFT JOIN users u ON u.id = l.user_id
            WHERE l.deleted_at IS NULL
            ORDER BY l.created_at DESC
            """
        ).fetchall()
        archived_rows = conn.execute(
            """
            SELECT l.*, u.email, u.name
            FROM loans l
            LEFT JOIN users u ON u.id = l.user_id
            WHERE l.deleted_at IS NOT NULL
            ORDER BY l.deleted_at DESC
            """
        ).fetchall()
        duplicate_rows = conn.execute(
            """
            SELECT lower(email) AS email, COUNT(*) AS count
            FROM users
            WHERE email IS NOT NULL AND email != ''
            GROUP BY lower(email)
            HAVING COUNT(*) > 1
            """
        ).fetchall()
        status_breakdown_rows = conn.execute(
            """
            SELECT result AS status,
                   COUNT(*) AS count,
                   ROUND(AVG(risk_score)::numeric, 1) AS avg_risk,
                   ROUND(AVG(loan_amount)::numeric, 2) AS avg_loan_amount
            FROM loans
            WHERE deleted_at IS NULL
            GROUP BY result
            ORDER BY count DESC
            """
        ).fetchall()

    loans = [loan_to_dict(row) for row in rows]
    for loan, row in zip(loans, rows):
        loan["user_id"] = row["user_id"]
        loan["user_email"] = row["email"] or "legacy-user"
        loan["user_name"] = row["name"] or "Customer"

    archived_loans = [loan_to_dict(row) for row in archived_rows]
    for loan, row in zip(archived_loans, archived_rows):
        loan["user_id"] = row["user_id"]
        loan["user_email"] = row["email"] or "legacy-user"
        loan["user_name"] = row["name"] or "Customer"

    approved = sum(1 for item in loans if item["status"] in {"Approved", "Low Risk"})
    risky = sum(1 for item in loans if item["status"] in {"Manual Approval", "Manual Review", "Risky", "Medium Risk"})
    rejected = sum(1 for item in loans if item["status"] in {"Rejected", "Reject", "High Risk"})
    high_risk = [item for item in loans if item["risk_score"] >= 68 or item["fraud_flags"]]
    income_groups = [
        {"group": "Below 30k", "rejected": sum(1 for item in loans if item["income"] < 30000 and item["status"] in {"Rejected", "Reject", "High Risk"})},
        {"group": "30k-75k", "rejected": sum(1 for item in loans if 30000 <= item["income"] < 75000 and item["status"] in {"Rejected", "Reject", "High Risk"})},
        {"group": "75k+", "rejected": sum(1 for item in loans if item["income"] >= 75000 and item["status"] in {"Rejected", "Reject", "High Risk"})},
    ]
    factor_impact = [
        {"factor": "Low credit score", "count": sum(1 for item in loans if item["credit_score"] < 660)},
        {"factor": "High existing loans", "count": sum(1 for item in loans if item["existing_loans"] > item["income"] * 2)},
        {"factor": "High loan amount", "count": sum(1 for item in loans if item["loan_amount"] > item["income"] * 8)},
        {"factor": "Unstable employment", "count": sum(1 for item in loans if item["employment_status"] in {"student", "unemployed"})},
    ]

    manual_reviews = sum(1 for item in loans if item["status"] in {"Manual Approval", "Manual Review", "Risky"})
    approval_rate = round(approved / len(loans) * 100, 1) if loans else 0
    emp_counts: dict[str, int] = {}
    for item in loans:
        emp = item.get("employment_status", "unknown").capitalize()
        emp_counts[emp] = emp_counts.get(emp, 0) + 1
    employment_distribution = [{
        "status": k,
        "count": v,
        "approved": sum(1 for item in loans if item.get("employment_status", "").capitalize() == k and item["status"] in {"Approved", "Low Risk"}),
    } for k, v in sorted(emp_counts.items(), key=lambda x: -x[1])]
    avg_dti = round(sum(item["metrics"]["dti_ratio"] for item in loans) / len(loans), 1) if loans else 0

    return jsonify({
        "total_users": total_users,
        "total_applications": len(loans),
        "approved": approved,
        "risky": risky,
        "rejected": rejected,
        "manual_reviews": manual_reviews,
        "approval_rate": approval_rate,
        "avg_dti": avg_dti,
        "applications": loans,
        "archived_applications": archived_loans,
        "high_risk": high_risk[:8],
        "duplicate_users": [{"email": row["email"], "count": row["count"]} for row in duplicate_rows],
        "income_groups": income_groups,
        "factor_impact": factor_impact,
        "employment_distribution": employment_distribution,
        "status_breakdown": [
            {
                "status": row["status"],
                "count": int(row["count"]),
                "avg_risk": float(row["avg_risk"] or 0),
                "avg_loan_amount": float(row["avg_loan_amount"] or 0),
            }
            for row in status_breakdown_rows
        ],
    })


@app.get("/api/admin/users")
def admin_list_users():
    _, error = require_role("admin")
    if error:
        return error

    with db() as conn:
        rows = conn.execute(
            """
            SELECT u.id, u.email, u.name, u.full_name, u.role, u.phone,
                   u.age, u.date_of_birth, u.bank_name, u.account_holder_name, u.created_at,
                   COUNT(DISTINCT l.id) FILTER (WHERE l.deleted_at IS NULL) AS active_loans_count,
                   COUNT(DISTINCT l.id) AS total_loans_count,
                   COUNT(DISTINCT rq.id) AS recovery_questions_count
            FROM users u
            LEFT JOIN loans l ON l.user_id = u.id
            LEFT JOIN user_recovery_questions rq ON rq.user_id = u.id
            GROUP BY u.id
            ORDER BY u.id ASC
            """
        ).fetchall()

    users = [
        {
            "id": row["id"],
            "email": row["email"],
            "name": row["full_name"] or row["name"] or (row["email"].split("@")[0] if row["email"] else "User"),
            "full_name": row["full_name"] or row["name"] or (row["email"].split("@")[0] if row["email"] else "User"),
            "role": row["role"],
            "phone": row["phone"] or "",
            "age": row["age"],
            "date_of_birth": row["date_of_birth"].isoformat() if hasattr(row["date_of_birth"], "isoformat") else row["date_of_birth"],
            "bank_name": row["bank_name"] or "",
            "account_holder_name": row["account_holder_name"] or "",
            "created_at": _serialize_timestamp(row["created_at"]),
            "active_loans_count": int(row["active_loans_count"] or 0),
            "total_loans_count": int(row["total_loans_count"] or 0),
            "recovery_questions_count": int(row["recovery_questions_count"] or 0),
        }
        for row in rows
    ]
    return jsonify({"users": users})


@app.delete("/api/admin/users/<int:target_user_id>")
def admin_delete_user(target_user_id: int):
    admin_user, error = require_role("admin")
    if error:
        return error
    if admin_user["id"] == target_user_id:
        return jsonify({"error": "Cannot delete the currently logged-in admin account."}), 400

    cascade = request.args.get("cascade", "false").strip().lower() == "true"
    try:
        with db() as conn:
            target = conn.execute("SELECT id, email FROM users WHERE id=%s", (target_user_id,)).fetchone()
            if not target:
                return jsonify({"error": "User not found."}), 404

            deleted_loans = 0
            if cascade:
                removed = conn.execute("DELETE FROM loans WHERE user_id=%s RETURNING id", (target_user_id,)).fetchall()
                deleted_loans = len(removed)

            conn.execute("DELETE FROM users WHERE id=%s", (target_user_id,))
            return jsonify({
                "message": "User deleted.",
                "deleted_user_id": target_user_id,
                "deleted_loans_count": deleted_loans,
                "cascade": cascade,
            })
    except pg_errors.ForeignKeyViolation:
        return jsonify({
            "error": "Cannot delete user because linked loan records exist (ON DELETE RESTRICT). Pass ?cascade=true to remove loans in the same transaction.",
            "sqlstate": "23503",
        }), 409


@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def serve_react(path):
    if FRONTEND_DIST.exists():
        file_path = FRONTEND_DIST / path
        if path and file_path.exists():
            return send_from_directory(FRONTEND_DIST, path)
        return send_from_directory(FRONTEND_DIST, "index.html")
    return jsonify({
        "message": "SmartLoan AI API is running.",
        "frontend": "Build the React app from ./frontend with npm run build, then serve it from Flask on port 5000.",
    })


if __name__ == "__main__":
    init_db()
    debug_enabled = False if IS_PRODUCTION else os.getenv("FLASK_DEBUG", "false").strip().lower() == "true"
    app.run(debug=debug_enabled, host="0.0.0.0", port=int(os.getenv("PORT", "5001")))
