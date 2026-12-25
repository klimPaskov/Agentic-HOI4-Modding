"""Find a hand-width of stock behind a protruding trigger guard. Weapon units are metres."""

from __future__ import annotations

import numpy as np


def muzzle_frame(vertices, inverse_bind, weapon, height):
    """Locator in the detached weapon's bone space. Local -Z points down the barrel."""
    from scipy.spatial.transform import Rotation

    direction = inverse_bind[:3, :3] @ weapon["line"]
    direction /= np.linalg.norm(direction)
    up = inverse_bind[:3, :3] @ weapon["top"]
    up -= (up @ direction) * direction
    up /= np.linalg.norm(up)
    rotation = np.stack([np.cross(up, -direction), up, -direction], axis=1)
    if "muzzle" in weapon:
        # A bayonet or a sight can project ahead of the actual mouth of the barrel.
        tip = (inverse_bind @ np.append(weapon["muzzle"], 1.))[:3]
        gap = np.maximum(0., np.maximum(vertices.min(0) - tip, tip - vertices.max(0)))
        if np.linalg.norm(gap) > .025 * height:
            raise ValueError("the muzzle marker is outside the rifle. Move it to the mouth of the barrel")
    else:
        along = vertices @ direction
        nose = vertices[along > along.max() - .01 * height]
        tip = (nose.min(0) + nose.max(0)) / 2
        tip += direction * (along.max() - tip @ direction)
    return tip + direction * (.004 * height), Rotation.from_matrix(rotation).as_quat()


def narrow_stock(vertices, triangles, grip, fore, radius, supporting):
    """Fit the wood only under a hand and feather the transition to the rest of the rifle."""
    if supporting:
        start, end = grip[1] + .52 * (fore[1] - grip[1]), fore[1] + .05
    else:
        start, end = grip[1] - .045, grip[1] + .035

    def axis(y):
        if not supporting:
            return np.broadcast_to(grip, (len(y), 3))
        return grip + (fore - grip) * ((y - grip[1]) / (fore[1] - grip[1]))[:, None]

    y = vertices[:, 1]
    near = vertices[(y > start - .03) & (y < end + .03)]
    if not len(near):
        # A low-poly stock can span the whole hand with no vertex inside the grip.
        edges = np.vstack([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]])
        near = section(vertices[edges.T], .5 * (end + start))
        if not len(near):
            raise ValueError("the stock does not cross the hand. Check grip and fore on the rifle")
    offsets = (near - axis(near[:, 1]))[:, [0, 2]]
    wood = np.percentile(np.linalg.norm(offsets, axis=1), 85)
    ratio = float(np.clip(radius / max(wood, 1.e-6), .76, 1.))
    blend = np.clip(np.minimum(y - start + .05, end + .05 - y) / .05, 0, 1)
    blend = blend * blend * (3 - 2 * blend)
    centre = axis(y)[:, [0, 2]]
    vertices[:, [0, 2]] = centre + (vertices[:, [0, 2]] - centre) * (1 - blend * (1 - ratio))[:, None]
    return ratio


def section(edges, y):
    """Where the surface crosses a plane perpendicular to the barrel."""
    a, b = edges
    cross = (a[:, 1] <= y) & (b[:, 1] > y)
    start, stop = a[cross], b[cross]
    delta = stop - start
    return start + delta * ((y - start[:, 1]) / delta[:, 1])[:, None]


def index_reach(hand, centre, line, unit):
    """Actual front of a closed fist near the wood, excluding fingertips at the cuff."""
    points = (hand - centre) / unit
    axial = points @ line
    radial = np.linalg.norm(points - axial[:, None] * line, axis=1)
    near = axial[(radial < 0.045) & (np.abs(axial) < 0.085)]
    if not len(near):
        return 0.05
    return float(np.clip(np.percentile(near, 99) + 0.004, 0.035, 0.072))


def guard_edge(edges, start):
    """First downward step into a trigger loop. Ignore the bolt above the stock."""
    front = .225
    positions = np.arange(-.012, front, .002)
    profile = []
    for y in positions:
        ring = section(edges, start + y)
        if len(ring) < 3:
            return None
        profile.append(ring[:, 2].min())
    bottom = np.array(profile)
    # A stock can be sloped. Look for an abrupt drop on the underside
    # followed by a rise within the width of a trigger guard.
    for i in range(6, min(len(bottom) - 8, 75)):
        if bottom[i + 6] > bottom[i] - .012:
            continue
        low = bottom[i:i + 20].min()
        if bottom[i + 7:i + 57].max() < low + .012:
            continue
        step = np.flatnonzero(bottom[i:i + 7] < bottom[i] - .003)[0]
        return float(positions[i + step])
    return None


def stock_grip(vertices, triangles, grip, reach):
    """Seat the firing hand beside the guard, even when the grip marker is too far back."""
    sides = np.vstack([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]])
    a, b = vertices[sides.T]
    start = grip[1]
    near = (a[:, 1] < start + .23) & (b[:, 1] > start - .065)
    edges = a[near], b[near]
    offset = guard_edge(edges, start)
    if offset is None:
        return grip
    shift = float(np.clip(offset - reach - .003, -.05, .06))
    seat = section(edges, start + shift)
    if len(seat) < 3:
        return grip
    centre = (seat.min(0) + seat.max(0)) / 2
    if np.linalg.norm((centre - grip)[[0, 2]]) > .025:
        return grip
    return centre


def fore_positions(body, weapon, radius):
    """Measure hand seats on the actual fore-end, including the sights and receiver.

    The line between the two markers is often below the wood. Wide housings
    must remain outside the hand. For a lower handle under a wider upper
    barrel, measure the portion around the handle without moving up to it.
    """
    axes = np.stack([np.cross(weapon.line, weapon.top), weapon.line, weapon.top], axis=1)
    local = (body.P - weapon.grip) @ axes
    faces = body.mesh.triangles
    steel = body.lead == body.i["Weapon"]
    faces = faces[steel[faces].all(1)]
    a, b = local[np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]).T]
    near = (a[:, 1] < 1.3 * weapon.far) & (b[:, 1] > .3 * weapon.far)
    edges = a[near], b[near]
    seats = {}
    for share in (.60, .65, .70, .76, .83, .90, .95, 1., 1.05):
        mid = share * weapon.far
        rings = [section(edges, mid + t * body.H) for t in (-.026, -.013, 0., .013, .026)]
        if min(map(len, rings)) < 3:
            continue
        low = np.array([points.min(0) for points in rings])
        high = np.array([points.max(0) for points in rings])
        centres = (low + high) / 2
        centres[:, 2] = np.minimum(centres[:, 2], low[:, 2] + radius)
        centre = np.median(centres, axis=0)
        centre[1] = mid
        width = np.max((high - low)[:, 0]) / (2 * radius)
        depth = np.max((high - low)[:, 2]) / (2 * radius)
        penalty = 150 * max(0., width - 1.15) + 35 * max(0., depth - 1.20)
        seats[share] = (weapon.grip + axes @ centre, float(penalty))
    return seats or {1.: (weapon.fore, 0.)}
