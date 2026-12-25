"""Watch a rifleman or cavalry export, with every attachment, without starting the game.

    py -3.13 -B .tools/3d_pipeline/preview_mobile.py rifleman <work>/<name>

The same action runs in three views at the speed in the exported .anim.
This preview has no engine particles, sound or game-side blending.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from armed import raster
from lib import pdx_binary, pdx_deform

ROLES = ("idle", "move", "attack", "defend", "retreat", "death")
MIRROR = np.array([1.0, 1.0, -1.0])
VIEWS = (("Three-quarter", -35, 0), ("Side", -90, 0), ("Above", 0, 62))
BACKGROUND = (90, 101, 87)
HEADER = 42


def load(path):
    mesh = pdx_deform.load_mesh(path)
    uv = np.vstack([np.asarray(x.properties["u0"]).reshape(-1, 2)
                    for shape in pdx_binary.read(path).child("object").children
                    for x in shape.children if x.name == "mesh"])
    with Image.open(path.with_name(path.stem + "_diffuse.dds")) as image:
        texture = raster.shrink(image, 1024)
    winding = raster.winding((mesh.positions - mesh.positions.mean(0)) * MIRROR, mesh.triangles)
    return mesh, (mesh.triangles, uv, texture, winding)


class RiflePose:
    """Read the two actual runtime meshes. The gun hangs on Weapon, even after release."""

    ground = True

    def __init__(self, path, body, gun, role):
        self.body, self.surface = body
        self.gun, self.paint = gun
        self.role = role
        self.index = self.body.bones.index("Weapon")
        self.bind = np.linalg.inv(self.body.inverse_bind[self.index])
        anim = pdx_deform.load_anim(path.with_name(f"{path.stem}_{role}.anim"))
        self.frames, self.fps = anim.frames, anim.fps
        self.height = self.body.height
        self.matrices = pdx_deform.skinning_matrices(self.body, anim)

    def parts(self, frame):
        matrix = self.matrices[frame]
        torso = pdx_deform.skin(self.body, matrix)
        place = matrix[self.index] @ self.bind
        rifle = self.gun.positions @ place[:3, :3].T + place[:3, 3]
        return [(torso * MIRROR, *self.surface), (rifle * MIRROR, *self.paint)]


def rifle_clips(folder):
    units = folder / "for_mod/gfx/models/units"
    choices = [path for path in units.rglob("*_weapon.mesh") if path.stem == path.parent.name + "_weapon"]
    if len(choices) != 1:
        raise ValueError(f"expected one rifle in {folder}/for_mod. Use the build folder printed by soldier.py")
    path = choices[0].with_name(choices[0].name.removesuffix("_weapon.mesh") + ".mesh")
    body, gun = load(path), load(choices[0])
    for role in ROLES:
        yield RiflePose(path, body, gun, role)


def view(yaw, pitch):
    """Orthonormal view rotation. +Y is up and +Z points toward the viewer."""
    y, p = np.radians([yaw, pitch])
    c, s = np.cos(y), np.sin(y)
    a, b = np.cos(p), np.sin(p)
    return np.array([[c, 0, s], [b * s, a, -b * c], [-a * s, b, a * c]])


def framing(clip):
    """A fixed camera for the entire action, wide enough for a dropped gun or lance."""
    cameras = [view(y - getattr(clip, "heading", 0.), p) for _, y, p in VIEWS]
    low = np.full((len(VIEWS), 2), np.inf)
    high = -low
    for frame in range(clip.frames):
        points = np.vstack([part[0] for part in clip.parts(frame)])
        for k, cam in enumerate(cameras):
            xy = points @ cam[:2].T
            low[k] = np.minimum(low[k], xy.min(axis=0))
            high[k] = np.maximum(high[k], xy.max(axis=0))
    width = max((high - low).max(), clip.height) * 1.12
    centre = (low + high) / 2
    # The rasterizer puts the ground 93% down its tile.
    return [(cam, [x, y - 0.43 * width, 0], width) for cam, (x, y) in zip(cameras, centre)]


def frames(clip, size, samples):
    cameras = framing(clip)
    font = ImageFont.load_default(size=min(15, size // 18))
    background = (26, 34, 36)
    sheet = Image.new("RGB", (len(VIEWS) * size, size + HEADER), background)
    draw = ImageDraw.Draw(sheet)
    same_pose = getattr(clip, "same_pose", None)
    for k in range(clip.frames):
        # A long idle can hold one pose for seconds. Retain only the last image, and
        # always redraw the counter and clock, even when the visible surfaces match.
        draw.rectangle((0, 0, sheet.width - 1, HEADER - 1), fill=background)
        reuse = k and same_pose is not None and same_pose(k)
        if not reuse:
            parts = clip.parts(k)
        for i, (cam, centre, span) in enumerate(cameras):
            x = i * size
            if not reuse:
                scene = [(p @ cam.T - centre, *maps) for p, *maps in parts]
                level = getattr(clip, "ground", False) if VIEWS[i][2] == 0 else None
                tile = raster.raster(scene, 0, size, span, 1, ss=samples, back=BACKGROUND,
                                     ground=-centre[1] if level else None, water=level == "water")
                sheet.paste(tile, (x, HEADER))
            label = (f"{clip.role.capitalize()}   {k + 1}/{clip.frames}", f"{k / clip.fps:.2f} s", " ")[i]
            draw.text((x + 12, 12), label, font=font, fill=(248, 226, 151))
            draw.text((x + size - 12, 12), VIEWS[i][0], anchor="ra", font=font, fill=(230, 235, 230))
            if i:
                draw.line((x, 0, x, size + HEADER), fill=(40, 50, 49))
        yield sheet.tobytes()


def record(clips, folder, size, samples):
    exe = shutil.which("ffmpeg")
    if not exe:
        raise ValueError("install ffmpeg on PATH to render a video, or omit --videos for the review pictures")
    path = folder / "review/motion.mp4"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".partial.mp4")
    if not clips or any(c.frames < 1 or not 0 < c.fps <= 240 for c in clips):
        raise ValueError("choose a nonempty clip with valid timing")
    fps = max(clip.fps for clip in clips)
    command = [exe, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{size * len(VIEWS)}x{size + HEADER}", "-r", str(fps), "-i", "-", "-an", "-c:v",
               "libx264", "-threads", "2", "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(temp)]
    try:
        with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
            for clip in clips:
                print(f"{clip.role}   {clip.frames} frames at {clip.fps:g} fps", flush=True)
                for k, frame in enumerate(frames(clip, size, samples)):
                    # Preserve every frame of a slower action for its original duration.
                    copies = round((k + 1) * fps / clip.fps) - round(k * fps / clip.fps)
                    for _ in range(copies):
                        encoder.stdin.write(frame)
                if clip.role == "death":
                    for _ in range(round(0.65 * fps)):
                        encoder.stdin.write(frame)
        if encoder.returncode:
            raise ValueError("ffmpeg failed to write the preview. Check space and libx264 support")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    print(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("kind", choices=("rifleman", "cavalry"))
    parser.add_argument("unit", type=Path, help="build folder containing for_mod")
    parser.add_argument("--roles", choices=ROLES, nargs="+", default=ROLES)
    parser.add_argument("--size", type=int, default=320, help="even tile size from 200 to 640 pixels")
    parser.add_argument("--samples", type=int, choices=(1, 2), default=2, help="supersampling along each axis")
    args = parser.parse_args()
    if args.size % 2 or not 200 <= args.size <= 640:
        parser.error("--size must be even and between 200 and 640")
    if args.kind == "cavalry":
        from cavalry.preview import clips
    else:
        clips = rifle_clips
    poses = {pose.role: pose for pose in clips(args.unit)}
    record([poses[role] for role in args.roles], args.unit, args.size, args.samples)


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError) as error:
        sys.exit(f"Review video failed. Check the build folder and the exported files. {error}")
