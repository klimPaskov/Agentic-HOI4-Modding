"""Blocking checks for the faults a review of 39 animated units named most often (2026-11-29).

    py -3.13 -B .tools/3d_pipeline/tripo/owner_motion_checks.py <unit folder> [--json out.json]
    py -3.13 -B .tools/3d_pipeline/tripo/owner_motion_checks.py --mod-units <folder of unit folders> [--json out.json]   (adds the per-mod retreat rule)

Nine rules, each with the measure in its own `lib/` module and the numbers it was calibrated on in `docs/3d-units.md` (the judged units are not named):

- TRIPO-ATTACK-PATH (`lib/strike_path.py`): the attack's striking end (the end joint or weapon tip with the largest fast stroke) must land and
  stop, and must not wind up past `MAX_WINDUP`. An attack clip is the role `attack`, `support_attack` or `laser_attack`.
- TRIPO-WEAPON-IN-BODY (`lib/weapon_body.py`): more than `MAX_WEAPON_INSIDE` of a held weapon's points sit inside the body in a frame.
- TRIPO-GRIP-REVERSED (`lib/grip_direction.py`): a held weapon's wide head (blade, axe head) is at the hand and the narrow haft points away,
  measured once per unit on the middle frame of the idle clip. Weapons under 0.3 of the height are skipped.
- TRIPO-BODY-PASS (`lib/body_pass.py`): more than `MAX_PASS_SHARE` of the mesh's vertices are newly inside a part of the body that is not their
  neighbour in the skeleton (a trunk through the tusks, a hand through the chest).
- TRIPO-LIMB-WARP (`lib/body_pass.py`): a limb bone's length changes by more than `MAX_LIMB_CHANGE` of its rest length in a clip.
- TRIPO-RETREAT-VARIETY (`lib/retreat_gait.py`, per mod): more than `MAX_BACKWARD_SHARE` of a mod's retreats are backward walks.
- TRIPO-OFFHAND-OFF, TRIPO-ATTACK-NO-WEAPON, TRIPO-WEAPON-BELOW-GROUND (`lib/weapon_contract.py`): the weapon contract (hand, grip, axis, business end,
  length, two-handed, kind) is read from the idle clip and written as `weapon_contract.json` beside the `--json` report. The off hand of a two-handed
  weapon stays on its axis, an attack strikes with the weapon and its business end moves with its kind, and no clip takes the weapon under the ground.
  TRIPO-WEAPON-IN-BODY also runs on every frame of every clip (the contract's hands outside attacks).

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

from lib import body_pass, grip_direction, pdx_deform, retreat_gait, strike_path, weapon_body, weapon_contract

ATTACK_ROLES = ("attack", "support_attack", "laser_attack")
MIN_STOP = 0.10
MAX_WINDUP = 0.08
MAX_WEAPON_INSIDE = 0.49
MAX_WEAPON_INSIDE_OTHER = 0.49  # clips that are not attacks
# Far end's width over near end's width of a held weapon, idle clip, middle frame (`lib/grip_direction.py`). Failed grips (head at the hand)
# read 0.21, 0.23 and 0.34, passed armed units 0.45 and 0.50. The margin is thin: guns and staffs read low too.
MIN_HEAD_RATIO = 0.40
MAX_PASS_SHARE = 0.014
MAX_LIMB_CHANGE = 0.10
MAX_BACKWARD_SHARE = 0.35
MIN_RETREATS = 3
# The weapon contract's rules (`lib/weapon_contract.py`), calibrated in `docs/3d-units.md`. LIMITS_PLACEHOLDER
MAX_OFFHAND_OFF = 0.20  # worst passed two-handed unit 0.138, no failed two-handed unit to set it on
MAX_WEAPON_BELOW_GROUND = 0.003  # every passed unit 0.0, failed units 0.0058, 0.0242 and 0.1255
MIN_SWING_FORWARD = -0.07  # a swung weapon's business end does not travel backward: passed goblin 0.008, failed 0.249 (int3, failed for its grip only), -0.156 and -0.879
MIN_THRUST_FORWARD = 0.05  # no calibration unit: judged only when the job names the kind
MIN_THRUST_ALONG = 0.7
MIN_AIM_RUN = 0.3  # the muzzle's longest run within `weapon_contract.AIM_ANGLE` of the front, share of the clip: passed guns 0.79 to 1.0
JUDGED_ATTACKS = ("attack", "laser_attack")  # a support attack may be a kick or a punch (Chaos Redux's accepted units use the bare hand)
RULES = ("TRIPO-ATTACK-PATH", "TRIPO-WEAPON-IN-BODY", "TRIPO-GRIP-REVERSED", "TRIPO-BODY-PASS", "TRIPO-LIMB-WARP", "TRIPO-RETREAT-VARIETY",
         "TRIPO-OFFHAND-OFF", "TRIPO-ATTACK-NO-WEAPON", "TRIPO-WEAPON-BELOW-GROUND")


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


def blocking_kind(row: dict) -> bool:
    """Whether the direction rule for this weapon's kind may fail the unit: a kind the job names always, a guessed `swing`, and a guessed `shoot` only for a
    two-handed weapon (the one-handed shapes read as `shoot` include a staff and a knife). A guessed `thrust` is reported only."""

    return row["kind_source"] == "job" or row["kind"] == "swing" or (row["kind"] == "shoot" and row["two_handed"])


def use_findings(clip: str, hand: str, kind: str, picked: Optional[str], use: dict) -> List[dict]:
    """TRIPO-ATTACK-NO-WEAPON for one weapon in one attack clip. `picked` is the striking end `striking_end` named, `use` is `weapon_contract.stroke_use`."""

    if picked is None:
        return []
    if picked != f"{hand}:tip":
        return [_finding("TRIPO-ATTACK-NO-WEAPON", clip, f"the attack strikes with {picked}, not with the {kind} weapon in {hand}: the weapon is not used in the attack", end=picked, hand=hand)]
    if kind == "swing" and use["forward"] < MIN_SWING_FORWARD:
        return [_finding("TRIPO-ATTACK-NO-WEAPON", clip, f"the swung weapon's business end moves {use['forward']:.3f} of the height toward the front in the stroke (at least {MIN_SWING_FORWARD})", hand=hand, **use)]
    if kind == "thrust" and (use["forward"] < MIN_THRUST_FORWARD or use["along"] < MIN_THRUST_ALONG):
        return [_finding("TRIPO-ATTACK-NO-WEAPON", clip, f"the thrust's business end moves {use['forward']:.3f} toward the front and {use['along']:.2f} along the weapon's own direction "
                         f"(at least {MIN_THRUST_FORWARD} and {MIN_THRUST_ALONG})", hand=hand, **use)]
    if kind == "shoot" and use["aim_run"] < MIN_AIM_RUN:
        return [_finding("TRIPO-ATTACK-NO-WEAPON", clip, f"the muzzle points to the front (within {weapon_contract.AIM_ANGLE} degrees) in only {use['aim_run']:.2f} of the clip running "
                         f"(at least {MIN_AIM_RUN})", hand=hand, **use)]
    return []


def contract_findings(mesh: pdx_deform.SkinnedMesh, anims: Dict[str, pdx_deform.Animation], kind_hint: Optional[str], numbers: dict, attack_paths: Dict[str, dict]) -> List[dict]:
    """The weapon contract's rules on every clip: TRIPO-OFFHAND-OFF, TRIPO-WEAPON-BELOW-GROUND and TRIPO-ATTACK-NO-WEAPON. Fills `numbers["contract"]` and
    `numbers["offhand"]`, `["ground"]`, `["use"]` by `clip:hand`."""

    idle = next((name for name, anim in anims.items() if role_of(name) == "idle"), None)
    if idle is None:
        return []
    held = weapon_contract.analyse(mesh, anims[idle], kind_hint)
    numbers["contract"] = {hand: item.row for hand, item in held.items()}
    found: List[dict] = []
    for clip, anim in anims.items():
        role = role_of(clip)
        picked = striking_end(attack_paths.get(clip, {}))
        for hand, item in held.items():
            key = f"{clip}:{hand}"
            until = weapon_contract.release_frame(mesh, anim, item) if role == "death" else None
            if item.row["two_handed"]:
                row = weapon_contract.offhand_offset(mesh, anim, item, until)
                if row:
                    numbers["offhand"][key] = row
                    if row["offset"] > MAX_OFFHAND_OFF:
                        found.append(_finding("TRIPO-OFFHAND-OFF", clip, f"the other hand of the two-handed weapon in {hand} is {row['offset']:.3f} of the height off its axis in frame "
                                              f"{row['frame']} (at most {MAX_OFFHAND_OFF})", hand=hand, **row))
            ground = weapon_contract.below_ground(mesh, anim, item)
            numbers["ground"][key] = ground
            if ground["depth"] > MAX_WEAPON_BELOW_GROUND:
                found.append(_finding("TRIPO-WEAPON-BELOW-GROUND", clip, f"the weapon in {hand} goes {ground['depth']:.3f} of the height under the ground in frame {ground['frame']} "
                                      f"(at most {MAX_WEAPON_BELOW_GROUND})", hand=hand, **ground))
            if picked is not None and role in JUDGED_ATTACKS:
                _tracks, reference, front, _height = strike_path.end_tracks(mesh, anim)
                use = weapon_contract.stroke_use(mesh, anim, item, picked[1]["frames"], front, reference)
                numbers["use"][key] = dict(use, end=picked[0], kind=item.row["kind"])
                hits = use_findings(clip, hand, item.row["kind"], picked[0], use)
                if blocking_kind(item.row):
                    found += hits
                else:
                    numbers["advisory"] += hits
    return found


def motion_findings(mesh: pdx_deform.SkinnedMesh, anims: Dict[str, pdx_deform.Animation], kind_hint: Optional[str] = None) -> Tuple[List[dict], dict]:
    """The four per-unit rules on a unit's clips. Returns (findings, numbers)."""

    findings: List[dict] = []
    numbers: Dict[str, dict] = {"attack": {}, "weapon": {}, "grip": {}, "pass": {}, "warp": {}, "retreat": {}, "offhand": {}, "ground": {}, "use": {}, "contract": {}, "advisory": []}
    findings += grip_findings(mesh, anims, numbers["grip"])
    paths = {clip: strike_path.attack_paths(mesh, anim) for clip, anim in anims.items() if role_of(clip) in ATTACK_ROLES}
    findings += contract_findings(mesh, anims, kind_hint, numbers, paths)
    for clip, anim in anims.items():
        role = role_of(clip)
        if role in ATTACK_ROLES:
            found, row = attack_path_findings(clip, paths[clip])
            findings += found
            if row:
                numbers["attack"][clip] = row
        armed = numbers["contract"]
        for hand, share in weapon_body.worst_inside(mesh, anim, 1).items():
            if role not in ATTACK_ROLES and hand not in armed:
                continue  # a hand's far skin that is no weapon (a claw, a long finger) is judged in attacks only, as before
            numbers["weapon"][f"{clip}:{hand}"] = round(share, 4)
            limit = MAX_WEAPON_INSIDE if role in ATTACK_ROLES else MAX_WEAPON_INSIDE_OTHER
            if share > limit:
                findings.append(_finding("TRIPO-WEAPON-IN-BODY", clip, f"{share:.2f} of the weapon in {hand} sits inside the body in a frame (at most {limit})", hand=hand, share=round(share, 4)))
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
    parser.add_argument("--json", type=Path, help="the report; `weapon_contract.json` (each armed unit's contract) is written beside it")
    parser.add_argument("--weapon-kind", choices=weapon_contract.KINDS, help="the job's `tripo.weapon.kind`; without it the kind is guessed from the shape")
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
        found, numbers = motion_findings(mesh, anims, args.weapon_kind)
        findings += [dict(item, unit=folder.name) for item in found]
        report[folder.name] = numbers
        for row in numbers["retreat"].values():
            kinds[folder.name] = row["kind"]
    if args.mod_units:
        findings += retreat_variety_findings(kinds)
    if args.json:
        contracts = {name: row["contract"] for name, row in report.items() if row.get("contract")}
        args.json.with_name("weapon_contract.json").write_text(json.dumps(contracts, indent=1) + "\n", encoding="utf-8", newline="\n")
        args.json.write_text(json.dumps({"findings": findings, "numbers": report}, indent=1) + "\n", encoding="utf-8", newline="\n")
    for item in findings:
        print(f"{item['rule']} [{item.get('unit', '')}:{item['subject']}] {item['message']}")
    print(f"{len(findings)} motion finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
