"""Locate a converted Codex image without performing a registry pull."""

import os
import re
from pathlib import Path


def resolve_image(image: str | Path | None) -> Path:
    """Use an explicit local image, an environment override, or the repo cache."""
    selected = image if image is not None else os.environ.get("QUICKSAND_CODEX_IMAGE")
    if selected:
        directory = Path(selected).expanduser()
    else:
        work = Path.cwd() / ".work"
        reference = work / "reference"
        if not reference.is_file():
            raise FileNotFoundError(
                "Run ./build.zsh and ./run.zsh or pass a local image directory"
            )
        digest = reference.read_text().strip().rpartition("@sha256:")[2]
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("Expected a SHA-256 image digest in .work/reference")
        directory = work / "home/cache/oci/images/v2" / f"sha256-{digest}"
    for name in ("manifest.json", "image.qcow2"):
        if not (directory / name).is_file():
            raise FileNotFoundError(
                f"Missing {name} in {directory}. Import the image with ./run.zsh"
            )
    return directory.resolve()
