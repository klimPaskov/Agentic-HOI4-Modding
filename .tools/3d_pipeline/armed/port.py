"""Place the rifle butt clear of the legs through a full walking or running stride."""

from __future__ import annotations

from itertools import product

import numpy as np

from armed.raster import covered

UP = np.array([0., 1., 0.])
ACROSS, LIFT, FORWARD = .5, .8, .34
GRIP = np.array([-.055, -.225, .155])
SCALE = 250  # Samples per body height, in a square below the shoulders.
SIZE = 160
ORIGIN = np.array([SIZE / 2, SIZE * .08])


def within_reach(shoulder, goal, reach):
    """Clamp a single firing hand or a whole grid of trial positions to the same reach."""
    delta = goal - shoulder
    d = np.linalg.norm(delta, axis=-1, keepdims=True)
    return shoulder + delta * np.minimum(1., reach / np.maximum(d, 1.e-9))


def butt(body, gun, rake, frame):
    """All vertices and face centres below the gripping hand, in the soldier's facing frame."""
    steel = body.lead == body.i["Weapon"]
    faces = body.mesh.triangles
    points = np.vstack([body.P[steel], body.P[faces[steel[faces].all(1)]].mean(1)])
    delta = (points - gun.grip) / body.H
    delta = delta[delta @ gun.line < -.045]
    target = frame(np.array([ACROSS, LIFT, rake]), np.array([-.2, 0., 1.]))
    return delta @ frame(gun.line, gun.top) @ target.T


def clearance(skin, faces, hands, stocks):
    """Project the front of the thighs and coat. Measure the gap behind every butt.

    A long thin stock can have very few vertices where it crosses a leg. Its
    closest distance matters even if that is a tiny share of the whole rifle.
    """
    _, pixels, _, depths = covered(skin[faces], None, SIZE, SCALE, False, origin=ORIGIN)
    front = np.full(SIZE * SIZE, -np.inf)
    np.maximum.at(front, pixels, depths)
    gap = np.full((len(stocks), len(hands)), np.inf)
    for i, shape in enumerate(stocks):
        if not len(shape):
            continue
        points = hands[:, None] + shape
        x, y = np.floor(points[:, :, :2] * [SCALE, -SCALE] + ORIGIN).astype(int).transpose(2, 0, 1)
        valid = (x >= 0) & (x < SIZE) & (y >= 0) & (y < SIZE)
        depth = front[np.clip(y * SIZE + x, 0, len(front) - 1)]
        gap[i] = np.where(valid, points[:, :, 2] - depth, np.inf).min(axis=1)
    return gap


def candidates(body, gun, frames, facing, frame):
    """Rank the holds by their worst clearance before solving either arm."""
    shifts = list(product(np.arange(0., .076, .015), (0., .012, .024), (0., .02, .04)))
    rakes = [FORWARD, .22, .12, .04, 0.]
    stocks = [butt(body, gun, rake, frame) for rake in rakes]
    goals = GRIP + np.array([[-q, u, p] for p, q, u in shifts])
    below = np.array([name.endswith(("Leg", "Hips")) or name.startswith("Spine") for name in body.names])
    faces = body.mesh.triangles
    faces = faces[below[body.lead[faces]].all(1)]
    gap = np.full((len(stocks), len(shifts)), np.inf)
    for pose in frames:
        forward = facing(body, pose)
        axes = np.stack([np.cross(UP, forward), UP, forward], 1)
        right, left = (pose[body.i[side + "Arm"]][:3, 3] for side in ("Right", "Left"))
        chest = (right + left) * .5
        shoulder = (right - chest) @ axes / body.H
        skin = (body.skin(pose) - chest) @ axes / body.H
        hands = within_reach(shoulder, goals, gun.reach / body.H)
        gap = np.minimum(gap, clearance(skin, faces, hands, stocks))
    # Prefer the usual position. Tilt the muzzle upright or lift the hands
    # before the stock touches the knee, allowing a centimetre for cloth.
    for i, rake in enumerate(rakes):
        for j, (p, q, u) in enumerate(shifts):
            cost = 12 * (p + 1.3 * (q + u)) + 1.3 * (FORWARD - rake)
            penalty = 140. * max(0., .007 - gap[i, j])
            yield cost + penalty, (p, q, u), rake
