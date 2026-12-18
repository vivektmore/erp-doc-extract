# ADR 0003: Human Review Queue with Re-Validation on Approval

## Context
Low-confidence OCR fields and PO mismatches require human sign-off before hitting accounting ledgers.

## Decision
Store flagged documents in `needs_review` with structured `review_reasons` and `field_confidences`. Human reviewers can patch extracted fields and approve via `POST /api/v1/documents/{id}/review`, which records an audit trail and posts to the ERP.

## Consequences
Every ERP entry has either clean automated validation or an explicit reviewer audit record.
