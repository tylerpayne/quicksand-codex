"""Exercise the real OpenAI SDK over an in-memory HTTP transport."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from openai import AsyncOpenAI
from quicksand import ExecuteResult
from quicksand_codex import CodexAgent, CodexSandbox, Desktop

MESSAGE = '{"id":"msg_a","type":"message","role":"assistant","status":"completed","content":[{"type":"output_text","text":"done","annotations":[]}]}'
EXECUTE = r'{"id":"fc_a","type":"function_call","call_id":"cmd","status":"completed","name":"execute","arguments":"{\"command\":\"echo hi\",\"cwd\":\"/tmp\"}"}'
COMPACT = '{"id":"cmp_a","type":"compaction","encrypted_content":"opaque"}'
SCREEN = '{"id":"cu_a","type":"computer_call","call_id":"screen","status":"completed","pending_safety_checks":[],"actions":[{"type":"screenshot"}]}'
DESKTOP = r'{"id":"fc_d","type":"function_call","call_id":"desk","status":"completed","name":"desktop","arguments":"{\"actions\":[{\"type\":\"screenshot\"}]}"}'


class _Running(CodexSandbox):
    """Provide a running sandbox without a hypervisor."""

    @property
    def is_running(self) -> bool:
        """Stand in for an active VM."""
        return True


@pytest.fixture
def vm(tmp_path: Path) -> CodexSandbox:
    """Use an image placeholder for a fake active guest."""
    for name in ("image.qcow2", "manifest.json"):
        (tmp_path / name).touch()
    return _Running(tmp_path)


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> AsyncOpenAI:
    """Supply a caller-owned client with no path to a real endpoint."""
    return AsyncOpenAI(
        api_key="host-only",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        max_retries=0,
    )


def _response(*items: str, status: str = "completed") -> httpx.Response:
    """Encode a minimal Responses output list including token usage."""
    return httpx.Response(
        200,
        content=(
            '{"id":"resp_a","object":"response","model":"test","created_at":1,'
            '"usage":{"input_tokens":8,"output_tokens":3,"total_tokens":11},'
            f'"status":"{status}","output":[' + ",".join(items) + "]}"
        ).encode(),
    )


def test_execute_follow_up_and_isolation(vm: CodexSandbox) -> None:
    """Keep the prompt, model decisions, reasoning and API key on the host."""
    packets: list[bytes] = []

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer host-only"
        assert b"host-only" not in request.content
        packets.append(request.content)
        if len(packets) == 1:
            return _response(
                '{"id":"rs_a","type":"reasoning","summary":[],"encrypted_content":"private-context"}',
                EXECUTE,
            )
        return _response(MESSAGE)

    async def command(
        command: str,
        *,
        on_stdout: Callable[[str], None],
        on_stderr: Callable[[str], None],
        **options: object,
    ) -> ExecuteResult:
        assert command == "echo hi"
        assert "host-only" not in str(options) and "secret-prompt" not in str(options)
        on_stdout("hi\n")
        on_stderr("x" * 24_000)
        return ExecuteResult("", "", 7)

    async def run() -> None:
        async with _client(answer) as client:
            agent = CodexAgent(
                sandbox=vm,
                client=client,
                model="test",
                max_tool_calls=1,
                reasoning_effort="low",
                reasoning_summary="auto",
                prompt_cache_key="demo-1",
                instructions="Verify all work",
                compact_threshold=50000,
            )
            with patch.object(vm, "execute", side_effect=command) as execute:
                turn = await agent.send("secret-prompt", text={"verbosity": "low"})
                assert (
                    turn.tool_calls == 1 and turn.requests == 2 and turn.text == "done"
                )
                assert turn.input_tokens == 16 and turn.output_tokens == 6
                assert execute.await_args is not None
                assert execute.await_args.kwargs["cwd"] == "/tmp"
                assert execute.await_args.kwargs["capture_output"] is False
                assert execute.await_args.kwargs["env"] is None
                assert agent.last_response and agent.last_response.id == "resp_a"
                await agent.send("next")
                await CodexAgent(
                    sandbox=vm, client=client, compact_threshold=None
                ).send("separate")
            assert not client.is_closed()

    asyncio.run(run())
    first, followup, next_turn, independent = packets
    assert b'"store":false' in first and b'"parallel_tool_calls":false' in first
    assert b'"compact_threshold":50000' in first and b'"effort":"low"' in first
    assert b'"summary":"auto"' in first and b'"prompt_cache_key":"demo-1"' in first
    assert b'"verbosity":"low"' in first and b"Verify all work" in first
    assert b'"type":"computer"' not in first and b'"name":"execute"' in first
    assert b'"encrypted_content":"private-context"' in followup
    assert b'"tool_choice":"none"' in followup and b'"call_id":"cmd"' in followup
    assert rb"\"exit_code\":7" in followup and rb"\"truncated\":true" in followup
    assert b"x" * 16384 in followup and b"x" * 16385 not in followup
    assert (
        b"secret-prompt" in next_turn and b"next" in next_turn and b"done" in next_turn
    )
    assert (
        b"secret-prompt" not in independent and b"context_management" not in independent
    )


def test_desktop_function_and_compaction(vm: CodexSandbox) -> None:
    """Send the guest PNG through a function and replay the compacted window."""
    packets: list[bytes] = []
    vm.desktop = Desktop(vm)

    def answer(request: httpx.Request) -> httpx.Response:
        packets.append(request.content)
        if len(packets) == 1:
            return _response(DESKTOP)
        return _response(MESSAGE, COMPACT)

    async def run() -> None:
        async with _client(answer) as client:
            agent = CodexAgent(
                sandbox=vm,
                client=client,
                model="openai/gpt-6-luna",
                computer_tool="function",
            )
            with patch.object(Desktop, "screenshot", return_value=b"png") as shot:
                turn = await agent.send("inspect")
                assert turn.text == "done" and turn.compactions == 1
                assert turn.tool_calls == 1 and turn.requests == 2
                shot.assert_awaited_once()
                await agent.send("continue")

    asyncio.run(run())
    first, result, followup = packets
    assert b'"model":"openai/gpt-6-luna"' in first
    assert b'"name":"desktop"' in first and b'"type":"computer"' not in first
    assert (
        b'"strict":false' not in first and b'"additionalProperties":true' not in first
    )
    assert b'"type":"function_call_output","call_id":"desk"' in result
    assert b'"type":"input_image"' in result and b"data:image/png;base64,cG5n" in result
    assert b'"encrypted_content":"opaque"' in followup and b"data:image" not in followup


def test_reject_mixed_desktop_tools(vm: CodexSandbox) -> None:
    """Never dispatch an unadvertised desktop protocol or a disabled desktop."""

    async def run() -> None:
        async with _client(lambda _: _response(DESKTOP)) as client:
            with pytest.raises(RuntimeError, match="unavailable"):
                await CodexAgent(
                    sandbox=vm, client=client, computer_tool="function"
                ).send("look")
            vm.desktop = Desktop(vm)
            with pytest.raises(RuntimeError, match="unavailable"):
                await CodexAgent(sandbox=vm, client=client).send("look")
        async with _client(lambda _: _response(SCREEN)) as client:
            with pytest.raises(RuntimeError, match="disabled"):
                await CodexAgent(
                    sandbox=vm, client=client, computer_tool="function"
                ).send("look")

    with patch.object(Desktop, "apply_actions") as act:
        asyncio.run(run())
        act.assert_not_called()


def test_both_compaction_modes(vm: CodexSandbox) -> None:
    """Prune only inline prefixes, preserving the complete standalone window."""
    packets: list[bytes] = []

    def answer(request: httpx.Request) -> httpx.Response:
        packets.append(request.content)
        if request.url.path.endswith("/compact"):
            return httpx.Response(
                200,
                content=(
                    '{"id":"standalone","object":"response.compaction","created_at":1,"output":['
                    '{"id":"um","type":"message","role":"user","content":[{"type":"input_text","text":"retained"}]},'
                    + COMPACT
                    + "]}"
                ).encode(),
            )
        if len(packets) == 1:
            return _response(MESSAGE, COMPACT, MESSAGE.replace("done", "after"))
        return _response(MESSAGE)

    async def run() -> None:
        async with _client(answer) as client:
            agent = CodexAgent(sandbox=vm, client=client)
            with pytest.raises(ValueError, match="No conversation"):
                await agent.compact()
            assert (await agent.send("original")).compactions == 1
            await agent.send("next")
            assert (await agent.compact()).id == "standalone"
            await agent.send("continue")

    asyncio.run(run())
    assert len(packets) == 4
    assert b"original" not in packets[1] and b"done" not in packets[1]
    assert b"opaque" in packets[1] and b"after" in packets[1]
    assert b"next" in packets[2]
    assert b"next" not in packets[3]
    assert (
        packets[3].index(b"retained")
        < packets[3].index(b"opaque")
        < packets[3].index(b"continue")
    )


@pytest.mark.parametrize(
    ("payload", "budget", "message"),
    [
        (EXECUTE.replace("execute", "mount"), 2, "unavailable"),
        (EXECUTE.replace("cwd", "host_path"), 2, "arguments"),
        (EXECUTE.replace("echo hi", ""), 2, "arguments"),
        (EXECUTE, 0, "budget"),
        (EXECUTE + "," + EXECUTE, 2, "parallel"),
        (SCREEN, 2, "disabled"),
    ],
)
def test_reject_unsafe_requests(
    vm: CodexSandbox, payload: str, budget: int, message: str
) -> None:
    """Reject unauthorized requests without touching the VM or committing history."""
    packets: list[bytes] = []

    def answer(request: httpx.Request) -> httpx.Response:
        packets.append(request.content)
        return _response(payload if len(packets) == 1 else MESSAGE)

    async def run() -> None:
        async with _client(answer) as client:
            agent = CodexAgent(sandbox=vm, client=client, max_tool_calls=budget)
            with patch.object(vm, "execute", new_callable=AsyncMock) as execute:
                with pytest.raises(RuntimeError, match=message):
                    await agent.send("failed-turn")
                execute.assert_not_called()
                assert agent.last_response is None
                await agent.send("good-turn")

    asyncio.run(run())
    assert b"failed-turn" not in packets[1]


def test_partial_results_never_execute(vm: CodexSandbox) -> None:
    """An incomplete response is never permission to run a tool."""

    async def run() -> None:
        async with _client(lambda _: _response(EXECUTE, status="incomplete")) as client:
            with patch.object(vm, "execute", new_callable=AsyncMock) as execute:
                with pytest.raises(RuntimeError, match="incomplete"):
                    await CodexAgent(sandbox=vm, client=client).send("task")
                execute.assert_not_called()

    asyncio.run(run())


def test_stream_ends_early(vm: CodexSandbox) -> None:
    """A partial text stream must not advance the conversation."""

    async def run() -> None:
        parts: list[str] = []
        events: list[str] = []
        async with _client(
            lambda _: httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text='data: {"type":"response.output_text.delta","delta":"partial"}\n\n',
            )
        ) as client:
            agent = CodexAgent(sandbox=vm, client=client)
            with pytest.raises(RuntimeError, match="ended before"):
                await agent.send(
                    "task",
                    on_text=parts.append,
                    on_event=lambda e: events.append(e.type),
                )
            assert events == ["response.output_text.delta"]
            assert parts == ["partial"] and agent.last_response is None

    asyncio.run(run())
