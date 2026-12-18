"""Fix Python in Mousepad, compact, run it in a terminal and check it from the host."""

import argparse
import asyncio
import logging
from pathlib import Path

import httpx
from openai import AsyncOpenAI
from quicksand_codex import CodexSandbox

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


async def demo(*, live: bool, image: Path | None, output: Path) -> None:
    """Use the same two user turns with a live or scripted host client."""
    if output.exists():
        raise FileExistsError(f"Choose a new screenshot path. {output} exists")
    client = AsyncOpenAI(max_retries=0) if live else replay_client()
    async with client, CodexSandbox(image, desktop=True) as vm:
        assert vm.desktop is not None
        setup = (HERE / "open-editor.sh").read_text(encoding="utf-8")
        opened = await vm.execute(["/bin/bash", "-c", setup], timeout=12)
        if opened.exit_code:
            raise RuntimeError("Could not open the Python exercise in Mousepad")
        agent = vm.agent(client=client, max_tool_calls=8)
        await agent.send(
            "Inspect the desktop. In Mousepad, fix total() in /tmp/total.py to add "
            "the prices. Use only the computer tool to edit and save. Leave it open."
        )
        LOG.info("Compacting the conversation with the VM still running")
        await agent.compact()
        await agent.send(
            "Use the visible terminal to run python /tmp/total.py. Leave the output "
            "visible and also verify it using execute. Report the total."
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
    parser.add_argument(
        "--live",
        action="store_true",
        help="Use billed OpenAI requests, including compaction",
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
    LOG.info("Using %s", "live inference" if args.live else "scripted API replies")
    asyncio.run(demo(live=args.live, image=args.image, output=args.output))


if __name__ == "__main__":
    main()
