"""What a held weapon is, read from the exported unit: the contract the weapon checks judge against (tripo/owner_motion_checks.py).

A Tripo weapon is skinned to the hand bone inside the one body shape, so `weapon_body.weapon_vertices` finds it from the skin. `analyse` poses the
mesh at the middle frame of the idle clip and, for each hand that carries a weapon, reads (the same principal axis and end widths as `grip_direction`):

- `hand`, and `grip`: the hand joint (the point the hand holds), `[0, 0, 0]` in the hand bone's own frame.
- `grip_point` (the same as `grip`), `business_dir` (the unit direction from the grip to the business end, hand-bone frame), `length_units` (the length in mesh units) and
  `offhand_share` (the other hand's mean position along the weapon from the grip, as a share of the length, null for a one-handed weapon).
- `axis`: the unit vector along the weapon from the grip toward its far end, in the hand bone's own frame (the bone's world rotation at that
  frame), so a clip's every frame gives the weapon's direction as the hand bone's rotation of it.
- `near_extent`, `far_extent`: how far the weapon reaches behind and beyond the grip along the axis, shares of the height.
- `business`: `far` or `near`, the end that does the work: the wider end when it is `HEAD_WIDER` times wider (the rule of
  `tripo_weapon_strike.weapon_head`), else the far end. A `shoot` weapon's business end is always `far` (its muzzle).
- `length`: the weapon's length as a share of the height. `ratio` and `head_width` (the far end's width over the length) are the numbers behind `kind`.
- `two_handed`: the other hand's joint is within `motion_base.TWO_HAND_REACH` of the height of the weapon's axis segment, on average over the idle clip.
- `kind`: `swing`, `thrust` or `shoot`, from the job's `tripo.weapon.kind` when given (`kind_source` `job`), else guessed from the shape (`guess`):
  a long weapon with no wide head (`head_width` under `SLIM_HEAD`, `ratio` under `HEAD_STEP`) shoots, a long weapon with a narrow head
  (`head_width` under `SLIM_HEAD`, wider than its shaft) thrusts, and anything else swings.

`analyse` returns each hand's contract row with the vertex sets the checks need; `contract` returns the JSON rows only (None for an unarmed unit).
`tracks` follows one hand's weapon through a clip: its grip, business end and axis segment, and the other hand, per frame.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional

import numpy as np

from . import motion_base, pdx_deform, pdx_motion, weapon_body

MIN_HEAD_RATIO = 0.40  # the same limit as TRIPO-GRIP-REVERSED
MIN_LENGTH = 0.3  # a weapon shorter than this share of the height carries no signal (a claw), the same as grip_direction
END_SHARE = 0.2
WIDTH_PERCENTILE = 90
BUSINESS_SHARE = 0.12  # the outer share of the weapon's length that stands for its business end
WIDE_HEAD = 0.12  # an end this wide, as a share of the weapon's length, is a head (axe, blade, club)
HEAD_WIDER = 1.3  # `tripo_weapon_strike.HEAD_WIDER`
HEAD_STEP = 1.3  # a far end this many times wider than the near end is a narrow head (a spearhead)
LONG = 0.5  # a thrust weapon is at least this long, as a share of the height
KINDS = ("swing", "thrust", "shoot")
AIM_ANGLE = 25.0  # degrees: a muzzle this close to the front is aimed
AIM_COS = float(np.cos(np.radians(AIM_ANGLE)))


@dataclass
class Held:
    """One hand's weapon: the JSON `row` and the vertex sets (not JSON)."""

    row: dict
    hand: str
    other: Optional[str]
    vertices: np.ndarray
    business: np.ndarray
    axis_local: np.ndarray
    low: float  # extents along the axis from the grip, in mesh units
    high: float


def business_end(far_width: float, near_width: float) -> str:
    """`near` when the end at the hand is `HEAD_WIDER` times wider than the far end, else `far`.

    The same rule as `tripo_weapon_strike.weapon_head` (kit PR 249: the end whose cross-section is wider leads, and when neither end is
    `HEAD_WIDER` wider the end farthest from the hand does). SWITCH to importing it after PR 249 merges; the vertex set here is the end's outer
    `BUSINESS_SHARE`, and `weapon_head` returns its one tip vertex."""

    return "near" if near_width >= HEAD_WIDER * far_width else "far"


