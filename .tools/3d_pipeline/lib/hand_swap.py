"""Swap the mitten hand of a Tripo unit for a procedural fist with real fingers closed round the weapon's haft. No Blender. An experiment on one unit.

`lib/grip_fix.py` could only bend the finger-less mitten, which looked like a crumpled blob round the haft (rejected twice by visual review). This
replaces the mitten instead. The weapon keeps its carry direction: it is only translated, never turned.

1. `slide` (grip_fix) puts the wrist `GRIP_SHARE` of the weapon's length from the butt. The weapon's axis is `a`, the haft's radius `r`.
2. Every vertex whose strongest bone is the hand bone is deleted with the triangles that touch it. The hole's boundary is ring 0, the forearm's own
   vertices (one per welded position), so the seam stays welded and skins with the forearm.
3. The fist is laid out in the plane perpendicular to the haft. `d` is the way from the wrist to the haft (perpendicular to `a`), `n` = ±(a x d) is
   the palm's normal (the sign is chosen between the two candidates by the weapon's translation and the haft's clearance of the body). In that
   plane, with the haft's centre at the origin and R = r + gap + rf the loop radius (rf the finger radius): the palm is a flattened slab on the
   bottom of the loop (z = -R, y from -Lp to 0), the four fingers start at its far edge and curl round the haft through min(length / R, 300
   degrees), and the thumb starts at the palm's side near the heel and lies over the fingers. The hand is the unit's own hand (left or right), the
   thumb on the side that hand's thumb is on.
4. The palm is a swept surface from ring 0: a cuff that continues the forearm, bends (a Hermite curve, no kink) into `d` while the cross-section
   blends from the ring to the palm's rounded slab, then runs straight and closes in a dome. Fingers and thumb are 8-sided tapered tubes with
   rounded ends. All new vertices skin 100% to the hand bone, with area-weighted normals and tangents along the sweep. UVs are the old mitten's
   (the cuff blends from ring 0's own UV).
5. The weapon is translated so the haft's axis passes through the loop centre.

`plan_swap` computes everything, `write_swapped` rewrites the .mesh (every per-vertex stream, `tri`, `aabb`, `boundingsphere`), `check_swapped`
measures the result. The numbers are not the verdict: the fist is judged on a close-up render beside a vanilla unit's hand.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import grip_fix, pdx_deform, pdx_motion, tripo_grip

PALM_SHARE = 0.5  # the palm's length (along its curve), as a share of the old mitten's reach from the wrist, at most
CUP_DEGREES = 70.0  # how far the palm's heel curls up the haft's back; a flat slab covers 40 degrees of the haft, this one 110
FINGER_SHARE = 0.45  # the longest finger's length (from the palm's far edge), as a share of that reach
THUMB_SHARE = 0.4  # the thumb's visible length, as a share of that reach (its tube also runs a root inside the palm)
FINGER_LEN = (0.97, 1.0, 0.94, 0.78)  # index, middle, ring, little finger, as shares of the longest
SPACING = 1.9  # the distance between finger centres, in finger radii (2.0 would be tangent)
THUMB_THICK = 1.15  # the thumb's radius over a finger's
PALM_THICK = 2.5  # the palm's thickness, in finger radii
GAP_SHARE = 0.0015  # the gap between the haft and the hand, as a share of the height
MAX_ARC_DEGREES = 300.0
SIDES = 8
SUPER = 3.0  # the palm's cross-section is a superellipse of this power (2 is an ellipse, higher is squarer)
SWEEP_STEPS = 8  # sections from ring 0 to the palm's start
RING_BEND_FACTOR = 1.0  # the cuff's smallest radius of curvature, over ring 0's largest radius (a flattened section can bend tighter than a round one)
CUFF_MARGIN = 0.0  # the cuff's surface stays at least this far off the haft
MIN_FORWARD = 0.3  # the cuff's chord must point this far along ring 0's normal, so it does not double back
MIN_CLEARANCE_SHARE = 0.003  # the haft's closest approach to the rest of the body, as a share of the height
UV_OFFSET = 0.004  # the size of the "tiny offset by local position", in UV units


def _unit(v: np.ndarray) -> np.ndarray:
    return v / max(float(np.linalg.norm(v)), 1e-12)


def _smooth(t) -> np.ndarray:
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _rotate(points: np.ndarray, axis: np.ndarray, angle: float) -> np.ndarray:
    k = _unit(axis)
    c, s = np.cos(angle), np.sin(angle)
    return points * c + np.cross(k, points) * s + np.outer(points @ k, k) * (1.0 - c)


# ---------------------------------------------------------------------------------------------------------------------------------- measuring


def measure_hand(positions: np.ndarray, wrist: np.ndarray) -> Tuple[float, float]:
    """(length, width) of the old mitten: its reach from the wrist, and its extent across the direction of that reach."""

    rel = positions - wrist
    reach = np.linalg.norm(rel, axis=1)
    length = float(reach.max())
    toward = _unit(rel[int(np.argmax(reach))])
    across = rel - np.outer(rel @ toward, toward)
    across -= across.mean(axis=0)
    first = np.linalg.svd(across, full_matrices=False)[2][0]
    spread = across @ first
    return length, float(np.percentile(spread, 98) - np.percentile(spread, 2))


def skin_uv(ring_uv: np.ndarray) -> np.ndarray:
    """The UV of the new fingers: the mean of ring 0's UVs in their commonest 0.1 cell (the forearm's skin next to the wrist). The old mitten's own UVs
    do not do: they sit in several islands, so their mean (the brief's choice) lands on another part of the texture (the goblin's, 0.31 0.68, is dark
    brown 74 54 38 where its skin is 112 95 53)."""

    cell = np.floor(ring_uv / 0.1).astype(int)
    keys, inverse, counts = np.unique(cell, axis=0, return_inverse=True, return_counts=True)
    return ring_uv[inverse.ravel() == int(np.argmax(counts))].mean(axis=0)


def hole_loop(mesh: pdx_deform.SkinnedMesh, removed: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """(the boundary loop of the hole the removed vertices leave, as kept vertex indices in the loop's direction; the removed triangles' mask).

    One vertex per welded position: the one the surviving triangles use. The loop runs the way the removed triangles walked its edges, so a new
    triangle that walks them the same way is the opposite of the surviving neighbour's and the surface stays consistently wound."""

    tri = mesh.triangles
    touching = removed[tri].any(axis=1)
    canon = pdx_deform.weld(mesh.positions, max(mesh.height, 1e-6) * 1e-6)
    surviving = np.zeros(len(mesh.positions), bool)
    surviving[tri[~touching]] = True
    prefer: Dict[int, int] = {}
    successor: Dict[int, int] = {}
    for t in tri[touching]:
        for i in range(3):
            a, b = int(t[i]), int(t[(i + 1) % 3])
            if removed[a] or removed[b]:
                continue
            for v in (a, b):
                c = int(canon[v])
                if c not in prefer or (surviving[v] and not surviving[prefer[c]]):
                    prefer[c] = v
            ca, cb = int(canon[a]), int(canon[b])
            if ca in successor and successor[ca] != cb:
                raise ValueError("the hole's boundary branches: the old hand is not one patch")
            successor[ca] = cb
    if not successor:
        raise ValueError("the old hand leaves no boundary to the forearm")
    start = next(iter(successor))
    loop = [start]
    current = successor[start]
    while current != start:
        if current not in successor or len(loop) > len(successor):
            raise ValueError("the hole's boundary is not a closed loop")
        loop.append(current)
        current = successor[current]
    if len(loop) != len(successor):
        raise ValueError(f"the old hand leaves {len(successor)} boundary edges in more than one loop ({len(loop)} in the first)")
    return np.array([prefer[c] for c in loop], dtype=np.int64), touching


