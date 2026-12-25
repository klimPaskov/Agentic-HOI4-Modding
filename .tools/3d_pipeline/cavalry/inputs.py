"""Validate a mount and a weapon together before assembling a cavalry unit."""

from __future__ import annotations

import math
import re

import numpy as np

from armed.equip import Stop, finish, prepare, source, weapon_class
from lib.tripo_arm_seat import get

__all__ = ["check_inputs", "finish", "prepare", "source", "weapon_class"]


def check_options(a):
    if not re.fullmatch(r"[a-z][a-z0-9_]*", a.name):
        raise Stop("start the unit name with a lower-case letter and use only a-z, digits and underscores")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", a.under):
        raise Stop("--under is one folder name under gfx/models/units, for example custom")
    if a.country and not re.fullmatch(r"[A-Z][A-Z0-9]{2}", a.country):
        raise Stop("use a three-character country tag such as FRA")
    for option in ("metres", "height", "scale", "thick"):
        value = getattr(a, option)
        if not math.isfinite(value) or value <= 0:
            raise Stop(f"--{option} needs a positive finite number")
    if (a.work / a.name).exists():
        raise Stop(f"{a.work / a.name} exists, choose another name or an empty work folder")
    if a.mod:
        if not (a.mod / "descriptor.mod").is_file():
            raise Stop(f"choose a mod folder containing descriptor.mod, missing in {a.mod}")
        if a.work.resolve().is_relative_to(a.mod.resolve()):
            raise Stop("choose a work folder outside the mod to keep source files out of the game")


def check_inputs(a):
    check_options(a)
    source(a.body, "rider")
    doc, blob = source(a.weapon, "weapon")
    a.weapon_class = weapon_class(doc, a.weapon_class)
    if a.weapon_class == "lance":
        prim = doc["meshes"][0]["primitives"][0]
        vertices = get(doc, blob, prim["attributes"]["POSITION"])
        width, length, depth = np.ptp(vertices, axis=0)
        if length < 4 * max(width, depth) or length < .75 * a.metres or length > 4 * a.metres:
            raise Stop("use a long straight lance in metres with the tip toward +Y, and apply transforms before exporting")
    if a.shield:
        if a.weapon_class == "rifle":
            raise Stop("a rifle needs both hands, use a lance with --shield or leave out --shield")
        source(a.shield, "shield")
    doc, blob = source(a.mount, "horse")
    if doc.get("skins"):
        raise Stop("give --mount a standing, unrigged horse GLB with its saddle and no rider")
    return doc, blob
