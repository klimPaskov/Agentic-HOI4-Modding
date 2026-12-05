"""An unarmed attack posed as a rear-up and a two-arm slam (`"attack_pose": "slam"` in a job's `tripo` block). No Blender.

The owner's verdict on the Beast of Umbravel's text-to-motion attacks (2026-11-29): "weird", it did not read as an attack at all. Measured on its
exported files, the made attack v4 ("rears up on its hind legs, raises both clawed arms high, then slams both arms down") raised the right
hand from 55% to 88% of the height and back in three slow turns of 48 frames, the left hand hardly moved, and nothing came down fast: Tripo
turns a "fast strike" into a slow gesture. A big creature's blow reads from three poses and one fast move between two of them, so the route poses
the torso and the arms by rule on the exported attack, before the weights are fitted:

1. The arms and the torso hold the clip's first frame, so the clip's own gesture is gone and the clip starts and ends on one pose (the loop does
   not pop). The hips and legs keep the clip's own motion.
2. A schedule of three poses over the clip (`KEYS`): the rest pose, the wind-up (the torso leans back, both upper arms point up and out beside the
   head, the forearms up: the head stays between the arms), the impact (the torso leans forward, both arms point forward and down). The move from the
   wind-up to the impact takes `SLAM_SHARE` of the clip, eased in so it is fast at its end, then the impact is held, then the clip comes back to rest.
3. Each upper arm and forearm takes the smallest turn onto its direction, in the frame of the unit's own front, the world's up and the arm's side,
   carried with the torso's own turn (`lib/tripo_guard.py`'s way), so the arms follow the lean.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import pdx_deform, tripo_guard, tripo_pose
from .pdx_binary import read

ARMS = tripo_guard.ARMS
TORSO = tripo_guard.TORSO
HEAD = ("neck", "Neck", "Head")
SLAM_SHARE = 0.075  # of the clip: the move from the wind-up to the impact (0.4 s of a 5.3 s clip)
# Directions in the frame (the unit's front, up, out toward the arm's side). The arms stay out beside the head, so the head is seen between them.
WIND = ((-0.1, 0.7, 0.7), (0.35, 0.8, 0.3))  # (upper arm, forearm): up and out wide, a little back; the forearm up and forward
IMPACT = ((0.8, -0.5, 0.35), (0.85, -0.45, 0.15))  # forward and down, the claws striking in front
LEAN_WIND = 22.0  # degrees the torso leans back in the wind-up
LEAN_IMPACT = -22.0  # and forward at the impact (further and the shoulder hump covers the head)
# (share of the clip, weight of the pose against the clip's first frame, torso lean back in degrees, arm directions, easing)
KEYS: List[Tuple[float, float, float, tuple, str]] = [
    (0.00, 0.0, 0.0, WIND, "out"),
    (0.16, 1.0, LEAN_WIND, WIND, "out"),
    (0.22, 1.0, LEAN_WIND, WIND, "out"),
    (0.22 + SLAM_SHARE, 1.0, LEAN_IMPACT, IMPACT, "in"),
    (0.46, 1.0, LEAN_IMPACT, IMPACT, "out"),
    (0.66, 0.0, 0.0, IMPACT, "out"),
    (1.00, 0.0, 0.0, IMPACT, "out"),
]


def _ease(t: float, kind: str) -> float:
    t = float(np.clip(t, 0.0, 1.0))
    return t ** 2.2 if kind == "in" else t * t * (3.0 - 2.0 * t)


def schedule(frames: int):
    """Per frame: (weight, lean back in degrees, upper-arm direction, forearm direction) from `KEYS`."""

    out = []
    for frame in range(frames):
        share = frame / max(frames - 1, 1)
        index = max(i for i, key in enumerate(KEYS) if key[0] <= share) if share < 1.0 else len(KEYS) - 2
        a, b = KEYS[index], KEYS[index + 1]
        t = _ease((share - a[0]) / max(b[0] - a[0], 1e-9), b[4])
        mix = lambda x, y, t=t: (1.0 - t) * np.asarray(x, float) + t * np.asarray(y, float)
        out.append((float(mix(a[1], b[1])), float(mix(a[2], b[2])), mix(a[3][0], b[3][0]), mix(a[3][1], b[3][1])))
    return out


def slam_attack(mesh_path: Path, anim_path: Path, front: np.ndarray, idle_path: Optional[Path] = None) -> Dict[str, object]:
    """Pose the exported attack as a rear-up and a slam (see the module text), in place. `front` is the unit's facing (the mesh's own axes);
    `idle_path` the idle, whose first frame is the stance the arms and torso hold between the poses."""

    mesh = pdx_deform.load_mesh(mesh_path)
    anim = pdx_deform.load_anim(anim_path)
    if any(name not in mesh.bones for name in ("Spine02",) + ARMS["Left"] + ARMS["Right"]):
        return {"changed": False, "note": "the rig lacks the kit's chest or arm bones"}
    torso = [name for name in TORSO if name in mesh.bones]
    leaning = "Spine01" if "Spine01" in mesh.bones else torso[0]
    up = np.array([0.0, 1.0, 0.0])
    front = tripo_guard._unit(np.asarray(front, float) - (np.asarray(front, float) @ up) * up)
    lateral = tripo_guard._unit(np.cross(up, front))
    chest = mesh.bones.index("Spine02")
    rest = np.linalg.inv(mesh.inverse_bind)[:, :3, 3]
    outward = {}
    for side, (upper, _fore, _hand) in ARMS.items():
        away = rest[mesh.bones.index(upper)] - rest[chest]
        away = away - (away @ up) * up - (away @ front) * front
        outward[side] = tripo_guard._unit(away) if np.linalg.norm(away) > 1e-9 else (lateral if side == "Left" else -lateral)
    bind = np.linalg.inv(mesh.inverse_bind)[chest][:3, :3]
    chest_rest = bind / np.cbrt(abs(np.linalg.det(bind)))
    upright = torso + [name for name in HEAD if name in mesh.bones]  # held by their world turn: the clip's own hips may be tilted
    held = upright + [bone for side in ARMS.values() for bone in side]
    channels = {name: {key: value.copy() for key, value in channel.items()} for name, channel in anim.channels.items()}
    stance = pdx_deform.load_anim(idle_path) if idle_path and Path(idle_path).is_file() else None
    for name in held:  # 1. the clip's own gesture goes: the idle's first frame (the clip's own when there is no idle) is held
        source = stance.channels[name]["q"][0] if stance is not None and name in stance.channels else channels[name]["q"][0]
        channels[name]["q"][:] = source
    if stance is not None:
        # The clip's own hips are tilted and lowered (the Beast's made attack: the torso leaned back 5% of the height, the head 6% lower and behind
        # the shoulder hump), so the torso, neck and head hold the idle's own turn in the world, not its turn against the hips.
        idle_world, _ = tripo_pose._world_rotations(mesh, stance)
        for name in upright:
            rotations, _positions = tripo_pose._world_rotations(mesh, pdx_deform.Animation(anim.fps, anim.frames, channels))
            for frame in range(anim.frames):
                tripo_guard._set_world(channels, mesh, name, frame, idle_world[0, mesh.bones.index(name)], rotations)
    # the first frame's own arm directions, in each arm's frame: the pose is blended against them
    rotations, positions = tripo_pose._world_rotations(mesh, pdx_deform.Animation(anim.fps, anim.frames, channels))
    base = {}
    turn0 = rotations[0, chest] @ chest_rest.T  # the chest's own turn in the stance: the arms' directions are kept in the chest's frame
    for side, (upper, fore, hand) in ARMS.items():
        axes = np.stack([front, up, outward[side]], axis=1)
        for bone, child in ((upper, fore), (fore, hand)):
            i, c = mesh.bones.index(bone), mesh.bones.index(child)
            base[bone] = axes.T @ turn0.T @ tripo_guard._unit(positions[0, c] - positions[0, i])
    plan = schedule(anim.frames)
    for frame, (weight, lean_back, upper_dir, fore_dir) in enumerate(plan):
        if abs(lean_back) > 1e-9:
            rotations, _positions = tripo_pose._world_rotations(mesh, pdx_deform.Animation(anim.fps, anim.frames, channels))
            body_turn = rotations[frame, chest] @ chest_rest.T
            lean = tripo_pose._axis_angle(body_turn @ lateral, -lean_back)
            tripo_guard._set_world(channels, mesh, leaning, frame, lean @ rotations[frame, mesh.bones.index(leaning)], rotations)
        for side, (upper, fore, hand) in ARMS.items():
            axes = np.stack([front, up, outward[side]], axis=1)
            for bone, child, target in ((upper, fore, upper_dir), (fore, hand, fore_dir)):
                rotations, positions = tripo_pose._world_rotations(mesh, pdx_deform.Animation(anim.fps, anim.frames, channels))
                body_turn = rotations[frame, chest] @ chest_rest.T
                i, c = mesh.bones.index(bone), mesh.bones.index(child)
                direction = tripo_guard._unit((1.0 - weight) * base[bone] + weight * tripo_guard._unit(np.asarray(target, float)))
                turn = tripo_guard._arc(positions[frame, c] - positions[frame, i], body_turn @ axes @ direction, 1.0)
                tripo_guard._set_world(channels, mesh, bone, frame, turn @ rotations[frame, i], rotations)
    data = bytearray(Path(anim_path).read_bytes())
    info = read(anim_path).child("info")
    keyed = [joint.name for joint in info.children if "q" in str((joint.properties.get("sa") or [""])[0])]
    joints = [name for name in held if name in keyed]
    tripo_pose._write_rotations(data, keyed, joints, pdx_deform.Animation(anim.fps, anim.frames, channels), np.ones(anim.frames))
    Path(anim_path).write_bytes(bytes(data))
    return {"changed": True, "frames": int(anim.frames), "joints": joints, "lean_wind": LEAN_WIND, "lean_impact": LEAN_IMPACT}
