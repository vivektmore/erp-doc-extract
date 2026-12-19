"""Deterministic accounting validation rules (math, PO matching, duplicates, confidence)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ledger_extract.models import ExtractionResult, PurchaseOrderRecord

MATH_TOLERANCE = Decimal("0.01")
PO_OVERAGE_RATIO = Decimal("1.05")


@dataclass(frozen=True)
class ValidationReport:
    passed: bool
    reasons: list[str]


def validate_extraction(
    extraction: ExtractionResult,
    *,
    confidence_threshold: float,
    matched_po: PurchaseOrderRecord | None,
    is_duplicate: bool,
    override_po_variance: bool = False,
    po_billed_to_date: Decimal = Decimal("0.00"),
    no_po_review_limit: Decimal | None = None,
    unreported_po: str | None = None,
) -> ValidationReport:
    reasons: list[str] = []

    if not extraction.vendor_name or extraction.vendor_name == "Unknown Vendor":
        reasons.append("missing_vendor_name")
    if not extraction.document_number or extraction.document_number == "UNKNOWN":
        reasons.append("missing_document_number")
    if not extraction.issue_date:
        reasons.append("missing_issue_date")
    if extraction.total_amount <= Decimal("0.00"):
        reasons.append("non_positive_total")

    if extraction.line_items:
        line_sum = sum((item.amount for item in extraction.line_items), Decimal("0.00"))
        if abs(line_sum - extraction.subtotal_amount) > MATH_TOLERANCE:
            reasons.append(
                f"line_item_sum_mismatch: lines={line_sum} subtotal={extraction.subtotal_amount}"
            )

    expected_total = extraction.subtotal_amount + extraction.tax_amount
    if abs(expected_total - extraction.total_amount) > MATH_TOLERANCE:
        reasons.append(
            f"total_math_mismatch: subtotal+tax={expected_total} total={extraction.total_amount}"
        )

    if is_duplicate:
        reasons.append(
            f"duplicate_document: vendor={extraction.vendor_name} "
            f"number={extraction.document_number}"
        )

    if unreported_po:
        reasons.append(f"po_reference_missed: {unreported_po} is printed on the document")
    if (
        extraction.po_number is None
        and extraction.document_type != "purchase_order"
        and no_po_review_limit is not None
        and extraction.total_amount > no_po_review_limit
    ):
        reasons.append(
            f"no_po_over_limit: total={extraction.total_amount} limit={no_po_review_limit}"
        )

    if extraction.po_number:
        if matched_po is None:
            reasons.append(f"unknown_po: {extraction.po_number}")
        else:
            po_status = matched_po.status or "open"  # column default applies on insert
            if po_status != "open":
                reasons.append(f"po_not_open: {matched_po.po_number} status={po_status}")
            if matched_po.vendor_name.lower() != extraction.vendor_name.lower():
                reasons.append(
                    f"po_vendor_mismatch: po_vendor={matched_po.vendor_name} "
                    f"doc_vendor={extraction.vendor_name}"
                )
            if (matched_po.currency or "USD") != extraction.currency:
                reasons.append(
                    f"currency_mismatch: po={matched_po.currency or 'USD'} "
                    f"doc={extraction.currency}"
                )
            # Only the amount variance can be waived by a reviewer; vendor, status and
            # existence checks always apply.
            if not override_po_variance:
                max_allowed = (matched_po.authorized_amount * PO_OVERAGE_RATIO).quantize(
                    Decimal("0.01")
                )
                billed_after = po_billed_to_date + extraction.total_amount
                if billed_after > max_allowed:
                    reasons.append(
                        f"po_amount_exceeded: total={extraction.total_amount} "
                        f"billed_to_date={po_billed_to_date} "
                        f"authorized={matched_po.authorized_amount}"
                    )

    for field_name, score in sorted(extraction.field_confidences.items()):
        if score < confidence_threshold:
            reasons.append(f"low_confidence:{field_name}={score:.2f}")

    return ValidationReport(passed=len(reasons) == 0, reasons=reasons)