# ---------------------------------------------------------------------------------------------------------------------------------- the design


@dataclass
class Fist:
    wrist: np.ndarray
    a: np.ndarray
    d: np.ndarray
    n: np.ndarray  # signed palm normal: the haft lies on this side of the palm
    sign: int
    thumb_side: float  # +1: the thumb is on the +a side of the palm, -1: on the -a side
    centre: np.ndarray  # the haft's axis point at the fist (the loop centre)
    haft_point: np.ndarray  # the haft's axis point at the wrist's place along it, where the weapon is now
    hold: float  # r: the haft's radius the hand clears
    median_radius: float
    gap: float
    rf: float
    rt: float
    loop: float  # R
    palm_length: float
    palm_width: float
    palm_thick: float
    finger_length: float
    thumb_length: float
    hand_length: float
    hand_width: float
    palm_start: np.ndarray  # H: the palm's heel, where the cuff ends
    heel_tangent: np.ndarray  # the palm's direction at H
    cup: float  # radians the palm's centre line curls round the haft, from H to the finger roots
    palm_radius: float  # the palm centre line's radius about the haft's axis
    ring_centre: np.ndarray
    ring_normal: np.ndarray
    bend_degrees: float
    forward: float  # how far the cuff's chord points along ring 0's normal (1: straight on, 0: sideways)
    min_radius: float  # the cuff centre line's smallest radius of curvature
    cuff_margin: float  # how far the cuff's surface (its centre line less the section's half extent) stays off the haft, at its closest

    def point(self, along: float, y: float, z: float) -> np.ndarray:
        return self.centre + along * self.a + y * self.d + z * self.n


def _super_table(ax: float, ay: float, count: int = 4096):
    t = np.linspace(0.0, 2.0 * np.pi, count + 1)
    c, s = np.cos(t), np.sin(t)
    ex = ax * np.sign(c) * np.abs(c) ** (2.0 / SUPER)
    ey = ay * np.sign(s) * np.abs(s) ** (2.0 / SUPER)
    cum = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(ex), np.diff(ey)))])
    polar = np.unwrap(np.arctan2(ey, ex))
    polar = polar - polar[0]
    polar[polar < 0] += 2.0 * np.pi
    polar[0] = 0.0
    polar[-1] = 2.0 * np.pi
    return ex, ey, cum, polar


def _super_points(ax: float, ay: float, start_angle: float, fractions: np.ndarray) -> np.ndarray:
    """Points of the superellipse at arc-length `fractions` of its perimeter, counted from the point at polar angle `start_angle`."""

    ex, ey, cum, polar = _super_table(ax, ay)
    start = float(np.interp(start_angle % (2.0 * np.pi), polar, cum))
    total = float(cum[-1])
    at = (start + np.asarray(fractions) * total) % total
    return np.stack([np.interp(at, cum, ex), np.interp(at, cum, ey)], axis=1)


def _hermite(p0, m0, p1, m1, t):
    t = np.asarray(t, float)[:, None]
    h00, h10, h01, h11 = 2 * t**3 - 3 * t**2 + 1, t**3 - 2 * t**2 + t, -2 * t**3 + 3 * t**2, t**3 - t**2
    point = h00 * p0 + h10 * m0 + h01 * p1 + h11 * m1
    d1 = (6 * t**2 - 6 * t) * p0 + (3 * t**2 - 4 * t + 1) * m0 + (-6 * t**2 + 6 * t) * p1 + (3 * t**2 - 2 * t) * m1
    d2 = (12 * t - 6) * p0 + (6 * t - 4) * m0 + (-12 * t + 6) * p1 + (6 * t - 2) * m1
    return point, d1, d2


def _min_radius(d1: np.ndarray, d2: np.ndarray) -> float:
    cross = np.linalg.norm(np.cross(d1, d2), axis=1)
    return float(np.min(np.linalg.norm(d1, axis=1) ** 3 / np.maximum(cross, 1e-12)))


@dataclass
class Geometry:
    """New vertices and triangles. A triangle index >= 0 is a new vertex, one below zero is ring vertex `-1 - index`."""

    positions: np.ndarray
    uv: np.ndarray
    tangents: np.ndarray
    triangles: np.ndarray
    part: np.ndarray  # (V,) a name index per vertex
    parts: List[str]


def _merge(pieces: List[Tuple[str, Geometry]]) -> Geometry:
    offset = 0
    positions, uv, tangents, tris, part, names = [], [], [], [], [], []
    for name, g in pieces:
        names.append(name)
        positions.append(g.positions)
        uv.append(g.uv)
        tangents.append(g.tangents)
        tris.append(np.where(g.triangles >= 0, g.triangles + offset, g.triangles))
        part.append(np.full(len(g.positions), len(names) - 1))
        offset += len(g.positions)
    return Geometry(np.concatenate(positions), np.concatenate(uv), np.concatenate(tangents), np.concatenate(tris), np.concatenate(part), names)


