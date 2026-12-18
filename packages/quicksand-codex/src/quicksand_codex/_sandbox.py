"""Disposable Linux guest, host-side clients and one-shot launch timing."""

import asyncio
from collections.abc import Callable
from contextlib import AsyncExitStack
from pathlib import Path
from time import monotonic_ns
from typing import Self
from uuid import UUID

from openai import APIStatusError, AsyncOpenAI
from quicksand import PullPolicy, Sandbox

from ._agent import CodexAgent, validate_prompt
from ._client import DispatchClock, host_client
from ._desktop import Desktop
from ._image import resolve_image
from ._shutdown import identify_guest, verify_exit
from ._types import DEFAULT_MODEL, AgentOptions, AgentResult, Effort, Summary


class CodexSandbox(Sandbox):
    """An ephemeral Codex VM with no network adapter or shared host directories."""

    desktop: Desktop | None
    _host_clients: AsyncExitStack

    def __init__(
        self,
        image: str | Path | None = None,
        *,
        memory: str | None = None,
        cpus: int = 1,
        desktop: bool = False,
    ) -> None:
        """Select a local image and optionally start the virtual X11 desktop."""
        super().__init__(
            image=str(resolve_image(image, desktop=desktop)),
            pull=PullPolicy.Never,
            network=False,
            memory=memory if memory is not None else ("1024M" if desktop else "512M"),
            cpus=cpus,
        )
        self.desktop = Desktop(self) if desktop else None
        self._host_clients = AsyncExitStack()

    async def start(self) -> None:
        """Boot the sandbox and wait for the requested tools to become usable."""
        await super().start()
        if self.desktop is not None:
            try:
                await self.desktop.start()
            except BaseException:
                await self.stop()
                raise

    async def stop(self) -> None:
        """Release the guest and clients created by this sandbox."""
        async with self._host_clients, AsyncExitStack() as cleanup:
            try:
                # quicksand-core 0.18.0 discards its reaper Popen without
                # closing stderr. Keep that handle until normal teardown finishes.
                reaper = self._process_manager.process
                if reaper is not None:
                    if reaper.stderr is not None:
                        cleanup.callback(reaper.stderr.close)
                    child = identify_guest(reaper.pid, self.qemu_command)
                    cleanup.callback(verify_exit, child)
            finally:
                await super().stop()

    async def __aenter__(self) -> Self:
        """Start the guest and preserve the concrete type inside async with."""
        await self.start()
        return self

    def agent(
        self,
        *,
        client: AsyncOpenAI | None = None,
        model: str = DEFAULT_MODEL,
        instructions: str = "",
        reasoning_summary: Summary | None = None,
        prompt_cache_key: str | None = None,
        reasoning_effort: Effort = "none",
        compact_threshold: int | None = 100_000,
        max_tool_calls: int = 12,
        max_output_tokens: int = 4096,
        timeout: float = 180,
        dry_run: bool = False,
    ) -> CodexAgent:
        """Open an independent conversation with tools for this running VM.

        Pass an existing AsyncOpenAI client to own its lifecycle. Otherwise
        the sandbox creates and closes the host client. Each turn has a
        separate tool and time budget. Use compact_threshold=None to opt out
        of automatic compaction while retaining explicit agent.compact().
        """
        if not self.is_running:
            raise RuntimeError("Start the sandbox before creating an agent")
        if client is not None and dry_run:
            raise ValueError("A custom client cannot be combined with dry_run")
        options = AgentOptions(
            model=model,
            instructions=instructions,
            reasoning_summary=reasoning_summary,
            prompt_cache_key=prompt_cache_key,
            reasoning_effort=reasoning_effort,
            compact_threshold=compact_threshold,
            max_tool_calls=max_tool_calls,
            max_output_tokens=max_output_tokens,
            timeout=timeout,
        )
        if client is None:
            client = host_client(dry_run=dry_run)
            self._host_clients.push_async_callback(client.close)
        return CodexAgent(self, client, options, desktop=self.desktop)

    @classmethod
    async def launch(
        cls,
        prompt: str,
        *,
        image: str | Path | None = None,
        model: str = DEFAULT_MODEL,
        dry_run: bool = False,
        desktop: bool = False,
        max_tool_calls: int = 12,
        max_output_tokens: int = 4096,
        reasoning_effort: Effort = "none",
        compact_threshold: int | None = 100_000,
        on_text: Callable[[str], None] | None = None,
    ) -> AgentResult:
        """Measure one host agent turn against a fresh guest and always stop it."""
        started = monotonic_ns()
        validate_prompt(prompt)
        options = AgentOptions(
            model=model,
            max_tool_calls=max_tool_calls,
            max_output_tokens=max_output_tokens,
            reasoning_effort=reasoning_effort,
            compact_threshold=compact_threshold,
        )
        clock = DispatchClock()
        async with host_client(dry_run=dry_run, clock=clock) as client:
            vm = cls(image=image, desktop=desktop)
            try:
                async with asyncio.timeout(80):
                    # The SDK loads the Responses resource lazily. Overlap
                    # that import with boot without dispatching a request.
                    resource = asyncio.create_task(
                        asyncio.to_thread(lambda: client.responses)
                    )
                    try:
                        await vm.start()
                        ready = monotonic_ns()
                    finally:
                        await resource
                    boot = await vm.execute(
                        ["cat", "/proc/sys/kernel/random/boot_id"], timeout=5
                    )
                    if boot.exit_code:
                        raise RuntimeError("Could not read the guest boot ID")
                    boot_id = UUID(boot.stdout.strip())
                agent = CodexAgent(vm, client, options, desktop=vm.desktop)
                turn = await agent.send(prompt, on_text=on_text)
                if clock.first_ns is None:
                    raise RuntimeError("No Responses request was dispatched")
                return AgentResult(
                    **turn.model_dump(),
                    boot_id=boot_id,
                    model=model,
                    dry_run=dry_run,
                    started_ns=started,
                    vm_ready_ns=ready,
                    first_request_ns=clock.first_ns,
                    request_sent_ns=clock.sent_ns,
                )
            except APIStatusError as exc:
                raise clock.failure(exc, started) from exc
            finally:
                await vm.stop()
