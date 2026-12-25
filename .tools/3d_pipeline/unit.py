"""Build a moving unit from local GLBs. Work in a new folder, then inspect the review pictures.

    python unit.py rifleman body.glb scout --weapon rifle.glb --work ../units
    python unit.py motorised truck.glb hauler --work ../units --country FRA --videos
    python unit.py cavalry rider.glb guard --weapon lance.glb --mount horse.glb --work ../units

Add --country TAG to replace a country's model. Add --mod DIR to install after the checks.
For a kind's exact inputs, run python unit.py KIND --help. No generation or game launch.
"""

from __future__ import annotations

import argparse
import importlib.util
import math
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KINDS = {
    "rifleman": "rigged soldier and a separate rifle",
    "tank": "tracked tank, light_armor by default",
    "artillery": "towed field gun, artillery_brigade by default",
    "plane": "aircraft, medium_plane_airframe by default",
    "ship": "warship, destroyer by default",
    "motorised": "transport truck with at least two axles, motorized by default",
    "cavalry": "rigged rider, saddled horse and separate lance or rifle",
}
PEOPLE = ("rifleman", "cavalry")


def person(parser, mounted):
    parser.add_argument("--weapon", required=True, help="separate weapon GLB in metres with grip markers")
    if mounted:
        parser.add_argument("--mount", required=True, help="standing horse GLB with saddle and stirrups")
        parser.add_argument("--shield", help="shield GLB for a lancer")
        parser.add_argument("--weapon-class", choices=("auto", "lance", "rifle"), help="override grip marker detection")
    parser.add_argument("--metres", type=float, help="standing body height in metres (default 1.8)")
    parser.add_argument("--height", type=float, help="body height in mesh units before scaling")
    parser.add_argument("--scale", type=float, help="entity scale of the soldier or rider")
    parser.add_argument("--thick", type=float, help="weapon thickness multiplier")
    parser.add_argument("--mirror", choices=("Left", "Right"), help="replace this hand with a mirror of the other")
    parser.add_argument("--under", help="folder under gfx/models/units (default custom)")
    parser.add_argument("--no-pictures", action="store_true", help="skip the still pictures")


def vehicle(parser):
    parser.add_argument("--front", choices=("-y", "+y", "-x", "+x"), help="override the detected front, e.g. --front=-y")
    parser.add_argument("--size-reference", help="calibrated game mesh name used for scale, e.g. generic_tank_medium")
    parser.add_argument("--sub-unit", help="choose another sub-unit or airframe equipment for this country")


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    kinds = parser.add_subparsers(dest="kind", required=True, metavar="KIND")
    for kind, purpose in KINDS.items():
        cmd = kinds.add_parser(kind, help=purpose, description=f"Build {kind} from {purpose}.")
        help_text = "rigged humanoid GLB with closed empty hands" if kind in PEOPLE else "textured GLB with embedded textures"
        cmd.add_argument("model", help=help_text)
        cmd.add_argument("name", help="new unit name in small letters, digits and underscores")
        cmd.add_argument("--work", required=True, help="build in DIR/name outside the mod", metavar="DIR")
        cmd.add_argument("--country", metavar="TAG", help="country to use the model, for example FRA")
        cmd.add_argument("--game", help="local Hearts of Iron IV folder for stock names, level and weather variants")
        cmd.add_argument("--mod", metavar="DIR", help="install in the mod after checks, requires --country")
        cmd.add_argument("--videos", action="store_true", help="also export review/motion.mp4, requires ffmpeg")
        if kind in PEOPLE:
            person(cmd, kind == "cavalry")
        else:
            vehicle(cmd)
    args = parser.parse_args(argv)
    if getattr(args, "sub_unit", None) and not args.country:
        parser.error("add --country TAG when using --sub-unit to select a country sprite")
    if args.mod and not args.country:
        parser.error("add --country TAG to install the model, or omit --mod for a standalone build")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", args.name):
        parser.error("start the name with a small letter and use only small letters, digits and underscores")
    if args.country and not re.fullmatch(r"[A-Z][A-Z0-9]{2}", args.country):
        parser.error("use a three-character country tag such as FRA")
    if args.mod and (Path(args.work) / args.name).resolve().is_relative_to(Path(args.mod).resolve()):
        parser.error("choose a --work folder outside the mod to keep the build files out of the game")
    for key in ("metres", "height", "scale", "thick"):
        number = getattr(args, key, None)
        if number is not None and (not math.isfinite(number) or number <= 0):
            parser.error(f"give a positive finite number for --{key}")
    return args


def command(args):
    opts = vars(args).copy()
    kind = opts.pop("kind")
    model, name = opts.pop("model"), opts.pop("name")
    if kind in PEOPLE:
        script = "armed/soldier.py" if kind == "rifleman" else "cavalry/cavalry.py"
        route = [str(HERE / script), model, name, opts.pop("weapon")]
    else:
        route = [str(HERE / "rigid.py"), kind, model, name]
    for key, value in opts.items():
        option = "--" + key.replace("_", "-")
        if value is True:
            route.append(option)
        elif value is not None and value is not False:
            route.append(f"{option}={value}")
    return [sys.executable, "-B", *route]


def main(argv=None):
    args = arguments(argv)
    missing = [name for name in ("numpy", "scipy", "PIL") if importlib.util.find_spec(name) is None]
    if missing:
        sys.exit(f"Missing {', '.join(missing)}. Use the Python environment in docs/3d-setup.md and run doctor.py")
    try:
        return subprocess.run(command(args)).returncode
    except OSError as error:
        sys.exit(f"Could not start the {args.kind} build. Check the Python installation and the file paths. {error}")


if __name__ == "__main__":
    sys.exit(main())
