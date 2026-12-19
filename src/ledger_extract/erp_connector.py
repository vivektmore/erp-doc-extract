"""Idempotent ERP connectors (LocalMockERPConnector and QuickBooksOnlineConnector)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger_extract.config import Settings
from ledger_extract.errors import ProviderError
from ledger_extract.models import ERPEntryRecord, ExtractedDocumentRecord


class ERPConnector(Protocol):
    def post_document(self, session: Session, doc: ExtractedDocumentRecord) -> str: ...


class LocalMockERPConnector:
    """Persists approved accounting entries into local Postgres erp_entries table."""

    def post_document(self, session: Session, doc: ExtractedDocumentRecord) -> str:
        existing = session.scalar(
            select(ERPEntryRecord).where(
                ERPEntryRecord.vendor_name == doc.vendor_name,
                ERPEntryRecord.document_number == doc.document_number,
            )
        )
        if existing is not None:
            return existing.erp_entry_id

        prefix = {"invoice": "BILL", "purchase_order": "PO", "claim": "CLM"}.get(
            doc.document_type, "DOC"
        )
        erp_id = f"ERP-{prefix}-{doc.id:05d}"
        payload = {
            "erp_entry_id": erp_id,
            "document_type": doc.document_type,
            "vendor_name": doc.vendor_name,
            "document_number": doc.document_number,
            "po_number": doc.po_number,
            "total_amount": str(doc.total_amount),
            "currency": doc.currency,
            "line_items": json.loads(doc.line_items_json),
        }
        entry = ERPEntryRecord(
            erp_entry_id=erp_id,
            document_id=doc.id,
            entry_type=prefix,
            vendor_name=doc.vendor_name,
            document_number=doc.document_number,
            total_amount=doc.total_amount,
            currency=doc.currency,
            payload_json=json.dumps(payload),
            posted_at=datetime.now(UTC),
        )
        session.add(entry)
        session.flush()
        return erp_id


class QuickBooksOnlineConnector:
    """QuickBooks Online Bill API connector (sandbox or production)."""

    def __init__(self, settings: Settings) -> None:
        if not settings.qbo_realm_id or not settings.qbo_access_token.get_secret_value():
            raise ProviderError("QBO_REALM_ID and QBO_ACCESS_TOKEN are required")
        self._settings = settings

    def post_document(self, session: Session, doc: ExtractedDocumentRecord) -> str:
        url = (
            f"{self._settings.qbo_base_url.rstrip('/')}/v3/company/"
            f"{self._settings.qbo_realm_id}/bill"
        )
        qbo_payload = {
            "DocNumber": doc.document_number,
            "TotalAmt": float(doc.total_amount),
            "PrivateNote": f"Swanvik Ledger Extract doc #{doc.id} ({doc.vendor_name})",
            "Line": [
                {
                    "Amount": float(doc.total_amount),
                    "DetailType": "AccountBasedExpenseLineDetail",
                    "Description": f"{doc.vendor_name} {doc.document_number}",
                }
            ],
        }
        headers = {
            "Authorization": f"Bearer {self._settings.qbo_access_token.get_secret_value()}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.post(url, json=qbo_payload, headers=headers)
                resp.raise_for_status()
                bill_id = str(resp.json()["Bill"]["Id"])
            return f"QBO-BILL-{bill_id}"
        except Exception as exc:
            raise ProviderError(f"QuickBooks Online post failed: {exc}") from exc


def build_erp_connector(settings: Settings) -> ERPConnector:
    if settings.erp_backend == "quickbooks":
        return QuickBooksOnlineConnector(settings)
    return LocalMockERPConnector()