def _tube(path: np.ndarray, radii: np.ndarray, normal_hint: np.ndarray, uv0: np.ndarray, sides: int = SIDES, phase: float = 0.0) -> Geometry:
    """A closed tapered tube along `path` (K, 3) with `radii` (K,), rounded at both ends (two rings and a pole each)."""

    path = np.asarray(path, float)
    tangent = np.gradient(path, axis=0)
    tangent = tangent / np.maximum(np.linalg.norm(tangent, axis=1, keepdims=True), 1e-12)
    normal = _unit(normal_hint - (normal_hint @ tangent[0]) * tangent[0])
    rings: List[Tuple[np.ndarray, np.ndarray, np.ndarray, float]] = []
    frames = []
    for k in range(len(path)):
        if k:
            axis = np.cross(tangent[k - 1], tangent[k])
            s = float(np.linalg.norm(axis))
            if s > 1e-9:
                normal = _rotate(normal[None, :], axis, float(np.arctan2(s, tangent[k - 1] @ tangent[k])))[0]
            normal = _unit(normal - (normal @ tangent[k]) * tangent[k])
        frames.append((normal.copy(), np.cross(tangent[k], normal)))
    theta = phase + np.linspace(0.0, 2.0 * np.pi, sides, endpoint=False)  # `phase` keeps touching neighbours from sharing vertex positions

    def ring(centre, n, b, radius):
        return centre + radius * (np.cos(theta)[:, None] * n + np.sin(theta)[:, None] * b)

    rows: List[np.ndarray] = []
    row_tangent: List[np.ndarray] = []
    angles = (np.radians(60.0), np.radians(30.0))
    for beta in angles:  # the start cap, outermost ring last
        n, b = frames[0]
        rows.append(ring(path[0] - tangent[0] * radii[0] * np.sin(beta), n, b, radii[0] * np.cos(beta)))
        row_tangent.append(tangent[0])
    for k in range(len(path)):
        rows.append(ring(path[k], frames[k][0], frames[k][1], radii[k]))
        row_tangent.append(tangent[k])
    for beta in reversed(angles):
        n, b = frames[-1]
        rows.append(ring(path[-1] + tangent[-1] * radii[-1] * np.sin(beta), n, b, radii[-1] * np.cos(beta)))
        row_tangent.append(tangent[-1])
    count = len(rows)
    positions = np.concatenate(rows + [path[0][None, :] - tangent[0] * radii[0], path[-1][None, :] + tangent[-1] * radii[-1]])
    tangents = np.concatenate([np.repeat(t[None, :], sides, axis=0) for t in row_tangent] + [tangent[0][None, :], tangent[-1][None, :]])
    tris = []
    for k in range(count - 1):
        for j in range(sides):
            j2 = (j + 1) % sides
            a, b, c, d = k * sides + j, k * sides + j2, (k + 1) * sides + j2, (k + 1) * sides + j
            tris += [(a, b, c), (a, c, d)]
    pole_start, pole_end = count * sides, count * sides + 1
    for j in range(sides):
        j2 = (j + 1) % sides
        tris.append((j2, j, pole_start))
        tris.append(((count - 1) * sides + j, (count - 1) * sides + j2, pole_end))
    triangles = np.array(tris, dtype=np.int64)
    # Outward by construction; flip when a closed tube's signed volume says otherwise.
    p = positions
    volume = np.einsum("ij,ij->i", p[triangles[:, 0]], np.cross(p[triangles[:, 1]], p[triangles[:, 2]])).sum() / 6.0
    if volume < 0:
        triangles = triangles[:, ::-1]
    return Geometry(positions, np.repeat(uv0[None, :], len(positions), axis=0), tangents, triangles, np.zeros(len(positions), np.int64), ["tube"])


def finger_path(fist: Fist, along: float, length: float) -> Tuple[np.ndarray, np.ndarray, float]:
    """(path, radii, arc in degrees) of one finger: a straight root inside the palm, then an arc round the haft that keeps the finger's inner
    surface `gap` from it while the finger tapers."""

    ds = 0.012 * fist.hand_length
    steps = max(int(round(length / ds)), 4)
    s = np.linspace(0.0, length, steps + 1)
    u = s / length
    radius = fist.rf * (1.0 - 0.30 * u) * (1.0 + 0.05 * np.cos(2.0 * np.pi * 3.0 * u + np.pi))  # three phalanges: a slight swelling at each joint
    centre_radius = fist.hold + fist.gap + radius
    phi = np.concatenate([[0.0], np.cumsum(0.5 * np.diff(s) * (1.0 / centre_radius[:-1] + 1.0 / centre_radius[1:]))])
    limit = np.radians(MAX_ARC_DEGREES)
    keep = phi <= limit
    s, phi, radius, centre_radius = s[keep], phi[keep], radius[keep], centre_radius[keep]
    arc = [fist.point(along, c * np.sin(p), -c * np.cos(p)) for c, p in zip(centre_radius, phi)]
    root = [fist.point(along, centre_radius[0] * np.sin(p), -centre_radius[0] * np.cos(p)) for p in (-1.6 * fist.rf / centre_radius[0], -0.8 * fist.rf / centre_radius[0])]
    path = np.array(root + arc)
    radii = np.concatenate([[fist.rf, fist.rf], radius])
    return path, radii, float(np.degrees(phi[-1]))


def thumb_path(fist: Fist) -> Tuple[np.ndarray, np.ndarray]:
    """The thumb's centre line (a Catmull-Rom curve through points beside the palm, round the haft's side and across the fingers) and its radii."""

    sg, Wp, Lp, R, rf, rt = fist.thumb_side, fist.palm_width, fist.palm_length, fist.loop, fist.rf, fist.rt
    Rp = fist.palm_radius
    outer = R + rf + 0.8 * rt  # the centre of a thumb lying on the fingers

    def polar(phi_deg: float, rho: float) -> Tuple[float, float]:
        p = np.radians(phi_deg)
        return rho * np.sin(p), -rho * np.cos(p)

    points = [
        (sg * 0.40 * Wp, *polar(-8.0, Rp)),  # inside the palm, near the finger roots on the thumb's side
        (sg * 0.46 * Wp, *polar(6.0, R + 0.3 * rf)),  # out of the palm's side, beside the index finger's root
        (sg * 0.40 * Wp, *polar(30.0, outer - 0.25 * rt)),  # up over the index finger
        (sg * 0.18 * Wp, *polar(48.0, outer)),  # across the fingers
        (-sg * 0.12 * Wp, *polar(56.0, outer)),  # the tip, over the middle of the stack
    ]
    controls = np.array([fist.point(a, y, z) for a, y, z in points])
    padded = np.vstack([2 * controls[0] - controls[1], controls, 2 * controls[-1] - controls[-2]])
    samples = []
    for i in range(1, len(padded) - 2):
        p0, p1, p2, p3 = padded[i - 1], padded[i], padded[i + 1], padded[i + 2]
        steps = max(int(np.linalg.norm(p2 - p1) / (0.012 * fist.hand_length)), 2)
        for t in np.linspace(0.0, 1.0, steps, endpoint=False):
            samples.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t**2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t**3))
    samples.append(controls[-1])
    path = np.array(samples)
    u = np.linspace(0.0, 1.0, len(path))
    radii = rt * (1.0 - 0.32 * u**1.5) * (1.0 + 0.04 * np.cos(2.0 * np.pi * 2.0 * u + np.pi))
    # Keep the thumb's surface off the haft: push any centre that is too close radially outward (in the plane of the loop).
    rel = path - fist.centre
    y, z = rel @ fist.d, rel @ fist.n
    rho = np.hypot(y, z)
    least = fist.hold + fist.gap + radii
    scale = np.where(rho < least, least / np.maximum(rho, 1e-9), 1.0)
    path = fist.centre + (rel @ fist.a)[:, None] * fist.a + (y * scale)[:, None] * fist.d + (z * scale)[:, None] * fist.n
    return path, radii


