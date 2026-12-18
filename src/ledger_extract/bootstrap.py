"""Idempotent migrations, least-privilege Postgres role setup, and synthetic seed."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from ledger_extract.config import Settings
from ledger_extract.db import build_engine, build_session_factory, session_scope
from ledger_extract.erp_connector import LocalMockERPConnector
from ledger_extract.extractors import FakeExtractor
from ledger_extract.models import (
    Base,
    ExtractDocumentRequest,
    ExtractedDocumentRecord,
    PurchaseOrderRecord,
)
from ledger_extract.service import LedgerExtractService

ALEMBIC_INI_PATH = Path(__file__).resolve().parents[2] / "alembic.ini"


def run_migrations(database_url: str) -> None:
    if database_url.startswith("sqlite"):
        engine = build_engine(database_url)
        Base.metadata.create_all(engine)
        engine.dispose()
        return

    cfg = Config(str(ALEMBIC_INI_PATH))
    cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(cfg, "head")


def ensure_postgres_app_role(engine: Engine, app_password: str) -> None:
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as conn:
        exists = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = 'ledger_app'")).scalar()
        if exists:
            conn.execute(
                text("ALTER ROLE ledger_app WITH LOGIN PASSWORD :pw"),
                {"pw": app_password},
            )
        else:
            conn.execute(
                text("CREATE ROLE ledger_app WITH LOGIN PASSWORD :pw"),
                {"pw": app_password},
            )
        conn.execute(text("GRANT ledger_rw TO ledger_app"))


def seed_initial_data(session_factory: sessionmaker[Session], settings: Settings) -> None:
    seed_pos = [
        PurchaseOrderRecord(
            po_number="PO-SB-1001",
            vendor_name="Redwood Timber Supply",
            project_code="PRJ-WEST-01",
            authorized_amount=Decimal("12000.00"),
        ),
        PurchaseOrderRecord(
            po_number="PO-SB-1002",
            vendor_name="Apex Concrete Mix",
            project_code="PRJ-EAST-04",
            authorized_amount=Decimal("8500.00"),
        ),
        PurchaseOrderRecord(
            po_number="PO-SB-1003",
            vendor_name="Summit Electrical Works",
            project_code="PRJ-NORTH-02",
            authorized_amount=Decimal("5000.00"),
        ),
    ]
    with session_scope(session_factory) as session:
        for po in seed_pos:
            if session.get(PurchaseOrderRecord, po.po_number) is None:
                session.add(po)
        has_docs = session.scalar(select(ExtractedDocumentRecord.id).limit(1)) is not None

    if has_docs:
        return

    svc = LedgerExtractService(
        session_factory=session_factory,
        extractor=FakeExtractor(),
        erp=LocalMockERPConnector(),
        settings=settings,
    )
    svc.ingest_document(
        ExtractDocumentRequest(
            source_id="seed-inv-001",
            filename="inv-redwood-2026-410.pdf",
            content_text=(
                "Document Type: invoice\n"
                "Vendor: Redwood Timber Supply\n"
                "Invoice Number: INV-RW-410\n"
                "PO Reference: PO-SB-1001\n"
                "Issue Date: 2026-12-10\n"
                "Due Date: 2027-01-09\n"
                "- Structural framing lumber | qty=100 | unit=$45.00 | amount=$4500.00\n"
                "Subtotal: $4500.00\n"
                "Tax: $360.00\n"
                "Total: $4860.00"
            ),
        )
    )


def bootstrap(settings: Settings) -> None:
    run_migrations(settings.database_url_admin)
    admin_engine = build_engine(settings.database_url_admin)
    try:
        ensure_postgres_app_role(admin_engine, settings.postgres_app_password)
        factory = build_session_factory(admin_engine)
        seed_initial_data(factory, settings)
    finally:
        admin_engine.dispose()
