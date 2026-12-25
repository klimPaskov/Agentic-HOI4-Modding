"""Reassemble the exported horse, rider and their rigid attachments exactly once for checks and pictures."""

from __future__ import annotations

import json
import re

import numpy as np
from PIL import Image, ImageDraw

from armed import clip_pictures, raster
from armed.soldier import ROLES
from lib import pdx_deform as deform, unit_sounds
from lib.map_scale import MAP_TILE, MAP_ANGLE
from preview_mobile import MIRROR, load, view


def clip_data(path, mesh, role):
    anim = deform.load_anim(path.with_name(f"{path.stem}_{role}.anim"))
    if set(anim.channels) != set(mesh.bones):
        raise ValueError(f"{path.stem} {role} must animate every bone of its own mesh")
    return anim, deform.skinning_matrices(mesh, anim)


def scale_of(folder, name, entity):
    path = folder / f"{name}.asset"
    if not path.is_file():
        path = folder / f"zz_{name}.asset"
    text = path.read_text(encoding="utf-8-sig")
    block = unit_sounds.entity_block(text, entity)
    if not block or not (match := re.search(r'\bscale\s*=\s*([^\s}}]+)', block)):
        raise ValueError(f"missing scale in the exported {entity}")
    return float(match[1])


class Mounted:
    ground = True

    def __init__(self, role, paths, models, scales):
        self.role = role
        self.hs, self.rs = scales
        self.horse, self.rider = models["horse"][0], models["rider"][0]
        self.models = models
        h, self.hm = clip_data(paths["horse"], self.horse, role)
        r, self.rm = clip_data(paths["rider"], self.rider, role)
        self.frames, self.fps = h.frames, h.fps
        if (h.frames, h.fps) != (r.frames, r.fps):
            raise ValueError(f"{role} has different frame counts or frame rates on the rider and horse")
        self.bind = np.linalg.inv(self.rider.inverse_bind)
        node = self.horse.bones.index("Saddle_Node")
        self.saddles = self.hm[:, node] @ np.linalg.inv(self.horse.inverse_bind[node])
        self.saddles[:, :3, :3] *= self.rs
        self.height = (self.horse.height + .5 * self.rider.height * self.rs) * self.hs

    def points(self, k):
        saddle = self.saddles[k]
        factor = MIRROR * self.hs
        yield deform.skin(self.horse, self.hm[k]) * factor
        p = deform.skin(self.rider, self.rm[k])
        yield (p @ saddle[:3, :3].T + saddle[:3, 3]) * factor
        for part in ("weapon", "shield"):
            if part in self.models:
                j = self.rider.bones.index(part.capitalize())
                transform = saddle @ self.rm[k, j] @ self.bind[j]
                q = self.models[part][0].positions
                yield (q @ transform[:3, :3].T + transform[:3, 3]) * factor

    def parts(self, frame):
        return [(p, *surface) for p, (_, surface) in zip(self.points(frame), self.models.values())]


def clips(unit):
    root = unit / "for_mod/gfx"
    matches = list((root / "models/units").rglob("*_horse.mesh"))
    if len(matches) != 1:
        raise ValueError(f"expected a single horse under {root}/models/units")
    horse = matches[0]
    name = horse.stem.removesuffix("_horse")
    rider = f"{name}_rider"
    path = horse.parent.parent / rider
    paths = {"horse": horse, "rider": path / f"{rider}.mesh", "weapon": path / f"{rider}_weapon.mesh"}
    if (path / f"{rider}_shield.mesh").is_file():
        paths["shield"] = path / f"{rider}_shield.mesh"
    scales = [scale_of(root / "entities", x, f"{x}_entity") for x in (name, rider)]
    models = {part: load(file) for part, file in paths.items()}
    for role in ROLES:
        yield Mounted(role, paths, models, scales)


def tile(parts, angle, size, span=None, centre=None, ss=2):
    camera = view(*angle)
    points = np.vstack([p for p, *_ in parts]) @ camera.T
    if span is None:
        span = np.ptp(points[:, :2], axis=0).max() * 1.10
    origin = (points.min(0) + points.max(0)) / 2 if centre is None else centre @ camera.T
    offset = origin - [0, .43 * span, 0]
    return raster.raster([(p @ camera.T - offset, *rest) for p, *rest in parts], 0, size, span, 1, ss=ss,
                         ground=-offset[1] if angle[1] == 0 else None)


def sheet(clip, angles, frames, size=249, ss=2):
    page = Image.new("RGB", (size * len(frames), len(angles) * size + 22), (26, 34, 36))
    pen = ImageDraw.Draw(page)
    for col, k in enumerate(frames):
        parts = clip.parts(k)
        pen.text((col * size + 5, 4), f"{clip.role.capitalize()}    {k + 1}/{clip.frames}", fill=(244, 221, 170))
        for row, angle in enumerate(angles):
            page.paste(tile(parts, angle, size, ss=ss), (col * size, row * size + 22))
    return page