@dataclass
class Setup:
    """What the fist's layout takes from the unit, whatever way the palm faces."""

    a: np.ndarray
    wrist: np.ndarray
    haft_point: np.ndarray  # the haft's axis point at the wrist's place along it, where the (slid) weapon is now
    hold: float
    median_radius: float
    gap: float
    length: float  # the old mitten's reach from the wrist
    width: float
    ring_centre: np.ndarray
    ring_normal: np.ndarray
    ring_radius: float
    old_d: np.ndarray  # the way from the wrist to the old haft, perpendicular to a


def make_setup(mesh: pdx_deform.SkinnedMesh, grip: grip_fix.Grip, slide_vec: np.ndarray, ring: np.ndarray) -> Setup:
    """Measure the old hand, the haft at the grip (the slid weapon) and ring 0."""

    a, wrist = grip.axis, grip.wrist
    height = mesh.height
    old = mesh.positions[grip.hand_vertices]
    length, width = measure_hand(old, wrist)
    weapon = mesh.positions[grip.weapon] + slide_vec
    here = float((wrist - (grip.centre + slide_vec)) @ a)
    along = (weapon - (grip.centre + slide_vec)) @ a
    near = weapon[np.abs(along - here) < 0.5 * width + 0.05 * height]
    if len(near) < 12:
        near = weapon[np.abs(along - here) < 0.1 * height]
    q = near.mean(axis=0)
    q = q - float((q - wrist) @ a) * a
    radial = np.linalg.norm((near - q) - np.outer((near - q) @ a, a), axis=1)
    median_radius = float(np.median(radial))
    hold = max(median_radius, float(np.percentile(radial, 85)))
    old_point = grip.centre + float((old.mean(axis=0) - grip.centre) @ a) * a
    back = _unit((wrist - old_point) - float((wrist - old_point) @ a) * a)
    ring_pts = mesh.positions[ring]
    c0 = ring_pts.mean(axis=0)
    pts = ring_pts - c0
    normal = _unit(0.5 * np.cross(pts, np.roll(pts, -1, axis=0)).sum(axis=0))
    if float(normal @ (wrist - c0)) < 0:
        normal = -normal
    ring_radius = float(np.linalg.norm(pts - np.outer(pts @ normal, normal), axis=1).max())
    return Setup(a, wrist, q, hold, median_radius, GAP_SHARE * height, length, width, c0, normal, ring_radius, -back)


def layout(setup: Setup, sign: int, d: np.ndarray, shift: Tuple[float, float], hand_right: bool) -> Fist:
    """The fist for a palm direction `d` (perpendicular to a), a palm normal of `sign`, and the loop centre `shift` = (along d, along n) from where the haft is."""

    a = setup.a
    d = _unit(d - float(d @ a) * a)
    n = sign * _unit(np.cross(a, d))
    rf = setup.width / 8.0
    palm_thick = PALM_THICK * rf
    palm_radius = setup.hold + setup.gap + 0.5 * palm_thick
    cup = min(np.radians(CUP_DEGREES), PALM_SHARE * setup.length / palm_radius)
    centre = setup.haft_point + shift[0] * d + shift[1] * n
    # The palm's centre line is an arc of radius `palm_radius` about the haft's axis; its heel H is `cup` radians back from the finger roots.
    h = centre + palm_radius * (-np.sin(cup) * d - np.cos(cup) * n)
    heel = np.cos(cup) * d - np.sin(cup) * n
    c0, f = setup.ring_centre, setup.ring_normal
    chord = float(np.linalg.norm(h - c0))
    ts = np.linspace(0.0, 1.0, 40)
    pts, d1, d2 = _hermite(c0, f * chord, h, heel * chord, ts)
    axis_distance = np.linalg.norm((pts - centre) - np.outer((pts - centre) @ a, a), axis=1)
    weight = _smooth(ts)
    reach = (1.0 - weight) * setup.ring_radius + weight * 0.5 * palm_thick  # the cuff section's half extent across, ring to slab
    return Fist(wrist=setup.wrist, a=a, d=d, n=n, sign=sign, thumb_side=_thumb_side(a, d, n, hand_right), centre=centre, haft_point=setup.haft_point,
                hold=setup.hold, median_radius=setup.median_radius, gap=setup.gap, rf=rf, rt=THUMB_THICK * rf, loop=setup.hold + setup.gap + rf,
                palm_length=float(palm_radius * cup), palm_width=setup.width, palm_thick=palm_thick, finger_length=FINGER_SHARE * setup.length,
                thumb_length=THUMB_SHARE * setup.length, hand_length=setup.length, hand_width=setup.width, palm_start=h, heel_tangent=heel, cup=float(cup),
                palm_radius=float(palm_radius), ring_centre=c0, ring_normal=f,
                bend_degrees=float(np.degrees(np.arccos(np.clip(f @ heel, -1, 1)))), forward=float((h - c0) @ f / max(chord, 1e-9)),
                min_radius=_min_radius(d1, d2), cuff_margin=float((axis_distance - setup.hold - reach).min()))


def _thumb_side(a: np.ndarray, d: np.ndarray, n: np.ndarray, hand_right: bool) -> float:
    """+1 when the thumb is on the +a side of the palm. For a left hand with the fingers along d and the palm facing n the thumb is on n x d, for a
    right hand on d x n."""

    toward = np.cross(n, d) if not hand_right else np.cross(d, n)
    return 1.0 if float(toward @ a) >= 0 else -1.0


# ---------------------------------------------------------------------------------------------------------------------------------- the palm


