"""Expose bounded guest operations to a Responses agent."""

from typing import TYPE_CHECKING

from openai.types.responses import (
    ResponseComputerToolCall,
    ResponseFunctionToolCall,
    ToolParam,
)
from openai.types.responses.response_input_param import (
    ComputerCallOutput,
    FunctionCallOutput,
)
from pydantic import ValidationError
from quicksand import Sandbox

from ._types import (
    CommandOutput,
    ComputerToolMode,
    DesktopActions,
    Execute,
    GetRuntime,
    Runtime,
)

if TYPE_CHECKING:
    from ._sandbox import CodexSandbox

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


def tools(*, desktop: bool, computer_tool: ComputerToolMode) -> list[ToolParam]:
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
    if desktop and computer_tool == "function":
        # SDK output models allow extra fields. Strict function tools require
        # closed objects and explicit nulls for optional modifier keys.
        schema = DesktopActions.model_json_schema()
        for action in schema["$defs"].values():
            action["additionalProperties"] = False
            action["required"] = list(action["properties"])
            for field in action["properties"].values():
                field.pop("default", None)
        available.append(
            {
                "type": "function",
                "name": "desktop",
                "description": "Control the guest desktop. Start with a screenshot. Each batch returns a fresh screenshot. Use screen pixels for coordinates and one keypress per chord. Set keys to null for an unmodified click.",
                "strict": True,
                "parameters": schema,
            }
        )
    elif desktop:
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


async def call_tool(
    vm: "CodexSandbox",
    call: ResponseFunctionToolCall | ResponseComputerToolCall,
    *,
    computer_tool: ComputerToolMode,
) -> FunctionCallOutput | ComputerCallOutput:
    """Run only tools enabled for this sandbox and host-selected protocol."""
    if isinstance(call, ResponseComputerToolCall):
        if vm.desktop is None or computer_tool != "native":
            raise RuntimeError("Native computer calls are disabled")
        return await vm.desktop.handle(call)
    if not call.call_id or call.status not in (None, "completed") or call.namespace:
        raise RuntimeError("Invalid or incomplete guest function call")
    try:
        match call.name:
            case "execute":
                args = Execute.model_validate_json(call.arguments, strict=True)
                result = await execute(vm, args, desktop=vm.desktop is not None)
            case "desktop" if vm.desktop is not None and computer_tool == "function":
                batch = DesktopActions.model_validate_json(call.arguments, strict=True)
                url = await vm.desktop.apply_actions(batch.actions)
                return {
                    "type": "function_call_output",
                    "call_id": call.call_id,
                    "output": [
                        {"type": "input_image", "image_url": url, "detail": "high"}
                    ],
                }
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
