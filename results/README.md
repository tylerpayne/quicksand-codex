# VM startup benchmark

The original 50 trials compared two cached images on an Apple M4. Each cell is the median of ten runs. Run `./measure.sh` to repeat the comparison.

| What the timer includes | Codex-style ARM64 | Python 3.12 slim |
| --- | ---: | ---: |
| `await sandbox.start()` | **194 ms** | **184 ms** |
| Start through Python returning its boot ID and version | 207 ms | 198 ms |
| `uvx` launch through first Python output | 418 ms | 450 ms |
| `uvx` through shutdown | **448 ms** | **481 ms** |
| With the reference setup script and login shell | 702 ms | — |

Each image used a different Python version, so the timings cannot isolate the effect of image size. For time to first model request, see the [host agent](host/README.md) and [earlier guest agent](agent/README.md) benchmarks.

## Environment

- Apple M4, 10 CPU cores, 24 GiB RAM, macOS 15.4.1 on ARM64.
- Python 3.13.3 on the host, uvx 0.7.6, quick-sandbox 0.17.0, quicksand-core 0.18.0, quicksand-qemu 0.6.0, quicksand-net 0.1.1 and quicksand-kernel 0.2.3.
- Linux 6.18.68-0-virt under Apple Hypervisor.framework (HVF). Each guest had one vCPU, 512 MiB RAM, no network adapter and no shared directories.
- Control image `python:3.12-slim` with Python 3.12.16. The original ARM64 manifest digest was `sha256:d85015f061f0c189e6cc615135bf107d344b9eedcfaaf9d13c45aca0377c6a35`. The benchmark uses the tag, which can change.
- Ubuntu 24.04.4 LTS with Python 3.14.4 in the derived [Codex reference image](https://github.com/openai/codex-universal). See the [source manifest](../codex-universal-arm64.json), [measured image sizes](image-summary.json) and [tool versions](toolchains.txt). OpenAI's [cloud environment documentation](https://developers.openai.com/codex/cloud/environments/) describes how projects can select different versions or install dependencies.

## What the CSVs measure

The [API harness](../scripts/boot.py) runs a fresh VM per sample after warming each image. `start_ms` ends when `Sandbox.start()` returns. `python_ready_ms` starts at the same point and includes executing Python in the guest and receiving its boot ID and version. `stop_ms` times the stop call separately. The reported kernel sub-timer was zero in these samples, so the summary uses wall-clock timings. All 20 guest boot IDs are distinct.

The [CLI harness](../scripts/commands.mjs) launches a separate uvx process and streams [the probe](../scripts/probe.py) through stdin. `stdout_ms` ends at the first Python version line. `total_ms` ends when the process closes. Each of ten rounds runs both images directly and the larger image via `/opt/entrypoint.sh -c 'python -'`. The order reverses every round. There are 30 CLI samples and 20 API samples. Every run passed a process check outside the timed region.

Downloading 10.39 GB of layers took about 7½ minutes. After the build, the two [first imports](imports.csv) into empty Quicksand caches took 77.94 s and 55.64 s. Timing began after the loopback registry started serving the local layers and included image conversion, boot, Python execution and shutdown. Host filesystem caches were not flushed. A separate launcher smoke test during repository packaging took 85.67 s with a new Quicksand cache.

The [summary](timings.json) reports the minimum, median and maximum. The median averages the fifth and sixth sorted values. Run `node scripts/summarize.mjs` from the project root to verify all the published aggregates.

## Shutdown observation

During exploratory testing with the default network configuration, shutdown took 10.21 seconds on the slim image and 10.27 seconds on the Codex-style image. In both cases Quicksand logged that its reaper failed to exit, then sent SIGKILL to the reaper. A QEMU child remained under PID 1 using about one core. Matching the open VM disks identified the two processes. Both were terminated and verified gone.

The initial runs and the interrupted repeat are excluded from the main results because leftover CPU activity could bias subsequent measurements. The full network-disabled comparison was repeated with a separate exit check after every VM. Those checks passed. This observation alone cannot establish a root cause or failure rate.

A later host-agent smoke test reproduced the orphan with `network=False` on the headless Codex guest. The surviving child was identified by its exact open overlay, terminated and verified gone. Networking is not a necessary condition. In quicksand-core 0.18.0 the manager allows two five-second waits before killing the reaper, while the reaper allows QEMU fifteen seconds before escalating. The order is consistent with the orphan. The reason QEMU occasionally hangs is still unknown. The [host package](../packages/quicksand-codex/src/quicksand_codex/_shutdown.py) now retains the identity of the matching reaper child across normal shutdown and verifies its exit.

[Installed Ubuntu packages](ubuntu-packages.tsv) · [Python and global Node packages](packages.txt) · [Layer changes](derived-layers.json)

To check the installed tools after building, run `./run.sh /opt/entrypoint.sh -c "$(cat scripts/verify.sh)"` from the repository root.
