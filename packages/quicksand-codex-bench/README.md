# quicksand-codex-bench

Measure how long a new agent takes to issue its first Responses request. This workspace member depends on [quicksand-codex](https://github.com/tylerpayne/quicksand-codex/tree/main/packages/quicksand-codex) and uses its installed CLI.

## Run

From a checkout with a [prepared disk](https://github.com/tylerpayne/quicksand-codex#prepare-the-image) and activated uv environment, run one of these commands.

```sh
quicksand-codex-bench --output runs/offline.csv
quicksand-codex-bench --summary runs/offline.csv
quicksand-codex-bench --live --iterations 1 --output runs/live.csv
```

The default runs ten fresh VMs one at a time. The model transport is simulated and the guest executes a real read-only tool. Use `--prompt` for a different input or `--image` for a converted disk directory. The live option uses the host's `OPENAI_API_KEY`, defaults to one trial and can incur charges for up to two requests per trial.

Each trial starts a new CLI process. The parent starts its timer immediately before spawning it. The child starts a second timer at entry to `CodexSandbox.launch()`. Both use the same host monotonic clock and stop at the first HTTPX request hook. A separate live timestamp records the first completed HTTP request body write. The agent must finish and the CLI must exit successfully before a sample is saved. New QEMU processes still present after exit stop the series.

Output CSVs omit prompts, answers, secrets and host paths. The command refuses to overwrite an existing file. It preserves completed trials if a later one fails. `--summary` checks one CSV for duplicate boot IDs, inconsistent modes, missing trial numbers and invalid timings without starting a VM.
