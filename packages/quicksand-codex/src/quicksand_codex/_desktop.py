"""Apply native Responses computer actions to the guest's X11 session."""

import asyncio
import base64
import re
import struct
from importlib.resources import files
from math import ceil

from openai.types.responses import ResponseComputerToolCall
from openai.types.responses.computer_action import ComputerAction
from openai.types.responses.response_input_param import ComputerCallOutput
from pydantic import TypeAdapter, ValidationError
from quicksand import Sandbox

from ._tools import DISPLAY_ENV, Capture

WIDTH, HEIGHT = 1280, 800
_BUTTONS = {"left": "1", "wheel": "2", "right": "3", "back": "8", "forward": "9"}
_ALIASES = {
    "ctrl": "Control_L",
    "control": "Control_L",
    "alt": "Alt_L",
    "shift": "Shift_L",
    "meta": "Super_L",
    "super": "Super_L",
    "cmd": "Super_L",
    "win": "Super_L",
    "enter": "Return",
    "return": "Return",
    "tab": "Tab",
    "esc": "Escape",
    "escape": "Escape",
    "space": "space",
    "backspace": "BackSpace",
    "delete": "Delete",
    "pageup": "Page_Up",
    "pagedown": "Page_Down",
    "home": "Home",
    "end": "End",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "insert": "Insert",
    "arrowup": "Up",
    "arrowdown": "Down",
    "arrowleft": "Left",
    "arrowright": "Right",
    "-": "minus",
    "+": "plus",
    "=": "equal",
    "/": "slash",
    ".": "period",
    ",": "comma",
    ";": "semicolon",
    "[": "bracketleft",
    "]": "bracketright",
}
_ACTION = TypeAdapter(ComputerAction)


def _keys(names: list[str] | None) -> list[str]:
    """Normalize keyboard names to X keysyms, keeping options out of argv."""
    if not names:
        return []
    if len(names) > 8:
        raise ValueError("Too many simultaneous keys")
    keys: list[str] = []
    for raw in names:
        name = raw.lower()
        if name in _ALIASES:
            keys.append(_ALIASES[name])
        elif re.fullmatch("[a-z0-9]", name):
            keys.append(name)
        elif re.fullmatch("f([1-9]|1[0-2])", name):
            keys.append(name.upper())
        else:
            raise ValueError("Unsupported desktop key")
    return keys


def _move(x: int, y: int) -> list[str]:
    """Translate a pixel in the captured screenshot to a guest pointer position."""
    if not (0 <= x < WIDTH and 0 <= y < HEIGHT):
        raise ValueError(f"Coordinates outside the {WIDTH}x{HEIGHT} guest desktop")
    return ["mousemove", str(x), str(y)]


def _command(action: ComputerAction) -> tuple[list[str], str | None]:
    """Validate an action and build one guest argv. Typed text goes on stdin."""
    if action.type == "screenshot":
        return [], None
    if action.type == "wait":
        return ["sleep", "0.5"], None
    if action.type == "type":
        if not 0 < len(action.text) <= 4096 or "\x00" in action.text:
            raise ValueError("Invalid desktop text length or NUL character")
        return ["type", "--delay", "1", "--file", "-"], action.text
    if action.type == "keypress":
        keys = _keys(action.keys)
        if not keys:
            raise ValueError("Empty key combination")
        return ["key", "+".join(keys)], None

    modifiers = _keys(action.keys)
    sequence = ["keydown", "+".join(modifiers)] if modifiers else []
    if action.type == "drag":
        if not 2 <= len(action.path) <= 128:
            raise ValueError("Expected a drag path of 2 to 128 points")
        first, *rest = action.path
        sequence.extend([*_move(first.x, first.y), "mousedown", "1"])
        for point in rest:
            sequence.extend(["sleep", "0.015", *_move(point.x, point.y)])
        sequence.extend(["mouseup", "1"])
    else:
        sequence.extend(_move(action.x, action.y))
        if action.type == "click":
            sequence.extend(["click", _BUTTONS[action.button]])
        elif action.type == "double_click":
            sequence.extend(["click", "--repeat", "2", "--delay", "80", "1"])
        elif action.type == "scroll":
            for amount, negative, positive in (
                (action.scroll_y, "4", "5"),
                (action.scroll_x, "6", "7"),
            ):
                if abs(amount) > 3000:
                    raise ValueError("Scroll exceeds 3000 pixels")
                if amount:
                    sequence.extend(
                        [
                            "click",
                            "--repeat",
                            str(ceil(abs(amount) / 100)),
                            "--delay",
                            "10",
                            negative if amount < 0 else positive,
                        ]
                    )
    if modifiers:
        sequence.extend(["keyup", "+".join(modifiers)])
    return sequence, None


