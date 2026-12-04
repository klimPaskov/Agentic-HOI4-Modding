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

import check_unit_files  # noqa: E402
from lib import pdx_deform, strike_path, tripo_weapon_strike  # noqa: E402

KINDS = {
    # kind: (unit type for the file rules, model kind for static rules, has motion, has an attack)
    "armed_humanoid": ("infantry_melee", None, True, True),
    "humanoid": ("infantry_unarmed", None, True, True),
    "creature": ("beast_biped", None, True, True),
    "mount": ("mount", None, True, False),
    "ship": (None, "ship", False, False),
    "vehicle": (None, "vehicle", False, False),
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
    misses = [f"{key} {row[key]} under {limit}" for key, limit in ATTACK_READ.items() if row[key] < limit]
    return {"reads": not misses, "end": end, "why": "; ".join(misses), **{key: row[key] for key in ("speed", "sharp", "toward", "stop", "windup", "peaks")}}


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
