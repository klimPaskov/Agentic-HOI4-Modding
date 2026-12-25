"""An equipped rifleman for a mod, from a rigged body and a gun, with one command. No Blender, no paid step.

    python soldier.py <rigged body .glb> <name> <gun .glb> --work <folder> [--mod <mod folder>] [--country TAG]

It builds the body and the gun as two models, six clips, the textures and the game text, measures every frame, draws the review pictures and copies
the unit into the mod only after a PASS. Without --mod it stops after the pictures. docs/3d-armed-soldier.md is the guide."""

from __future__ import annotations

import argparse
import math
import os
import re
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from armed.equip import Stop, finish, prepare, run, source, weapon_class
from lib.map_scale import MAP_TILE
from lib import unit_roster
from lib.unit_output import install

ROLES = ("idle", "move", "attack", "defend", "retreat", "death")
CREDIT = """# Where the clips come from

The movements are made by code from six clips of Mesh2Motion (https://github.com/Mesh2Motion/mesh2motion-app), CC0:
`rifle-idle`, `walk`, `rifle-fire`, `crouch-idle`, `rifle-run` and `death-b`. `walk` is by Quaternius (https://quaternius.com), CC0.
"""


def check_input(a: argparse.Namespace) -> None:
    if not re.fullmatch(r"[a-z][a-z0-9_]*", a.name):
        raise Stop(f"the name takes small letters, digits and underscores: {a.name}")
    if a.country and not re.fullmatch(r"[A-Z][A-Z0-9]{2}", a.country):
        raise Stop(f"the country is a tag of three capitals, for example FRA: {a.country}")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", a.under):
        raise Stop("use a folder below gfx/models/units for --under, for example custom")
    for option in ("metres", "height", "scale", "thick"):
        value = getattr(a, option)
        if not math.isfinite(value) or value <= 0:
            raise Stop(f"give a positive finite number for --{option}")
    jobs = os.environ.get("CLIP_JOBS", "4")
    if not jobs.isdecimal() or int(jobs) < 1:
        raise Stop("set CLIP_JOBS to a positive integer such as 1, or leave it unset")
    if a.videos and not shutil.which("ffmpeg"):
        raise Stop("install ffmpeg on PATH to render a video, or omit --videos for pictures only")
    if (a.work / a.name).exists():
        raise Stop(f"{a.work / a.name} exists, take another name or move it away")
    source(a.body, "soldier")
    weapon_class(source(a.gun, "rifle")[0], "rifle")
    if a.mod and (a.work / a.name).resolve().is_relative_to(a.mod.resolve()):
        raise Stop("choose a --work folder outside the mod to keep build files out of the game")
    game = unit_roster.game_folder(a.game)
    a.roster = unit_roster.plan(a.name, a.country, "infantry", game, mod=a.mod, parts=("_weapon",))


def build(a: argparse.Namespace, unit: Path, log: Path) -> None:
    body = prepare(a, unit, log, gun=a.gun)
    armed, parts = body.parent, unit / "sep"
    run(log, "class_clips.py", body, "--clips", HERE / "clips", "--out", armed, "--stem", a.name)
    finish(body, log)
    country = ["--country", a.country] if a.country else []
    game = ["--game", a.roster.game] if a.roster.game else []
    run(log, "wire.py", parts, a.name, unit / "for_mod", "--scale", a.scale, "--under", a.under, "--gun", armed / "weapon.json", *country, *game)
    (unit / "for_mod/CREDITS.md").write_text(CREDIT, encoding="utf-8", newline="\n")


def pictures(unit: Path, name: str, log: Path, scale: float) -> None:
    out = unit / "review"
    parts = next((unit / "for_mod/gfx/models/units").rglob(f"{name}.mesh")).parent
    out.mkdir(exist_ok=True)
    run(log, "hand_pictures.py", parts, out / "hands.png")
    gun = f"Weapon={name}_weapon.mesh={name}_weapon_diffuse.dds"
    run(log, "clip_pictures.py", parts, out / "map_size.png", ",".join(ROLES), MAP_TILE, 12, gun, "--details", f"--map-scale={scale}")


def verify(a: argparse.Namespace, unit: Path, log: Path) -> None:
    """Check all clips and the actual game files, including separate weapons and country registration."""
    root = unit / "for_mod"
    a.roster.verify(root)
    if report := a.roster.report():
        print(report, flush=True)
    folder = root / "gfx/models/units" / a.under / a.name
    print(run(log, "../check_unit_files.py", folder, "--unit-type", "infantry_melee", "--stem", a.name,
              "--mod-root", root, "--weapon-bone", "Weapon", game=a.roster.game).strip(), flush=True)
    print(run(log, "check_unit.py", unit).strip(), flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("body", type=Path, help="GLB with Tripo's humanoid skeleton, both fists closed and empty, no clips")
    ap.add_argument("name", help="new name of the unit, small letters and underscores")
    ap.add_argument("gun", type=Path, help="GLB in metres, muzzle to +Y, sights to +Z, nodes grip, fore (or grip_2) and muzzle")
    ap.add_argument("--work", type=Path, required=True, help="folder for the build, outside the mod")
    ap.add_argument("--mod", type=Path, help="mod folder with a descriptor.mod, gets the unit after a PASS")
    ap.add_argument("--game", type=Path, help="game folder for checking stock files and country sprites")
    ap.add_argument("--country", help="tag whose infantry wears the model")
    ap.add_argument("--under", default="custom", help="folder below gfx/models/units")
    ap.add_argument("--metres", type=float, default=1.8, help="how tall he is")
    ap.add_argument("--height", type=float, default=7.35, help="height of the model in game units before the scale")
    ap.add_argument("--scale", type=float, default=0.8, help="scale of the entity")
    ap.add_argument("--thick", type=float, default=1.0, help="thickness of the gun where it is held")
    ap.add_argument("--mirror", choices=("Left", "Right"), help="this hand takes the mirror image of the other")
    ap.add_argument("--videos", action="store_true", help="also export a silent motion preview with ffmpeg")
    ap.add_argument("--no-pictures", action="store_true", help="skip the review pictures")
    a = ap.parse_args()
    a.body, a.gun, a.work = a.body.resolve(), a.gun.resolve(), a.work.resolve()
    start = time.time()
    try:
        check_input(a)
        unit = a.work / a.name
        unit.mkdir(parents=True)
        log = unit / "log.txt"
        build(a, unit, log)
        print(f"built in {time.time() - start:.0f} s: {unit / 'for_mod'}", flush=True)
        verify(a, unit, log)
        if not a.no_pictures:
            pictures(unit, a.name, log, a.scale)
            print(f"look at these: {unit / 'review'}", flush=True)
        if a.videos:
            print(run(log, "../preview_mobile.py", "rifleman", unit).strip(), flush=True)
        if a.mod:
            install(unit / "for_mod", a.mod, a.name)
            print(f"in the mod: {a.mod}")
    except (OSError, ValueError, Stop) as why:
        print(f"STOP: {why}")
        return 1
    print(f"done in {time.time() - start:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
