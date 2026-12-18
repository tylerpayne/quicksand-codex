"""Prepare an offline desktop overlay on the pinned Ubuntu Codex image."""

import argparse
import asyncio
import hashlib
import logging
import re
import shutil
import subprocess
import tarfile
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote

import httpx
from quicksand import Sandbox
from quicksand_codex import CodexSandbox
from quicksand_core.qemu.image_resolver import load_local_image_manifest
from quicksand_qemu import get_bin_dir

LOG = logging.getLogger(__name__)
PACKAGES = (
    "xvfb xdotool scrot openbox tint2 xterm x11-utils x11-xserver-utils "
    "dbus-x11 mousepad netsurf-gtk"
)
# Only these two HTTPS origins can supply packages, even if the guest lies.
MIRRORS = (
    "https://ports.ubuntu.com/ubuntu-ports/",
    "https://snapshot.ubuntu.com/ubuntu/20260501T120000Z/",
)
DEB = re.compile(
    r"'http://ports\.ubuntu\.com/ubuntu-ports/"
    r"(pool/(?:main|universe)/[\w+.-]+/[\w+.-]+/[\w+.~-]+\.deb)' "
    r"[\w+.:~-]+\.deb ([0-9]+) SHA256:([a-f0-9]{64})"
)
LIMIT = 128 * 1024**2


async def download(client: httpx.AsyncClient, line: str, target: Path) -> None:
    """Check the package URL, byte count and SHA-256 from the pinned apt index."""
    match = DEB.fullmatch(line)
    if not match or ".." in match[1] or int(match[2]) > LIMIT:
        raise RuntimeError("Unexpected package in desktop install plan")
    for mirror in MIRRORS:
        async with client.stream("GET", mirror + match[1]) as response:
            if (
                response.status_code == 404 or response.is_redirect
            ) and mirror == MIRRORS[0]:
                # A superseded version may only be available in the snapshot.
                continue
            response.raise_for_status()
            digest = hashlib.sha256()
            with target.open("wb") as stream:
                async for chunk in response.aiter_bytes():
                    if stream.tell() + len(chunk) > int(match[2]):
                        raise RuntimeError(f"Oversized package {match[1]}")
                    digest.update(chunk)
                    stream.write(chunk)
            if target.stat().st_size != int(match[2]) or digest.hexdigest() != match[3]:
                raise RuntimeError(f"Package mismatch for {match[1]}")
            return


async def archives(plan: str, root: Path) -> Path:
    """Fetch a bounded, verified set of packages without a guest network adapter."""
    lines = [unquote(line) for line in plan.splitlines() if line.startswith("'")]
    if not 0 < len(lines) <= 256:
        raise RuntimeError(f"Unexpected package count {len(lines)}")
    total = 0
    for line in lines:
        match = DEB.fullmatch(line)
        if not match:
            raise RuntimeError("Expected an Ubuntu ARM64 apt plan with SHA-256 hashes")
        total += int(match[2])
    if total > LIMIT:
        raise RuntimeError(f"Desktop archives exceed {LIMIT} bytes")
    LOG.info("Downloading %d packages (%.1f MB)", len(lines), total / 1e6)
    archive = root / "desktop.tar"
    async with httpx.AsyncClient(trust_env=False, timeout=40) as client:
        with tarfile.open(archive, "w") as bundle:
            for start in range(0, len(lines), 6):
                batch = lines[start : start + 6]
                async with asyncio.TaskGroup() as group:
                    for offset, line in enumerate(batch):
                        path = root / f"{start + offset}.deb"
                        group.create_task(download(client, line, path))
                for index in range(start, start + len(batch)):
                    path = root / f"{index}.deb"
                    bundle.add(path, arcname=path.name)
                    path.unlink()
                LOG.info("Verified %d/%d packages", start + len(batch), len(lines))
    return archive


async def chunks(path: Path) -> AsyncIterator[bytes]:
    """Stream the tar through Quicksand's stdin channel."""
    with path.open("rb") as stream:
        while chunk := stream.read(65536):
            yield chunk