def guess_kind(ratio: float, far_share: float, near_share: float, length: float) -> tuple:
    """(kind, "guess", business end) from the weapon's shape: widths are shares of its length, `length` a share of the height.

    A wide head at the far end, or at the hand when the grip is reversed (`ratio` under `MIN_HEAD_RATIO`), swings. A long weapon whose far end
    is clearly wider than its near end (a spearhead on a shaft) thrusts. Anything else, a long thin shape with no head, shoots. The near end
    reads wide on a gripped weapon (the hand's own skin), so a wide near end counts as a head only when the grip is reversed."""

    if far_share >= WIDE_HEAD:
        return "swing", "guess", "far"
    if ratio < MIN_HEAD_RATIO and near_share >= 0.9 * WIDE_HEAD:
        return "swing", "guess", "near"
    if length >= LONG and ratio >= HEAD_STEP:
        return "thrust", "guess", "far"
    return "shoot", "guess", "far"


def other_hand(mesh: pdx_deform.SkinnedMesh, hand: str) -> Optional[str]:
    """The opposite side's hand bone (`LeftHand` for `RightHand`), None when the rig has none."""

    swaps = (("Left", "Right"), ("Right", "Left"), ("left", "right"), ("right", "left"), (".L", ".R"), (".R", ".L"), ("_L", "_R"), ("_R", "_L"))
    for before, after in swaps:
        if before in hand:
            name = hand.replace(before, after)
            return name if name in mesh.bones and name != hand else None
    return None


def bone_world(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, bone: int) -> np.ndarray:
    """(F, 4, 4) the bone's world matrix in every frame (unit-length columns in the rotation part)."""

    matrices = pdx_deform.skinning_matrices(mesh, anim)[:, bone] @ np.linalg.inv(mesh.inverse_bind[bone])
    rotation = matrices[:, :3, :3]
    matrices[:, :3, :3] = rotation / np.maximum(np.linalg.norm(rotation, axis=1, keepdims=True), 1e-9)
    return matrices


def segment_distance(points: np.ndarray, start: np.ndarray, end: np.ndarray) -> np.ndarray:
    """(F,) the distance of each point from the segment start to end (all (F, 3))."""

    line = end - start
    length2 = np.maximum((line * line).sum(axis=1), 1e-12)
    along = np.clip(((points - start) * line).sum(axis=1) / length2, 0.0, 1.0)
    return np.linalg.norm(points - (start + line * along[:, None]), axis=1)


def segment(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, held: Held) -> tuple:
    """((F, 3) the weapon's near end, (F, 3) its far end) on the axis, from the hand bone's own rotation in each frame."""

    world = bone_world(mesh, anim, mesh.bones.index(held.hand))
    grip = world[:, :3, 3]
    axis = world[:, :3, :3] @ held.axis_local
    return grip + axis * held.low, grip + axis * held.high


def _ends(points: np.ndarray, along: np.ndarray, low: float, high: float, share: float, far_is_high: bool):
    place = (along - low) / (high - low)
    far = place > 1 - share if far_is_high else place < share
    near = place < share if far_is_high else place > 1 - share
    return far, near