def build_body(fist: Fist, ring_pos: np.ndarray, ring_uv: np.ndarray, hand_uv: np.ndarray) -> Tuple[Geometry, Dict[str, float]]:
    """The cuff and palm: a surface swept from ring 0 (see the module text, step 4)."""

    N = len(ring_pos)
    f, a, d, n = fist.ring_normal, fist.a, fist.d, fist.n
    c0 = fist.ring_centre
    # The ring in polar coordinates round its centre: e1 is the part of d across the ring's plane.
    e1 = _unit(d - (d @ f) * f)
    if float(np.linalg.norm(d - (d @ f) * f)) < 1e-6:
        e1 = _unit(a - (a @ f) * f)
    e2 = np.cross(f, e1)
    rel = ring_pos - c0
    u = np.stack([rel @ e1, rel @ e2], axis=1)
    theta = np.arctan2(u[:, 1], u[:, 0])
    steps = (np.diff(np.concatenate([theta, theta[:1]])) + np.pi) % (2 * np.pi) - np.pi
    if abs(float(steps.sum()) - 2 * np.pi) > 0.2 or float(steps.min()) < -0.5:
        raise ValueError("ring 0 is not a loop about its centre that winds once toward the hand: the sweep needs one")
    # 2N section points: each ring point and the midpoint of each ring edge (so the palm has twice the ring's vertices round it).
    M = 2 * N
    nxt = np.roll(np.arange(N), -1)
    u2, uv2 = np.empty((M, 2)), np.empty((M, 2))
    u2[0::2], u2[1::2] = u, 0.5 * (u + u[nxt])
    same_island = np.linalg.norm(ring_uv - ring_uv[nxt], axis=1) < 0.1
    uv2[0::2], uv2[1::2] = ring_uv, np.where(same_island[:, None], 0.5 * (ring_uv + ring_uv[nxt]), ring_uv)
    cum = np.concatenate([[0.0], np.cumsum(np.linalg.norm(u[nxt] - u, axis=1))])
    share = 0.5 * (cum / cum[-1]) + 0.5 * (np.arange(N + 1) / N)  # how far round the section each ring point is: half by length, half by count
    frac = np.empty(M)
    frac[0::2], frac[1::2] = share[:-1], 0.5 * (share[:-1] + share[1:])
    # The centre line: a Hermite curve from ring 0 (leaving along the ring's normal) to the palm's start H (arriving along d).
    chord = float(np.linalg.norm(fist.palm_start - c0))
    ts = np.linspace(0.0, 1.0, SWEEP_STEPS + 1)[1:]
    points, d1, d2 = _hermite(c0, f * chord, fist.palm_start, fist.heel_tangent * chord, ts)
    tangents = d1 / np.maximum(np.linalg.norm(d1, axis=1, keepdims=True), 1e-12)
    # Frames: parallel transport from the ring's, then the twist that lays one section axis along a (or n), so the ring's shape turns into the slab.
    frames, cur, prev = [], e1, f
    for k in range(SWEEP_STEPS):
        axis = np.cross(prev, tangents[k])
        s = float(np.linalg.norm(axis))
        if s > 1e-9:
            cur = _rotate(cur[None, :], axis, float(np.arctan2(s, prev @ tangents[k])))[0]
        cur = _unit(cur - (cur @ tangents[k]) * tangents[k])
        frames.append(cur.copy())
        prev = tangents[k]
    end2 = np.cross(fist.heel_tangent, frames[-1])
    to_a = float(np.arctan2(a @ end2, a @ frames[-1]))
    # The palm's width lies along +a or -a (the slab's two ends are alike), so the twist is the smaller of the two turns that put a section axis on a.
    options = [((to_a + k * np.pi + np.pi) % (2 * np.pi) - np.pi) for k in range(2)]
    twist = min(options, key=abs)
    slab = _super_points(fist.palm_width / 2, fist.palm_thick / 2, float(theta[0]), frac)
    rows: List[np.ndarray] = []
    row_uv: List[np.ndarray] = []
    row_tan: List[np.ndarray] = []

    def add(centre, base1, tangent, weight, scale=1.0):
        base2 = np.cross(tangent, base1)
        shape = (1.0 - weight) * (u2[:, 0:1] * base1 + u2[:, 1:2] * base2) + weight * (slab[:, 0:1] * base1 + slab[:, 1:2] * base2)
        rows.append(centre + scale * shape)
        row_uv.append(uv2)
        row_tan.append(np.repeat(tangent[None, :], M, axis=0))

    base1 = frames[-1]
    for k in range(SWEEP_STEPS):
        ease = float(_smooth(ts[k]))
        base1 = _rotate(frames[k][None, :], tangents[k], twist * ease)[0]
        add(points[k], base1, tangents[k], ease)
    # The palm: sections round the haft (the palm's centre line is an arc about its axis), then a dome that closes it along the arc's tangent.
    front = 0.35 * fist.rf / fist.palm_radius  # radians past the finger roots
    sections = max(int(round((fist.cup + front) * fist.palm_radius / (0.05 * fist.hand_length))), 3)
    centre0 = fist.centre
    for phi in np.linspace(-fist.cup, front, sections + 1)[1:]:
        add(centre0 + fist.palm_radius * (np.sin(phi) * d - np.cos(phi) * n), base1, np.cos(phi) * d + np.sin(phi) * n, 1.0)
    end_tangent = np.cos(front) * d + np.sin(front) * n
    flat = centre0 + fist.palm_radius * (np.sin(front) * d - np.cos(front) * n)
    depth = 0.8 * fist.rf
    for beta in np.radians([35.0, 62.0, 80.0]):
        add(flat + end_tangent * depth * np.sin(beta), base1, end_tangent, 1.0, scale=float(np.cos(beta)))
    count = len(rows)
    pole = flat + end_tangent * depth
    positions = np.concatenate(rows + [pole[None, :]])
    uv = np.concatenate(row_uv + [hand_uv[None, :]])
    tangent_out = np.concatenate(row_tan + [end_tangent[None, :]])
    tris: List[Tuple[int, int, int]] = []
    for i in range(N):
        i2 = (i + 1) % N
        mid, left, right = 2 * i + 1, 2 * i, (2 * i + 2) % M
        tris += [(-1 - i, -1 - i2, mid), (-1 - i, mid, left), (-1 - i2, right, mid)]
    for k in range(count - 1):
        for j in range(M):
            j2 = (j + 1) % M
            tris += [(k * M + j, k * M + j2, (k + 1) * M + j2), (k * M + j, (k + 1) * M + j2, (k + 1) * M + j)]
    for j in range(M):
        tris.append(((count - 1) * M + j, (count - 1) * M + (j + 1) % M, count * M))
    numbers = {"twist_degrees": round(float(np.degrees(twist)), 1), "min_bend_radius": round(_min_radius(d1, d2), 4), "sections": count + 1, "ring_vertices": N}
    return Geometry(positions, uv, tangent_out, np.array(tris, dtype=np.int64), np.zeros(len(positions), np.int64), ["body"]), numbers


def build_fingers(fist: Fist, hand_uv: np.ndarray) -> Tuple[List[Tuple[str, Geometry]], Dict[str, object]]:
    """The four fingers, index first (the one on the thumb's side), side by side across the palm's width."""

    pieces: List[Tuple[str, Geometry]] = []
    arcs, lengths = [], []
    for i, share in enumerate(FINGER_LEN):
        along = fist.thumb_side * (1.5 - i) * SPACING * fist.rf
        length = share * fist.finger_length
        path, radii, arc = finger_path(fist, along, length)
        pieces.append((f"finger{i}", _tube(path, radii, fist.a, hand_uv, phase=0.13 * (i + 1))))
        arcs.append(round(arc, 1))
        lengths.append(round(length, 4))
    return pieces, {"finger_arcs_degrees": arcs, "finger_lengths": lengths}


