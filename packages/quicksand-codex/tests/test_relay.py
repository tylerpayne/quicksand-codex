"""Exercise live-mode protocol handling without a network connection."""

import asyncio
from time import monotonic_ns

import httpx
import pytest
from quicksand_codex._relay import ENDPOINT, Relay
from quicksand_codex._types import Launch

FRAME = (
    """{"boot_id":"ad35a783-1f8f-4570-8dad-48ace5bc23a7","body":{
"model":"demo","input":[{"role":"user","content":"hello"}],"store":false,
"max_output_tokens":256,"parallel_tool_calls":false,"reasoning":{"effort":"none"},
"tools":[{"name":"get_runtime","type":"function","description":"Probe",
"parameters":{},"strict":true}],"tool_choice":"auto"}}""".replace("\n", "")
    + "\n"
)


def _new() -> Relay:
    """Create a relay while an event loop is running."""
    return Relay(
        Launch(prompt="hello", model="demo"), dry_run=False, started_ns=monotonic_ns()
    )


def test_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    """Assemble partial frames, authorize the fixed URL and strip API metadata."""
    monkeypatch.setenv("OPENAI_API_KEY", "local-test-only")

    async def answer(
        self: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        assert request.method == "POST" and str(request.url) == ENDPOINT
        assert request.headers["authorization"] == "Bearer local-test-only"
        assert b"boot_id" not in request.content
        assert b"local-test-only" not in request.content
        return httpx.Response(
            200,
            content=b'{"id":"resp_private","status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":"ok"}]}]}',
        )

    async def run() -> None:
        relay = _new()
        stdin = relay.stdin()
        assert Launch.model_validate_json(await anext(stdin)) == relay.launch
        relay.receive(FRAME[:8])
        relay.receive(FRAME[8:])
        data = await anext(stdin)
        assert b'"text":"ok"' in data and b"resp_private" not in data
        assert relay.requests == 1 and relay.first_request_ns
        with pytest.raises(StopAsyncIteration):
            await anext(stdin)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", answer)
    asyncio.run(run())


def test_billing_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Include timing and classification on a failed attempt, without API details."""
    monkeypatch.setenv("OPENAI_API_KEY", "local-test-only")

    async def reject(
        self: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        return httpx.Response(
            429,
            content=b'{"error":{"code":"insufficient_quota","message":"private-account-details"}}',
        )

    async def run() -> None:
        relay = _new()
        stdin = relay.stdin()
        await anext(stdin)
        relay.receive(FRAME)
        with pytest.raises(
            RuntimeError, match="429.*insufficient_quota.*dispatch"
        ) as exc:
            await anext(stdin)
        assert "private" not in str(exc.value)
        assert relay.requests == 1

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reject)
    asyncio.run(run())


@pytest.mark.parametrize(
    "old,new",
    [
        ("demo", "other"),
        ("hello", "changed"),
        ("get_runtime", "different"),
        ("256", "512"),
        ("false", "true"),
    ],
)
def test_reject_modified_request(old: str, new: str) -> None:
    """Limit model selection, tool access, storage and output size on the host."""

    async def run() -> None:
        relay = Relay(
            Launch(prompt="hello", model="demo"),
            dry_run=True,
            started_ns=monotonic_ns(),
        )
        stdin = relay.stdin()
        await anext(stdin)
        relay.receive(FRAME.replace(old, new))
        with pytest.raises(RuntimeError):
            await anext(stdin)
        assert relay.requests == 0

    asyncio.run(run())
