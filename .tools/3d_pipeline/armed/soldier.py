"""An equipped rifleman for a mod, from a rigged body and a gun, with one command. No Blender, no paid step.

    python soldier.py <rigged body .glb> <name> <gun .glb> --work <folder> [--mod <mod folder>] [--country TAG]

It builds the body and the gun as two models, six clips, the textures and the game text, measures every frame, draws the review pictures and copies
the unit into the mod only after a PASS. Without --mod it stops after the pictures. docs/3d-armed-soldier.md is the guide."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROLES = ("idle", "move", "attack", "defend", "retreat", "death")
CREDIT = """# Where the clips come from

The movements are made by code from six clips of Mesh2Motion (https://github.com/Mesh2Motion/mesh2motion-app), CC0:
`rifle-idle`, `walk`, `rifle-fire`, `crouch-idle`, `rifle-run` and `death-a`. `walk` is by Quaternius (https://quaternius.com), CC0.
"""


class Stop(Exception):
    """A plain reason why nothing was built or copied."""


def run(log: Path, script: str, *args: object) -> str:
    """One step of the build in its own process. Its output goes into the log, a failure stops the command."""

    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    done = subprocess.run([sys.executable, "-B", str(HERE / script), *map(str, args)], capture_output=True, text=True, encoding="utf-8", env=env)
    with log.open("a", encoding="utf-8", newline="\n") as out:
        out.write(f"== {script}\n{done.stdout}{done.stderr}")
    if done.returncode:
        last = (done.stderr or done.stdout).strip().splitlines()[-1:] or ["no message"]
        raise Stop(f"{script} failed: {last[0]} (full text in {log})")
    return done.stdout


def check_input(a: argparse.Namespace) -> None:
    for path in (a.body, a.gun):
        if not path.is_file():
            raise Stop(f"no such file: {path}")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", a.name):
        raise Stop(f"the name takes small letters, digits and underscores: {a.name}")
    if a.country and not re.fullmatch(r"[A-Z][A-Z0-9]{2}", a.country):
        raise Stop(f"the country is a tag of three capitals: {a.country}")
    if (a.work / a.name).exists():
        raise Stop(f"{a.work / a.name} exists, take another name or move it away")
    if not a.mod:
        return
    if not (a.mod / "descriptor.mod").is_file():
        raise Stop(f"no descriptor.mod in {a.mod}")
    entities = a.mod / "gfx/entities"
    if (entities / f"{a.name}.asset").exists():
        raise Stop(f"{a.name} is in the mod already, take another name")
    if a.country:
        wanted = re.compile(rf'name\s*=\s*"{a.country}_infantry_entity"')
        for asset in entities.glob("**/*.asset"):
            if wanted.search(asset.read_text(encoding="utf-8-sig", errors="replace")):
                raise Stop(f"{asset} has a model for the infantry of {a.country} already")


def build(a: argparse.Namespace, unit: Path, log: Path) -> None:
    model, bones, armed, parts = (unit / x for x in ("model", "bones", "armed", "sep"))
    bones.mkdir(parents=True)
    gun = bones / "gun.glb"
    run(log, "gun_nodes.py", a.gun, gun)
    run(log, "glb_to_mesh.py", a.body, model, a.name, "--height", a.height)
    for texture in model.glob("*.dds"):
        shutil.copy(texture, bones)
    if (model / "pack.json").is_file():
        armed.mkdir()
        shutil.copy(model / "pack.json", armed)
    mesh = bones / f"{a.name}.mesh"
    run(log, "add_bones.py", model / f"{a.name}.mesh", mesh)
    run(log, "soft_wrist.py", mesh)
    run(log, "slim_legs.py", mesh)
    for name in ("hands.json", "fingers.npy"):
        shutil.copy(model / name, bones)
    fist = ["--right-holds", gun, "--left-holds", gun, "--body-metres", a.metres, "--thick", a.thick]
    run(log, "fit_fist.py", bones, *fist, *(["--mirror", a.mirror] if a.mirror else []))
    run(log, "soft_wrist.py", mesh)
    run(log, "give_weapon.py", bones, gun, armed, "--body-metres", a.metres, "--thick", a.thick)
    for old in armed.glob("*.anim"):
        old.unlink()
    run(log, "class_clips.py", armed / f"{a.name}.mesh", "--class", "rifle", "--clips", HERE / "clips", "--out", armed, "--stem", a.name)
    run(log, "fit_pack.py", armed)
    run(log, "soft_cloth.py", armed)
    run(log, "small_pieces.py", armed / f"{a.name}.mesh")
    run(log, "separate.py", armed, parts)
    country = ["--country", a.country] if a.country else []
    run(log, "wire.py", parts, a.name, unit / "for_mod", "--scale", a.scale, "--under", a.under, "--gun", armed / "weapon.json", *country)
    (unit / "for_mod/ANIMATION-SOURCES.md").write_text(CREDIT, encoding="utf-8", newline="\n")


def pictures(unit: Path, name: str, log: Path) -> None:
    out, parts = unit / "review", unit / "sep"
    out.mkdir(exist_ok=True)
    moments = ",".join(f"{r}:{m}" for r in ROLES for m in ("first", "middle", "last"))
    run(log, "hand_pictures.py", parts, out / "hands.png", moments, 380)
    gun = f"Weapon={parts / (name + '_weapon.mesh')}={parts / 'weapon.png'}"
    run(log, "clip_pictures.py", parts, out / "map_size.png", ",".join(ROLES), 90, 12, gun)
    for role in ROLES:
        run(log, "clip_pictures.py", parts, out / f"{role}.png", role, 260, 12, gun)


def copy(a: argparse.Namespace, unit: Path) -> None:
    shutil.copytree(unit / "for_mod/gfx", a.mod / "gfx", dirs_exist_ok=True)
    docs = a.mod / "docs"
    docs.mkdir(exist_ok=True)
    text = (unit / "for_mod/CREDITS.md").read_text(encoding="utf-8").rstrip() + "\n\n" + CREDIT
    (docs / f"CREDITS-{a.name}.md").write_text(text, encoding="utf-8", newline="\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("body", type=Path, help="GLB with Tripo's humanoid skeleton, both fists closed and empty, no clips")
    ap.add_argument("name", help="new name of the unit, small letters and underscores")
    ap.add_argument("gun", type=Path, help="GLB in metres, muzzle to +Y, sights to +Z, nodes grip, fore (or grip_2) and muzzle")
    ap.add_argument("--work", type=Path, required=True, help="folder for the build, outside the mod")
    ap.add_argument("--mod", type=Path, help="mod folder with a descriptor.mod, gets the unit after a PASS")
    ap.add_argument("--country", help="tag whose infantry wears the model")
    ap.add_argument("--under", default="custom", help="folder below gfx/models/units")
    ap.add_argument("--metres", type=float, default=1.8, help="how tall he is")
    ap.add_argument("--height", type=float, default=7.35, help="height of the model in game units before the scale")
    ap.add_argument("--scale", type=float, default=0.8, help="scale of the entity")
    ap.add_argument("--thick", type=float, default=1.0, help="thickness of the gun where it is held")
    ap.add_argument("--mirror", choices=("Left", "Right"), help="this hand takes the mirror image of the other")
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
        if not a.no_pictures:
            pictures(unit, a.name, log)
            print(f"look at these: {unit / 'review'}", flush=True)
        checked = subprocess.run([sys.executable, "-B", str(HERE / "check_unit.py"), str(unit)], capture_output=True, text=True, encoding="utf-8")
        print((checked.stdout + checked.stderr).strip(), flush=True)
        if checked.returncode:
            raise Stop("not copied into a mod, the check above failed")
        if a.mod:
            copy(a, unit)
            print(f"in the mod: {a.mod}")
    except Stop as why:
        print(f"STOP: {why}")
        return 1
    print(f"done in {time.time() - start:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
