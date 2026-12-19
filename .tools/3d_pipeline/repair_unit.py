"""Repair an exported unit's mesh for free in Blender: winding, fused body parts and small holes.

Usage (from the repository root):

    py -3.13 -B .tools/3d_pipeline/repair_unit.py gfx/models/units/<unit> --out <job>/repair --repairs winding bridges

It copies the unit folder to `<out>/files`, repairs the `.mesh` there in Blender (see
`blender/repair_mesh.py`), and runs `check_unit_files.py` on the original and the repaired
copy. The skeleton, materials and every untouched vertex's weights are kept, so the unit's
`.anim` files still play. Nothing under `gfx/` changes: review the copy with `review_unit.py`
and copy it back only after an independent reviewer passes it.

Repairs:
- `winding`: make each surface face one way (fixes UNIT-WINDING and UNIT-INSIDE-OUT).
- `bridges`: delete faces that join far-apart body parts and cap both sides (fixes UNIT-BRIDGE
  and the stretch it causes).
- `holes`: close open loops of at most `--max-hole-edges` edges (UNIT-HOLE).
- `normals`: after `winding` and `holes`, give each corner whose stored normal points against its own
  face the welded vertex's normal (UNIT-NORMALS; the winding repair keeps stored normals, so it can
  make them worse). It never touches bones, weights, UVs or animations.
- `ground`: shift each clip's root translation keys so the lowest point meets the ground in every
  frame; a death clip is only lifted where it sinks (UNIT-ANIM-GROUND). Runs without Blender.
- `weights`: blend the existing weights across each weight seam (a bridge inside one continuous
  skin, which `bridges` keeps) and each leg seam (a crotch whose vertices follow one thigh each,
  UNIT-SEAM) over a few edge rings, then keep at most four influences per vertex and normalize.
  No weight is created for a bone a vertex was not already near.
- `stretch`: smooth the weights where the unit's own clips stretch or squash edges (`lib/stretch_smooth.py`),
  at the strength that lowers that most without making any clip worse. Runs without Blender, before
  `ground`. `--locked-bones` keeps a held weapon rigid.

The report `<out>/repair_report.json` lists what each repair changed and the rules before and after.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections import Counter
from pathlib import Path
from dataclasses import asdict
from typing import List, Optional, Sequence

PIPELINE_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PIPELINE_ROOT))

import check_unit_files
from lib import heavy_job, pdx_deform, pdx_ground, pdx_motion, stage_verdict, stretch_smooth
from review_unit import find_blender

BLENDER_SCRIPT = PIPELINE_ROOT / "blender" / "repair_mesh.py"
# A weight seam is blended over this many edge rings on each side, in this many smoothing passes.
SEAM_RINGS = 3
SEAM_PASSES = 4
MESH_REPAIRS = ("winding", "bridges", "holes", "weights", "normals")
REPAIRS = MESH_REPAIRS + ("stretch", "ground")


def ordered(repairs: List[str]) -> List[str]:
    """The repairs in the order they run, whatever order they were named in (`normals` after `winding`)."""

    return sorted(dict.fromkeys(repairs), key=REPAIRS.index)


def rule_counts(folder: Path, stem: Optional[str], unit_type: Optional[dict], model_kind: Optional[str] = None) -> dict:
    """Error counts by rule. A static model (`model_kind`) is checked by its kind's rules, as `check_unit_files.py
    --model-kind` does, so a building's separate pieces are not loose parts of a unit (UNIT-LOOSE-PART)."""

    if model_kind:
        unit_type = check_unit_files.model_kind_type(model_kind)
    findings, _facts = check_unit_files.check_files(folder, unit_type, None, stem)
    if model_kind:
        findings = list(findings) + check_unit_files.model_kind_findings(folder, model_kind, stem)
    return dict(Counter(f.rule for f in findings if f.severity == "error"))


def ground_clips(files: Path, mesh: Path, stem: Optional[str], stems: List[str]) -> dict:
    """Ground every clip of the unit in `files` in place; a death clip is only lifted where it sinks."""

    owner = mesh.stem
    results = {}
    for anim in sorted(files.glob("*.anim")):
        owners = [candidate for candidate in stems if anim.stem.startswith(candidate + "_")]
        if owners and max(owners, key=len) != owner:
            continue
        correction = pdx_ground.ground(mesh, anim, anim, death=anim.stem.endswith("_death"))
        results[anim.name] = {"root": correction.root, "shifted": correction.corrected,
                              "largest_shift": round(correction.largest_shift, 4), "note": correction.reason}
    return results


def leg_seam_pairs(mesh: Path) -> List[List[str]]:
    """The bone pairs of the mesh's hard leg seams (UNIT-SEAM), for the `weights` repair to blend."""

    try:
        report = pdx_motion.seam_edges(pdx_deform.load_mesh(mesh))
    except (OSError, ValueError, IndexError):
        return []
    return [pair.split("-", 1) for pair in report.pairs]


def longest_vanilla_loop() -> int:
    """The longest open loop a vanilla figure has (UNIT-HOLE's limit): the `holes` repair caps every loop longer than it."""

    calibration = json.loads((PIPELINE_ROOT / "config" / "deformation_calibration.json").read_text(encoding="utf-8"))
    return int(calibration["groups"]["organic"]["largest_open_loop"]["value"])


def repair(folder: Path, out: Path, repairs: List[str], stem: Optional[str], max_hole_edges: int, unit_type: Optional[dict],
           locked_bones: Sequence[str] = (), model_kind: Optional[str] = None, count_rules: bool = True) -> dict:
    """Repair the unit in `folder` into `out/files`. `count_rules` False skips the two full rule checks (before and after), which read every
    frame of every clip and took 40 to 95 s on a Tripo unit (2026-12-19) for counts the unit run only records: its own check of the staged files
    at the end of `stage_runtime_files` judges the result. The report then holds empty counts and `"rules_counted": false`."""

    meshes = sorted(folder.glob("*.mesh"))
    mesh = next((m for m in meshes if m.stem == stem), meshes[0] if meshes else None)
    if mesh is None:
        raise SystemExit(f"no .mesh in {folder}")
    files = out / "files"
    if files.exists():
        shutil.rmtree(files)
    shutil.copytree(folder, files, ignore=shutil.ignore_patterns("review", "*.blend*"))
    repairs = ordered(repairs)
    mesh_repairs = [name for name in repairs if name in MESH_REPAIRS]
    blender_report: dict = {}
    if mesh_repairs:
        request = {
            "mesh": str(mesh.resolve()),
            "out": str((files / mesh.name).resolve()),
            "report": str((out / "blender_report.json").resolve()),
            "repairs": mesh_repairs,
            "hops": pdx_deform.BRIDGE_HOPS,
            "max_hole_edges": max_hole_edges,
            "cap_over_edges": longest_vanilla_loop(),
            "seam_rings": SEAM_RINGS,
            "seam_passes": SEAM_PASSES,
            "leg_seam_pairs": leg_seam_pairs(mesh),
        }
        request_path = out / "repair_request.json"
        request_path.write_text(json.dumps(request, indent=1), encoding="utf-8", newline="\n")
        completed = heavy_job.run(
            [str(find_blender()), "-b", "--python", str(BLENDER_SCRIPT), "--", str(request_path.resolve())],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        (out / "blender.log").write_text(completed.stdout[-20000:] + completed.stderr[-20000:], encoding="utf-8")
        if "REPAIR_DONE" not in completed.stdout:
            raise SystemExit(f"Blender did not finish the repair; see {out / 'blender.log'}")
        blender_report = json.loads((out / "blender_report.json").read_text(encoding="utf-8"))
    stretch = {}
    if "stretch" in repairs:
        clips = [anim for anim in sorted(files.glob("*.anim")) if anim.stem.startswith(mesh.stem + "_")]
        stretch = asdict(stretch_smooth.smooth(files / mesh.name, clips, files / mesh.name, locked_bones=locked_bones))
    grounding = ground_clips(files, files / mesh.name, stem, [m.stem for m in meshes]) if "ground" in repairs else {}
    report = {
        "unit": mesh.stem,
        "repairs": repairs,
        "blender": blender_report,
        "stretch": stretch,
        "ground": grounding,
        "rules_counted": count_rules,
        "rules_before": rule_counts(folder, stem, unit_type, model_kind) if count_rules else {},
        "rules_after": rule_counts(files, stem, unit_type, model_kind) if count_rules else {},
    }
    (out / "repair_report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    return report


def loops_left(report: dict, max_hole_edges: int) -> List[int]:
    """The open loops the `holes` repair left because they are longer than `max_hole_edges`, longest first."""

    return sorted((length for entry in report.get("blender", {}).get("objects", {}).values()
                   for length in entry.get("open_loops_after", []) if length > max_hole_edges), reverse=True)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="the folder that holds the unit's .mesh, .anim and .dds files")
    parser.add_argument("--out", type=Path, required=True, help="work folder for the repaired copy and reports (outside gfx/)")
    parser.add_argument("--repairs", nargs="+", choices=REPAIRS, default=["winding", "bridges"])
    parser.add_argument("--stem", help="repair only <stem>.mesh in a folder shared with another unit")
    parser.add_argument("--unit-type", help="a type from config/unit_types.json, for the checks' group and rider rule")
    parser.add_argument("--max-hole-edges", type=int, default=16, help="close open loops of at most this many edges (`holes`); the report lists the loops left")
    parser.add_argument("--model-kind", choices=("building", "landmark", "ship", "vehicle", "plane"),
                        help="a static model's kind: check before and after by that kind's rules (check_unit_files.py --model-kind), not a unit's")
    parser.add_argument("--locked-bones", nargs="*", default=[], help="bones the `stretch` repair never smooths into or out of (a held weapon)")
    heavy_job.add_argument(parser)
    args = parser.parse_args(argv)
    heavy_job.apply(args)
    unit_type = check_unit_files.load_unit_types().get(args.unit_type) if args.unit_type else None
    args.out.mkdir(parents=True, exist_ok=True)
    report = repair(args.folder, args.out, args.repairs, args.stem, args.max_hole_edges, unit_type, args.locked_bones, args.model_kind)
    after = set(report["rules_after"])
    files = (args.out / "files").as_posix()
    out = args.out.as_posix()
    steps, escalate = stage_verdict.next_for_findings(after, files, out, args.stem, args.unit_type, repaired=True, model_kind=args.model_kind)
    kind_arg = f" --model-kind {args.model_kind}" if args.model_kind else ""
    if not after and args.model_kind:
        steps = [f"{stage_verdict.PY} {stage_verdict.PIPELINE}/check_holes.py {stage_verdict.quote(files)}{kind_arg} --out {stage_verdict.quote(out + '/holes')}"]
    elif not after:
        steps = [f"{stage_verdict.PY} {stage_verdict.PIPELINE}/review_unit.py {stage_verdict.quote(files)}{' --stem ' + args.stem if args.stem else ''} --out {stage_verdict.quote(out + '/review')}"]
    left = loops_left(report, args.max_hole_edges) if "holes" in report["repairs"] else []
    if left:
        steps.append(f"Open loops longer than --max-hole-edges {args.max_hole_edges} are left ({', '.join(map(str, left))} edges). "
                     f"If the hole check still shows a hole, repair again with --max-hole-edges {max(left)}.")
    stage_verdict.write(
        stage_verdict.verdict(
            "repair", not after, report["unit"],
            outputs={"files": files, "report": (args.out / "repair_report.json").as_posix(), "rules_before": report["rules_before"], "rules_after": report["rules_after"]},
            findings=[{"rule": rule, "file": report["unit"], "message": f"{count} finding(s) after the repair"} for rule, count in sorted(report["rules_after"].items())],
            escalate=escalate,
            next_steps=steps,
        ),
        args.out / "verdict.json",
    )
    return 0 if not after else 1


if __name__ == "__main__":
    raise SystemExit(main())
