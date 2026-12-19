"""Find a weapon that was modelled in the hand (one Tripo generation, `tripo.weapon.source` "split") inside the rigged body mesh (numpy only).

Tripo's auto-rig skins such a weapon as part of the hand: on a total conversion mod's spear levy (2026-12-19) the 83 spear vertices carried
weight only on the finger bones (little finger 66%, thumb 11%, index 12%, the hand itself 1%), 2.8 bones per vertex, so every Tripo clip bent
the spear (10 to 18% of the body height off its rigid shape) and stretched it 17 to 36%. The kit's intake merges the fingers into the hand,
which makes the weapon rigid, but the clips are made for an empty hand: idle turned the hand 91 degrees from the gripping pose and the rigid
spear went through the body (80% of its free points in the chop, 94% in the defend). The cure is the grip stage's (tripo/grip_weapon.py):
the weapon on its own bone, the arm held, the weapon cleared from the body and dropped at the death. This module finds the weapon so
tripo/split_weapon.py can cut it out and hand it to those steps.

The rule, decided on the rest pose:

1. The seed: vertices whose weight on the holding hand and its fingers is at least `SEED_WEIGHT`, farther than `FIST_SHARE` of the body
   height from the palm (outside the fist), joined into pieces along the mesh's triangles. A piece that reaches less than `REACH_SHARE`
   of the height from the palm is skin of the hand or cloth near it and is dropped.
2. The haft's axis: the principal axis of the kept points within `HAFT_SHARE` of the palm, and its radius, the 80th percentile of their
   distance to that axis.
3. The haft inside and next to the fist: vertices within `HAFT_SHARE` of the palm, with at least `INNER_WEIGHT` on the hand family, within
   `RADIUS_MARGIN` times the radius of the axis (the rig mixes the hand with the forearm there). Finger skin wraps the haft further out, so
   it stays in the body.
4. A face belongs to the weapon when all its vertices do.

`find_weapon` returns the vertex mask and the haft's measures, or raises `NoWeapon` naming why (then use a separately modelled weapon).
"""

from __future__ import annotations

from typing import Dict, List, Sequence

import numpy as np

SEED_WEIGHT = 0.8
INNER_WEIGHT = 0.5
FIST_SHARE = 0.08
REACH_SHARE = 0.15
HAFT_SHARE = 0.30
RADIUS_MARGIN = 1.3
MIN_LENGTH_SHARE = 0.20


class NoWeapon(ValueError):
    """No weapon was found in the hand: the job's weapon is not modelled in that hand, or is too short to be one."""


def _pieces(mask: np.ndarray, triangles: np.ndarray) -> np.ndarray:
    """Label each masked vertex with its piece along the triangles' edges among masked vertices (-1 for unmasked)."""

    n = len(mask)
    parent = np.arange(n)

    def find(i):
        root = i
        while parent[root] != root:
            root = parent[root]
        while parent[i] != root:
            parent[i], i = root, parent[i]
        return root

    for a, b in np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]]):
        if mask[a] and mask[b]:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra
    return np.array([find(i) if mask[i] else -1 for i in range(n)])


def _weld(rest: np.ndarray, triangles: np.ndarray, height: float) -> np.ndarray:
    """The triangles re-indexed onto one vertex per position, so a UV seam does not split a piece (Tripo splits its vertices at seams)."""

    key = np.round(rest / (1e-5 * height)).astype(np.int64)
    _unique, inverse = np.unique(key, axis=0, return_inverse=True)
    return inverse.ravel(), inverse.ravel()[triangles]


