# Development

[Prepare the image](README.md#prepare-the-image) to run VMs. For local checks, only the uv workspace is required.

```sh
uv sync --locked --all-packages
source .venv/bin/activate
pre-commit install
poe check
poe test
poe bench:verify
```

Use `poe format` to format code. Set `QUICKSAND_CODEX_TEST_IMAGE` and `QUICKSAND_CODEX_TEST_DESKTOP_IMAGE` to prepared image directories to include VM integration tests. Build both packages into `dist/` with `uv build --all-packages --no-sources`.

## Local images

The [pinned ARM64 manifest](codex-universal-arm64.json) comes from [OpenAI’s Codex reference image](https://github.com/openai/codex-universal). Its 24 layers contain 31.02 GB before merging, above Quicksand’s 16 GiB import limit. [build.sh](build.sh) verifies the downloads, keeps one version of each toolchain and removes temporary PHP build files. The [result](results/image-summary.json) contains 8.56 GB of files in 3.09 GB of compressed layers.

`./run.sh` imports the image once through a temporary loopback registry and reuses the local disk. Try a guest command or stream a script over stdin.

```sh
./run.sh python - < scripts/probe.py
./run.sh /opt/entrypoint.sh -c 'node --version && rustc --version'
```

The [desktop builder](scripts/desktop.py) verifies Ubuntu packages on the host and installs them in an offline VM. Choose one format for `.work/desktop`, or use `--output DIR` for a second build.

| Command | Disk added on the test Mac | Tradeoff |
| --- | ---: | --- |
| `poe image:desktop --standalone` | 8.53 GiB | Faster startup. Keep 18 GiB free during conversion. |
| `poe image:desktop` | 401 MiB | Keep the base disk in place. Quicksand hashes it on each launch. |

Override the disk with `--image`, `QUICKSAND_CODEX_IMAGE` or `QUICKSAND_CODEX_DESKTOP_IMAGE`. After [checking that all guests have exited](results/README.md#shutdown-observation), you can remove `.work/` to reclaim the generated disks and caches.

[Run benchmarks](packages/quicksand-codex-bench/README.md) · [Layer changes](results/derived-layers.json) · [Installed tools](results/toolchains.txt) · [Ubuntu packages](results/ubuntu-packages.tsv)
