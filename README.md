# quicksand-codex

Give a Python agent a disposable Ubuntu computer. The [OpenAI Responses](https://developers.openai.com/api/docs/guides/function-calling) client and conversation run on the host. A [Quicksand](https://github.com/microsoft/quicksand) VM runs the shell, the graphical apps and any code the agent writes. No Docker daemon is required.

```python
import asyncio

from quicksand_codex import CodexSandbox


async def main() -> None:
    async with CodexSandbox(desktop=True) as sandbox:
        agent = sandbox.agent(compact_threshold=100_000)
        await agent.send(
            "Use Mousepad to write /tmp/hello.py. Save it and leave it open."
        )
        await agent.compact()
        reply = await agent.send("Run it in the terminal and tell me what it prints.")
        print(reply.text)
        check = await sandbox.execute(["python", "/tmp/hello.py"])
        print(check.stdout)


asyncio.run(main())
```

The example uses a prepared desktop image and a host `OPENAI_API_KEY`. For a key-free demo, [run the editor exercise](#try-the-desktop). It fixes a calculation in Mousepad, compacts the conversation and runs the saved Python in a terminal. The host checks three input cases before saving this screenshot.

![A real Linux VM showing the corrected total function in Mousepad and the £42 result in a terminal](results/host/desktop.png)

## Prepare the image

The ARM64 image is derived from [OpenAI’s Codex reference image](https://github.com/openai/codex-universal). The build has been tested on Apple Silicon. You need uv, Bash, Node.js 22, jq, bsdtar, openssl, curl, internet access and at least **35 GiB of free space** for the base build.

```sh
git clone https://github.com/tylerpayne/quicksand-codex.git
cd quicksand-codex
uv sync --locked --all-packages
source .venv/bin/activate
./build.sh
./run.sh
quicksand-codex --dry-run "Identify this Linux guest."
```

The first launch imports the image through a temporary loopback registry. The CLI then uses the local disk in `.work/`. The headless dry run uses the real Python SDK, a scripted model response and a real guest runtime probe. No API key is needed.

## Try the desktop

```sh
poe image:desktop --standalone
poe demo:desktop
```

The [demo](examples/desktop.py) saves `runs/desktop.png`. It replays [scripted API replies](examples/desktop-responses.jsonl) through the SDK. The VM, applications, keyboard and mouse input, screenshots and program execution are real. Use `--output` to keep another capture. For a live model, set `OPENAI_API_KEY` on the host and run `poe demo:desktop --live --output runs/live.png`. Live turns and explicit compaction can incur charges.

The [builder](scripts/desktop.py) fetches Ubuntu packages over HTTPS on the host and checks byte counts and SHA-256 digests from the pinned image’s apt index. It streams the packages into an offline guest. Each desktop has an Xvfb display, Openbox, tint2, XTerm, Mousepad and NetSurf. No display server or VNC listener runs on the host.

Choose one build format for `.work/desktop`. The builder refuses to overwrite an existing destination. Use `--output DIR` to keep both.

| Build | Additional disk space on this Mac | When to use it |
| --- | ---: | --- |
| `poe image:desktop --standalone` | 8.53 GiB | Frequent launches. The prepared desktop boots independently. Keep 18 GiB free during conversion. |
| `poe image:desktop` | 401 MiB | Small local overlay. Quicksand hashes the backing disk at startup. Keep the base image in place. |

To use a different prepared image, pass `image=` in Python, `--image` on the CLI, or set `QUICKSAND_CODEX_IMAGE` for headless guests and `QUICKSAND_CODEX_DESKTOP_IMAGE` for desktops.

## What the agent can do

- `execute` runs Bash in the VM. `get_runtime` reads its OS, kernel, architecture and Node version.
- With `desktop=True`, the [Responses computer tool](https://developers.openai.com/api/docs/guides/tools-computer-use) can click, drag, scroll, type, press keys and request screenshots. The shell shares the guest display. Input never targets the host desktop.
- Each `sandbox.agent()` has its own conversation. Agents on the same VM see the same files and windows. Automatic and [explicit compaction](https://developers.openai.com/api/docs/guides/compaction) preserve the running machine.
- The host controls clients, tool availability, timeouts and request budgets. The model has no tools to grant network access, mount host files or manage VM lifetime.

Guests start with no network adapter or shared host folders. A live agent sends prompts, tool output and guest screenshots to OpenAI. Keep secrets out of the guest. Commands can modify its files, and a failed turn can leave changes in the current VM. Exiting the context discards that run’s writable layer.

[Python and CLI reference](packages/quicksand-codex/README.md) · [Benchmark CLI](packages/quicksand-codex-bench/README.md)

## Prompt-to-request benchmark

Ten fresh guests per row on one Apple M4. Each trial starts a new CLI process against a prepared image. The Python timer starts at entry to `CodexSandbox.launch()`. The CLI timer also includes process creation and imports. Both stop at the first HTTPX dispatch hook, before network transport or model inference. All replies here are offline fixtures.

| Current host agent | VM ready | Python to dispatch | CLI to dispatch |
| --- | ---: | ---: | ---: |
| [Headless](results/host/headless.csv) | 216 ms | **233 ms** | 490 ms |
| [Standalone desktop](results/host/desktop.csv) | 379 ms | **394 ms** | 628 ms |
| [Desktop overlay](results/host/overlay.csv) | 4,714 ms | **4,734 ms** | 5,079 ms |

In three separate memory trials per profile, median combined host footprint at readiness was **266 MiB headless** and **462 MiB with a desktop**. [Methods, memory samples and limitations](results/host/README.md)

The [previous Node.js guest agent](results/agent/README.md) reached dispatch in 245 ms from Python and 344 ms from the CLI in its installed-wheel series. That code and its 30 samples are archived separately.

## VM startup benchmark

The original 50 trials compare two images with one vCPU, 512 MiB of RAM, hardware acceleration, a fresh writable overlay, no network adapter and no shared folders. Each cell is the median of ten runs.

| What the timer includes | Codex-style ARM64 | Python 3.12 slim |
| --- | ---: | ---: |
| `await sandbox.start()` | **194 ms** | **184 ms** |
| Start through Python returning its boot ID and version | 207 ms | 198 ms |
| `uvx` launch through first Python output | 418 ms | 450 ms |
| Full `uvx` command including shutdown | **448 ms** | **481 ms** |
| Full command with the reference setup script and login shell | 702 ms | — |

The VM startup medians differed by about 10 ms. The images use different Python versions and the ranges overlap, so these data cannot isolate the effect of image size.

**First use costs more.** Downloading 10.39 GB of upstream layers took about 7½ minutes on the test connection. Importing the already-built image into an empty Quicksand cache and running the probe took [77.94 s and 55.64 s](results/imports.csv). Those import times exclude the download and build.

[Method](results/README.md) · [Codex starts](results/codex.csv) · [Control starts](results/slim.csv) · [CLI trials](results/commands.csv) · [Medians and ranges](results/timings.json)

## Workspace

This is a virtual uv workspace. The root owns `uv.lock` and development tools. Each package has its own `pyproject.toml`, `src/` tree and tests.

| Package | Public interface |
| --- | --- |
| [quicksand-codex](packages/quicksand-codex/README.md) | `from quicksand_codex import CodexSandbox` and the `quicksand-codex` CLI |
| [quicksand-codex-bench](packages/quicksand-codex-bench/README.md) | `quicksand-codex-bench` for new trials and CSV summaries |

With the environment activated, run these checks without a disk or API key. Ruff formats and lints Python. ty checks types. Set `QUICKSAND_CODEX_TEST_IMAGE` and `QUICKSAND_CODEX_TEST_DESKTOP_IMAGE` to prepared image directories to include the headless and desktop integration tests.

```sh
poe check
poe test
poe bench:verify
uv build --all-packages --no-sources
```

Use `poe format` to format Python and `pre-commit install` to enable the local check hook. Both wheels and source distributions are written to `dist/`.

## Image and existing scripts

The [pinned manifest](codex-universal-arm64.json) has 24 layers with 31.02 GB of regular file data before merging. The Quicksand importer counts that data across layers against a 16 GiB limit. The recipe verifies downloads and repacks affected layers with one version of each toolchain, removing temporary PHP build files. It preserves the upstream entrypoint. The resulting **8.56 GB** of file data fits in **3.09 GB** of compressed layers. The images stay on your machine.

```sh
./run.sh python - < scripts/probe.py
./run.sh /opt/entrypoint.sh -c 'node --version && rustc --version'
./measure.sh
```

The last command repeats the original VM startup comparison. Exploratory runs with and without a network adapter left QEMU processes running after shutdown. The host package now checks for a surviving QEMU child during cleanup. The [shutdown notes](results/README.md#shutdown-observation) describe cleanup and the separate network-disabled runs. Once all guests have exited, you can remove `.work/` to release the generated image and caches.

[Layer changes](results/derived-layers.json) · [Image digests and sizes](results/image-summary.json) · [Installed tools](results/toolchains.txt) · [Ubuntu packages](results/ubuntu-packages.tsv)
