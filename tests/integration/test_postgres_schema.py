from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text
from testcontainers.postgres import PostgresContainer

from ledger_extract.bootstrap import bootstrap
from ledger_extract.config import Settings
from ledger_extract.db import build_engine, build_session_factory
from ledger_extract.erp_connector import LocalMockERPConnector
from ledger_extract.extractors import FakeExtractor
from ledger_extract.models import ExtractDocumentRequest
from ledger_extract.service import LedgerExtractService


@pytest.mark.postgres
def test_alembic_and_least_privilege_role() -> None:
    with PostgresContainer("postgres:16-alpine") as pg:
        admin_url = pg.get_connection_url().replace("psycopg2", "psycopg")
        app_url = admin_url.replace(
            f"{pg.username}:{pg.password}",
            "ledger_app:test-app-pw",
        )
        cfg = Settings(
            database_url_admin=admin_url,
            database_url_app=app_url,
            postgres_app_password="test-app-pw",
        )
        bootstrap(cfg)

        app_engine = build_engine(app_url)
        try:
            with app_engine.connect() as conn:
                count = conn.execute(text("SELECT COUNT(*) FROM purchase_orders")).scalar()
                assert count == 3

            # Two invoices arriving together can't both use the last of a PO's balance.
            service = LedgerExtractService(
                session_factory=build_session_factory(app_engine),
                extractor=FakeExtractor(),
                erp=LocalMockERPConnector(),
                settings=cfg,
            )

            def send(number: int) -> str:
                return service.ingest_document(
                    ExtractDocumentRequest(
                        source_id=f"race-{number}",
                        filename="race.txt",
                        content_text=(
                            "Document Type: invoice\nVendor: Summit Electrical Works\n"
                            f"Invoice Number: RACE-{number}\nPO Reference: PO-SB-1003\n"
                            "Issue Date: 2026-12-12\nSubtotal: $4000.00\nTotal: $4000.00"
                        ),
                    )
                ).status

            with ThreadPoolExecutor(4) as pool:
                statuses = sorted(pool.map(send, range(4)))
            assert statuses == ["needs_review", "needs_review", "needs_review", "posted"]
        finally:
            app_engine.dispose()
