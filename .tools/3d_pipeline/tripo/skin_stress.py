"""The skin stress gate: play the body plan's range of motion, and any other units' clips, on a unit's exported skin (lib/skin_stress.py).

    py -3.13 -B .tools/3d_pipeline/tripo/skin_stress.py <unit .mesh> [--with <other unit .mesh> ...] [--no-rom] [--json out.json]

The unit's `.mesh` is the exported runtime mesh (its skeleton and weights). `--with` adds another exported unit's clip set: its `.mesh` and
the `<stem>_<clip>.anim` files beside it, carried onto this skin by each bone's world turn from rest. Exit code 0 when the skin holds,
1 when a clip of the stress set fails it (TRIPO-SKIN-STRESS), 2 when the tool cannot run (not a standard humanoid skeleton, a missing
file). Numpy only, no Blender and no heavy slot: about a minute per clip set on a 15,000-vertex unit.

A failure is the skin method's fault, not a clip's: a skin that fails the stress set fails some motion the body plan may play. Fix it in
the body plan's skin method and run the gate again on every earlier unit of that plan, never with a rule for one creature.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from lib import pdx_deform, skin_stress as S


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mesh", type=Path, help="the unit's exported runtime .mesh")
    parser.add_argument("--with", dest="extra", type=Path, nargs="*", default=[], help="other exported units' .mesh files whose clips to add")
    parser.add_argument("--no-rom", action="store_true", help="leave the range of motion out (only the added clip sets)")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    for path in [args.mesh, *args.extra]:
        if not path.is_file():
            print(f"skin stress: refused: {path} does not exist")
            return 2
    try:
        report = S.stress(pdx_deform.load_mesh(args.mesh), args.extra, rom=not args.no_rom)
    except S.StressError as error:
        print(f"skin stress: refused: {error}")
        return 2
    if report.note:
        print(f"skin stress: not applicable: {report.note}")
    for row in report.rows:
        girdle, swell, edges = row.limits()
        verdict = "FAIL " + ", ".join(row.failures()) if row.failures() else "ok"
        print(f"  {row.source}:{row.clip:18s} girdle {row.girdle:.3f}/{girdle}  swell {row.swell:.3f}/{swell}  "
              f"edges {max(row.stretched_share, row.squashed_share):.4f}/{edges if edges is not None else '-'}  {verdict}")
    found = S.findings(report)
    print(f"{len(found)} finding(s)")
    for item in found:
        print(f"{item['rule']} [{item['subject']}] {item['message']}")
    if args.json:
        args.json.write_text(json.dumps({"findings": found, "note": report.note, "rows": [row.__dict__ for row in report.rows]}, indent=1),
                             encoding="utf-8")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
