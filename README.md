# quicksand-codex

Start a fresh Linux VM with a user prompt, run an agent inside it, and measure when it issues its first OpenAI Responses API request.

```python
import asyncio

from quicksand_codex import CodexSandbox

result = asyncio.run(CodexSandbox.launch("Which OS am I running?", dry_run=True))
print(result.text)
print(f"First request in {result.first_request_ms:.0f} ms")
```

On an Apple M4, the installed wheels reached **first request dispatch in 245 ms** from Python and **344 ms** from a fresh CLI process. These are medians over ten new VMs using a cached disk and an offline model fixture. Across all 30 trials under varying host load, the medians were 383 ms and 542 ms. [See the raw data and timing boundaries](results/agent/README.md).

## Prepare the image

The [Quicksand](https://github.com/microsoft/quicksand) VM uses a local ARM64 disk derived from [OpenAI’s Codex reference image](https://github.com/openai/codex-universal). The build has been tested on Apple Silicon. You need uv, Bash, Node.js 22, jq, bsdtar, openssl, curl, internet access and at least **35 GiB of free disk space**. The build and runtime work without a Docker daemon.

```sh
git clone https://github.com/tylerpayne/quicksand-codex.git
cd quicksand-codex
uv sync --locked --all-packages
source .venv/bin/activate
./build.sh
./run.sh
```

The first launch imports the image through a temporary loopback registry. The Python package finds the converted disk in `.work/` when run from the checkout. To use a prepared disk elsewhere, pass `--image` or set `QUICKSAND_CODEX_IMAGE` to the directory containing `manifest.json` and `image.qcow2`.

## Run an agent

```sh
quicksand-codex --dry-run "Use get_runtime to identify the guest."
quicksand-codex-bench
```

The first command exercises the full agent loop with a local tool-call fixture. The second measures ten fresh VMs and saves a CSV in `runs/`. Both work without an API key.

For a live answer, set `OPENAI_API_KEY` in the host environment. The following commands each start one guest and can incur charges for up to two API requests.

```sh
quicksand-codex "Use get_runtime to identify the guest."
quicksand-codex-bench --live --iterations 1
```

The Node.js agent in the guest constructs the [Responses API](https://developers.openai.com/api/docs/guides/function-calling) request, handles the tool call and returns the answer. Its single read-only tool reports the guest OS, kernel release, architecture and Node version. The Python host validates requests and supplies the API key over HTTPS. The guest has no network adapter, shared host directory or API key.

## Prompt-to-request benchmark

Each row reports independent medians from ten fresh guests. The launch clock starts at entry to `CodexSandbox.launch()`. The CLI clock also includes spawning the process and importing Python packages. Both stop just before HTTP transport. All three series use a simulated model response.

| Series | VM ready | Launch to dispatch | CLI to dispatch |
| --- | ---: | ---: | ---: |
| [First run under load](results/agent/initial.csv) | 1,019 ms | 1,295 ms | 1,784 ms |
| [Workspace repeat](results/agent/repeat.csv) | 293 ms | 349 ms | 468 ms |
| [Installed wheels](results/agent/wheels.csv) | 201 ms | 245 ms | 344 ms |

Host load changed between series. The wheel run includes a 3.08 s first trial. Its other nine launch times were 237–254 ms. These timings describe a minimal local agent and exclude model generation and hosted Codex scheduling. [Method and limitations](results/agent/README.md)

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

With the environment activated, run these checks without a disk or API key. Ruff formats and lints Python. ty checks types. Set `QUICKSAND_CODEX_TEST_IMAGE` to a prepared image directory to include the VM integration test.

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

The last command repeats the original VM startup comparison. Two exploratory trials with default networking left QEMU processes running after shutdown. The [shutdown notes](results/README.md#shutdown-observation) describe cleanup and the separate network-disabled runs. Once all guests have exited, you can remove `.work/` to release the generated image and caches.

[Layer changes](results/derived-layers.json) · [Image digests and sizes](results/image-summary.json) · [Installed tools](results/toolchains.txt) · [Ubuntu packages](results/ubuntu-packages.tsv)