class Desktop:
    """A private display in the current Linux VM. No host input or display access."""

    _vm: Sandbox

    def __init__(self, vm: Sandbox) -> None:
        """Bind the controller to one Quicksand sandbox."""
        self._vm = vm

    async def start(self) -> None:
        """Wait for a working window manager and a focused terminal."""
        script = (
            files("quicksand_codex").joinpath("desktop.sh").read_text(encoding="utf-8")
        )
        result = await self._vm.execute(["/bin/bash", "-c", script], timeout=15)
        if result.exit_code:
            raise RuntimeError(
                "Could not start the guest desktop. Prepare its image with poe image:desktop"
            )

    async def screenshot(self) -> bytes:
        """Capture a PNG from the guest without writing a host file."""
        capture = Capture(6 * 1024**2)
        result = await self._vm.execute(
            "set -o pipefail && scrot -z - | base64 -w0",
            shell="/bin/bash",
            env=DISPLAY_ENV,
            timeout=10,
            on_stdout=capture,
            on_stderr=Capture(),
            capture_output=False,
        )
        if result.exit_code or capture.truncated:
            raise RuntimeError("Guest screenshot failed or exceeded the size limit")
        png = base64.b64decode(capture.value, validate=True)
        if not png.startswith(b"\x89PNG\r\n\x1a\n") or png[16:24] != struct.pack(
            ">II", WIDTH, HEIGHT
        ):
            raise RuntimeError("Unexpected guest screenshot format or resolution")
        return png

    async def handle(self, call: ResponseComputerToolCall) -> ComputerCallOutput:
        """Validate the entire batch before dispatch and return the updated screen."""
        if call.pending_safety_checks:
            raise PermissionError(
                "Computer use requires review of pending safety checks"
            )
        if (
            call.status != "completed"
            or call.actions is None
            or call.action is not None
        ):
            raise ValueError("Expected a completed, batched computer call")
        if not call.call_id:
            raise ValueError("Missing computer call ID")
        return {
            "type": "computer_call_output",
            "call_id": call.call_id,
            "output": {
                "type": "computer_screenshot",
                "image_url": await self.apply_actions(call.actions),
            },
        }

    async def apply_actions(self, actions: list[ComputerAction]) -> str:
        """Validate and apply one batch, returning a PNG data URL of the guest."""
        if not 1 <= len(actions) <= 32:
            raise ValueError("Expected 1 to 32 desktop actions per batch")
        try:
            commands = [
                _command(_ACTION.validate_python(item.to_dict(), strict=True))
                for item in actions
            ]
        except ValidationError as exc:
            raise ValueError("Invalid computer action") from exc
        for argv, stdin in commands:
            if not argv:
                continue
            command = ["xdotool", *argv]
            if stdin is not None and not (stdin.isascii() and stdin.isprintable()):
                # xdotool drops line breaks and may lose unmapped Unicode keys.
                paste = (
                    files("quicksand_codex")
                    .joinpath("_paste.py")
                    .read_text(encoding="utf-8")
                )
                command = ["python", "-I", "-c", paste]
            result = await self._vm.execute(
                command,
                stdin=stdin,
                timeout=10,
                env=DISPLAY_ENV,
                on_stdout=Capture(),
                on_stderr=Capture(),
                capture_output=False,
            )
            if result.exit_code:
                raise RuntimeError(f"Guest desktop action failed ({argv[0]})")
        await asyncio.sleep(0.12)
        data = base64.b64encode(await self.screenshot()).decode("ascii")
        return f"data:image/png;base64,{data}"
