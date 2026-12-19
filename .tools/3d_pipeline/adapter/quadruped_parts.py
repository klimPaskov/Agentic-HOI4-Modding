"""Bind a loose piece of a quadruped to the bone it belongs to, by a rule in the job.

Pure numpy, no Blender: `quadruped_rig.py` applies the result inside Blender and the unit tests run this module on synthetic meshes.
Coordinates are the working frame of `quadruped_layout.py`: +Z up, the ground at the lowest point, the animal facing -Y.

A Smart Mesh animal is dozens of loose shells (hooves, ties, hair wisps), and `quadruped_layout.skin_weights` skins each vertex by where it
lies, not by which skin it belongs to. A hair wisp at the tail's tip that lies beside a hind hoof then follows the hind leg, and the leg
swings it away from the tail (a total conversion mod's lancer's horse, 2026-12-10). Two things fix that. `unify_limbs` runs on every model and makes each loose piece follow one limb. A job rule says which bone a piece follows when the
automatic step cannot know:

    "tripo": {"bind_parts": [{"box": {"x": [0.05, 0.2], "y": [0.3, 0.5], "z": [0.0, 0.25]}, "bone": "Tail_03"}], "bind_parts_reason": "..."}

The box is in shares of the body's height: x from the body's middle plane, y from the middle of its length, z from the ground. A piece
whose bounds lie wholly inside the box follows that bone alone, weight 1. The largest piece, the body, is never bound. A rule that matches
no piece raises an error that lists the loose pieces (`describe`), so a wrong box cannot pass silently. The rig report lists the same
pieces, so the box can be measured from a first run.
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence, Tuple

import numpy as np

WELD = 1e-5  # share of the height: vertices this close are one vertex, because a texture seam splits a vertex into two
MAX_BOUND_PIECES = 64
LISTED_PIECES = 80
AXES = ("x", "y", "z")


class PartsError(ValueError):
    """A bind rule that cannot be applied."""


def piece_labels(points: np.ndarray, triangles: np.ndarray) -> np.ndarray:
    """(N,) a piece number for every vertex: pieces are connected over welded vertices of the triangles."""

    height = max(float(np.ptp(points[:, 2])), 1e-9)
    key = np.round(points / (height * WELD)).astype(np.int64)
    _, welded = np.unique(key, axis=0, return_inverse=True)
    welded = welded.reshape(-1)
    parent = np.arange(int(welded.max()) + 1)

    def find(value: int) -> int:
        while parent[value] != value:
            parent[value] = parent[parent[value]]
            value = parent[value]
        return value

    corners = welded[triangles]
    for a, b in np.concatenate([corners[:, [0, 1]], corners[:, [1, 2]], corners[:, [2, 0]]]):
        ra, rb = find(int(a)), find(int(b))
        if ra != rb:
            parent[ra] = rb
    roots = np.array([find(int(value)) for value in range(len(parent))])
    return np.unique(roots[welded], return_inverse=True)[1].reshape(-1)


def _frame(landmarks: Dict[str, Any], points: np.ndarray) -> Tuple[np.ndarray, float]:
    height = float(landmarks["height"])
    origin = np.array([float(landmarks["centre_x"]), float(landmarks["mid_y"]), float(points[:, 2].min())])
    return origin, max(height, 1e-9)


def describe(points: np.ndarray, triangles: np.ndarray, landmarks: Dict[str, Any], limit: int = LISTED_PIECES, skin: Any = None) -> List[Dict[str, Any]]:
    """The loose pieces (every piece but the largest) with their vertex counts and bounds in the rule's frame, the largest first.

    `skin` is (indices, weights, bone names) when the caller wants each piece's two heaviest bones listed too."""

    labels = piece_labels(points, triangles)
    origin, height = _frame(landmarks, points)
    counts = np.bincount(labels)
    body = int(np.argmax(counts))
    rows = []
    for piece in np.argsort(-counts):
        if piece == body:
            continue
        mine = (points[labels == piece] - origin) / height
        row = {"vertices": int(counts[piece]),
               "box": {axis: [round(float(mine[:, i].min()), 3), round(float(mine[:, i].max()), 3)] for i, axis in enumerate(AXES)}}
        if skin is not None:
            row["bones"] = _heaviest(skin, labels == piece)
        rows.append(row)
        if len(rows) >= limit:
            break
    return rows


def _heaviest(skin: Any, mask: np.ndarray) -> Dict[str, float]:
    """The two bones that carry most of the skin weight of the vertices in `mask`, with their share."""

    indices, weights, names = skin
    total: Dict[str, float] = {}
    for row_index, row_weight in zip(indices[mask].ravel(), weights[mask].ravel()):
        if row_weight > 0:
            total[names[int(row_index)]] = total.get(names[int(row_index)], 0.0) + float(row_weight)
    carried = sum(total.values()) or 1.0
    return {name: round(value / carried, 2) for name, value in sorted(total.items(), key=lambda item: -item[1])[:2]}


def _validate(rules: Any, names: List[str], fixed: Sequence[str] = ()) -> List[Dict[str, Any]]:
    if not isinstance(rules, list) or not 1 <= len(rules) <= 8:
        raise PartsError("bind_parts needs 1 to 8 rules.")
    bones = [name for name in names if name not in fixed]
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("bone") not in bones:
            raise PartsError(f"A bind_parts rule names a deforming bone of the rig: {bones}.")
        box = rule.get("box")
        if not isinstance(box, dict) or set(box) - set(AXES):
            raise PartsError("A bind_parts rule's box has x, y and z ranges.")
        for axis in AXES:
            low, high = box.get(axis, [-10.0, 10.0])
            if not low < high:
                raise PartsError(f"A bind_parts box's {axis} range must be increasing.")
    return rules


