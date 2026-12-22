"""The kill switch stops extraction and ERP posting but keeps reads working."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from ledger_extract.api import create_app
from ledger_extract.config import Settings


def test_paused_service_extracts_and_posts_nothing(
    session_factory: sessionmaker[Session], settings: Settings
) -> None:
    paused = settings.model_copy(update={"automation_paused": True})
    client = TestClient(create_app(settings=paused, session_factory=session_factory))
    headers = {"X-API-Key": settings.api_key.get_secret_value()}

    assert client.get("/health").json()["automation"] == "paused"
    res = client.post(
        "/api/v1/documents/extract",
        headers=headers,
        json={"source_id": "k-1", "filename": "inv.pdf", "content_text": "Vendor: X"},
    )
    assert res.status_code == 503
    upload = client.post(
        "/api/v1/documents/upload?filename=a.pdf", headers=headers, content=b"%PDF-1.4"
    )
    assert upload.status_code == 503
    assert client.get("/api/v1/erp/entries", headers=headers).status_code == 200
    assert client.get("/api/v1/documents", headers=headers).json()["documents"] == []


def test_health_reports_automation_on_by_default(
    session_factory: sessionmaker[Session], settings: Settings
) -> None:
    client = TestClient(create_app(settings=settings, session_factory=session_factory))
    assert client.get("/health").json()["automation"] == "on"
