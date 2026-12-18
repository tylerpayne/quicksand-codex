# quicksand-codex

How long does it take to boot a Linux development environment with Python, Node, Rust, Go, Java and Swift?

On an Apple M4, [Quicksand](https://github.com/microsoft/quicksand) started a fresh VM in **194 ms** using a cached disk built from [OpenAI’s Codex reference image](https://github.com/openai/codex-universal). The first Python command finished **207 ms** after startup began. The smaller Python slim control took **184 ms** and **198 ms** respectively.

This project measures local VM startup. Hosted Codex scheduling, repository checkout, dependency installation and agent initialization are outside the measurement.

## Results

Medians in milliseconds across 10 runs per configuration. The 50 measured guests ran one at a time with hardware acceleration, a fresh writable overlay, no network adapter and no shared folders.

| What the timer includes | Codex-style ARM64 | Python 3.12 slim |
| --- | ---: | ---: |
| `await sandbox.start()` | **194** | **184** |
| Start through the guest returning its boot ID and Python version | 207 | 198 |
| `uvx` launch through the first Python output | 418 | 450 |
| Full `uvx` command, including shutdown | **448** | **481** |
| Full command with the reference setup script and login shell | 702 | — |

The median VM startup times differed by about 10 ms. The larger image had a lower median for the full CLI command in this sample. The images used different Python versions and the measured ranges overlap, so this comparison can't isolate the effect of image size.

**First use costs more.** With an empty Quicksand cache, importing the already-built image from a local registry and running the probe took [77.94 s and 55.64 s](results/imports.csv). Downloading the 10.39 GB upstream layers took about 7½ minutes on the test connection. Image preparation and the download are separate from both import timings.

[Method and environment](results/README.md) · [Codex starts](results/codex.csv) · [Control starts](results/slim.csv) · [CLI samples](results/commands.csv) · [Medians and ranges](results/timings.json)

## Check the numbers without a VM

With Node.js 22, the following command recalculates all 12 metrics from the published CSVs and checks them against the summary. It also checks for duplicate boot IDs, missing trials and failed CLI commands.

```sh
node scripts/summarize.mjs
```

## Run it on Apple Silicon

The build uses zsh, Node.js 22, `uvx`, `jq`, `bsdtar`, `openssl` and `curl`. Allow at least **35 GiB of free disk space** for the build and import. The host needs internet access to fetch public artifacts. Quicksand runs the guests without a Docker daemon.

```sh
git clone https://github.com/tylerpayne/quicksand-codex.git
cd quicksand-codex
./build.zsh
./run.zsh
```

The first launch imports the image through a temporary loopback registry. Subsequent runs reuse the converted disk. Stream a local script through stdin, run a command in the upstream login environment, or repeat the benchmark.

```sh
./run.zsh python - < scripts/probe.py
./run.zsh /opt/entrypoint.sh -c 'node --version && rustc --version'
./measure.zsh
```

The image and caches stay under `.work/`. New measurements go into `runs/`. After all guests have exited, removing `.work/` releases the generated image and caches. Keep it for repeat launches.

## How the image fits

The [pinned ARM64 manifest](upstream/arm64.json) has 24 layers with 31.02 GB of regular file data before merging. The Quicksand importer used here counts file data across layers against a 16 GiB limit. Deleting old versions in a final layer would leave their bytes in earlier layers.

The build verifies each download, repacks the affected layers with one version of each toolchain, drops temporary PHP build files and preserves the upstream entrypoint. The result contains **8.56 GB** of file data in **3.09 GB** of compressed layers. The binaries stay on the machine that builds them.

[Layer changes](results/derived-layers.json) · [Image digests and sizes](results/image-summary.json) · [Installed tools](results/toolchains.txt) · [Ubuntu packages](results/ubuntu-packages.tsv)

## Shutdown observation

Two earlier trials with default networking left a QEMU process using about one CPU core after shutdown. This happened once on each image. The cause is unknown. The [shutdown notes](results/README.md#shutdown-observation) explain the separate runs and cleanup checks. Every guest in the network-disabled comparison passed an independent process check.