# ---------------------------------------------------------------------------------------------------------------------------------- the plan


@dataclass
class Plan:
    fist: Fist
    removed: np.ndarray  # (V,) bool, the old hand's vertices
    ring: np.ndarray  # (N,) the kept vertices of ring 0
    geometry: Geometry
    normals: np.ndarray  # (new V, 3)
    weapon_delta: np.ndarray  # (3,) how far the weapon moves (the slide and the translation)
    numbers: Dict[str, object] = field(default_factory=dict)
    dropped: Optional[np.ndarray] = None  # (V,) bool, set by write_swapped: the old vertices the file no longer holds


def _normals(geometry: Geometry, ring_pos: np.ndarray) -> np.ndarray:
    count = len(geometry.positions)
    p = np.concatenate([geometry.positions, ring_pos])
    tri = np.where(geometry.triangles >= 0, geometry.triangles, count + (-1 - geometry.triangles))
    face = np.cross(p[tri[:, 1]] - p[tri[:, 0]], p[tri[:, 2]] - p[tri[:, 0]])
    total = np.zeros_like(p)
    for corner in range(3):
        np.add.at(total, tri[:, corner], face)
    return total[:count] / np.maximum(np.linalg.norm(total[:count], axis=1, keepdims=True), 1e-12)


def choose_layout(mesh: pdx_deform.SkinnedMesh, grip: grip_fix.Grip, setup: Setup, removed: np.ndarray, slide_vec: np.ndarray,
                  hand_right: bool) -> Tuple[Fist, np.ndarray, float, int]:
    """The palm direction, palm normal and loop centre that move the weapon least while the cuff stays smooth (radius of curvature, no doubling back)
    and the haft stays clear of the rest of the body. Search: a coarse grid of directions and shifts, then a fine one round the best few.
    The old hand's direction (wrist to haft) is only one candidate, because the forearm often meets the haft at a slant that makes it a 95 degree bend."""

    a = setup.a
    e1 = _unit(np.cross(a, [1.0, 0.0, 0.0] if abs(a[0]) < 0.9 else [0.0, 1.0, 0.0]))
    e2 = np.cross(a, e1)
    dom = pdx_deform.dominant_bones(mesh)
    body = np.nonzero((dom != mesh.bones.index(grip.bone)) & ~removed)[0]
    pts = mesh.positions[body]
    along = pts @ a
    weapon_along = (mesh.positions[grip.weapon] + slide_vec) @ a
    near = pts[(along > weapon_along.min()) & (along < weapon_along.max())]
    need = MIN_CLEARANCE_SHARE * mesh.height
    count = [0]

    def evaluate(psi: float, sign: int, t1: float, t2: float):
        count[0] += 1
        d = np.cos(psi) * e1 + np.sin(psi) * e2
        f = layout(setup, sign, d, (t1, t2), hand_right)
        if f.forward < MIN_FORWARD or f.min_radius < RING_BEND_FACTOR * setup.ring_radius or f.cuff_margin < CUFF_MARGIN:
            return None
        return float(np.hypot(t1, t2)) + 0.1 * f.bend_degrees / 90.0, f

    def clearance_of(f: Fist) -> float:
        rel = near - f.centre
        return float(np.linalg.norm(rel - np.outer(rel @ a, a), axis=1).min()) - f.hold if len(near) else 9.0

    unit_step = 0.117 * setup.length  # the shift grids are in shares of the old hand's reach
    grid = unit_step * np.arange(-7, 8)
    coarse = []
    for psi in np.radians(np.arange(0.0, 360.0, 20.0)):
        for sign in (1, -1):
            for t1 in grid:
                for t2 in grid:
                    got = evaluate(psi, sign, float(t1), float(t2))
                    if got is not None:
                        coarse.append((got[0], float(psi), sign, float(t1), float(t2)))
    coarse.sort()
    fine = []
    for _cost, psi0, sign, t10, t20 in coarse[:12]:
        for psi in psi0 + np.radians(np.arange(-10.0, 10.1, 2.5)):
            for t1 in t10 + unit_step * np.arange(-1.0, 1.01, 0.25):
                for t2 in t20 + unit_step * np.arange(-1.0, 1.01, 0.25):
                    got = evaluate(float(psi), sign, float(t1), float(t2))
                    if got is not None:
                        fine.append((got[0], float(psi), sign, float(t1), float(t2)))
    for cost, psi, sign, t1, t2 in sorted(fine + coarse):
        d = np.cos(psi) * e1 + np.sin(psi) * e2
        f = layout(setup, sign, d, (t1, t2), hand_right)
        clear = clearance_of(f)
        if clear < need:
            continue
        move = f.centre - f.haft_point
        return f, move - float(move @ a) * a, clear, count[0]
    raise ValueError("no palm direction and loop centre keep the cuff smooth and the haft clear of the body")


def clear_haft(geometry: Geometry, fist: Fist) -> int:
    """Move any new vertex that sits inside the haft's cylinder (over the span the fist covers) radially out to `gap / 2` off its surface.
    The cuff's blend from ring 0 to the slab can dip a vertex or two into the haft where the section is still partly the ring's round shape and the
    bound used to choose the layout is only conservative on average. Returns how many moved."""

    rel = geometry.positions - fist.centre
    along = rel @ fist.a
    perp = rel - np.outer(along, fist.a)
    radial = np.linalg.norm(perp, axis=1)
    least = fist.hold + 0.5 * fist.gap
    span = np.abs(along) < 0.5 * fist.palm_width + 0.1 * fist.hand_length
    moving = span & (radial < least)
    geometry.positions[moving] = fist.centre + along[moving, None] * fist.a + perp[moving] / np.maximum(radial[moving], 1e-12)[:, None] * least
    return int(moving.sum())


