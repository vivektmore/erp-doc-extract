# ADR 0006: Confidence Measured from the Scan

- Status: Accepted
- Date: 2026-12-19

## Context
Fields below a confidence threshold go to a person. Language models asked to score their own answers return high numbers even when they are wrong, so a self-reported score can't protect the ledger.

## Decision
Confidence is computed in code. A value that isn't printed in the document's text scores 0. Otherwise it gets the OCR confidence of its least certain word. The model can only lower a score, by listing a field as unclear.

## Alternatives considered
- Scores reported by the model: not related to whether the value is right.
- Document Intelligence's prebuilt invoice model: returns field confidences, but doesn't cover subcontractor claims and costs more per page.

## Consequences
Invented or "corrected" amounts are caught, and reviewers see which field is doubtful. Dates are normalized by the model, so they can't be matched to the text and rely on the unclear list and on the reviewer.
