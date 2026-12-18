"""Launch a fresh Linux VM with a user prompt."""

import argparse
import asyncio
import logging
from pathlib import Path

import httpx
from pydantic import ValidationError

from ._sandbox import DEFAULT_MODEL, CodexSandbox

LOG = logging.getLogger(__name__)


def main() -> int:
    """Run the installed command and return a shell exit status."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", help="User prompt to run inside the VM")
    parser.add_argument("--image", type=Path, help="Local Quicksand image directory")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Use an offline tool-call fixture without contacting OpenAI",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the answer and monotonic timestamps as JSON",
    )
    parser.add_argument(
        "--loglevel", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO"
    )
    args = parser.parse_args()
    logging.basicConfig(level=args.loglevel, format="%(levelname)s %(message)s")
    for name in ("quicksand", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    try:
        result = asyncio.run(
            CodexSandbox.launch(
                args.prompt, image=args.image, model=args.model, dry_run=args.dry_run
            )
        )
    except ValidationError:
        LOG.error("Invalid prompt, model or response format")
        return 1
    except (TimeoutError, httpx.HTTPError) as error:
        LOG.error("Request or VM failed (%s)", type(error).__name__)
        return 1
    except (OSError, ValueError, RuntimeError) as error:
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
        print(result.text)
    return 0