def fit_sheet(clip, size=302):
    """Reframe the actual game assembly around the saddle, both soles and hands."""
    page = Image.new("RGB", (3 * size, 2 * (size + 22)), (26, 34, 36))
    pen = ImageDraw.Draw(page)
    parts = clip.parts(0)
    world = (clip.saddles[0] @ clip.rm[0] @ clip.bind)[:, :3, 3] * MIRROR * clip.hs
    for row, (side, yaw) in enumerate((("Right", 90), ("Left", -90))):
        wrist = 61 if not row else (38 if "shield" in clip.models else -20)
        labels = (("Seat and knee", "UpLeg", .71, yaw), ("Stirrup", "ToeBase", .26, yaw),
                  ("Hand", "Hand", .27, wrist))
        for col, (label, joint, width, angle) in enumerate(labels):
            point = world[clip.rider.bones.index(side + joint)]
            span = clip.rider.height * clip.rs * clip.hs * width
            x, y = col * size, row * (size + 22)
            pen.text((x + 5, y + 4), f"{side}   {label}", fill=(244, 221, 170))
            page.paste(tile(parts, (angle, 4), size, span, point), (x, y + 22))
    return page


def stirrup_sheet(clip, treads, size=260):
    """Look along the opening as well as across it. A side view can hide a bar behind the lance."""
    page = Image.new("RGB", (4 * size, 2 * (size + 22)), (26, 34, 36))
    pen = ImageDraw.Draw(page)
    parts = clip.parts(0)
    m = clip.hm[0, clip.horse.bones.index("Saddle_Node")]
    height = clip.rider.height * clip.rs * clip.hs
    for row, (side, sign) in enumerate((("Right", 1), ("Left", -1))):
        centre = (m[:3, :3] @ treads[side] + m[:3, 3]) * MIRROR * clip.hs
        centre[1] += .03 * height
        y = row * (size + 22)
        pen.text((5, y + 4), f"{side} stirrup", fill=(244, 221, 170))
        for col, (yaw, pitch) in enumerate(((90, 0), (35, 7), (10, -10), (136, 4))):
            page.paste(tile(parts, (yaw * sign, pitch), size, .22 * height, centre), (col * size, y + 22))
    return page


def aim_sheet(clip):
    """The actual mounted firing pose, including the reins, horse and any obstruction."""
    from armed.gun_clips import SHOTS

    peak = min(clip.frames - 1, round(SHOTS[0] * (clip.frames - 1)) + 1)
    panels = []
    joints = [clip.rider.bones.index(name) for name in ("Head", "RightArm", "RightHand", "LeftHand")]
    for k, label in ((0, "Attack"), (peak, f"Recoil   f{peak + 1}")):
        transforms = clip.saddles[k] @ clip.rm[k, joints] @ clip.bind[joints]
        axes = transforms[:, :3, 3] * MIRROR * clip.hs
        panels.append(clip_pictures.aim_view(clip.parts(k), clip.rider.height * clip.rs * clip.hs, axes, label))
    page = Image.new("RGB", (panels[0].width, panels[0].height * len(panels)))
    for i, panel in enumerate(panels):
        page.paste(panel, (0, i * panel.height))
    return page


def pictures(unit):
    out = unit / "review"
    out.mkdir(exist_ok=True)
    size = MAP_TILE
    meta = json.loads((unit / "armed/class_clips.json").read_text(encoding="utf-8"))
    step = size + clip_pictures.LABEL
    page = Image.new("RGB", (size * 8, step * len(ROLES)), (26, 34, 36))
    for row, clip in enumerate(clips(unit)):
        if clip.role == "idle":
            fit_sheet(clip).save(out / "fit.png")
            stirrup_sheet(clip, meta["treads"]).save(out / "stirrups.png")
        elif clip.role == "attack" and meta["rifle"]:
            aim_sheet(clip).save(out / "aim.png")
        frames = np.rint(np.linspace(0, clip.frames - 1, 8)).astype(int)
        angles = [(0, 0), (90, 0), (180, 0), (-90, 0), (0, 62), (0, -68)]
        sheet(clip, angles, frames).save(out / f"{clip.role}.png")
        poses = [clip.parts(k) for k in frames]
        clip_pictures.row(page, row * step, (("Mounted", *MAP_ANGLE),), clip.role, clip,
                          frames, poses, size, clip.height, scale=1.)
    page.save(out / "map_size.png")
