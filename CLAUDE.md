# CLAUDE.md — Swanvik Ledger Extract (`erp-doc-extract`)

## Purpose
Document extraction, deterministic accounting validation, human-in-the-loop review, and ERP/QuickBooks posting service for **Swanvik Builders** (Swanvik Group).

## Conventions
- Fictional-client policy: all data belongs to fictional Swanvik Builders / Swanvik Group. Never use banned words ("demo", "demos", "portfolio", "sample project", "freelance", "freelancing") in committed files outside this rule. Use `example.com` emails and `555-0100`..`555-0199` phone numbers only.
- Quality gates: `uv run ruff format --check .`, `uv run ruff check .`, `uv run mypy`, `uv run pytest` (>=80% branch coverage), `uv run ledger-extract eval --offline`.
- Logging: structured JSON on `stderr`; pass `log_config=None` to `uvicorn.run`.
- Security: deterministic accounting math, PO matching, duplicate checks, and confidence thresholds are enforced in Python (`validator.py`) and cannot be bypassed by document text.
