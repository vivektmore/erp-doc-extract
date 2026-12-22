"""Uploads, extraction failures and ERP failures through the HTTP API."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from ledger_extract.api import create_app
from ledger_extract.config import Settings
from ledger_extract.errors import ProviderError
from ledger_extract.extractors import FakeExtractor
from ledger_extract.log_setup import JsonStderrFormatter
from ledger_extract.models import ExtractedDocumentRecord, ExtractionResult
from ledger_extract.ocr import OcrWord, ScannedText

PNG = b"\x89PNG\r\n\x1a\n"
INVOICE = (
    "Document Type: invoice\nVendor: Redwood Timber Supply\nInvoice Number: UP-1\n"
    "PO Reference: PO-SB-1001\nIssue Date: 2026-12-12\n"
    "Subtotal: $100.00\nTax: $8.00\nTotal: $108.00"
)
HEADERS = {"X-API-Key": "test-api-key"}


class StubReader:
    def __init__(self, text: str = INVOICE) -> None:
        self.text = text
        self.calls = 0

    def read(self, data: bytes) -> ScannedText:
        self.calls += 1
        return ScannedText(self.text, pages=1)


class BrokenExtractor:
    model_name = "broken"

    def extract(
        self, filename: str, content_text: str, words: Sequence[OcrWord] = ()
    ) -> ExtractionResult:
        raise ProviderError("model is down")


class BrokenERP:
    def post_document(self, session: Session, doc: ExtractedDocumentRecord) -> str:
        raise ProviderError("ERP is down")


def test_upload_is_read_once_and_posted(
    session_factory: sessionmaker[Session], settings: Settings
) -> None:
    reader = StubReader()
    client = TestClient(
        create_app(settings=settings, session_factory=session_factory, reader=reader)
    )
    url = "/api/v1/documents/upload?filename=a.png"
    assert client.get("/health").json()["file_upload"] is True
    assert client.post(url, content=PNG).status_code == 401

    first = client.post(url, content=PNG, headers=HEADERS).json()
    again = client.post(url, content=PNG, headers=HEADERS).json()
    assert first["status"] == "posted"
    assert first["cost_usd"] == pytest.approx(0.0015)
    assert again["document_id"] == first["document_id"]
    assert reader.calls == 1

    detail = client.get(f"/api/v1/documents/{first['document_id']}", headers=HEADERS).json()
    assert detail["source_text"] == INVOICE
    assert client.get("/api/v1/documents/999", headers=HEADERS).status_code == 404
    orders = client.get("/api/v1/purchase-orders", headers=HEADERS).json()["purchase_orders"]
    assert orders[0]["billed_to_date"] == "108.00"


def test_upload_refuses_other_files_large_files_and_missing_ocr(
    session_factory: sessionmaker[Session], settings: Settings
) -> None:
    url = "/api/v1/documents/upload?filename=a.pdf"
    client = TestClient(
        create_app(settings=settings, session_factory=session_factory, reader=StubReader())
    )
    assert client.post(url, content=b"MZ", headers=HEADERS).status_code == 422
    big = PNG + b"0" * (4 * 1024 * 1024)
    assert client.post(url, content=big, headers=HEADERS).status_code == 413

    without_ocr = TestClient(create_app(settings=settings, session_factory=session_factory))
    refused = without_ocr.post(url, content=PNG, headers=HEADERS)
    assert refused.status_code == 422
    assert "Document Intelligence" in refused.json()["detail"]


def test_failed_extraction_waits_for_a_person_who_can_type_the_fields(
    session_factory: sessionmaker[Session],
    settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = TestClient(
        create_app(settings=settings, session_factory=session_factory, extractor=BrokenExtractor())
    )
    body = {"source_id": "f-1", "filename": "a.txt", "content_text": INVOICE}
    doc = client.post("/api/v1/documents/extract", json=body, headers=HEADERS).json()
    assert (doc["status"], doc["review_reasons"]) == ("needs_review", ["extraction_failed"])

    url = f"/api/v1/documents/{doc['document_id']}/review"
    reviewer = {"reviewer_email": "ap@swanvik.example.com"}
    empty = client.post(url, json=reviewer, headers=HEADERS)
    assert empty.status_code == 422
    fields = {
        "vendor_name": "Redwood Timber Supply",
        "document_number": "UP-9",
        "issue_date": "2026-12-12",
        "subtotal_amount": "100.00",
        "tax_amount": "8.00",
        "total_amount": "108.00",
    }
    approved = client.post(url, json={**reviewer, **fields}, headers=HEADERS)
    assert approved.json()["status"] == "posted"
    # The failure alert in infra/main.tf searches the log for this text.
    lines = "\n".join(JsonStderrFormatter().format(record) for record in caplog.records)
    alert = Path("infra/main.tf").read_text(encoding="utf-8")
    assert '"message": "extraction failed' in lines
    assert '"message": "extraction failed' in alert


def test_erp_failure_keeps_the_document_and_posts_nothing(
    session_factory: sessionmaker[Session],
    settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = TestClient(
        create_app(settings=settings, session_factory=session_factory, erp=BrokenERP())
    )
    body = {"source_id": "e-1", "filename": "a.txt", "content_text": INVOICE}
    doc = client.post("/api/v1/documents/extract", json=body, headers=HEADERS).json()
    assert (doc["status"], doc["review_reasons"]) == ("needs_review", ["erp_post_failed"])

    retry = client.post(
        f"/api/v1/documents/{doc['document_id']}/review",
        json={"reviewer_email": "ap@swanvik.example.com"},
        headers=HEADERS,
    )
    assert retry.status_code == 502
    listed = client.get("/api/v1/documents", headers=HEADERS).json()["documents"]
    assert listed[0]["status"] == "needs_review"
    # The failure alert in infra/main.tf searches the log for these texts.
    lines = "\n".join(JsonStderrFormatter().format(record) for record in caplog.records)
    alert = Path("infra/main.tf").read_text(encoding="utf-8")
    for text in ('"message": "ERP post failed', '"message": "provider error'):
        assert text in lines
        assert text in alert


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        (INVOICE.replace("PO Reference", "Our ref"), "po_reference_missed"),
        (
            INVOICE.replace("PO Reference: PO-SB-1001\n", "")
            .replace("100.00", "9000.00")
            .replace("108.00", "9008.00"),
            "no_po_over_limit",
        ),
        (INVOICE + "\nCurrency: EUR", "currency_mismatch"),
        (INVOICE.replace("Issue Date: 2026-12-12\n", ""), "missing_issue_date"),
    ],
)
def test_invoices_that_slip_past_the_po_need_review(
    session_factory: sessionmaker[Session], settings: Settings, text: str, reason: str
) -> None:
    client = TestClient(
        create_app(settings=settings, session_factory=session_factory, extractor=FakeExtractor())
    )
    body = {"source_id": reason, "filename": "a.txt", "content_text": text}
    doc = client.post("/api/v1/documents/extract", json=body, headers=HEADERS).json()
    assert doc["status"] == "needs_review"
    assert any(r.startswith(reason) for r in doc["review_reasons"])
