"""Fix Python in Mousepad, run it in a terminal and check it from the host."""

import argparse
import asyncio
import logging
import os
from pathlib import Path
from typing import Literal

import httpx
from openai import APIStatusError, AsyncOpenAI
from quicksand_codex import CodexAgent, CodexSandbox

HERE = Path(__file__).parent
LOG = logging.getLogger(__name__)


def replay_client() -> AsyncOpenAI:
    """Replay just the API responses. Every action still runs in the VM."""
    replies = iter((HERE / "desktop-responses.jsonl").read_bytes().splitlines())

    def respond(request: httpx.Request) -> httpx.Response:
        payload = next(replies)
        if request.url.path.endswith("/compact") != (
            b'"object":"response.compaction"' in payload
        ):
            raise RuntimeError("The replay diverged from the expected conversation")
        return httpx.Response(
            200, content=payload, headers={"content-type": "application/json"}
        )

    return AsyncOpenAI(
        api_key="offline",
        max_retries=0,
        http_client=httpx.AsyncClient(
            transport=httpx.MockTransport(respond), trust_env=False
        ),
    )


def openrouter_client() -> AsyncOpenAI:
    """Use only the explicitly selected OpenRouter key and endpoint."""
    # Scope the key to this CLI's SDK client before the VM processes start.
    key = os.environ.pop("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise SystemExit("Set OPENROUTER_API_KEY on the host for --openrouter")
    # Keep custom OpenAI headers and credentials off the gateway.
    for name in (
        "OPEN_ROUTER_API_KEY",
        "OPENAI_API_KEY",
        "OPENAI_ADMIN_KEY",
        "OPENAI_CUSTOM_HEADERS",
        "OPENAI_ORG_ID",
        "OPENAI_PROJECT_ID",
    ):
        os.environ.pop(name, None)
    return AsyncOpenAI(
        api_key=key,
        base_url="https://openrouter.ai/api/v1",
        max_retries=0,
        timeout=30,
        http_client=httpx.AsyncClient(trust_env=False, follow_redirects=False),
    )


def desktop_agent(
    client: AsyncOpenAI, image: Path | None, *, openrouter: bool
) -> CodexAgent:
    """Compose the host client with one disposable desktop."""
    sandbox = CodexSandbox(image, desktop=True)
    if openrouter:
        return CodexAgent(
            sandbox=sandbox,
            client=client,
            model="openai/gpt-6-luna",
            computer_tool="function",
            compact_threshold=5000,
            max_tool_calls=6,
            max_output_tokens=640,
            timeout=60,
        )
    return CodexAgent(sandbox=sandbox, client=client, max_tool_calls=8)


async def demo(
    *,
    provider: Literal["replay", "openai", "openrouter"],
    image: Path | None,
    output: Path,
) -> None:
    """Use the same two user turns with a live or scripted host client."""
    if output.exists():
        raise FileExistsError(f"Choose a new screenshot path. {output} exists")
    if provider == "openrouter":
        client = openrouter_client()
    elif provider == "openai":
        client = AsyncOpenAI(max_retries=0)
    else:
        client = replay_client()
    routed = provider == "openrouter"
    async with client, desktop_agent(client, image, openrouter=routed) as agent:
        vm = agent.sandbox
        assert vm.desktop is not None
        setup = (HERE / "open-editor.sh").read_text(encoding="utf-8")
        opened = await vm.execute(["/bin/bash", "-c", setup], timeout=12)
        if opened.exit_code:
            raise RuntimeError("Could not open the Python exercise in Mousepad")
        tool = "desktop" if routed else "computer"
        first = await agent.send(
            "Inspect the desktop. In Mousepad, fix total() in /tmp/total.py to add "
            f"the prices. Use only the {tool} tool to edit and save. Leave it open. "
            "Keep the existing £ currency symbol and every other line unchanged. "
            "You can select all with Ctrl+A, type the corrected full text in one "
            "action, and save with Ctrl+S."
        )
        if not routed:
            LOG.info("Compacting the conversation with the VM still running")
            await agent.compact()
        second = await agent.send(
            "Use the visible terminal to run python /tmp/total.py. Leave the output "
            "visible and also verify it using execute. Report the total."
        )
        LOG.info(
            "Two turns used %d model requests and %d tool calls (%d automatic compaction events)",
            first.requests + second.requests,
            first.tool_calls + second.tool_calls,
            first.compactions + second.compactions,
        )
        # The host checks the guest independently of the model's final answer.
        check = await vm.execute(
            [
                "python",
                "-c",
                (
                    "from runpy import run_path\n"
                    "total = run_path('/tmp/total.py')['total']\n"
                    "assert total([19,8,15]) == 42 and total([10,2]) == 12 and total([]) == 0"
                ),
            ],
            timeout=5,
        )
        if check.exit_code or "£42" not in check.stdout:
            raise RuntimeError("The saved program failed the host's checks")
        png = await vm.desktop.screenshot()
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("xb") as stream:
            stream.write(png)
    LOG.info("Verified three input cases and saved %s", output)


def main() -> None:
    """Run the desktop demo offline unless explicitly asked for live inference."""
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    parser.set_defaults(provider="replay")
    modes.add_argument(
        "--live",
        action="store_const",
        dest="provider",
        const="openai",
        help="Use billed OpenAI requests, including compaction",
    )
    modes.add_argument(
        "--openrouter",
        action="store_const",
        dest="provider",
        const="openrouter",
        help="Use billed OpenRouter requests with automatic compaction and a desktop function",
    )
    parser.add_argument("--image", type=Path)
    parser.add_argument("--output", type=Path, default=Path("runs/desktop.png"))
    parser.add_argument(
        "--loglevel", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO"
    )
    args = parser.parse_args()
    logging.basicConfig(level=args.loglevel, format="%(levelname)s %(message)s")
    for name in ("httpx", "openai", "httpcore", "quicksand"):
        logging.getLogger(name).setLevel(logging.WARNING)
    LOG.info("Using %s", args.provider)
    try:
        asyncio.run(demo(provider=args.provider, image=args.image, output=args.output))
    except APIStatusError as exc:
        # Provider error payloads can contain request data.
        raise SystemExit(f"{args.provider} returned HTTP {exc.status_code}") from None


if __name__ == "__main__":
    main()
