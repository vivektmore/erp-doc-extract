"""Azure Document Intelligence reader: turns a scan or PDF into text with word confidences."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from ledger_extract.config import Settings
from ledger_extract.errors import ProviderError
from ledger_extract.http_retry import request_with_retry

API_VERSION = "2024-11-30"
MAX_PAGES = 5
POLL_SECONDS = 0.5
TIME_BUDGET_SECONDS = 45.0

_SIGNATURES = (b"%PDF-", b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")


@dataclass(frozen=True)
class OcrWord:
    text: str
    confidence: float


@dataclass(frozen=True)
class ScannedText:
    text: str
    words: list[OcrWord] = field(default_factory=list)
    pages: int = 0


def is_supported_file(data: bytes) -> bool:
    """PDF, PNG or JPEG, judged by the content and not by the file name."""
    return data.startswith(_SIGNATURES)


class DocumentReader(Protocol):
    def read(self, data: bytes) -> ScannedText: ...


class AzureDocumentReader:
    """Document Intelligence `prebuilt-read` model."""

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self._url = (
            f"{settings.azure_docintel_endpoint.rstrip('/')}/documentintelligence/documentModels/"
            f"prebuilt-read:analyze?api-version={API_VERSION}&pages=1-{MAX_PAGES}"
        )
        self._headers = {
            "Ocp-Apim-Subscription-Key": settings.azure_docintel_api_key.get_secret_value()
        }
        self._client = client or httpx.Client(timeout=30.0)

    def read(self, data: bytes) -> ScannedText:
        deadline = time.monotonic() + TIME_BUDGET_SECONDS
        try:
            started = request_with_retry(
                self._client,
                "POST",
                self._url,
                headers={**self._headers, "Content-Type": "application/octet-stream"},
                content=data,
            )
            operation = started.headers["operation-location"]
            while True:
                body = request_with_retry(
                    self._client, "GET", operation, headers=self._headers
                ).json()
                if body["status"] == "succeeded":
                    break
                if body["status"] == "failed" or time.monotonic() > deadline:
                    raise ProviderError("Document Intelligence could not read the file")
                time.sleep(POLL_SECONDS)
            result = body["analyzeResult"]
            pages = result["pages"]
            words = [
                OcrWord(str(w["content"]), float(w["confidence"]))
                for page in pages
                for w in page.get("words", [])
            ]
            return ScannedText(text=str(result["content"]), words=words, pages=len(pages))
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise ProviderError(f"Document Intelligence request failed: {exc}") from exc


def build_document_reader(settings: Settings) -> DocumentReader | None:
    """None when no OCR service is configured; uploads are then refused with a clear message."""
    if settings.azure_docintel_endpoint and settings.azure_docintel_api_key.get_secret_value():
        return AzureDocumentReader(settings)
    return None
