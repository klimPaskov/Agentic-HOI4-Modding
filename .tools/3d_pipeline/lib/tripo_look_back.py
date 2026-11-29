"""A retreat that looks back over the shoulder (`"retreat_pose": "look_back"` in a job's `tripo` block). No Blender.

A fresh review of the demon (run demon_f, 2026-11-19) read its retreat at game size as its move: both run in place with the same outline,
and "nothing reads as fleeing (no turn, no look back)". A unit's clips play in place and the game turns the whole entity toward where it
goes, so a turn of the body inside the clip is all that can say "running away". The route turns the upper body and the head back toward
the side the unit flees from, by rule, on the exported clip:

1. Each of `TURN` (the chest, the neck, the head) turns about the world's up axis by its share of `LOOK_BACK` degrees, the chest least
   and the head most, so the face looks back over the left shoulder. Each bone takes the turn in the world, applied from the chest
   out, so a child carries its parent's share and adds its own.
2. The turn is blended in by a weight that rises over the first `RAMP_SHARE` of the clip, holds, and falls over the last, so the clip
   starts and ends on its own first pose and its loop does not pop. The legs and the hips keep the clip's own stride.
3. Where both feet stand and the turned chest wrings the waist past TRIPO-WAIST-TWIST's retreat limit, the spine below the chest turns back
   (`hold_waist`), the prepare stage's untwist rule applied once more after the turn.

The wings follow the chest's turn, folded along the back by the retreat's wing rule (lib/tripo_chains.WING_ROLES). The turn comes after the
wings are baked, so a turn toward the designer camera's side swings the near wing across the head. On the ZIN devil (run devil_f,
2026-11-28, wings about 2.8 times his body in span) the look over the left shoulder hid all of his head and 47% of his body from the
designer camera in the middle of the retreat, while the review views, which measure the clip before the turn, saw nothing. So for a rig
with wing chains (`Wing` bones) the rule turns over the shoulder whose wing then hides less of the head from the designer camera
(`DESIGNER_DIRECTION`), the left one when both are clear. Over the right shoulder the devil's head stays clear and the wings hide 7% of
his body at most.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict

import numpy as np

from . import designer_preview, pdx_deform, tripo_chains, tripo_pose
from .pdx_binary import read
from .tripo_guard import _set_world, _unit

# Degrees the face turns back from the unit's front, over the chest, the neck and the head together. The chest takes the least (5%): its share is a
# twist of the shoulders against the standing feet (TRIPO-WAIST-TWIST), 22.5 degrees at the old 25% on the demon, where the neck and head turn freely. A look over the shoulder that the
# game camera sees: at 55 degrees down and 60 pixels tall, the head's turn is a few pixels, and the chest's turn widens the shoulders'
# outline. The human neck turns about 80 degrees, the spine adds 20 to 30.
LOOK_BACK = 90.0
TURN = (("Spine02", 0.05), ("neck", 0.35), ("Head", 0.6))
RAMP_SHARE = 0.3
WING_PREFIX = "Wing"  # lib/tripo_chains.REGION_PREFIX["wings"]
HEAD_BONES = ("Head", "neck", "HeadTop_End")
COVER_STEP = 2  # frames between the head-cover measures of the wing side choice
WAIST_BONES = ("Spine", "Spine01")  # below the turned chest: what turns back when the look-back wrings the waist (`hold_waist`)


def designer_direction() -> np.ndarray:
    """The direction from the unit toward the designer preview's camera in a `.mesh` file's own frame (y up, the unit facing +z). The
    renderer's views are Blender's, and a `.mesh` file is mirrored in x against Blender's frame, so the camera sits at the mirrored
    azimuth here. Measured on the devil's retreat: only that azimuth reproduced the wing over the head on the rendered preview sheet."""

    azimuth, elevation = (np.radians(value) for value in designer_preview.VIEW)
    return np.array([-np.sin(azimuth) * np.cos(elevation), np.sin(elevation), np.cos(azimuth) * np.cos(elevation)])


def ramp(frames: int) -> np.ndarray:
    t = np.linspace(0.0, 1.0, frames) if frames > 1 else np.zeros(1)
    up = np.clip(t / RAMP_SHARE, 0.0, 1.0)
    down = np.clip((1.0 - t) / RAMP_SHARE, 0.0, 1.0)
    weight = np.minimum(up, down)
    return weight * weight * (3.0 - 2.0 * weight)


def look_back(mesh_path: Path, anim_path: Path) -> Dict[str, object]:
    """Turn the exported retreat's chest, neck and head back over a shoulder (see the module text), in place."""

    mesh = pdx_deform.load_mesh(mesh_path)
    anim = pdx_deform.load_anim(anim_path)
    turned = [(name, share) for name, share in TURN if name in mesh.bones]
    if not any(name == "Head" for name, _share in turned):
        return {"changed": False, "note": "the rig lacks the kit's head bone"}
    weight = ramp(anim.frames)
    side, covers = 1.0, {}
    if any(name.startswith(WING_PREFIX) for name in mesh.bones):
        covers = {sign: head_cover(mesh, anim, turned_channels(mesh, anim, turned, weight, sign * LOOK_BACK), weight) for sign in (1.0, -1.0)}
        side = 1.0 if covers[1.0] <= covers[-1.0] else -1.0
    channels = turned_channels(mesh, anim, turned, weight, side * LOOK_BACK)
    data = bytearray(Path(anim_path).read_bytes())
    info = read(anim_path).child("info")
    keyed = [joint.name for joint in info.children if "q" in str((joint.properties.get("sa") or [""])[0])]
    joints = [name for name, _share in turned if name in keyed]
    tripo_pose._write_rotations(data, keyed, joints, pdx_deform.Animation(anim.fps, anim.frames, channels), (weight > 0).astype(float))
    held = hold_waist(mesh, anim, channels, keyed)
    if held.get("frames_changed"):
        tripo_pose._write_rotations(data, keyed, held["joints"], pdx_deform.Animation(anim.fps, anim.frames, channels), np.ones(anim.frames))
    Path(anim_path).write_bytes(bytes(data))
    result = {"changed": True, "frames": int((weight > 0).sum()), "look_back_degrees": LOOK_BACK, "joints": joints,
              "shoulder": "left" if side > 0 else "right", "waist": held}
    if covers:
        result["designer_head_cover"] = {"left": round(covers[1.0], 3), "right": round(covers[-1.0], 3)}
        if held.get("frames_changed"):
            result["designer_head_cover_after_waist"] = round(head_cover(mesh, anim, channels, weight), 3)
    return result


