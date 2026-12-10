"""Give an exported humanoid unit the template's skin (lib/skin_template.py) and judge it with the skin stress gate.

    py -3.13 -B .tools/3d_pipeline/tripo/skin_template.py <unit .mesh or folder> [--out <.mesh or folder>] [--library DIR]
        [--leave-out SET ...] [--json out.json]

The unit's `.mesh` is the exported runtime mesh (a folder holding exactly one `.mesh` names it, and an `--out` folder takes the same file
name). `tripo/unit_run.py` reads the pilot's runtime files and writes the run's `unit_files`, so running the step again starts from the
export's own skin, never from a fitted one. Its standard-bone weights are fitted to the range of motion plus the motion library, the
result is written to `--out` (default: the `.mesh` itself), and the gate plays the range of motion, every library set and the unit's own
clips (`<stem>_<clip>.anim` beside the input) on the new skin. A bulky build whose skin fails only some library sets leaves those sets
out (D-210): `left_out` in the JSON lists each failing clip (set, clip, numbers), the rest of the gate must pass, and `tripo/unit_run.py`
hands the list to the motion base. Exit code 0 when the new skin holds, 1 when the gate fails it
(TRIPO-SKIN-STRESS: the template's method is at fault, so report it, never patch one unit), 2 when the tool cannot run. About 5 to 12
minutes on a 15,000-vertex unit, numpy only, no Blender: take a heavy slot only when the machine is short of memory.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from lib import pdx_deform, skin_stress as S, skin_template as T, stretch_smooth


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mesh", type=Path, help="the unit's exported runtime .mesh")
    parser.add_argument("--out", type=Path, help="where to write the new .mesh (default: over the input)")
    parser.add_argument("--library", type=Path, default=S.LIBRARY, help="the motion library folder")
    parser.add_argument("--leave-out", nargs="*", default=[], help="library sets to leave out of the fit and the gate (a held-out test)")
    parser.add_argument("--iterations", type=int, default=T.ITERATIONS)
    parser.add_argument("--rounds", type=int, default=T.HARD_ROUNDS, help="hard rounds after the first fit (0: one fit only)")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    if args.mesh.is_dir():
        found = sorted(args.mesh.glob("*.mesh"))
        if len(found) != 1:
            print(f"skin template: refused: {args.mesh} holds {len(found)} .mesh files, not one")
            return 2
        args.mesh = found[0]
    if args.out is not None and args.out.is_dir():
        args.out = args.out / args.mesh.name
    if not args.mesh.is_file():
        print(f"skin template: refused: {args.mesh} does not exist")
        return 2
    sets = S.library_sets(args.library, args.leave_out)
    try:
        mesh = pdx_deform.load_mesh(args.mesh)
        own = [args.mesh] if any(args.mesh.parent.glob(args.mesh.stem + "_*.anim")) else []
        result = T.fit_skin_result(mesh, sets, iterations=args.iterations, own=own, rounds=args.rounds,
                                   log=lambda line: print(line, flush=True))
        fitted = result.mesh
    except (T.TemplateError, S.StressError) as error:
        print(f"skin template: refused: {error}")
        return 2
    out = args.out or args.mesh
    stretch_smooth.write_weights(args.mesh, out, fitted.joints, fitted.weights, fitted.bones)
    dropped = sorted({row["set"] for row in result.left_out})
    kept = [p for p in sets if S._set_stem(p) not in dropped]
    report = S.stress(pdx_deform.load_mesh(out), [*kept, *own], rom=True)
    for row in result.left_out:
        print(f"left out {row['set']}:{row['clip']}: girdle {row['girdle']:.3f} swell {row['swell']:.3f}  {', '.join(row['failures'])}")
    findings = S.findings(report)
    for row in report.rows:
        print(f"{row.source}:{row.clip}: girdle {row.girdle:.3f} swell {row.swell:.3f} edges {row.stretched_share:.4f}"
              + (f"  FAIL {', '.join(row.failures())}" if row.failures() else ""))
    if args.json:
        args.json.write_text(json.dumps({"mesh": str(out), "sets": [p.name for p in sets], "own_clips": bool(own),
                                         "start": result.start, "left_out": result.left_out,
                                         "note": result.note, "findings": findings}, indent=1) + "\n", encoding="utf-8", newline="\n")
    if result.note:
        print(f"skin template: {result.note}")
    print(f"skin template: {len(findings)} of {len(report.rows)} stress clips fail" if findings else
          f"skin template: the skin holds on all {len(report.rows)} stress clips"
          + (f", with {len(dropped)} library sets left out ({', '.join(dropped)})" if dropped else ""))
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
