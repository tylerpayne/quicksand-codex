# quicksand-codex

`CodexSandbox` starts a disposable Linux VM from a local Quicksand disk. The guest has one virtual CPU, 512 MiB of RAM, no network adapter and no shared folders by default.

## Prepare a disk

Use the [Apple Silicon image recipe](https://github.com/tylerpayne/quicksand-codex#prepare-the-image) once. Run Python from the checkout or set `QUICKSAND_CODEX_IMAGE` to the absolute directory containing `manifest.json` and `image.qcow2`. You can also pass that directory as `image=` or `--image`. The wheel contains the launcher and guest agent. The disk stays on your machine.

## Python

```python
import asyncio

from quicksand_codex import CodexSandbox


async def main() -> None:
    result = await CodexSandbox.launch(
        "Use get_runtime and tell me which OS and CPU architecture you see.",
        dry_run=True,
    )
    print(result.text)
    print(f"First request in {result.first_request_ms:.1f} ms")

    async with CodexSandbox(memory="1G", cpus=2) as vm:
        command = await vm.execute(["python", "--version"])
        print(command.stdout)


asyncio.run(main())
```

## CLI

```sh
quicksand-codex --dry-run "Use get_runtime to identify the guest."
quicksand-codex --json "Use get_runtime to identify the guest."
```

The first command uses a local two-turn fixture and returns real runtime facts from the VM. The second uses the host's `OPENAI_API_KEY` and can incur API charges. Live mode defaults to `gpt-6-luna`. Use `--model` for another Responses model that supports function calling and reasoning effort `none`. A live launch can make up to two requests of up to 256 output tokens each.

A Node.js agent in the guest constructs the [Responses API](https://developers.openai.com/api/docs/guides/function-calling) input, handles tool calls and prepares the final answer. Its only tool reads the guest OS, kernel, architecture and Node version. The Python host validates each request and forwards it to OpenAI over HTTPS. It sends the model's output items back over Quicksand's standard streams. The API key stays on the host. The service receives the prompt and any requested runtime facts.

`AgentResult.first_request_ms` measures from entry to `launch()` through the first HTTPX request hook. `request_sent_ms` includes connection setup through the first live HTTP body write. It is absent in offline mode. Both exclude time spent waiting for the model's answer. The method returns after the agent finishes and the VM shuts down.
