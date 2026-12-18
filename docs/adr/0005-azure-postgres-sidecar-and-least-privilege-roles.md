# ADR 0005: Azure Container Apps Postgres Sidecar and Least-Privilege Roles

## Context
Matches the Swanvik Group deployment standard: zero idle cost (`min_replicas = 0`) and strict separation between migration DDL (`ledger` admin) and runtime DML (`ledger_app` role).

## Decision
Deploy on Azure Container Apps with a Postgres 16 sidecar (`EmptyDir`), run `ledger-extract bootstrap` at startup to apply Alembic migrations and grant `ledger_rw` to `ledger_app`, then serve traffic using `DATABASE_URL_APP`.

## Consequences
Runtime API handlers cannot execute DDL, and infrastructure cost stays near zero when idle.
