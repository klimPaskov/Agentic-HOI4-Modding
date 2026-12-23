"""Arm-swing rule for a catapult-type machine on the kit's towed-gun route (rig-research, machines, 19 Dec 2026).

The towed gun's barrel slides back along its bore (`static_kinds.tube_recoil`, STATIC-RECOIL). A throwing arm does not slide:
it turns about a horizontal axle. This module is the replacement rule, in Blender space (x across, y front is -y, z up), numpy only:

- `find_arm_pivot`: the pivot (where the arm passes the frame's axle) and the swing axis of a cut-out arm.
- `swing_angles`: the arm's angle per frame over rest, wind-up (cocking), release (fast throw), stop, settle and return.
- `swing_matrices`: the 4x4 pose of the arm bone per frame, T(pivot) R(axis, angle) T(-pivot), as the kit builds bone poses.
- `swing_findings`: STATIC-SWING, the check that replaces STATIC-RECOIL for a machine with an arm.
- `projectile_path`: the stone's path, riding the cup until release, then a ballistic arc.
"""
from __future__ import annotations

import math
from typing import List, Sequence, Tuple

import numpy as np

UP = np.array([0.0, 0.0, 1.0])
FRONT = np.array([0.0, -1.0, 0.0])

# kit-style rule defaults (every number is a proposal for config/static_kinds.json "swing", none is measured on a unit yet)
RULE = {
    "windup_degrees": 28.0,      # the arm is drawn back this far against the throw before the shot
    "throw_degrees": 100.0,      # and swings this far past its rest in the throw (the stop bar ends it)
    "windup_share": 0.38,        # of the clip: rest to cocked
    "hold_share": 0.07,          # cocked and still
    "release_share": 0.17,       # cocked to the stop: the fast part
    "bounce_degrees": 5.0,       # the arm rebounds off the stop by this much, once
    "min_throw_degrees": 60.0,   # STATIC-SWING: the arm turns at least this far in the attack
    "min_windup_degrees": 10.0,  # and is drawn back at least this far first
    "min_speed_ratio": 3.0,      # the release is at least this many times faster than the average wind-up speed
    "return_share": 0.02,        # last frame within this share of the throw of the rest pose
    "max_step_degrees": 20.0,    # no frame jumps more than this (30 fps, so 600 degrees a second)
}


def _unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=float)
    return v / max(np.linalg.norm(v), 1e-12)


