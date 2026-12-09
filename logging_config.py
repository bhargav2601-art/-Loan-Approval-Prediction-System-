from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from flask import Flask, g, has_request_context, request, session

BASE_DIR = Path(__file__).resolve().parent

_SECRET_URL_RE = re.compile(r"(postgres(?:ql)?://[^:/\s]+:)([^@/\s]+)(@)", re.IGNORECASE)
_SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "current_password",
    "new_password",
    "confirm_password",
    "app_secret",
    "secret",
    "token",
    "reset_token",
    "token_hash",
    "answer",
    "answer_hash",
    "otp",
    "cookie",
    "authorization",
    "income",
    "credit_score",
    "loan_amount",
    "existing_loans",
    "previous_loan_amount",
    "monthly_emi",
}
_VALID_REQ_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def redact_text(value: str) -> str:
    """Mask embedded database passwords in connection strings."""
    return _SECRET_URL_RE.sub(r"\1***\3", value)


def sanitize_mapping(data: dict[str, Any] | None) -> dict[str, Any]:
    """Return a shallow-redacted copy of a dict suitable for logging."""
    if not data:
        return {}
    clean: dict[str, Any] = {}
    for key, value in data.items():
        lowered = str(key).lower()
        if lowered in _SENSITIVE_KEYS or any(tok in lowered for tok in ("password", "secret", "token", "otp")):
            clean[key] = "***REDACTED***"
        elif isinstance(value, dict):
            clean[key] = sanitize_mapping(value)
        elif isinstance(value, str):
            clean[key] = redact_text(value)
        else:
            clean[key] = value
    return clean


def get_request_id() -> str:
    """Return the active request correlation ID or '-' outside a request."""
    if has_request_context():
        return getattr(g, "request_id", "-")
    return "-"


class RequestContextFilter(logging.Filter):
    """Attach HTTP request correlation context to every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        if has_request_context():
            record.request_id = getattr(g, "request_id", "-")
            record.method = request.method
            record.path = request.path
            record.user_id = session.get("user_id")
            record.remote_addr = request.headers.get("X-Forwarded-For", request.remote_addr or "-")
        else:
            record.request_id = getattr(record, "request_id", "-")
            record.method = getattr(record, "method", "-")
            record.path = getattr(record, "path", "-")
            record.user_id = getattr(record, "user_id", None)
            record.remote_addr = getattr(record, "remote_addr", "-")
        return True


class JsonFormatter(logging.Formatter):
    """Emit structured JSON log lines with safe extra fields and tracebacks."""

    _RESERVED = {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "taskName",
        "request_id",
        "method",
        "path",
        "user_id",
        "remote_addr",
    }

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
            "request_id": getattr(record, "request_id", "-"),
        }
        if getattr(record, "method", "-") != "-":
            payload["method"] = record.method
            payload["path"] = record.path
        if getattr(record, "user_id", None) is not None:
            payload["user_id"] = record.user_id

        extras = {
            k: v
            for k, v in record.__dict__.items()
            if k not in self._RESERVED and not k.startswith("_")
        }
        if extras:
            payload["context"] = sanitize_mapping(extras)

        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


class PlainFormatter(logging.Formatter):
    """Human-readable formatter for local terminal debugging."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        req_id = getattr(record, "request_id", "-")
        base = f"[{ts}] {record.levelname:<8} [req={req_id}] {record.name}: {redact_text(record.getMessage())}"
        if record.exc_info:
            return f"{base}\n{redact_text(self.formatException(record.exc_info))}"
        return base


def configure_logging(app: Flask | None = None, is_production: bool = False) -> logging.Logger:
    """Configure centralized JSON/text logging for SmartLoan AI and its database layer."""
    level_name = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    level = getattr(logging, level_name, logging.INFO)
    log_format = os.getenv("LOG_FORMAT", "json").strip().lower()
    log_file = os.getenv("LOG_FILE", "logs/app.log").strip()

    formatter: logging.Formatter = (
        PlainFormatter() if (log_format == "text" and not is_production) else JsonFormatter()
    )
    context_filter = RequestContextFilter()

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setLevel(level)
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(context_filter)

    handlers: list[logging.Handler] = [stream_handler]

    if log_file:
        log_path = Path(log_file)
        if not log_path.is_absolute():
            log_path = BASE_DIR / log_path
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(JsonFormatter())
        file_handler.addFilter(context_filter)
        handlers.append(file_handler)

    for logger_name in ("smartloan", "smartloan.db", "smartloan.http"):
        target = logging.getLogger(logger_name)
        target.setLevel(level)
        target.handlers.clear()
        for handler in handlers:
            target.addHandler(handler)
        target.propagate = False

    if app is not None:
        app.logger.setLevel(level)
        app.logger.handlers.clear()
        for handler in handlers:
            app.logger.addHandler(handler)
        app.logger.propagate = False

    logging.getLogger("werkzeug").setLevel(logging.WARNING if is_production else logging.INFO)
    return logging.getLogger("smartloan")


def register_request_logging(app: Flask) -> None:
    """Attach correlation ID generation and request/response duration logging."""
    http_logger = logging.getLogger("smartloan.http")

    @app.before_request
    def _attach_request_context() -> None:
        incoming = (request.headers.get("X-Request-ID") or "").strip()
        if incoming and _VALID_REQ_ID_RE.match(incoming):
            g.request_id = incoming
        else:
            g.request_id = f"req_{uuid.uuid4().hex[:12]}"
        g.request_start = time.perf_counter()
        if request.path.startswith("/api/"):
            http_logger.debug(
                "Incoming request",
                extra={"event": "http_request_start", "query_keys": list(request.args.keys())},
            )

    @app.after_request
    def _log_response(response):
        req_id = getattr(g, "request_id", f"req_{uuid.uuid4().hex[:12]}")
        response.headers["X-Request-ID"] = req_id
        start = getattr(g, "request_start", None)
        duration_ms = round((time.perf_counter() - start) * 1000, 2) if start is not None else None

        if request.path.startswith("/api/") or request.path in {
            "/predict",
            "/login",
            "/register",
            "/send_otp",
            "/verify_otp",
            "/history",
            "/user-loans",
            "/admin-data",
            "/chat",
        }:
            if response.status_code >= 500:
                log_fn = http_logger.error
            elif response.status_code >= 400:
                log_fn = http_logger.warning
            else:
                log_fn = http_logger.info

            log_fn(
                "%s %s -> %s (%.2fms)",
                request.method,
                request.path,
                response.status_code,
                duration_ms or 0.0,
                extra={
                    "event": "http_request_end",
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                },
            )
        return response
