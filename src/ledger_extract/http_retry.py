"""One retry policy for calls to the model, the OCR service and QuickBooks."""

from __future__ import annotations

from typing import Any

import httpx
from tenacity import RetryCallState, retry, retry_if_exception, stop_after_attempt

MAX_RETRY_WAIT_SECONDS = 10.0


def _is_transient(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code == 429 or exc.response.status_code >= 500
    return isinstance(exc, httpx.TransportError)


def _retry_wait(state: RetryCallState) -> float:
    """Honour Retry-After when the service sends it, else back off; never wait long."""
    exc = state.outcome.exception() if state.outcome else None
    if isinstance(exc, httpx.HTTPStatusError):
        header = exc.response.headers.get("retry-after", "")
        if header.isdigit():
            return min(float(header), MAX_RETRY_WAIT_SECONDS)
    return min(0.5 * 2.0**state.attempt_number, MAX_RETRY_WAIT_SECONDS)


@retry(
    retry=retry_if_exception(_is_transient),
    stop=stop_after_attempt(3),
    wait=_retry_wait,
    reraise=True,
)
def request_with_retry(
    client: httpx.Client, method: str, url: str, **kwargs: Any
) -> httpx.Response:
    """Send a request, retrying throttling, server errors and dropped connections."""
    resp = client.request(method, url, **kwargs)
    resp.raise_for_status()
    return resp
