"""Blocking checks for the faults a review of 39 animated units named most often (2026-11-29).

    py -3.13 -B .tools/3d_pipeline/tripo/owner_motion_checks.py <unit folder> [--json out.json]
    py -3.13 -B .tools/3d_pipeline/tripo/owner_motion_checks.py --mod-units <folder of unit folders> [--json out.json]   (adds the per-mod retreat rule)

Six rules, each with the measure in its own `lib/` module and the numbers it was calibrated on in `docs/3d-units.md` (the judged units are not named):

- TRIPO-ATTACK-PATH (`lib/strike_path.py`): the attack's striking end (the end joint or weapon tip with the largest fast stroke) must land and
  stop, and must not wind up past `MAX_WINDUP`. An attack clip is the role `attack`, `support_attack` or `laser_attack`.
- TRIPO-WEAPON-IN-BODY (`lib/weapon_body.py`): more than `MAX_WEAPON_INSIDE` of a held weapon's points sit inside the body in a frame.
- TRIPO-GRIP-REVERSED (`lib/grip_direction.py`): a held weapon's wide head (blade, axe head) is at the hand and the narrow haft points away,
  measured once per unit on the middle frame of the idle clip. Weapons under 0.3 of the height are skipped.
- TRIPO-BODY-PASS (`lib/body_pass.py`): more than `MAX_PASS_SHARE` of the mesh's vertices are newly inside a part of the body that is not their
  neighbour in the skeleton (a trunk through the tusks, a hand through the chest).
- TRIPO-LIMB-WARP (`lib/body_pass.py`): a limb bone's length changes by more than `MAX_LIMB_CHANGE` of its rest length in a clip.
- TRIPO-RETREAT-VARIETY (`lib/retreat_gait.py`, per mod): more than `MAX_BACKWARD_SHARE` of a mod's retreats are backward walks.

Calibration: see the constants' comments and `docs/3d-units.md`. Nothing here loosens an existing check.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT))

from lib import body_pass, grip_direction, pdx_deform, retreat_gait, strike_path, weapon_body

ATTACK_ROLES = ("attack", "support_attack", "laser_attack")
MIN_STOP = 0.10
MAX_WINDUP = 0.08
MAX_WEAPON_INSIDE = 0.49
# Far end's width over near end's width of a held weapon, idle clip, middle frame (`lib/grip_direction.py`). Failed grips (head at the hand)
# read 0.21, 0.23 and 0.34, passed armed units 0.45 and 0.50. The margin is thin: guns and staffs read low too.
MIN_HEAD_RATIO = 0.40
MAX_PASS_SHARE = 0.014
MAX_LIMB_CHANGE = 0.10
MAX_BACKWARD_SHARE = 0.35
MIN_RETREATS = 3
RULES = ("TRIPO-ATTACK-PATH", "TRIPO-WEAPON-IN-BODY", "TRIPO-GRIP-REVERSED", "TRIPO-BODY-PASS", "TRIPO-LIMB-WARP", "TRIPO-RETREAT-VARIETY")


def _finding(rule: str, subject: str, message: str, **numbers) -> dict:
    return {"rule": rule, "subject": subject, "message": message, **numbers}


def role_of(clip: str) -> str:
    for role in ("support_attack", "laser_attack"):
        if clip.endswith("_" + role):
            return role
    return clip.rsplit("_", 1)[-1]


def striking_end(paths: Dict[str, dict]) -> Optional[Tuple[str, dict]]:
    """The end whose fast stroke travels furthest, with its numbers."""

    if not paths:
        return None
    name = max(paths, key=lambda key: paths[key]["fast_travel"])
    return name, paths[name]


def attack_path_findings(clip: str, paths: Dict[str, dict]) -> Tuple[List[dict], Optional[dict]]:
    picked = striking_end(paths)
    if picked is None:
        return [], None
    name, row = picked
    row = dict(row, end=name)
    out = []
    if row["stop"] < MIN_STOP:
        out.append(_finding("TRIPO-ATTACK-PATH", clip, f"the striking end ({name}) is still moving at {1 - row['stop']:.2f} of its peak speed {strike_path.STOP_FRAMES} "
                            f"frames after its fastest stroke: the stroke never lands (the speed must drop by at least {MIN_STOP})", end=name, stop=row["stop"]))
    if row["windup"] > MAX_WINDUP:
        out.append(_finding("TRIPO-ATTACK-PATH", clip, f"the striking end ({name}) winds up {row['windup']:.3f} of the height behind the stroke's start, over the "
                            f"{MAX_WINDUP} limit: a swing that is drawn back and lost, not a strike", end=name, windup=row["windup"]))
    return out, row


def grip_findings(mesh: pdx_deform.SkinnedMesh, anims: Dict[str, pdx_deform.Animation], numbers: dict) -> List[dict]:
    """TRIPO-GRIP-REVERSED once per unit, on the idle clip (no idle clip, no check). Fills `numbers` with each hand's ratio."""

    idle = next((name for name, anim in anims.items() if role_of(name) == "idle"), None)
    if idle is None:
        return []
    found = []
    for hand, row in grip_direction.head_ratios(mesh, anims[idle]).items():
        numbers[hand] = round(row["ratio"], 3)
        if row["ratio"] < MIN_HEAD_RATIO:
            found.append(_finding("TRIPO-GRIP-REVERSED", idle, f"the weapon in {hand} is wider at the hand than away from it (ratio {row['ratio']:.2f}, at least {MIN_HEAD_RATIO}): "
                                  "it is gripped by its head, the wrong way round", hand=hand, ratio=round(row["ratio"], 3)))
    return found


