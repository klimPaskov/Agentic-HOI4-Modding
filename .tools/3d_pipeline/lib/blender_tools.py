"""HOI4 Blender Tools, installed by the 3D setup, as a second reader of a unit's finished files.

The kit writes `.mesh` and `.anim` through io_pdx_mesh and reads them back with its own parser. This add-on is written
independently of both, so a file it refuses has a fault the first two share or miss. Its checks need no Blender: they run in a
Python of their own.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Tuple

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "hoi4_blender_tools"
# The add-on's folder goes last on the path: the other add-ons beside it must not hide a module of Python's own.
RUN = "import runpy, sys; sys.path.append(sys.argv.pop(1)); runpy.run_module('hoi4_blender_tools.cli', run_name='__main__')"


def installed(pipeline_root: Path = PIPELINE_ROOT) -> Optional[Path]:
    """The add-on's folder as the last 3D setup recorded it, or None when it is not there."""
    try:
        record = json.loads((pipeline_root / "config/runtime.json").read_text(encoding="utf-8"))
        root = Path(record[PACKAGE]["install_root"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return root if root.name == PACKAGE and (root / "cli.py").is_file() else None


def check(root: Path, file: Path, *extra: str) -> List[str]:
    """What the add-on refuses in one `.mesh` or `.anim`, one sentence each. Its warnings are left out: textures, names and
    rates have rules of their own in check_unit_files.py."""
    done = subprocess.run(
        [sys.executable, "-I", "-B", "-c", RUN, str(root.parent), "check", str(file), *extra],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False,
    )
    try:
        result = json.loads(done.stdout)
        return [f"{item['code']} at {item.get('where', 'file')}: {item['message']}" for item in result["issues"] if item["severity"] == "error"]
    except (ValueError, KeyError, TypeError):
        last = (done.stderr.strip().splitlines() or ["no answer"])[-1]
        return [f"the check itself failed ({last}). Run bootstrap_3d_workflow.py again, it repairs the add-on"]


def second_reading(files: Iterable[Tuple[Path, Optional[Path]]], add: Callable[[str, str, Path, str], None]) -> Optional[str]:
    """Adds UNIT-SECOND-READER for every file the add-on refuses. `files` are the meshes, and the clips with the mesh they
    move. Returns the add-on's folder, or None when it is not installed."""
    root = installed()
    if root is None:
        return None
    refused = set()
    for path, rig in files:
        if rig in refused:  # a clip cannot be judged on a mesh that is broken itself
            continue
        for message in check(root, path, *(("--rig", str(rig)) if rig else ())):
            refused.add(path)
            add("UNIT-SECOND-READER", "error", path, f"HOI4 Blender Tools refuses the file. {message}")
    return root.as_posix()
