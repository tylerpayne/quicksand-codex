"""Locate a converted Codex image or a local desktop overlay."""

import os
import re
from pathlib import Path


def resolve_image(image: str | Path | None, *, desktop: bool = False) -> Path:
    """Prefer an explicit guest image, the matching environment override, then the repo."""
    variable = "QUICKSAND_CODEX_DESKTOP_IMAGE" if desktop else "QUICKSAND_CODEX_IMAGE"
    selected = image if image is not None else os.environ.get(variable)
    work = Path.cwd() / ".work"
    if selected:
        directory = Path(selected).expanduser()
    elif desktop:
        directory = work / "desktop"
    else:
        reference = work / "reference"
        if not reference.is_file():
            raise FileNotFoundError(
                "Run ./build.sh and ./run.sh or pass a local image directory"
            )
        digest = reference.read_text().strip().rpartition("@sha256:")[2]
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("Expected a SHA-256 image digest in .work/reference")
        directory = work / "home/cache/oci/images/v2" / f"sha256-{digest}"
    recovery = "Run poe image:desktop" if desktop else "Import the image with ./run.sh"
    if not (directory / "manifest.json").is_file():
        raise FileNotFoundError(f"Missing manifest.json in {directory}. {recovery}")
    if (
        not (directory / "image.qcow2").is_file()
        and not (directory / "overlays").is_dir()
    ):
        raise FileNotFoundError(
            f"Missing image.qcow2 or overlays in {directory}. {recovery}"
        )
    return directory.resolve()