def bind_parts(points: np.ndarray, triangles: np.ndarray, names: List[str], rules: Any, landmarks: Dict[str, Any],
               indices: np.ndarray, weights: np.ndarray, fixed: Sequence[str] = ()) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """Give every loose piece inside a rule's box wholly to that rule's bone, the first rule that holds it. Returns the new (indices, weights)
    and a report. `fixed` names the bones that do not deform (Root, Saddle_Node), which no rule may name."""

    rules = _validate(rules, names, fixed)
    labels = piece_labels(points, triangles)
    origin, height = _frame(landmarks, points)
    counts = np.bincount(labels)
    body = int(np.argmax(counts))
    out_i, out_w = indices.copy(), weights.copy()
    matched = [0] * len(rules)
    bound: List[Dict[str, Any]] = []
    for piece in np.flatnonzero(counts):
        if piece == body:
            continue
        mask = labels == piece
        mine = (points[mask] - origin) / height
        lows, highs = mine.min(axis=0), mine.max(axis=0)
        holding = [number for number, rule in enumerate(rules)
                   if all(rule["box"].get(axis, [-10.0, 10.0])[0] <= lows[i] and highs[i] <= rule["box"].get(axis, [-10.0, 10.0])[1]
                          for i, axis in enumerate(AXES))]
        for number in holding:
            matched[number] += 1
        if holding:
            bone = rules[holding[0]]["bone"]
            out_i[mask] = names.index(bone)
            out_w[mask] = 0.0
            out_w[mask, 0] = 1.0
            bound.append({"vertices": int(mask.sum()), "bone": bone})
    if len(bound) > MAX_BOUND_PIECES:
        raise PartsError(f"bind_parts matched {len(bound)} pieces; at most {MAX_BOUND_PIECES}. Narrow the boxes.")
    missing = [number for number, count in enumerate(matched) if count == 0]
    if missing:
        raise PartsError(f"bind_parts rules {missing} matched no loose piece; the pieces are {describe(points, triangles, landmarks)}")
    return out_i, out_w, {"bound_pieces": bound}


LIMB_PREFIXES = ("Tail_", "Front_Left_", "Front_Right_", "Rear_Left_", "Rear_Right_")
LIMB_MAJORITY = 0.5  # a loose piece belongs to the limb that holds more than this share of all its weight
DONOR_BLOCK = 4_000_000  # coordinates per block of the nearest-vertex search, about 32 MB
FOREIGN_SHARE = 0.5  # a vertex is foreign when this share of its weight is on another limb


def _limb_of(name: str) -> int:
    for number, prefix in enumerate(LIMB_PREFIXES):
        if name.startswith(prefix):
            return number
    return -1


def unify_limbs(points: np.ndarray, triangles: np.ndarray, names: List[str], indices: np.ndarray,
                weights: np.ndarray) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """Make each loose piece follow one limb: a vertex of a piece that the position-based weights gave to another limb takes the weights of
    the nearest vertex of the piece that is on the piece's own limb.

    The weights go by where a vertex lies, so a tail's end that hangs beside a hind leg was skinned to the leg. The leg swing then tore
    that end from the rest of the tail (a total conversion mod's lancer's horse, UNIT-LOOSE-PART, 2026-12-10). A piece's limb is the one holding most of its
    weight (the tail, a leg). Body bones (Pelvis, Spine, Chest, the neck) count for no limb but do count in the whole, so barding or a mane
    that lies mostly on the body is left as it is. The largest piece (the body) is never touched."""

    limb_of_bone = np.array([_limb_of(name) for name in names])
    labels = piece_labels(points, triangles)
    counts = np.bincount(labels)
    body = int(np.argmax(counts))
    out_i, out_w = indices.copy(), weights.copy()
    limb_weight = np.zeros((len(points), len(LIMB_PREFIXES)))
    for number in range(len(LIMB_PREFIXES)):
        limb_weight[:, number] = np.where(limb_of_bone[indices] == number, weights, 0.0).sum(axis=1)
    fixed: List[Dict[str, Any]] = []
    for piece in np.flatnonzero(counts):
        if piece == body:
            continue
        mask = np.flatnonzero(labels == piece)
        share = limb_weight[mask].sum(axis=0)
        if share.max() <= LIMB_MAJORITY * max(float(weights[mask].sum()), 1e-9):
            continue
        limb = int(np.argmax(share))
        total = weights[mask].sum(axis=1)
        foreign = limb_weight[mask].sum(axis=1) - limb_weight[mask, limb] >= FOREIGN_SHARE * np.maximum(total, 1e-9)
        own = limb_weight[mask, limb] >= FOREIGN_SHARE * np.maximum(total, 1e-9)
        if not foreign.any() or not own.any():
            continue
        targets, donors = mask[foreign], mask[own]
        block = max(1, DONOR_BLOCK // (3 * len(donors)))
        for start in range(0, len(targets), block):
            chunk = targets[start:start + block]
            nearest = donors[np.argmin(np.linalg.norm(points[chunk][:, None] - points[donors][None], axis=2), axis=1)]
            out_i[chunk], out_w[chunk] = indices[nearest], weights[nearest]
        fixed.append({"vertices": int(foreign.sum()), "limb": LIMB_PREFIXES[limb].rstrip("_")})
    return out_i, out_w, {"unified_pieces": fixed}
