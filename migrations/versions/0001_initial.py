"""Initial ledger_extract schema and least-privilege role.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-18 00:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "purchase_orders",
        sa.Column("po_number", sa.String(length=64), primary_key=True),
        sa.Column("vendor_name", sa.String(length=200), nullable=False),
        sa.Column("project_code", sa.String(length=64), nullable=False),
        sa.Column("authorized_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="USD"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="open"),
    )

    op.create_table(
        "extracted_documents",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("source_id", sa.String(length=128), nullable=False, unique=True),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("document_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("vendor_name", sa.String(length=200), nullable=False),
        sa.Column("document_number", sa.String(length=64), nullable=False),
        sa.Column("po_number", sa.String(length=64), nullable=True),
        sa.Column("issue_date", sa.String(length=32), nullable=False),
        sa.Column("due_date", sa.String(length=32), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="USD"),
        sa.Column("subtotal_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("tax_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("total_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("line_items_json", sa.Text(), nullable=False),
        sa.Column("confidences_json", sa.Text(), nullable=False),
        sa.Column("review_reasons_json", sa.Text(), nullable=False),
        sa.Column("reviewer_email", sa.String(length=200), nullable=True),
        sa.Column("erp_entry_id", sa.String(length=128), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "erp_entries",
        sa.Column("erp_entry_id", sa.String(length=128), primary_key=True),
        sa.Column(
            "document_id", sa.Integer(), sa.ForeignKey("extracted_documents.id"), nullable=False
        ),
        sa.Column("entry_type", sa.String(length=32), nullable=False),
        sa.Column("vendor_name", sa.String(length=200), nullable=False),
        sa.Column("document_number", sa.String(length=64), nullable=False),
        sa.Column("total_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("vendor_name", "document_number", name="uq_erp_vendor_docnum"),
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ledger_rw') THEN
                    CREATE ROLE ledger_rw NOLOGIN;
                END IF;
            END
            $$;
            GRANT USAGE ON SCHEMA public TO ledger_rw;
            GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO ledger_rw;
            GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO ledger_rw;
            """
        )


def downgrade() -> None:
    op.drop_table("erp_entries")
    op.drop_table("extracted_documents")
    op.drop_table("purchase_orders")
