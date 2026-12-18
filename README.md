# quicksand-codex

Give a Python agent a disposable Ubuntu shell and optional desktop. [Quicksand](https://github.com/microsoft/quicksand) runs the VM locally without Docker.

```python
import asyncio

from quicksand_codex import CodexAgent, CodexSandbox


async def main() -> None:
    async with CodexAgent(sandbox=CodexSandbox(desktop=True)) as agent:
        await agent.send("In Mousepad, save a Python script that adds 19, 8 and 15.")
        await agent.compact()
        reply = await agent.send("Run it in the terminal. What did it print?")
        print(reply.text)


asyncio.run(main())
```

The agent and API key stay on the host. The VM has no network adapter or shared folders. Live requests can include guest output and screenshots.

## Prepare the image

The [Codex image](https://github.com/openai/codex-universal) build was tested on Apple Silicon. It requires uv, Bash, Node.js 22, jq, bsdtar, OpenSSL, curl and **35 GiB free**.

```sh
git clone https://github.com/tylerpayne/quicksand-codex.git
cd quicksand-codex
uv sync --locked --all-packages
source .venv/bin/activate
./build.sh
./run.sh
```

## Try the desktop

```sh
poe image:desktop --standalone
poe demo:desktop
```

The [demo](examples/desktop.py) fixes a Python bug in a real VM using scripted replies. It needs no API key and saves `runs/desktop.png`.

For live inference, add `--live` with `OPENAI_API_KEY` or `--openrouter` with `OPENROUTER_API_KEY`. Use a fresh output path such as `--output runs/live.png`. Charges apply.

![Mousepad showing the corrected function and XTerm printing £42](results/host/desktop.png)

## Benchmarks

Apple M4 medians with cached images. First request includes VM startup and excludes network and inference time.

| VM | Ready | First request | Memory when ready |
| --- | ---: | ---: | ---: |
| Headless | 216 ms | **233 ms** | 266 MiB |
| Standalone desktop | 379 ms | **394 ms** | 462 MiB |

[Python and CLI](packages/quicksand-codex/README.md) · [Benchmark details](results/host/README.md) · [Image comparison](results/README.md) · [Development](CONTRIBUTING.md)
