"""Measure launch-to-request latency, using offline responses unless --live is set."""

import argparse
import logging
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from quicksand_codex import DEFAULT_MODEL

from ._measure import PROMPT, record
from ._report import load, summary

LOG = logging.getLogger(__name__)


def main() -> int:
    """Measure a series or summarize a completed CSV without starting guests."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prompt", default=PROMPT)
    parser.add_argument("--image", type=Path)
    parser.add_argument(
        "--desktop",
        action="store_true",
        help="Include desktop readiness and enable computer use",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--live",
        action="store_true",
        help="Use the billed Responses API. Defaults to one VM, up to two requests headless or three with --desktop.",
    )
    mode.add_argument("--summary", type=Path, help="Verify an existing CSV only")
    parser.add_argument("--iterations", type=int, help="Default 10 offline or 1 live")
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--loglevel", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO"
    )
    args = parser.parse_args()
    logging.basicConfig(level=args.loglevel, format="%(levelname)s %(message)s")
    iterations = (
        args.iterations if args.iterations is not None else 1 if args.live else 10
    )
    if iterations < 1:
        parser.error("--iterations must be positive")
    try:
        if args.summary is not None:
            path = args.summary
        else:
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            path = args.output or Path("runs") / f"agent-{stamp}.csv"
            LOG.info("Writing %s", path)
            record(
                path,
                args.prompt,
                args.image,
                args.model,
                args.live,
                iterations,
                desktop=args.desktop,
            )
        print(summary(load(path)))
    except subprocess.SubprocessError:
        LOG.error("Process check failed or agent timed out")
        return 1
    except (OSError, RuntimeError, ValueError) as error:
        LOG.error("%s", error)
        return 1
    return 0