def analyse(mesh: pdx_deform.SkinnedMesh, idle: pdx_deform.Animation, kind_hint: Optional[str] = None) -> Dict[str, Held]:
    """Hand bone name -> its weapon's `Held` (empty for an unarmed unit or a weapon too short to read)."""

    out: Dict[str, Held] = {}
    carried = weapon_body.weapon_vertices(mesh)
    if not carried:
        return out
    height = max(mesh.height, 1e-6)
    frame = max(idle.frames, 1) // 2
    matrices = pdx_deform.skinning_matrices(mesh, idle)
    posed = pdx_deform.skin(mesh, matrices[frame])
    for hand, vertices in carried.items():
        points = posed[vertices]
        if len(points) < 8:
            continue
        bone = mesh.bones.index(hand)
        world = bone_world(mesh, idle, bone)
        grip_now = world[frame, :3, 3]
        centre = points.mean(axis=0)
        axis = np.linalg.svd(points - centre, full_matrices=False)[2][0]
        along = (points - grip_now) @ axis
        low, high = float(along.min()), float(along.max())
        if high - low < MIN_LENGTH * height:
            continue
        if abs(low) > abs(high):
            axis, along, low, high = -axis, -along, -high, -low
        length = high - low
        across = np.linalg.norm((points - centre) - np.outer((points - centre) @ axis, axis), axis=1)
        far, near = _ends(points, along, low, high, END_SHARE, True)
        if not far.any() or not near.any():
            continue
        near_width = float(np.percentile(across[near], WIDTH_PERCENTILE))
        far_width = float(np.percentile(across[far], WIDTH_PERCENTILE))
        ratio = far_width / (near_width + 1e-9)
        far_share, near_share = far_width / length, near_width / length
        kind, source, business = guess_kind(ratio, far_share, near_share, length / height)
        if kind_hint in KINDS:
            kind, source = kind_hint, "job"
        business = business_end(far_width, near_width) if kind != "shoot" else "far"
        end_far, end_near = _ends(points, along, low, high, BUSINESS_SHARE, True)
        picked = vertices[end_far if business == "far" else end_near]
        axis_local = world[frame, :3, :3].T @ axis
        other = other_hand(mesh, hand)
        held = Held({}, hand, other, vertices, picked, axis_local, low, high)
        two_handed = False
        reach = None
        if other is not None:
            start, end = segment(mesh, idle, held)
            joints = pdx_motion.posed_joints(mesh, idle)[:, mesh.bones.index(other)]
            reach = float(segment_distance(joints, start, end).mean()) / height
            two_handed = reach <= motion_base.TWO_HAND_REACH
        reach_vector = posed[picked].mean(axis=0) - grip_now
        business_dir = world[frame, :3, :3].T @ (reach_vector / max(float(np.linalg.norm(reach_vector)), 1e-9))
        offhand_share = None
        if two_handed:
            joints_other = pdx_motion.posed_joints(mesh, idle)[:, mesh.bones.index(other)]
            axes = world[:, :3, :3] @ axis_local
            offhand_share = float((((joints_other - world[:, :3, 3]) * axes).sum(axis=1)).mean()) / length
        held.row = {
            "hand": hand,
            "grip": [0.0, 0.0, 0.0],
            "grip_point": [0.0, 0.0, 0.0],
            "business_dir": [round(float(v), 4) for v in business_dir],
            "length_units": round(length, 4),
            "offhand_share": None if offhand_share is None else round(offhand_share, 4),
            "axis": [round(float(v), 4) for v in axis_local],
            "near_extent": round(low / height, 4),
            "far_extent": round(high / height, 4),
            "business": business,
            "length": round(length / height, 4),
            "ratio": round(ratio, 3),
            "far_width": round(far_share, 4),
            "near_width": round(near_share, 4),
            "two_handed": bool(two_handed),
            "other_hand": other,
            "other_hand_reach": None if reach is None else round(reach, 4),
            "kind": kind,
            "kind_source": source,
        }
        out[hand] = held
    return out


def contract(mesh: pdx_deform.SkinnedMesh, idle_anim: pdx_deform.Animation, kind_hint: Optional[str] = None) -> Optional[dict]:
    """Hand bone name -> the JSON contract row of the weapon it holds, None for an unarmed unit."""

    held = analyse(mesh, idle_anim, kind_hint)
    return {hand: item.row for hand, item in held.items()} or None


