"""Draw the strike sheet of a unit's attack clips (`lib/strike_sheet.py`): key frames picked by the weapon's speed, the weapon's path coloured by
speed, and a speed graph. No Blender, about ten seconds a clip.

    py -3.13 -B .tools/3d_pipeline/tripo/strike_sheet.py <unit folder> --out <job folder>/evidence/strike [--stem <stem>] [--clips attack support_attack]

Give the sheets to the fresh reviewer beside the Blender still sheets: they show whether the blow reads (one fast stroke toward the front that
stops, the weapon's head leading), which half-second stills can miss. The sheet shows pose and motion only, not materials.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
if str(PIPELINE_ROOT) not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT))

from lib import strike_sheet  # noqa: E402

DEFAULT_CLIPS = ("attack", "support_attack")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder", type=Path, help="the folder with the unit's .mesh and .anim files")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--stem", help="the unit's mesh stem, when the folder holds more than one")
    parser.add_argument("--clips", nargs="*", default=list(DEFAULT_CLIPS), help="role names of the clips to draw (default: attack, support_attack)")
    args = parser.parse_args(argv)
    meshes = [args.folder / f"{args.stem}.mesh"] if args.stem else sorted(args.folder.glob("*.mesh"))
    if len(meshes) != 1 or not meshes[0].is_file():
        raise SystemExit(f"strike_sheet: name the unit with --stem; {args.folder} has {len(meshes)} meshes")
    mesh = meshes[0]
    drawn = {}
    for clip in args.clips:
        anim = args.folder / f"{mesh.stem}_{clip}.anim"
        if not anim.is_file():
            continue
        drawn[clip] = strike_sheet.render_sheet(mesh, anim, args.out / f"{mesh.stem}_{clip}_strike.png", title=f"{mesh.stem} {clip}")
        print(f"{clip}: {drawn[clip]['png']}  end {drawn[clip]['end']}")
    if not drawn:
        raise SystemExit(f"strike_sheet: no clip of {', '.join(args.clips)} in {args.folder}")
    (args.out / "strike_sheets.json").write_text(json.dumps(drawn, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
