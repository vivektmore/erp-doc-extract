"""Structured JSON logging setup with lightweight PII and secret redaction."""

from __future__ import annotations

import json
import logging
import re
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

_REDACTED = "[REDACTED]"
_SENSITIVE_FIELD_KEYS = {
    "account_number",
    "api_key",
    "authorization",
    "bank_account",
    "body",
    "content_text",
    "email",
    "iban",
    "password",
    "phone",
    "phone_number",
    "raw_text",
    "reviewer_email",
    "routing_number",
    "secret",
    "tax_id",
    "token",
    "vendor_name",
    "x-api-key",
}
_QUERY_PATTERN = re.compile(r"(/[^\s\"'?#]*)\?[^\s\"'#]+")
_AUTH_SCHEME_PATTERN = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]+")
_SENSITIVE_KV_PATTERN = re.compile(
    r"(?i)\b(authorization|x-api-key|api[_-]?key|password|secret|"
    r"tax[_-]?id|iban|account[_-]?number)(\s*[:=]\s*)"
    r"(?!bearer\b|basic\b)[^\s,;\"']+"
)
_KEY_PATTERN = re.compile(r"\blex_[A-Za-z0-9_-]+")
_IBAN_PATTERN = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_PATTERN = re.compile(
    r"(?<![\d.])"
    r"(?:\+\d{7,15}"
    r"|(?:\+\d{1,3}[\s.-]?)?(?:\(\d{3}\)[\s.-]?|\d{3}[\s.-])\d{3}[\s.-]\d{4}"
    r"|\+\d{1,3}(?:[\s-]\d{2,4}){2,4}"
    r"|\b\d{3}-\d{4}\b)"
    r"(?![\d.])"
)


def redact_text(text: str) -> str:
    """Strip URL query strings and mask secrets, IBANs, emails, and phone numbers."""
    text = _QUERY_PATTERN.sub(r"\1", text)
    text = _AUTH_SCHEME_PATTERN.sub(rf"\1 {_REDACTED}", text)
    text = _SENSITIVE_KV_PATTERN.sub(rf"\1\2{_REDACTED}", text)
    text = _KEY_PATTERN.sub("[REDACTED_KEY]", text)
    text = _IBAN_PATTERN.sub("[REDACTED_IBAN]", text)
    text = _EMAIL_PATTERN.sub("[REDACTED_EMAIL]", text)
    return _PHONE_PATTERN.sub("[REDACTED_PHONE]", text)


def _redact_value(value: object) -> object:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return redact_fields(value)
    if isinstance(value, list | tuple):
        return [_redact_value(item) for item in value]
    return value


def _redact_field(name: str, value: object) -> object:
    if name.lower() in _SENSITIVE_FIELD_KEYS:
        return _REDACTED
    return _redact_value(value)


def redact_fields(fields: Mapping[Any, object]) -> dict[str, object]:
    """Recursively mask sensitive keys and PII/secret patterns in structured log fields."""
    return {str(key): _redact_field(str(key), value) for key, value in fields.items()}


class RedactingFilter(logging.Filter):
    """Scrub URL query strings, secrets, and PII from log records before emission."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact_text(record.getMessage())
        record.args = None
        fields = record.__dict__.get("fields")
        if isinstance(fields, Mapping):
            record.__dict__["fields"] = redact_fields(fields)
        return True


class JsonStderrFormatter(logging.Formatter):
    """JSON stderr formatter with defense-in-depth scrubbing of messages, fields, and traces."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
        }
        fields = record.__dict__.get("fields")
        if isinstance(fields, Mapping):
            payload.update(redact_fields(fields))
        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure JSON stderr logging with PII and secret redaction."""
    handler = logging.StreamHandler(sys.stderr)
    handler.addFilter(RedactingFilter())
    handler.setFormatter(JsonStderrFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    for name in ("uvicorn.access", "uvicorn.error"):
        uv_logger = logging.getLogger(name)
        if not any(isinstance(f, RedactingFilter) for f in uv_logger.filters):
            uv_logger.addFilter(RedactingFilter())