def find_weapon(rest: np.ndarray, family_weight: np.ndarray, palm: np.ndarray, triangles: np.ndarray) -> Dict[str, object]:
    """The weapon held in one hand. `rest` (N, 3) world positions of the rest pose, z up; `family_weight` (N,) each vertex's weight on the
    hand and its finger bones; `palm` the palm's centre; `triangles` (T, 3) vertex indices."""

    rest = np.asarray(rest, float)
    height = float(np.ptp(rest[:, 2]))
    weld, welded_tris = _weld(rest, np.asarray(triangles), height)
    count = int(weld.max()) + 1
    pos = np.zeros((count, 3))
    pos[weld] = rest
    weight = np.zeros(count)
    np.maximum.at(weight, weld, np.asarray(family_weight, float))
    distance = np.linalg.norm(pos - palm, axis=1)
    seed = (weight >= SEED_WEIGHT) & (distance > FIST_SHARE * height)
    labels = _pieces(seed, welded_tris)
    far = np.zeros(count, bool)
    for label in np.unique(labels[labels >= 0]):
        members = labels == label
        if distance[members].max() >= REACH_SHARE * height:
            far |= members
    if not far.any():
        raise NoWeapon(f"nothing held in the hand reaches {REACH_SHARE:.0%} of the height from the palm with {SEED_WEIGHT:.0%} of its weight on "
                       "the hand: the weapon is not modelled in this hand (check tripo.weapon.hand) or the rig did not skin it to the hand")
    near = far & (distance <= HAFT_SHARE * height)
    haft_points = pos[near] if near.sum() >= 6 else pos[far]
    centre = haft_points.mean(axis=0)
    _u, _s, vt = np.linalg.svd(haft_points - centre)
    axis = vt[0]
    offset = pos - centre
    radial = np.linalg.norm(offset - np.outer(offset @ axis, axis), axis=1)
    radius = float(np.percentile(radial[near if near.sum() >= 6 else far], 80))
    inner = (weight >= INNER_WEIGHT) & (distance <= HAFT_SHARE * height) & (radial <= RADIUS_MARGIN * radius)
    weapon_welded = far | inner
    mask = weapon_welded[weld]
    points = rest[mask]
    along = (points - centre) @ axis
    length = float(np.ptp(along))
    if length < MIN_LENGTH_SHARE * height:
        raise NoWeapon(f"the piece held in the hand is {length / height:.0%} of the height long, under {MIN_LENGTH_SHARE:.0%}: not a weapon")
    grip = centre + ((palm - centre) @ axis) * axis
    ends = (points - grip) @ axis
    head = axis if ends.max() >= -ends.min() else -axis  # the head is the end farther from the hand
    _u, _s, vt_all = np.linalg.svd(points - points.mean(axis=0))
    blade = vt_all[1] - (vt_all[1] @ head) * head
    blade = blade / np.linalg.norm(blade)
    return {"mask": mask, "grip": grip, "head_dir": head, "blade": blade, "third": np.cross(head, blade), "radius": radius,
            "length_share": length / height, "vertices": int(mask.sum()), "inner_vertices": int(inner[weld].sum())}


STRAP_WEIGHT = 0.8
STRAP_OFF_BONE_SHARE = 0.05
STRAP_REACH_SHARE = 0.10


def find_strapped(rest: np.ndarray, family_weight: np.ndarray, segment: tuple, triangles: np.ndarray) -> np.ndarray:
    """A shield or buckler modelled on the other forearm or in the other hand: the vertex mask of the pieces skinned to the forearm, hand and
    fingers (`family_weight` at least `STRAP_WEIGHT`) that stand off the forearm-to-hand bone `segment` (elbow, palm) by more than
    `STRAP_OFF_BONE_SHARE` of the height, joined along the triangles, keeping the pieces that reach `STRAP_REACH_SHARE` of the height from
    the bone. Tripo's rig spreads such a piece over the forearm and the hand (the levy's shield: forearm 46%, hand and fingers 54%), so it
    bends at the wrist (edges stretched past three times their length in every clip). Bound wholly to the hand it stays rigid. Empty when
    nothing stands off the arm."""

    rest = np.asarray(rest, float)
    height = float(np.ptp(rest[:, 2]))
    weld, welded_tris = _weld(rest, np.asarray(triangles), height)
    count = int(weld.max()) + 1
    pos = np.zeros((count, 3))
    pos[weld] = rest
    weight = np.zeros(count)
    np.maximum.at(weight, weld, np.asarray(family_weight, float))
    a, b = (np.asarray(p, float) for p in segment)
    ab = b - a
    t = np.clip(((pos - a) @ ab) / max(float(ab @ ab), 1e-12), 0.0, 1.0)
    off = np.linalg.norm(pos - (a + np.outer(t, ab)), axis=1)
    seed = (weight >= STRAP_WEIGHT) & (off > STRAP_OFF_BONE_SHARE * height)
    labels = _pieces(seed, welded_tris)
    keep = np.zeros(count, bool)
    for label in np.unique(labels[labels >= 0]):
        members = labels == label
        if off[members].max() >= STRAP_REACH_SHARE * height:
            keep |= members
    return keep[weld]


