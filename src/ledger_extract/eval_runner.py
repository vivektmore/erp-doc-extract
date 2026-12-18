"""30-document extraction accuracy and accounting validation evaluation harness."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from ledger_extract.config import Settings
from ledger_extract.db import build_engine, build_session_factory, session_scope
from ledger_extract.erp_connector import LocalMockERPConnector
from ledger_extract.extractors import DocumentExtractor, FakeExtractor, build_extractor
from ledger_extract.models import Base, ExtractDocumentRequest, PurchaseOrderRecord
from ledger_extract.service import LedgerExtractService

DEFAULT_DATASET_PATH = Path(__file__).resolve().parents[2] / "evals" / "dataset.json"
DEFAULT_RESULTS_PATH = Path(__file__).resolve().parents[2] / "evals" / "latest_results.json"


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
    cfg = settings or Settings()
    extractor: DocumentExtractor = FakeExtractor() if offline else build_extractor(cfg)
    cases: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))

    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = build_session_factory(engine)
    _seed_eval_pos(factory)
    svc = LedgerExtractService(
        session_factory=factory,
        extractor=extractor,
        erp=LocalMockERPConnector(),
        settings=cfg,
    )

    results: list[dict[str, Any]] = []
    latencies: list[float] = []
    field_checks = 0
    field_matches = 0

    for case in cases:
        t0 = time.perf_counter()
        outcome = svc.ingest_document(
            ExtractDocumentRequest(
                source_id=case["source_id"],
                filename=case["filename"],
                content_text=case["content_text"],
            )
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(elapsed_ms)

        failures: list[str] = []
        expected = case["expected"]

        for field_key in ("document_type", "vendor_name", "document_number", "total_amount"):
            if field_key in expected:
                field_checks += 1
                actual_val = getattr(outcome, field_key)
                if actual_val == expected[field_key]:
                    field_matches += 1
                else:
                    failures.append(f"{field_key}: expected={expected[field_key]} got={actual_val}")

        if outcome.status != expected["status"]:
            failures.append(f"status: expected={expected['status']} got={outcome.status}")

        for req_reason in expected.get("must_contain_reasons", []):
            if not any(req_reason in r for r in outcome.review_reasons):
                failures.append(f"missing_reason:{req_reason}")

        results.append(
            {
                "id": case["id"],
                "passed": len(failures) == 0,
                "failures": failures,
                "latency_ms": round(elapsed_ms, 2),
            }
        )

    engine.dispose()
    passed_count = sum(1 for r in results if r["passed"])
    return {
        "measured_at": datetime.now(UTC).date().isoformat(),
        "mode": "offline" if offline else "live",
        "provider": "fake" if offline else cfg.extractor_provider,
        "model": extractor.model_name,
        "total": len(results),
        "passed": passed_count,
        "pass_rate_pct": round((passed_count / len(results)) * 100.0, 2) if results else 0.0,
        "field_accuracy_pct": (
            round((field_matches / field_checks) * 100.0, 2) if field_checks else 0.0
        ),
        "avg_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
        "cases": results,
    }


def save_eval_results(report: dict[str, Any], output_path: Path = DEFAULT_RESULTS_PATH) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
