from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.orm import Session, sessionmaker

from ledger_extract.config import Settings
from ledger_extract.erp_connector import LocalMockERPConnector
from ledger_extract.errors import NotFoundError, ValidationError
from ledger_extract.extractors import FakeExtractor
from ledger_extract.models import (
    ExtractDocumentRequest,
    RejectDocumentRequest,
    ReviewApprovalRequest,
)
from ledger_extract.service import LedgerExtractService, configure_logging


def test_ingest_review_and_reject_lifecycle(
    session_factory: sessionmaker[Session], settings: Settings
) -> None:
    configure_logging("INFO")
    svc = LedgerExtractService(
        session_factory=session_factory,
        extractor=FakeExtractor(),
        erp=LocalMockERPConnector(),
        settings=settings,
    )

    # Clean invoice -> auto-posted + idempotent replay
    req = ExtractDocumentRequest(
        source_id="svc-1",
        filename="clean.pdf",
        content_text=(
            "Document Type: invoice\nVendor: Redwood Timber Supply\n"
            "Invoice Number: INV-S1\nPO Reference: PO-SB-1001\n"
            "Issue Date: 2026-12-12\nSubtotal: $1000.00\nTax: $80.00\nTotal: $1080.00"
        ),
    )
    out1 = svc.ingest_document(req)
    out2 = svc.ingest_document(req)
    assert out1.status == "posted"
    assert out1.erp_entry_id == out2.erp_entry_id

    # Math mismatch -> needs_review -> reviewer fixes total -> posted
    bad = svc.ingest_document(
        ExtractDocumentRequest(
            source_id="svc-2",
            filename="bad.pdf",
            content_text=(
                "Document Type: invoice\nVendor: Apex Concrete Mix\n"
                "Invoice Number: INV-S2\nPO Reference: PO-SB-1002\n"
                "Issue Date: 2026-12-12\nSubtotal: $500.00\nTax: $40.00\nTotal: $600.00"
            ),
        )
    )
    assert bad.status == "needs_review"

    with pytest.raises(ValidationError):
        svc.submit_review(bad.document_id, ReviewApprovalRequest(reviewer_email="ap@example.com"))

    fixed = svc.submit_review(
        bad.document_id,
        ReviewApprovalRequest(
            reviewer_email="ap@example.com",
            total_amount=Decimal("540.00"),
        ),
    )
    assert fixed.status == "posted"
    assert fixed.erp_entry_id is not None

    # Cannot reject a posted doc
    with pytest.raises(ValidationError):
        svc.reject_document(
            fixed.document_id,
            RejectDocumentRequest(reviewer_email="ap@example.com", reason="duplicate"),
        )

    # Reject a flagged doc
    flagged = svc.ingest_document(
        ExtractDocumentRequest(
            source_id="svc-3",
            filename="blurry.pdf",
            content_text=(
                "Document Type: claim\nNotes: blurry scan\nContractor: Crew\n"
                "Claim Number: CLM-S3\nIssue Date: 2026-12-12\nTotal: $200.00"
            ),
        )
    )
    rejected = svc.reject_document(
        flagged.document_id,
        RejectDocumentRequest(reviewer_email="ap@example.com", reason="unverified contractor"),
    )
    assert rejected.status == "rejected"

    with pytest.raises(NotFoundError):
        svc.reject_document(9999, RejectDocumentRequest(reviewer_email="a@b.com", reason="x"))

    assert len(svc.list_documents()) == 3
    assert len(svc.list_erp_entries()) == 2
    assert len(svc.list_purchase_orders()) == 3


def test_second_invoice_cannot_bill_past_the_po_balance(
    session_factory: sessionmaker[Session], settings: Settings
) -> None:
    svc = LedgerExtractService(
        session_factory=session_factory,
        extractor=FakeExtractor(),
        erp=LocalMockERPConnector(),
        settings=settings,
    )

    def invoice(number: str, total: str) -> ExtractDocumentRequest:
        return ExtractDocumentRequest(
            source_id=f"bal-{number}",
            filename=f"{number}.pdf",
            content_text=(
                "Document Type: invoice\nVendor: Summit Electrical Works\n"
                f"Invoice Number: {number}\nPO Reference: PO-SB-1003\n"
                f"Issue Date: 2026-12-12\nSubtotal: ${total}\nTax: $0.00\nTotal: ${total}"
            ),
        )

    first = svc.ingest_document(invoice("INV-B1", "4000.00"))
    assert first.status == "posted"

    # PO-SB-1003 authorizes $5,000 (+5%); $4,000 is already billed.
    second = svc.ingest_document(invoice("INV-B2", "2000.00"))
    assert second.status == "needs_review"
    assert any(r.startswith("po_amount_exceeded") for r in second.review_reasons)

    # A different-case vendor name is still a duplicate.
    dup = svc.ingest_document(
        ExtractDocumentRequest(
            source_id="bal-dup",
            filename="dup.pdf",
            content_text=(
                "Document Type: invoice\nVendor: SUMMIT ELECTRICAL WORKS\n"
                "Invoice Number: INV-B1\nPO Reference: PO-SB-1003\n"
                "Issue Date: 2026-12-12\nSubtotal: $10.00\nTax: $0.00\nTotal: $10.00"
            ),
        )
    )
    assert any(r.startswith("duplicate_document") for r in dup.review_reasons)
