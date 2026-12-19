"""Core orchestration service for extraction, validation, human review, and ERP posting."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from ledger_extract.config import Settings
from ledger_extract.db import session_scope
from ledger_extract.erp_connector import ERPConnector
from ledger_extract.errors import NotFoundError, ValidationError
from ledger_extract.extractors import DocumentExtractor
from ledger_extract.log_setup import JsonStderrFormatter as JsonStderrFormatter
from ledger_extract.log_setup import configure_logging as configure_logging
from ledger_extract.models import (
    DocumentOutcome,
    ERPEntryRecord,
    ExtractDocumentRequest,
    ExtractedDocumentRecord,
    ExtractionResult,
    LineItem,
    PurchaseOrderRecord,
    RejectDocumentRequest,
    ReviewApprovalRequest,
)
from ledger_extract.validator import validate_extraction

logger = logging.getLogger("ledger_extract")


def _po_billed_to_date(session: Session, po_number: str | None, exclude_id: int | None) -> Decimal:
    """Sum of totals already posted against a PO (the PO's consumed balance)."""
    if not po_number:
        return Decimal("0.00")
    query = select(func.coalesce(func.sum(ExtractedDocumentRecord.total_amount), 0)).where(
        ExtractedDocumentRecord.po_number == po_number,
        ExtractedDocumentRecord.status == "posted",
    )
    if exclude_id is not None:
        query = query.where(ExtractedDocumentRecord.id != exclude_id)
    return Decimal(str(session.scalar(query) or 0))


def _to_outcome(doc: ExtractedDocumentRecord) -> DocumentOutcome:
    return DocumentOutcome(
        document_id=doc.id,
        source_id=doc.source_id,
        filename=doc.filename,
        document_type=doc.document_type,
        status=doc.status,
        vendor_name=doc.vendor_name,
        document_number=doc.document_number,
        po_number=doc.po_number,
        issue_date=doc.issue_date,
        due_date=doc.due_date,
        currency=doc.currency,
        subtotal_amount=f"{doc.subtotal_amount:.2f}",
        tax_amount=f"{doc.tax_amount:.2f}",
        total_amount=f"{doc.total_amount:.2f}",
        line_items=[LineItem.model_validate(i) for i in json.loads(doc.line_items_json)],
        field_confidences=json.loads(doc.confidences_json),
        review_reasons=json.loads(doc.review_reasons_json),
        reviewer_email=doc.reviewer_email,
        erp_entry_id=doc.erp_entry_id,
    )


class LedgerExtractService:
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        extractor: DocumentExtractor,
        erp: ERPConnector,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._extractor = extractor
        self._erp = erp
        self._settings = settings

    def ingest_document(self, req: ExtractDocumentRequest) -> DocumentOutcome:
        with session_scope(self._session_factory) as session:
            existing = session.scalar(
                select(ExtractedDocumentRecord).where(
                    ExtractedDocumentRecord.source_id == req.source_id
                )
            )
            if existing is not None:
                return _to_outcome(existing)

            extracted = self._extractor.extract(req.filename, req.content_text)
            matched_po = (
                session.get(PurchaseOrderRecord, extracted.po_number)
                if extracted.po_number
                else None
            )
            duplicate = (
                session.scalar(
                    select(ExtractedDocumentRecord.id).where(
                        func.lower(ExtractedDocumentRecord.vendor_name)
                        == extracted.vendor_name.lower(),
                        ExtractedDocumentRecord.document_number == extracted.document_number,
                        ExtractedDocumentRecord.status != "rejected",
                    )
                )
                is not None
            )
            report = validate_extraction(
                extracted,
                confidence_threshold=self._settings.confidence_threshold,
                matched_po=matched_po,
                is_duplicate=duplicate,
                po_billed_to_date=_po_billed_to_date(session, extracted.po_number, None),
            )

            now = datetime.now(UTC)
            doc = ExtractedDocumentRecord(
                source_id=req.source_id,
                filename=req.filename,
                document_type=extracted.document_type,
                status="posted" if report.passed else "needs_review",
                vendor_name=extracted.vendor_name,
                document_number=extracted.document_number,
                po_number=extracted.po_number,
                issue_date=extracted.issue_date,
                due_date=extracted.due_date,
                currency=extracted.currency,
                subtotal_amount=extracted.subtotal_amount,
                tax_amount=extracted.tax_amount,
                total_amount=extracted.total_amount,
                line_items_json=json.dumps(
                    [i.model_dump(mode="json") for i in extracted.line_items]
                ),
                confidences_json=json.dumps(extracted.field_confidences),
                review_reasons_json=json.dumps(report.reasons),
                reviewer_email=None,
                erp_entry_id=None,
                raw_text=req.content_text,
                created_at=now,
                updated_at=now,
            )
            session.add(doc)
            session.flush()

            if report.passed:
                doc.erp_entry_id = self._erp.post_document(session, doc)
                logger.info("auto-posted doc_id=%s erp_id=%s", doc.id, doc.erp_entry_id)
            else:
                logger.info("flagged doc_id=%s reasons=%s", doc.id, report.reasons)

            return _to_outcome(doc)

    def submit_review(self, document_id: int, req: ReviewApprovalRequest) -> DocumentOutcome:
        with session_scope(self._session_factory) as session:
            doc = session.get(ExtractedDocumentRecord, document_id)
            if doc is None:
                raise NotFoundError(f"Document {document_id} not found")
            if doc.status == "posted":
                return _to_outcome(doc)
            if doc.status == "rejected":
                raise ValidationError("Cannot approve a rejected document")

            if req.vendor_name is not None:
                doc.vendor_name = req.vendor_name
            if req.document_number is not None:
                doc.document_number = req.document_number
            if req.po_number is not None:
                doc.po_number = req.po_number
            if req.subtotal_amount is not None:
                doc.subtotal_amount = req.subtotal_amount
            if req.tax_amount is not None:
                doc.tax_amount = req.tax_amount
            if req.total_amount is not None:
                doc.total_amount = req.total_amount

            # Reviewer explicitly verified all fields, so confidences are upgraded to 1.0
            verified_conf = {k: 1.0 for k in json.loads(doc.confidences_json)}
            recheck_model = ExtractionResult(
                document_type=doc.document_type,  # type: ignore[arg-type]
                vendor_name=doc.vendor_name,
                document_number=doc.document_number,
                po_number=doc.po_number,
                issue_date=doc.issue_date,
                due_date=doc.due_date,
                currency=doc.currency,
                subtotal_amount=doc.subtotal_amount,
                tax_amount=doc.tax_amount,
                total_amount=doc.total_amount,
                line_items=[LineItem.model_validate(i) for i in json.loads(doc.line_items_json)],
                field_confidences=verified_conf,
            )
            matched_po = session.get(PurchaseOrderRecord, doc.po_number) if doc.po_number else None
            duplicate = (
                session.scalar(
                    select(ExtractedDocumentRecord.id).where(
                        ExtractedDocumentRecord.id != doc.id,
                        func.lower(ExtractedDocumentRecord.vendor_name) == doc.vendor_name.lower(),
                        ExtractedDocumentRecord.document_number == doc.document_number,
                        ExtractedDocumentRecord.status == "posted",
                    )
                )
                is not None
            )
            report = validate_extraction(
                recheck_model,
                confidence_threshold=self._settings.confidence_threshold,
                matched_po=matched_po,
                is_duplicate=duplicate,
                override_po_variance=req.override_po_variance,
                po_billed_to_date=_po_billed_to_date(session, doc.po_number, doc.id),
            )
            if not report.passed:
                raise ValidationError(f"Review validation failed: {', '.join(report.reasons)}")

            doc.confidences_json = json.dumps(verified_conf)
            doc.review_reasons_json = json.dumps([])
            doc.reviewer_email = req.reviewer_email
            doc.status = "posted"
            doc.updated_at = datetime.now(UTC)
            doc.erp_entry_id = self._erp.post_document(session, doc)
            return _to_outcome(doc)

    def reject_document(self, document_id: int, req: RejectDocumentRequest) -> DocumentOutcome:
        with session_scope(self._session_factory) as session:
            doc = session.get(ExtractedDocumentRecord, document_id)
            if doc is None:
                raise NotFoundError(f"Document {document_id} not found")
            if doc.status == "posted":
                raise ValidationError("Cannot reject an already posted document")
            reasons: list[str] = json.loads(doc.review_reasons_json)
            reasons.append(f"rejected:{req.reason}")
            doc.review_reasons_json = json.dumps(reasons)
            doc.reviewer_email = req.reviewer_email
            doc.status = "rejected"
            doc.updated_at = datetime.now(UTC)
            return _to_outcome(doc)

    def list_documents(self) -> list[DocumentOutcome]:
        with session_scope(self._session_factory) as session:
            rows = session.scalars(
                select(ExtractedDocumentRecord).order_by(ExtractedDocumentRecord.id.desc())
            ).all()
            return [_to_outcome(r) for r in rows]

    def list_erp_entries(self) -> list[dict[str, Any]]:
        with session_scope(self._session_factory) as session:
            rows = session.scalars(
                select(ERPEntryRecord).order_by(ERPEntryRecord.posted_at.desc())
            ).all()
            return [
                {
                    "erp_entry_id": r.erp_entry_id,
                    "document_id": r.document_id,
                    "entry_type": r.entry_type,
                    "vendor_name": r.vendor_name,
                    "document_number": r.document_number,
                    "total_amount": f"{r.total_amount:.2f}",
                    "currency": r.currency,
                    "posted_at": r.posted_at.isoformat(),
                }
                for r in rows
            ]

    def list_purchase_orders(self) -> list[dict[str, Any]]:
        with session_scope(self._session_factory) as session:
            rows = session.scalars(
                select(PurchaseOrderRecord).order_by(PurchaseOrderRecord.po_number)
            ).all()
            return [
                {
                    "po_number": r.po_number,
                    "vendor_name": r.vendor_name,
                    "project_code": r.project_code,
                    "authorized_amount": f"{r.authorized_amount:.2f}",
                    "currency": r.currency,
                    "status": r.status,
                }
                for r in rows
            ]