def hold_waist(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, channels: Dict, keyed, role: str = "retreat") -> Dict[str, object]:
    """Keep the turned clip's waist within TRIPO-WAIST-TWIST's limit for `role`, in place on `channels`.

    The chest's share of the look-back turns the shoulders against the feet, and where both feet stand that reads as a wrung waist. The
    prepare stage untwists each clip to vanilla's worst for its role before the export (`untwist_waist` in tripo/prepare_tripo_unit.py),
    but the look-back comes after it: on the ZIN devil (run devil_g, 2026-11-29) the look over the right shoulder took the one standing frame
    of his run from 25 to 29 degrees (limit 24.5). So when a standing frame passes the limit, the bones below the turned ones (`WAIST_BONES`)
    turn back about the world's up axis by the excess over vanilla's worst retreat, the same rule and target as the prepare stage's untwist:
    frames where a foot does not stand take the excess of the standing frames around them (`tripo_pose.untwist_excess`), split evenly over
    the bones, so the turn back has no step. `lib/tripo_face_front.py` uses the same hold for its role, because its turn of the spine
    comes after the untwist too."""

    limit = tripo_pose.WAIST_TWIST_LIMITS.get(role)
    target = tripo_pose.VANILLA_WAIST_TWIST_DEGREES.get(role)
    bones = [name for name in WAIST_BONES if name in mesh.bones and name in keyed]
    twist = tripo_pose.stance_twist(mesh, pdx_deform.Animation(anim.fps, anim.frames, channels))
    if limit is None or not bones or twist is None or np.all(np.isnan(twist)):
        return {"frames_changed": 0}
    worst = float(np.nanmax(np.abs(twist)))
    if worst <= limit:
        return {"frames_changed": 0, "worst_degrees": round(worst, 1), "limit": limit}
    excess = tripo_pose.untwist_excess(twist, target)
    up = np.array([0.0, 1.0, 0.0])
    for frame in range(anim.frames):
        for name in bones:
            rotations, _positions = tripo_pose._world_rotations(mesh, pdx_deform.Animation(anim.fps, anim.frames, channels))
            index = mesh.bones.index(name)
            # in a .mesh file's frame (mirrored against Blender's) the stance twist grows with a negative turn about +y, so the turn back is
            # positive: measured on the devil, a negative turn back took his 29 degrees to 38.5
            _set_world(channels, mesh, name, frame, tripo_pose._axis_angle(_unit(up), float(excess[frame]) / len(bones)) @ rotations[frame, index], rotations)
    after = tripo_pose.stance_twist(mesh, pdx_deform.Animation(anim.fps, anim.frames, channels))
    return {"frames_changed": int(np.count_nonzero(excess)), "joints": bones, "worst_degrees": round(worst, 1), "limit": limit,
            "target": target, "largest_turn_back": round(float(np.abs(excess).max()), 1),
            "worst_after": round(float(np.nanmax(np.abs(after))), 1)}


def turned_channels(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, turned, weight: np.ndarray, degrees: float) -> Dict:
    """The clip's channels with each of `turned` turned about the world's up axis by its share of `degrees`, blended by `weight`."""

    channels = {name: {key: value.copy() for key, value in channel.items()} for name, channel in anim.channels.items()}
    up = np.array([0.0, 1.0, 0.0])
    for frame in range(anim.frames):
        w = float(weight[frame])
        if w <= 0.0:
            continue
        for name, share in turned:
            rotations, _positions = tripo_pose._world_rotations(mesh, pdx_deform.Animation(anim.fps, anim.frames, channels))
            index = mesh.bones.index(name)
            _set_world(channels, mesh, name, frame, tripo_pose._axis_angle(_unit(up), degrees * share * w) @ rotations[frame, index], rotations)
    return channels


def head_cover(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, channels: Dict, weight: np.ndarray) -> float:
    """The worst share of the head that the wing chains hide from the designer camera over the turned frames
    (lib/tripo_chains.front_cover_share, every `COVER_STEP` frames)."""

    dominant = pdx_deform.dominant_bones(mesh)
    names = np.array([mesh.bones[index] if index >= 0 else "" for index in dominant])
    wing = np.char.startswith(names.astype(str), WING_PREFIX) & ~mesh.collision
    head = np.isin(names, HEAD_BONES) & ~mesh.collision
    body = ~wing & ~mesh.collision
    if not head.any() or not wing.any():
        return 0.0
    matrices = pdx_deform.skinning_matrices(mesh, pdx_deform.Animation(anim.fps, anim.frames, channels))
    up, towards = np.array([0.0, 1.0, 0.0]), designer_direction()
    frames = [frame for frame in range(0, anim.frames, COVER_STEP) if weight[frame] > 0.0]
    return max((tripo_chains.front_cover_share(pdx_deform.skin(mesh, matrices[frame]), body, wing, towards, up, mesh.height, judged=head)
                for frame in frames), default=0.0)
