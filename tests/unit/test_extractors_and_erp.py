from __future__ import annotations

import pytest
from pydantic import ValidationError as PydanticValidationError

from ledger_extract.config import Settings
from ledger_extract.erp_connector import LocalMockERPConnector, build_erp_connector
from ledger_extract.extractors import FakeExtractor, OllamaExtractor, build_extractor


def test_fake_extractor_parses_invoice_po_and_claim() -> None:
    ext = FakeExtractor()
    inv = ext.extract(
        "inv.pdf",
        "Document Type: invoice\nVendor: Acme\nInvoice Number: INV-9\n"
        "- Nails | qty=2 | unit=$50.00 | amount=$100.00\nTax: $8.00",
    )
    assert inv.document_type == "invoice"
    assert str(inv.subtotal_amount) == "100.00"
    assert str(inv.total_amount) == "108.00"

    po = ext.extract("po.pdf", "Document Type: purchase_order\nVendor: Steel\nPO Number: PO-1")
    assert po.document_type == "purchase_order"
    assert po.po_number is None

    clm = ext.extract(
        "claim_blurry.pdf",
        "Document Type: claim\nNotes: blurry scan unclear po\nContractor: Crew\n"
        "Claim Number: CLM-1\nPO Reference: PO-1\nTotal: $500.00",
    )
    assert clm.document_type == "claim"
    assert clm.field_confidences["total_amount"] < 0.85
    assert clm.field_confidences["po_number"] < 0.85


def test_builders_validate_missing_credentials() -> None:
    assert isinstance(build_extractor(Settings(extractor_provider="fake")), FakeExtractor)
    assert isinstance(build_extractor(Settings(extractor_provider="ollama")), OllamaExtractor)
    with pytest.raises(PydanticValidationError, match="AZURE_OPENAI_API_KEY"):
        Settings(extractor_provider="azure")

    assert isinstance(build_erp_connector(Settings(erp_backend="mock_erp")), LocalMockERPConnector)
    with pytest.raises(PydanticValidationError, match="QBO_ACCESS_TOKEN"):
        Settings(erp_backend="quickbooks")
