"""Fit the rigid cab, suspension and road wheels of a transport truck in Blender coordinates."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np

from lib import static_kinds as sk


def cab_at_low_end(points: np.ndarray, along: int) -> bool:
    """A tandem axle is at the back. On a two-axle lorry the front axle sits closer to its bumper.

    With similar overhangs, look for the narrow bonnet and the broad load bed. The caller also accepts
    an explicit front for a cab-over or another body with unusual proportions.
    """

    low, span = points.min(axis=0), np.maximum(np.ptp(points, axis=0), 1e-9)
    normal = (points - low) / span
    road = np.sort(normal[normal[:, 2] < 0.055, along])
    groups = np.split(road, np.where(np.diff(road) > 0.025)[0] + 1)
    contacts = [float(np.median(row)) for row in groups if len(row) >= max(2, 0.03 * len(road))]
    if len(contacts) >= 3:
        gaps = np.diff(contacts)
        if max(gaps[0], gaps[-1]) > 1.5 * min(gaps[0], gaps[-1]):
            return bool(gaps[0] > gaps[-1])
    if len(contacts) >= 2:
        first, last = contacts[0], 1 - contacts[-1]
        if abs(first - last) > 0.06:
            return first < last
    ends = [normal[mask] for mask in (normal[:, along] < 0.18, normal[:, along] > 0.82)]
    widths = []
    for end in ends:
        upper = end[end[:, 2] > 0.45, 1 - along]
        widths.append(float(np.ptp(np.percentile(upper, [3, 97]))) if len(upper) else 0.0)
    if abs(widths[0] - widths[1]) > 0.1:
        return widths[0] < widths[1]
    return bool(np.percentile(ends[0][:, 2], 95) < np.percentile(ends[1][:, 2], 95))


def road_wheels(points: np.ndarray, triangles: np.ndarray, rule: dict) -> List[dict]:
    """Separate wheels which reach the road. A spare tyre or round fuel tank stays with the chassis."""

    gear = sk.running_gear(points, triangles, rule)
    ground = points[:, 2].min()
    wheels = [w for w in gear["wheels"] if points[w["vertices"], 2].min() - ground < 0.15 * w["radius"]]
    # A small hub or bolt is below the calibrated tyre diameter. Carry the entire detached
    # shell if it lies on the wheel face. An axle spanning both sides stays on the chassis.
    from lib import tripo_shape

    tolerance = float(np.ptp(points, axis=0).max()) * 1e-5
    welded = tripo_shape.weld(points, tolerance)
    assigned = {int(i) for wheel in wheels for i in wheel["vertices"]}
    for shell in tripo_shape.shells(points, triangles, tolerance):
        indices = np.flatnonzero(np.isin(welded, shell))
        if not len(indices) or int(indices[0]) in assigned:
            continue
        for wheel in wheels:
            local = points[indices] - wheel["centre"]
            if np.abs(local[:, 0]).max() < 0.7 * wheel["radius"] and np.linalg.norm(local[:, 1:], axis=1).max() < 0.8 * wheel["radius"]:
                wheel["vertices"] = np.concatenate((wheel["vertices"], indices))
                break
    return wheels


def axle_problem(wheels: List[dict], mid: float) -> str:
    """The two sides need matching wheel positions, including any tandem axles."""

    left = [w for w in wheels if w["centre"][0] > mid]
    right = [w for w in wheels if w["centre"][0] < mid]
    if len(left) != len(right) or len(left) < 2:
        return f"found {len(left)} left and {len(right)} right road wheels, expected at least two complete axles"
    for a, b in zip(left, right):
        radius = max(a["radius"], b["radius"])
        if abs(a["centre"][1] - b["centre"][1]) > 0.35 * radius or abs(a["radius"] - b["radius"]) > 0.2 * radius:
            return "the left and right wheels do not line up across each axle"
    return ""


def fitted_axles(samples: np.ndarray, rule: dict) -> List[dict]:
    """Fit road circles to both sides of a single skin, even below a long continuous load bed.

    Start at the separate ground contacts, not the silhouette of the whole vehicle. For a circle
    touching the road each tread sample (y, z) votes for r = ((y - axle)**2 + z**2) / (2*z).
    Accept only complete pairs with a rim in at least eleven of twelve sectors on each side.
    """

    low, high = samples.min(axis=0), samples.max(axis=0)
    mid, half = (low[0] + high[0]) / 2, (high[0] - low[0]) / 2
    length = high[1] - low[1]
    r_min, r_max = np.array(rule["diameter_share"]) * length / 2
    wheels = []
    for sign in (-1, 1):
        flank = samples[sign * (samples[:, 0] - mid) > rule["x_share"] * half]
        height = flank[:, 2] - low[2]
        contact = np.sort(flank[height < 0.006 * length, 1])
        for footprint in np.split(contact, np.where(np.diff(contact) > 0.025 * length)[0] + 1):
            if len(footprint) < 5:
                continue
            along = (footprint.min() + footprint.max()) / 2
            lower = (height > 0.006 * length) & (height < r_max) & (np.abs(flank[:, 1] - along) < r_max)
            y, z = flank[lower, 1], height[lower]
            bins = np.linspace(r_min, r_max, 49)
            best = None
            for axle in np.linspace(along - 0.009 * length, along + 0.009 * length, 13):
                votes = ((y - axle)**2 + z**2) / (2 * z)
                counts, _ = np.histogram(votes, bins=bins)
                peaks = np.convolve(counts, [1, 1, 1], mode="valid")
                index = int(np.argmax(peaks))
                if peaks[index] < 12:
                    continue
                radius = float(np.median(votes[(votes >= bins[index]) & (votes <= bins[index + 3])]))
                centre = np.array([0., axle, low[2] + radius])
                radial = np.linalg.norm(flank[:, 1:] - centre[1:], axis=1)
                score = peaks[index] + np.count_nonzero((height < radius) & (np.abs(radial - radius) < 0.035 * radius))
                if (best is None or score > best[0]) and sk._sectors(flank, centre, radius) >= sk.FUSED_SECTORS:
                    best = score, centre, radius, radial
            if not best:
                continue
            _, centre, radius, radial = best
            tyre = flank[(height < 0.65 * radius) & (radial < 1.05 * radius)]
            if not len(tyre):
                continue
            inside, outside = np.percentile(sign * (tyre[:, 0] - mid), [2, 98])
            if not 0.12 * radius < outside - inside < 1.8 * radius:
                continue
            centre[0] = mid + sign * (inside + outside) / 2
            wheels.append(dict(centre=centre, radius=radius, inner=float(mid + sign * (inside - 0.08 * radius)), side=sign))
    wheels.sort(key=lambda wheel: (wheel["centre"][1], wheel["centre"][0]))
    return [] if axle_problem(wheels, mid) else wheels


def detail_vertices(points, triangles, axles, target):
    """Keep textured hub discs and long canvas panel edges during collapse reduction.

    Both features are nearly planar. A purely geometric reducer can combine several
    differently painted triangles without changing the silhouette. Spend at most a third
    of the target vertex count on their corners, prioritising the rotating hub faces.
    """
    triangles = np.asarray(triangles)
    span = np.ptp(points, axis=0)
    edges = points[triangles]
    lengths = np.linalg.norm(edges - np.roll(edges, 1, axis=1), axis=2).max(axis=1)
    high = edges[:, :, 2].mean(axis=1) > points[:, 2].min() + 0.6 * span[2]
    scores = np.zeros(len(points))
    np.maximum.at(scores, triangles, np.where(high & (lengths > 0.05 * span[1]), lengths, 0)[:, None])
    for axle in axles:
        delta = points - axle["centre"]
        rim = np.linalg.norm(delta[:, 1:], axis=1) < 0.76 * axle["radius"]
        outside = axle["side"] * delta[:, 0] > 0.15 * axle["radius"]
        scores[rim & outside] = 2 * span[1]
    chosen = np.flatnonzero(scores > 0)
    return chosen[np.argsort(-scores[chosen], kind="stable")[:target // 6]].tolist()


def split_wheels(points, triangles, fitted):
    """Assign the whole separated tyre shell, including its cap. Reject a wheel still joined to the cab."""

    labels = sk._pieces(len(points), triangles)
    found = []
    for wheel in fitted:
        centre, radius, sign = wheel["centre"], wheel["radius"], wheel["side"]
        radial = np.linalg.norm(points[:, 1:] - centre[1:], axis=1)
        mask = (radial < 1.13 * radius) & (sign * (points[:, 0] - wheel["inner"]) > -0.02 * radius)
        whole = mask & ~np.isin(labels, np.unique(labels[~mask]))
        if sk._sectors(points[whole], centre, radius) < sk.FUSED_SECTORS:
            continue
        found.append(dict(wheel, vertices=np.flatnonzero(whole)))
    return found


def wheel_locator(wheels: Dict[str, dict], name: str) -> List[float]:
    """The tyre-track locators go under the rearmost wheels. Vanilla's left wheel is on the +x side."""

    mid = float(np.mean([w["centre"][0] for w in wheels.values()]))
    side = [w for w in wheels.values() if (w["centre"][0] > mid) == (name == "left_wheel")]
    rear = max(side, key=lambda wheel: wheel["centre"][1])
    x, y, z = rear["centre"]
    return [x, y, z - rear["radius"]]


