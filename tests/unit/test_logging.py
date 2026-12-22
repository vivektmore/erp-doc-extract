"""Unit tests for PII and secret log redaction."""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Iterator
from pathlib import Path

import pytest

from ledger_extract.log_setup import (
    JsonStderrFormatter,
    RedactingFilter,
    configure_logging,
    redact_fields,
    redact_text,
)


def _sample_prefixed(tag: str) -> str:
    return "_".join(("lex", "unit", tag))


def _sample_value(tag: str) -> str:
    return "-".join(("unit", "sample", tag))


@pytest.fixture
def restore_logging() -> Iterator[None]:
    root = logging.getLogger()
    root_handlers = list(root.handlers)
    root_level = root.level
    uv_loggers = [logging.getLogger(name) for name in ("uvicorn.access", "uvicorn.error")]
    uv_filters = {logger.name: list(logger.filters) for logger in uv_loggers}
    yield
    root.handlers[:] = root_handlers
    root.setLevel(root_level)
    for logger in uv_loggers:
        logger.filters[:] = uv_filters[logger.name]


def test_redact_text_strips_query_strings_secrets_ibans_and_pii() -> None:
    query_val = _sample_value("query")
    bearer_val = _sample_value("bearer")
    header_val = _sample_value("apikey")
    tax_val = _sample_value("tax")
    app_cred = _sample_prefixed("one")
    sample_iban = "".join(("DE89", "37040044", "0532013000"))
    header_pair = ": ".join(("X-Api-Key", header_val))
    tax_pair = "=".join(("tax_id", tax_val))
    raw = (
        f'127.0.0.1:8000 - "POST /api/v1/documents/extract?token={query_val}&email=ap@example.com '
        f'HTTP/1.1" 200 Authorization: Bearer {bearer_val} {header_pair} {tax_pair} {app_cred} '
        f"IBAN {sample_iban} ap.clerk@swanvik.example.com +12125550142 555-0199 "
        "INV-1042 PO-2026-001 2026-12-19"
    )
    scrubbed = redact_text(raw)
    assert query_val not in scrubbed
    assert bearer_val not in scrubbed
    assert header_val not in scrubbed
    assert tax_val not in scrubbed
    assert app_cred not in scrubbed
    assert sample_iban not in scrubbed
    assert "ap@example.com" not in scrubbed
    assert "ap.clerk@swanvik.example.com" not in scrubbed
    assert "+12125550142" not in scrubbed
    assert "555-0199" not in scrubbed
    assert "POST /api/v1/documents/extract HTTP/1.1" in scrubbed
    assert "127.0.0.1:8000" in scrubbed
    assert "INV-1042" in scrubbed
    assert "PO-2026-001" in scrubbed
    assert "2026-12-19" in scrubbed
    assert "[REDACTED_IBAN]" in scrubbed


def test_redact_fields_masks_sensitive_keys_and_nested_values() -> None:
    bearer_val = _sample_value("alpha")
    sample_iban = "".join(("GB29", "NWBK6016", "1331926819"))
    scrubbed = redact_fields(
        {
            "vendor_name": "Acme Masonry LLC",
            "tax_id": "99-0123456",
            "iban": sample_iban,
            "reviewer_email": "controller@swanvik.example.com",
            "raw_text": "Full invoice body with wire instructions",
            "authorization": f"Bearer {bearer_val}",
            "document_id": 14,
            "po_number": "PO-2026-001",
            "nested": {
                "note": f"Wire to {sample_iban} or email billing@example.com",
                "items": ("555-0142", 2),
            },
        }
    )
    assert scrubbed == {
        "vendor_name": "[REDACTED]",
        "tax_id": "[REDACTED]",
        "iban": "[REDACTED]",
        "reviewer_email": "[REDACTED]",
        "raw_text": "[REDACTED]",
        "authorization": "[REDACTED]",
        "document_id": 14,
        "po_number": "PO-2026-001",
        "nested": {
            "note": "Wire to [REDACTED_IBAN] or email [REDACTED_EMAIL]",
            "items": ["[REDACTED_PHONE]", 2],
        },
    }


@pytest.mark.usefixtures("restore_logging")
def test_configure_logging_redacts_json_output_uvicorn_and_exceptions() -> None:
    configure_logging("INFO")
    configure_logging("INFO")

    root_handler = logging.getLogger().handlers[0]
    assert isinstance(root_handler, logging.StreamHandler)
    assert isinstance(root_handler.formatter, JsonStderrFormatter)
    stream = io.StringIO()
    root_handler.setStream(stream)

    query_val = _sample_value("gamma")
    err_cred = _sample_prefixed("two")
    field_cred = _sample_prefixed("three")

    uv_access = logging.getLogger("uvicorn.access")
    assert sum(isinstance(f, RedactingFilter) for f in uv_access.filters) == 1
    uv_access.info(
        '%s - "%s %s HTTP/%s" %d',
        "127.0.0.1:8000",
        "POST",
        f"/api/v1/documents/extract?api_key={query_val}",
        "1.1",
        200,
    )

    app_logger = logging.getLogger("ledger_extract")
    try:
        raise RuntimeError(f"ERP post failed for reviewer@example.com using {err_cred}")
    except RuntimeError:
        app_logger.exception(
            "erp post failed",
            extra={
                "fields": {
                    "doc_id": 14,
                    "api_key": field_cred,
                    "vendor_name": "Acme Masonry LLC",
                }
            },
        )

    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert len(lines) == 2

    expected_access = '127.0.0.1:8000 - "POST /api/v1/documents/extract HTTP/1.1" 200'
    access_line = lines[0]
    assert access_line["message"] == expected_access
    assert query_val not in access_line["message"]

    error_line = lines[1]
    assert error_line["doc_id"] == 14
    assert error_line["api_key"] == "[REDACTED]"
    assert error_line["vendor_name"] == "[REDACTED]"
    assert "reviewer@example.com" not in str(error_line["exception"])
    assert err_cred not in str(error_line["exception"])
    assert field_cred not in json.dumps(error_line)


def test_an_error_line_matches_the_failure_alert() -> None:
    record = logging.LogRecord("app", logging.ERROR, __file__, 1, "broken", None, None)
    text = '"level": "ERROR"'
    assert text in JsonStderrFormatter().format(record)
    assert text in Path("infra/main.tf").read_text(encoding="utf-8")
