"""Expose two bounded guest operations to a Responses agent."""

from openai.types.responses import ResponseFunctionToolCall, ToolParam
from openai.types.responses.response_input_param import FunctionCallOutput
from pydantic import ValidationError
from quicksand import Sandbox

from ._types import CommandOutput, Execute, GetRuntime, Runtime

DISPLAY_ENV = {"DISPLAY": ":99", "XDG_RUNTIME_DIR": "/run/quicksand-desktop"}


class Capture:
    """Limit each stream while still draining the guest transport."""

    value: str
    truncated: bool
    _limit: int

    def __init__(self, limit: int = 16_384) -> None:
        """Keep only the leading characters."""
        self._limit = limit
        self.truncated = False
        self.value = ""

    def __call__(self, chunk: str) -> None:
        """Record the first part of an output stream in constant space."""
        remaining = self._limit - len(self.value)
        if len(chunk) > remaining:
            self.truncated = True
        self.value += chunk[:remaining]


def tools(*, desktop: bool) -> list[ToolParam]:
    """Describe the exact operations the host is prepared to handle."""
    available: list[ToolParam] = [
        {
            "type": "function",
            "name": "execute",
            "strict": True,
            "description": "Run Bash in the disposable Linux guest. Set cwd to null for the default directory. Output is capped per stream. Timeout is 30 seconds.",
            "parameters": Execute.model_json_schema(),
        },
        {
            "type": "function",
            "name": "get_runtime",
            "strict": True,
            "description": "Read the guest OS, kernel, architecture and Node version.",
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
                "required": [],
            },
        },
    ]
    if desktop:
        available.append({"type": "computer"})
    return available


async def execute(vm: Sandbox, args: Execute, *, desktop: bool) -> CommandOutput:
    """Run model-supplied text only through the guest agent."""
    out, err = Capture(), Capture()
    result = await vm.execute(
        args.command,
        shell="/bin/bash",
        timeout=30,
        cwd=args.cwd,
        env=DISPLAY_ENV if desktop else None,
        on_stdout=out,
        on_stderr=err,
        capture_output=False,
    )
    return CommandOutput(
        exit_code=result.exit_code,
        stdout=out.value,
        stderr=err.value,
        truncated=out.truncated or err.truncated,
    )


async def call_function(
    vm: Sandbox, call: ResponseFunctionToolCall, *, desktop: bool
) -> FunctionCallOutput:
    """Validate the tool name and parameters without reflecting arbitrary attributes."""
    if not call.call_id or call.status not in (None, "completed") or call.namespace:
        raise RuntimeError("Invalid or incomplete guest function call")
    try:
        match call.name:
            case "execute":
                args = Execute.model_validate_json(call.arguments, strict=True)
                result = await execute(vm, args, desktop=desktop)
            case "get_runtime":
                GetRuntime.model_validate_json(call.arguments, strict=True)
                probe = await execute(
                    vm,
                    Execute(command="uname -r && uname -m && node --version", cwd=None),
                    desktop=False,
                )
                if (
                    probe.exit_code
                    or probe.truncated
                    or len(probe.stdout.splitlines()) != 3
                ):
                    raise RuntimeError("Guest runtime probe failed")
                kernel, arch, node = probe.stdout.splitlines()
                result = Runtime(os="linux", kernel=kernel, arch=arch, node=node)
            case _:
                raise RuntimeError("The model requested an unavailable function")
    except ValidationError as exc:
        raise RuntimeError("Invalid guest tool arguments") from exc
    return {
        "type": "function_call_output",
        "call_id": call.call_id,
        "output": result.model_dump_json(),
    }
