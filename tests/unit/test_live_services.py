"""OCR, model and QuickBooks clients against a fake HTTP transport."""

from __future__ import annotations

import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from ledger_extract import http_retry
from ledger_extract.config import Settings
from ledger_extract.db import session_scope
from ledger_extract.erp_connector import QuickBooksOnlineConnector
from ledger_extract.errors import ProviderError
from ledger_extract.extractors import (
    AzureOpenAIExtractor,
    OllamaExtractor,
    field_confidence,
    parse_model_fields,
)
from ledger_extract.models import ExtractedDocumentRecord
from ledger_extract.ocr import AzureDocumentReader, OcrWord, is_supported_file

TEXT = "Apex Concrete Mix\nBill number: AC-2291\nOrder ref: PO-SB-1002\nAmount payable $4,914.00"


def model_fields(**changes: Any) -> dict[str, Any]:
    return {
        "document_type": "invoice",
        "vendor_name": "Apex Concrete Mix",
        "document_number": "AC-2291",
        "po_number": "PO-SB-1002",
        "issue_date": "2026-12-16",
        "due_date": None,
        "currency": "USD",
        "subtotal_amount": "4914.00",
        "tax_amount": "0.00",
        "total_amount": "$4,914.00",
        "line_items": [
            {"description": "Concrete", "quantity": "", "unit_price": "135.00", "amount": "4914.00"}
        ],
        "unclear_fields": [],
        **changes,
    }


def client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http_retry.request_with_retry.retry, "sleep", lambda _: None)  # type: ignore[attr-defined]
    monkeypatch.setattr("ledger_extract.ocr.POLL_SECONDS", 0)


def azure_settings() -> Settings:
    return Settings(
        extractor_provider="azure",
        azure_openai_endpoint="https://ai.example.com",
        azure_openai_api_key="key",
        azure_openai_reasoning_effort="none",
        azure_docintel_endpoint="https://ocr.example.com",
        azure_docintel_api_key="key",
        input_cost_per_million=1,
        output_cost_per_million=5,
    )


def test_azure_extractor_retries_throttling_and_reports_cost() -> None:
    calls: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "1"})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps(model_fields())}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 200},
            },
        )

    result = AzureOpenAIExtractor(azure_settings(), client(handler)).extract("a.png", TEXT)
    assert len(calls) == 2
    assert calls[1]["response_format"]["json_schema"]["strict"] is True
    assert calls[1]["reasoning_effort"] == "none"
    assert result.total_amount == Decimal("4914.00")
    assert result.line_items[0].quantity == 0
    assert result.cost_usd == pytest.approx(0.002)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(400, json={"error": {"code": "content_filter"}}),
        httpx.Response(200, json={"choices": [{"message": {"content": None}}]}),
        httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}]}),
    ],
)
def test_refused_or_malformed_replies_become_provider_errors(response: httpx.Response) -> None:
    with pytest.raises(ProviderError):
        AzureOpenAIExtractor(azure_settings(), client(lambda _: response)).extract("a.png", TEXT)


def test_ollama_extractor_uses_the_same_schema() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "properties" in json.loads(request.content)["format"]
        return httpx.Response(200, json={"message": {"content": json.dumps(model_fields())}})

    result = OllamaExtractor(Settings(), client(handler)).extract("a.png", TEXT)
    assert result.vendor_name == "Apex Concrete Mix"

    with pytest.raises(ProviderError):
        OllamaExtractor(Settings(), client(lambda _: httpx.Response(404))).extract("a", TEXT)


def test_confidence_is_measured_from_the_document_not_reported_by_the_model() -> None:
    words = [OcrWord("AC-2291", 0.97), OcrWord("$4,914.00", 0.61), OcrWord("Apex", 0.99)]
    assert field_confidence("AC-2291", TEXT, words) == 0.97
    assert field_confidence(Decimal("4914.00"), TEXT, words) == 0.61
    assert field_confidence("Invented Vendor", TEXT, words) == 0.0
    assert field_confidence(Decimal("100.00"), TEXT, words) == 0.0
    assert field_confidence("", TEXT, words) == 0.0
    assert field_confidence("Apex Concrete Mix", TEXT, []) == 1.0

    raw = json.dumps(model_fields(unclear_fields=["issue_date", "vendor_name", "made_up"]))
    scores = parse_model_fields(raw, TEXT).field_confidences
    assert scores["issue_date"] == scores["vendor_name"] == 0.5
    assert "made_up" not in scores


def test_document_reader_polls_until_the_text_is_ready() -> None:
    statuses = iter(["running", "succeeded"])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, headers={"operation-location": "https://ocr.example.com/op"})
        page = {"words": [{"content": "Apex", "confidence": 0.9}]}
        return httpx.Response(
            200,
            json={
                "status": next(statuses),
                "analyzeResult": {"content": "Apex", "pages": [page]},
            },
        )

    scanned = AzureDocumentReader(azure_settings(), client(handler)).read(b"%PDF-1.7")
    assert (scanned.text, scanned.pages) == ("Apex", 1)
    assert scanned.words == [OcrWord("Apex", 0.9)]


@pytest.mark.parametrize("second", [{"status": "failed"}, {"unexpected": True}])
def test_document_reader_failures_become_provider_errors(second: dict[str, Any]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(202, headers={"operation-location": "https://ocr.example.com/op"})
        return httpx.Response(200, json=second)

    with pytest.raises(ProviderError):
        AzureDocumentReader(azure_settings(), client(handler)).read(b"%PDF-1.7")


def test_only_pdf_png_and_jpeg_content_is_accepted() -> None:
    assert is_supported_file(b"%PDF-1.7")
    assert is_supported_file(b"\x89PNG\r\n\x1a\n...")
    assert not is_supported_file(b"MZ executable named invoice.pdf")


def _document(document_type: str = "invoice") -> ExtractedDocumentRecord:
    return ExtractedDocumentRecord(
        document_type=document_type,
        vendor_name="O'Neil Supply",
        document_number="ON-1",
        issue_date="2026-12-16",
        total_amount=Decimal("120.50"),
    )


def test_quickbooks_bill_names_the_vendor_and_repeats_safely(
    session_factory: sessionmaker[Session],
) -> None:
    posts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            assert "O\\'Neil" in request.url.params["query"]
            return httpx.Response(200, json={"QueryResponse": {"Vendor": [{"Id": "56"}]}})
        posts.append(request)
        return httpx.Response(200, json={"Bill": {"Id": "145"}})

    settings = Settings(
        erp_backend="quickbooks",
        qbo_realm_id="1",
        qbo_access_token="t",
        qbo_expense_account_id="7",
    )
    erp = QuickBooksOnlineConnector(settings, client(handler))
    with session_scope(session_factory) as session:
        assert erp.post_document(session, _document()) == "QBO-BILL-145"
        erp.post_document(session, _document())
        with pytest.raises(ProviderError):
            erp.post_document(session, _document("purchase_order"))
    bill = json.loads(posts[0].content)
    assert bill["VendorRef"] == {"value": "56"}
    assert bill["Line"][0]["AccountBasedExpenseLineDetail"]["AccountRef"] == {"value": "7"}
    assert posts[0].url.params["requestid"] == posts[1].url.params["requestid"]


def test_quickbooks_unknown_vendor_is_a_provider_error(
    session_factory: sessionmaker[Session],
) -> None:
    erp = QuickBooksOnlineConnector(
        Settings(), client(lambda _: httpx.Response(200, json={"QueryResponse": {}}))
    )
    with session_scope(session_factory) as session, pytest.raises(ProviderError, match="vendor"):
        erp.post_document(session, _document())
