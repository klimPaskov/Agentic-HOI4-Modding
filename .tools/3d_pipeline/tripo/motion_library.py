"""Fetch the kit's humanoid motion library, or add an exported humanoid unit's clip set to a library folder.

    py -3.13 -B .tools/3d_pipeline/tripo/motion_library.py fetch [--root DIR] [--zip FILE]
    py -3.13 -B .tools/3d_pipeline/tripo/motion_library.py add <unit .mesh> --name <set> [--root DIR]

The library is a separate, versioned download (D-192): `assets/motion/humanoid.json` names its version, URL, size and SHA-256. `fetch`
downloads it (or takes `--zip`, a copy already downloaded), checks the SHA-256 and unpacks it into `lib/skin_stress.LIBRARY`
(`assets/motion/humanoid/`, git-ignored). HOI4 Mod Setup offers the same step as a 3D sub-step. A run of the humanoid template needs it.

The library is the humanoid body plan's motion base (D-183) and the skin fit's training set (lib/skin_template.py). Each set is
`<set>.skeleton.json` (bones, parents, inverse bind matrices and height, no vertices, D-191) plus the unit's `<stem>_<clip>.anim` files,
copied as `<set>_<clip>.anim`. List the set's source in the library's SOURCES.md. Exit code 0 on success, 2 when the unit has no clips or
is not a standard humanoid skeleton.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional, Sequence

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

# `fetch` uses the standard library only, so it runs before any package is installed. `add` imports the mesh readers itself.
LIBRARY = PIPELINE / "assets" / "motion" / "humanoid"

NAME = re.compile(r"^[a-z][a-z0-9_]*$")
MANIFEST = LIBRARY.parent / "humanoid.json"
MEMBER = re.compile(r"^[a-z][a-z0-9_]*(\.skeleton\.json|_[A-Za-z0-9_]+\.anim)$|^SOURCES\.md$")
STAMP = ".version.json"


def manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def installed(root: Path = LIBRARY) -> dict:
    """The fetched library's manifest record, or {} when none is fetched."""

    stamp = Path(root) / STAMP
    return json.loads(stamp.read_text(encoding="utf-8")) if stamp.is_file() else {}


def unpack(data: bytes, root: Path, record: dict) -> int:
    """Check `data` against `record`'s SHA-256 and unpack it into `root` (replacing what was there). Returns the number of clips."""

    digest = hashlib.sha256(data).hexdigest()
    if digest != record["sha256"]:
        raise ValueError(f"the download's SHA-256 is {digest}, the manifest says {record['sha256']}: not unpacked")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        bad = [n for n in names if not MEMBER.match(n)]
        if bad:
            raise ValueError(f"unexpected files in the library: {', '.join(bad[:5])}")
        if root.exists():
            shutil.rmtree(root)
        root.mkdir(parents=True)
        for name in names:
            (root / name).write_bytes(archive.read(name))
    (root / STAMP).write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n")
    return sum(n.endswith(".anim") for n in names)


def fetch(root: Path = LIBRARY, zip_path: Path = None) -> int:
    record = manifest()
    if installed(root).get("sha256") == record["sha256"]:
        return -1
    if zip_path is not None:
        data = Path(zip_path).read_bytes()
    else:
        with urllib.request.urlopen(record["url"], timeout=120) as response:  # noqa: S310 - a fixed https URL from the kit's manifest
            data = response.read()
    return unpack(data, root, record)


def add(mesh_path: Path, name: str, root: Path) -> int:
    from lib import pdx_deform, skin_stress as S

    mesh = pdx_deform.load_mesh(mesh_path)
    missing = [b for b in S.HUMANOID_BONES if b not in mesh.bones]
    if missing:
        raise ValueError(f"not a standard humanoid skeleton: it lacks {', '.join(missing)}")
    clips = sorted(mesh_path.parent.glob(mesh_path.stem + "_*.anim"))
    if not clips:
        raise ValueError(f"no {mesh_path.stem}_<clip>.anim files beside {mesh_path.name}")
    root.mkdir(parents=True, exist_ok=True)
    (root / f"{name}{S.SKELETON_SUFFIX}").write_text(json.dumps(S.skeleton_record(mesh), separators=(",", ":")) + "\n", encoding="utf-8",
                                                     newline="\n")
    for clip in clips:
        shutil.copyfile(clip, root / f"{name}_{clip.stem[len(mesh_path.stem) + 1:]}.anim")
    return len(clips)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    get = sub.add_parser("fetch", help="download and check the library")
    get.add_argument("--root", type=Path, default=LIBRARY)
    get.add_argument("--zip", type=Path, help="a copy of the library's zip already downloaded")
    put = sub.add_parser("add", help="add an exported unit's clip set to a library folder")
    put.add_argument("mesh", type=Path)
    put.add_argument("--name", required=True, help="the set's name: lower case letters, digits and underscores")
    put.add_argument("--root", type=Path, default=LIBRARY)
    args = parser.parse_args(argv)
    if args.command == "fetch":
        try:
            count = fetch(args.root, args.zip)
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            print(f"motion library: fetch failed: {error}")
            return 2
        record = manifest()
        print(f"motion library: version {record['version']} already in {args.root}" if count < 0 else
              f"motion library: version {record['version']}, {count} clips in {args.root}")
        return 0
    if not NAME.match(args.name):
        print(f"motion library: refused: {args.name!r} is not a set name (lower case letters, digits, underscores)")
        return 2
    try:
        count = add(args.mesh, args.name, args.root)
    except (ValueError, FileNotFoundError) as error:
        print(f"motion library: refused: {error}")
        return 2
    print(f"motion library: {args.name}: {count} clips in {args.root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
