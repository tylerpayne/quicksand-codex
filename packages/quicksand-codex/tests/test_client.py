"""Assert request timing, error privacy and the SDK client lifecycle."""

import asyncio
from time import monotonic_ns
from unittest.mock import patch

import httpx
import pytest
from openai import APIStatusError
from quicksand_codex._client import DispatchClock, host_client


def test_live_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mock HTTP below the live SDK client and keep body content out of diagnostics."""
    monkeypatch.setenv("OPENAI_API_KEY", "host-only")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://unintended.example/v1")
    clock = DispatchClock()
    started = monotonic_ns()

    async def reject(
        transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        assert str(request.url) == "https://api.openai.com/v1/responses"
        assert request.headers["Authorization"] == "Bearer host-only"
        assert b"host-only" not in request.content
        assert clock.first_ns and "trace" in request.extensions
        await clock.trace("http11.send_request_body.complete", None)
        return httpx.Response(
            429,
            json={"error": {"code": "insufficient_quota", "message": "private-data"}},
        )

    async def run() -> None:
        with patch.object(httpx.AsyncHTTPTransport, "handle_async_request", reject):
            async with host_client(dry_run=False, clock=clock) as client:
                with pytest.raises(APIStatusError) as failure:
                    await client.responses.create(model="demo", input="hello")
                message = str(clock.failure(failure.value, started))
                assert "429" in message and "insufficient_quota" in message
                assert "body written" in message and "dispatch" in message
                assert "private-data" not in message and "host-only" not in message
        assert client.is_closed()

    asyncio.run(run())


def test_no_live_transport_in_fixture(monkeypatch: pytest.MonkeyPatch) -> None:
    """The offline endpoint must never fall through to a network request."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    async def run() -> None:
        clock = DispatchClock()
        with patch.object(
            httpx.AsyncHTTPTransport,
            "handle_async_request",
            side_effect=AssertionError("live HTTP"),
        ):
            async with host_client(dry_run=True, clock=clock) as client:
                result = await client.responses.create(
                    model="test", input=[{"role": "user", "content": "hello"}]
                )
                assert result.output[0].type == "function_call"
                assert clock.first_ns is not None and clock.sent_ns is None

    asyncio.run(run())
