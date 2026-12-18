# quicksand-codex

A Python host runs the OpenAI Responses loop. A disposable [Quicksand](https://github.com/microsoft/quicksand) VM provides a Linux shell and optional desktop. The default model is `gpt-6-luna`. Use Python 3.12 or later and a [prepared local disk](https://github.com/tylerpayne/quicksand-codex#prepare-the-image).

## Give the agent a sandbox

In 0.3, construct `CodexAgent(sandbox=sandbox, ...)` directly. The timed one-turn helper is now the package function `run_once()`. Existing CLI commands still work.

```python
import asyncio
from pathlib import Path

from quicksand_codex import CodexAgent, CodexSandbox


async def main() -> None:
    async with CodexAgent(
        sandbox=CodexSandbox(desktop=True),
        instructions="Check every change in the guest before reporting it.",
        reasoning_effort="low",
        compact_threshold=100_000,
    ) as agent:
        await agent.send("Create /tmp/report.py in Mousepad and save it.")
        await agent.compact()
        result = await agent.send(
            "Run that program in the visible terminal and explain the output.",
            on_text=lambda delta: print(delta, end="", flush=True),
        )
        print(result.input_tokens, result.output_tokens)
        assert agent.sandbox.desktop is not None
        Path("guest.png").write_bytes(await agent.sandbox.desktop.screenshot())


asyncio.run(main())
```

`CodexAgent()` uses a headless `CodexSandbox()` by default. Entering the agent context boots an idle sandbox and opens a host client using `OPENAI_API_KEY`. The agent closes the resources it started on exit, including when a turn fails. Use `dry_run=True` to exercise the tools with local scripted replies.

### Share a running sandbox

```python
import asyncio

from openai import AsyncOpenAI
from quicksand_codex import CodexAgent, CodexSandbox


async def main() -> None:
    async with AsyncOpenAI(max_retries=0) as client, CodexSandbox() as sandbox:
        author = CodexAgent(sandbox=sandbox, client=client)
        reviewer = CodexAgent(sandbox=sandbox, client=client)
        await author.send("Write a Python calculator in /tmp/calc.py.")
        review = await reviewer.send("Test /tmp/calc.py and report any bugs.")
        print(review.text)
        print((await sandbox.execute(["cat", "/tmp/calc.py"])).stdout)


asyncio.run(main())
```

Each agent has a separate conversation. The two agents above share files, processes and any desktop windows. Calls to one agent are serialized. Use separate VMs when you need isolation between agents.

A running sandbox and a client you supply remain open when the agent exits. You can call `send()` directly with an already-running sandbox. If you omit `client=` in that case, each operation opens and closes its own client. Use `async with CodexAgent(sandbox=sandbox)` to reuse one client across turns.

### Responses options

| Host call | Behavior |
| --- | --- |
| `CodexAgent(model=..., instructions=...)` | Set the model and task instructions for the conversation. |
| `CodexAgent(reasoning_effort="low", reasoning_summary="auto", prompt_cache_key="project-1")` | Request model-supported reasoning options and a cache key. The default effort is `none`. |
| `CodexAgent(max_tool_calls=12, max_output_tokens=4096, timeout=180)` | Set the per-turn tool and time limits and per-request output limit. The last permitted request must answer without tools. |
| `agent.send(prompt, on_text=..., on_event=...)` | Await an `AgentTurn`. Either optional synchronous callback enables streaming. `on_event` receives SDK events including tool-call and usage events. |
| `agent.send(prompt, text=...)` | Supply the SDK’s `ResponseTextConfigParam`, including verbosity or a strict JSON schema. Parse the returned `.text` with your chosen model. |
| `agent.last_response` | Read the final SDK response for the most recent successful turn. `AgentTurn` aggregates input and output token counts across requests. |
| `agent.compact()` | Replace history with the complete standalone compaction window. This is a separate API request. |

The agent uses `store=False` and replays the response items it needs, including encrypted reasoning. At the default threshold of 100,000 tokens, the service can compact automatically. After automatic compaction, the agent sends the latest compaction item and subsequent items in order. Set `compact_threshold=None` to opt out. Explicit [compaction](https://developers.openai.com/api/docs/guides/compaction) keeps the entire returned window. Only completed turns update conversation history. An interrupted turn may already have changed the guest.

## OpenRouter

Use a host client with an explicit [OpenRouter Responses](https://openrouter.ai/docs/api_reference/responses/overview) endpoint and a provider-qualified model name. In the example below, the `desktop` function returns a screenshot with each action batch. It uses the same guest controls and validation as native computer use. The client sends the guest screenshot to OpenRouter and the chosen provider.

```python
import asyncio
import os

from openai import AsyncOpenAI
from quicksand_codex import CodexAgent, CodexSandbox


async def main() -> None:
    async with (
        AsyncOpenAI(
            api_key=os.environ["OPENROUTER_API_KEY"],
            base_url="https://openrouter.ai/api/v1",
            max_retries=0,
        ) as client,
        CodexAgent(
            sandbox=CodexSandbox(desktop=True),
            client=client,
            model="openai/gpt-6-luna",
            computer_tool="function",
        ) as agent,
    ):
        reply = await agent.send("Take a guest screenshot and describe the terminal.")
        print(reply.text)


asyncio.run(main())
```

The default `computer_tool="native"` uses the Responses `computer` tool. Select `"function"` for gateways that support image-valued function results and omit native computer calls. The host exposes only the selected protocol. Both modes require `desktop=True` for GUI access. The [OpenRouter demo](../../examples/desktop.py) uses automatic compaction because the tested gateway returned HTTP 404 for explicit `agent.compact()`.

## Guest capabilities

`CodexSandbox()` defaults to a single vCPU, 512 MiB of guest RAM and no NIC or shared folders. `desktop=True` uses 1 GiB of guest RAM by default. Pass `memory=` and `cpus=` to customize. Pass the local image directory or set `QUICKSAND_CODEX_IMAGE` for headless runs or `QUICKSAND_CODEX_DESKTOP_IMAGE` for desktops.

The model sees only these tools.

- `execute(command, cwd)` runs Bash inside the guest with a 30-second timeout. It returns the exit code, up to 16,384 characters per output stream and a truncation flag. Use `null` for the default working directory. Host applications can also use Quicksand’s `await sandbox.execute(["python", "-V"])` directly.
- `get_runtime()` returns guest OS, kernel, architecture and Node version.
- `computer` is available with `desktop=True`. One batch can include up to 32 clicks, double clicks, moves, drags, scrolls, keystrokes, text entries, waits and screenshot requests. The handler validates the batch, sends actions to the guest’s 1280 × 800 X11 session and returns one PNG. Pending safety checks stop the operation. Multiline and non-ASCII input use the guest clipboard.

The model cannot add mounts, change networking, choose host screenshot paths or control VM lifetime. Guest commands can run as root. A live turn can send guest content, including screenshots and file contents, to the API. Use disposable data and inspect results before using them elsewhere.

## One turn or an offline demo

```sh
quicksand-codex --dry-run "Probe the guest."
quicksand-codex --desktop --dry-run "Test the terminal."
quicksand-codex --desktop --stream "Open an editor and write a haiku."
```

The first two commands use fixed scripted replies, regardless of the prompt. The last makes real API requests and requires a host key. A default live turn allows up to 13 requests. Use `--max-tool-calls`, `--max-output-tokens`, `--compact-threshold` and `--reasoning-effort` to adjust the limits and model settings. `--json` emits one result with request timestamps.

```python
import asyncio
from quicksand_codex import run_once

result = asyncio.run(run_once("Probe the guest.", dry_run=True))
print(result.text, result.first_request_ms)
```

`run_once()` is the one-shot timing helper. It starts and stops its own VM. For multiple turns, use the context manager shown above. The [desktop exercise](https://github.com/tylerpayne/quicksand-codex#try-the-desktop) also supports replaying a two-turn session without an API key.
