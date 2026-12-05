"""The grip of a weapon a Tripo unit carries in one hand, fixed on the exported mesh before the clips are judged. No Blender.

A Tripo unit modelled with its weapon in hand carries the weapon on its own bone under the hand (`Weapon`), rigid (weight 1.0), and a hand whose
fingers are merged into one mitten with no finger bones. Two faults come from the model itself (the ZIN goblin and hobgoblin, 2026-12-04):

- **Held by the head.** The palm sits nearer the weapon's head than its butt (the benchmark's `right_way`, TRIPO-GRIP-REVERSED), so the haft
  grazes the unit's own head in a chop. Turning the weapon end for end about the palm cannot fix it, because every distance from the palm stays
  the same. `slide` moves the weapon along its own axis until the palm sits `GRIP_SHARE` of the length from the butt.
- **An open hand laid along the haft.** The mitten lies along the haft (14 to 25 degrees from it), cupping a third of its circumference, so
  TRIPO-GRIP-ENCLOSURE fails (0.16 and 0.18 against 0.50) and no bend can close it where it lies. `close_hand` re-seats the weapon across the
  palm and closes the hand round it, once, in the rest pose:
  1. the mitten's curl round the old haft is opened into a flat palm, centred across the new haft's line under the wrist joint (the hand bone's
     joint, where TRIPO-GRIP-ENCLOSURE measures);
  2. the weapon turns by the smallest turn that lays its axis across the palm (signed so the head points up in the rest pose), and slides so
     the palm sits `GRIP_SHARE` from the butt, the haft's surface `GAP_SHARE` of the height below the palm;
  3. the hand's part past `FIST_AT` of its length from the wrist wraps round the haft by the arc length of its inner (palm-side) layer, up to
     `CURL_DEGREES`, with its thickness pressed toward the haft by `SQUASH` (a Tripo mitten is about twice a real hand's thickness, and at
     full thickness the closed hand fanned out to one side instead of closing);
  4. the part nearest the wrist blends from the old shape to the new over the first quarter of the hand, so the hand still meets the forearm.

The weapon's normals and tangents turn with it, and the hand's normals are recomputed from its new triangles. The numbers are measured on the
result (`scores`), and the hand close-up sheet beside a vanilla unit judges the look: a passed enclosure number is not a closed fist.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np

from . import pdx_deform, pdx_motion, tripo_grip

GRIP_SHARE = 0.3  # the palm's place along the weapon, as a share of its length from the butt
FIST_AT = 0.3  # where the haft crosses the hand, as a share of the hand's length from the wrist
CURL_DEGREES = 330.0  # the most the fingers wrap round the haft
SQUASH = 0.4  # the share of the mitten's thickness kept where it wraps the haft
GAP_SHARE = 0.004  # the gap between the haft's surface and the palm, as a share of the height
SEAM_SHARE = 0.25  # the share of the hand's length, from the wrist, over which the new shape blends in
TURN_SHARE = 1.0  # how much of the quarter turn that lays the haft across the palm the weapon takes; the hand swings at its wrist by the rest
WEAPON_BONE = "Weapon"


@dataclass
class Grip:
    bone: str
    hand: str
    weapon: np.ndarray  # vertex indices of the weapon
    hand_vertices: np.ndarray  # vertex indices of the hand (dominant bone)
    wrist: np.ndarray  # the hand bone's rest joint
    centre: np.ndarray
    axis: np.ndarray  # unit, toward the head
    low: float  # the butt end along `axis` from `centre`
    length: float


def _unit(v: np.ndarray) -> np.ndarray:
    return v / max(float(np.linalg.norm(v)), 1e-12)


def head_end(points: np.ndarray, wrist: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """(centre, unit axis toward the head) of a weapon's points. The head is the end whose cross-section is wider (as
    `tripo_weapon_strike.weapon_head`, with its constants); a weapon with no wider end has its head at the end farther from the wrist."""

    from .tripo_weapon_strike import HEAD_END_SHARE as end_share, HEAD_WIDER as wider

    centre = points.mean(axis=0)
    axis = np.linalg.svd(points - centre, full_matrices=False)[2][0]
    along = (points - centre) @ axis
    radial = np.linalg.norm((points - centre) - np.outer(along, axis), axis=1)
    span = float(np.ptp(along))
    high = along >= along.max() - end_share * span
    low = along <= along.min() + end_share * span
    spread_high = float(np.percentile(radial[high], 90))
    spread_low = float(np.percentile(radial[low], 90))
    if max(spread_high, spread_low) < wider * min(spread_high, spread_low):
        far_high = abs(float(along.max() - (wrist - centre) @ axis)) > abs(float(along.min() - (wrist - centre) @ axis))
        return centre, axis if far_high else -axis
    return centre, axis if spread_high >= spread_low else -axis


def find_grip(mesh: pdx_deform.SkinnedMesh, bone: str = WEAPON_BONE) -> Optional[Grip]:
    """The weapon on `bone` and the hand that holds it (the hand bone above it), or None when the unit has no such weapon."""

    if bone not in mesh.bones:
        return None
    index = mesh.bones.index(bone)
    parent = mesh.parents[index]
    while parent >= 0 and mesh.bones[parent] not in ("LeftHand", "RightHand"):
        parent = mesh.parents[parent]
    if parent < 0:
        return None
    dominant = pdx_deform.dominant_bones(mesh)
    weapon = np.nonzero(dominant == index)[0]
    hand_vertices = np.nonzero(dominant == parent)[0]
    if len(weapon) < 8 or len(hand_vertices) < 8:
        return None
    wrist = pdx_motion.rest_joints(mesh)[parent]
    centre, axis = head_end(mesh.positions[weapon], wrist)
    along = (mesh.positions[weapon] - centre) @ axis
    return Grip(bone, mesh.bones[parent], weapon, hand_vertices, wrist, centre, axis, float(along.min()), float(np.ptp(along)))


def right_way(mesh: pdx_deform.SkinnedMesh, grip: Grip) -> Dict[str, object]:
    """The benchmark's `right_way`: along the weapon's axis the wrist sits nearer the butt than the head."""

    centre, axis = head_end(mesh.positions[grip.weapon], grip.wrist)
    along = (mesh.positions[grip.weapon] - centre) @ axis
    palm = float((grip.wrist - centre) @ axis)
    to_head, to_butt = abs(float(along.max()) - palm), abs(palm - float(along.min()))
    return {"pass": to_butt < to_head, "palm_to_head": round(to_head, 4), "palm_to_butt": round(to_butt, 4),
            "grip_share": round(to_butt / max(float(np.ptp(along)), 1e-9), 3)}


def slide(mesh: pdx_deform.SkinnedMesh, grip: Grip, share: float = GRIP_SHARE) -> np.ndarray:
    """New positions with the weapon moved along its own axis so the wrist's place on it is `share` of the length from the butt. Nothing else moves."""

    palm = float((grip.wrist - grip.centre) @ grip.axis)
    target = grip.low + share * grip.length
    out = mesh.positions.copy()
    out[grip.weapon] += (palm - target) * grip.axis
    return out


