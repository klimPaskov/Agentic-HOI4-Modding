"""Bind a new body to vanilla's skeleton by transferring vanilla's skin weights. Numpy only, no Blender, no other kit import.

The vanilla rig trial (D-329): a rifleman made without a weapon takes the German infantry skeleton and plays the vanilla rifle clips, so
only the body is made. The new mesh is first fitted to vanilla's rest pose (`fit_to_vanilla`, `pose_arms`), then every new vertex takes the
weights of the nearest point on vanilla's surface (`transfer_weights`: the barycentric blend of that triangle's three vertices, at most four
influences, normalised). `fit_report` says how good the fit is and `proportion_report` names a subject too far from vanilla to bind.

Every function takes plain arrays and an `Axes` (which array column is up, sideways and forward), so the same code runs on a vanilla `.mesh`
read with `pdx_deform.load_mesh` (Y up, `FILE_AXES`) and on vertices read from Blender (Z up, `BLENDER_AXES`). It lives in the flat Blender
adapter folder, imports only numpy, and `adapter/vanilla_rig_bind.py` calls it inside Blender. `lib/vanilla_bind_check.py` runs its
skeleton comparison on exported files.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

MAX_INFLUENCES = 4
MIN_WEIGHT = 0.01  # an influence below this share is dropped before the weights are normalised
FAR_SHARE_OF_HEIGHT = 0.03  # a new vertex farther than this share of the vanilla height from vanilla's surface counts as far
FAR_VERTEX_LIMIT = 0.10  # more than this share of far vertices fails the fit
COVERED_MIN_VERTICES = 3  # a vanilla bone needs at least this many new vertices bound mainly to it
PROPORTION_LIMIT = 1.3  # a measure more than this factor above or below vanilla's marks the subject too far to bind
SHOULDER_BAND = 0.04  # half height of the band, as a share of the height, in which the shoulder width is measured
TORSO_BAND = (0.30, 0.70)  # the share of the height used to centre a body on another
CHAMFER_SAMPLE = 600


@dataclass(frozen=True)
class Axes:
    up: int
    side: int
    front: int


FILE_AXES = Axes(up=1, side=0, front=2)  # a vanilla .mesh file: Y up, the left arm on +X
BLENDER_AXES = Axes(up=2, side=0, front=1)  # Blender after io_pdx_mesh's import: Z up, the left arm on +X


# ---------------------------------------------------------------------------------------------------------------------------------
# Nearest point on a triangle mesh
# ---------------------------------------------------------------------------------------------------------------------------------


def _closest_barycentric(p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Barycentric coordinates (u, v, w) of the closest point of each triangle to each point. `p` is (n, 1, 3), a, b and c are (1, T, 3)."""

    ab, ac = b - a, c - a
    ap = p - a
    d1, d2 = (ab * ap).sum(-1), (ac * ap).sum(-1)
    bp = p - b
    d3, d4 = (ab * bp).sum(-1), (ac * bp).sum(-1)
    cp = p - c
    d5, d6 = (ab * cp).sum(-1), (ac * cp).sum(-1)
    vc = d1 * d4 - d3 * d2
    vb = d5 * d2 - d1 * d6
    va = d3 * d6 - d5 * d4

    def ratio(top, bottom):
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where(bottom != 0.0, top / bottom, 0.0)

    total = va + vb + vc
    v = ratio(vb, total)
    w = ratio(vc, total)
    u = 1.0 - v - w
    # Regions from the lowest priority to the highest, so a later assignment wins (Ericson, Real-Time Collision Detection 5.1.5).
    edge_bc = (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0)
    t = ratio(d4 - d3, (d4 - d3) + (d5 - d6))
    u, v, w = np.where(edge_bc, 0.0, u), np.where(edge_bc, 1.0 - t, v), np.where(edge_bc, t, w)
    corner_c = (d6 >= 0) & (d5 <= d6)
    u, v, w = np.where(corner_c, 0.0, u), np.where(corner_c, 0.0, v), np.where(corner_c, 1.0, w)
    edge_ac = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
    t = ratio(d2, d2 - d6)
    u, v, w = np.where(edge_ac, 1.0 - t, u), np.where(edge_ac, 0.0, v), np.where(edge_ac, t, w)
    edge_ab = (vc <= 0) & (d1 >= 0) & (d3 <= 0)
    t = ratio(d1, d1 - d3)
    u, v, w = np.where(edge_ab, 1.0 - t, u), np.where(edge_ab, t, v), np.where(edge_ab, 0.0, w)
    corner_b = (d3 >= 0) & (d4 <= d3)
    u, v, w = np.where(corner_b, 0.0, u), np.where(corner_b, 1.0, v), np.where(corner_b, 0.0, w)
    corner_a = (d1 <= 0) & (d2 <= 0)
    u, v, w = np.where(corner_a, 1.0, u), np.where(corner_a, 0.0, v), np.where(corner_a, 0.0, w)
    return u, v, w


