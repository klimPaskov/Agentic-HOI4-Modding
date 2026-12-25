"""Show the poses as textured strips, including attachments at their exported transforms.

    python clip_pictures.py FOLDER OUT.png ROLES SIZE COUNT [BONE=PROP.mesh=DIFFUSE.dds ...]

ROLES is a comma-separated list. All frames in a strip share a camera and scale.
Add --details for the action sheets and aiming close-up. Set --map-scale=0.8
to draw a map strip at the runtime entity scale.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import preview_mobile as preview
from armed import raster
from lib import pdx_binary, pdx_deform
from lib.map_scale import MAP_ANGLE, PX_PER_METRE

VIEWS = (("Three-quarter", -35, 0), ("Side", -90, 0), ("Above", 0, 90))
LABEL = 24


def material(path, mesh, texture):
    uv, painted = [], []
    for shape in pdx_binary.read(path).child("object").children:
        for node in shape.children:
            if node.name == "mesh":
                count = len(node.properties["p"]) // 3
                coords = node.properties.get("u0")
                uv.append(np.array(coords).reshape(-1, 2) if coords else np.zeros((count, 2)))
                painted.append(np.full(count, bool(coords)))
    tris = mesh.triangles[np.concatenate(painted)[mesh.triangles].all(1)]
    points = mesh.positions * preview.MIRROR
    with Image.open(texture) as image:
        colours = raster.shrink(image, 1024)
    return tris, np.vstack(uv), colours, raster.winding(points - points.mean(0), tris)


class Strip:
    def __init__(self, path, props):
        self.body = pdx_deform.load_mesh(path)
        self.bind = np.linalg.inv(self.body.inverse_bind)
        diffuse = path.with_name(path.stem + "_diffuse.dds")
        self.colour = material(path, self.body, diffuse)
        self.attachments = []
        for bone, model, *texture in props:
            prop = pdx_deform.load_mesh(Path(model))
            paint = material(Path(model), prop, Path(texture[0]) if texture else diffuse)
            self.attachments.append((self.body.bones.index(bone), prop.positions, paint))

    def pose(self, matrix):
        skin = pdx_deform.skin(self.body, matrix)
        parts = [(skin * preview.MIRROR, *self.colour)]
        for idx, vertices, paint in self.attachments:
            world = matrix[idx] @ self.bind[idx]
            points = vertices @ world[:3, :3].T + world[:3, 3]
            parts.append((points * preview.MIRROR, *paint))
        return parts


def draw_view(image, start, poses, label, angle, pitch, frames, size, height, scale=None):
    """Frame the union of body and prop, so even the head and the fallen weapon fit overhead."""
    camera = preview.view(angle, pitch)
    corners = [points @ camera[:2].T for pose in poses for points, *_ in pose]
    low = np.min([c.min(axis=0) for c in corners], axis=0)
    high = np.max([c.max(axis=0) for c in corners], axis=0)
    span = max((high - low).max() * 1.14, height * (1.75 if size <= 120 else 1.14))
    if scale is not None:
        span = size / (scale * PX_PER_METRE)
        # Keep the whole silhouette visible with a custom giant or long weapon.
        # Mark a fitted row so it cannot be mistaken for a map-size comparison.
        if (high - low).max() * 1.04 > span:
            span = (high - low).max() * 1.04
            label += "    |    Scaled to fit"
        else:
            label += f"    |    Entity scale {scale:g}" if scale != 1 else "    |    Map scale"
    cx, cy = (low + high) / 2
    origin = np.array([cx, cy - .43 * span, 0.])
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=13)
    for i, pose in enumerate(poses):
        scene = [(p @ camera.T - origin, *surface) for p, *surface in pose]
        tile = raster.raster(scene, 0, size, span, 1, ss=2, back=preview.BACKGROUND,
                             ground=-origin[1] if pitch == 0 else None)
        x = i * size
        image.paste(tile, (x, start + LABEL))
        draw.text((x + size - 6, start + LABEL + 5), str(frames[i] + 1), font=font, anchor="ra", fill=(235, 239, 230))
        if i:
            draw.line((x, start + LABEL, x, start + LABEL + size - 1), fill=(65, 77, 66))
    draw.text((8, start + 5), label, font=font, fill=(248, 226, 151))
    return start + LABEL + size


def row(sheet, start, views, role, clip, frames, poses, size, height, scale=None):
    for name, angle, pitch in views:
        label = f"{role.capitalize()}    |    {name}    |    {clip.frames} frames at {clip.fps:g} fps"
        start = draw_view(sheet, start, poses, label, angle, pitch, frames, size, height, scale)
    return start


def aiming(strip, matrix, label, size=384):
    """Keep the cheek, trigger and supporting hand together in a close view."""
    parts = strip.pose(matrix)
    height = strip.body.height
    bones = [bone.split(":")[-1] for bone in strip.body.bones]
    # Include the helmet above the head joint, the shoulder and both hands.
    joints = [bones.index(name) for name in ("Head", "RightArm", "RightHand", "LeftHand")]
    axes = (matrix[joints] @ strip.bind[joints])[:, :3, 3] * preview.MIRROR
    return aim_view(parts, height, axes, label, size)


def aim_view(parts, height, axes, label, size=384):
    """Use one close-up layout for a rifle on foot or in the saddle."""
    points = np.vstack([axes, axes[0] + [0., height * .11, 0.]])
    views = (("Grip", 90, 0), ("Sights", 8, 3), ("Shoulder", -90, 0))
    image = Image.new("RGB", (size * len(views), size + LABEL), (26, 34, 36))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=14)
    for i, (name, yaw, pitch) in enumerate(views):
        view = preview.view(yaw, pitch)
        projected = points @ view[:2].T
        low, high = projected.min(0), projected.max(0)
        span = max((high - low).max() + .15 * height, .415 * height)
        x, y = (low + high) / 2
        scene = [(p @ view.T - [x, y - .43 * span, 0.], *maps) for p, *maps in parts]
        image.paste(raster.raster(scene, 0, size, span, 1, ss=2, back=preview.BACKGROUND), (i * size, LABEL))
        draw.text((i * size + 8, 5), f"{label}    |    {name}", font=font, fill=(248, 226, 151))
        if i:
            draw.line((i * size, LABEL, i * size, LABEL + size - 1), fill=(65, 77, 66))
    return image


def save(image, path):
    image.save(path)
    print(path, image.size)


def main():
    folder, output, actions = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3].split(",")
    size, count = map(int, sys.argv[4:6])
    details = "--details" in sys.argv[6:]
    scale = next((float(s.split("=", 1)[1]) for s in sys.argv[6:] if s.startswith("--map-scale=")), None)
    props = [s.split("=", 2) for s in sys.argv[6:] if not s.startswith("--")]
    for prop in props:
        for i in range(1, len(prop)):
            if not Path(prop[i]).parent.parts:
                prop[i] = str(folder / prop[i])
    names = {Path(p[1]).name for p in props}
    path = min((m for m in folder.glob("*.mesh") if m.name not in names), key=lambda x: len(x.name))
    strip = Strip(path, props)
    views = VIEWS if size > 120 else VIEWS[:2]
    if scale is not None:
        views = (("Map", *MAP_ANGLE), ("Side", -90, 0))
    image = Image.new("RGB", (size * count, (size + LABEL) * len(views) * len(actions)), (26, 34, 36))
    start = 0
    close = []
    for role in actions:
        clip = pdx_deform.load_anim(path.with_name(f"{path.stem}_{role}.anim"))
        matrices = pdx_deform.skinning_matrices(strip.body, clip)
        frames = np.linspace(0, clip.frames - 1, count).round().astype(int)
        poses = [strip.pose(matrices[i]) for i in frames]
        start = row(image, start, views, role, clip, frames, poses, size, strip.body.height, scale)
        if details:
            full = Image.new("RGB", (260 * count, (260 + LABEL) * len(VIEWS)), (26, 34, 36))
            row(full, 0, VIEWS, role, clip, frames, poses, 260, strip.body.height)
            save(full, output.with_name(role + ".png"))
            if role in ("attack", "defend"):
                close.append(aiming(strip, matrices[0], role.capitalize()))
                if role == "attack":
                    from armed.gun_clips import SHOTS
                    peak = min(clip.frames - 1, round(SHOTS[0] * (clip.frames - 1)) + 1)
                    close.append(aiming(strip, matrices[peak], f"Recoil   f{peak + 1}"))
    save(image, output)
    if close:
        sheet = Image.new("RGB", (close[0].width, close[0].height * len(close)))
        for i, panel in enumerate(close):
            sheet.paste(panel, (0, i * panel.height))
        save(sheet, output.with_name("aim.png"))


if __name__ == "__main__":
    main()
