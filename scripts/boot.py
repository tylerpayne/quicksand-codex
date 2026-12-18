"""Measure Quicksand's startup API through a live Python invocation in each VM."""

import argparse
import asyncio
import csv
import logging
import subprocess
from pathlib import Path
from time import perf_counter
from uuid import UUID

from quicksand import Sandbox

LOG = logging.getLogger(__name__)


async def measure(image: str, iterations: int, output: Path, network: str) -> None:
    """Time a fresh guest for every command, checking for process leaks after stop."""
    seen: set[UUID] = set()
    with output.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            (
                "pair",
                "network",
                "start_ms",
                "python_ready_ms",
                "stop_ms",
                "boot_id",
                "python",
                "hvf",
                "kernel_ms",
                "agent_connect_ms",
            )
        )
        for index in range(iterations):
            enabled = network == "default"
            vm = (
                Sandbox(image=image) if enabled else Sandbox(image=image, network=False)
            )
            before = perf_counter()
            try:
                await vm.start()
                started = perf_counter()
                response = await vm.execute(
                    [
                        "python",
                        "-c",
                        "import sys; print(open('/proc/sys/kernel/random/boot_id').read().strip(), sys.version.split()[0])",
                    ],
                    timeout=10,
                )
                ready = perf_counter()
                if response.exit_code:
                    raise RuntimeError(
                        f"Guest Python failed with exit {response.exit_code}"
                    )
                identity, version = response.stdout.strip().split()
                boot = UUID(identity)
                if boot in seen:
                    raise RuntimeError(f"Repeated VM boot ID {boot}")
                seen.add(boot)
                hw = any("hvf" in part for part in vm.qemu_command or ())
                timing = vm.boot_timing
                if timing is None:
                    raise RuntimeError("Quicksand reported no boot timing")
            finally:
                stopping = perf_counter()
                await vm.stop()
            stopped = perf_counter()
            writer.writerow(
                (
                    index + 1,
                    "default" if enabled else "off",
                    (started - before) * 1000,
                    (ready - before) * 1000,
                    (stopped - stopping) * 1000,
                    boot,
                    version,
                    hw,
                    timing.kernel_boot_s * 1000
                    if timing.kernel_boot_s is not None
                    else "",
                    timing.connect_agent_s * 1000,
                )
            )
            stream.flush()
            await asyncio.to_thread(
                subprocess.run,
                ["zsh", "scripts/verify-stop.zsh"],
                check=True,
                timeout=5,
            )
            LOG.info(
                "Boot %d/%d verified in %.1f ms",
                len(seen),
                iterations,
                (started - before) * 1000,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image")
    parser.add_argument("output", type=Path)
    parser.add_argument("--network", choices=("off", "default"), default="off")
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument(
        "--loglevel", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO"
    )
    args = parser.parse_args()
    logging.basicConfig(level=args.loglevel)
    asyncio.run(measure(args.image, args.iterations, args.output, args.network))
