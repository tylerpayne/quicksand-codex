"""Launch the installed CLI and compare monotonic clocks on the same host."""

import csv
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from time import monotonic_ns
from uuid import UUID

from quicksand_codex import AgentResult

from ._types import Sample

LOG = logging.getLogger(__name__)
PROMPT = "Use get_runtime to report the OS and CPU architecture in two words."


def _qemu_pids() -> set[int]:
    """Record QEMU processes for a conservative post-exit check."""
    output = subprocess.check_output(["ps", "-axo", "pid=,comm="], text=True, timeout=5)
    return {
        int(line.split()[0]) for line in output.splitlines() if "qemu-system-" in line
    }


def measure(
    prompt: str,
    image: Path | None,
    model: str,
    live: bool,
    trial: int,
    *,
    desktop: bool = False,
) -> Sample:
    """Time a new CLI process including import, boot and host SDK initialization."""
    binary = Path(sys.executable).with_name("quicksand-codex")
    executable = str(binary) if binary.is_file() else shutil.which("quicksand-codex")
    if not executable:
        raise RuntimeError(
            "Install both workspace packages with uv sync --locked --all-packages"
        )
    command = [executable, "--json", "--model", model]
    command.extend(
        ["--max-tool-calls", "2" if desktop else "1", "--max-output-tokens", "256"]
    )
    if desktop:
        command.append("--desktop")
    if image is not None:
        command.extend(["--image", str(image)])
    env = os.environ.copy()
    if not live:
        command.append("--dry-run")
        env.pop("OPENAI_API_KEY", None)
    command.extend(["--", prompt])
    before = _qemu_pids()
    try:
        cli_start = monotonic_ns()
        completed = subprocess.run(
            command, check=False, stdout=subprocess.PIPE, env=env, timeout=285
        )
    finally:
        remaining = _qemu_pids() - before
        if remaining:
            raise RuntimeError(
                f"New QEMU processes still running after guest exit: {sorted(remaining)}"
            )
    if completed.returncode:
        raise RuntimeError(f"Agent command failed with status {completed.returncode}")
    result = AgentResult.model_validate_json(completed.stdout)
    if result.model != model or result.dry_run == live or not result.text.strip():
        raise RuntimeError("Agent result did not match requested mode or model")
    sent = result.request_sent_ms
    return Sample(
        trial=trial,
        mode=("live-desktop" if live else "offline-desktop")
        if desktop
        else ("live" if live else "offline"),
        model=model,
        boot_id=result.boot_id,
        vm_ready_ms=round(result.vm_ready_ms, 3),
        first_request_ms=round(result.first_request_ms, 3),
        cli_first_request_ms=round((result.first_request_ns - cli_start) / 1e6, 3),
        request_sent_ms=round(sent, 3) if sent is not None else None,
        requests=result.requests,
        tool_calls=result.tool_calls,
    )


def record(
    path: Path,
    prompt: str,
    image: Path | None,
    model: str,
    live: bool,
    iterations: int,
    *,
    desktop: bool = False,
) -> None:
    """Preserve each successful trial without overwriting an existing run."""
    seen: set[UUID] = set()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(Sample.model_fields)
        for index in range(1, iterations + 1):
            sample = measure(prompt, image, model, live, index, desktop=desktop)
            if sample.boot_id in seen:
                raise RuntimeError(f"Repeated boot ID {sample.boot_id}")
            seen.add(sample.boot_id)
            writer.writerow(sample.model_dump(mode="json").values())
            stream.flush()
            LOG.info(
                "%d/%d | %s | API %.1f ms | CLI %.1f ms | %d request(s)",
                index,
                iterations,
                sample.mode,
                sample.first_request_ms,
                sample.cli_first_request_ms,
                sample.requests,
            )