def nearest_surface(points: np.ndarray, positions: np.ndarray, triangles: np.ndarray, budget: int = 1_500_000) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """For each point the closest triangle, the barycentric coordinates (n, 3) of the closest point on it and the distance."""

    points = np.asarray(points, dtype=float).reshape(-1, 3)
    positions = np.asarray(positions, dtype=float)
    triangles = np.asarray(triangles, dtype=np.int64).reshape(-1, 3)
    if len(triangles) == 0:
        raise ValueError("the vanilla mesh has no triangles")
    a, b, c = (positions[triangles[:, k]][None] for k in range(3))
    chunk = max(1, budget // len(triangles))
    index = np.zeros(len(points), dtype=np.int64)
    bary = np.zeros((len(points), 3))
    distance = np.zeros(len(points))
    for start in range(0, len(points), chunk):
        p = points[start : start + chunk, None, :]
        u, v, w = _closest_barycentric(p, a, b, c)
        closest = u[..., None] * a + v[..., None] * b + w[..., None] * c
        d2 = ((closest - p) ** 2).sum(-1)
        best = d2.argmin(axis=1)
        rows = np.arange(len(best))
        index[start : start + chunk] = best
        bary[start : start + chunk] = np.stack([u[rows, best], v[rows, best], w[rows, best]], axis=1)
        distance[start : start + chunk] = np.sqrt(d2[rows, best])
    return index, bary, distance


# ---------------------------------------------------------------------------------------------------------------------------------
# The weight transfer
# ---------------------------------------------------------------------------------------------------------------------------------


@dataclass
class Transfer:
    joints: np.ndarray  # (V, 4) vanilla bone indices, -1 for none
    weights: np.ndarray  # (V, 4), each row sums to 1 (or to 0 when nothing was transferred)
    distance: np.ndarray  # (V,) distance to vanilla's surface
    triangle: np.ndarray  # (V,) the vanilla triangle each vertex took its weights from
    unweighted: int = 0  # vertices whose nearest vanilla triangle carried no weight at all


def dense_weights(joints: np.ndarray, weights: np.ndarray, bone_count: int) -> np.ndarray:
    """(V, B) weights from the (V, 4) joint and weight columns a `pdx_deform.SkinnedMesh` holds."""

    joints = np.asarray(joints, dtype=np.int64)
    weights = np.asarray(weights, dtype=float)
    dense = np.zeros((len(joints), bone_count))
    rows = np.repeat(np.arange(len(joints)), joints.shape[1])
    flat_j, flat_w = joints.reshape(-1), weights.reshape(-1)
    keep = flat_j >= 0
    np.add.at(dense, (rows[keep], flat_j[keep]), flat_w[keep])
    return dense


def top_influences(dense: np.ndarray, limit: int = MAX_INFLUENCES, minimum: float = MIN_WEIGHT) -> Tuple[np.ndarray, np.ndarray]:
    """The `limit` largest weights of each row, those under `minimum` dropped, the rest normalised to sum to one."""

    count = min(limit, dense.shape[1])
    order = np.argsort(-dense, axis=1)[:, :count]
    rows = np.arange(len(dense))[:, None]
    weights = dense[rows, order].copy()
    weights[weights < minimum] = 0.0
    total = weights.sum(axis=1, keepdims=True)
    weights = np.divide(weights, total, out=np.zeros_like(weights), where=total > 0)
    joints = np.where(weights > 0, order, -1)
    if count < limit:
        joints = np.pad(joints, ((0, 0), (0, limit - count)), constant_values=-1)
        weights = np.pad(weights, ((0, 0), (0, limit - count)))
    return joints.astype(np.int64), weights


def transfer_weights(
    new_positions: np.ndarray,
    vanilla_positions: np.ndarray,
    vanilla_triangles: np.ndarray,
    vanilla_joints: np.ndarray,
    vanilla_weights: np.ndarray,
    bone_count: int,
) -> Transfer:
    """Give each new vertex the weights of the nearest point on vanilla's surface, blended by that point's barycentric coordinates."""

    triangles = np.asarray(vanilla_triangles, dtype=np.int64).reshape(-1, 3)
    dense = dense_weights(vanilla_joints, vanilla_weights, bone_count)
    index, bary, distance = nearest_surface(new_positions, vanilla_positions, triangles)
    corners = triangles[index]
    blended = sum(bary[:, k, None] * dense[corners[:, k]] for k in range(3))
    joints, weights = top_influences(blended)
    return Transfer(joints=joints, weights=weights, distance=distance, triangle=index, unweighted=int((weights.sum(axis=1) == 0).sum()))


# ---------------------------------------------------------------------------------------------------------------------------------
# Fitting the new body to vanilla's rest pose
# ---------------------------------------------------------------------------------------------------------------------------------


def height(positions: np.ndarray, axes: Axes) -> float:
    column = np.asarray(positions)[:, axes.up]
    return float(column.max() - column.min()) if len(column) else 0.0


def _torso_centre(positions: np.ndarray, axes: Axes) -> np.ndarray:
    low = positions[:, axes.up].min()
    span = height(positions, axes)
    band = positions[(positions[:, axes.up] >= low + TORSO_BAND[0] * span) & (positions[:, axes.up] <= low + TORSO_BAND[1] * span)]
    if not len(band):
        band = positions
    return (band.min(axis=0) + band.max(axis=0)) / 2.0


def rotate_yaw(positions: np.ndarray, axes: Axes, quarter_turns: int, centre: np.ndarray) -> np.ndarray:
    """Turn the points about the up axis through `centre` by a multiple of 90 degrees."""

    out = np.array(positions, dtype=float)
    side, front = out[:, axes.side] - centre[axes.side], out[:, axes.front] - centre[axes.front]
    turns = quarter_turns % 4
    new_side, new_front = [(side, front), (-front, side), (-side, -front), (front, -side)][turns]
    out[:, axes.side], out[:, axes.front] = new_side + centre[axes.side], new_front + centre[axes.front]
    return out


def chamfer(a: np.ndarray, b: np.ndarray, sample: int = CHAMFER_SAMPLE) -> float:
    """Mean distance from a spread sample of `a` to its nearest point of `b`."""

    pick = np.linspace(0, len(a) - 1, min(sample, len(a))).astype(np.int64)
    reference = b[np.linspace(0, len(b) - 1, min(sample * 4, len(b))).astype(np.int64)]
    d2 = ((a[pick][:, None, :] - reference[None, :, :]) ** 2).sum(-1)
    return float(np.sqrt(d2.min(axis=1)).mean())


def fit_to_vanilla(new_positions: np.ndarray, vanilla_positions: np.ndarray, axes: Axes) -> Tuple[np.ndarray, Dict[str, object]]:
    """Scale the new body to vanilla's height, stand its feet on vanilla's feet, centre its torso on vanilla's and turn it to the facing
    (a multiple of 90 degrees) whose surface lies nearest to vanilla's. Returns the fitted positions and what was done."""

    new = np.asarray(new_positions, dtype=float)
    vanilla = np.asarray(vanilla_positions, dtype=float)
    if height(new, axes) <= 0 or height(vanilla, axes) <= 0:
        raise ValueError("both meshes need a height")
    scale = height(vanilla, axes) / height(new, axes)
    scaled = new * scale
    shift = np.zeros(3)
    shift[axes.up] = vanilla[:, axes.up].min() - scaled[:, axes.up].min()
    scaled = scaled + shift
    target = _torso_centre(vanilla, axes)
    best: Optional[Tuple[float, int, np.ndarray, np.ndarray]] = None
    for turns in range(4):
        centre = _torso_centre(scaled, axes)
        turned = rotate_yaw(scaled, axes, turns, centre)
        move = np.zeros(3)
        for axis in (axes.side, axes.front):
            move[axis] = target[axis] - _torso_centre(turned, axes)[axis]
        placed = turned + move
        score = chamfer(placed, vanilla)
        if best is None or score < best[0]:
            best = (score, turns, placed, move)
    score, turns, placed, move = best
    return placed, {"scale": scale, "yaw_degrees": 90 * turns, "translation": (shift + move).tolist(), "chamfer": score}


def arm_angle(shoulder: np.ndarray, hand: np.ndarray, axes: Axes) -> float:
    """The angle in degrees an arm hangs below horizontal: 0 for a T pose, 90 for an arm straight down."""

    drop = float(shoulder[axes.up] - hand[axes.up])
    reach = abs(float(hand[axes.side] - shoulder[axes.side]))
    return float(np.degrees(np.arctan2(drop, reach)))


def pose_arms(positions: np.ndarray, axes: Axes, pivots: Dict[str, np.ndarray], degrees: float, blend: float, lowest: float) -> np.ndarray:
    """Lower both arms of a T-posed body by `degrees` about the shoulder pivots (`pivots["left"]`, `pivots["right"]`, the left arm on +side).
    A vertex turns by the full angle `blend` beyond its pivot and by a smooth share of it inside that, and vertices below `lowest`
    (an up coordinate, the hip height) never move, so the legs stay where they are."""

    out = np.array(positions, dtype=float)
    theta = np.radians(degrees)
    for sign, name in ((1.0, "left"), (-1.0, "right")):
        pivot = np.asarray(pivots[name], dtype=float)
        x = sign * (out[:, axes.side] - pivot[axes.side])
        z = out[:, axes.up] - pivot[axes.up]
        t = np.clip(x / max(blend, 1e-9), 0.0, 1.0)
        t = t * t * (3.0 - 2.0 * t)
        t = np.where(out[:, axes.up] >= lowest, t, 0.0)
        angle = theta * t
        new_x = x * np.cos(angle) + z * np.sin(angle)
        new_z = -x * np.sin(angle) + z * np.cos(angle)
        moved = t > 0
        out[moved, axes.side] = pivot[axes.side] + sign * new_x[moved]
        out[moved, axes.up] = pivot[axes.up] + new_z[moved]
    return out


# ---------------------------------------------------------------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------------------------------------------------------------


def dominant_bone(joints: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """(V,) the bone with the largest weight of each vertex, -1 for an unweighted one."""

    best = weights.argmax(axis=1)
    rows = np.arange(len(joints))
    return np.where(weights[rows, best] > 0, joints[rows, best], -1)


def fit_report(
    transfer: Transfer,
    vanilla_height: float,
    bones: Sequence[str],
    vanilla_joints: np.ndarray,
    vanilla_weights: np.ndarray,
    far_share: float = FAR_SHARE_OF_HEIGHT,
    far_limit: float = FAR_VERTEX_LIMIT,
) -> Dict[str, object]:
    """How well the new body sits on vanilla's surface and which bones it drives.

    `far_vertices` is the share of new vertices farther than `far_share` of the vanilla height from vanilla's surface. `coverage` is, per
    bone, the share of new vertices that bone drives most. `uncovered_bones` are bones vanilla drives that fewer than `COVERED_MIN_VERTICES`
    new vertices follow (a hand or a foot the new body does not reach)."""

    count = len(transfer.distance)
    limit = far_share * vanilla_height
    far = float((transfer.distance > limit).sum()) / max(count, 1)
    dominant = dominant_bone(transfer.joints, transfer.weights)
    coverage = {name: round(float((dominant == i).sum()) / max(count, 1), 5) for i, name in enumerate(bones) if (dominant == i).any()}
    vanilla_dominant = dominant_bone(np.asarray(vanilla_joints), np.asarray(vanilla_weights))
    used = {int(i) for i in np.unique(vanilla_dominant) if i >= 0}
    uncovered = [bones[i] for i in sorted(used) if int((dominant == i).sum()) < COVERED_MIN_VERTICES]
    problems: List[str] = []
    if far > far_limit:
        problems.append(f"{far:.0%} of the vertices lie farther than {far_share:.0%} of the height from vanilla's surface (limit {far_limit:.0%})")
    if transfer.unweighted:
        problems.append(f"{transfer.unweighted} vertices took no weight")
    if uncovered:
        problems.append("no vertices follow " + ", ".join(uncovered))
    return {
        "vertices": count,
        "far_distance": limit,
        "far_vertices": round(far, 5),
        "distance_mean_share": round(float(transfer.distance.mean() / vanilla_height), 5) if count else 0.0,
        "distance_max_share": round(float(transfer.distance.max() / vanilla_height), 5) if count else 0.0,
        "unweighted_vertices": transfer.unweighted,
        "coverage": coverage,
        "uncovered_bones": uncovered,
        "problems": problems,
        "passed": not problems,
    }


def measure(positions: np.ndarray, axes: Axes, shoulder_share: float) -> Dict[str, float]:
    """The measures that decide whether a body can wear vanilla's skin, all as shares of the height: the width across the shoulder band
    (`shoulder_share` is the shoulder's height as a share of the height), the width of the whole body (the arm span) and its depth."""

    positions = np.asarray(positions, dtype=float)
    low, span = positions[:, axes.up].min(), height(positions, axes)
    if span <= 0:
        raise ValueError("the mesh has no height")
    centre = low + shoulder_share * span
    band = positions[np.abs(positions[:, axes.up] - centre) <= SHOULDER_BAND * span]
    if not len(band):
        band = positions
    return {
        "height": span,
        "shoulder_width": float(np.ptp(band[:, axes.side])) / span,
        "span": float(np.ptp(positions[:, axes.side])) / span,
        "depth": float(np.ptp(positions[:, axes.front])) / span,
    }


def bone_proportions(positions: Dict[str, np.ndarray], axes: Axes, mesh_height: float) -> Dict[str, float]:
    """Vanilla's proportions from its bone positions (bone name -> rest position): the shoulder height as a share of `mesh_height`, the
    distance between the two upper-arm joints, the arm length (shoulder to elbow to hand) and the angle the arm hangs at."""

    left, right = positions["LeftArm"], positions["RightArm"]
    chain = [positions[n] for n in ("LeftArm", "LeftForeArm", "LeftHand")]
    length = sum(float(np.linalg.norm(chain[i + 1] - chain[i])) for i in range(2))
    low = min(float(p[axes.up]) for p in positions.values())
    return {
        "shoulder_share": (float(left[axes.up]) - low) / mesh_height,
        "shoulder_width": float(np.linalg.norm(left - right)) / mesh_height,
        "arm_length": length / mesh_height,
        "arm_angle_degrees": arm_angle(left, positions["LeftHand"], axes),
    }


def arm_reach(positions: np.ndarray, dominant: np.ndarray, arm_bones: Sequence[int], shoulder: np.ndarray) -> float:
    """The farthest a vertex that an arm bone drives lies from the shoulder joint: an arm length measured on the mesh itself."""

    mask = np.isin(dominant, list(arm_bones))
    if not mask.any():
        return 0.0
    return float(np.linalg.norm(np.asarray(positions)[mask] - shoulder, axis=1).max())


def proportion_report(new: Dict[str, float], vanilla: Dict[str, float], limit: float = PROPORTION_LIMIT, reach: Optional[Tuple[float, float]] = None) -> Dict[str, object]:
    """Compare the measures of the fitted new body with vanilla's, measured the same way on vanilla's own mesh. Each ratio is new over
    vanilla. A ratio beyond `limit` (or its inverse) names that measure as too far from vanilla to bind. `reach` is the arm reach of the
    new body and of vanilla, each as a share of its height."""

    ratios = {key: new[key] / vanilla[key] for key in ("shoulder_width", "span", "depth") if vanilla.get(key)}
    if reach and reach[1] > 0:
        ratios["arm_reach"] = reach[0] / reach[1]
    far = {key: round(value, 3) for key, value in ratios.items() if value > limit or value < 1.0 / limit}
    names = {"shoulder_width": "shoulders", "span": "arm span", "depth": "chest depth", "arm_reach": "arms"}
    problems = [f"{names[key]} {value:.2f} times vanilla's, beyond {limit:.2f}" for key, value in far.items()]
    return {"ratios": {key: round(value, 3) for key, value in ratios.items()}, "limit": limit, "too_far": far, "problems": problems, "passed": not problems}


def skeleton_unchanged(exported, vanilla, tolerance: float = 1e-5) -> List[str]:
    """Differences between two skeletons (any object with `bones`, `parents` and `inverse_bind`, as `pdx_deform.SkinnedMesh`): a bone that is
    missing, extra, reparented or whose inverse bind matrix moved. An empty list means the export kept vanilla's skeleton."""

    def table(mesh):
        names = list(mesh.bones)
        return {name: (names[mesh.parents[i]] if mesh.parents[i] >= 0 else None, np.asarray(mesh.inverse_bind[i], dtype=float)) for i, name in enumerate(names)}

    a, b = table(exported), table(vanilla)
    problems = [f"bone {name} is missing from the export" for name in b if name not in a]
    problems += [f"bone {name} is not in vanilla's skeleton" for name in a if name not in b]
    for name in b:
        if name not in a:
            continue
        if a[name][0] != b[name][0]:
            problems.append(f"bone {name} has parent {a[name][0]}, vanilla's is {b[name][0]}")
        elif float(np.abs(a[name][1] - b[name][1]).max()) > tolerance:
            problems.append(f"bone {name} has a different inverse bind matrix")
    return problems


def bind(
    new_positions: np.ndarray,
    new_triangles: np.ndarray,
    vanilla_positions: np.ndarray,
    vanilla_triangles: np.ndarray,
    vanilla_joints: np.ndarray,
    vanilla_weights: np.ndarray,
    bones: Sequence[str],
    bone_positions: Dict[str, np.ndarray],
    axes: Axes,
    source_arm_degrees: float = 0.0,
    limit: float = PROPORTION_LIMIT,
) -> Dict[str, object]:
    """The whole plan on arrays: fit, pose the arms, transfer, report. Returns the fitted positions, the transfer and both reports.

    `source_arm_degrees` is the angle the new body's arms hang at (0 for a T pose). `passed` needs both the fit and the proportions to pass,
    and the proportion report names each measure that is too far from vanilla."""

    vanilla_positions = np.asarray(vanilla_positions, dtype=float)
    vh = height(vanilla_positions, axes)
    proportions_vanilla = bone_proportions(bone_positions, axes, vh)
    fitted, fit = fit_to_vanilla(new_positions, vanilla_positions, axes)
    degrees = proportions_vanilla["arm_angle_degrees"] - source_arm_degrees
    if abs(degrees) > 0.5:
        pivots = {"left": bone_positions["LeftArm"], "right": bone_positions["RightArm"]}
        blend = 0.25 * float(np.linalg.norm(np.asarray(bone_positions["LeftArm"]) - np.asarray(bone_positions["RightArm"])))
        hip = float(bone_positions["Hip"][axes.up]) if "Hip" in bone_positions else float(vanilla_positions[:, axes.up].min()) + 0.5 * vh
        fitted = pose_arms(fitted, axes, pivots, degrees, blend, hip)
    fit["arm_degrees_applied"] = degrees
    transfer = transfer_weights(fitted, vanilla_positions, vanilla_triangles, vanilla_joints, vanilla_weights, len(bones))
    report = fit_report(transfer, vh, bones, vanilla_joints, vanilla_weights)
    share = proportions_vanilla["shoulder_share"]
    new_measure, vanilla_measure = measure(fitted, axes, share), measure(vanilla_positions, axes, share)
    index = {name: i for i, name in enumerate(bones)}
    arm_bones = [index[n] for n in ("LeftArm", "LeftForeArm", "LeftHand") if n in index]
    shoulder = np.asarray(bone_positions["LeftArm"], dtype=float)
    vanilla_dominant = dominant_bone(np.asarray(vanilla_joints), np.asarray(vanilla_weights))
    reach = (
        arm_reach(fitted, dominant_bone(transfer.joints, transfer.weights), arm_bones, shoulder) / vh,
        arm_reach(vanilla_positions, vanilla_dominant, arm_bones, shoulder) / vh,
    )
    proportions = proportion_report(new_measure, vanilla_measure, limit, reach)
    proportions["vanilla_bones"] = {key: round(float(value), 4) for key, value in proportions_vanilla.items()}
    proportions["new"] = {key: round(float(value), 4) for key, value in new_measure.items()}
    proportions["vanilla"] = {key: round(float(value), 4) for key, value in vanilla_measure.items()}
    return {"positions": fitted, "transfer": transfer, "fit": fit, "fit_report": report, "proportions": proportions, "passed": bool(report["passed"] and proportions["passed"])}