def prepare_clip(clip: dict, role: str, wheel_parts: Dict[str, dict]) -> None:
    """Retain the truck's suspension, remove its bind height and close both motion loops.

    Vanilla's chassi has a different rest height in idle. The new truck already stands on its wheels.
    Its axle pivots stay with the root while the cab rocks and bobs. The tyres cover the distance of
    the reference rim to the nearest complete revolution, so a repeating move never snaps back.
    """

    body = clip["bones"]["chassi"]
    shifts = np.asarray(body["d"], dtype=float)
    body["d"] = (shifts - np.linspace(shifts[0], shifts[-1], len(shifts))).tolist()
    if role != "move":
        clip["wheel_spin"] = None
        return
    spin = clip.get("wheel_spin")
    if not spin:
        raise ValueError("STATIC-WHEELS: the reference move has no front axle spin. Check the installed truck clips.")
    turns = np.asarray(spin["degrees"], dtype=float)
    radius = float(np.median([w["radius"] for w in wheel_parts.values()]))
    revolutions = round(turns[-1] * spin["radius"] / (360 * radius))
    if revolutions <= 0 or np.any(np.diff(turns) <= 0):
        raise ValueError("STATIC-WHEELS: the reference truck does not roll forward. Check its moving animation.")
    angles = turns * (revolutions * 360 / turns[-1])
    if np.max(np.diff(angles)) > 60:
        raise ValueError("STATIC-WHEELS: the detected tyres are too small for continuous travel. Check the wheel meshes.")
    spin.update(degrees=angles.tolist(), radius=radius)


