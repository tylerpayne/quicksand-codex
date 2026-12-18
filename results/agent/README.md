# Historical guest-agent measurements

These results describe the [0.1.0 guest agent](https://github.com/tylerpayne/quicksand-codex/blob/5a384b5d94e38a36b48eee736f42b2d49bc72668/README.md). See the [host-side agent measurements](../host/README.md) for version 0.2.0.

The benchmark starts a fresh local Linux VM for every prompt. The guest runs a small Node.js agent and the Python host handles HTTPS. The question is how long it takes to **initiate the first model request**. Model generation, time to first token and shutdown happen after the timer stops.

## Results

Medians in milliseconds on one Apple M4 with 24 GiB of memory. Each column is calculated independently from the [initial workspace run](initial.csv), [repeat](repeat.csv) and [wheel installation](wheels.csv). The last row pools the 30 observations.

| Series | Trials | Launch to VM ready | VM ready to dispatch | Launch to dispatch | CLI to dispatch |
| --- | ---: | ---: | ---: | ---: | ---: |
| Initial workspace run | 10 | 1,018.97 | 226.43 | 1,295.32 | 1,783.94 |
| Workspace repeat | 10 | 292.84 | 55.24 | 349.29 | 467.78 |
| Installed wheels | 10 | 201.47 | 42.73 | 244.82 | 343.98 |
| All trials | 30 | 320.70 | 62.08 | 382.78 | 542.22 |

Host load changed substantially during the experiment. The initial series ran during heavy CPU and memory use. After memory pressure eased, the same workspace completed the repeat faster. The last series ran in a clean virtual environment with both packages installed from wheels and a lower host load average. These observations cannot isolate an effect of packaging on performance.

The first wheel trial took **3,078.61 ms** from launch to dispatch, including 3,000.70 ms waiting for the VM. The other nine took 236.84–254.08 ms. All ten are included. The three series have 30 distinct boot IDs. An interrupted check saved no observations before the complete wheel series.

## What executes

The [benchmark CLI](https://github.com/tylerpayne/quicksand-codex/blob/5a384b5d94e38a36b48eee736f42b2d49bc72668/packages/quicksand-codex-bench/src/quicksand_codex_bench/_measure.py) starts the installed `quicksand-codex` executable once per trial. The prompt was the same in all three series.

> Use get_runtime to report the OS and CPU architecture in two words.

1. The Python process calls [`CodexSandbox.launch()`](https://github.com/tylerpayne/quicksand-codex/blob/5a384b5d94e38a36b48eee736f42b2d49bc72668/packages/quicksand-codex/src/quicksand_codex/_sandbox.py), resolves the local disk and boots a fresh VM.
2. The [guest agent](https://github.com/tylerpayne/quicksand-codex/blob/5a384b5d94e38a36b48eee736f42b2d49bc72668/packages/quicksand-codex/src/quicksand_codex/_agent.mjs) receives the prompt on stdin, reads its Linux boot ID and constructs a Responses API request with the prompt and the definition of `get_runtime`.
3. The [host relay](https://github.com/tylerpayne/quicksand-codex/blob/5a384b5d94e38a36b48eee736f42b2d49bc72668/packages/quicksand-codex/src/quicksand_codex/_relay.py) checks the request. An HTTPX request hook records dispatch immediately before transport.
4. A local HTTPX mock requests the tool. The guest reads its OS, architecture, kernel release and Node version, then submits a second request with the result. The mock echoes those facts to verify the round trip. Only the first dispatch is timed.

All published samples use the offline transport and require no API key. The VM, prompt transfer, JavaScript runtime, tool execution and request construction are real. The mock replaces network I/O and model inference. Live attempts were unsuccessful and are excluded. A successful live run also records the time through the first HTTP body write, including connection setup.

## Clock and environment

- The parent records the host monotonic clock just before starting the CLI. The child uses the same clock. Its launch timer begins at entry to `CodexSandbox.launch()`, after Python imports and argument parsing.
- `vm_ready_ms` ends when Quicksand's `start()` returns. `first_request_ms` ends at the first request hook. `cli_first_request_ms` uses the earlier parent start and the same endpoint. VM-ready-to-dispatch is calculated per trial before taking the median.
- Host Python 3.12.9, HTTPX 0.29.0 and quick-sandbox 0.17.0. Guest Node.js 24.15.0 on Linux 6.18.68-0-virt, one vCPU and 512 MiB RAM. Guest networking and host folder sharing were disabled. The diagnostic control confirmed Apple HVF acceleration.
- The [same derived ARM64 image](../image-summary.json) was converted once from the verified local layers before measurement. The timer excludes downloading or converting it. Every trial gets a fresh writable overlay. The two workspace series preceded additional validation of the second tool request in the wheel build.
- Each sample is written after the agent completes, the CLI exits successfully and the harness checks for new QEMU processes. The benchmark starts no hosted Codex session, project checkout, dependency installation or full coding agent.

## Reproduce

From the repository root with the uv environment activated, check saved results without launching a VM.

```sh
quicksand-codex-bench --summary results/agent/initial.csv
quicksand-codex-bench --summary results/agent/repeat.csv
quicksand-codex-bench --summary results/agent/wheels.csv
```

To reproduce this version, use the [archived workspace](https://github.com/tylerpayne/quicksand-codex/blob/5a384b5d94e38a36b48eee736f42b2d49bc72668/README.md). New runs from the current checkout measure the host agent.
