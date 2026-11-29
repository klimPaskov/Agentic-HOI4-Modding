"""The waist untwist on an exported clip (TRIPO-WAIST-TWIST): the lowest spine bone turned back about the world up axis, per frame, by how far the
chest's twist against the standing feet goes past the role's limit.

No Blender: it reads and writes the exported `.mesh` and `.anim` with `pdx_deform`, as the game does, and judges the twist as the check does
(`tripo_pose.stance_twist`).

`tripo/prepare_tripo_unit.py` already untwists the clips in Blender, to vanilla's worst for the role. It reads the stance on the Blender
rig at the clip's own frames, and the exported clip is read again by the check, on the skin the game loads, after the eases, the fit and the
resample to 30 frames a second. The two readings differ in which frames count as standing and by how much the shoulders sit against the feet:
the Beast of Umbravel's defend read 38.3 degrees in Blender and 56.0 in the export (limit 47.9, 2026-11-29). So the export is judged again
here and the excess turned back from the export's own reading, so what the check reads is what the rule turned back.

One bone turns, the lowest spine bone (the ancestor of the upper arms whose parent is the pelvis): everything above it follows, so the shoulder
line turns by the whole excess about the vertical and nothing below the waist moves. The turn is the excess over `TARGET_SHARE` of the limit
(not over the limit: the turn is rounded by the quaternion and the clips are later grounded and eased, so it keeps a margin), frame by frame,
so it is as smooth as the twist track itself (frames where a foot lifts take the excess of the frames around them, `tripo_pose.untwist_excess`).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

from . import pdx_deform, pdx_motion, tripo_pose

TARGET_SHARE = 0.92  # the twist is brought to this share of the role's limit


@dataclass
class UntwistResult:
    changed: bool
    note: str = ""
    bone: str = ""
    frames: int = 0
    largest_turn: float = 0.0
    twist_before: float = 0.0
    twist_after: float = 0.0


def waist_bone(mesh: pdx_deform.SkinnedMesh, pelvis: int) -> int:
    """The lowest spine bone: the ancestor of the left upper arm whose parent is `pelvis`, or -1."""

    left, _right = tripo_pose.shoulder_joints(mesh)
    if left < 0 or pelvis < 0:
        return -1
    joint = left
    while joint >= 0 and mesh.parents[joint] != pelvis:
        joint = mesh.parents[joint]
    return joint


def _unit_rotation(matrices: np.ndarray) -> np.ndarray:
    """The rotation of (..., 3, 3) matrices that may carry a scale: each column made a unit vector."""

    return matrices / np.maximum(np.linalg.norm(matrices, axis=-2, keepdims=True), 1e-12)


def _about_up(degrees: np.ndarray) -> np.ndarray:
    """(F, 3, 3) rotations about the +Y (up) axis, counter-clockwise seen from above by `degrees`."""

    radians = np.radians(np.asarray(degrees, float))
    c, s = np.cos(radians), np.sin(radians)
    out = np.zeros((len(radians), 3, 3))
    out[:, 0, 0], out[:, 0, 2] = c, s
    out[:, 1, 1] = 1.0
    out[:, 2, 0], out[:, 2, 2] = -s, c
    return out


def _quaternions(rotations: np.ndarray, like: np.ndarray) -> np.ndarray:
    """x, y, z, w of (F, 3, 3) rotations, each signed as the same frame of `like` is."""

    out = np.array([tripo_pose._quaternion_from_matrix(m) for m in rotations], float)
    out /= np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-12)
    flip = np.einsum("fi,fi->f", out, like) < 0.0
    out[flip] = -out[flip]
    return out


def untwist_clip(mesh_path: Path, anim_path: Path, out_path: Path, role: str, share: float = TARGET_SHARE) -> UntwistResult:
    """Write `out_path`: `anim_path` with the waist turned back wherever the chest's twist against the feet is past `share` of the role's limit."""

    data = bytearray(Path(anim_path).read_bytes())

    def done(result: UntwistResult) -> UntwistResult:
        Path(out_path).write_bytes(bytes(data))
        return result

    limit = tripo_pose.WAIST_TWIST_LIMITS.get(role)
    mesh = pdx_deform.load_mesh(mesh_path)
    anim = pdx_deform.load_anim(anim_path)
    if limit is None:
        return done(UntwistResult(False, note="no limit for this role"))
    twist = tripo_pose.stance_twist(mesh, anim)
    if twist is None or not len(twist) or np.all(np.isnan(twist)):
        return done(UntwistResult(False, note="the feet never stand"))
    before = float(np.nanmax(np.abs(twist)))
    excess = tripo_pose.untwist_excess(twist, limit * share)
    if not np.any(excess):
        return done(UntwistResult(False, note="under the limit", twist_before=before, twist_after=before))
    legs = pdx_motion.find_legs(mesh)
    bone = waist_bone(mesh, legs.pelvis)
    name = mesh.bones[bone] if bone >= 0 else ""
    info = tripo_pose.read(anim_path).child("info")
    keyed = [joint.name for joint in info.children if "q" in str((joint.properties.get("sa") or [""])[0])]
    if bone < 0 or name not in keyed or name not in anim.channels or mesh.parents[bone] < 0:
        return done(UntwistResult(False, note="no waist bone to turn", twist_before=before, twist_after=before))

    matrices = pdx_deform.skinning_matrices(mesh, anim)
    world = matrices @ np.linalg.inv(mesh.inverse_bind)[None]
    waist = _unit_rotation(world[:, bone, :3, :3])
    parent = _unit_rotation(world[:, mesh.parents[bone], :3, :3])
    original = np.asarray(anim.channels[name]["q"], float)
    best: Optional[tuple] = None
    for sign in (1.0, -1.0):  # the exported axes may be a mirror image of the scene's: take the turn that brings the twist down
        local = np.einsum("fji,fjk->fik", parent, _about_up(sign * excess) @ waist)
        track = original.copy()
        turned = np.nonzero(excess)[0]
        track[turned] = _quaternions(local[turned], original[turned])
        channels = {key: dict(channel) for key, channel in anim.channels.items()}
        channels[name]["q"] = track
        result = pdx_deform.Animation(anim.fps, anim.frames, channels)
        after = tripo_pose.stance_twist(mesh, result)
        worst = float(np.nanmax(np.abs(after))) if after is not None and not np.all(np.isnan(after)) else before
        if best is None or worst < best[0]:
            best = (worst, result)
    worst, result = best
    if worst >= before - 1e-6:
        return done(UntwistResult(False, note="turning the waist does not lower the twist", twist_before=before, twist_after=before))
    weights = (excess != 0.0).astype(float)
    tripo_pose._write_rotations(data, keyed, [name], result, weights)
    return done(UntwistResult(True, bone=name, frames=int(weights.sum()), largest_turn=round(float(np.abs(excess).max()), 1),
                              twist_before=round(before, 1), twist_after=round(worst, 1)))