def arm_axis(points: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """The arm's centre and its long axis (principal direction), pointing from its butt (lower end) to its tip (higher end,
    or the front end when level)."""
    points = np.asarray(points, dtype=float)
    centre = points.mean(axis=0)
    axis = np.linalg.svd(points - centre, full_matrices=False)[2][0]
    axis = _unit(axis)
    along = (points - centre) @ axis
    ends = [points[along <= np.percentile(along, 5)].mean(axis=0), points[along >= np.percentile(along, 95)].mean(axis=0)]
    if ends[1][2] < ends[0][2] - 1e-9 or (abs(ends[1][2] - ends[0][2]) <= 1e-9 and ends[1][1] > ends[0][1]):
        axis = -axis
    return centre, axis


def find_arm_pivot(arm: np.ndarray, body: np.ndarray, pivot_share: float = 0.25) -> dict:
    """The pivot and swing axis of a throwing arm cut out of the model (`arm`, its points) beside the frame (`body`).

    The swing axis is horizontal and square to the arm: cross(arm axis, up), or x when the arm stands upright. The pivot is
    where the frame's axle crosses the arm: the frame points nearest the arm's own line, in the arm's length, give their
    position along it (median of the closest 3 %). A frame with nothing near the line falls back to `pivot_share` of the
    arm's length from its butt (a catapult's arm turns near its lower end)."""
    centre, axis = arm_axis(arm)
    along = (arm - centre) @ axis
    lo, hi = float(along.min()), float(along.max())
    swing = np.cross(axis, UP)
    swing = np.array([1.0, 0.0, 0.0]) if np.linalg.norm(swing) < 1e-6 else _unit(swing)
    off = body - centre
    t = off @ axis
    radial = np.linalg.norm(off - np.outer(t, axis), axis=1)
    inside = (t >= lo) & (t <= hi)
    method = "share"
    s = lo + pivot_share * (hi - lo)
    if inside.sum() >= 30:
        near = np.argsort(np.where(inside, radial, np.inf))[: max(10, int(0.03 * inside.sum()))]
        s = float(np.median(t[near]))
        method = "axle"
    pivot = centre + s * axis
    # the tip is the end of the arm farther from the pivot (a catapult's pivot is near its butt), whichever way the model lies
    far_hi = abs(hi - s) >= abs(lo - s)
    tip = centre + (hi if far_hi else lo) * axis
    butt = centre + (lo if far_hi else hi) * axis
    axis = axis if far_hi else -axis
    return {"pivot": pivot.tolist(), "axis": swing.tolist(), "arm_axis": axis.tolist(), "method": method,
            "butt": butt.tolist(), "tip": tip.tolist(), "length": hi - lo}


def throw_sign(pivot, axis, tip, up=UP, front=FRONT) -> float:
    """+1 when a positive turn about `axis` throws the tip up and toward the front, else -1 (the sense is fixed by the
    geometry, so the rule does not depend on which way the model faces)."""
    r = np.asarray(tip, float) - np.asarray(pivot, float)
    v = np.cross(np.asarray(axis, float), r)
    return 1.0 if float(v @ (up + front)) >= 0 else -1.0


def _smooth(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def swing_angles(frames: int, rule: dict = RULE) -> np.ndarray:
    """The arm's turn per frame in degrees, positive in the throw's sense: 0 at rest, `-windup` cocked, `throw` at the stop.

    rest to cocked (eased) -> hold -> release (accelerating, a squared ease-in so the arm is fastest at the stop) -> a bounce
    off the stop -> hold -> eased return to rest. The first and last frames are 0, so the clip loops into the idle."""
    w, hold, rel = rule["windup_share"], rule["hold_share"], rule["release_share"]
    f = np.arange(frames) / (frames - 1)
    a = np.zeros(frames)
    t1, t2, t3 = w, w + hold, w + hold + rel
    t4 = t3 + 0.08                                   # bounce
    t5 = t4 + 0.10                                   # hold at the stop
    for i, t in enumerate(f):
        if t < t1:
            a[i] = -rule["windup_degrees"] * _smooth(t / t1)
        elif t < t2:
            a[i] = -rule["windup_degrees"]
        elif t < t3:
            u = (t - t2) / rel
            a[i] = -rule["windup_degrees"] + (rule["throw_degrees"] + rule["windup_degrees"]) * (u * u)
        elif t < t4:
            u = (t - t3) / (t4 - t3)
            a[i] = rule["throw_degrees"] - rule["bounce_degrees"] * math.sin(math.pi * u)
        elif t < t5:
            a[i] = rule["throw_degrees"]
        else:
            a[i] = rule["throw_degrees"] * (1 - _smooth((t - t5) / (1 - t5)))
    a[0], a[-1] = 0.0, 0.0
    return a


def rotation_matrix(axis, degrees: float) -> np.ndarray:
    k = _unit(axis)
    th = math.radians(degrees)
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * (K @ K)


def swing_matrices(pivot, axis, angles: Sequence[float], sign: float = 1.0) -> np.ndarray:
    """(F, 4, 4): the arm bone's pose per frame, T(pivot) R T(-pivot), the form the kit's bone poses use."""
    pivot = np.asarray(pivot, float)
    out = np.tile(np.eye(4), (len(angles), 1, 1))
    for i, deg in enumerate(angles):
        out[i, :3, :3] = rotation_matrix(axis, sign * float(deg))
        out[i, :3, 3] = pivot - out[i, :3, :3] @ pivot
    return out


def swing_findings(angles: Sequence[float], rule: dict = RULE) -> List[Tuple[str, str, str]]:
    """STATIC-SWING: what STATIC-RECOIL checks for a barrel, for an arm that turns about a pivot."""
    a = np.asarray(angles, float)
    found: List[Tuple[str, str, str]] = []
    throw, cocked = float(a.max()), float(-a.min())
    if throw < rule["min_throw_degrees"]:
        found.append(("STATIC-SWING", "error", f"the arm throws {throw:.1f} degrees; at least {rule['min_throw_degrees']:.0f}"))
    rests_cocked = cocked < 1.0  # a machine modelled ready to shoot: it throws from rest and is wound back slowly afterwards
    if cocked < rule["min_windup_degrees"] and not rests_cocked:
        found.append(("STATIC-SWING", "error", f"the arm is drawn back {cocked:.1f} degrees before the shot; at least {rule['min_windup_degrees']:.0f}"))
    speed = np.abs(np.diff(a))
    peak = int(np.argmax(a))
    wind = speed[peak:] if rests_cocked else speed[: int(np.argmin(a))]
    wind = wind[wind > 0.05] if rests_cocked else wind
    if len(wind) and speed.max() < rule["min_speed_ratio"] * wind.mean():
        found.append(("STATIC-SWING", "error", f"the release peaks at {speed.max():.2f} degrees a frame against a wind-up average of {wind.mean():.2f}; it must be {rule['min_speed_ratio']:.0f} times faster"))
    if speed.max() > rule["max_step_degrees"]:
        found.append(("STATIC-SWING", "error", f"a frame jumps {speed.max():.1f} degrees; at most {rule['max_step_degrees']:.0f}"))
    if abs(a[-1]) > rule["return_share"] * max(throw, 1e-9):
        found.append(("STATIC-SWING", "error", f"the arm ends {a[-1]:.2f} degrees off its rest; it must come back"))
    if peak == 0 or peak == len(a) - 1:
        found.append(("STATIC-SWING", "error", "the throw never reaches its stop inside the clip"))
    return found


def release_frame(angles: Sequence[float]) -> int:
    """The frame the arm is fastest on the way up: the stone leaves the cup here (the attack sound goes here too)."""
    a = np.asarray(angles, float)
    speed = np.diff(a)
    return int(np.argmax(speed)) + 1


def projectile_path(tip_track: np.ndarray, release: int, gravity: float, flight_frames: int, dt: float, ground_z: float = 0.0) -> np.ndarray:
    """(F, 3): the stone's position per frame. It sits in the cup (`tip_track`, the cup's world position per frame) up to the
    release frame, then flies on the cup's own velocity and gravity (`gravity` in model units per second squared, z down) and
    stops on the ground; the unit's entity hides it with a scale of 0 once it lands (the .anim scale channel)."""
    path = np.array(tip_track, dtype=float)
    v = (path[release] - path[release - 1]) / dt
    p = path[release].copy()
    for i in range(release + 1, len(path)):
        v = v + np.array([0.0, 0.0, -gravity]) * dt
        p = p + v * dt
        if p[2] < ground_z or i - release > flight_frames:
            p[2] = max(p[2], ground_z)
            v = np.zeros(3)
        path[i] = p
    return path


def min_arm_gap(arm: np.ndarray, body: np.ndarray, matrices: np.ndarray, skip_near: np.ndarray = None, skip_radius: float = 0.0) -> float:
    """The closest an arm sample comes to a frame sample over the clip (a proxy for STATIC-PART-CLIP: sampled points, not
    edges). Samples within `skip_radius` of `skip_near` (the axle's seat) are left out."""
    best = np.inf
    keep = np.ones(len(arm), bool)
    if skip_near is not None and skip_radius > 0:
        keep = np.linalg.norm(arm - np.asarray(skip_near), axis=1) > skip_radius
    arm = arm[keep]
    for m in matrices:
        moved = arm @ m[:3, :3].T + m[:3, 3]
        for s in range(0, len(moved), 400):
            d = np.linalg.norm(moved[s:s + 400, None, :] - body[None, :, :], axis=2).min()
            best = min(best, float(d))
    return best
