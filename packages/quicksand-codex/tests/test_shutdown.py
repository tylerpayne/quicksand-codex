"""Cover the reaper-timeout recovery path without signalling real processes."""

from unittest.mock import MagicMock, patch

import psutil
import pytest
from quicksand_codex._shutdown import identify_guest, verify_exit


def test_match_only_our_guest() -> None:
    """Ignore a similar QEMU command with another overlay."""
    with patch("quicksand_codex._shutdown.psutil.Process") as process:
        unrelated = MagicMock()
        owned = MagicMock()
        process.return_value.children.return_value = [unrelated, owned]
        unrelated.cmdline.return_value = ["qemu", "other"]
        owned.cmdline.return_value = ["qemu", "ours"]
        assert identify_guest(42, ["qemu", "ours"]) is owned
        process.assert_called_once_with(42)
        assert identify_guest(42, ["qemu", "different"]) is None
        assert identify_guest(42, None) is None
        unrelated.kill.assert_not_called()


def test_normal_exit() -> None:
    """Do not signal an exited or naturally exiting child."""
    guest = MagicMock(spec=psutil.Process)
    guest.is_running.return_value = False
    verify_exit(guest)
    guest.is_running.return_value = True
    guest.wait.return_value = 0
    verify_exit(guest)
    guest.kill.assert_not_called()


def test_stuck_guest() -> None:
    """Verify that fallback termination is bounded and rechecked."""
    guest = MagicMock(spec=psutil.Process)
    guest.wait.side_effect = [psutil.TimeoutExpired(0.5), 0]
    verify_exit(guest)
    guest.kill.assert_called_once()
    assert guest.wait.call_count == 2
    guest.wait.side_effect = psutil.TimeoutExpired(3.0)
    with pytest.raises(RuntimeError, match="verify"):
        verify_exit(guest)
