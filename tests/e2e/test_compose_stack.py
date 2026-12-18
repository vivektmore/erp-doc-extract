from __future__ import annotations

import os

import httpx
import pytest


@pytest.mark.e2e
def test_compose_health_and_extract() -> None:
    base_url = os.environ.get("BASE_URL", "http://127.0.0.1:8000")
    api_key = os.environ.get("API_KEY", "lex_local_development_key_not_secret")
    with httpx.Client(base_url=base_url, timeout=15.0) as client:
        assert client.get("/health").status_code == 200
        res = client.get("/api/v1/purchase-orders", headers={"X-API-Key": api_key})
        assert res.status_code == 200
        assert len(res.json()["purchase_orders"]) >= 3
