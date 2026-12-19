"""Pluggable OCR + LLM document extractors (Fake, Azure DocIntel + OpenAI, Ollama)."""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from typing import Protocol

import httpx

from ledger_extract.config import Settings
from ledger_extract.errors import ProviderError
from ledger_extract.models import DocumentType, ExtractionResult, LineItem

_FIELD_RE = re.compile(r"^([A-Za-z0-9 _/-]+):\s*(.+)$", re.MULTILINE)
_LINE_ITEM_RE = re.compile(
    r"^-\s*(.+?)\s*\|\s*qty\s*=\s*([0-9.]+)\s*\|\s*unit\s*=\s*\$?([0-9,.]+)\s*"
    r"\|\s*amount\s*=\s*\$?([0-9,.]+)$",
    re.IGNORECASE | re.MULTILINE,
)


def _to_decimal(raw: str | None, default: Decimal = Decimal("0.00")) -> Decimal:
    if not raw:
        return default
    cleaned = re.sub(r"[^0-9.-]", "", raw)
    if not cleaned:
        return default
    try:
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except InvalidOperation:
        return default


class DocumentExtractor(Protocol):
    model_name: str

    def extract(self, filename: str, content_text: str) -> ExtractionResult: ...


class FakeExtractor:
    """Deterministic zero-key extractor for offline tests, evals, and local runs."""

    model_name = "fake-docintel-v1"

    def extract(self, filename: str, content_text: str) -> ExtractionResult:
        fields: dict[str, str] = {}
        for match in _FIELD_RE.finditer(content_text):
            key = match.group(1).strip().lower()
            fields[key] = match.group(2).strip()

        lower_all = f"{filename} {content_text}".lower()
        doc_type: DocumentType = "invoice"
        if "claim" in lower_all or fields.get("document type", "").lower() == "claim":
            doc_type = "claim"
        elif "purchase order" in lower_all or fields.get("document type", "").lower() in {
            "po",
            "purchase_order",
        }:
            doc_type = "purchase_order"

        vendor = fields.get("vendor") or fields.get("contractor") or "Unknown Vendor"
        doc_num = (
            fields.get("invoice number")
            or fields.get("po number")
            or fields.get("claim number")
            or fields.get("document number")
            or "UNKNOWN"
        )
        po_num = fields.get("po reference") or fields.get("po") or None
        if doc_type == "purchase_order":
            po_num = None

        issue_date = fields.get("issue date") or fields.get("date") or "2026-12-15"
        due_date = fields.get("due date") or None
        currency = fields.get("currency", "USD").upper()[:8]

        line_items: list[LineItem] = []
        for lm in _LINE_ITEM_RE.finditer(content_text):
            line_items.append(
                LineItem(
                    description=lm.group(1).strip(),
                    quantity=Decimal(lm.group(2)),
                    unit_price=_to_decimal(lm.group(3)),
                    amount=_to_decimal(lm.group(4)),
                )
            )

        subtotal = _to_decimal(fields.get("subtotal"))
        tax = _to_decimal(fields.get("tax"))
        total = _to_decimal(fields.get("total") or fields.get("total usd"))
        if subtotal == Decimal("0.00") and line_items:
            subtotal = sum((li.amount for li in line_items), Decimal("0.00"))
        if total == Decimal("0.00"):
            total = subtotal + tax

        is_low_conf = "low_confidence" in lower_all or "blurry scan" in lower_all
        base_conf = 0.96
        confidences: dict[str, float] = {
            "vendor_name": 0.62 if (is_low_conf or vendor == "Unknown Vendor") else base_conf,
            "document_number": 0.58 if doc_num == "UNKNOWN" else base_conf,
            "issue_date": base_conf,
            "subtotal_amount": 0.71 if is_low_conf else base_conf,
            "tax_amount": base_conf,
            "total_amount": 0.68 if is_low_conf else base_conf,
        }
        if po_num:
            confidences["po_number"] = 0.74 if "unclear po" in lower_all else base_conf

        return ExtractionResult(
            document_type=doc_type,
            vendor_name=vendor,
            document_number=doc_num,
            po_number=po_num,
            issue_date=issue_date,
            due_date=due_date,
            currency=currency,
            subtotal_amount=subtotal,
            tax_amount=tax,
            total_amount=total,
            line_items=line_items,
            field_confidences=confidences,
        )


class AzureDocIntelExtractor:
    """Azure OpenAI JSON extractor (pair with Azure Document Intelligence OCR upstream)."""

    def __init__(self, settings: Settings) -> None:
        if (
            not settings.azure_openai_endpoint
            or not settings.azure_openai_api_key.get_secret_value()
        ):
            raise ProviderError("AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_KEY are required")
        self._settings = settings
        self.model_name = settings.azure_openai_deployment

    def extract(self, filename: str, content_text: str) -> ExtractionResult:
        url = (
            f"{self._settings.azure_openai_endpoint.rstrip('/')}/openai/deployments/"
            f"{self._settings.azure_openai_deployment}/chat/completions"
            f"?api-version={self._settings.azure_openai_api_version}"
        )
        prompt = (
            "Extract invoice, purchase_order, or claim fields as strict JSON matching "
            "ExtractionResult (document_type, vendor_name, document_number, po_number, "
            "issue_date, due_date, currency, subtotal_amount, tax_amount, total_amount, "
            "line_items, field_confidences)."
        )
        payload = {
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": prompt},
                {"role": "user", "content": f"Filename: {filename}\n\n{content_text}"},
            ],
        }
        headers = {"api-key": self._settings.azure_openai_api_key.get_secret_value()}
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
                raw = resp.json()["choices"][0]["message"]["content"]
            return ExtractionResult.model_validate(json.loads(raw))
        except Exception as exc:
            raise ProviderError(f"Azure extraction failed: {exc}") from exc


class OllamaExtractor:
    """Local Ollama JSON extractor."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.model_name = settings.ollama_model

    def extract(self, filename: str, content_text: str) -> ExtractionResult:
        url = f"{self._settings.ollama_base_url.rstrip('/')}/api/chat"
        payload = {
            "model": self._settings.ollama_model,
            "stream": False,
            "format": "json",
            "messages": [
                {
                    "role": "system",
                    "content": "Return JSON matching ExtractionResult schema.",
                },
                {"role": "user", "content": f"Filename: {filename}\n\n{content_text}"},
            ],
        }
        try:
            with httpx.Client(timeout=60.0) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
                raw = resp.json()["message"]["content"]
            return ExtractionResult.model_validate(json.loads(raw))
        except Exception as exc:
            raise ProviderError(f"Ollama extraction failed: {exc}") from exc


def build_extractor(settings: Settings) -> DocumentExtractor:
    if settings.extractor_provider == "azure":
        return AzureDocIntelExtractor(settings)
    if settings.extractor_provider == "ollama":
        return OllamaExtractor(settings)
    return FakeExtractor()
