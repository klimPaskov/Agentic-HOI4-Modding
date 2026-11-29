"""The path of a striking end through an attack: a wind-up, fast travel toward the front, an impact stop, then a recovery (TRIPO-ATTACK-PATH).

TRIPO-ATTACK-NO-STRIKE (`lib/tripo_strike.py`) asks only how far and how fast a hand moves, so any large quick arm motion passes. A review (2026-11-29) of 39 animated units failed most of their attacks that way: arms waving instead of striking, a weapon that is not used, a swing that
never lands. This module measures the shape of the stroke instead.

The striking end (`end_tracks`) is each of the unit's end joints (`designer_read.end_joints`: hands, head, trunk tip, gun) and, for each hand
bone, the skin vertex farthest from that hand among the vertices the hand and its fingers carry (the weapon's tip: Tripo weapons are skinned to
the hand), when it lies at least `TIP_MIN` of the height from the hand. Each track is taken against the body's own reference (the mean of the
torso joints each frame, so a step or a lunge does not count as a blow) and read along the unit's front (`map_read.front_of`).

The numbers (`path_numbers`), in shares of the body's height, heights a second, or shares:

- `speed`: the end's peak speed over `SPEED_FRAMES` frames. The fast segment is the run of frames around it above `FAST_SHARE` of that peak.
- `fast_travel` and `forward`: how far the end moves in the fast segment, and the share of that displacement that runs along the front
  (horizontal part along `front_of`), `0..1`.
- `windup`: how far behind the segment's start (against its direction) the end was before it began.
- `stop`: how much of the peak speed is gone `STOP_FRAMES` frames after the segment ends (`1 - speed / peak`): a blow lands and stops, a wave
  goes on.
- `recovery`: the distance the end covers from the segment's end to the clip's last frame, over the segment's travel.
- `reversals`: how many times the end's motion along the segment's axis turns round with a swing of at least `REVERSAL_SWING`: a wave turns
  many times, a blow two or three.
- `reads`: the frames in the fast segment (a blow of one frame is a twitch).
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np

from . import pdx_deform, pdx_motion

SPEED_FRAMES = 3
FAST_SHARE = 0.5
STOP_FRAMES = 3
TIP_MIN = 0.12
REVERSAL_SWING = 0.05
TORSO_NAMES = ("hips", "pelvis", "spine", "torso", "chest", "root")
HAND_WORDS = ("hand",)


def _children(mesh: pdx_deform.SkinnedMesh) -> List[List[int]]:
    kids: List[List[int]] = [[] for _ in mesh.bones]
    for index, parent in enumerate(mesh.parents):
        if parent >= 0:
            kids[parent].append(index)
    return kids


def _descendants(kids: List[List[int]], root: int) -> List[int]:
    out, stack = [], [root]
    while stack:
        node = stack.pop()
        out.append(node)
        stack.extend(kids[node])
    return out


def torso_indices(mesh: pdx_deform.SkinnedMesh) -> List[int]:
    found = [i for i, name in enumerate(mesh.bones) if any(name.lower().startswith(word) for word in TORSO_NAMES) and "foot" not in name.lower()]
    return found or [0]


def weapon_tips(mesh: pdx_deform.SkinnedMesh) -> Dict[str, int]:
    """Hand bone name -> the vertex farthest from that hand among the vertices the hand and its fingers carry, when it is a weapon's length away."""

    if not mesh.skinned or not len(mesh.positions):
        return {}
    joints = pdx_motion.rest_joints(mesh)
    kids = _children(mesh)
    dominant = pdx_deform.dominant_bones(mesh)
    height = max(mesh.height, 1e-6)
    tips: Dict[str, int] = {}
    for index, name in enumerate(mesh.bones):
        if not any(word in name.lower() for word in HAND_WORDS):
            continue
        held = np.isin(dominant, _descendants(kids, index))
        if not held.any():
            continue
        candidates = np.nonzero(held)[0]
        reach = np.linalg.norm(mesh.positions[candidates] - joints[index], axis=1)
        if reach.max() >= TIP_MIN * height:
            tips[name] = int(candidates[reach.argmax()])
    return tips


def unit_front(mesh: pdx_deform.SkinnedMesh) -> np.ndarray:
    """The direction the unit faces on the ground: from each foot joint to its toe joint when the rig has toes (they point forward in the rest
    pose), else `map_read.front_of` (the head against the mean of the joints, which a unit whose head is not forward of its body gets wrong)."""

    from . import map_read

    rest = pdx_motion.rest_joints(mesh)
    names = [n.lower() for n in mesh.bones]
    vectors = []
    for index, name in enumerate(names):
        if "toe" in name and "end" not in name and mesh.parents[index] >= 0 and "foot" in names[mesh.parents[index]]:
            vectors.append(rest[index] - rest[mesh.parents[index]])
    if vectors:
        vector = np.mean(vectors, axis=0)
        vector[1] = 0.0
        if np.linalg.norm(vector) > 0.01 * max(mesh.height, 1e-6):
            return vector / np.linalg.norm(vector)
    return map_read.front_of(mesh)


