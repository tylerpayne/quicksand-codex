"""Run a host-side Responses agent against a disposable Codex VM."""

import argparse
import asyncio
import logging
from pathlib import Path

import httpx
from openai import OpenAIError
from pydantic import ValidationError

from ._sandbox import CodexSandbox
from ._types import DEFAULT_MODEL

LOG = logging.getLogger(__name__)


def _delta(text: str) -> None:
    """Write requested text deltas to standard output."""
    print(text, end="", flush=True)


def main() -> int:
    """Run one turn and return a shell exit status without logging request data."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", help="User prompt for the host agent")
    parser.add_argument("--image", type=Path, help="Local Quicksand image or save")
    parser.add_argument(
        "--desktop",
        action="store_true",
        help="Enable the guest X11 desktop and computer tool",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--max-tool-calls", type=int, default=12)
    parser.add_argument("--max-output-tokens", type=int, default=4096)
    parser.add_argument(
        "--compact-threshold",
        type=int,
        default=100_000,
        help="Trigger automatic compaction at this token count, 0 disables it",
    )
    parser.add_argument(
        "--reasoning-effort",
        choices=("none", "minimal", "low", "medium", "high", "xhigh", "max"),
        default="none",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Exercise guest tools with scripted local Responses, without an API key",
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument(
        "--json",
        action="store_true",
        help="Emit the result and monotonic timestamps as JSON",
    )
    output.add_argument(
        "--stream", action="store_true", help="Print answer text as it arrives"
    )
    parser.add_argument(
        "--loglevel", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO"
    )
    args = parser.parse_args()
    logging.basicConfig(level=args.loglevel, format="%(levelname)s %(message)s")
    for name in ("quicksand", "openai", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    try:
        result = asyncio.run(
            CodexSandbox.launch(
                args.prompt,
                image=args.image,
                model=args.model,
                dry_run=args.dry_run,
                desktop=args.desktop,
                max_tool_calls=args.max_tool_calls,
                max_output_tokens=args.max_output_tokens,
                compact_threshold=args.compact_threshold or None,
                reasoning_effort=args.reasoning_effort,
                on_text=_delta if args.stream else None,
            )
        )
    except ValidationError:
        # Validation diagnostics can include prompts or returned screen content.
        LOG.error("Invalid prompt, model settings or response format")
        return 1
    except (OpenAIError, TimeoutError, httpx.HTTPError) as error:
        # HTTP exception bodies can include account, prompt or tool information.
        LOG.error("Request or VM failed (%s)", type(error).__name__)
        return 1
    except (OSError, ValueError, RuntimeError) as error:
        # Convert known command failures into a nonzero shell status.
        LOG.error("%s", error)
        return 1
    if args.json:
        print(result.model_dump_json())
    else:
        label = "Offline fixture" if result.dry_run else "OpenAI"
        LOG.info(
            "%s | VM %.1f ms | first request %.1f ms",
            label,
            result.vm_ready_ms,
            result.first_request_ms,
        )
        print("" if args.stream else result.text)
    return 0
