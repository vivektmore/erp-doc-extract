from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session, sessionmaker

from ledger_extract.config import Settings
from ledger_extract.db import build_engine, build_session_factory, session_scope
from ledger_extract.models import Base, PurchaseOrderRecord


@pytest.fixture()
def settings() -> Settings:
    return Settings(
        database_url_admin="sqlite:///:memory:",
        database_url_app="sqlite:///:memory:",
        api_key="test-api-key",
    )


@pytest.fixture()
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = build_session_factory(engine)
    with session_scope(factory) as session:
        session.add_all(
            [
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
        )
    try:
        yield factory
    finally:
        engine.dispose()
