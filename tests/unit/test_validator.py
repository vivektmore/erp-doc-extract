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


def _invoice(total: str, vendor: str = "Redwood Timber Supply") -> ExtractionResult:
    amount = Decimal(total)
    return ExtractionResult(
        document_type="invoice",
        vendor_name=vendor,
        document_number="INV-BAL",
        po_number="PO-SB-1001",
        issue_date="2026-12-15",
        subtotal_amount=amount,
        tax_amount=Decimal("0.00"),
        total_amount=amount,
        line_items=[],
        field_confidences={"vendor_name": 0.99, "total_amount": 0.99},
    )


def test_po_balance_counts_invoices_already_billed() -> None:
    report = validate_extraction(
        _invoice("600.00"),
        confidence_threshold=0.85,
        matched_po=_po(),
        is_duplicate=False,
        po_billed_to_date=Decimal("500.00"),
    )
    assert not report.passed
    assert any(r.startswith("po_amount_exceeded") for r in report.reasons)


def test_po_balance_allows_invoice_within_remaining_amount() -> None:
    report = validate_extraction(
        _invoice("540.00"),
        confidence_threshold=0.85,
        matched_po=_po(),
        is_duplicate=False,
        po_billed_to_date=Decimal("500.00"),
    )
    assert report.passed, report.reasons


def test_closed_po_is_rejected_even_with_override() -> None:
    po = _po()
    po.status = "closed"
    report = validate_extraction(
        _invoice("100.00"),
        confidence_threshold=0.85,
        matched_po=po,
        is_duplicate=False,
        override_po_variance=True,
    )
    assert any(r.startswith("po_not_open") for r in report.reasons)


def test_override_only_waives_amount_variance_not_vendor_or_unknown_po() -> None:
    mismatch = validate_extraction(
        _invoice("2000.00", vendor="Someone Else LLC"),
        confidence_threshold=0.85,
        matched_po=_po(),
        is_duplicate=False,
        override_po_variance=True,
    )
    reasons = " ".join(mismatch.reasons)
    assert "po_vendor_mismatch" in reasons
    assert "po_amount_exceeded" not in reasons

    unknown = validate_extraction(
        _invoice("100.00"),
        confidence_threshold=0.85,
        matched_po=None,
        is_duplicate=False,
        override_po_variance=True,
    )
    assert any(r.startswith("unknown_po") for r in unknown.reasons)
