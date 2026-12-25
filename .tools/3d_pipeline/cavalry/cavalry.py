"""Build a mounted lancer or rifleman from three local GLBs, including game files and motion checks."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from armed.soldier import Stop, run
from cavalry import check, gaits, horse, inputs, preview, register, rider
from lib import unit_roster
from lib.unit_output import install


def parser():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("body", type=Path, help="Tripo humanoid rider GLB with closed empty fists")
    ap.add_argument("name", help="new unit name in small letters, digits and underscores")
    ap.add_argument("weapon", type=Path, help="separate lance or rifle GLB in metres, tip toward +Y")
    ap.add_argument("--mount", type=Path, required=True, help="standing, unrigged horse GLB with saddle and stirrups")
    ap.add_argument("--work", type=Path, required=True, help="build folder outside the mod")
    ap.add_argument("--shield", type=Path, help="separate shield GLB strapped to the left arm of a lancer")
    ap.add_argument("--weapon-class", choices=("auto", "lance", "rifle"), default="auto", help="auto reads grip markers")
    ap.add_argument("--metres", type=float, default=1.8, help="rider's standing height in metres")
    ap.add_argument("--height", type=float, default=7.35, help="standing rider mesh height before entity scales")
    ap.add_argument("--scale", type=float, default=.8, help="rider scale relative to the horse")
    ap.add_argument("--thick", type=float, default=1., help="weapon thickness multiplier")
    ap.add_argument("--mirror", choices=("Left", "Right"), help="replace this hand with a mirror of the opposite hand")
    ap.add_argument("--under", default="custom", help="folder under gfx/models/units")
    ap.add_argument("--game", type=Path, help="game folder for checking stock files and country sprites")
    ap.add_argument("--country", help="which country's cavalry uses this model, for example FRA")
    ap.add_argument("--mod", type=Path, help="install after checks, requires --country and a mod containing descriptor.mod")
    ap.add_argument("--no-pictures", action="store_true", help="skip review pictures")
    ap.add_argument("--videos", action="store_true", help="also export a silent motion preview with ffmpeg")
    return ap


def verify_files(a, unit, log):
    root = unit / "for_mod"
    for suffix, kind in (("_horse", "mount"), ("_rider", "rider")):
        stem = a.name + suffix
        folder = root / "gfx/models/units" / a.under / stem
        weapon = ("--weapon-bone", "Weapon") if kind == "rider" else ()
        text = run(log, "../check_unit_files.py", folder, "--unit-type", kind, "--stem", stem, "--mod-root", root, *weapon, game=a.roster.game)
        print(text.strip(), flush=True)


def build(a):
    doc, blob = inputs.check_inputs(a)
    if a.mod and not a.country:
        raise Stop("add --country TAG when installing cavalry with --mod")
    parts = ("_horse", "_rider", "_rider_weapon") + (("_rider_shield",) if a.shield else ())
    a.roster = unit_roster.plan(a.name, a.country, "cavalry", unit_roster.game_folder(a.game), mod=a.mod, parts=parts)
    unit = (a.work / a.name).resolve()
    log = unit / "log.txt"
    path = unit / "mount" / f"{a.name}_horse.mesh"
    path.parent.mkdir(parents=True)
    print(f"Fitting the rider and {a.weapon_class} in {unit}", flush=True)
    armed = inputs.prepare(a, unit, log)
    print("Fitting the horse, saddle and stirrups to the rider", flush=True)
    mesh, layout, treads, irons = horse.fit(path, doc, blob, armed, a.scale)
    rifle = a.weapon_class == "rifle"
    gaits.animate(path, mesh, layout, rifle)
    rider.animate(armed, path, mesh, treads, a.scale, rifle)
    inputs.finish(armed, log)
    check.metadata(armed, treads, rifle, irons)
    register.register(unit, a, log)
    a.roster.verify(unit / "for_mod")
    if report := a.roster.report():
        print(report, flush=True)
        with log.open("a", encoding="utf-8") as out:
            print(report, file=out)
    print("Reopening both models, clips, attachments and game registrations", flush=True)
    verify_files(a, unit, log)
    check.check(unit)
    if not a.no_pictures:
        preview.pictures(unit)
        run(log, "hand_pictures.py", unit / "sep", unit / "review/hands.png")
        print(f"Review pictures in {unit / 'review'}", flush=True)
    if a.videos:
        print(run(log, "../preview_mobile.py", "cavalry", unit).strip(), flush=True)
    if a.mod:
        install(unit / "for_mod", a.mod, a.name)
        print(f"Installed {a.country}_cavalry_entity in {a.mod}")
    print(f"Game files in {unit / 'for_mod'}")


def main(argv=None):
    a = parser().parse_args(argv)
    start = time.monotonic()
    try:
        build(a)
    except (OSError, ValueError, Stop) as error:
        print(f"STOP: {error}")
        return 1
    print(f"Done in {time.monotonic() - start:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