async def install(vm: Sandbox, root: Path) -> None:
    """Use the guest's apt database to resolve and install desktop dependencies."""
    apt = "apt-get -o Acquire::ForceHash=sha256 -y --no-install-recommends"
    plan = await vm.execute(f"{apt} --print-uris install {PACKAGES}", timeout=30)
    if plan.exit_code:
        raise RuntimeError("Could not resolve the pinned desktop dependencies")
    archive = await archives(plan.stdout, root)
    LOG.info("Installing desktop packages in the guest")
    result = await vm.execute(
        "set -eu\n"
        "dir=$(mktemp -d)\n"
        'tar --no-same-owner -xf - -C "$dir"\n'
        'chown -R _apt:root "$dir"\n'
        'chmod 500 "$dir"\n'
        'chmod 400 "$dir"/*.deb\n'
        f'DEBIAN_FRONTEND=noninteractive {apt} install "$dir"/*.deb\n'
        'rm -rf "$dir"\n'
        "command -v Xvfb xdotool scrot openbox xterm tint2 mousepad netsurf-gtk\n",
        timeout=180,
        stdin=chunks(archive),
    )
    if result.exit_code:
        raise RuntimeError(
            f"Desktop installation failed ({result.exit_code}): {result.stderr[-500:]}"
        )


def standalone(base: Path, overlay: Path, destination: Path) -> None:
    """Flatten a newly built overlay to avoid hashing the entire base on every boot."""
    if shutil.disk_usage(overlay).free < 18 * 1024**3:
        raise RuntimeError("Need 18 GiB free to produce a standalone desktop disk")
    LOG.info("Converting the desktop overlay into an independent local image")
    destination.mkdir()
    disk = destination / "image.qcow2"
    tool = get_bin_dir() / "qemu-img"
    subprocess.run(
        [
            tool,
            "convert",
            "-f",
            "qcow2",
            "-O",
            "qcow2",
            overlay / "overlays/0.qcow2",
            disk,
        ],
        check=True,
        timeout=300,
    )
    subprocess.run([tool, "check", "-q", "-f", "qcow2", disk], check=True, timeout=60)
    manifest = load_local_image_manifest(base)
    manifest.source = f"quicksand-codex-desktop from {manifest.digest}"
    manifest.name = "quicksand-codex-desktop"
    manifest.digest = None
    manifest.created = datetime.now(UTC).isoformat()
    (destination / "manifest.json").write_text(manifest.model_dump_json(indent=2))


async def prepare(image: Path | None, output: Path, *, flatten: bool) -> None:
    """Build in a fresh overlay and publish only a complete Quicksand save."""
    if output.exists():
        raise FileExistsError(
            f"Choose a new --output directory. {output} already exists"
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp)
        async with CodexSandbox(image, memory="1536M", cpus=2) as vm:
            await install(vm, root)
            LOG.info("Saving the desktop disk overlay")
            await vm.save(str((root / "desktop").resolve()))
        built = root / "desktop"
        if flatten:
            standalone(Path(vm.config.image), built, root / "standalone")
            built = root / "standalone"
        built.rename(output)
    LOG.info("Ready at %s", output)


def main() -> None:
    """Prepare a desktop image in the repository cache."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--standalone",
        action="store_true",
        help="Use extra disk space for faster startup",
    )
    parser.add_argument("--image", type=Path, help="Prepared Codex base disk")
    parser.add_argument("--output", type=Path, default=Path(".work/desktop"))
    parser.add_argument(
        "--loglevel", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO"
    )
    args = parser.parse_args()
    logging.basicConfig(
        level=args.loglevel, format="%(asctime)s %(levelname)s %(message)s"
    )
    for name in ("httpx", "httpcore", "quicksand"):
        logging.getLogger(name).setLevel(logging.WARNING)
    asyncio.run(prepare(args.image, args.output, flatten=args.standalone))


if __name__ == "__main__":
    main()
