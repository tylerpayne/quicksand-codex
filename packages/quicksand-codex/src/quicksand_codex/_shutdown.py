"""Check that Quicksand's reaper actually stopped this VM's QEMU child."""

import logging

import psutil

LOG = logging.getLogger(__name__)


def identify_guest(reaper_pid: int, command: list[str] | None) -> psutil.Process | None:
    """Match the exact VM command, including its private overlay, in our own tree."""
    if not command:
        return None
    # Keep the Process object across shutdown. psutil checks creation time
    # before signalling, so a reused PID cannot redirect recovery elsewhere.
    try:
        children = psutil.Process(reaper_pid).children()
    except psutil.NoSuchProcess:
        # The launcher finished before normal shutdown began.
        return None
    for child in children:
        try:
            if child.cmdline() == command:
                child.create_time()
                return child
        except psutil.NoSuchProcess:
            # A concurrent child can exit between enumeration and inspection.
            continue
    return None


def verify_exit(guest: psutil.Process | None) -> None:
    """Reconcile a child left behind when the reaper itself timed out."""
    if guest is None or not guest.is_running():
        return
    try:
        guest.wait(timeout=0.5)
    except psutil.TimeoutExpired:
        # quicksand-core 0.18 can kill its reaper after 10 s, before the
        # reaper's own 15 s deadline for terminating a stuck QEMU.
        LOG.warning("Quicksand left its VM running. Stopping the verified child.")
        try:
            guest.kill()
            guest.wait(timeout=3)
        except psutil.NoSuchProcess:
            # The verified child already exited between the wait and signal.
            return
        except psutil.TimeoutExpired as exc:
            raise RuntimeError("Could not verify QEMU shutdown") from exc
