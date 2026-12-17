"""Move the base game's infantry clips (idle, move, attack, death) onto a Tripo-rigged humanoid GLB, from the user's own game folder.

    py -3.13 -B .tools/3d_pipeline/tripo/retarget_vanilla.py <rigged.glb> --game <Hearts of Iron IV folder> --out <folder> [--clips <config.json>]

The rig must use Mixamo joint names (Hips, Spine, Spine1, Spine2, Neck, Head, the shoulders, arms, forearms, hands, legs, feet and toes); a rig
whose names do not cover them is refused, naming the missing joints. The game's skeleton is read from `gfx/models/units/<mesh>.mesh` and its
clips from `<mesh>_<clip>.anim` under the game folder, read only and never copied (`config/vanilla_infantry_clips.json` names them). Each clip
is moved by `lib/vanilla_retarget.py` (each joint's turn from rest, the hips scaled by the hip heights, the clip's own frame count and rate kept),
the game's attach points (`Right_Hand_node` and the others) are added as bones, and the figure is written to
`<out>/<name>_vanilla_clips.glb` with one animation per state, so the route's static or humanoid export can take it. FOOT-SLIDE and HAND-HOLD
are judged on every clip and written to `<out>/retarget_report.json`. The exit code is 1 when a gating check fails (the files are still
written), 2 when the inputs are refused.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from lib import clip_transfer as CT
from lib import vanilla_retarget as V

DEFAULT_CLIPS = PIPELINE / "config" / "vanilla_infantry_clips.json"
MIXAMO_NEEDED = ("Hips", "Spine", "Spine1", "Spine2", "Neck", "Head", "LeftShoulder", "LeftArm", "LeftForeArm", "LeftHand", "LeftUpLeg", "LeftLeg",
                 "LeftFoot", "LeftToeBase", "RightShoulder", "RightArm", "RightForeArm", "RightHand", "RightUpLeg", "RightLeg", "RightFoot", "RightToeBase")


def run(glb: Path, game: Path, clips_config: Path, out: Path) -> int:
    config = json.loads(clips_config.read_text(encoding="utf-8"))
    target = CT.Rig(glb)
    missing = [n for n in MIXAMO_NEEDED if n not in target.joints]
    if missing:
        print(f"retarget vanilla: refused: the rig lacks joints of the map: {', '.join(missing)}")
        return 2
    skeleton = V.load_vanilla(game, config["mesh"])
    source = V.SourceRig(skeleton)
    added = V.add_attach_bones(target, source)
    moved, report, failed = [], {"glb": glb.name, "attach_bones": added, "clips": {}}, False
    for entry in config["clips"]:
        anim = V.read_clip(game, entry.get("mesh", config["mesh"]), entry["clip"])
        clip = V.retarget_clip(source, target, anim, entry["state"], entry.get("in_place", "mean"))
        checks = V.judge(target, clip)
        gating = set(entry.get("checks", ["FOOT-SLIDE", "HAND-HOLD"]))
        report["clips"][entry["state"]] = {
            "vanilla_clip": f"{entry.get('mesh', config['mesh'])}_{entry['clip']}", "frames": clip.frames, "fps": clip.fps,
            "ground_lift_share": round(clip.ground_shift, 5),
            "checks": [{"name": c.name, "passed": c.passed, "worst_share_of_height": round(c.value, 5), "limit": c.limit,
                        "gates": c.name in gating, "detail": c.detail} for c in checks]}
        for c in checks:
            print(f"  {entry['state']:7s} {c.line()}{'' if c.name in gating else '  (not gating)'}")
            failed = failed or (c.name in gating and not c.passed)
        moved.append(clip)
    out.mkdir(parents=True, exist_ok=True)
    result = out / f"{glb.stem}_vanilla_clips.glb"
    V.clips_into_glb(target, moved, result)
    (out / "retarget_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"retarget vanilla: {len(moved)} clip(s) written to {result} ({len(added)} attach bones added){'; a gating check failed' if failed else ''}")
    return 1 if failed else 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("glb", type=Path, help="the figure's rigged GLB (Tripo rig, Mixamo joint names)")
    parser.add_argument("--game", type=Path, required=True, help="the Hearts of Iron IV folder, read only")
    parser.add_argument("--clips", type=Path, default=DEFAULT_CLIPS)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        return run(args.glb, args.game, args.clips, args.out)
    except (CT.TransferError, V.RetargetError) as error:
        print(f"retarget vanilla: refused: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