CRUMB_MAX_FACES = 64
CRUMB_REACH_SHARE = 0.005


def shield_crumbs(rest: np.ndarray, faces: Sequence[Sequence[int]], in_shield: np.ndarray) -> np.ndarray:
    """The faces the shield cut must take as well: each small piece left in the body (at most `CRUMB_MAX_FACES` faces, joined over welded
    vertices) whose every vertex lies within `CRUMB_REACH_SHARE` of the height of a shield vertex. The strap mask misses such crumbs of the
    shield's own surface, and left in the body on the forearm they drift off the shield as it turns: on a total conversion mod's spear levy
    (2026-12-19) two 4-face pieces and one 22-face piece, all within 0.02% of the shield, drifted 4.9% of the height in the idle (UNIT-LOOSE-PART),
    and bound to the shield they stayed at 0.02%. The body's own pieces are never this small, and a forearm under the shield is one piece
    with the arm."""

    rest = np.asarray(rest, float)
    in_shield = np.asarray(in_shield, bool)
    extra = np.zeros(len(faces), bool)
    if not in_shield.any() or in_shield.all():
        return extra
    height = float(np.ptp(rest[:, 2])) or 1.0
    key = np.round(rest / (1e-5 * height)).astype(np.int64)
    _unique, weld = np.unique(key, axis=0, return_inverse=True)
    weld = weld.ravel()
    shield_points = rest[sorted({v for f, inside in zip(faces, in_shield) if inside for v in f})]
    parent = list(range(len(faces)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    owner: Dict[int, int] = {}
    for index, face in enumerate(faces):
        if in_shield[index]:
            continue
        for v in face:
            other = owner.setdefault(int(weld[v]), index)
            ra, rb = find(other), find(index)
            if ra != rb:
                parent[rb] = ra
    pieces: Dict[int, List[int]] = {}
    for index in range(len(faces)):
        if not in_shield[index]:
            pieces.setdefault(find(index), []).append(index)
    reach = CRUMB_REACH_SHARE * height
    for members in pieces.values():
        if len(members) > CRUMB_MAX_FACES:
            continue
        vertices = sorted({v for i in members for v in faces[i]})
        gaps = np.linalg.norm(rest[vertices][:, None] - shield_points[None], axis=2).min(axis=1)
        if float(gaps.max()) <= reach:
            extra[members] = True
    return extra


GAP_SEARCH_SHARE = 0.15
GAP_MIN_RADII = 2.0


def haft_gap(points: np.ndarray, grip: np.ndarray, axis: np.ndarray, radius: float, height: float):
    """(start, end) along `axis` from `grip` of the gap the fist leaves in the cut haft, or None. Tripo models the fist and the haft as one
    surface, so the faces where they meet stay in the body and the cut weapon has no haft inside the fist: on the spear levy (2026-12-19) a
    gap of 4% of the height that read as a spear in two pieces once it was dropped. Only haft points (within 1.5 radii of the axis) count,
    the gap must lie within `GAP_SEARCH_SHARE` of the height of the grip and be longer than `GAP_MIN_RADII` radii and twice the next longest gap
    there (the haft's own ring spacing)."""

    axis = np.asarray(axis, float) / max(np.linalg.norm(axis), 1e-12)
    rel = np.asarray(points, float) - np.asarray(grip, float)
    along = rel @ axis
    radial = np.linalg.norm(rel - np.outer(along, axis), axis=1)
    s = np.sort(along[radial <= 1.5 * radius])
    if len(s) < 2:
        return None
    gaps = np.diff(s)
    near = (np.abs(s[:-1]) < GAP_SEARCH_SHARE * height) | (np.abs(s[1:]) < GAP_SEARCH_SHARE * height)
    gaps = np.where(near, gaps, 0.0)
    order = np.argsort(gaps)
    i = int(order[-1])
    second = float(gaps[order[-2]]) if len(gaps) > 1 else 0.0
    # longer than a few radii and clearly longer than the haft's own ring spacing
    if gaps[i] <= GAP_MIN_RADII * radius or gaps[i] <= 2.0 * second:
        return None
    return float(s[i]), float(s[i + 1])
