"""Swap the mitten hand of a Tripo unit for a procedural fist with real fingers closed round its weapon's haft (`lib/hand_swap.py`). An experiment.

    python hand_swap.py <unit folder> --out <new folder> [--bone Weapon] [--json report.json]

The unit folder holds the exported `.mesh` (its weapon on `--bone`, a child of a hand bone) and its clips. The result is written to `--out`, a folder
that must not exist yet or be empty: every file of the unit is copied there and only the `.mesh` is rewritten. The unit folder itself is never changed
and nothing is deleted.

What it does: `slide` puts the wrist 0.3 of the weapon's length from the butt, every vertex whose strongest bone is the hand bone is deleted (with its
triangles), and a palm, four fingers and a thumb are built, closed round the haft and skinned 100% to the hand bone. The weapon is only translated
(by the slide and a small move that puts the haft's axis through the fist), never turned, so it keeps the direction its clips carry it in. The clips
are not changed.

It prints the numbers before and after: `right_way` (as the benchmark), the hand's enclosure of the haft (TRIPO-GRIP-ENCLOSURE, limit 0.50) and the
mesh checks. Exit 0 when `right_way` and the enclosure pass on the result, 3 when one still fails (the copy is still written, for the close-up
sheet), 2 for a unit it cannot read. A passed number is not a good hand: render `clip_videos.py <out> --hands --weapons --stills-only` and judge the
close-up beside a vanilla unit's hand before anything goes on.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from lib import grip_fix, hand_swap, pdx_deform  # noqa: E402
import tripo_checks  # noqa: E402


def scores(mesh: pdx_deform.SkinnedMesh, grip: grip_fix.Grip) -> dict:
    found, numbers = tripo_checks.grip_runtime_findings(mesh, grip.bone, grip.hand)
    return {"right_way": grip_fix.right_way(mesh, grip), "enclosure": numbers.get("enclosure_share"),
            "enclosure_pass": bool(numbers.get("enclosure_share") is not None and not found), "unmeasured": numbers.get("unmeasured")}


def texture_report(folder: Path, mesh_name: str, uv: np.ndarray, ring_uv: np.ndarray) -> dict:
    """Where the new UVs land on the unit's diffuse map: the mean colour there, and how far it is from the forearm ring's colour (needs Pillow)."""

    path = folder / (Path(mesh_name).stem + "_diffuse.dds")
    try:
        from PIL import Image

        image = np.asarray(Image.open(path).convert("RGB"), dtype=float)
    except Exception as problem:  # no Pillow, no map, or a format Pillow cannot read
        return {"checked": False, "reason": f"{type(problem).__name__}: {problem}"}
    height, width = image.shape[:2]

    def colours(points: np.ndarray) -> np.ndarray:
        x = np.clip((points[:, 0] * (width - 1)).astype(int), 0, width - 1)
        y = np.clip((points[:, 1] * (height - 1)).astype(int), 0, height - 1)
        return image[y, x]

    new, ring = colours(uv), colours(ring_uv)
    reference = np.median(ring, axis=0)
    off = np.abs(new - reference).max(axis=1) > 30.0
    return {"checked": True, "new_uv_mean_colour": [round(float(v), 1) for v in new.mean(axis=0)], "ring_colour": [round(float(v), 1) for v in reference],
            "new_vertices_more_than_30_levels_off_the_ring_colour": int(off.sum()), "of": int(len(new))}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bone", default=grip_fix.WEAPON_BONE)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    folder, out = args.folder.resolve(), args.out.resolve()
    meshes = sorted(folder.glob("*.mesh"))
    if len(meshes) != 1:
        print(f"hand_swap: {folder} must hold exactly one .mesh (found {len(meshes)})", file=sys.stderr)
        return 2
    if out == folder or folder in out.parents or out in folder.parents:
        print("hand_swap: --out must be a new folder beside the unit, not the unit folder or one that holds it", file=sys.stderr)
        return 2
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        print(f"hand_swap: --out {out} exists and is not an empty folder; name a new one", file=sys.stderr)
        return 2
    mesh = pdx_deform.load_mesh(meshes[0])
    grip = grip_fix.find_grip(mesh, args.bone)
    if grip is None:
        print(f"hand_swap: no weapon on a bone {args.bone!r} under a hand bone in {meshes[0].name}", file=sys.stderr)
        return 2
    try:
        uv = hand_swap.read_uv(meshes[0])
        plan = hand_swap.plan_swap(mesh, grip, uv)
    except ValueError as problem:
        print(f"hand_swap: {problem}", file=sys.stderr)
        return 2
    report = {"unit": meshes[0].name, "hand": grip.hand, "mode": "hand_swap", "before": scores(mesh, grip), "swap": plan.numbers}
    out.mkdir(parents=True, exist_ok=True)
    for path in sorted(folder.iterdir()):
        if path.is_file() and path != meshes[0]:
            shutil.copy2(path, out / path.name)
    report["written"] = hand_swap.write_swapped(meshes[0], out / meshes[0].name, mesh, grip, plan)
    fixed = pdx_deform.load_mesh(out / meshes[0].name)
    fixed_grip = grip_fix.find_grip(fixed, args.bone)
    report["after"] = scores(fixed, fixed_grip)
    report["checks"] = {**hand_swap.check_swapped(mesh, fixed, grip, fixed_grip, plan), "new_hand_as_built": hand_swap.new_body_open_edges(plan)}
    report["texture"] = texture_report(folder, meshes[0].name, plan.geometry.uv, uv[plan.ring])
    ok = bool(report["after"]["right_way"]["pass"] and report["after"]["enclosure_pass"])
    report["pass"] = ok
    text = json.dumps(report, indent=2)
    print(text)
    if args.json:
        args.json.write_text(text + "\n", encoding="utf-8", newline="\n")
    return 0 if ok else 3


if __name__ == "__main__":
    raise SystemExit(main())
