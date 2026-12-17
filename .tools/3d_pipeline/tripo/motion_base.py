"""Make a humanoid unit's idle, move, retreat and defend from the motion base (D-183, lib/motion_base.py), distinct from its mod's other types.

    py -3.13 -B .tools/3d_pipeline/tripo/motion_base.py <unit folder> --unit <unit> [--unit-type <type>] [--own <folder>]
        [--record <motion_base.json> | --jobs-config <3d_jobs.json>] [--library DIR] [--json out.json]

The unit folder holds the unit's `.mesh` and its exported clips. The four base clips are written over its `<stem>_<role>.anim`; its own
attack and death stay. `--own` names the folder whose clips are the unit's own export (default: the unit folder): its idle gives the
weapon grip, so a rerun reads the export, never an earlier base. The mod's record is `--record`, else `.hoi4_3d/motion_base.json` in the
job's mod (beside the clip claims of lib/anim_claims.py), and the unit is added to it when all four roles pass.

Exit code 0 when all four clips are made, 1 when no candidate of some role passes (nothing is written, the report names each candidate's
fault), 2 when it cannot run (not a standard humanoid, no library, missing files).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from dataclasses import asdict
from pathlib import Path
from typing import List, Optional, Sequence

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from lib import anim_claims, motion_base as M, pdx_deform, skin_stress as S, tripo_burn


def record_path(args) -> Optional[Path]:
    if args.record:
        return args.record
    if args.jobs_config:
        jobs = json.loads(args.jobs_config.read_text(encoding="utf-8"))
        spec = jobs.get("jobs", {}).get(args.unit, {})
        claims = anim_claims.registry_for(spec, args.jobs_config)
        if claims is not None:
            return Path(claims).parent / M.RECORD.name
    return None


def skin_left_out(path: Optional[Path]) -> List[str]:
    """The library sets the skin template left out for this unit (its JSON's `left_out`), none when there is no report."""

    if path is None or not Path(path).is_file():
        return []
    return sorted({row["set"] for row in json.loads(Path(path).read_text(encoding="utf-8")).get("left_out", [])})


def excluded_sets(named: Sequence[str], skin_report: Optional[Path]) -> List[str]:
    """The library sets not to use: the ones `named` and the skin report's left-out ones, said aloud."""

    exclude = sorted({*named, *skin_left_out(skin_report)})
    if exclude:
        print("motion base: leaving out library sets the skin cannot hold: " + ", ".join(exclude))
    return exclude


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--unit", required=True)
    parser.add_argument("--unit-type", default="")
    parser.add_argument("--reskin-of", default=None)
    parser.add_argument("--own", type=Path)
    parser.add_argument("--record", type=Path)
    parser.add_argument("--jobs-config", type=Path)
    parser.add_argument("--library", type=Path, default=S.LIBRARY)
    parser.add_argument("--exclude-sets", nargs="*", default=[], help="library sets not to use (the bulky skin fallback's left-out sets)")
    parser.add_argument("--skin-report", type=Path, help="the skin template's JSON: its `left_out` sets are excluded (read when this step runs)")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    meshes = sorted(args.folder.glob("*.mesh"))
    if len(meshes) != 1:
        print(f"motion base: refused: {args.folder} holds {len(meshes)} .mesh files, not one")
        return 2
    mesh_path = meshes[0]
    own_folder = args.own or args.folder
    own_meshes = sorted(own_folder.glob("*.mesh"))
    stem = own_meshes[0].stem if len(own_meshes) == 1 else mesh_path.stem
    own = {p.stem[len(stem) + 1:]: pdx_deform.load_anim(p) for p in sorted(own_folder.glob(stem + "_*.anim"))}
    templates = {role: own_folder / f"{stem}_{role}.anim" for role in M.ROLES}
    missing = [str(p) for p in templates.values() if not p.is_file()]
    if missing:
        print("motion base: refused: the unit's own clips are missing: " + ", ".join(missing))
        return 2
    record_file = record_path(args)
    exclude = excluded_sets(args.exclude_sets, args.skin_report)
    try:
        mesh = pdx_deform.load_mesh(mesh_path)
        clips, choices, failed = M.build(mesh, args.unit, args.unit_type, own, M.load_record(record_file), args.library,
                                         args.reskin_of, log=lambda line: print(line, flush=True), exclude=exclude)
    except (M.BaseError, S.StressError) as error:
        print(f"motion base: refused: {error}")
        return 2
    report = {"exclude_sets": exclude, "unit": args.unit, "unit_type": args.unit_type, "record": str(record_file) if record_file else None,
              "choices": [{**asdict(c), "layers": asdict(c.layers)} for c in choices], "failed": failed}
    if not failed:
        for role, anim in clips.items():
            target = args.folder / f"{mesh_path.stem}_{role}.anim"
            if target.resolve() != templates[role].resolve():
                shutil.copy2(templates[role], target)
            tripo_burn.write_anim(target, anim.channels, anim.frames)
        if record_file is not None:
            entry = {"roles": {c.role: c.record() for c in choices}, "unit_type": args.unit_type}
            if args.reskin_of:
                entry["reskin_of"] = args.reskin_of
            M.save_unit(record_file, args.unit, entry)
    if args.json:
        args.json.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    for c in choices:
        print(f"motion base: {c.role} from {c.source} {asdict(c.layers)}" + (f" ({c.kind})" if c.kind else ""))
    if failed:
        print(f"motion base: no candidate passed for {', '.join(failed)}: nothing written")
        return 1
    print(f"motion base: wrote idle, move, retreat and defend for {args.unit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