def tracks(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, held: Held) -> dict:
    """One weapon through a clip: `grip` (F, 3), `business` (F, 3) the centre of its business end's skin, `near` and `far` (F, 3) the axis
    segment's ends, `other` (F, 3) the other hand's joint (None when there is none) and `offset` (F,) its distance from the segment."""

    matrices = pdx_deform.skinning_matrices(mesh, anim)
    business = np.stack([pdx_deform.skin(mesh, matrices[f])[held.business].mean(axis=0) for f in range(matrices.shape[0])])
    near, far = segment(mesh, anim, held)
    grip = bone_world(mesh, anim, mesh.bones.index(held.hand))[:, :3, 3]
    other = offset = None
    if held.other is not None:
        other = pdx_motion.posed_joints(mesh, anim)[:, mesh.bones.index(held.other)]
        offset = segment_distance(other, near, far)
    return {"grip": grip, "business": business, "near": near, "far": far, "other": other, "offset": offset}


# ---- measures the weapon checks read (limits live in tripo/owner_motion_checks.py) ---------------------------------------------------------


def release_frame(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, held: Held) -> int:
    """The first frame of a death in which the weapon is let go (`tripo_clearance.fall_start_frame`), the clip's frame count when it is not."""

    from . import strike_path, tripo_clearance

    joints = pdx_motion.posed_joints(mesh, anim)
    pelvis = joints[:, strike_path.torso_indices(mesh)[0], 1]
    hand = joints[:, mesh.bones.index(held.hand), 1]
    return tripo_clearance.fall_start_frame(pelvis, hand, max(mesh.height, 1e-9))


def offhand_offset(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, held: Held, until: Optional[int] = None) -> Optional[dict]:
    """The other hand's largest distance from the weapon's axis segment before frame `until`, as a share of the height, with its frame."""

    if held.other is None:
        return None
    offset = tracks(mesh, anim, held)["offset"][: until if until is not None else None]
    if not len(offset):
        return None
    worst = int(offset.argmax())
    return {"offset": round(float(offset[worst]) / max(mesh.height, 1e-9), 4), "frame": worst}


def longest_run(flags: np.ndarray) -> int:
    best = run = 0
    for flag in flags:
        run = run + 1 if flag else 0
        best = max(best, run)
    return best


def stroke_use(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, held: Held, frames: tuple, front: np.ndarray,
               reference: np.ndarray) -> dict:
    """How the business end moves in an attack clip, for `frames` (start, end) of its fast stroke.

    `forward`: its displacement over the stroke, against the body's `reference`, along the front (share of the height).
    `along`: the cosine between that displacement and the weapon's own direction (grip to business end) at the stroke's start.
    `aim_run`: the longest run of frames, as a share of the clip, in which the weapon's direction is within `AIM_ANGLE` degrees of the front,
    and `aim_best` the largest cosine of any frame."""

    height = max(mesh.height, 1e-9)
    move = tracks(mesh, anim, held)
    relative = (move["business"] - reference) / height
    start, end = frames
    shift = relative[end] - relative[start]
    direction = move["business"] - move["grip"]
    direction = direction / np.maximum(np.linalg.norm(direction, axis=1, keepdims=True), 1e-9)
    travel = float(np.linalg.norm(shift))
    along = float(shift @ direction[start]) / travel if travel > 1e-9 else 0.0
    cosine = direction @ front
    return {"forward": round(float(shift @ front), 3), "travel": round(travel, 3), "along": round(along, 3),
            "aim_run": round(longest_run(cosine >= AIM_COS) / len(cosine), 3), "aim_best": round(float(cosine.max()), 3)}


def below_ground(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, held: Held) -> dict:
    """How far the weapon's lowest point goes under the rest pose's lowest body point, in any frame, as a share of the height."""

    height = max(mesh.height, 1e-9)
    body = np.ones(len(mesh.positions), bool)
    body[held.vertices] = False
    ground = float(mesh.positions[body][:, 1].min())
    matrices = pdx_deform.skinning_matrices(mesh, anim)
    sample = held.vertices[:: max(1, len(held.vertices) // 400)]
    low = np.array([pdx_deform.skin(mesh, matrices[f])[sample][:, 1].min() for f in range(matrices.shape[0])])
    worst = int(low.argmin())
    return {"depth": round(max(ground - float(low[worst]), 0.0) / height, 4), "frame": worst}