def end_tracks(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation) -> Tuple[Dict[str, np.ndarray], np.ndarray, np.ndarray, float]:
    """({end name: (F, 3) positions}, (F, 3) reference, front, height). Weapon tips are named `<hand>:tip`."""

    from . import designer_read, tripo_strike

    matrices = pdx_deform.skinning_matrices(mesh, anim)
    joints = pdx_motion.posed_joints(mesh, anim)
    tracks: Dict[str, np.ndarray] = {}
    for index in designer_read.end_joints(mesh):
        name = mesh.bones[index]
        if any(word in name.lower() for word in ("foot", "toe", "tail")):
            continue
        tracks[name] = joints[:, index]
    for index, name in enumerate(mesh.bones):
        if any(word in name.lower() for word in HAND_WORDS) and name not in tracks:
            tracks[name] = joints[:, index]
    tips = weapon_tips(mesh)
    if tips:
        vertices = list(tips.values())
        moved = np.stack([pdx_deform.skin(mesh, matrices[frame])[vertices] for frame in range(matrices.shape[0])])
        for column, hand in enumerate(tips):
            tracks[f"{hand}:tip"] = moved[:, column]
    reference = joints[:, torso_indices(mesh)].mean(axis=1)
    return tracks, reference, unit_front(mesh), tripo_strike.body_height(mesh)


def _smooth(points: np.ndarray, radius: int = 1) -> np.ndarray:
    if len(points) <= 2 * radius + 1:
        return points
    padded = np.concatenate([np.repeat(points[:1], radius, axis=0), points, np.repeat(points[-1:], radius, axis=0)])
    return np.stack([padded[i : i + len(points)] for i in range(2 * radius + 1)]).mean(axis=0)


def path_numbers(track: np.ndarray, reference: np.ndarray, front: np.ndarray, height: float, fps: float) -> Optional[dict]:
    """The stroke numbers of one end's path (see the module text); None for a clip of fewer than six frames."""

    count = len(track)
    if count < 6:
        return None
    relative = _smooth((np.asarray(track, float) - np.asarray(reference, float)) / max(height, 1e-9))
    step = min(SPEED_FRAMES, count - 1)
    speed = np.zeros(count)
    speed[step:] = np.linalg.norm(relative[step:] - relative[:-step], axis=1) / (step / max(fps, 1e-6))
    speed[:step] = speed[step]
    peak = float(speed.max())
    if peak <= 1e-9:
        return {"speed": 0.0, "fast_travel": 0.0, "forward": 0.0, "toward": 0.0, "windup": 0.0, "stop": 0.0, "recovery": 0.0, "reversals": 0,
                "reads": 0, "path": 0.0, "frames": [0, 0]}
    top = int(speed.argmax())
    low = top
    while low > 0 and speed[low - 1] >= FAST_SHARE * peak:
        low -= 1
    high = top
    while high < count - 1 and speed[high + 1] >= FAST_SHARE * peak:
        high += 1
    # The speed over `step` frames looks back, so the segment's motion began `step` frames before its first fast frame.
    start = max(low - step, 0)
    end = high
    displacement = relative[end] - relative[start]
    travel = float(np.linalg.norm(displacement))
    direction = displacement / travel if travel > 1e-9 else np.zeros(3)
    up = np.array([0.0, 1.0, 0.0])
    flat = displacement - up * float(displacement @ up)
    forward = float(abs(flat @ front)) / travel if travel > 1e-9 else 0.0
    toward = float(displacement @ front) / travel if travel > 1e-9 else 0.0
    before = relative[: start + 1]
    windup = float(((relative[start] - before) @ direction).max()) if travel > 1e-9 else 0.0
    after = min(end + STOP_FRAMES, count - 1)
    stop = 1.0 - float(speed[after]) / peak
    recovery = float(np.linalg.norm(relative[-1] - relative[end])) / travel if travel > 1e-9 else 0.0
    axis = direction if travel > 1e-9 else front
    along = relative @ axis
    reversals, last, extreme = 0, 0, along[0]
    for value in along[1:]:
        delta = value - extreme
        if abs(delta) >= REVERSAL_SWING:
            side = 1 if delta > 0 else -1
            if last and side != last:
                reversals += 1
            last, extreme = side, value
        elif (last == 1 and value > extreme) or (last == -1 and value < extreme):
            extreme = value
    path = float(np.linalg.norm(np.diff(relative, axis=0), axis=1).sum())
    fast = speed >= FAST_SHARE * peak
    peaks = int(fast[0]) + int((fast[1:] & ~fast[:-1]).sum())
    active = float((speed >= 0.25 * peak).mean())
    return {
        "peaks": peaks,
        "active": round(active, 3),
        "sharp": round(peak / max(float(speed.mean()), 1e-9), 2),
        "speed": round(peak, 3),
        "fast_travel": round(travel, 3),
        "forward": round(forward, 3),
        "toward": round(toward, 3),
        "windup": round(max(windup, 0.0), 3),
        "stop": round(stop, 3),
        "recovery": round(recovery, 3),
        "reversals": int(reversals),
        "reads": int(end - start + 1),
        "path": round(path, 3),
        "frames": [int(start), int(end)],
    }


def attack_paths(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation) -> Dict[str, dict]:
    """The numbers of every end of one clip, by end name."""

    tracks, reference, front, height = end_tracks(mesh, anim)
    fps = float(getattr(anim, "fps", 30.0) or 30.0)
    out = {}
    for name, track in tracks.items():
        row = path_numbers(track, reference, front, height, fps)
        if row is not None:
            out[name] = row
    for name, row in out.items():
        if name.endswith(":tip") and name[:-4] in out:
            # how much further the weapon's tip travels than the hand that holds it: a swung weapon travels far more, a weapon carried
            # by a waving arm about the same
            row["swing"] = round(row["path"] / max(out[name[:-4]]["path"], 1e-6), 2)
    return out
