from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from ledger_extract.api import create_app
from ledger_extract.bootstrap import bootstrap
from ledger_extract.config import Settings
from ledger_extract.eval_runner import run_eval_suite, save_eval_results


def test_api_endpoints_and_auth(session_factory: sessionmaker[Session], settings: Settings) -> None:
    app = create_app(settings=settings, session_factory=session_factory)
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/api/v1/documents").status_code == 401

    headers = {"X-API-Key": settings.api_key.get_secret_value()}
    res = client.post(
        "/api/v1/documents/extract",
        headers=headers,
        json={
            "source_id": "api-1",
            "filename": "inv.pdf",
            "content_text": (
                "Document Type: invoice\nVendor: Redwood Timber Supply\n"
                "Invoice Number: INV-API-1\nPO Reference: PO-SB-1001\n"
                "Issue Date: 2026-12-12\nSubtotal: $1000.00\nTax: $80.00\nTotal: $1080.00"
            ),
        },
    )
    assert res.status_code == 200
    assert res.json()["status"] == "posted"

    # Flagged doc -> review & approve via API
    flagged = client.post(
        "/api/v1/documents/extract",
        headers=headers,
        json={
            "source_id": "api-2",
            "filename": "blurry.pdf",
            "content_text": (
                "Document Type: invoice\nNotes: blurry scan\nVendor: Apex Concrete Mix\n"
                "Invoice Number: INV-API-2\nIssue Date: 2026-12-12\n"
                "Subtotal: $500.00\nTax: $40.00\nTotal: $540.00"
            ),
        },
    )
    doc_id = flagged.json()["document_id"]
    assert flagged.json()["status"] == "needs_review"

    approved = client.post(
        f"/api/v1/documents/{doc_id}/review",
        headers=headers,
        json={"reviewer_email": "ap@swanvik.example.com"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "posted"

    # Reject unknown doc -> 404
    missing = client.post(
        "/api/v1/documents/9999/reject",
        headers=headers,
        json={"reviewer_email": "ap@swanvik.example.com", "reason": "none"},
    )
    assert missing.status_code == 404

    assert len(client.get("/api/v1/documents", headers=headers).json()["documents"]) == 2
    assert len(client.get("/api/v1/erp/entries", headers=headers).json()["entries"]) == 2
    assert (
        len(client.get("/api/v1/purchase-orders", headers=headers).json()["purchase_orders"]) == 3
    )


def test_sqlite_bootstrap_idempotent(tmp_path: Path) -> None:
    db_file = tmp_path / "boot.db"
    cfg = Settings(
        database_url_admin=f"sqlite:///{db_file}",
        database_url_app=f"sqlite:///{db_file}",
    )
    bootstrap(cfg)
    bootstrap(cfg)
    assert db_file.exists()


def test_offline_eval_suite_passes_30_cases(tmp_path: Path) -> None:
    report = run_eval_suite(offline=True)
    assert report["total"] == 30
    assert report["passed"] == 30
    assert report["sets"]["text"]["field_accuracy_pct"] == 100.0
    out = tmp_path / "results.json"
    save_eval_results(report, out)
    assert out.exists()
