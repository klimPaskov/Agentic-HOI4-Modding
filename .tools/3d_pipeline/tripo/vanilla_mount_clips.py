"""Put the game's own cavalry horse clips on a kit-rigged mount, with no Blender and no credits.

    py -3.13 -B .tools/3d_pipeline/tripo/vanilla_mount_clips.py --game "<HOI4 folder>" --mount-dir <export folder with mesh/ and anim/> --stem <stem>
        [--species horse|camel] [--roles idle=idle move=walk retreat=charge] [--out <folder>] [--report r.json]

Vanilla cavalry plays the horse's idle and walk in every state, and the rider's own clips carry the fight (see `lib/vanilla_mount_clips.py`).
The defaults are idle (game idle), move (game walk) and retreat (game charge, a canter, so retreat differs from move as UNIT-ANIM-SAME needs). Attack, defend and death stay the kit's own
(the game's horse has none, and its attack and defend are the idle). Each written `<stem>_<role>.anim` replaces the kit's clip of that role in `--out` (default: the anim folder,
the original kept as `<name>.anim.kit`). The mount's skeleton must be the kit's quadruped (`Pelvis`, `Rear_Left_Upper`, ...), made by the
kit's rig. Exit 2 when the skeleton does not pair up.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from lib import pdx_deform as pd  # noqa: E402
from lib import vanilla_mount_clips as vmc  # noqa: E402

DEFAULT_ROLES = {"idle": "idle", "move": "walk", "retreat": "charge"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--game", required=True, type=Path)
    parser.add_argument("--mount-dir", required=True, type=Path)
    parser.add_argument("--stem", required=True)
    parser.add_argument("--species", default="horse", choices=sorted(vmc.GAME_MESH))
    parser.add_argument("--roles", nargs="*", default=[f"{k}={v}" for k, v in DEFAULT_ROLES.items()])
    parser.add_argument("--out", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    units = args.game / "gfx" / "models" / "units"
    source = pd.load_mesh(units / vmc.GAME_MESH[args.species])
    target = pd.load_mesh(args.mount_dir / "mesh" / f"{args.stem}.mesh")
    mapping = vmc.horse_bone_map()
    missing = sorted(kit for game, kit in mapping.items() if kit not in target.bones or game not in source.bones)
    if args.species == "horse" and missing:
        print(f"the skeletons do not pair up, missing: {missing}", file=sys.stderr)
        return 2
    try:
        vmc.check_frames(target, "Head", "Tail_01", "Front_Left_Upper")
    except vmc.MountClipError as error:
        print(error, file=sys.stderr)
        return 2
    out = args.out or args.mount_dir / "anim"
    out.mkdir(parents=True, exist_ok=True)
    report = {}
    for pair in args.roles:
        role, clip = pair.split("=", 1)
        target_file = out / f"{args.stem}_{role}.anim"
        template = args.mount_dir / "anim" / f"{args.stem}_{role}.anim"
        anim = pd.load_anim(units / vmc.GAME_CLIPS[args.species][clip])
        moved = vmc.retarget(source, target, anim, mapping)
        if target_file.exists() and not Path(str(target_file) + ".kit").exists():
            shutil.copyfile(target_file, str(target_file) + ".kit")
        vmc.write_anim(target_file, template, moved)
        report[role] = {"game_clip": vmc.GAME_CLIPS[args.species][clip], "frames": moved.frames, "fps": moved.fps}
        print(f"{role}: {report[role]}")
    if args.report:
        args.report.write_text(json.dumps(report, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
