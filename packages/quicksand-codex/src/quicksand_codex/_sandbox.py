"""Public sandbox API for the local Codex reference image."""

import asyncio
from importlib.resources import files
from pathlib import Path
from time import monotonic_ns
from typing import Self

from quicksand import PullPolicy, Sandbox

from ._image import resolve_image
from ._relay import Relay
from ._types import AgentResult, Answer, Launch

DEFAULT_MODEL = "gpt-6-luna"


class CodexSandbox(Sandbox):
    """A disposable local VM with no network device or shared folders."""

    def __init__(
        self, image: str | Path | None = None, *, memory: str = "512M", cpus: int = 1
    ) -> None:
        """Select a converted Quicksand image and the guest's resources."""
        super().__init__(
            image=str(resolve_image(image)),
            pull=PullPolicy.Never,
            network=False,
            memory=memory,
            cpus=cpus,
        )

    async def __aenter__(self) -> Self:
        """Boot the sandbox for use as an async context manager."""
        await self.start()
        return self

    @classmethod
    async def launch(
        cls,
        prompt: str,
        *,
        image: str | Path | None = None,
        model: str = DEFAULT_MODEL,
        dry_run: bool = False,
    ) -> AgentResult:
        """Boot a fresh VM, run a guest agent and stop it even on failure.

        Parameters
        ----------
        prompt : str
            User input, transported on stdin.
        image : str or Path, optional
            Local directory containing the converted disk and manifest.
        model : str
            Responses model with function calling and reasoning effort none.
        dry_run : bool
            Use a local HTTPX transport for both turns. Requires no key.

        Returns
        -------
        AgentResult
            The final agent answer and the time of the first request.
        """
        started = monotonic_ns()
        if not prompt.strip():
            raise ValueError("A nonempty prompt is required")
        relay = Relay(
            Launch(prompt=prompt, model=model), dry_run=dry_run, started_ns=started
        )
        vm = cls(image=image)
        try:
            async with asyncio.timeout(80):
                await vm.start()
                ready = monotonic_ns()
                source = (
                    files("quicksand_codex")
                    .joinpath("_agent.mjs")
                    .read_text(encoding="utf-8")
                )
                response = await vm.execute(
                    ["node", "--input-type=module", "-e", source],
                    timeout=55,
                    stdin=relay.stdin(),
                    on_stdout=relay.receive,
                )
                if response.exit_code != 0:
                    raise RuntimeError(
                        f"Guest agent failed with exit {response.exit_code}"
                    )
                if (
                    relay.first_request_ns is None
                    or relay.boot_id is None
                    or not response.stdout.strip()
                ):
                    raise RuntimeError("Guest did not dispatch a Responses request")
                answer = Answer.model_validate_json(
                    response.stdout.rstrip().rsplit("\n", 1)[-1]
                )
                if answer.tool_calls + 1 != relay.requests:
                    raise RuntimeError("Unexpected number of agent requests")
                return AgentResult(
                    boot_id=relay.boot_id,
                    model=model,
                    dry_run=dry_run,
                    started_ns=started,
                    vm_ready_ns=ready,
                    first_request_ns=relay.first_request_ns,
                    request_sent_ns=relay.sent_ns,
                    requests=2 if relay.requests == 2 else 1,
                    tool_calls=answer.tool_calls,
                    text=answer.text,
                )
        finally:
            await vm.stop()