def _rotation(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The smallest rotation taking unit vector a to unit vector b."""

    v = np.cross(a, b)
    s, c = float(np.linalg.norm(v)), float(a @ b)
    if s < 1e-9:
        if c > 0:
            return np.eye(3)
        perpendicular = _unit(np.cross(a, [1.0, 0.0, 0.0] if abs(a[0]) < 0.9 else [0.0, 1.0, 0.0]))
        return 2.0 * np.outer(perpendicular, perpendicular) - np.eye(3)
    k = v / s
    K = np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]])
    return np.eye(3) + s * K + (1.0 - c) * K @ K


@dataclass
class Closed:
    positions: np.ndarray
    weapon_rotation: np.ndarray  # (3, 3), applied to the weapon's normals and tangents
    haft_point: np.ndarray
    haft_axis: np.ndarray
    haft_radius: float
    numbers: Dict[str, float]


def _rodrigues(k: np.ndarray, angles: np.ndarray, points: np.ndarray) -> np.ndarray:
    """`points` (n, 3) turned about the unit axis `k` through the origin by `angles` (n,), in radians."""

    c, s = np.cos(angles)[:, None], np.sin(angles)[:, None]
    return points * c + np.cross(k, points) * s + np.outer(points @ k, k) * (1.0 - c)


def close_hand(mesh: pdx_deform.SkinnedMesh, grip: Grip, share: float = GRIP_SHARE, fist_at: float = FIST_AT, curl_degrees: float = CURL_DEGREES,
               squash: float = SQUASH, up: Tuple[float, float, float] = (0.0, 1.0, 0.0), turn_share: float = TURN_SHARE) -> Closed:
    """Re-seat the weapon across the palm and close the hand round it (the module text, steps 1 to 4). Returns the new positions."""

    height = mesh.height
    points = mesh.positions[grip.weapon]
    grip_point = grip.centre + (grip.low + share * grip.length) * grip.axis
    radius = tripo_grip.haft_radius(points, grip_point, grip.axis, 0.0, 0.05 * height)
    hand = mesh.positions[grip.hand_vertices]
    # The old cylinder frame: round the old haft, near the hand; theta 0 is the direction from the haft to the wrist.
    old_point = grip.centre + float((hand.mean(axis=0) - grip.centre) @ grip.axis) * grip.axis
    toward_tips = grip.axis if float((hand.mean(axis=0) - grip.wrist) @ grip.axis) > 0 else -grip.axis
    back = _unit((grip.wrist - old_point) - float((grip.wrist - old_point) @ grip.axis) * grip.axis)
    side = np.cross(grip.axis, back)
    rel = hand - old_point
    z = rel @ toward_tips
    radial = rel - np.outer(rel @ grip.axis, grip.axis)
    r = np.linalg.norm(radial, axis=1)
    theta = np.arctan2(radial @ side, radial @ back)
    r_in = float(np.percentile(r, 5))
    arc = theta * float(np.median(r))
    arc -= float(np.median(arc))
    flat = old_point + np.outer(z, toward_tips) + np.outer(r, back) + np.outer(arc, side)
    # The new haft: across the palm, crossing at `fist_at` of the hand's length from the wrist.
    z_wrist = float((grip.wrist - old_point) @ toward_tips)
    reach = max(float(z.max()) - z_wrist, 1e-9)
    z0 = z_wrist + fist_at * reach
    new_axis = side if float(side @ np.asarray(up, float)) >= 0 else -side
    gap = GAP_SHARE * height
    haft_point = old_point + z0 * toward_tips + (r_in - radius - gap) * back
    # Wrap the part past the crossing by the inner layer's arc length, its thickness pressed toward the haft.
    u = z - z0
    y = (flat - haft_point) @ back
    y_in = float(np.percentile(y, 5))
    curl = np.radians(curl_degrees)
    phi = np.clip(u / max(y_in, 1e-9), 0.0, curl)
    beyond = np.clip(u - curl * y_in, 0.0, None)
    ramp = np.clip(u / max(0.5 * y_in, 1e-9), 0.0, 1.0)
    ys = y - ramp * (1.0 - squash) * (y - y_in)
    across = (flat - haft_point) @ new_axis
    wrapped = haft_point + np.outer(across, new_axis) + ys[:, None] * (np.cos(phi)[:, None] * back + np.sin(phi)[:, None] * toward_tips)
    wrapped += beyond[:, None] * (np.cos(phi)[:, None] * toward_tips - np.sin(phi)[:, None] * back)
    closed = np.where((u > 0)[:, None], wrapped, flat)
    seam = np.clip((z - z_wrist) / (SEAM_SHARE * reach), 0.0, 1.0)
    closed = hand + seam[:, None] * (closed - hand)
    # The weapon: the smallest turn to the new axis, its grip point onto the haft point. With `turn_share` under 1 the weapon turns only that
    # share of the way (it keeps more of the direction its clips were made for) and the hand swings the rest about its wrist, in the palm's plane.
    full = _rotation(grip.axis, new_axis)
    k = _unit(np.cross(grip.axis, new_axis))
    full_angle = float(np.arccos(np.clip(grip.axis @ new_axis, -1.0, 1.0)))
    weapon_angle = turn_share * full_angle
    swing = weapon_angle - full_angle
    if abs(swing) > 1e-9:
        closed = grip.wrist + _rodrigues(k, swing * seam, closed - grip.wrist)
        haft_point = grip.wrist + _rodrigues(k, np.array([swing]), (haft_point - grip.wrist)[None, :])[0]
    rotation = _rodrigues(k, np.full(3, weapon_angle), np.eye(3)).T if weapon_angle > 1e-9 else np.eye(3)
    new_axis = rotation @ grip.axis if weapon_angle > 1e-9 else grip.axis
    out = mesh.positions.copy()
    out[grip.weapon] = (points - grip_point) @ rotation.T + haft_point
    out[grip.hand_vertices] = closed
    q = closed - haft_point
    inside = np.linalg.norm(q - np.outer(q @ new_axis, new_axis), axis=1) < radius
    inside &= np.abs(q @ new_axis) < 0.5 * grip.length
    numbers = {"haft_radius": round(radius, 4), "turn_degrees": round(float(np.degrees(weapon_angle)), 1), "swing_degrees": round(float(np.degrees(swing)), 1),
               "old_curl_degrees": round(float(np.degrees(np.ptp(theta))), 1), "hand_vertices_inside_haft": int(inside.sum())}
    return Closed(out, rotation, haft_point, new_axis, radius, numbers)


def normals_after(mesh: pdx_deform.SkinnedMesh, positions: np.ndarray, grip: Grip, rotation: np.ndarray) -> np.ndarray:
    """The stored normals with the weapon's turned by `rotation` and the hand's recomputed from its new triangles (area weighted), each
    facing the same side as the stored one."""

    normals = mesh.normals.copy() if len(mesh.normals) == len(positions) else np.zeros_like(positions)
    normals[grip.weapon] = normals[grip.weapon] @ rotation.T

    def accumulate(points: np.ndarray) -> np.ndarray:
        tri = mesh.triangles
        face = np.cross(points[tri[:, 1]] - points[tri[:, 0]], points[tri[:, 2]] - points[tri[:, 0]])
        total = np.zeros_like(points)
        for corner in range(3):
            np.add.at(total, tri[:, corner], face)
        return total

    new = accumulate(positions)[grip.hand_vertices]
    old = accumulate(mesh.positions)[grip.hand_vertices]
    stored = normals[grip.hand_vertices]
    reference = np.where(np.linalg.norm(stored, axis=1, keepdims=True) > 1e-9, stored, old)
    flip = np.where(np.einsum("ij,ij->i", old, reference) < 0, -1.0, 1.0)
    normals[grip.hand_vertices] = new / np.maximum(np.linalg.norm(new, axis=1, keepdims=True), 1e-12) * flip[:, None]
    return normals


def write_mesh(source: Path, target: Path, positions: np.ndarray, normals: np.ndarray, grip: Grip, rotation: np.ndarray) -> None:
    """Write `source` to `target` with new vertex positions, normals and tangents (the weapon's tangents turned by `rotation`, the hand's
    laid in the plane of its new normal). Streams are taken in file order, as `pdx_deform.load_mesh` reads them."""

    from .pdx_binary import read
    from .pdx_write import write

    root = read(source)
    offset = 0
    weapon = set(int(v) for v in grip.weapon)
    hand = set(int(v) for v in grip.hand_vertices)
    for shape in root.child("object").children:
        for node in (child for child in shape.children if child.name == "mesh"):
            count = len(node.properties.get("p", [])) // 3
            node.properties["p"] = [float(v) for v in positions[offset:offset + count].ravel()]
            if len(node.properties.get("n", [])) == count * 3:
                node.properties["n"] = [float(v) for v in normals[offset:offset + count].ravel()]
            tangents = node.properties.get("ta", [])
            if len(tangents) == count * 4:
                t = np.asarray(tangents, float).reshape(-1, 4)
                for local in range(count):
                    vertex = offset + local
                    if vertex in weapon:
                        t[local, :3] = rotation @ t[local, :3]
                    elif vertex in hand:
                        n = normals[vertex]
                        flat = t[local, :3] - float(t[local, :3] @ n) * n
                        t[local, :3] = flat / max(float(np.linalg.norm(flat)), 1e-12)
                node.properties["ta"] = [float(v) for v in t.ravel()]
            points = positions[offset:offset + count]
            if count and node.child("aabb") is not None:
                node.child("aabb").properties["min"] = [float(v) for v in points.min(axis=0)]
                node.child("aabb").properties["max"] = [float(v) for v in points.max(axis=0)]
            if count and "boundingsphere" in node.properties:
                centre = points.mean(axis=0)
                node.properties["boundingsphere"] = [*(float(v) for v in centre), float(np.linalg.norm(points - centre, axis=1).max())]
            offset += count
    write(target, root)
