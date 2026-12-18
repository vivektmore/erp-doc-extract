from __future__ import annotations

import pytest
from sqlalchemy import text
from testcontainers.postgres import PostgresContainer

from ledger_extract.bootstrap import bootstrap
from ledger_extract.config import Settings
from ledger_extract.db import build_engine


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
        finally:
            app_engine.dispose()
