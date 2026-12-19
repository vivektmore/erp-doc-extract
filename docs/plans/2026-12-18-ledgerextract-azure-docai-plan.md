# Implementation Plan — Swanvik Ledger Extract (`ledgerextract-azure-docai`)

> Companion to `docs/specs/2026-12-18-ledgerextract-azure-docai-design.md`.

## Phase 1: Schema, Roles & Configuration
- Initialize `pyproject.toml` (Python 3.12, `uv`, `ruff`, `mypy --strict`, `pytest-cov >= 80%`).
- Implement `config.py`, `errors.py`, `models.py`, `db.py` (`StaticPool` for in-memory SQLite tests), Alembic migration `0001_initial.py` (`ledger_rw` role), and `bootstrap.py` (seeded Swanvik Builders POs).
- Verify: `uv sync --python 3.12 && uv run mypy`.

## Phase 2: Extractors, Deterministic Validator & ERP Connectors
- Implement `extractors.py` (`FakeExtractor`, `AzureDocIntelExtractor`, `OllamaExtractor`).
- Implement `validator.py` (`Decimal` line-item sum check, `subtotal + tax == total`, PO vendor & 5% tolerance check, duplicate `(vendor, document_number)` block, `< 0.85` confidence gate).
- Implement `erp_connector.py` (`LocalMockERPConnector`, `QuickBooksOnlineConnector`).
- Verify: `uv run pytest tests/unit/`.

## Phase 3: Service Lifecycle, API & Review Workbench UI
- Implement `service.py` (ingest -> auto-post or `needs_review` -> human review with field patches & re-validation -> reject) and `api.py` + `static/index.html`.
- Verify: `uv run pytest tests/integration/test_api_and_evals.py`.

## Phase 4: 30-Document Benchmark, Containerization & Cloud Infra
- Build 30-document benchmark (`evals/dataset.json`, `eval_runner.py`) measuring case pass rate and field-level accuracy.
- Add `Dockerfile` (uid 10001), `compose.yaml`, `scripts/smoke.py`, Terraform (`infra/`), and GitHub Actions (`ci.yml`, `deploy.yml`).
- Verify: `uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest && uv run ledger-extract eval --offline`.
