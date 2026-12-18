"""Validate saved trials independently of the VM and report medians."""

import csv
from pathlib import Path
from statistics import median

from ._types import Sample


def load(path: Path) -> list[Sample]:
    """Read one homogeneous series of unique, sequential VM trials."""
    samples: list[Sample] = []
    with path.open(newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != list(Sample.model_fields):
            raise ValueError("Unexpected benchmark CSV header")
        for index, raw in enumerate(reader, 1):
            sample = Sample.model_validate(
                {key: value or None for key, value in raw.items()}
            )
            if index != sample.trial:
                raise ValueError(f"Out of order or missing trial {index}")
            samples.append(sample)
    if not samples or len({s.boot_id for s in samples}) != len(samples):
        raise ValueError("Missing samples or duplicate boot IDs")
    if len({(s.mode, s.model) for s in samples}) != 1:
        raise ValueError("Cannot combine different modes or models")
    return samples


def summary(samples: list[Sample]) -> str:
    """Format the median for each measured interval."""
    first = samples[0]
    sent = [s.request_sent_ms for s in samples if s.request_sent_ms is not None]
    agent_ms = median(s.first_request_ms - s.vm_ready_ms for s in samples)
    lines = [
        f"{first.mode} | {first.model} | {len(samples)} fresh VM(s) | medians",
        f"Launch to VM ready              {median(s.vm_ready_ms for s in samples):8.2f} ms",
        f"VM ready to dispatch            {agent_ms:8.2f} ms",
        f"Launch to first HTTP dispatch  {median(s.first_request_ms for s in samples):8.2f} ms",
        f"CLI to first HTTP dispatch     {median(s.cli_first_request_ms for s in samples):8.2f} ms",
    ]
    if sent:
        lines.append(f"Launch to first body written   {median(sent):8.2f} ms")
    return "\n".join(lines)
