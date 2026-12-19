# Swanvik Ledger Extract (`erp-doc-extract`)

Automated document extraction, deterministic accounting validation, human review queue, and ERP/QuickBooks posting pipeline for **Swanvik Builders**.

## What It Does
- **Structured Extraction:** Parses vendor invoices, purchase orders (POs), and subcontractor claim forms into typed line items and header fields with per-field confidence scores (`FakeExtractor` locally, or `AzureDocIntelExtractor` / `OllamaExtractor`).
- **Deterministic Accounting Guardrails:** Validates line-item sums against subtotal, verifies `subtotal + tax == total` (`Decimal` math), checks PO vendor & 5% balance tolerance, blocks duplicate `(vendor, document_number)` postings, and routes low-confidence fields (`< 0.85`) to human review.
- **Human Review Workbench & Pluggable ERP:** Built-in UI at `/` for reviewing and patching flagged records before idempotent posting to `LocalMockERPConnector` (Postgres) or `QuickBooksOnlineConnector`.

## Architecture
```mermaid
flowchart LR
  DOC[Invoice / PO / Claim] --> API[FastAPI Extract API]
  API --> EXT[Azure DocIntel + OpenAI / Fake]
  EXT --> VAL[Deterministic Validator]
  VAL -->|Clean| ERP[QuickBooks Online / Mock ERP]
  VAL -->|Flagged| REV[Human Review Queue UI]
  REV -->|Approved| ERP
```
Documents enter via `/api/v1/documents/extract`, pass through the pluggable extractor and deterministic `Decimal` validator, and either auto-post idempotently to the ERP or pause in the Human Review Queue until a reviewer verifies or corrects flagged fields.

## Quick Start
```bash
cp .env.example .env
docker compose up -d --build
uv run python scripts/smoke.py
```

## Failure Modes
| Failure / Edge Case | Handling |
|---|---|
| Line-item sum or `subtotal + tax != total` | Routed to `needs_review` with explicit math mismatch reason |
| Duplicate `(vendor_name, document_number)` | Flagged as `duplicate_document` before reaching ERP |
| PO overage (> 5%) or vendor mismatch | Routed to `needs_review`; prompt injection cannot bypass Python gate |
| Low-confidence OCR field (< 0.85) | Flagged with per-field confidence score for human verification |
| Re-submitted `source_id` | Returns existing extraction/ERP record idempotently |

## Numbers (Measured 2026-12-18, Offline Benchmark)
| Metric | Result |
|---|---|
| Unit & integration tests | 8 passed |
| Branch coverage | 82.80% (gate >= 80%) |
| 30-document benchmark | 30 / 30 passed (100.0%) |
| Field-level extraction accuracy | 100.0% |
| Avg offline latency | 4.25 ms |

## Tech Stack
Python 3.12, `uv`, FastAPI, SQLAlchemy 2.x, Alembic, PostgreSQL 16, Pydantic v2, Azure Document Intelligence / Azure OpenAI, QuickBooks Online API, Docker, Terraform, GitHub Actions.

## Project Structure
- `src/ledger_extract/` — FastAPI API, extractors, deterministic validator, ERP connectors, service, review UI
- `migrations/` — Alembic schema & least-privilege `ledger_rw` role
- `evals/` — 30-document accuracy benchmark (`dataset.json`) and measured results (`latest_results.json`)
- `docs/specs/`, `docs/plans/`, `docs/adr/` — accepted design spec, implementation plan, and 5 ADRs
- `infra/` — Azure Container Apps Terraform with Postgres 16 sidecar

## ADRs & Design Docs
- Design Spec: `docs/specs/2026-12-18-erp-doc-extract-design.md`
- Implementation Plan: `docs/plans/2026-12-18-erp-doc-extract-plan.md`
- `docs/adr/0001-pluggable-ocr-llm-extractor.md`
- `docs/adr/0002-deterministic-accounting-validation.md`
- `docs/adr/0003-human-review-queue-and-corrections.md`
- `docs/adr/0004-idempotent-erp-connector-protocol.md`
- `docs/adr/0005-azure-postgres-sidecar-and-least-privilege-roles.md`

## Deploy to Azure
Provision the Azure Container App (with Postgres 16 sidecar and `min_replicas = 0`) from `infra/` via `terraform init && terraform apply` (set `budget_contact_emails` in a git-ignored `terraform.tfvars` so the $20/$40 budget alerts reach you), then push a semantic version tag (`git tag v1.0.0 && git push origin v1.0.0`) to trigger `.github/workflows/deploy.yml` (GHCR push, Azure OIDC update, and `/health` + smoke verification). Tear down all cloud resources cleanly at any time with `terraform destroy` inside `infra/`.

## Possible Next Steps
- Connect a QuickBooks Online sandbox OAuth token and Azure Document Intelligence PDF layout endpoint.
- Add multi-currency FX normalization and batch CSV export for month-end close.

## Production & Engineering Standards
- **Privacy-Safe Financial & PII Logging:** A shared redaction filter ([`log_setup.py`](src/ledger_extract/log_setup.py)) scrubs URL query strings, `Authorization` headers, API keys, emails, phone numbers, and IBAN/bank identifiers before log emission, verified by unit tests ([`test_logging.py`](tests/unit/test_logging.py)).
- **Deterministic Accounting Guardrails:** Exact `Decimal` line-item/tax math, PO vendor, open-status and cumulative 5% balance checks, duplicate `(vendor, document_number)` blocking, and `< 0.85` confidence review routing are enforced in Python ([`validator.py`](src/ledger_extract/validator.py)) outside the model.
- **Pluggable Extraction & Idempotent ERP Posting:** Clean protocols separate OCR/LLM extractors ([`extractors.py`](src/ledger_extract/extractors.py)) from idempotent ERP connectors ([`erp_connector.py`](src/ledger_extract/erp_connector.py)), keeping local runs zero-key while swapping cleanly to Azure Document Intelligence and QuickBooks Online.
- **Automated Quality Gates & Offline Benchmark:** Every pull request runs `ruff`, `mypy --strict`, `pytest` (`>= 80%` branch coverage gate), real PostgreSQL tests, a 30-document extraction/validation benchmark ([`evals/dataset.json`](evals/dataset.json)), `gitleaks`, `pip-audit`, a banned-word check, Docker build + Trivy image scan, and Terraform validation ([`ci.yml`](.github/workflows/ci.yml)).
- **Least-Privilege Data & Zero-Secret Azure Delivery:** Database migrations ([`migrations/`](migrations/)) enforce a least-privilege application role, `compose.yaml` binds ports strictly to `127.0.0.1`, and [`deploy.yml`](.github/workflows/deploy.yml) gates releases on CI using passwordless Azure OIDC against [`infra/`](infra/) Terraform.

## Adapting This for Your Team
This codebase is built to drop into existing finance and AP workflows: wire Azure Document Intelligence and Azure OpenAI (or Ollama), implement your ERP target (QuickBooks Online, Xero, NetSuite, or SAP) behind `ERPConnector`, adjust PO tolerance and approval thresholds in `validator.py`, and deploy into your Azure subscription via `infra/`.

---
*All company names, vendors, invoices, purchase orders, and contacts belong to fictional Swanvik Builders (Swanvik Group) and use synthetic data.*

**Hire me:** [LinkedIn](https://www.linkedin.com/in/vivektmore/) · vivektmore@gmail.com
