"""Domain errors for Swanvik Ledger Extract."""

from __future__ import annotations


class LedgerExtractError(Exception):
    """Base application error."""


class NotFoundError(LedgerExtractError):
    """Requested resource does not exist."""


class ValidationError(LedgerExtractError):
    """Document or state transition is invalid."""


class ProviderError(LedgerExtractError):
    """External OCR, LLM, or ERP connector failure."""