def motion_findings(mesh: pdx_deform.SkinnedMesh, anims: Dict[str, pdx_deform.Animation]) -> Tuple[List[dict], dict]:
    """The four per-unit rules on a unit's clips. Returns (findings, numbers)."""

    findings: List[dict] = []
    numbers: Dict[str, dict] = {"attack": {}, "weapon": {}, "grip": {}, "pass": {}, "warp": {}, "retreat": {}}
    findings += grip_findings(mesh, anims, numbers["grip"])
    for clip, anim in anims.items():
        role = role_of(clip)
        if role in ATTACK_ROLES:
            found, row = attack_path_findings(clip, strike_path.attack_paths(mesh, anim))
            findings += found
            if row:
                numbers["attack"][clip] = row
            for hand, share in weapon_body.worst_inside(mesh, anim).items():
                numbers["weapon"][f"{clip}:{hand}"] = round(share, 4)
                if share > MAX_WEAPON_INSIDE:
                    findings.append(_finding("TRIPO-WEAPON-IN-BODY", clip, f"{share:.2f} of the weapon in {hand} sits inside the body in a frame (at most {MAX_WEAPON_INSIDE})",
                                             hand=hand, share=round(share, 4)))
        crossing = body_pass.pass_through(mesh, anim)
        numbers["pass"][clip] = crossing
        if crossing["share"] > MAX_PASS_SHARE:
            findings.append(_finding("TRIPO-BODY-PASS", clip, f"{crossing['share']:.4f} of the mesh newly passes through another part (around {crossing['bone']}, frame "
                                     f"{crossing['frame']}; at most {MAX_PASS_SHARE})", **crossing))
        change, bone = body_pass.limb_warp(mesh, anim)
        numbers["warp"][clip] = {"change": change, "bone": bone}
        if change > MAX_LIMB_CHANGE:
            findings.append(_finding("TRIPO-LIMB-WARP", clip, f"{bone} changes length by {change:.2f} of its rest length (at most {MAX_LIMB_CHANGE})", bone=bone, change=change))
        if role == "retreat":
            moves = [a for name, a in anims.items() if role_of(name) == "move"]
            numbers["retreat"][clip] = retreat_gait.retreat_kind(mesh, anim, moves[0] if moves else None)
    return findings, numbers


def retreat_variety_findings(kinds: Dict[str, str]) -> List[dict]:
    """TRIPO-RETREAT-VARIETY on a mod's units: `kinds` maps a unit's name to its retreat kind (`retreat_gait.retreat_kind`)."""

    if len(kinds) < MIN_RETREATS:
        return []
    backward = sorted(unit for unit, kind in kinds.items() if kind == "backward")
    share = len(backward) / len(kinds)
    if share <= MAX_BACKWARD_SHARE:
        return []
    return [_finding("TRIPO-RETREAT-VARIETY", "mod", f"{len(backward)} of {len(kinds)} retreats are backward walks ({share:.2f}, at most {MAX_BACKWARD_SHARE}): "
                     f"give some units a turned run, a stagger or another retreat ({', '.join(backward)})", share=round(share, 3), units=backward)]


def load_unit(folder: Path) -> Tuple[pdx_deform.SkinnedMesh, Dict[str, pdx_deform.Animation]]:
    meshes = sorted(folder.glob("*.mesh"))
    if len(meshes) != 1:
        raise SystemExit(f"motion checks: expected one .mesh in {folder}, found {len(meshes)}")
    mesh = pdx_deform.load_mesh(meshes[0])
    return mesh, {path.stem: pdx_deform.load_anim(path) for path in sorted(folder.glob(f"{meshes[0].stem}_*.anim"))}


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, nargs="?")
    parser.add_argument("--mod-units", type=Path, help="a folder of unit folders: judge each, then the mod's retreat variety")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)
    folders = sorted({p.parent for p in args.mod_units.rglob("*.mesh")}) if args.mod_units else [args.folder]
    if not args.mod_units and args.folder is None:
        parser.error("give a unit folder or --mod-units")
    findings: List[dict] = []
    report: Dict[str, dict] = {}
    kinds: Dict[str, str] = {}
    for folder in folders:
        if not list(folder.glob("*.mesh")):
            continue
        mesh, anims = load_unit(folder)
        found, numbers = motion_findings(mesh, anims)
        findings += [dict(item, unit=folder.name) for item in found]
        report[folder.name] = numbers
        for row in numbers["retreat"].values():
            kinds[folder.name] = row["kind"]
    if args.mod_units:
        findings += retreat_variety_findings(kinds)
    if args.json:
        args.json.write_text(json.dumps({"findings": findings, "numbers": report}, indent=1) + "\n", encoding="utf-8", newline="\n")
    for item in findings:
        print(f"{item['rule']} [{item.get('unit', '')}:{item['subject']}] {item['message']}")
    print(f"{len(findings)} motion finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
