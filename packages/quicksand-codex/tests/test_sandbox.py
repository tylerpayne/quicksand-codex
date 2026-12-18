"""Public sandbox behavior and failure cleanup tests."""

import asyncio
import os
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from quicksand import PullPolicy
from quicksand_codex import CodexSandbox
from quicksand_codex._image import resolve_image


@pytest.fixture
def image(tmp_path: Path) -> Path:
    """Make a minimal stand-in for a converted disk directory."""
    for name in ("image.qcow2", "manifest.json"):
        (tmp_path / name).touch()
    return tmp_path


def test_vm_config(image: Path) -> None:
    """Select the exact local image with networking disabled."""
    vm = CodexSandbox(image, memory="768M", cpus=2)
    assert vm.config.image == str(image.resolve())
    assert vm.config.network is False
    assert vm.config.memory == "768M"
    assert vm.config.cpus == 2
    assert vm.config.pull == PullPolicy.Never


def test_cached_image(image: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve the original launcher's digest even though the registry has stopped."""
    monkeypatch.delenv("QUICKSAND_CODEX_IMAGE", raising=False)
    monkeypatch.chdir(image)
    work = image / ".work"
    digest = "f" * 64
    cached = work / "home/cache/oci/images/v2" / f"sha256-{digest}"
    cached.parent.mkdir(parents=True)
    cached.symlink_to(image, target_is_directory=True)
    (work / "reference").write_text(f"127.0.0.1:1/codex-bench@sha256:{digest}\n")
    assert resolve_image(None) == image.resolve()
    (work / "reference").write_text("../unexpected")
    with pytest.raises(ValueError, match="digest"):
        resolve_image(None)
    monkeypatch.setenv("QUICKSAND_CODEX_IMAGE", str(image))
    assert resolve_image(None) == image.resolve()


def test_missing_disk(tmp_path: Path) -> None:
    """Fail without pulling a replacement image."""
    with pytest.raises(FileNotFoundError, match="manifest.json"):
        CodexSandbox(tmp_path)


def test_requires_key_and_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject missing inputs before touching any VM."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        asyncio.run(CodexSandbox.launch("hello"))
    with pytest.raises(ValueError, match="nonempty"):
        asyncio.run(CodexSandbox.launch("  ", dry_run=True))


@pytest.mark.parametrize("stage", ["start", "execute"])
def test_cleanup_on_error(
    stage: str, image: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Always stop after a failed start or an agent error."""
    stop = AsyncMock()
    monkeypatch.setattr(CodexSandbox, "start", AsyncMock())
    monkeypatch.setattr(CodexSandbox, stage, AsyncMock(side_effect=RuntimeError(stage)))
    monkeypatch.setattr(CodexSandbox, "stop", stop)
    with pytest.raises(RuntimeError, match=stage):
        asyncio.run(CodexSandbox.launch("hello", image=image, dry_run=True))
    stop.assert_awaited_once()


def test_real_guest() -> None:
    """Exercise the actual guest and the two-turn agent without network access."""
    image = os.environ.get("QUICKSAND_CODEX_TEST_IMAGE")
    if not image:
        pytest.skip("Set QUICKSAND_CODEX_TEST_IMAGE to run a local VM")
    run = asyncio.run(
        CodexSandbox.launch('Explain "this"\n🚀', image=image, dry_run=True)
    )
    assert run.requests == 2 and run.tool_calls == 1
    assert '"os":"linux"' in run.text
    assert run.vm_ready_ms > 0 and run.first_request_ms > run.vm_ready_ms
    assert run.request_sent_ms is None