def plan_swap(mesh: pdx_deform.SkinnedMesh, grip: grip_fix.Grip, uv: np.ndarray) -> Plan:
    """Everything the swap needs: the layout of the fist, its geometry and the weapon's move."""

    slide_vec = grip_fix.slide(mesh, grip)[grip.weapon[0]] - mesh.positions[grip.weapon[0]]
    removed = np.zeros(len(mesh.positions), bool)
    removed[grip.hand_vertices] = True
    ring, _touching = hole_loop(mesh, removed)
    hand_right = grip.hand.startswith("Right")
    setup = make_setup(mesh, grip, slide_vec, ring)
    fist, move, clearance, searched = choose_layout(mesh, grip, setup, removed, slide_vec, hand_right)
    ring_pos, ring_uv = mesh.positions[ring], uv[ring]
    hand_uv = skin_uv(ring_uv)
    body_geo, body_numbers = build_body(fist, ring_pos, ring_uv, hand_uv)
    finger_pieces, finger_numbers = build_fingers(fist, hand_uv)
    t_path, t_radii = thumb_path(fist)
    thumb = _tube(t_path, t_radii, fist.a, hand_uv, phase=0.71)
    thumb_length = float(np.linalg.norm(np.diff(t_path, axis=0), axis=1).sum())
    geometry = _merge([("body", body_geo)] + finger_pieces + [("thumb", thumb)])
    pushed = clear_haft(geometry, fist)
    # The tiny offset of every vertex's UV by its local position (across the palm and along the hand).
    rel = geometry.positions - fist.centre
    geometry.uv = geometry.uv + UV_OFFSET * np.stack([np.clip((rel @ fist.a) / fist.palm_width, -1.5, 1.5), np.clip((rel @ fist.d) / fist.hand_length, -1.5, 1.5)], axis=1)
    normals = _normals(geometry, ring_pos)
    numbers = {
        "sign": fist.sign, "thumb_side_along_axis": fist.thumb_side, "hand_length": round(fist.hand_length, 4), "hand_width": round(fist.hand_width, 4),
        "height": round(mesh.height, 3), "hand_length_share_of_height": round(fist.hand_length / mesh.height, 4),
        "haft_radius_median": round(fist.median_radius, 4), "haft_radius_cleared": round(fist.hold, 4), "gap": round(fist.gap, 4),
        "loop_radius": round(fist.loop, 4), "finger_radius": round(fist.rf, 4), "thumb_radius": round(fist.rt, 4), "palm_length": round(fist.palm_length, 4),
        "palm_width": round(fist.palm_width, 4), "palm_thickness": round(fist.palm_thick, 4), "finger_length_longest": round(fist.finger_length, 4),
        "thumb_path_length": round(thumb_length, 4), "thumb_share_of_reach": round(thumb_length / fist.hand_length, 3),
        "bend_degrees": round(fist.bend_degrees, 1),
        "weapon_slide": round(float(np.linalg.norm(slide_vec)), 4), "weapon_translation": round(float(np.linalg.norm(move)), 4),
        "weapon_translation_share_of_height": round(float(np.linalg.norm(move)) / mesh.height, 4), "body_clearance_of_haft": round(clearance, 4),
        "frame_axis_a": [round(float(v), 4) for v in fist.a], "frame_palm_direction_d": [round(float(v), 4) for v in fist.d],
        "frame_palm_normal_n": [round(float(v), 4) for v in fist.n], "fist_centre": [round(float(v), 4) for v in fist.centre],
        "layouts_searched": searched, "vertices_pushed_out_of_haft": pushed, "palm_direction_psi_degrees": round(float(np.degrees(np.arctan2(fist.d @ np.cross(grip.axis, setup.old_d), fist.d @ setup.old_d))), 1),
        "cuff_forward": round(fist.forward, 3), "cuff_min_radius": round(fist.min_radius, 4), "ring_radius_max": round(setup.ring_radius, 4),
        "uv_used": [round(float(hand_uv[0]), 4), round(float(hand_uv[1]), 4)], "old_hand_mean_uv": [round(float(v), 4) for v in uv[grip.hand_vertices].mean(axis=0)],
        **body_numbers, **finger_numbers, "new_vertices": int(len(geometry.positions)), "new_triangles": int(len(geometry.triangles)),
        "removed_vertices": int(removed.sum()),
    }
    return Plan(fist, removed, ring, geometry, normals, slide_vec + move, numbers)


# ---------------------------------------------------------------------------------------------------------------------------------- writing

PER_VERTEX = {"p": 3, "n": 3, "ta": 4, "u0": 2, "u1": 2, "u2": 2, "u3": 2}


def write_swapped(source: Path, target: Path, mesh: pdx_deform.SkinnedMesh, grip: grip_fix.Grip, plan: Plan) -> Dict[str, int]:
    """Write `source` to `target` with the old hand deleted, the new hand added and the weapon moved. Only the stream that holds the hand changes."""

    from .pdx_binary import read
    from .pdx_write import write

    root = read(source)
    offset = 0
    weapon = np.zeros(len(mesh.positions), bool)
    weapon[grip.weapon] = True
    out: Dict[str, int] = {}
    plan.dropped = np.zeros(len(mesh.positions), bool)
    for shape in root.child("object").children:
        local_ix = {j.name: int(j.properties["ix"][0]) for j in (shape.child("skeleton").children if shape.child("skeleton") else []) if j.properties.get("ix")}
        for node in (child for child in shape.children if child.name == "mesh"):
            count = len(node.properties.get("p", [])) // 3
            span = slice(offset, offset + count)
            if not plan.removed[span].any():
                offset += count
                continue
            if grip.hand not in local_ix:
                raise ValueError(f"the shape's skeleton has no {grip.hand}")
            tri_old = np.asarray(node.properties["tri"], dtype=np.int64).reshape(-1, 3)
            removed = plan.removed[span]
            touched = removed[tri_old].any(axis=1)
            tri_keep = tri_old[~touched]
            new_count = len(plan.geometry.positions)
            ring_local = plan.ring - offset
            new_tris = np.where(plan.geometry.triangles >= 0, count + plan.geometry.triangles, ring_local[np.clip(-1 - plan.geometry.triangles, 0, None)])
            used = np.zeros(count + new_count, bool)
            used[tri_keep] = True
            used[new_tris] = True
            touched_vertices = np.zeros(count, bool)
            touched_vertices[tri_old[touched]] = True
            drop = removed | (touched_vertices & ~used[:count])
            plan.dropped[span] = drop
            remap = np.cumsum(~drop) - 1
            kept = int((~drop).sum())
            remap = np.where(drop, -1, remap)
            full_map = np.concatenate([remap, kept + np.arange(new_count)])
            # Per-vertex streams.
            for name, width in PER_VERTEX.items():
                if name in node.properties and len(node.properties[name]) == count * width:
                    old = np.asarray(node.properties[name], float).reshape(-1, width)
                    if name == "p":
                        old = old.copy()
                        old[weapon[span]] += plan.weapon_delta
                        new = plan.geometry.positions
                    elif name == "n":
                        new = plan.normals
                    elif name == "ta":
                        new = np.concatenate([plan.geometry.tangents, np.ones((new_count, 1))], axis=1)
                    elif name == "u0":
                        new = plan.geometry.uv
                    else:
                        new = np.zeros((new_count, width))
                    node.properties[name] = [float(v) for v in np.concatenate([old[~drop], new]).ravel()]
            for name, values in node.properties.items():
                if name not in PER_VERTEX and name not in ("tri", "boundingsphere") and len(values) not in (0, 1, 3, 4) and len(values) % count == 0 and len(values) // count in (2, 3, 4):
                    raise ValueError(f"the stream has a per-vertex property {name!r} this writer does not know")
            skin = node.child("skin")
            if skin is not None and skin.properties.get("ix"):
                per = 4
                ix = np.asarray(skin.properties["ix"], dtype=np.int64).reshape(count, per)
                w = np.asarray(skin.properties["w"], float).reshape(count, per)
                pattern = ix[np.nonzero(weapon[span])[0][0]].copy() if weapon[span].any() else np.full(per, -1)
                row_ix = pattern.copy()
                row_ix[0] = local_ix[grip.hand]
                row_ix[1:] = pattern[1:]
                new_ix = np.tile(row_ix, (new_count, 1))
                new_w = np.zeros((new_count, per))
                new_w[:, 0] = 1.0
                skin.properties["ix"] = [int(v) for v in np.concatenate([ix[~drop], new_ix]).ravel()]
                skin.properties["w"] = [float(v) for v in np.concatenate([w[~drop], new_w]).ravel()]
            tri_all = np.concatenate([remap[tri_keep], full_map[new_tris]])
            node.properties["tri"] = [int(v) for v in tri_all.ravel()]
            points = np.asarray(node.properties["p"], float).reshape(-1, 3)
            if node.child("aabb") is not None:
                node.child("aabb").properties["min"] = [float(v) for v in points.min(axis=0)]
                node.child("aabb").properties["max"] = [float(v) for v in points.max(axis=0)]
            if "boundingsphere" in node.properties:
                centre = points.mean(axis=0)
                node.properties["boundingsphere"] = [*(float(v) for v in centre), float(np.linalg.norm(points - centre, axis=1).max())]
            out = {"vertices_before": count, "vertices_after": len(points), "triangles_before": len(tri_old), "triangles_after": len(tri_all),
                   "dropped_vertices": int(drop.sum()), "new_vertices": new_count}
            offset += count
    if not out:
        raise ValueError("no mesh stream holds the old hand")
    write(target, root)
    return out


