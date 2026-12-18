"""Exercise the native computer tool against a fake and an optional real VM."""

import asyncio
import base64
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from openai.types.responses import ResponseComputerToolCall
from quicksand import ExecuteResult, Sandbox
from quicksand_codex import CodexAgent, CodexSandbox, Desktop
from quicksand_codex._desktop import _keys

ACTIONS = r"""
{"type":"move","x":120,"y":230},
{"type":"click","button":"left","x":240,"y":100,"keys":["CTRL"]},
{"type":"double_click","x":330,"y":325},
{"type":"drag","path":[{"x":10,"y":40},{"x":200,"y":20}]},
{"type":"scroll","x":420,"y":550,"scroll_x":50,"scroll_y":-230},
{"type":"type","text":"--file /home/guest/never-read"},
{"type":"keypress","keys":["CTRL","s"]},
{"type":"wait"},
{"type":"screenshot"}
"""


def _call(actions: str, checks: str = "[]") -> ResponseComputerToolCall:
    """Parse a complete native action batch, including optional checks."""
    return ResponseComputerToolCall.model_validate_json(
        '{"type":"computer_call","id":"cu_test","call_id":"screen","status":"completed",'
        f'"pending_safety_checks":{checks},"actions":[{actions}]}}'
    )


def test_computer_batch() -> None:
    """Translate all nine actions in guest coordinates and return one screenshot."""
    vm = MagicMock(spec=Sandbox)
    vm.execute = AsyncMock(return_value=ExecuteResult("", "", 0))
    desktop = Desktop(vm)
    with patch.object(desktop, "screenshot", return_value=b"screen") as capture:
        result = asyncio.run(desktop.handle(_call(ACTIONS)))
    capture.assert_awaited_once()
    assert result == {
        "type": "computer_call_output",
        "call_id": "screen",
        "output": {
            "type": "computer_screenshot",
            "image_url": "data:image/png;base64,"
            + base64.b64encode(b"screen").decode(),
        },
    }
    calls = vm.execute.await_args_list
    assert len(calls) == 8
    assert calls[0].args[0] == ["xdotool", "mousemove", "120", "230"]
    assert calls[1].args[0][1:3] == ["keydown", "Control_L"]
    assert calls[1].args[0][-2:] == ["keyup", "Control_L"]
    assert "mousedown" in calls[3].args[0] and "mouseup" in calls[3].args[0]
    assert calls[5].kwargs["stdin"] == "--file /home/guest/never-read"
    assert calls[5].args[0][-2:] == ["--file", "-"]
    assert calls[6].args[0] == ["xdotool", "key", "Control_L+s"]
    assert _keys(["ENTER", "ArrowLeft", "F5"]) == ["Return", "Left", "F5"]


@pytest.mark.parametrize(
    "bad",
    [
        '{"type":"move","x":1280,"y":0}',
        '{"type":"click","button":"right","x":0,"y":-1}',
        '{"type":"drag","path":[{"x":0,"y":0}]}',
        '{"type":"scroll","x":0,"y":0,"scroll_x":0,"scroll_y":99999}',
        '{"type":"keypress","keys":["--window"]}',
        '{"type":"type","text":""}',
        ",".join(['{"type":"wait"}'] * 32),
    ],
)
def test_reject_batch_before_acting(bad: str) -> None:
    """A malformed final action prevents even the first valid action."""
    vm = MagicMock(spec=Sandbox)
    with pytest.raises(ValueError):
        asyncio.run(
            Desktop(vm).handle(_call('{"type":"keypress","keys":["Enter"]},' + bad))
        )
    vm.execute.assert_not_called()


def test_pending_safety_check() -> None:
    """Never acknowledge a safety check on behalf of the user."""
    vm = MagicMock(spec=Sandbox)
    with pytest.raises(PermissionError, match="review"):
        asyncio.run(Desktop(vm).handle(_call(ACTIONS, '[{"id":"check"}]')))
    vm.execute.assert_not_called()


def test_real_desktop() -> None:
    """Type via computer use, verify using execute, then check the file after compaction."""
    image = os.environ.get("QUICKSAND_CODEX_TEST_DESKTOP_IMAGE")
    if not image:
        pytest.skip("Set QUICKSAND_CODEX_TEST_DESKTOP_IMAGE for the local desktop test")

    async def run() -> None:
        async with CodexSandbox(image, desktop=True) as sandbox:
            assert sandbox.desktop is not None
            assert sandbox.config.network is False
            first = await sandbox.desktop.screenshot()
            assert first.startswith(b"\x89PNG")
            agent = CodexAgent(sandbox=sandbox, dry_run=True)
            parts: list[str] = []
            result = await agent.send("Use the terminal", on_text=parts.append)
            assert result.text == "".join(parts) == "Hello from the desktop"
            assert (result.tool_calls, result.requests) == (2, 3)
            assert await sandbox.desktop.screenshot() != first
            await agent.compact()
            check = await sandbox.execute(
                'test -z "$OPENAI_API_KEY" && cat /tmp/quicksand-demo'
            )
            assert check.exit_code == 0 and check.stdout.strip() == result.text
            assert (await agent.send("Repeat")).text == result.text
            await sandbox.desktop.handle(_call(ACTIONS))
        with pytest.raises(RuntimeError, match="running"):
            await agent.send("Cannot restart an agent on a stopped VM")

    asyncio.run(run())
