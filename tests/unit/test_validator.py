from __future__ import annotations

from decimal import Decimal

from ledger_extract.models import ExtractionResult, LineItem, PurchaseOrderRecord
from ledger_extract.validator import validate_extraction


def _po() -> PurchaseOrderRecord:
    return PurchaseOrderRecord(
        po_number="PO-SB-1001",
        vendor_name="Redwood Timber Supply",
        project_code="PRJ-WEST-01",
        authorized_amount=Decimal("1000.00"),
    )


def test_clean_invoice_passes_validation() -> None:
    ext = ExtractionResult(
        document_type="invoice",
        vendor_name="Redwood Timber Supply",
        document_number="INV-1",
        po_number="PO-SB-1001",
        issue_date="2026-12-15",
        subtotal_amount=Decimal("900.00"),
        tax_amount=Decimal("72.00"),
        total_amount=Decimal("972.00"),
        line_items=[
            LineItem(
                description="Lumber",
                quantity=Decimal("9"),
                unit_price=Decimal("100.00"),
                amount=Decimal("900.00"),
            )
        ],
        field_confidences={"vendor_name": 0.96, "total_amount": 0.95},
    )
    report = validate_extraction(
        ext, confidence_threshold=0.85, matched_po=_po(), is_duplicate=False
    )
    assert report.passed is True
    assert report.reasons == []


def test_math_po_duplicate_and_confidence_flags() -> None:
    ext = ExtractionResult(
        document_type="invoice",
        vendor_name="Other Vendor",
        document_number="INV-2",
        po_number="PO-SB-1001",
        issue_date="2026-12-15",
        subtotal_amount=Decimal("1200.00"),
        tax_amount=Decimal("100.00"),
        total_amount=Decimal("1500.00"),
        line_items=[LineItem(description="Item", amount=Decimal("1000.00"))],
        field_confidences={"total_amount": 0.65},
    )
    report = validate_extraction(
        ext, confidence_threshold=0.85, matched_po=_po(), is_duplicate=True
    )
    assert report.passed is False
    joined = " ".join(report.reasons)
    assert "line_item_sum_mismatch" in joined
    assert "total_math_mismatch" in joined
    assert "duplicate_document" in joined
    assert "po_vendor_mismatch" in joined
    assert "po_amount_exceeded" in joined
    assert "low_confidence:total_amount=0.65" in joined
