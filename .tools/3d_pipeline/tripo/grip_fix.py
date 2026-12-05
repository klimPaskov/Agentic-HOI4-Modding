"""Fix the grip of a Tripo unit's weapon on its exported files (`lib/grip_fix.py`): the palm toward the butt, and the hand closed round the haft.

    python grip_fix.py <unit folder> --out <new folder> [--hand keep|close] [--bone Weapon] [--json report.json]

The unit folder holds the exported `.mesh` (its weapon on `--bone`, a child of a hand bone) and its clips. The fixed unit is written to
`--out`, a folder that must not exist yet or be empty: every file of the unit is copied there and the `.mesh` is rewritten. The unit folder
itself is never changed and nothing is deleted.

- `--hand keep` (default) only slides the weapon along its own axis so the palm sits `GRIP_SHARE` of its length from the butt. It fixes a
  weapon held by its head (TRIPO-GRIP-REVERSED) and leaves the hand as it is, so TRIPO-GRIP-ENCLOSURE still flags an open hand.
- `--hand close` is an experiment that failed its fresh reviews on the ZIN goblin and hobgoblin (2026-12-05): it re-seats the weapon across
  the palm and bends the finger-less mitten round the haft, which carries the weapon sideways (`--turn-share 1`) or leaves a crumpled hand
  (`--turn-share 0`). Do not use it for a unit that goes on.

It prints the numbers before and after: `right_way` (as the benchmark) and the hand's enclosure of the haft (TRIPO-GRIP-ENCLOSURE). Exit 0 when
both pass on the result, 3 when one still fails (the copy is still written, for the close-up sheet), 2 for a unit it cannot read.
A passed number is not a closed fist: render `clip_videos.py <out> --hands --weapons --stills-only` and judge the close-up beside a vanilla
unit's hand before the unit goes on (`docs/3d-units.md`).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from lib import grip_fix, pdx_deform  # noqa: E402
import tripo_checks  # noqa: E402


def scores(mesh: pdx_deform.SkinnedMesh, grip: grip_fix.Grip) -> dict:
    found, numbers = tripo_checks.grip_runtime_findings(mesh, grip.bone, grip.hand)
    return {"right_way": grip_fix.right_way(mesh, grip), "enclosure": numbers.get("enclosure_share"),
            "enclosure_pass": bool(numbers.get("enclosure_share") is not None and not found), "unmeasured": numbers.get("unmeasured")}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--hand", choices=("keep", "close"), default="keep")
    parser.add_argument("--bone", default=grip_fix.WEAPON_BONE)
    parser.add_argument("--turn-share", type=float, default=grip_fix.TURN_SHARE,
                        help="how much of the quarter turn that lays the haft across the palm the weapon takes (default 1); the hand swings at the wrist by the rest, so a lower value keeps the direction the clips carry the weapon in")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    folder, out = args.folder.resolve(), args.out.resolve()
    meshes = sorted(folder.glob("*.mesh"))
    if len(meshes) != 1:
        print(f"grip_fix: {folder} must hold exactly one .mesh (found {len(meshes)})", file=sys.stderr)
        return 2
    if out == folder or folder in out.parents or out in folder.parents:
        print("grip_fix: --out must be a new folder beside the unit, not the unit folder or one that holds it", file=sys.stderr)
        return 2
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        print(f"grip_fix: --out {out} exists and is not an empty folder; name a new one", file=sys.stderr)
        return 2
    mesh = pdx_deform.load_mesh(meshes[0])
    grip = grip_fix.find_grip(mesh, args.bone)
    if grip is None:
        print(f"grip_fix: no weapon on a bone {args.bone!r} under a hand bone in {meshes[0].name}", file=sys.stderr)
        return 2
    report = {"unit": meshes[0].name, "hand": grip.hand, "mode": args.hand, "before": scores(mesh, grip)}
    if args.hand == "keep":
        positions = grip_fix.slide(mesh, grip)
        rotation = grip_fix.np.eye(3)
    else:
        closed = grip_fix.close_hand(mesh, grip, turn_share=args.turn_share)
        positions, rotation = closed.positions, closed.weapon_rotation
        report["close"] = closed.numbers
    normals = grip_fix.normals_after(mesh, positions, grip, rotation)
    out.mkdir(parents=True, exist_ok=True)
    for path in sorted(folder.iterdir()):
        if path.is_file() and path != meshes[0]:
            shutil.copy2(path, out / path.name)
    grip_fix.write_mesh(meshes[0], out / meshes[0].name, positions, normals, grip, rotation)
    fixed = pdx_deform.load_mesh(out / meshes[0].name)
    fixed_grip = grip_fix.find_grip(fixed, args.bone)
    report["after"] = scores(fixed, fixed_grip)
    ok = bool(report["after"]["right_way"]["pass"] and report["after"]["enclosure_pass"])
    report["pass"] = ok
    text = json.dumps(report, indent=2)
    print(text)
    if args.json:
        args.json.write_text(text + "\n", encoding="utf-8", newline="\n")
    return 0 if ok else 3


if __name__ == "__main__":
    raise SystemExit(main())