def read_uv(path: Path) -> np.ndarray:
    """The first UV set of every vertex of every stream, in file order (as `pdx_deform.load_mesh` orders vertices)."""

    from .pdx_binary import read

    uv = []
    for shape in read(path).child("object").children:
        for node in (child for child in shape.children if child.name == "mesh"):
            count = len(node.properties.get("p", [])) // 3
            values = np.asarray(node.properties.get("u0", []), float)
            uv.append(values.reshape(-1, 2) if len(values) == count * 2 else np.zeros((count, 2)))
    return np.concatenate(uv)


# ---------------------------------------------------------------------------------------------------------------------------------- checking


def check_swapped(before: pdx_deform.SkinnedMesh, after: pdx_deform.SkinnedMesh, grip: grip_fix.Grip, new_grip: grip_fix.Grip, plan: Plan) -> Dict[str, object]:
    """Numbers measured on the written mesh."""

    fist = plan.fist
    hand_bone = after.bones.index(grip.hand)
    on_hand = (after.joints == hand_bone) & (after.weights > 0)
    weight = (after.weights * on_hand).sum(axis=1)
    new_hand = new_grip.hand_vertices
    pos = after.positions
    a = grip.axis
    # Hand vertices against the haft's cylinder (the weapon's own axis through the loop centre, over the span the fist covers).
    rel = pos[new_hand] - fist.centre
    along = rel @ a
    radial = np.linalg.norm(rel - np.outer(along, a), axis=1)
    near = np.abs(along) < 0.5 * fist.palm_width + 0.1 * fist.hand_length
    inside = int(((radial < fist.hold - 1e-6) & near).sum())
    # Triangles of the new hand.
    tri = after.triangles
    is_new = np.zeros(len(pos), bool)
    is_new[new_hand] = True
    sel = is_new[tri].all(axis=1)
    area = 0.5 * np.linalg.norm(np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]]), axis=1)
    # The rest of the unit: every vertex the file still holds from before keeps its place, the weapon's moved by exactly the plan's delta
    # (a single mesh stream only: the new vertices then follow the kept ones).
    report = pdx_deform.surface_report(after)
    report_before = pdx_deform.surface_report(before)
    moved = None
    weapon_error = None
    if plan.dropped is not None and len(np.unique(before.shape)) == 1 and len(pos) == int((~plan.dropped).sum()) + len(new_hand):
        kept = np.nonzero(~plan.dropped)[0]
        diff = pos[: len(kept)] - before.positions[kept]
        is_weapon = np.zeros(len(before.positions), bool)
        is_weapon[grip.weapon] = True
        weapon_kept = is_weapon[kept]
        moved = float(np.abs(diff[~weapon_kept]).max()) if (~weapon_kept).any() else 0.0
        weapon_error = float(np.abs(diff[weapon_kept] - plan.weapon_delta).max())
    return {
        "new_hand_vertices": int(len(new_hand)), "new_hand_triangles": int(sel.sum()), "vertices_before": int(len(before.positions)),
        "vertices_after": int(len(pos)), "triangles_before": int(len(before.triangles)), "triangles_after": int(len(tri)),
        "hand_weights_all_one": bool(np.allclose(weight[new_hand], 1.0)),
        "hand_vertices_inside_haft": inside, "zero_area_triangles_in_new_hand": int((area[sel] < 1e-10 * max(before.height, 1.0) ** 2).sum()),
        "min_new_triangle_area": float(area[sel].min()) if sel.any() else 0.0, "nan_positions": int(np.isnan(pos).sum()),
        "open_edges_before": report_before.open_edges, "open_edges_after": report.open_edges, "open_loops_after": report.open_loops[:6],
        "nonmanifold_after": report.nonmanifold_edges, "nonmanifold_before": report_before.nonmanifold_edges,
        "winding_flips_after": report.winding_flips, "winding_flips_before": report_before.winding_flips,
        "inside_out_after": report.inside_out_parts[:4], "inside_out_before": report_before.inside_out_parts[:4],
        "non_hand_max_move": moved, "weapon_translation_error": weapon_error,
    }


def new_body_open_edges(plan: Plan) -> Dict[str, int]:
    """Edges of the new triangles only: how many are open (used once) and how many of them are ring 0's own, and how many are used more than twice."""

    count = len(plan.geometry.positions)
    tri = np.where(plan.geometry.triangles >= 0, plan.geometry.triangles, count + (-1 - plan.geometry.triangles))
    edges = np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1)
    keys, counts = np.unique(edges, axis=0, return_counts=True)
    is_ring = (keys[:, 0] >= count) & (keys[:, 1] >= count)
    return {"edges": int(len(keys)), "open_edges": int((counts == 1).sum()), "open_edges_not_on_ring0": int(((counts == 1) & ~is_ring).sum()),
            "ring0_edges": int(is_ring.sum()), "edges_used_more_than_twice": int((counts > 2).sum())}
