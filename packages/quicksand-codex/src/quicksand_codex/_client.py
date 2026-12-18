"""Host-side OpenAI client, request timing, and credential-free HTTP fixture."""

import os
from time import monotonic_ns
from uuid import uuid4

import httpx
from openai import APIStatusError, AsyncOpenAI

from ._fixture import offline_response


class DispatchClock:
    """Measure the first request at the HTTP transport boundary."""

    first_ns: int | None
    sent_ns: int | None

    def __init__(self) -> None:
        """Start with an empty clock for a fresh launch."""
        self.first_ns = None
        self.sent_ns = None

    def failure(self, error: APIStatusError, started_ns: int) -> RuntimeError:
        """Report a safe error code and preserve timing if the endpoint rejects a call."""
        details = [f"Responses API returned HTTP {error.status_code}"]
        if error.code in (
            "insufficient_quota",
            "rate_limit_exceeded",
            "model_not_found",
            "invalid_api_key",
            "invalid_request_error",
            "billing_hard_limit_reached",
            "unsupported_value",
        ):
            details.append(str(error.code))
        if self.first_ns is not None:
            details.append(f"dispatch {(self.first_ns - started_ns) / 1e6:.2f} ms")
        if self.sent_ns is not None:
            details.append(f"body written {(self.sent_ns - started_ns) / 1e6:.2f} ms")
        return RuntimeError(" | ".join(details))

    async def dispatch(self, request: httpx.Request) -> None:
        """Observe dispatch after SDK serialization, before transport."""
        if self.first_ns is None:
            self.first_ns = monotonic_ns()
            request.extensions["trace"] = self.trace

    async def trace(self, event: str, info: object) -> None:
        """Distinguish a live HTTP body write from an offline fixture."""
        if event.endswith(".send_request_body.complete") and self.sent_ns is None:
            self.sent_ns = monotonic_ns()


def host_client(*, dry_run: bool, clock: DispatchClock | None = None) -> AsyncOpenAI:
    """Construct one host SDK client with a bounded, non-redirecting transport."""
    key = f"offline-{uuid4()}" if dry_run else os.environ.get("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("Set OPENAI_API_KEY or use dry_run=True")
    transport = httpx.MockTransport(offline_response) if dry_run else None
    http = httpx.AsyncClient(
        transport=transport,
        trust_env=False,
        follow_redirects=False,
        event_hooks={"request": [clock.dispatch]} if clock else None,
        timeout=60,
    )
    return AsyncOpenAI(
        api_key=key,
        base_url="https://api.openai.com/v1",
        http_client=http,
        max_retries=0,
        timeout=60,
    )
