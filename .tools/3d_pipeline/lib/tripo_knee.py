"""Knees turned back toward the toes on an exported clip (`"knees_forward": [role, ...]` in a job's `tripo` block). No Blender.

UNIT-ANIM-KNEE (`check_unit_files.py`, `lib/pdx_motion.knee_report`) fails a clip whose knee bends backward past `KNEE_TOLERANCE` of the
leg's length. `tripo/clip_transfer.py` copies a donor's world turns, so on a rig whose shins are aimed differently a knee can bend back: the
ZIN devil's `hit_to_head` death bent his left knee back 6% for three frames (runs devil_g and devil_h, 2026-11-29), and the staging stopped.

The repair keeps the leg's two ends and swings the knee round them:

1. Per frame and leg, the knee's bend toward the pelvis's forward is measured as the check measures it. Where it bends back past
   `TARGET` of the leg's length (under the rule's limit, so a resampled export stays clear), the angle about the line from the hip to the
   ankle that brings the bend to `TARGET` is found. It is the smallest such swing, so a knee bent back a little goes sideways, not round
   to the front.
2. The swing is eased over `EASE_FRAMES` on each side (each frame takes the largest neighbouring swing, scaled down with the distance),
   so the knee does not snap.
3. The thigh turns about that line through the hip by the swing. The ankle lies on the line, so it stays where it was, and the foot's
   world rotation is set back to the clip's own, so the sole keeps its place on the ground.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List

import numpy as np

from . import pdx_deform, pdx_motion, tripo_pose
from .pdx_binary import read
from .tripo_guard import _set_world

TARGET = 0.03  # of the leg's length: what a swung knee bends back at most (the rule's limit is pdx_motion.KNEE_TOLERANCE, 0.05)
EASE_FRAMES = 3


def _bends(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, legs: pdx_motion.LegSet):
    """Per frame and leg: (bend as a share of the leg's length, hip, ankle, offset, facing), or None where the check does not judge it."""

    matrices = pdx_deform.skinning_matrices(mesh, anim)
    bind = np.linalg.inv(mesh.inverse_bind)
    posed = (matrices @ bind[None])[:, :, :3, 3]
    out = []
    for frame in range(posed.shape[0]):
        forward = matrices[frame, legs.pelvis, :3, :3] @ legs.forward
        row = []
        for leg in legs.legs:
            hip, knee, ankle = posed[frame, leg.hip], posed[frame, leg.knee], posed[frame, leg.ankle]
            offset = pdx_motion._knee_offset(hip, knee, ankle)
            axis = (ankle - hip) / max(np.linalg.norm(ankle - hip), 1e-9)
            facing = forward - axis * float(forward @ axis)
            if np.linalg.norm(offset) < pdx_motion.BENT_SHARE * leg.length or np.linalg.norm(facing) < pdx_motion.FORWARD_MIN:
                row.append(None)
                continue
            facing = facing / np.linalg.norm(facing)
            row.append((float(offset @ facing) / leg.length, hip, ankle, offset, facing))
        out.append(row)
    return out


def _swing(offset: np.ndarray, facing: np.ndarray, axis: np.ndarray, length: float, target: float) -> float:
    """The smallest turn (radians, about `axis`) that brings the offset's part along `facing` to `-target * length`."""

    side = np.cross(axis, facing)
    radius = float(np.linalg.norm(offset))
    angle = np.arctan2(float(offset @ side), float(offset @ facing))  # 0 when the knee points along facing
    limit = np.arccos(np.clip(-target * length / max(radius, 1e-9), -1.0, 1.0))  # the bend is -target*length at +-limit
    if abs(angle) <= limit:
        return 0.0
    goal = limit if angle > 0 else -limit
    return float(goal - angle)


def knees_forward(mesh_path: Path, anim_path: Path, target: float = TARGET) -> Dict[str, object]:
    """Turn the clip's backward knees toward the toes (see the module text), in place."""

    mesh = pdx_deform.load_mesh(mesh_path)
    anim = pdx_deform.load_anim(anim_path)
    legs = pdx_motion.find_legs(mesh)
    if not legs.biped or legs.forward is None or legs.pelvis < 0:
        return {"changed": False, "note": "not a two-legged rig"}
    before = pdx_motion.knee_report(mesh, anim, legs, pdx_motion.KNEE_TOLERANCE)
    bends = _bends(mesh, anim, legs)
    swings = np.zeros((anim.frames, len(legs.legs)))
    axes = np.zeros((anim.frames, len(legs.legs), 3))
    for frame, row in enumerate(bends):
        for index, (leg, item) in enumerate(zip(legs.legs, row)):
            if item is None or item[0] >= -target:
                continue
            _bend, hip, ankle, offset, facing = item
            axis = (ankle - hip) / max(np.linalg.norm(ankle - hip), 1e-9)
            swings[frame, index] = _swing(offset, facing, axis, leg.length, target)
    if not np.any(swings):
        return {"changed": False, "worst_bend": round(before.worst_bend, 4)}
    eased = swings.copy()
    for frame in range(anim.frames):
        for step in range(1, EASE_FRAMES + 1):
            share = 1.0 - step / (EASE_FRAMES + 1)
            for other in (frame - step, frame + step):
                if 0 <= other < anim.frames:
                    bigger = np.abs(swings[other]) * share > np.abs(eased[frame])
                    eased[frame] = np.where(bigger, swings[other] * share, eased[frame])
    channels = {name: {key: value.copy() for key, value in channel.items()} for name, channel in anim.channels.items()}
    matrices = pdx_deform.skinning_matrices(mesh, anim)
    bind = np.linalg.inv(mesh.inverse_bind)
    posed = (matrices @ bind[None])[:, :, :3, 3]
    changed: List[str] = []
    for index, leg in enumerate(legs.legs):
        if not np.any(eased[:, index]):
            continue
        thigh, foot = mesh.bones[leg.hip], mesh.bones[leg.ankle]
        changed += [thigh, foot]
        for frame in np.nonzero(eased[:, index])[0]:
            axis = posed[frame, leg.ankle] - posed[frame, leg.hip]
            axis = axis / max(np.linalg.norm(axis), 1e-9)
            rotations, _positions = tripo_pose._world_rotations(mesh, pdx_deform.Animation(anim.fps, anim.frames, channels))
            foot_world = rotations[frame, leg.ankle].copy()
            _set_world(channels, mesh, thigh, int(frame), tripo_pose._axis_angle(axis, float(np.degrees(eased[frame, index]))) @ rotations[frame, leg.hip], rotations)
            rotations, _positions = tripo_pose._world_rotations(mesh, pdx_deform.Animation(anim.fps, anim.frames, channels))
            _set_world(channels, mesh, foot, int(frame), foot_world, rotations)
    info = read(anim_path).child("info")
    keyed = [joint.name for joint in info.children if "q" in str((joint.properties.get("sa") or [""])[0])]
    missing = [name for name in changed if name not in keyed]
    if missing:
        return {"changed": False, "note": f"the clip keys no rotation for {sorted(set(missing))}"}
    result = pdx_deform.Animation(anim.fps, anim.frames, channels)
    data = bytearray(Path(anim_path).read_bytes())
    tripo_pose._write_rotations(data, keyed, sorted(set(changed)), result, np.ones(anim.frames))
    Path(anim_path).write_bytes(bytes(data))
    after = pdx_motion.knee_report(mesh, result, legs, pdx_motion.KNEE_TOLERANCE)
    return {"changed": True, "joints": sorted(set(changed)), "frames": int(np.count_nonzero(np.any(eased, axis=1))),
            "largest_swing_degrees": round(float(np.degrees(np.abs(eased).max())), 1),
            "worst_bend": [round(before.worst_bend, 4), round(after.worst_bend, 4)],
            "backward_frames": [before.backward_frames, after.backward_frames]}
