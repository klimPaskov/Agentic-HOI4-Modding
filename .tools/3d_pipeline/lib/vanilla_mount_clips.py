"""The game's own cavalry horse clips on a kit-rigged mount, without Blender.

Vanilla cavalry plays the horse's `cavalry_idle` and `cavalry_move` in every state (the attack and defend states play the idle, the rider
acts on the saddle), and the rider has its own seated clips. The game's horse skeleton (`HorseSpineEnd`, `HorseBackLeftUp`, ...) pairs bone
for bone with the kit's quadruped skeleton (`Pelvis`, `Rear_Left_Upper`, ...), so the clips can be moved onto a kit mount by the same
maths as `lib/clip_transfer.py`, on the `.mesh` and `.anim` data:

1. Each paired bone's turn from its own bind pose in the world, `D = R_now R_bind^-1`, is put on the target bone's bind rotation in the
   world. A target bone with no source (an ear, an extra tail joint) follows its parent. Both skeletons face -Z with the left side on +X,
   so no frame change is needed (`check_frames` refuses a pair that does not).
2. The target's pelvis takes the game's body bob and sway (the world offset of `HorseSpineEnd`), scaled by the ratio of the two heights.
   Every other joint keeps the target's own bind translation, so bone lengths and stance stay the mount's.
3. Tail joints take only `TAIL_SHARE` of the game's turn: the kit's Smart Mesh tail hair is skinned partly to the hind cannon bone, and the
   game's full swish tears it into a flat sheet.

Measured on a total conversion mod's horse (2026-12-19): the saddle's height, pitch and roll over the walk match the game's to 0.01 of the
height and 0.1 degree, so a rider seated for the game's horse sits right.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional

import numpy as np

from . import pdx_binary
from . import pdx_deform as pd
from . import pdx_write
from .clip_transfer import matrix_to_quat

TAIL_SHARE = 0.15

# The game's cavalry horse and camel clips by the name the game gives them in animation.asset.
GAME_CLIPS = {
    "horse": {"idle": "cavalry_horse_idle.anim", "walk": "cavalry_horse_walk.anim", "charge": "cavalry_horse_charge.anim",
              "charge_2": "cavalry_horse_charge_2.anim", "idle_forward": "cavalry_horse_idle_forward.anim"},
    "camel": {"idle": "cavalry_camel_idle.anim", "walk": "cavalry_camel_walk.anim", "charge": "cavalry_camel_charge.anim",
              "charge_2": "cavalry_camel_charge_2.anim"},
}
GAME_MESH = {"horse": "cavalry_horse.mesh", "camel": "cavalry_camel.mesh"}


class MountClipError(RuntimeError):
    pass


def horse_bone_map() -> Dict[str, str]:
    """The game's horse bone -> the kit quadruped's bone."""

    names = {"HorseSpineEnd": "Pelvis", "HorseSpineMiddle": "Spine", "HorseSpineTop": "Chest", "HorseNeckBase": "Neck_01",
             "HorseNeckMiddle": "Neck_02", "HorseHead": "Head", "HorseTailTop": "Tail_01", "HorseTailMiddle": "Tail_02",
             "HorseTailTip": "Tail_03", "Saddle_Node": "Saddle_Node"}
    for game_end, kit_end in (("Back", "Rear"), ("Front", "Front")):
        for side in ("Left", "Right"):
            for game_joint, kit_joint in (("Up", "Upper"), ("Down", "Lower"), ("Knee", "Cannon"), ("Heel", "Hoof")):
                names[f"Horse{game_end}{side}{game_joint}"] = f"{kit_end}_{side}_{kit_joint}"
    return names


def bind_worlds(mesh: pd.SkinnedMesh) -> np.ndarray:
    """(B, 4, 4) world matrices of the bind pose."""

    return np.linalg.inv(mesh.inverse_bind)


def clip_worlds(mesh: pd.SkinnedMesh, anim: Optional[pd.Animation]):
    """(F, B, 4, 4) world and local matrices of a clip (the bind pose for None)."""

    frames = 1 if anim is None else max(anim.frames, 1)
    local = np.tile(pd._bind_locals(mesh), (frames, 1, 1, 1))
    if anim is not None:
        for index, name in enumerate(mesh.bones):
            channel = anim.channels.get(name)
            if channel is None:
                continue
            matrix = np.zeros((frames, 4, 4))
            matrix[:, :3, :3] = pd._quaternion_matrices(channel["q"]) * channel["s"][:, None, None]
            matrix[:, :3, 3] = channel["t"]
            matrix[:, 3, 3] = 1.0
            local[:, index] = matrix
    world = np.empty_like(local)
    done: set = set()

    def visit(index: int) -> None:
        if index in done:
            return
        parent = mesh.parents[index]
        if parent >= 0:
            visit(parent)
            world[:, index] = world[:, parent] @ local[:, index]
        else:
            world[:, index] = local[:, index]
        done.add(index)

    for index in range(len(mesh.bones)):
        visit(index)
    return world, local


def check_frames(mesh: pd.SkinnedMesh, head: str, tail: str, left_leg: str) -> None:
    """Both skeletons face -Z with the left side on +X, or the clips would turn the mount the wrong way."""

    world = bind_worlds(mesh)
    point = lambda name: world[mesh.bones.index(name)][:3, 3]
    if point(head)[2] >= point(tail)[2]:
        raise MountClipError(f"the head ({head}) is not on -Z of the tail ({tail}): turn the mount to face -Z first")
    if point(left_leg)[0] <= 0:
        raise MountClipError(f"{left_leg} is not on +X: the mount's left side must be +X")


def scale_rotation(turns: np.ndarray, share: float) -> np.ndarray:
    """Each (3, 3) rotation turned by `share` of its angle about its own axis."""

    out = np.empty_like(turns)
    for frame in range(len(turns)):
        q = np.asarray(matrix_to_quat(turns[frame]), float)
        q = q / np.linalg.norm(q)
        if q[3] < 0:
            q = -q
        angle = 2.0 * np.arccos(np.clip(q[3], -1.0, 1.0))
        s = np.sin(angle / 2.0)
        axis = q[:3] / s if s > 1e-9 else np.array([0.0, 0.0, 1.0])
        a = angle * share
        c, sn = np.cos(a), np.sin(a)
        x, y, z = axis
        out[frame] = [[c + x * x * (1 - c), x * y * (1 - c) - z * sn, x * z * (1 - c) + y * sn],
                      [y * x * (1 - c) + z * sn, c + y * y * (1 - c), y * z * (1 - c) - x * sn],
                      [z * x * (1 - c) - y * sn, z * y * (1 - c) + x * sn, c + z * z * (1 - c)]]
    return out


def retarget(source: pd.SkinnedMesh, target: pd.SkinnedMesh, anim: pd.Animation, bone_map: Dict[str, str], body_bone: str = "HorseSpineEnd",
             pelvis: str = "Pelvis", tail_share: float = TAIL_SHARE) -> pd.Animation:
    """The source clip as a clip of the target skeleton, local rotations and translations for every target bone."""

    source_world, _ = clip_worlds(source, anim)
    source_bind = bind_worlds(source)
    target_bind = bind_worlds(target)
    target_local = pd._bind_locals(target)
    reverse = {kit: game for game, kit in bone_map.items() if game in source.bones}
    frames = anim.frames
    scale = target.height / max(source.height, 1e-9)
    order, seen = [], set()

    def visit(index: int) -> None:
        if index in seen:
            return
        if target.parents[index] >= 0:
            visit(target.parents[index])
        seen.add(index)
        order.append(index)

    for index in range(len(target.bones)):
        visit(index)
    world = np.zeros((frames, len(target.bones), 4, 4))
    local = np.zeros_like(world)
    for index in order:
        name = target.bones[index]
        parent = target.parents[index]
        parent_rotation = world[:, parent, :3, :3] if parent >= 0 else np.tile(np.eye(3), (frames, 1, 1))
        rest = target_bind[index, :3, :3]
        if name in reverse and parent >= 0:
            j = source.bones.index(reverse[name])
            turn = source_world[:, j, :3, :3] @ np.linalg.inv(source_bind[j, :3, :3])
            if name.startswith("Tail"):
                turn = scale_rotation(turn, tail_share)
            rotation = np.linalg.inv(parent_rotation) @ (turn @ rest)
        else:
            rotation = np.tile(target_local[index, :3, :3], (frames, 1, 1))
        shift = np.tile(target_local[index, :3, 3], (frames, 1))
        if name == pelvis and body_bone in source.bones:
            j = source.bones.index(body_bone)
            offset = (source_world[:, j, :3, 3] - source_bind[j, :3, 3]) * scale
            shift = shift + np.einsum("fij,fj->fi", np.linalg.inv(parent_rotation), offset)
        local[:, index, :3, :3] = rotation
        local[:, index, :3, 3] = shift
        local[:, index, 3, 3] = 1.0
        world[:, index] = world[:, parent] @ local[:, index] if parent >= 0 else local[:, index]
    channels = {}
    for index, name in enumerate(target.bones):
        q = np.array([matrix_to_quat(local[f, index, :3, :3]) for f in range(frames)], float)
        channels[name] = {"t": local[:, index, :3, 3], "q": q, "s": np.ones(frames)}
    return pd.Animation(fps=anim.fps, frames=frames, channels=channels)


def write_anim(path: Path, template: Path, anim: pd.Animation) -> None:
    """A `.anim` with the template's skeleton block and the clip's samples. Every joint of the template is keyed (`tqs`)."""

    root = pdx_binary.read(template)
    info = root.child("info")
    if info is None or root.child("samples") is None:
        raise MountClipError(f"{template} is not an .anim file")
    joints = [joint for joint in info.children]
    info.properties["sa"] = [int(anim.frames)]
    info.properties["fps"] = [30.0 if abs(anim.fps - 30.0) < 1.0 else float(anim.fps)]  # UNIT-ANIM-FPS: vanilla clips run at 30.0 to 30.6
    samples = {"t": [], "q": [], "s": []}
    for joint in joints:
        joint.properties["sa"] = ["tqs"]
    for frame in range(anim.frames):
        for joint in joints:
            channel = anim.channels.get(joint.name)
            if channel is None:
                raise MountClipError(f"the clip has no joint {joint.name}")
            samples["s"].append(float(channel["s"][frame]))
            samples["q"].extend(float(v) for v in channel["q"][frame])
            samples["t"].extend(float(v) for v in channel["t"][frame])
    node = root.child("samples")
    node.properties["t"], node.properties["q"], node.properties["s"] = samples["t"], samples["q"], samples["s"]
    pdx_write.write(path, root)
