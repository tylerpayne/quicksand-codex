# quicksand-codex-bench

Measure first Responses request dispatch from a new Python process and a fresh Quicksand VM. This workspace member depends on [quicksand-codex](https://github.com/tylerpayne/quicksand-codex/tree/main/packages/quicksand-codex).

With the [image prepared](https://github.com/tylerpayne/quicksand-codex#prepare-the-image) and the uv environment activated, run any series below.

```sh
quicksand-codex-bench --output runs/headless.csv
quicksand-codex-bench --desktop --output runs/desktop.csv
quicksand-codex-bench --summary runs/desktop.csv
quicksand-codex-bench --live --iterations 1 --output runs/live.csv
```

Offline runs start ten fresh VMs sequentially, using the real SDK with a local HTTP transport. The headless fixture reads runtime information. The desktop fixture types in the guest terminal and reads the file back using `execute`. Prepare a desktop with `poe image:desktop --standalone` or use `--desktop --image DIR`. Standalone images and overlays have different startup costs. Record the chosen image with your results.

The billed `--live` option uses the host’s `OPENAI_API_KEY`. It defaults to one trial, with at most two requests headless or three on the desktop, and 256 output tokens per request. Both modes accept `--prompt`, `--model` and `--image`.

The parent starts its timer before spawning the CLI. The child starts a second timer at entry to `quicksand_codex.run_once()`. Both use the same host monotonic clock and stop at the first HTTPX request hook. Live runs also measure the first completed request body write. A sample is saved after the turn succeeds, the CLI exits and the harness checks for leftover QEMU processes.

CSVs omit prompts, answers, secrets and host paths. Existing files are never overwritten. Completed trials survive an interrupted series. `--summary` checks trial numbers, boot IDs, modes, tool counts and timing order without starting any VMs. [Published measurements](https://github.com/tylerpayne/quicksand-codex/tree/main/results/host)
