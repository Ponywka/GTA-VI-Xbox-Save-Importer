"""GTA VI Xbox Save Importer.

Dry-run by default; existing containers are never replaced. Windows and
Python 3.12+ are required. No third-party Python packages are needed.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

TITLE_ID = "2035456122"
TITLE_HEX = "7952987A"
SUFFIX = ",savedgame"


@dataclass(frozen=True)
class Atom:
    name: str
    source: Path
    digest: str


@dataclass(frozen=True)
class Container:
    name: str
    display: str
    target: Path
    atoms: tuple[Atom, ...]


def folder_name(name: str) -> str:
    """Encode the container name and append its 64-bit FNV-1a hash."""
    digest = 0xCBF29CE484222325
    readable = []
    for byte in name.encode("utf-8"):
        digest = ((digest ^ byte) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
        if 65 <= byte <= 90 or 97 <= byte <= 122 or 48 <= byte <= 57 or byte in (45, 95):
            readable.append(chr(byte))
        else:
            readable.append(f"%{byte:02X}")
    return f"{''.join(readable)[:100]}~{digest:016x}"


def manifest_bytes(name: str, display: str, atoms: tuple[Atom, ...]) -> bytes:
    """Write length-prefixed UTF-8 fields: container, display, atom names."""
    output = bytearray()
    for field in (name, display, *(atom.name for atom in atoms)):
        value = field.encode("utf-8")
        output.extend(struct.pack("<I", len(value)))
        output.extend(value)
    return bytes(output)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def assert_plain_tree(root: Path) -> None:
    """Reject symlinks/junctions before backing up the current save tree."""
    for directory, dirs, files in os.walk(root, followlinks=False):
        for path in (Path(directory), *(Path(directory) / entry for entry in dirs + files)):
            metadata = path.lstat()
            if path.is_symlink() or (
                os.name == "nt" and metadata.st_file_attributes & 0x400
            ):
                raise ValueError(f"Link or junction in saves: {path}")


def console_running() -> bool:
    if os.name != "nt":
        raise RuntimeError("Live import is supported only on Windows")
    result = subprocess.run(
        ["tasklist", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, check=True,
    )
    return any(
        row and row[0].lower() in {"vodka.exe", "vodka-launcher.exe"}
        for row in csv.reader(io.StringIO(result.stdout))
    )


def plan_import(export: Path, provider: Path, *, apply: bool, cross_profile: bool) -> list[Container]:
    index = json.loads((export / "export_manifest.json").read_text(encoding="utf-8"))
    if str(index.get("title_id")) != TITLE_ID:
        raise ValueError(f"Expected GTA VI title ID {TITLE_ID}")
    if (
        provider.name.lower() != str(index["scid"]).lower()
        or provider.parent.parent.name.lower() != "saves"
        or provider.parent.parent.parent.name.lower() != TITLE_HEX.lower()
    ):
        raise ValueError("Wrong SCID or destination layout")

    xuid = f"{int(index['xuid']):016X}"
    if provider.parent.name.lower() != xuid.lower():
        print(f"WARNING: export XUID {xuid} differs from target {provider.parent.name}")
        if apply and not cross_profile:
            raise ValueError("Cross-profile import requires --allow-cross-profile")

    pending: list[Container] = []
    for blob in index["blobs"]:
        filename = str(blob["file_name"])
        if not filename.endswith(SUFFIX):
            raise ValueError(f"Unexpected container: {filename}")
        name = filename[: -len(SUFFIX)]
        if re.fullmatch(r"[A-Za-z0-9_.-]+", name) is None:
            raise ValueError(f"Invalid container: {name!r}")
        target = provider / folder_name(name)
        if target.exists() or target.is_symlink():
            print(f"SKIP existing: {name}")
            continue

        atom_records = sorted(blob["atoms"], key=lambda atom: atom["atom_name"])
        if not atom_records or len({a["atom_name"] for a in atom_records}) != len(atom_records):
            raise ValueError(f"Invalid atoms: {name}")
        atoms = []
        for record in atom_records:
            source = (export / str(record["raw_relative_path"])).resolve(strict=True)
            if not source.is_relative_to(export) or not source.is_file():
                raise ValueError(f"Atom outside export or not a file: {source}")
            digest = sha256(source)
            if source.stat().st_size != int(record["size_bytes"]) or digest != str(record["sha256"]).lower():
                raise ValueError(f"Atom size or hash mismatch: {source}")
            atoms.append(Atom(str(record["atom_name"]), source, digest))
        container = Container(name, str(blob.get("display_name") or name), target, tuple(atoms))
        pending.append(container)
        print(f"ADD {name}: {len(atoms)} atoms -> {target / 'v1'}")
    return pending


def apply_import(provider: Path, pending: list[Container]) -> Path:
    if console_running():
        raise RuntimeError("Close Mystical Console and its launcher first")
    saves = provider.parent.parent
    assert_plain_tree(saves)
    backup = saves.parent / f"saves-backup-xbox-import-{datetime.now():%Y%m%d-%H%M%S}"
    if backup.exists():
        raise FileExistsError(f"Backup exists: {backup}")
    shutil.copytree(saves, backup, symlinks=True)
    print(f"Backup: {backup}")

    for container in pending:
        if container.target.exists() or container.target.is_symlink():
            raise FileExistsError(f"Container appeared: {container.target}")
        staging = container.target.with_name(container.target.name + ".xbox-import-new")
        if staging.exists() or staging.is_symlink():
            raise FileExistsError(f"Staging already exists: {staging}")
        version = staging / "v1"
        version.mkdir(parents=True)
        # A failed copy leaves staging for inspection, not an incomplete live container.
        for number, atom in enumerate(container.atoms):
            output = version / str(number)
            shutil.copyfile(atom.source, output)
            if sha256(output) != atom.digest:
                raise ValueError(f"Copy verification failed: {output}")
        (version / "blobs").write_bytes(struct.pack("<I", len(container.atoms)))
        (version / "manifest").write_bytes(
            manifest_bytes(container.name, container.display, container.atoms)
        )
        if container.target.exists() or container.target.is_symlink():
            raise FileExistsError(f"Container appeared: {container.target}")
        staging.rename(container.target)
        print(f"Imported: {container.name}")
    return backup


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path, help="directory with export_manifest.json")
    parser.add_argument("destination", type=Path, help="Mystical Console save provider directory (<SCID>)")
    parser.add_argument("--apply", action="store_true", help="back up saves and import")
    parser.add_argument(
        "--allow-cross-profile", action="store_true",
        help="permit an export XUID different from the destination XUID",
    )
    args = parser.parse_args()
    export = args.export.resolve(strict=True)
    provider = args.destination.resolve(strict=True)
    if not export.is_dir() or not provider.is_dir():
        raise ValueError("Export and destination must be directories")
    pending = plan_import(
        export, provider, apply=args.apply, cross_profile=args.allow_cross_profile
    )
    if not pending:
        print("Nothing to import.")
    elif args.apply:
        print(f"Done. Original saves: {apply_import(provider, pending)}")
    else:
        print("Dry run only. Close Mystical Console; use --apply (and --allow-cross-profile if needed).")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(1)
