"""Pluggable document extractors (offline rules, Azure OpenAI, Ollama)."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

import httpx

from ledger_extract.config import PACKAGE_DIR, Settings
from ledger_extract.errors import ProviderError
from ledger_extract.http_retry import request_with_retry
from ledger_extract.models import DocumentType, ExtractionResult, LineItem
from ledger_extract.ocr import OcrWord

PROMPT_PATH = PACKAGE_DIR / "prompts" / "extract.md"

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

    def extract(
        self, filename: str, content_text: str, words: Sequence[OcrWord] = ()
    ) -> ExtractionResult: ...


class FakeExtractor:
    """Deterministic zero-key extractor for offline tests, evals, and local runs."""

    model_name = "fake-docintel-v1"

    def extract(
        self, filename: str, content_text: str, words: Sequence[OcrWord] = ()
    ) -> ExtractionResult:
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

        issue_date = fields.get("issue date") or fields.get("date") or ""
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


_MONEY = {"type": "string"}
_NULLABLE = {"type": ["string", "null"]}


def _strict_object(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


EXTRACTION_SCHEMA = _strict_object(
    {
        "document_type": {"type": "string", "enum": ["invoice", "purchase_order", "claim"]},
        "vendor_name": {"type": "string"},
        "document_number": {"type": "string"},
        "po_number": _NULLABLE,
        "issue_date": _NULLABLE,
        "due_date": _NULLABLE,
        "currency": {"type": "string"},
        "subtotal_amount": _MONEY,
        "tax_amount": _MONEY,
        "total_amount": _MONEY,
        "line_items": {
            "type": "array",
            "items": _strict_object(
                {
                    "description": {"type": "string"},
                    "quantity": _MONEY,
                    "unit_price": _MONEY,
                    "amount": _MONEY,
                }
            ),
        },
        "unclear_fields": {"type": "array", "items": {"type": "string"}},
    }
)

_AMOUNT_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_UNCLEAR_CONFIDENCE = 0.5


def _amounts_in(text: str) -> set[Decimal]:
    return {Decimal(m.replace(",", "")) for m in _AMOUNT_RE.findall(text)}


def _plain_number(raw: str) -> str:
    """Drop currency signs and thousands separators; an unreadable number becomes 0."""
    return re.sub(r"[^0-9.-]", "", raw) or "0"


def _tokens(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.casefold())


def field_confidence(value: str | Decimal, content_text: str, words: Sequence[OcrWord]) -> float:
    """Confidence measured from the document: 0 when the value isn't printed there, otherwise the
    OCR confidence of its least certain word (1 for typed text). The model isn't asked for it."""
    if isinstance(value, Decimal):
        if value == 0:
            return 1.0  # "no tax printed" has no word to look for; the totals check covers it
        if value not in _amounts_in(content_text):
            return 0.0
        scores = [w.confidence for w in words if value in _amounts_in(w.text)]
        return max(scores, default=1.0)

    wanted = _tokens(value)
    if not wanted or " ".join(wanted) not in " ".join(_tokens(content_text)):
        return 0.0
    best: dict[str, float] = {}
    for word in words:
        for token in _tokens(word.text):
            best[token] = max(best.get(token, 0.0), word.confidence)
    return min((best.get(token, 1.0) for token in wanted), default=1.0)


def parse_model_fields(
    raw: str, content_text: str, words: Sequence[OcrWord] = ()
) -> ExtractionResult:
    """Validate the model's JSON and attach confidences measured from the document."""
    data = json.loads(raw)
    unclear = set(data.pop("unclear_fields", []))
    data["po_number"] = data.get("po_number") or None
    data["issue_date"] = data.get("issue_date") or ""
    for name in ("subtotal_amount", "tax_amount", "total_amount"):
        data[name] = _plain_number(data[name])
    for item in data["line_items"]:
        for name in ("quantity", "unit_price", "amount"):
            item[name] = _plain_number(item[name])
    result = ExtractionResult.model_validate(data)
    checked: dict[str, str | Decimal] = {
        "vendor_name": result.vendor_name,
        "document_number": result.document_number,
        "subtotal_amount": result.subtotal_amount,
        "tax_amount": result.tax_amount,
        "total_amount": result.total_amount,
    }
    if result.po_number:
        checked["po_number"] = result.po_number
    confidences = {k: field_confidence(v, content_text, words) for k, v in checked.items()}
    for name in unclear & {*checked, "issue_date"}:
        confidences[name] = min(confidences.get(name, 1.0), _UNCLEAR_CONFIDENCE)
    return result.model_copy(update={"field_confidences": confidences})


def _messages(filename: str, content_text: str) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": PROMPT_PATH.read_text(encoding="utf-8")},
        {"role": "user", "content": f"Filename: {filename}\n\n{content_text}"},
    ]


class AzureOpenAIExtractor:
    """Azure OpenAI with a strict JSON schema."""

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self._settings = settings
        self._client = client or httpx.Client(timeout=45.0)
        self.model_name = settings.azure_openai_deployment

    def extract(
        self, filename: str, content_text: str, words: Sequence[OcrWord] = ()
    ) -> ExtractionResult:
        cfg = self._settings
        url = (
            f"{cfg.azure_openai_endpoint.rstrip('/')}/openai/deployments/"
            f"{cfg.azure_openai_deployment}/chat/completions"
            f"?api-version={cfg.azure_openai_api_version}"
        )
        payload: dict[str, Any] = {
            "messages": _messages(filename, content_text),
            "max_completion_tokens": cfg.max_completion_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "document", "strict": True, "schema": EXTRACTION_SCHEMA},
            },
        }
        if cfg.azure_openai_reasoning_effort:
            payload["reasoning_effort"] = cfg.azure_openai_reasoning_effort
        try:
            data = request_with_retry(
                self._client,
                "POST",
                url,
                headers={"api-key": cfg.azure_openai_api_key.get_secret_value()},
                json=payload,
            ).json()
            result = parse_model_fields(
                data["choices"][0]["message"]["content"], content_text, words
            )
            usage = data.get("usage") or {}
            cost = (
                usage.get("prompt_tokens", 0) * cfg.input_cost_per_million
                + usage.get("completion_tokens", 0) * cfg.output_cost_per_million
            ) / 1_000_000
            return result.model_copy(update={"cost_usd": cost})
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError(f"Azure OpenAI extraction failed: {exc}") from exc


class OllamaExtractor:
    """Local Ollama model with the same schema."""

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self._url = f"{settings.ollama_base_url.rstrip('/')}/api/chat"
        self._client = client or httpx.Client(timeout=120.0)
        self.model_name = settings.ollama_model

    def extract(
        self, filename: str, content_text: str, words: Sequence[OcrWord] = ()
    ) -> ExtractionResult:
        payload = {
            "model": self.model_name,
            "stream": False,
            "format": EXTRACTION_SCHEMA,
            "messages": _messages(filename, content_text),
            "options": {"temperature": 0},
        }
        try:
            data = request_with_retry(self._client, "POST", self._url, json=payload).json()
            return parse_model_fields(data["message"]["content"], content_text, words)
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise ProviderError(f"Ollama extraction failed: {exc}") from exc


def build_extractor(settings: Settings) -> DocumentExtractor:
    if settings.extractor_provider == "azure":
        return AzureOpenAIExtractor(settings)
    if settings.extractor_provider == "ollama":
        return OllamaExtractor(settings)
    return FakeExtractor()
