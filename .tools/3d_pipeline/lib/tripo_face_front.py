"""A clip whose chest keeps facing the unit's front (`"face_front": [role, ...]` in a job's `tripo` block). No Blender.

Wide wings hang from the chest. When a clip turns the body about the up axis, a spread wing swings round in front of the body and hides it
from the side. Tripo's free `look_around` idle turns a total conversion mod's devil's hips up to 30 degrees in the middle of the clip, and with wings about
2.8 times his body in span the near wing then hid 38.7% of his limbs and head from the left review camera (TRIPO-WING-FRONT, run devil_g,
2026-11-29), while the front and map views lost at most 1.4%. So the route can keep the chest facing front on the exported clip:

1. Per frame, the chest's (`CHEST`) heading about the world's up axis against its rest heading is measured.
2. The bones between the hips and the chest (`SPINE`) turn back by that heading about the world's up axis, split evenly, so the chest and
   everything it carries (the wings, the arms, the neck and the head) face front. The hips and the legs keep the clip's own stance, and the
   neck and the head keep their own turn on the chest, so a look around still turns the head.

On the devil's idle the side cover went from 38.7% to 0 in every frame. Taking the turn out at the hips instead spins planted feet on the
ground, and on the devil's move and retreat it did not help: there the spread wing itself lies before the body at that span.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict

import numpy as np

from . import pdx_deform, tripo_pose
from .pdx_binary import read
from .tripo_guard import _set_world, _unit

CHEST = "Spine02"
SPINE = ("Spine", "Spine01")
FORWARD = np.array([0.0, 0.0, 1.0])  # a .mesh file's unit faces +z, y up


def headings(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, bone: str) -> np.ndarray:
    """Per frame, the bone's turn about the world's up axis against its rest pose (degrees, wrapped to -180..180)."""

    index = mesh.bones.index(bone)
    bind = np.linalg.inv(mesh.inverse_bind[index])[:3, :3]
    rotations, _positions = tripo_pose._world_rotations(mesh, anim)
    out = []
    for frame in range(anim.frames):
        facing = rotations[frame, index] @ np.linalg.inv(bind) @ FORWARD
        out.append(np.degrees(np.arctan2(facing[0], facing[2])))
    return (np.array(out) + 180.0) % 360.0 - 180.0


def face_front(mesh_path: Path, anim_path: Path, role: str = "") -> Dict[str, object]:
    """Keep the clip's chest facing front (see the module text), in place. With `role`, the waist is then held within TRIPO-WAIST-TWIST's
    limit for that role (`tripo_look_back.hold_waist`): a gait whose feet turn with the hips stands wrung once the chest faces front, and
    the devil's `swagger` move read 38 degrees against the move's limit of 23 (run devil_h, 2026-11-29)."""

    mesh = pdx_deform.load_mesh(mesh_path)
    anim = pdx_deform.load_anim(anim_path)
    info = read(anim_path).child("info")
    keyed = [joint.name for joint in info.children if "q" in str((joint.properties.get("sa") or [""])[0])]
    spine = [name for name in SPINE if name in mesh.bones and name in keyed]
    if CHEST not in mesh.bones or not spine:
        return {"changed": False, "note": "the rig lacks the kit's chest or spine bones"}
    before = headings(mesh, anim, CHEST)
    channels = {name: {key: value.copy() for key, value in channel.items()} for name, channel in anim.channels.items()}
    up = np.array([0.0, 1.0, 0.0])
    for frame in range(anim.frames):
        for name in spine:
            rotations, _positions = tripo_pose._world_rotations(mesh, pdx_deform.Animation(anim.fps, anim.frames, channels))
            index = mesh.bones.index(name)
            _set_world(channels, mesh, name, frame, tripo_pose._axis_angle(_unit(up), -float(before[frame]) / len(spine)) @ rotations[frame, index], rotations)
    held = {}
    if role:
        from .tripo_look_back import hold_waist

        held = hold_waist(mesh, anim, channels, keyed, role)
    result = pdx_deform.Animation(anim.fps, anim.frames, channels)
    data = bytearray(Path(anim_path).read_bytes())
    tripo_pose._write_rotations(data, keyed, spine, result, np.ones(anim.frames))
    Path(anim_path).write_bytes(bytes(data))
    after = headings(mesh, result, CHEST)
    out = {"changed": True, "joints": spine, "chest_turn_before": round(float(np.abs(before).max()), 1),
           "chest_turn_after": round(float(np.abs(after).max()), 1)}
    if held:
        out["waist"] = held
    return out