def suspension_share(channel, pivot, wheels, body):
    """Scale the reference suspension to the smallest gap between a tyre crown and its mudguard or bed."""

    pivot = np.asarray(pivot)
    turns = np.array([sk.quaternion_matrix(np.asarray(q)) for q in channel["q"]])
    share = 1.0
    for wheel in wheels.values():
        centre = np.asarray(wheel["centre"])
        radius = wheel["radius"]
        crown = centre + [0, 0, radius]
        near = body - crown
        overhead = near[(np.abs(near[:, 0]) < 0.35 * radius) & (np.abs(near[:, 1]) < radius) & (near[:, 2] > 0)]
        if not len(overhead):
            continue
        gap = np.min(overhead[:, 2] + radius - np.sqrt(np.maximum(radius**2 - overhead[:, 1]**2, 0)))
        moved = turns @ (crown - pivot) + pivot + np.asarray(channel["d"])
        compression = crown[2] - moved[:, 2].min()
        if compression > 0:
            share = min(share, 0.8 * gap / compression)
    if share < 1:
        channel["q"] = [sk._slerp(np.array([1., 0., 0., 0.]), np.asarray(q), share).tolist() for q in channel["q"]]
        channel["d"] = (np.asarray(channel["d"]) * share).tolist()
    return float(share)


def findings(mesh, anims: Sequence[Path], measure: float) -> List[Tuple[str, str, str]]:
    """Recheck the exported weight groups and every frame. A moving but empty axle is a failure."""

    from lib import pdx_deform

    def error(detail):
        return [("STATIC-WHEELS", "error", f"{detail}. Keep each road wheel separate from the truck body and centred on its axle")]

    owner = mesh.joints[np.arange(len(mesh.joints)), np.argmax(mesh.weights, axis=1)]
    ground = mesh.positions[~mesh.collision, 1].min()
    mid = float(np.mean([mesh.positions[:, 0].min(), mesh.positions[:, 0].max()]))
    wheels = {}
    for index, name in enumerate(mesh.bones):
        if not name.startswith("wheel_"):
            continue
        points = mesh.positions[(owner == index) & ~mesh.collision]
        if len(points) < 6:
            return error(f"{name} carries no road wheel")
        centre = (points.min(axis=0) + points.max(axis=0)) / 2
        radius = float(np.ptp(points[:, 1:], axis=0).max() / 2)
        wheels[index] = dict(centre=sk.to_blender(centre), radius=radius, points=points)
    problem = axle_problem(sorted(wheels.values(), key=lambda w: w["centre"][1]), mid)
    if problem:
        return error(problem)
    move = next((path for path in anims if path.stem.endswith("_move")), None)
    if not move:
        return error("no move clip")
    matrices = pdx_deform.skinning_matrices(mesh, pdx_deform.load_anim(move))
    for index, wheel in wheels.items():
        name, points = mesh.bones[index], wheel["points"]
        world = matrices[:, index]
        # Swapping Blender Y/Z to PDX reverses the sign of a forward spin around X.
        angles = np.unwrap(np.arctan2(world[:, 2, 1], world[:, 1, 1]))
        steps = np.diff(angles)
        if len(steps) == 0 or np.any(steps >= 0) or np.any(steps < -np.pi / 3 - 1e-5) or angles[0] - angles[-1] < np.pi:
            return error(f"{name} stops, reverses or skips a step during travel")
        if not np.allclose(world[0], world[-1], atol=1e-4):
            return error(f"{name} snaps at the end of the move loop")
        lowest = (world[:, 1, :3] @ points.T).min(axis=1) + world[:, 1, 3]
        if np.max(np.abs(lowest - ground)) > 0.01 * measure:
            return error(f"{name} lifts or sinks at move frame {np.argmax(np.abs(lowest - ground)) + 1}")
    return []
