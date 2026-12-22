"""FastAPI HTTP API and Review Workbench UI for Swanvik Ledger Extract."""

from __future__ import annotations

import hmac
import logging
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from ledger_extract.config import Settings
from ledger_extract.db import build_engine, build_session_factory
from ledger_extract.erp_connector import ERPConnector, build_erp_connector
from ledger_extract.errors import NotFoundError, ProviderError, ValidationError
from ledger_extract.extractors import DocumentExtractor, build_extractor
from ledger_extract.models import (
    DocumentDetail,
    DocumentOutcome,
    ExtractDocumentRequest,
    RejectDocumentRequest,
    ReviewApprovalRequest,
)
from ledger_extract.ocr import DocumentReader, build_document_reader
from ledger_extract.service import LedgerExtractService

logger = logging.getLogger("ledger_extract")

STATIC_INDEX = Path(__file__).resolve().parent / "static" / "index.html"
MAX_UPLOAD_BYTES = 4 * 1024 * 1024


def create_app(
    *,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
    extractor: DocumentExtractor | None = None,
    erp: ERPConnector | None = None,
    reader: DocumentReader | None = None,
) -> FastAPI:
    cfg = settings or Settings()
    if session_factory is None:
        engine = build_engine(cfg.database_url_app)
        session_factory = build_session_factory(engine)
    reader = reader or build_document_reader(cfg)
    svc = LedgerExtractService(
        session_factory=session_factory,
        extractor=extractor or build_extractor(cfg),
        erp=erp or build_erp_connector(cfg),
        settings=cfg,
        reader=reader,
    )

    app = FastAPI(title="Swanvik Ledger Extract", version="1.0.0")

    def _require_key(x_api_key: str | None) -> None:
        if not x_api_key or not hmac.compare_digest(x_api_key, cfg.api_key.get_secret_value()):
            raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")

    def _require_automation_on() -> None:
        if cfg.automation_paused:
            # Kill switch: nothing is extracted or posted; the sender keeps the document.
            raise HTTPException(
                status_code=503, detail="Automatic extraction is paused. Nothing was posted."
            )

    @app.exception_handler(ProviderError)
    def provider_error(_: Request, exc: ProviderError) -> JSONResponse:
        logger.warning("provider error: %s", exc)
        return JSONResponse(
            status_code=502, content={"detail": "An external service failed. Nothing was posted."}
        )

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
            "file_upload": reader is not None,
            "automation": "paused" if cfg.automation_paused else "on",
        }

    @app.post("/api/v1/documents/extract", response_model=DocumentOutcome)
    def extract_document(
        req: ExtractDocumentRequest,
        x_api_key: str | None = Header(default=None),
    ) -> DocumentOutcome:
        _require_key(x_api_key)
        _require_automation_on()
        return svc.ingest_document(req)

    @app.post("/api/v1/documents/upload", response_model=DocumentOutcome)
    async def upload_document(
        request: Request,
        filename: str = Query(min_length=1, max_length=255),
        x_api_key: str | None = Header(default=None),
    ) -> DocumentOutcome:
        """The request body is the file itself: PDF, PNG or JPEG, up to 4 MB."""
        _require_key(x_api_key)
        _require_automation_on()
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail="The file is larger than 4 MB")
        try:
            return await run_in_threadpool(svc.ingest_file, filename, bytes(data))
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/v1/documents/{document_id}", response_model=DocumentDetail)
    def get_document(
        document_id: int, x_api_key: str | None = Header(default=None)
    ) -> DocumentDetail:
        _require_key(x_api_key)
        try:
            return svc.get_document(document_id)
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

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
