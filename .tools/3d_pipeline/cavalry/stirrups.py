"""Turn dangling irons across a boot, with the original textured leather still attached above."""

from __future__ import annotations

import numpy as np

from armed.soldier import Stop
from lib import pdx_deform as deform
from lib.tripo_arm_seat import welded_pieces


def loop(points, faces, tread, height):
    """Flood from the metal footplate up to the narrow strap, before the tack joins the horse."""
    delta = points - tread
    near = np.linalg.norm(delta[:, [0, 2]], axis=1) < .056 * height
    outside = np.sign(tread[0]) * delta[:, 0] > 0
    candidates = np.flatnonzero(near & outside & (delta[:, 1] <= 0) & (delta[:, 1] > -.027 * height))
    if not len(candidates):
        raise Stop("no connected footplate, check the two hanging stirrups on the horse")
    seed = candidates[np.argmin(delta[candidates, 1])]
    for cut in np.linspace(.081, .046, 8):
        mask = (delta[:, 1] < cut * height) & (delta[:, 1] >= -.08 * height)
        labels = welded_pieces(points, faces, mask)
        group = labels == labels[seed]
        shape = delta[group]
        if len(shape) >= 12 and shape[:, 1].min() > -.035 * height and np.linalg.norm(shape[:, [0, 2]], axis=1).max() < .08 * height:
            return group, cut * height
    raise Stop("cannot separate a hanging stirrup from the horse. Leave a gap between the iron and the saddle blanket")


def boot(mesh, side, scale):
    lead = np.array([b.split(":")[-1] for b in mesh.bones])[deform.dominant_bones(mesh)]
    toe = next(i for i, b in enumerate(mesh.bones) if b.split(":")[-1] == side + "ToeBase")
    ball = np.linalg.inv(mesh.inverse_bind[toe])[:3, 3]
    on = np.isin(lead, [side + "Foot", side + "ToeBase"])
    foot = mesh.positions[on] - ball
    h = np.ptp(mesh.positions[~np.isin(lead, ["Weapon", "Shield"]), 1])
    band = foot[np.abs(foot[:, 2]) < .02 * h]
    if not len(band):
        raise Stop(f"no boot geometry around {side}ToeBase, check the foot weights")
    ball[1] += foot[np.abs(foot[:, 2]) < .033 * h, 1].min()
    triangles = mesh.triangles[on[mesh.triangles].all(1)]
    return (mesh.positions[triangles] - ball) * scale, band[:, 0].min() * scale, band[:, 0].max() * scale


def lower_surface(triangles, samples):
    """Vertical intersections on triangles, including plates without vertices near the middle."""
    a, b, c = np.moveaxis(triangles, 1, 0)
    b, c = b - a, c - a
    det = b[:, 0] * c[:, 2] - b[:, 2] * c[:, 0]
    a, b, c, det = [q[np.abs(det) > 1e-10] for q in (a, b, c, det)]
    dx, dz = samples[:, None, 0] - a[:, 0], samples[:, None, 1] - a[:, 2]
    u = (dx * c[:, 2] - dz * c[:, 0]) / det
    v = (dz * b[:, 0] - dx * b[:, 2]) / det
    hit = (u >= 0) & (v >= 0) & (u + v <= 1)
    y = a[:, 1] + b[:, 1] * u + c[:, 1] * v
    return np.where(hit, y, np.inf).min(axis=1, initial=np.inf)


def flank_gap(points, triangles, sign):
    """Signed clearance of the foot from the actual outer flank, including a saddle blanket."""
    lo, hi = points[:, 1:].min(0), points[:, 1:].max(0)
    near = ((triangles[:, :, 1:].max(1) >= lo) & (triangles[:, :, 1:].min(1) <= hi)).all(1)
    # Cast across X, using the same two-dimensional intersection as the plate check.
    side = triangles[near][:, :, [1, 0, 2]] * [1, -sign, 1]
    return np.min(sign * points[:, 0] + lower_surface(side, points[:, 1:]))


def plate_gap(foot, iron, height):
    samples = np.array(np.meshgrid(np.linspace(-.03, .03, 27), np.linspace(-.03, .016, 19))).reshape(2, -1).T * height
    plate = iron[iron[:, :, 1].mean(1) < 0.]
    return (lower_surface(foot, samples) + lower_surface(plate * [1, -1, 1], samples)).min()


def shading(points, faces, normals, locked):
    a, b, c = np.moveaxis(points[faces], 1, 0)
    sums = np.zeros_like(points)
    area = np.cross(b - a, c - a)
    for column in faces.T:
        np.add.at(sums, column, area)
    norm = np.linalg.norm(sums, axis=1)
    use = locked & (norm > 1e-10)
    normals[use] = sums[use] / norm[use, None]


def fit(points, faces, treads, mesh, scale):
    """Positions and treads in the horse mesh's bind space (+Y up, -Z forward)."""
    height = np.ptp(points[:, 1])
    locked = np.zeros(len(points), bool)
    for side, tread in treads.items():
        group, limit = loop(points, faces, tread, height)
        arch = .032 * height
        if limit < .065 * height:
            # A broad saddle blanket can join the iron below its crown. Carry the turn through
            # the narrow end of the leather so neither metal branch has to fold flat.
            x, y, z = ((points - tread) / height).T
            neck = (y >= .04) & (y < .078) & (np.abs(z) < .024) & (np.abs(x) < .02)
            group |= neck & (np.sign(tread[0]) * x > -.002)
            limit, arch = .078 * height, .05 * height
        locked |= group
        shape = points[group] - tread
        x, y, z = shape.T
        base = y < .002 * height
        lower, upper = shape[base].min(0), shape[base].max(0)
        centre = (lower + upper) / 2
        radius = (upper[2] - lower[2]) / 2
        foot, left, right = boot(mesh, side, scale)
        arm = (right - left) / 2 + .009 * height
        # A quarter turn under the leather. Ease the rotation out above the instep.
        fraction = np.clip((limit - y) / (limit - arch), 0, 1)
        share = fraction ** 2 * (3 - 2 * fraction)
        moved = shape.copy()
        # Fit the ball of the foot to the plate while leaving the heel outside the blanket.
        sign = np.sign(tread[0])
        body = points[faces[~group[faces].any(1)]]
        vertices = np.unique(foot.reshape(-1, 3), axis=0)
        gap = flank_gap(vertices + tread, body, sign)
        # The shin angles in above the heel. Leave room for it as well as the boot.
        shift = sign * max(0., .183 * height - abs(tread[0]), .017 * height - gap)
        tread[0] += shift
        if upper[0] - lower[0] < upper[2] - lower[2]:
            moved[:, 0] = (left + right) / 2 + (z - centre[2]) * arm / (.71 * radius)
            moved[:, 2] = -(x - centre[0]) - .012 * height
            moved[:, 1] += .012 * height * np.clip(y / (.027 * height), 0, 1)
        moved[:, 0] += shift
        points[group] += share[:, None] * (moved - shape)
        iron = points[faces[group[faces].all(1)]] - tread
        gap = plate_gap(foot, iron, height)
        if abs(gap) > .015 * height:
            raise Stop(f"no solid plate under the {side.lower()} boot. Check the stirrup opening and foot weights")
        points[group, 1] += gap * np.clip(1 - y / (.04 * height), 0, 1)
    return locked
