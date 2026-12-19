# Design Spec — Swanvik Ledger Extract (`ledgerextract-azure-docai`)

- **Status:** Accepted
- **Date:** 2026-12-18
- **Client:** Swanvik Builders (Swanvik Group)

## 1. Problem Statement
Swanvik Builders receives vendor invoices, purchase orders, and subcontractor claim forms as PDFs and emailed attachments. Manual entry into accounting/ERP introduces math errors, duplicate payments, and unapproved PO overages.

## 2. Approaches Evaluated
1. **Approach A (Selected): Python + FastAPI + Postgres + Pluggable OCR/LLM Extractor + Pluggable ERP Connector + Review Workbench UI.**
   - Deterministic Python validation engine enforces accounting math, PO matching, duplicate detection, and confidence thresholds independently of the LLM.
   - Zero-key local default (`FakeExtractor` + `LocalMockERPConnector`) runs full tests and 30-document accuracy evals in CI while swapping cleanly to Azure Document Intelligence + Azure OpenAI and QuickBooks Online via environment variables.
2. **Approach B: Low-code n8n orchestration calling stateless Python endpoints.**
   - Adds workflow-engine operational overhead and splits validation state across two systems.
3. **Approach C: Distributed Celery + Redis + LangGraph pipeline.**
   - Over-engineered for scale-to-zero Azure Container Apps (`min_replicas = 0`).

## 3. Core Workflow
1. `POST /api/v1/documents/extract` accepts document text/metadata (with idempotent `source_id`), runs `DocumentExtractor`, and passes extracted fields + confidence scores into `validator.py`.
2. **Validation checks:**
   - Required fields present (`vendor_name`, `document_number`, `total_amount`, `currency`, `issue_date`).
   - Line-item sum equals `subtotal_amount` and `subtotal_amount + tax_amount == total_amount` (tolerance `$0.01`).
   - Duplicate `(vendor_name, document_number)` rejected/flagged before ERP push.
   - If `po_number` is present, verify PO exists and invoice total does not exceed remaining PO balance by more than 5%.
   - Any field with confidence `< 0.85` (or any validation warning) sets status to `needs_review` with explicit `review_reasons`.
3. Clean documents (`status == auto_approved`) post immediately to `ERPConnector` (`status == posted`). Flagged documents wait in the Human Review Queue until `POST /api/v1/documents/{id}/review` (with optional field corrections) re-validates and posts, or `POST /api/v1/documents/{id}/reject` marks them rejected.

## 4. Quality & Safety Gates
- `ruff` (`E,F,I,B,UP,SIM,S,RUF,TD,FIX`), `mypy --strict`, `pytest` >= 80% branch coverage.
- 30-document offline benchmark (`evals/dataset.json`) verifying extraction accuracy, math checks, PO matching, duplicate blocking, low-confidence routing, and prompt-injection resistance.
