"""Test sandbox and client ownership independently of model or hypervisor access."""

import asyncio
import os
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from openai import AsyncOpenAI
from quicksand_codex import CodexAgent, CodexSandbox


class _Guest(CodexSandbox):
    """Use real context methods with a counted, in-memory guest lifecycle."""

    starts: int = 0
    stops: int = 0

    @property
    def is_running(self) -> bool:
        """Report whether this test instance has an active boot."""
        return self.starts > self.stops

    async def start(self) -> None:
        """Record a boot without invoking QEMU."""
        self.starts += 1

    async def stop(self) -> None:
        """Record a shutdown without invoking QEMU."""
        self.stops += 1


@pytest.fixture
def guest(tmp_path: Path) -> _Guest:
    """Resolve a placeholder local image."""
    for filename in ("image.qcow2", "manifest.json"):
        (tmp_path / filename).touch()
    return _Guest(tmp_path)


def _client(packets: list[bytes]) -> AsyncOpenAI:
    """Keep the SDK real and record requests in memory."""

    def answer(request: httpx.Request) -> httpx.Response:
        packets.append(request.content)
        return httpx.Response(
            200,
            content=(
                b'{"id":"resp_a","object":"response","model":"test","created_at":1,'
                b'"status":"completed","output":[{"id":"m","type":"message","role":"assistant",'
                b'"status":"completed","content":[{"type":"output_text","text":"ok","annotations":[]}]}]}'
            ),
        )

    return AsyncOpenAI(
        api_key="fixture",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(answer)),
    )


def test_agent_owns_what_it_starts(guest: _Guest) -> None:
    """Reuse a default client, preserve turns and release both owned resources."""
    packets: list[bytes] = []
    client = _client(packets)
    agent = CodexAgent(sandbox=guest, dry_run=True)
    assert agent.sandbox is guest and not guest.is_running

    async def run() -> None:
        with patch("quicksand_codex._agent.host_client", return_value=client) as build:
            with pytest.raises(RuntimeError, match="running sandbox"):
                await agent.send("too early")
            build.assert_not_called()
            async with agent:
                assert guest.is_running
                with pytest.raises(RuntimeError, match="already active"):
                    async with agent:
                        pytest.fail("Nested contexts must be rejected")
                await agent.send("first")
                await agent.send("second")
                assert not client.is_closed()
            build.assert_called_once_with(dry_run=True)
            assert client.is_closed() and guest.starts == guest.stops == 1
            with pytest.raises(RuntimeError, match="closed"):
                await agent.send("too late")

    asyncio.run(run())
    assert len(packets) == 2 and b"first" in packets[1]


def test_shared_resources_and_separate_histories(guest: _Guest) -> None:
    """An injected running VM and client survive either agent closing."""
    packets: list[bytes] = []

    async def run() -> None:
        async with guest, _client(packets) as client:
            async with CodexAgent(guest, client=client) as author:
                await author.send("author-only")
            assert guest.is_running and not client.is_closed()
            reviewer = CodexAgent(sandbox=guest, client=client)
            await reviewer.send("review")
            assert guest.starts == 1 and guest.stops == 0
        assert client.is_closed() and guest.stops == 1

    asyncio.run(run())
    assert len(packets) == 2 and b"author-only" not in packets[1]


def test_standalone_turn_clients(guest: _Guest) -> None:
    """An agent borrowing a running guest can scope a default client to each turn."""
    packets: list[bytes] = []
    clients = [_client(packets), _client(packets)]

    async def run() -> None:
        async with guest:
            agent = CodexAgent(guest)
            with patch("quicksand_codex._agent.host_client", side_effect=clients):
                await agent.send("remember-me")
                assert clients[0].is_closed()
                await agent.send("continue")
                assert clients[1].is_closed() and guest.is_running

    asyncio.run(run())
    assert b"remember-me" in packets[1]


@pytest.mark.parametrize("stage", ["start", "body", "stop"])
def test_client_cleanup_on_error(guest: _Guest, stage: str) -> None:
    """Failed guest setup, user code and teardown all close the agent's client."""
    client = _client([])

    async def run() -> None:
        if stage != "body":
            with patch.object(guest, stage, AsyncMock(side_effect=RuntimeError(stage))):
                async with CodexAgent(guest):
                    return
        async with CodexAgent(guest):
            raise RuntimeError(stage)

    with (
        patch("quicksand_codex._agent.host_client", return_value=client),
        pytest.raises(RuntimeError, match=stage),
    ):
        asyncio.run(run())
    assert client.is_closed()
    if stage == "body":
        assert guest.starts == guest.stops == 1


def test_cancel_active_turn(guest: _Guest) -> None:
    """Cancellation releases the turn lock before the agent closes the VM and SDK."""

    async def run() -> None:
        started = asyncio.Event()

        async def wait_for_cancel(request: httpx.Request) -> httpx.Response:
            started.set()
            await asyncio.Future[None]()
            raise AssertionError("The request should have been cancelled")

        client = AsyncOpenAI(
            api_key="fixture",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(wait_for_cancel)
            ),
        )

        async def use_agent() -> None:
            async with CodexAgent(guest) as agent:
                await agent.send("interrupt me")

        with patch("quicksand_codex._agent.host_client", return_value=client):
            async with asyncio.timeout(5):
                task = asyncio.create_task(use_agent())
                await started.wait()
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
        assert client.is_closed() and guest.starts == guest.stops == 1

    asyncio.run(run())


def test_client_settings_fail_before_boot(guest: _Guest) -> None:
    """An unusable client must never trigger VM startup."""

    async def run() -> None:
        async with _client([]) as client:
            with pytest.raises(ValueError, match="custom client"):
                CodexAgent(guest, client=client, dry_run=True)
        with pytest.raises(RuntimeError, match="client is closed"):
            async with CodexAgent(guest, client=client):
                pytest.fail("closed client was accepted")

    asyncio.run(run())
    assert guest.starts == 0


def test_real_agent_composition(monkeypatch: pytest.MonkeyPatch) -> None:
    """Share one real boot between agents and let the outer agent stop it."""
    image = os.environ.get("QUICKSAND_CODEX_TEST_IMAGE")
    if not image:
        pytest.skip("Set QUICKSAND_CODEX_TEST_IMAGE to run a local VM")
    monkeypatch.setenv("QUICKSAND_CODEX_IMAGE", image)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    async def run() -> None:
        async with CodexAgent(dry_run=True) as owner:
            guest = owner.sandbox
            await owner.send("Inspect the guest")
            boot = await guest.execute(["cat", "/proc/sys/kernel/random/boot_id"])
            assert boot.exit_code == 0 and boot.stdout.strip()
            async with CodexAgent(guest, dry_run=True) as reviewer:
                assert reviewer.sandbox is guest
                assert (await reviewer.send("Check runtime")).tool_calls == 1
            await owner.compact()
            assert (await owner.send("Check again")).tool_calls == 1
            assert (
                await guest.execute(["cat", "/proc/sys/kernel/random/boot_id"])
            ).stdout == boot.stdout
        assert not guest.is_running

    asyncio.run(run())
