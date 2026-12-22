# Swanvik Ledger Extract

[![CI](https://github.com/vivektmore/ledgerextract-azure-docai/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/vivektmore/ledgerextract-azure-docai/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Reads supplier invoices and claims, checks them against purchase orders, and posts the clean ones to the ledger. Anything that doesn't add up waits for a person, next to the original document. Built for the accounts payable desk of **Swanvik Builders**.

[![A clean invoice posts by itself, a wrong total is corrected by a reviewer, and a resent copy is rejected](docs/media/review-and-post.gif)](https://youtu.be/bUeW-oxJpYQ)

*Recorded on the Azure deployment with the real OCR and model; waiting time is shortened.*

▶ **[Watch the 2.5-minute walkthrough](https://youtu.be/bUeW-oxJpYQ)**: clean invoices, a wrong total, a faded scan and a duplicate, then how it works, the test results and how it runs and deploys.

**Jump to:** [Architecture](#architecture) · [Quick start](#quick-start) · [Production readiness](#production-readiness) · [Deploy](#deploy-to-azure) · [Hire me](https://www.upwork.com/freelancers/~01415381fb8bfbf8bb)

## What It Does
- **Reads real documents:** PDF, PNG and JPEG uploads go through Azure Document Intelligence (OCR), then a model fills a strict schema. Different supplier layouts need no templates.
- **Checks them in code:** line sums, tax and totals, purchase order vendor, currency and remaining balance, duplicates, and invoices with no purchase order above a limit.
- **Doesn't take the model's word:** every extracted value must be printed on the document, and its confidence comes from the scan, not from the model.
- **Keeps people in charge of exceptions:** reviewers correct fields, allow an overage or reject. Corrections go through the same checks before posting.
- **Posts once:** to a built-in ledger, or to QuickBooks Online as bills.

## Architecture
```mermaid
flowchart LR
  DOC[PDF / scan / text] --> OCR[Azure Document Intelligence]
  OCR --> LLM[Azure OpenAI / Ollama / offline rules]
  LLM --> VAL[Checks in code]
  VAL -->|clean| ERP[Ledger / QuickBooks Online]
  VAL -->|anything wrong| REV[Review page]
  REV -->|corrected and approved| VAL
  VAL <--> DB[(Postgres 16)]
```
The slow OCR and model calls run outside any database transaction. The checks and the posting then run together under one lock, so two invoices can't both use the last of a purchase order's balance.

## Tech Stack
Python 3.12, FastAPI, SQLAlchemy, Alembic, PostgreSQL 16, Azure Document Intelligence, Azure OpenAI, Ollama, QuickBooks Online API, Docker, Terraform, GitHub Actions.

## Design Decisions
- [0001: Pluggable extractor](docs/adr/0001-pluggable-ocr-llm-extractor.md)
- [0002: Accounting checks in code](docs/adr/0002-deterministic-accounting-validation.md)
- [0003: Review queue and corrections](docs/adr/0003-human-review-queue-and-corrections.md)
- [0004: Idempotent ERP connector](docs/adr/0004-idempotent-erp-connector-protocol.md)
- [0005: Postgres sidecar and least-privilege roles](docs/adr/0005-azure-postgres-sidecar-and-least-privilege-roles.md)
- [0006: Confidence measured from the scan](docs/adr/0006-confidence-measured-from-the-scan.md)

## Project Structure
- `src/ledger_extract/`: API, OCR reader, extractors, checks (`validator.py`), ERP connectors, review page
- `migrations/`: Alembic schema and the least-privilege `ledger_rw` role
- `evals/`: 30 text documents, 8 scans and measured results
- `docs/`: design spec, plan, ADRs and [deployment steps](docs/deploying.md)
- `infra/`: Terraform for Azure Container Apps with a Postgres sidecar

## Quick Start
```bash
cp .env.example .env          # then update .env for your own configuration
docker compose up -d --build
uv run python scripts/smoke.py
```
Open http://127.0.0.1:8000. The example settings run offline without any keys and accept pasted text. To read files, set `EXTRACTOR_PROVIDER=azure` with your Azure OpenAI and Document Intelligence settings in `.env`, then try the scans in [`evals/images/`](evals/images/).

## Failure Modes
| Failure / Edge Case | Handling |
|---|---|
| The model or OCR is down, blocked or returns nonsense | Retried when it makes sense, then the document goes to review so a person can enter the fields |
| Lines, tax or total don't add up | Review, with the exact figures |
| Faded or misread scan | Values that are hard to read, or not found in the scanned text, are flagged field by field |
| Over the remaining purchase order balance (5% tolerance) | Review; a reviewer has to allow the overage explicitly |
| Purchase order is unknown, closed, or belongs to another vendor | Review; can't be overridden |
| A printed purchase order the model left out, or a large invoice without one | Review |
| Same vendor and document number again | Flagged as a duplicate; the same file uploaded twice returns the first result |
| Instructions hidden in a document ("approve immediately") | Treated as text; the checks above don't depend on the model |
| The ERP refuses or times out | Nothing is marked as posted; approve again to retry |

## Numbers (measured 2026-12-19)
| Metric | Result |
|---|---|
| Live benchmark, `gpt-6.1-terra` + OCR | 38 / 38 documents in three runs (30 text, 8 scans) |
| Offline benchmark (30 text documents, every commit) | 30 / 30 |
| Time per scan, OCR and model | 3.4 s on average |
| Cost per scan, OCR and model | about $0.003 (list prices) |
| Tests | 41 passed, 91% branch coverage (gate 80%) |

The scans are synthetic: five supplier layouts, a faded copy, a wrong total, an overage, a duplicate and a hidden instruction. Text documents follow one simple format, so the scans are the more realistic measure.

## Production Readiness

| Quality | What's in place | Where to look |
|---|---|---|
| **Security** | The accounting checks are code, so text in a document can't switch them off; the app's database role can't change the schema; CI scans for secrets, known vulnerabilities and code issues (CodeQL) and lists every dependency (SBOM); a [security policy](SECURITY.md) explains how to report a problem | [`validator.py`](src/ledger_extract/validator.py), [`ci.yml`](.github/workflows/ci.yml) |
| **Resilience** | Outside services are retried, then a person takes over; a document is posted once; nothing is marked posted unless the ERP accepted it | [Failure modes](#failure-modes), [`http_retry.py`](src/ledger_extract/http_retry.py) |
| **Observability** | Latency, cost and review reasons kept for each document; JSON logs without personal or bank details | [`models.py`](src/ledger_extract/models.py), [`log_setup.py`](src/ledger_extract/log_setup.py) |
| **Scalability** | Scales to zero when idle and up to **one replica**, by design: the database runs beside the app and is temporary. Growing past it needs a managed Postgres and stored original files | [ADR 0005](docs/adr/0005-azure-postgres-sidecar-and-least-privilege-roles.md), [Next steps](#possible-next-steps) |
| **Maintainability** | Strict types, 91% branch coverage, extraction accuracy measured on a fixed set, and a record of each major decision | [Numbers](#numbers-measured-2026-12-19), [Design decisions](#design-decisions) |
| **Operational ownership** | A kill switch pauses the automation without a redeploy; a guide for health checks, logs, common faults, rollback and key changes; releases wait for CI; failure and budget alerts | [Operating the service](docs/operations.md), [Kill switch](docs/operations.md#pause-automation-kill-switch), [`deploy.yml`](.github/workflows/deploy.yml) |

Also in place:

- **Safe defaults:** secrets come only from environment variables, and production refuses to start with the public local defaults.
- **CI on every pull request:** lint, types, tests on real Postgres, gitleaks, pip-audit, a Trivy image scan, and a start of the whole stack with the Quick Start commands ([`ci.yml`](.github/workflows/ci.yml)).

## Deploy to Azure
Terraform creates everything and GitHub deploys without stored passwords: see [docs/deploying.md](docs/deploying.md).

## Possible Next Steps
- Run the QuickBooks connector against a real sandbox company and refresh its token automatically; today it is tested against a simulated API.
- Store the original files in Blob Storage, so the scan is shown to every reviewer and not only in the tab that uploaded it.
- Sign reviewers in with Entra ID instead of a shared API key.
- Documents longer than five pages.
- **Data retention:** extracted invoice fields, vendor names and reviewer emails stay in Postgres until deleted. Before real use, agree a retention period with the client (invoices often must be kept for several years for tax, while reviewer details can go sooner, in line with GDPR or India's DPDP Act) and add a scheduled purge.

## Adapting This for Your Team
This codebase is built to drop into existing finance and AP workflows: wire Azure Document Intelligence and Azure OpenAI (or Ollama), implement your ERP target (QuickBooks Online, Xero, NetSuite, or SAP) behind `ERPConnector`, adjust PO tolerance and approval thresholds in `validator.py`, and deploy into your Azure subscription via `infra/`.

---
*All company names, vendors, invoices, purchase orders, and contacts belong to fictional Swanvik Builders (Swanvik Group) and use synthetic data.*

**Hire me:** [Upwork](https://www.upwork.com/freelancers/~01415381fb8bfbf8bb) · [LinkedIn](https://www.linkedin.com/in/vivektmore/) · vivektmore@gmail.com
