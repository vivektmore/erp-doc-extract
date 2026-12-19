"""SQLAlchemy ORM tables and Pydantic API/domain schemas."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field
from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

DocumentType = Literal["invoice", "purchase_order", "claim"]
DocumentStatus = Literal["needs_review", "posted", "rejected"]
# Matches the Numeric(12, 2) columns.
Money = Annotated[Decimal, Field(max_digits=12, decimal_places=2)]


class Base(DeclarativeBase):
    pass


class PurchaseOrderRecord(Base):
    __tablename__ = "purchase_orders"

    po_number: Mapped[str] = mapped_column(String(64), primary_key=True)
    vendor_name: Mapped[str] = mapped_column(String(200), nullable=False)
    project_code: Mapped[str] = mapped_column(String(64), nullable=False)
    authorized_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="open")


class ExtractedDocumentRecord(Base):
    __tablename__ = "extracted_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    document_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    vendor_name: Mapped[str] = mapped_column(String(200), nullable=False)
    document_number: Mapped[str] = mapped_column(String(64), nullable=False)
    po_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    issue_date: Mapped[str] = mapped_column(String(32), nullable=False)
    due_date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    subtotal_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    line_items_json: Mapped[str] = mapped_column(Text, nullable=False)
    confidences_json: Mapped[str] = mapped_column(Text, nullable=False)
    review_reasons_json: Mapped[str] = mapped_column(Text, nullable=False)
    reviewer_email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    erp_entry_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ERPEntryRecord(Base):
    __tablename__ = "erp_entries"
    __table_args__ = (
        UniqueConstraint("vendor_name", "document_number", name="uq_erp_vendor_docnum"),
    )

    erp_entry_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    document_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("extracted_documents.id"), nullable=False
    )
    entry_type: Mapped[str] = mapped_column(String(32), nullable=False)
    vendor_name: Mapped[str] = mapped_column(String(200), nullable=False)
    document_number: Mapped[str] = mapped_column(String(64), nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LineItem(BaseModel):
    description: str
    quantity: Decimal = Decimal("1")
    unit_price: Decimal = Decimal("0.00")
    amount: Decimal = Decimal("0.00")


class ExtractionResult(BaseModel):
    document_type: DocumentType
    vendor_name: str = Field(max_length=200)
    document_number: str = Field(max_length=64)
    po_number: str | None = Field(default=None, max_length=64)
    issue_date: str = Field(max_length=32)
    due_date: str | None = Field(default=None, max_length=32)
    currency: str = Field(default="USD", max_length=8)
    subtotal_amount: Money
    tax_amount: Money
    total_amount: Money
    line_items: list[LineItem] = Field(default_factory=list)
    field_confidences: dict[str, float] = Field(default_factory=dict)
    cost_usd: float = 0.0


class ExtractDocumentRequest(BaseModel):
    source_id: str = Field(min_length=1, max_length=128)
    filename: str = Field(min_length=1, max_length=255)
    content_text: str = Field(min_length=1, max_length=50_000)


class ReviewApprovalRequest(BaseModel):
    reviewer_email: str = Field(min_length=3, max_length=200)
    vendor_name: str | None = Field(default=None, min_length=1, max_length=200)
    document_number: str | None = Field(default=None, min_length=1, max_length=64)
    po_number: str | None = Field(
        default=None, max_length=64, description="An empty string removes the PO reference"
    )
    issue_date: str | None = Field(default=None, min_length=1, max_length=32)
    subtotal_amount: Money | None = None
    tax_amount: Money | None = None
    total_amount: Money | None = None
    override_po_variance: bool = False


class RejectDocumentRequest(BaseModel):
    reviewer_email: str = Field(min_length=3, max_length=200)
    reason: str = Field(min_length=1, max_length=500)


class DocumentOutcome(BaseModel):
    document_id: int
    source_id: str
    filename: str
    document_type: str
    status: str
    vendor_name: str
    document_number: str
    po_number: str | None
    issue_date: str
    due_date: str | None
    currency: str
    subtotal_amount: str
    tax_amount: str
    total_amount: str
    line_items: list[LineItem]
    field_confidences: dict[str, float]
    review_reasons: list[str]
    reviewer_email: str | None
    erp_entry_id: str | None
    model_name: str
    latency_ms: int
    cost_usd: float


class DocumentDetail(DocumentOutcome):
    source_text: str
