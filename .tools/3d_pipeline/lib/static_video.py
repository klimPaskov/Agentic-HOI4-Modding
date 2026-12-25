"""Review a rigid export from the actual PDX mesh, material streams and animation keys."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from armed import raster
from lib import pdx_binary, pdx_deform, static_kinds
from preview_mobile import MIRROR, record


def surfaces(path: Path, mesh, track_speed: float):
    """Match load_mesh stream order. Skip collision and keep the tank tread on its own scrolling map."""

    offset = 0
    for shape in pdx_binary.read(path).child("object").children:
        for node in shape.children:
            if node.name != "mesh":
                continue
            start = offset
            offset += len(node.properties["p"]) // 3
            if mesh.collision[start]:
                continue
            material = node.child("material").properties
            diffuse = material["diff"][0]
            speed = track_speed if Path(diffuse).name == f"{path.stem}_tracks_diffuse.dds" else 0
            uv = np.asarray(node.properties["u0"]).reshape(-1, 2)
            triangles = np.asarray(node.properties["tri"]).reshape(-1, 3)
            vertices = slice(start, offset)
            points = mesh.positions[vertices] * MIRROR
            winding = raster.winding(points - points.mean(0), triangles)
            with Image.open(path.with_name(diffuse)) as image:
                yield vertices, triangles, uv, raster.shrink(image, 1024), winding, speed


class Pose:
    def __init__(self, path, mesh, maps, ground=True):
        self.role = path.stem.rsplit("_", 1)[-1]
        self.ground = ground
        self.mesh, self.maps = mesh, maps
        anim = pdx_deform.load_anim(path)
        self.frames, self.fps = anim.frames, anim.fps
        self.height = np.ptp(mesh.positions[~mesh.collision, 1])
        self.matrices = pdx_deform.skinning_matrices(mesh, anim)
        # A stock idle can start diagonally even though the driving and firing
        # clips face forwards. Aim the cameras at the chassis once per action.
        visible = (~mesh.collision[:, None]) & (mesh.weights > 0) & (mesh.joints >= 0)
        root = np.bincount(mesh.joints[visible], weights=mesh.weights[visible]).argmax()
        start = self.matrices[0, root]
        self.heading = np.degrees(np.arctan2(-start[0, 2], start[2, 2]))
        # A long tank idle may animate only unweighted bones. A second shows the complete static pose.
        self.active = np.unique(mesh.joints[(mesh.weights > 0) & (~mesh.collision[:, None])])
        self.scrolling = self.role == "move" and any(part[-1] for part in maps)
        if self.role == "idle" and np.allclose(self.matrices[:, self.active], self.matrices[0, self.active], atol=1e-5):
            self.frames = min(self.frames, round(self.fps))

    def same_pose(self, frame):
        """Only reuse pixels for an exact match, including any scrolling material."""
        return frame > 0 and not self.scrolling and np.array_equal(
            self.matrices[frame, self.active], self.matrices[frame - 1, self.active])

    def parts(self, frame):
        positions = pdx_deform.skin(self.mesh, self.matrices[frame]) * MIRROR
        seconds = frame / self.fps if self.role == "move" else 0
        return [(positions[verts], tris, uv + [0, seconds * speed] if speed and seconds else uv, texture, winding)
                for verts, tris, uv, texture, winding, speed in self.maps]


def video(path: Path, folder: Path, contract: dict):
    mesh = pdx_deform.load_mesh(path)
    speed = static_kinds.tread_scroll(path.parent, contract)
    maps = list(surfaces(path, mesh, speed))
    ground = "water" if contract.get("waterline") else True
    clips = [Pose(path.with_name(f"{path.stem}_{role}.anim"), mesh, maps, ground) for role in contract["clips"]]
    record(clips, folder, 320, 2)
