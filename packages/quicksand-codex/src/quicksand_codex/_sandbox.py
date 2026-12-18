"""Disposable Linux VM with an optional private desktop."""

from contextlib import AsyncExitStack
from pathlib import Path
from typing import Self

from quicksand import PullPolicy, Sandbox

from ._desktop import Desktop
from ._image import resolve_image
from ._shutdown import identify_guest, verify_exit


class CodexSandbox(Sandbox):
    """An ephemeral Codex VM with no network adapter or shared host directories."""

    desktop: Desktop | None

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
        """Release the guest and verify that its QEMU child exited."""
        async with AsyncExitStack() as cleanup:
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
