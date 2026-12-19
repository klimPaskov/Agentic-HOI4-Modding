"""The arm stamp: which drive code and job entry an armed unit's rigged file was made with.

`tripo/arm_unit.py` writes `<rigged>.arm.json` beside `<job folder>/inbox/<slug>__rigged.glb`, and `tripo/unit_run.py` refuses an
armed unit whose stamp is missing, whose rigged file changed after arming, or whose drive code or job entry differ from the ones in the
tree now. A run on a stale arm judges motion that was never made: the levy's runs g12 and g13 on 19 December 2026 drove from an armed
file two kit patches old, and an hour of review judged the old attack and death.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

PIPELINE = Path(__file__).resolve().parents[1]

# The stage scripts that make the armed file. The stamp hashes them and every kit module they import, directly or through another kit
# module (lib/tripo_split, lib/pdx_motion and the rest), found by reading their imports, so a new import is covered without a list to keep.
DRIVE_FILES = (
    "tripo/arm_unit.py",
    "tripo/split_weapon.py",
    "tripo/drive_weapon.py",
    "tripo/grip_weapon.py",
    "tripo/shield_stage.py",
    "lib/tripo_card.py",
)
# Keys of the job's tripo block that the arm step reads. bone and release_roles are read by the unit run, not the arm.
JOB_KEYS = ("weapon", "shield", "roles", "trim", "posture")
RUN_ONLY = ("bone", "release_roles")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _imports(root: Path, name: str) -> Iterable[str]:
    """The kit modules one file imports: lib.X and sibling scripts in tripo/, as paths relative to root."""

    import ast

    try:
        tree = ast.parse((root / name).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return []
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            parts = node.module.split(".")
            if parts[0] == "lib" and len(parts) > 1:
                found.append("lib/" + "/".join(parts[1:]) + ".py")
            elif parts[0] == "lib":
                found += ["lib/" + alias.name + ".py" for alias in node.names]
            else:
                found += ["tripo/" + parts[0] + ".py", "lib/" + parts[0] + ".py"]
        elif isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == "lib" and len(parts) > 1:
                    found.append("lib/" + "/".join(parts[1:]) + ".py")
                else:
                    found += ["tripo/" + parts[0] + ".py", "lib/" + parts[0] + ".py"]
    return [path for path in found if (root / path).is_file()]


def closure(root: Path = PIPELINE, files: Iterable[str] = DRIVE_FILES) -> List[str]:
    """The stage files and every kit module they reach through imports."""

    seen, todo = set(), [name for name in files if (root / name).is_file()]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        todo += [path for path in _imports(root, name) if path not in seen]
    return sorted(seen)


def code_hashes(root: Path = PIPELINE, files: Iterable[str] = DRIVE_FILES) -> Dict[str, str]:
    return {name: _sha((root / name).read_bytes()) for name in closure(root, files)}


def job_view(spec: Dict[str, Any]) -> Dict[str, Any]:
    tripo = spec.get("tripo") or {}
    view: Dict[str, Any] = {}
    for key in JOB_KEYS:
        if key not in tripo:
            continue
        value = tripo[key]
        if isinstance(value, dict):
            value = {k: v for k, v in value.items() if k not in RUN_ONLY}
        view[key] = value
    return view


def stamp(spec: Dict[str, Any], rigged: Path, root: Path = PIPELINE, files: Iterable[str] = DRIVE_FILES) -> Dict[str, Any]:
    code = code_hashes(root, files)
    job = job_view(spec)
    return {
        "drive_hash": _sha(json.dumps(code, sort_keys=True).encode("utf-8")),
        "job_hash": _sha(json.dumps(job, sort_keys=True, ensure_ascii=False).encode("utf-8")),
        "code": code,
        "rigged_sha256": _sha(rigged.read_bytes()),
    }


def stamp_path(rigged: Path) -> Path:
    return rigged.with_name(rigged.name + ".arm.json")


def write(spec: Dict[str, Any], rigged: Path, root: Path = PIPELINE, files: Iterable[str] = DRIVE_FILES) -> Path:
    path = stamp_path(rigged)
    path.write_text(json.dumps(stamp(spec, rigged, root, files), indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def problem(spec: Dict[str, Any], rigged: Path, root: Path = PIPELINE, files: Iterable[str] = DRIVE_FILES) -> Optional[str]:
    """None when the rigged file was armed by the drive code and job entry in the tree now, else what is stale, naming both hashes."""

    path = stamp_path(rigged)
    if not path.is_file():
        return (f"{rigged.name} has no arm stamp ({path.name}): it was armed before stamps existed or by hand. "
                "Arm it again with tripo/arm_unit.py")
    old = json.loads(path.read_text(encoding="utf-8"))
    now = stamp(spec, rigged, root, files)
    if old.get("rigged_sha256") != now["rigged_sha256"]:
        return f"{rigged.name} changed after it was armed (sha256 {old.get('rigged_sha256', '')[:12]} armed, {now['rigged_sha256'][:12]} now). Arm it again"
    if old.get("drive_hash") != now["drive_hash"]:
        changed = sorted(name for name in set(old.get("code", {})) | set(now["code"]) if old.get("code", {}).get(name) != now["code"].get(name))
        return (f"{rigged.name} was armed with drive {old.get('drive_hash', '')[:12]}, the tree's drive is {now['drive_hash'][:12]} "
                f"(changed: {', '.join(changed)}). Arm it again with tripo/arm_unit.py")
    if old.get("job_hash") != now["job_hash"]:
        return (f"{rigged.name} was armed with job entry {old.get('job_hash', '')[:12]}, the job's weapon, shield or roles are now "
                f"{now['job_hash'][:12]}. Arm it again with tripo/arm_unit.py")
    return None
