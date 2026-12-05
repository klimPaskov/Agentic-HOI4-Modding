"""The 3D benchmark: run the kit's checks on a fixed set of finished units and compare the result with a recorded baseline.

Why. The route changed one lane at a time, and nothing measured whether a change made the whole set better or worse. A benchmark is a small,
representative set of units (an armed humanoid, a creature, a mount, a ship, a building), the same checks on every run, and a baseline file. A
change to the kit is then judged by the cases it fixes and the cases it breaks, not by the unit that prompted it.

A manifest lists the cases (`config/benchmark_3d.example.json` shows the shape). Each case names its exported unit folder, its kind and, when
known, the human verdict (`expect`: pass or fail) the numbers should agree with. The units stay where the user keeps them: the kit ships no
model, and a manifest with private units stays private.

Per case:

- **Files**: `check_unit_files.check_files` (the vanilla-calibrated file rules), errors counted by rule.
- **Motion** (rigged kinds): `owner_motion_checks.motion_findings` (attack path, weapon in body, body pass, limb warp).
- **Attack read** (kinds with an attack): the striking end's stroke numbers (`lib/strike_path`), the weapon's head for an armed unit
  (`lib/tripo_weapon_strike.weapon_head`), judged by `ATTACK_READ` below. These limits are a starting bar, not a calibration: a case whose
  verdict disagrees with its `expect` is listed so the bar can be tuned on real verdicts.

The verdict of a case is pass when it has no file error, no motion finding and (with an attack) an attack that reads. The report gives every
case's verdict, its agreement with `expect`, and with `--baseline` what changed since the baseline.

    py -3.13 -B .tools/3d_pipeline/tripo/benchmark_3d.py --manifest <manifest.json> --out <folder> [--baseline <earlier results.json>]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
if str(PIPELINE_ROOT) not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT))

import check_unit_files
from lib import pdx_deform, pdx_motion, strike_path, tripo_weapon_strike

KINDS = {
    # kind: (unit type for the file rules, model kind for static rules, has motion, has an attack)
    "armed_humanoid": ("infantry_melee", None, True, True),
    "humanoid": ("infantry_unarmed", None, True, True),
    "creature": ("beast_biped", None, True, True),
    "mount": ("mount", None, True, False),
    "ship": (None, "ship", False, False),
    "vehicle": (None, "vehicle", False, False),
    "artillery": (None, "artillery", False, False),
    "building": (None, "building", False, False),
}
# A blow that reads: the striking end moves toward the front, in one sharp stroke that stops.
ATTACK_READ = {"toward": 0.3, "sharp": 4.0, "stop": 0.10, "speed": 1.0}
ATTACK_CLIPS = ("attack",)


def _stem(folder: Path, stem: Optional[str]) -> str:
    if stem:
        return stem
    meshes = sorted(folder.glob("*.mesh"))
    if len(meshes) != 1:
        raise SystemExit(f"benchmark: {folder} has {len(meshes)} meshes; name the case's stem")
    return meshes[0].stem


def attack_read(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation) -> Dict[str, object]:
    """The striking end's stroke numbers and whether they read as a blow (`ATTACK_READ`). The striking end is the weapon's head for an armed
    unit, else the end whose fast stroke travels furthest."""

    tracks, reference, front, height = strike_path.end_tracks(mesh, anim)
    fps = float(anim.fps or 30.0)
    held = tripo_weapon_strike.weapon_bone(mesh)
    head = tripo_weapon_strike.weapon_head(mesh, held[0]) if held else None
    if head is not None:
        import numpy as np

        matrices = pdx_deform.skinning_matrices(mesh, anim)
        tracks = {f"{held[1]}:head": np.stack([pdx_deform.skin(mesh, matrices[f])[head] for f in range(anim.frames)])}
    rows = {name: strike_path.path_numbers(track, reference, front, height, fps) for name, track in tracks.items()}
    rows = {name: row for name, row in rows.items() if row}
    if not rows:
        return {"reads": False, "end": None, "why": "no end moves"}
    end = max(rows, key=lambda name: rows[name]["fast_travel"])
    row = rows[end]
    # A still or barely moving end has no stroke, and path_numbers leaves out the stroke's numbers: each missing one is a miss.
    misses = [f"{key} {row[key]} under {limit}" if key in row else f"no {key} (no stroke)" for key, limit in ATTACK_READ.items()
              if key not in row or row[key] < limit]
    return {"reads": not misses, "end": end, "why": "; ".join(misses),
            **{key: row.get(key) for key in ("speed", "sharp", "toward", "stop", "windup", "peaks")}}


WEAPON_KINDS = {
    # weapon kind: how its business end is found. "wide": the wider end along the haft (a blade, an axe head, a mallet), see
    # `tripo_weapon_strike.weapon_head`. "far": the end farther from the palm (a gun's muzzle, whose stock is the wider end).
    "one_hand_blade": "wide",
    "two_hand": "wide",
    "pole": "wide",
    "gun": "far",
}


def _business_end(mesh: pdx_deform.SkinnedMesh, bone: str, rule: str, palm) -> Optional[int]:
    import numpy as np

    if rule == "wide":
        return tripo_weapon_strike.weapon_head(mesh, bone)
    index = mesh.bones.index(bone)
    points = np.nonzero(pdx_deform.dominant_bones(mesh) == index)[0]
    if len(points) < 8:
        return None
    return int(points[np.linalg.norm(mesh.positions[points] - palm, axis=1).argmax()])


def weapon_read(mesh: pdx_deform.SkinnedMesh, anims: Dict[str, pdx_deform.Animation], stem: str, bone: str, kind: str) -> Dict[str, object]:
    """The four weapon-handling scores of an armed case, each with a pass:

    - **grip**: the hand's skin closes round the haft at the grip (TRIPO-GRIP-ENCLOSURE on the rest pose).
    - **right_way**: the business end points away from the palm. Along the weapon's long axis the palm sits nearer the other end (the butt or
      the stock) than the business end, so a weapon held by its head or reversed in the hand fails.
    - **toward**: in the attack the business end travels toward the front in one stroke that stops (`ATTACK_READ`).
    - **inside**: the weapon stays out of the body in every frame of every clip (TRIPO-WEAPON-IN-BODY on the runtime files)."""

    import numpy as np
    from tripo import tripo_checks

    out: Dict[str, object] = {"kind": kind}
    if bone not in mesh.bones:
        out["missing"] = f"no bone {bone}"
        return out
    hand = tripo_checks.holding_hand(mesh, bone)
    grip_found, grip_numbers = tripo_checks.grip_runtime_findings(mesh, bone, hand)
    share = grip_numbers.get("enclosure_share")
    out["grip"] = {"pass": bool(share is not None and not grip_found), "enclosure_share": share, "note": grip_numbers.get("unmeasured")}
    palm = pdx_motion.rest_joints(mesh)[mesh.bones.index(hand)]
    end = _business_end(mesh, bone, WEAPON_KINDS[kind], palm)
    if end is None:
        out["right_way"] = {"pass": False, "note": "the weapon has too few vertices to find its ends"}
    else:
        index = mesh.bones.index(bone)
        points = mesh.positions[pdx_deform.dominant_bones(mesh) == index]
        centre = points.mean(axis=0)
        axis = np.linalg.svd(points - centre, full_matrices=False)[2][0]
        along = (points - centre) @ axis
        head = float((mesh.positions[end] - centre) @ axis)
        butt = float(along.min() if head > 0 else along.max())
        grip = float((palm - centre) @ axis)
        out["right_way"] = {"pass": abs(grip - butt) < abs(grip - head), "palm_to_end": round(abs(grip - head), 4), "palm_to_butt": round(abs(grip - butt), 4)}
    attack = anims.get(f"{stem}_attack")
    out["toward"] = attack_read(mesh, attack) if attack is not None else {"reads": False, "why": "no attack clip"}
    out["toward"]["pass"] = bool(out["toward"].get("reads"))
    found, numbers = tripo_checks.weapon_runtime_findings(mesh, anims, bone)
    inside = sorted({item["subject"].replace(stem + "_", "") for item in found if item["rule"].endswith("-IN-BODY")})
    out["inside"] = {"pass": not inside, "clips": inside}
    return out


def run_case(case: Dict[str, object]) -> Dict[str, object]:
    started = time.time()
    folder = Path(str(case["folder"]))
    kind = str(case["kind"])
    if kind not in KINDS:
        raise SystemExit(f"benchmark: unknown kind {kind!r} in case {case.get('name')}: one of {', '.join(KINDS)}")
    type_name, model_kind, motion, attack = KINDS[kind]
    type_name = str(case.get("unit_type") or type_name or "") or None
    stem = _stem(folder, case.get("stem"))
    out: Dict[str, object] = {"name": case["name"], "kind": kind, "stem": stem, "expect": case.get("expect")}
    if not folder.is_dir():
        out.update(verdict="missing", why=f"no folder {folder}")
        return out
    unit_type = None
    if type_name:
        types = check_unit_files.load_unit_types()
        unit_type = types.get(type_name)
    if model_kind:
        unit_type = check_unit_files.model_kind_type(model_kind)
    profile_name = (unit_type or {}).get("profile")
    profile = check_unit_files.load_profile(profile_name) if profile_name else None
    weapon_bones = [str(b) for b in case.get("weapon_bones", [])]
    findings, _facts = check_unit_files.check_files(folder.resolve(), unit_type, profile, stem, weapon_bones=weapon_bones)
    if model_kind:
        findings.extend(check_unit_files.model_kind_findings(folder.resolve(), model_kind, stem, 0, None))
    errors: Dict[str, int] = {}
    for item in findings:
        if item.severity == "error":
            errors[item.rule] = errors.get(item.rule, 0) + 1
    out["file_errors"] = errors
    reasons: List[str] = [f"{rule} x{count}" for rule, count in sorted(errors.items())]
    if motion:
        from tripo import owner_motion_checks

        mesh = pdx_deform.load_mesh(folder / f"{stem}.mesh")
        anims = {path.stem: pdx_deform.load_anim(path) for path in sorted(folder.glob(f"{stem}_*.anim"))}
        motion_found, _numbers = owner_motion_checks.motion_findings(mesh, anims)
        out["motion_findings"] = sorted({f"{item['rule']} {item['subject'].replace(stem + '_', '')}" for item in motion_found})
        reasons += out["motion_findings"]
        if attack:
            reads = {}
            for clip in ATTACK_CLIPS:
                anim = anims.get(f"{stem}_{clip}")
                if anim is not None:
                    reads[clip] = attack_read(mesh, anim)
                    if not reads[clip]["reads"]:
                        reasons.append(f"{clip} does not read ({reads[clip]['why']})")
            out["attack"] = reads
        if case.get("weapon"):
            if case["weapon"] not in WEAPON_KINDS:
                raise SystemExit(f"benchmark: unknown weapon {case['weapon']!r} in case {case['name']}: one of {', '.join(WEAPON_KINDS)}")
            bone = weapon_bones[0] if weapon_bones else "Weapon"
            out["weapon"] = weapon_read(mesh, anims, stem, bone, str(case["weapon"]))
            if out["weapon"].get("missing"):
                reasons.append(f"weapon: {out['weapon']['missing']}")
            for score in ("grip", "right_way", "toward", "inside"):
                if score in out["weapon"] and not out["weapon"][score]["pass"]:
                    reasons.append(f"weapon {score}")
    out["verdict"] = "pass" if not reasons else "fail"
    out["why"] = reasons
    if case.get("expect") in ("pass", "fail"):
        out["agrees"] = out["verdict"] == case["expect"]
    out["seconds"] = round(time.time() - started, 1)
    return out


def compare(results: List[dict], baseline: List[dict]) -> List[str]:
    """One line per case whose verdict or reasons changed since the baseline."""

    before = {row["name"]: row for row in baseline}
    lines = []
    for row in results:
        old = before.get(row["name"])
        if old is None:
            lines.append(f"{row['name']}: new case, {row['verdict']}")
            continue
        if old.get("verdict") != row.get("verdict"):
            lines.append(f"{row['name']}: {old.get('verdict')} -> {row.get('verdict')}")
        gone = sorted(set(old.get("why", [])) - set(row.get("why", [])))
        came = sorted(set(row.get("why", [])) - set(old.get("why", [])))
        if gone:
            lines.append(f"{row['name']}: fixed {', '.join(gone)}")
        if came:
            lines.append(f"{row['name']}: new {', '.join(came)}")
    return lines


def report(results: List[dict], changes: Optional[List[str]]) -> str:
    lines = ["# 3D benchmark", "", "| Case | Kind | Verdict | Expect | Why |", "| --- | --- | --- | --- | --- |"]
    for row in results:
        why = ", ".join(row.get("why", [])) or "none"
        lines.append(f"| {row['name']} | {row['kind']} | {row['verdict']} | {row.get('expect') or ''} | {why} |")
    labelled = [row for row in results if "agrees" in row]
    if labelled:
        agree = sum(1 for row in labelled if row["agrees"])
        lines += ["", f"Agreement with the recorded verdicts: {agree} of {len(labelled)}."]
    if changes is not None:
        lines += ["", "## Since the baseline", ""] + ([f"- {line}" for line in changes] or ["- no change"])
    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, help="an earlier results.json to compare with")
    parser.add_argument("--only", nargs="*", default=[], help="run only these case names")
    args = parser.parse_args(argv)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    cases = [case for case in manifest["cases"] if not args.only or case["name"] in args.only]
    results = []
    for case in cases:
        row = run_case(case)
        results.append(row)
        print(f"{row['name']}: {row['verdict']} {'; '.join(row.get('why', []))}", flush=True)
    changes = None
    if args.baseline:
        changes = compare(results, json.loads(args.baseline.read_text(encoding="utf-8"))["results"])
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_text(json.dumps({"results": results}, indent=2) + "\n", encoding="utf-8", newline="\n")
    (args.out / "results.md").write_text(report(results, changes), encoding="utf-8", newline="\n")
    print(f"wrote {args.out / 'results.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
