# CLAUDE.md — Swanvik Ledger Extract (`erp-doc-extract`)

Document extraction, deterministic accounting validation, human review, and ERP/QuickBooks posting for **Swanvik Builders**.
Swanvik Builders is a fictional construction company (part of Swanvik Group); all data is synthetic.

## Commands
- Setup: `uv sync` then `cp .env.example .env`
- Run the stack: `docker compose up -d --build` (app on `127.0.0.1:8000`)
- Run locally without Docker: `uv run ledger-extract serve`
- Migrate + seed (Alembic, least-privilege role, purchase orders): `uv run ledger-extract bootstrap`
- Tests: `uv run pytest` (unit + API, >=80% branch coverage) and `uv run pytest -m postgres --no-cov` (needs Docker)
- Lint / format / types: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`
- Evals: `uv run ledger-extract eval --offline`
- Smoke test a running stack: `uv run python scripts/smoke.py`

## Layout
- `src/ledger_extract/` — API (`api.py`), service flow (`service.py`), rules (`validator.py`), extractors, ERP connectors, settings
- `migrations/` — Alembic migrations (never edit existing versions; add a new one)
- `tests/` — `unit/`, `integration/` (Postgres via Testcontainers), `e2e/` (compose stack)
- `evals/` — 30-document benchmark and latest results
- `infra/` — Terraform for Azure Container Apps; `docs/adr/` — decisions; `docs/specs/`, `docs/plans/` — design and plan

## Conventions
- Accounting rules (line/tax math, PO vendor, PO status, PO balance, duplicates, confidence) live in `validator.py` as pure functions; never move them into prompts.
- A reviewer override waives only the PO amount variance; vendor, PO status and unknown-PO checks always apply.
- Money is `Decimal`, never `float`.
- Secrets are `SecretStr`; `APP_ENV=production` refuses the public local defaults in `.env.example`.
- Tests and evals use the fake extractor and mock ERP; never call live models or QuickBooks in CI.
- Logging is JSON on stderr through `log_setup.py` redaction; pass `log_config=None` to `uvicorn.run`.

## Don'ts
- No secrets, real company names, real people or real emails; use `example.com` and `555-01xx` numbers.
- Don't use the words "demo", "demos", "portfolio", "sample project", "freelance" or "freelancing" in committed files (CI checks this, except in this file).
- No new dependencies without a reason in the PR description.

## Definition of Done
- `ruff`, `mypy`, `pytest` and the offline evals pass.
- README, ADRs or specs updated when behaviour or a decision changes.
