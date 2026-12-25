"""Build and review a textured rigid unit from a GLB using Blender and the installed game files.

    py -3.13 -B .tools/3d_pipeline/rigid.py tank body.glb scout --work builds --country ABC

The build reads local assets only. Without --country the named entity is reusable but unattached.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from lib import static_kinds, tripo_presets, unit_complete, unit_roster
from tripo import static_model

ROOT = Path(__file__).resolve().parent
TARGETS = {"tank": "light_armor", "artillery": "artillery_brigade", "motorised": "motorized",
           "plane": "medium_plane_airframe", "ship": "destroyer"}
SIZE_BY_SPRITE = {
    "plane": {"medium_plane": "generic_plane_medium", "heavy_plane": "generic_plane_heavy"},
    "tank": {"medium_armor": "generic_tank_medium", "heavy_armor": "generic_tank_heavy"},
    "ship": {kind: f"generic_{kind}" for kind in ("light_cruiser", "heavy_cruiser", "battleship", "carrier")},
}
SUPPORTED_SPRITES = {
    "tank": {"light_armor", "amphibious_armor", "light_flame_tank", "armored_car", *SIZE_BY_SPRITE["tank"]},
    "ship": {"destroyer", "battle_cruiser", "repair_ship", "support_ship", *SIZE_BY_SPRITE["ship"]},
    "plane": {"light_plane", "jet_plane", "supersonic_jet_plane", "scout_plane", "strat_bomber_intercontinental", *SIZE_BY_SPRITE["plane"]},
    "artillery": {"artillery", "anti_tank", "super_heavy_artillery"},
    "motorised": {"motorized", "motorized_military_police"},
}


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("kind", choices=TARGETS)
    parser.add_argument("body", type=Path, help="textured GLB with embedded textures")
    parser.add_argument("name", help="unique entity stem, e.g. scout_car")
    parser.add_argument("--work", type=Path, required=True, help="create a fresh <work>/<name> outside the mod")
    parser.add_argument("--country", help="three-character country tag. Omit for an unattached entity")
    parser.add_argument("--mod", type=Path, help="also install into this mod, requires --country")
    parser.add_argument("--front", choices=static_kinds.FRONT_TURNS, help="override detected front in Blender coordinates, e.g. --front=-y")
    parser.add_argument("--game", type=Path, help="local Hearts of Iron IV folder")
    parser.add_argument("--size-reference", help="calibrated vanilla mesh name (e.g. USA_tank_light), filename or game-relative .mesh path")
    parser.add_argument("--sub-unit", help="game sub-unit, or airframe equipment for a plane. Defaults to " +
                        ", ".join(f"{k}={v}" for k, v in TARGETS.items()))
    parser.add_argument("--videos", action="store_true", help="render review/motion.mp4 with ffmpeg")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[a-z][a-z0-9_]*", args.name):
        parser.error("use a lowercase name starting with a letter, with digits and underscores only")
    if args.country is not None and not re.fullmatch(r"[A-Z][A-Z0-9]{2}", args.country):
        parser.error("use a country tag such as FRA for --country")
    if (args.mod or args.sub_unit) and not args.country:
        parser.error("supply --country TAG when using --mod or --sub-unit")
    if not args.body.is_file() or args.body.suffix.lower() != ".glb":
        parser.error(f"provide a local textured .glb file. Cannot read {args.body}")
    with args.body.open("rb") as source:
        if source.read(8) != b"glTF\x02\x00\x00\x00":
            parser.error("the source is not a GLB 2.0 file. Export a binary glTF with embedded textures")
    if args.videos and not shutil.which("ffmpeg"):
        parser.error("install ffmpeg on PATH or omit --videos for pictures only")
    return args


def target_sprite(args, game):
    """Resolve the actual game sprite before running Blender, including inherited airframe sprites."""

    target = args.sub_unit or TARGETS[args.kind]
    if args.kind == "plane":
        sprite, _ = unit_complete.game_equipment_sprite(game, target)
    else:
        block, _ = unit_complete.game_subunit(game, target)
        sprite = unit_complete.subunit_sprite(block)
    if sprite not in SUPPORTED_SPRITES[args.kind]:
        raise ValueError(f"{target} uses sprite {sprite}, incompatible with {args.kind}. "
                         f"Use --sub-unit {TARGETS[args.kind]} or another unit with a supported sprite "
                         f"({', '.join(sorted(SUPPORTED_SPRITES[args.kind]))})")
    if args.kind in ("artillery", "motorised"):
        frame = unit_complete.game_entity(game, f"{sprite}_entity")
        if not frame or "attach" not in frame or "infantry" not in frame:
            raise ValueError(f"{target} lacks a game crew frame. Use --sub-unit {TARGETS[args.kind]}")
        unit_complete.alias_frame(frame, args.country, sprite, f"{args.name}_entity")
    return sprite


def make_job(args, sprite=None):
    preset = tripo_presets.get(args.kind)
    job = dict(preset["job"], name=args.name, model_kind=preset["model_kind"], glb=args.body.resolve().as_posix())
    if args.kind == "tank":
        job.update(turret_cut=True, mounted_turret=True, fused_treads=True)
    if args.kind == "artillery":
        job["tow_trails"] = True
    if args.front:
        job["front"] = args.front
    if args.size_reference:
        reference = Path(args.size_reference.replace("\\", "/"))
        if reference.is_absolute():
            game = (args.game or static_model.game_dir()).resolve()
            try:
                reference = reference.resolve().relative_to(game)
            except ValueError as error:
                raise ValueError("use a calibrated vanilla mesh under the game folder for --size-reference") from error
        job["size_reference"] = reference.stem if reference.parent == Path(".") and reference.suffix == ".mesh" else reference.as_posix()
    elif reference := SIZE_BY_SPRITE.get(args.kind, {}).get(sprite):
        job["size_reference"] = reference
    return job


def run(stage, log, script, *args):
    print(stage, flush=True)
    command = [sys.executable, "-B", str(ROOT / script), *map(str, args)]
    print(subprocess.list2cmdline(command), file=log, flush=True)
    done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                          env=dict(os.environ, PYTHONUTF8="1"))
    print(done.stdout, file=log, flush=True)
    if done.returncode:
        lines = done.stdout.strip().splitlines()
        verdict = next((json.loads(line) for line in reversed(lines) if line.startswith('{"schema":')), {})
        findings = verdict.get("findings", [])
        details = [f"{item['rule']} {item['message']}" for item in findings]
        if any(item["rule"] == "STATIC-PART-CLIP" and "wheel_" in item["message"] for item in findings):
            details.insert(0, "Leave clearance around each tyre, including mudguards, fuel tanks and steps.")
        if not details:
            details = [line for line in lines if re.match(r"^(?:\w*Error:|ERROR:|STATIC-)", line)] or lines[-4:]
        raise ValueError(f"{stage} failed. " + "\n".join(line[:400] for line in details[:5]))


def stage_unit(args, folder, log, roster):
    """Wire and validate a private copy before making it available for installation."""
    name = args.name
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        dest = Path(temp) / "for_mod"
        if roster.aliases:
            dest.mkdir()
            option = "--vanilla-equipment" if args.kind == "plane" else "--vanilla-sub-unit"
            run("Wire and audit the country entity", log, "wire_unit.py", folder, "--mod-root", dest, "--use-for", args.country,
                option, args.sub_unit or TARGETS[args.kind], "--gfx-file", f"gfx/entities/{name}.gfx", "--entity-file", f"gfx/entities/{roster.filename}")
        else:
            from wire_unit import run_audit

            shutil.copytree(folder / "mod", dest)
            audit = run_audit(dest)
            print(json.dumps(audit), file=log)
            errors = [item["message"] for item in audit["findings"] if item.get("level") == "error"]
            if audit.get("unavailable") or audit["exit"] or errors:
                raise ValueError(audit.get("unavailable") or "Asset audit failed. " + " ".join(errors[:3]))
        roster.verify(dest)
        if report := roster.report():
            print(report, file=log)
            print(report)
        final = folder / "for_mod"
        if final.exists():
            raise ValueError(f"{final} already exists. Use a new name or work folder to keep both builds")
        dest.rename(final)
    return final


def prepare_build(args):
    """Resolve the target and required game assets before starting Blender."""
    game = (args.game or static_model.game_dir()).resolve()
    if not all((game / path).is_dir() for path in ("gfx/entities", "common/units")):
        raise ValueError("use --game with the Hearts of Iron IV installation containing gfx/entities and common/units")
    os.environ["HOI4_GAME_DIR"] = str(game)
    sprite = target_sprite(args, game) if args.country or args.kind == "plane" else None
    job = make_job(args, sprite)
    name = args.name
    contract, _ = static_model.job_contract(job)
    needed = [contract["size"]["nearest"]["rel"]]
    needed += [clip[key] for clip in contract["clips"].values() for key in ("mesh", "anim") if clip.get(key)]
    for path in needed:
        if not (game / path).is_file():
            raise ValueError(f"missing game asset {path}. Check the installation or use --game with the game root")
    roster = unit_roster.plan(name, args.country, sprite, game, mod=args.mod)
    return game, job, contract, roster


def build(args, folder, log):
    game, job, contract, roster = prepare_build(args)
    kind, name = job["model_kind"], args.name
    print("Source SHA256", hashlib.sha256(args.body.read_bytes()).hexdigest(), file=log)
    print("Scale", contract["size"]["source"], "reference", contract["size"]["nearest"], file=log)
    job_path = folder / "job.json"
    job_path.write_text(json.dumps(job, indent=2), encoding="utf-8")
    run("Export and check game files", log, "tripo/static_model.py", job_path, "--out", folder, "--game", game)
    files = folder / "mod" / static_model.FOLDERS[kind] / name
    report = json.loads((folder / "blender_report.json").read_text(encoding="utf-8"))
    turns = report["placement"]["quarter_turns"]
    front = next(axis for axis, n in static_kinds.FRONT_TURNS.items() if n == turns % 4)
    print(f"{report['triangles']} triangles. Front {front}. If reversed, set --front={front.translate(str.maketrans('+-', '-+'))}")
    if args.kind == "tank":
        parts = report["parts"]
        motion = ("Hull only" if not parts["turret_cut_applied"] else
                  "Fixed turret with hull kick" if parts.get("turret_fixed") else "Mounted turret with independent traverse and gun")
        tracks = "scrolling treads" if report.get("tracks") else "treads fixed to the hull"
        end = static_kinds.tank_end_note(files / f"{name}.mesh", files / f"{name}_death.anim")
        detail = f"{motion}, {tracks}. {end} Explosion and fire play in game."
        print(detail, file=log)
        print(detail)
    run("Check silhouettes", log, "check_holes.py", files, "--model-kind", kind, "--out", folder / "holes")
    ref = ["--size-reference", job["size_reference"]] if job.get("size_reference") else []
    run("Render close and map views", log, "tripo/static_sheets.py", files, "--model-kind", kind, "--out", folder / "review", "--game", game, *ref)
    if args.videos:
        from lib.static_video import video

        video(files / f"{name}.mesh", folder, contract)
    final = stage_unit(args, folder, log, roster)
    if args.mod:
        from lib import unit_output

        unit_output.install(final, args.mod, name)
    if roster.aliases:
        alias = roster.aliases[0]
        destination = f"Installed in {args.mod}" if args.mod else "Ready in for_mod"
        status = f"{destination} as {alias} for {args.sub_unit or TARGETS[args.kind]}."
    else:
        status = f"{name}_entity is unattached. To assign it, rebuild with --country TAG in a new --work folder."
    print(status, file=log)
    print(status)
    print(f"Files in {final}\nReview {folder / 'review'}")


def main(argv=None):
    args = arguments(argv)
    folder = args.work.resolve() / args.name
    old_game = os.environ.get("HOI4_GAME_DIR")
    started = False
    try:
        if args.mod and folder.resolve().is_relative_to(args.mod.resolve()):
            raise ValueError("choose a --work folder outside the mod so intermediate files stay out of the installation")
        try:
            folder.mkdir(parents=True)
        except FileExistsError as error:
            raise ValueError(f"choose a new unit name or --work folder. {folder} already exists") from error
        with (folder / "log.txt").open("x", encoding="utf-8") as log:
            started = True
            build(args, folder, log)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        if started:
            with contextlib.suppress(OSError):
                with (folder / "log.txt").open("a", encoding="utf-8") as log:
                    print(f"Cannot build {args.name}. {error}", file=log)
        detail = f"\nSee {folder / 'log.txt'}" if started else ""
        print(f"Cannot build {args.name}. {error}{detail}", file=sys.stderr)
        return 1
    finally:
        if old_game is None:
            os.environ.pop("HOI4_GAME_DIR", None)
        else:
            os.environ["HOI4_GAME_DIR"] = old_game
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
