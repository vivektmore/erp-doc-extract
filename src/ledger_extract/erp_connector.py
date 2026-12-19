"""Idempotent ERP connectors (LocalMockERPConnector and QuickBooksOnlineConnector)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger_extract.config import Settings
from ledger_extract.errors import ProviderError
from ledger_extract.http_retry import request_with_retry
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
    """Posts invoices and claims as bills through the QuickBooks Online Accounting API."""

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self._base = f"{settings.qbo_base_url.rstrip('/')}/v3/company/{settings.qbo_realm_id}"
        self._account_id = settings.qbo_expense_account_id
        self._headers = {
            "Authorization": f"Bearer {settings.qbo_access_token.get_secret_value()}",
            "Accept": "application/json",
        }
        self._client = client or httpx.Client(timeout=20.0)

    def _vendor_id(self, vendor_name: str) -> str:
        escaped = vendor_name.replace("\\", "\\\\").replace("'", "\\'")
        found = request_with_retry(
            self._client,
            "GET",
            f"{self._base}/query",
            headers=self._headers,
            params={"query": f"select Id from Vendor where DisplayName = '{escaped}'"},  # noqa: S608
        ).json()
        vendors = found["QueryResponse"].get("Vendor") or []
        if not vendors:
            raise ProviderError("The vendor does not exist in QuickBooks")
        return str(vendors[0]["Id"])

    def post_document(self, session: Session, doc: ExtractedDocumentRecord) -> str:
        if doc.document_type == "purchase_order":
            raise ProviderError("Purchase orders are not posted to QuickBooks")
        try:
            bill = {
                "VendorRef": {"value": self._vendor_id(doc.vendor_name)},
                "DocNumber": doc.document_number,
                "TxnDate": doc.issue_date,
                "Line": [
                    {
                        "Amount": float(doc.total_amount),
                        "DetailType": "AccountBasedExpenseLineDetail",
                        "Description": f"{doc.vendor_name} {doc.document_number}",
                        "AccountBasedExpenseLineDetail": {
                            "AccountRef": {"value": self._account_id}
                        },
                    }
                ],
            }
            # QuickBooks returns the first bill again when a request id is repeated.
            key = hashlib.sha256(
                f"{doc.vendor_name.lower()}|{doc.document_number}".encode()
            ).hexdigest()[:40]
            resp = request_with_retry(
                self._client,
                "POST",
                f"{self._base}/bill",
                headers=self._headers,
                params={"requestid": key},
                json=bill,
            )
            return f"QBO-BILL-{resp.json()['Bill']['Id']}"
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise ProviderError(f"QuickBooks Online post failed: {exc}") from exc


def build_erp_connector(settings: Settings) -> ERPConnector:
    if settings.erp_backend == "quickbooks":
        return QuickBooksOnlineConnector(settings)
    return LocalMockERPConnector()
