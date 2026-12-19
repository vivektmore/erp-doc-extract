"""Record which model read each document, how long it took and what it cost.

Revision ID: 0002_extraction_usage
Revises: 0001_initial
Create Date: 2026-12-19 00:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_extraction_usage"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "extracted_documents",
        sa.Column("model_name", sa.String(length=100), nullable=False, server_default=""),
    )
    op.add_column(
        "extracted_documents",
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "extracted_documents",
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    for column in ("cost_usd", "latency_ms", "model_name"):
        op.drop_column("extracted_documents", column)
