"""Smoke test against a running Swanvik Ledger Extract instance."""

from __future__ import annotations

import os
import sys

import httpx

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8000")
API_KEY = os.environ.get("API_KEY", "lex_local_development_key_not_secret")


def main() -> int:
    headers = {"X-API-Key": API_KEY}
    with httpx.Client(base_url=BASE_URL, timeout=15.0) as client:
        health = client.get("/health")
        health.raise_for_status()

        # 1. Clean invoice -> auto-posted
        clean = client.post(
            "/api/v1/documents/extract",
            headers=headers,
            json={
                "source_id": "smoke-clean-001",
                "filename": "smoke_clean.pdf",
                "content_text": (
                    "Document Type: invoice\n"
                    "Vendor: Apex Concrete Mix\n"
                    "Invoice Number: INV-SMOKE-01\n"
                    "PO Reference: PO-SB-1002\n"
                    "Issue Date: 2026-12-16\n"
                    "- Concrete | qty=10 | unit=$200.00 | amount=$2000.00\n"
                    "Subtotal: $2000.00\n"
                    "Tax: $160.00\n"
                    "Total: $2160.00"
                ),
            },
        )
        clean.raise_for_status()
        assert clean.json()["status"] == "posted"

        # 2. Low-confidence invoice -> needs_review -> human approves -> posted
        flagged = client.post(
            "/api/v1/documents/extract",
            headers=headers,
            json={
                "source_id": "smoke-flag-001",
                "filename": "blurry_smoke.pdf",
                "content_text": (
                    "Document Type: invoice\n"
                    "Notes: blurry scan low_confidence\n"
                    "Vendor: Redwood Timber Supply\n"
                    "Invoice Number: INV-SMOKE-02\n"
                    "Issue Date: 2026-12-16\n"
                    "Subtotal: $500.00\n"
                    "Tax: $40.00\n"
                    "Total: $540.00"
                ),
            },
        )
        flagged.raise_for_status()
        doc_id = flagged.json()["document_id"]
        assert flagged.json()["status"] == "needs_review"

        reviewed = client.post(
            f"/api/v1/documents/{doc_id}/review",
            headers=headers,
            json={"reviewer_email": "ap-lead@swanvik.example.com"},
        )
        reviewed.raise_for_status()
        assert reviewed.json()["status"] == "posted"

    sys.stdout.write("Smoke test passed.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
