"""Time one host-side agent turn against a fresh sandbox."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from time import monotonic_ns
from uuid import UUID

from openai import APIStatusError

from ._agent import CodexAgent, validate_prompt
from ._client import DispatchClock, host_client
from ._sandbox import CodexSandbox
from ._types import DEFAULT_MODEL, AgentResult, Effort


async def run_once(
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
    clock = DispatchClock()
    async with host_client(dry_run=dry_run, clock=clock) as client:
        vm = CodexSandbox(image, desktop=desktop)
        agent = CodexAgent(
            sandbox=vm,
            client=client,
            model=model,
            max_tool_calls=max_tool_calls,
            max_output_tokens=max_output_tokens,
            reasoning_effort=reasoning_effort,
            compact_threshold=compact_threshold,
        )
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
