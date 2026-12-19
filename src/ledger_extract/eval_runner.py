"""Extraction accuracy and accounting validation benchmark: 30 text documents and 8 scans."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from ledger_extract.config import PROJECT_DIR, Settings
from ledger_extract.db import build_engine, build_session_factory, session_scope
from ledger_extract.erp_connector import LocalMockERPConnector
from ledger_extract.extractors import DocumentExtractor, FakeExtractor, build_extractor
from ledger_extract.models import (
    Base,
    DocumentOutcome,
    ExtractDocumentRequest,
    PurchaseOrderRecord,
)
from ledger_extract.ocr import DocumentReader, build_document_reader
from ledger_extract.service import LedgerExtractService

DEFAULT_DATASET_PATH = PROJECT_DIR / "evals" / "dataset.json"
SCANS_DATASET_PATH = PROJECT_DIR / "evals" / "images" / "dataset.json"
DEFAULT_RESULTS_PATH = PROJECT_DIR / "evals" / "latest_results.json"


def _seed_eval_pos(factory: Any) -> None:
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


def run_eval_suite(
    *,
    dataset_path: Path = DEFAULT_DATASET_PATH,
    offline: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Text documents always; scanned images too when a live OCR service is configured."""
    cfg = settings or Settings()
    extractor: DocumentExtractor = FakeExtractor() if offline else build_extractor(cfg)
    reader = None if offline else build_document_reader(cfg)
    suites = [("text", dataset_path)]
    if reader is not None:
        suites.append(("scans", SCANS_DATASET_PATH))

    def run(suite: tuple[str, Path]) -> dict[str, Any]:
        return _run_cases(suite[1], extractor=extractor, reader=reader, settings=cfg)

    # Each set has its own database; documents inside a set depend on the ones before them.
    with ThreadPoolExecutor(max_workers=2) as pool:
        reports = dict(zip([name for name, _ in suites], pool.map(run, suites), strict=True))

    return {
        "measured_at": datetime.now(UTC).date().isoformat(),
        "mode": "offline" if offline else "live",
        "provider": "fake" if offline else cfg.extractor_provider,
        "model": extractor.model_name,
        "total": sum(r["total"] for r in reports.values()),
        "passed": sum(r["passed"] for r in reports.values()),
        "sets": reports,
    }


def _run_cases(
    dataset_path: Path,
    *,
    extractor: DocumentExtractor,
    reader: DocumentReader | None,
    settings: Settings,
) -> dict[str, Any]:
    cases: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))
    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = build_session_factory(engine)
    _seed_eval_pos(factory)
    svc = LedgerExtractService(
        session_factory=factory,
        extractor=extractor,
        erp=LocalMockERPConnector(),
        settings=settings,
        reader=reader,
    )

    results: list[dict[str, Any]] = []
    outcomes: list[DocumentOutcome] = []
    field_checks = 0
    field_matches = 0
    for case in cases:
        if "file" in case:
            data = (dataset_path.parent / case["file"]).read_bytes()
            outcome = svc.ingest_file(case["file"], data)
        else:
            outcome = svc.ingest_document(
                ExtractDocumentRequest(
                    source_id=case["source_id"],
                    filename=case["filename"],
                    content_text=case["content_text"],
                )
            )
        outcomes.append(outcome)

        failures: list[str] = []
        expected = case["expected"]
        for field_key in ("document_type", "vendor_name", "document_number", "total_amount"):
            if field_key in expected:
                field_checks += 1
                actual_val = getattr(outcome, field_key)
                if actual_val.casefold() == expected[field_key].casefold():
                    field_matches += 1
                else:
                    failures.append(f"{field_key}: expected={expected[field_key]} got={actual_val}")
        if outcome.status != expected["status"]:
            failures.append(f"status: expected={expected['status']} got={outcome.status}")
        failures += [
            f"missing_reason:{wanted} got={outcome.review_reasons}"
            for wanted in expected.get("must_contain_reasons", [])
            if not any(
                w in r
                for w in ([wanted] if isinstance(wanted, str) else wanted)  # a list: any of these
                for r in outcome.review_reasons
            )
        ]
        results.append({"id": case["id"], "passed": not failures, "failures": failures})

    engine.dispose()
    passed = sum(1 for r in results if r["passed"])
    return {
        "total": len(results),
        "passed": passed,
        "pass_rate_pct": round(passed / len(results) * 100.0, 2),
        "field_accuracy_pct": round(field_matches / field_checks * 100.0, 2),
        "avg_latency_ms": round(sum(o.latency_ms for o in outcomes) / len(outcomes)),
        "avg_cost_usd": round(sum(o.cost_usd for o in outcomes) / len(outcomes), 5),
        "cases": results,
    }


def save_eval_results(report: dict[str, Any], output_path: Path = DEFAULT_RESULTS_PATH) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
