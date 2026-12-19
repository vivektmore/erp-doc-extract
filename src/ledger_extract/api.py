"""FastAPI HTTP API and Review Workbench UI for Swanvik Ledger Extract."""

from __future__ import annotations

import hmac
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from ledger_extract.config import Settings
from ledger_extract.db import build_engine, build_session_factory
from ledger_extract.erp_connector import ERPConnector, build_erp_connector
from ledger_extract.errors import NotFoundError, ValidationError
from ledger_extract.extractors import DocumentExtractor, build_extractor
from ledger_extract.models import (
    DocumentOutcome,
    ExtractDocumentRequest,
    RejectDocumentRequest,
    ReviewApprovalRequest,
)
from ledger_extract.service import LedgerExtractService

STATIC_INDEX = Path(__file__).resolve().parent / "static" / "index.html"


def create_app(
    *,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    extractor: DocumentExtractor | None = None,
    erp: ERPConnector | None = None,
) -> FastAPI:
    cfg = settings or Settings()
    if session_factory is None:
        engine = build_engine(cfg.database_url_app)
        session_factory = build_session_factory(engine)
    svc = LedgerExtractService(
        session_factory=session_factory,
        extractor=extractor or build_extractor(cfg),
        erp=erp or build_erp_connector(cfg),
        settings=cfg,
    )

    app = FastAPI(title="Swanvik Ledger Extract", version="0.1.0")

    def _require_key(x_api_key: str | None) -> None:
        if not x_api_key or not hmac.compare_digest(x_api_key, cfg.api_key.get_secret_value()):
            raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        return HTMLResponse(STATIC_INDEX.read_text(encoding="utf-8"))

    @app.get("/health", response_model=None)
    def health() -> dict[str, Any] | JSONResponse:
        try:
            with session_factory() as session:
                session.execute(text("SELECT 1"))
        except Exception:
            return JSONResponse(
                status_code=503,
                content={"status": "unavailable", "service": "swanvik-ledger-extract"},
            )
        return {
            "status": "ok",
            "service": "swanvik-ledger-extract",
            "provider": cfg.extractor_provider,
            "erp_backend": cfg.erp_backend,
        }

    @app.post("/api/v1/documents/extract", response_model=DocumentOutcome)
    def extract_document(
        req: ExtractDocumentRequest,
        x_api_key: str | None = Header(default=None),
    ) -> DocumentOutcome:
        _require_key(x_api_key)
        return svc.ingest_document(req)

    @app.post("/api/v1/documents/{document_id}/review", response_model=DocumentOutcome)
    def review_document(
        document_id: int,
        req: ReviewApprovalRequest,
        x_api_key: str | None = Header(default=None),
    ) -> DocumentOutcome:
        _require_key(x_api_key)
        try:
            return svc.submit_review(document_id, req)
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/v1/documents/{document_id}/reject", response_model=DocumentOutcome)
    def reject_document(
        document_id: int,
        req: RejectDocumentRequest,
        x_api_key: str | None = Header(default=None),
    ) -> DocumentOutcome:
        _require_key(x_api_key)
        try:
            return svc.reject_document(document_id, req)
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/v1/documents")
    def list_documents(x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
        _require_key(x_api_key)
        return {"documents": [d.model_dump() for d in svc.list_documents()]}

    @app.get("/api/v1/erp/entries")
    def list_erp_entries(x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
        _require_key(x_api_key)
        return {"entries": svc.list_erp_entries()}

    @app.get("/api/v1/purchase-orders")
    def list_purchase_orders(x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
        _require_key(x_api_key)
        return {"purchase_orders": svc.list_purchase_orders()}

    return app
