# Host agent measurements

The host runs Python, the OpenAI SDK and the tool loop. The guest runs commands and, in desktop mode, an X11 session. The measurements below use real Quicksand VMs and a local HTTPX mock. No model inference, API traffic or hosted Codex scheduling is measured.

## First request

Medians in milliseconds from ten fresh CLI processes and ten distinct guest boot IDs per row. All three series used the same [prepared ARM64 base image](../image-summary.json). Each launch gets its own writable layer and one vCPU. Disk and OS caches were warm.

| Profile | VM ready | Ready to dispatch | Launch to dispatch | CLI to dispatch | Launch range |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Headless](headless.csv) | 215.91 | 16.15 | **233.03** | 490.13 | 220.72–293.90 |
| [Standalone desktop](desktop.csv) | 379.27 | 12.55 | **394.26** | 627.80 | 382.41–439.93 |
| [Saved desktop overlay](overlay.csv) | 4,713.73 | 22.55 | **4,733.58** | 5,078.71 | 4,473.54–5,239.51 |

The [parent](../../packages/quicksand-codex-bench/src/quicksand_codex_bench/_measure.py) starts a monotonic timer before spawning the CLI. The child starts its timer at entry to the [one-turn helper used in these trials](https://github.com/tylerpayne/quicksand-codex/blob/423f95ac93ea959e999fba7ebf60519dbb5f81b5/packages/quicksand-codex/src/quicksand_codex/_sandbox.py). That helper now lives in [run_once()](../../packages/quicksand-codex/src/quicksand_codex/_run.py). The client prepares its SDK resource during VM boot. VM readiness includes a focused terminal when a desktop is requested. The child then reads the Linux boot ID and dispatches the first Responses request. Both timers end at the same HTTPX request hook. The median of the per-trial differences can differ from a difference of medians.

The CLI submitted the same prompt for both profiles, asking `get_runtime` to report the OS and architecture. The offline fixture selects its actions by tool availability. Headless runs completed two SDK requests around a runtime probe. Desktop runs completed three around a native computer action batch and a guest shell read. Each fixture verified guest output before returning. The harness checked for leftover QEMU processes before accepting each trial. The blank `request_sent_ms` column is intentional because the fixture did not write a network request.

The 401 MiB overlay records a dependency on the 8.3 GiB base. Quicksand verifies the entire backing disk on restore. The 8.53 GiB standalone image combines those layers once. Both maintain the same per-launch isolation.

## What affected startup

- The SDK lazily loads its Responses resource. Five [sequential initialization trials](serial.csv) reached dispatch in a median 330.09 ms. Five [overlapped trials](overlap.csv) reached 236.86 ms. The published launch path overlaps SDK initialization with guest boot.
- Starting XTerm while Openbox was still initializing produced widely varying results. The [first desktop series](before-wm.csv) ranged from 409.62 to 1,945.43 ms, with a median of 1,508.91 ms. The current startup script waits for Openbox to own the root window and checks terminal focus. The standalone range above reflects that change.
- The three principal series and three diagnostic series contain 50 unique boot IDs. An unsuccessful launch during script development recorded no timing sample. Exploratory smoke tests are excluded. This is one machine with varying host load, not a controlled cross-platform performance claim.

## Memory

The [six footprint samples](footprint.csv) use three alternating pairs of fresh Python processes. Figures are median MiB. The total sums macOS `proc_pid_rusage` physical footprint for the host Python process, its Quicksand reaper and QEMU. The imported Python process alone measured about 49–50 MiB. Measurements were taken 400 ms after creating the agent and again 400 ms after the offline turn. They are point samples, so higher peaks are possible.

| Profile | Configured guest RAM | Ready total | Ready QEMU | After turn total | After turn QEMU | Guest available after turn |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Headless | 512 | 266.20 | 206.92 | 451.14 | 370.49 | 414.21 |
| Standalone desktop | 1,024 | 462.36 | 403.25 | 494.55 | 414.17 | 820.41 |

The two fixtures perform different work. The headless probe launches Node to read its version. The desktop fixture types in XTerm, takes a screenshot and checks the resulting file. The final column is Linux `MemAvailable` from `/proc/meminfo`. It is a different measure from host physical footprint.

## Reproduce

The environment was an Apple M4 with 24 GiB RAM, HVF acceleration, host Python 3.12.9, openai 2.54.0, HTTPX 0.29.0, quick-sandbox 0.17.0, quicksand-core 0.18.0 and quicksand-qemu 0.6.0. The guest was Ubuntu 24.04.4 ARM64 on Linux 6.18.68-0-virt, with no shared host folders or network adapter. The benchmark used the installed uv workspace entry points.

After [preparing the base image](../../README.md#prepare-the-image) and activating the environment, use fresh destinations.

```sh
poe image:desktop --standalone --output .work/standalone
poe image:desktop --output .work/overlay
quicksand-codex-bench --output runs/headless.csv
quicksand-codex-bench --desktop --image .work/standalone --output runs/standalone.csv
quicksand-codex-bench --desktop --image .work/overlay --output runs/overlay.csv
```

Run `poe bench:verify` to read the main timing series without booting a guest. The [earlier Node agent](../agent/README.md) used a different request path. The [editor screenshot](desktop.png) is from a separate [two-turn demo](../../examples/desktop.py).
