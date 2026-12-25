"""Arm-swing rule for a catapult-type machine on the kit's towed-gun route (rig-research, machines, 19 Dec 2026).

The towed gun's barrel slides back along its bore (`static_kinds.tube_recoil`, STATIC-RECOIL). A throwing arm does not slide:
it turns about a horizontal axle. This module is the replacement rule, in Blender space (x across, y front is -y, z up), numpy only:

- `find_arm_pivot`: the pivot (where the arm passes the frame's axle) and the swing axis of a cut-out arm.
- `swing_angles`: the arm's angle per frame over rest, wind-up (cocking), release (fast throw), stop, settle and return.
- `swing_matrices`: the 4x4 pose of the arm bone per frame, T(pivot) R(axis, angle) T(-pivot), as the kit builds bone poses.
- `swing_findings`: STATIC-SWING, the check that replaces STATIC-RECOIL for a machine with an arm.
- `projectile_path`: the stone's path, riding the cup until release, then a ballistic arc.
- `bow_poses`: a bolt thrower's shot: the bow arms snap forward, the cord straightens, the bolt flies off and is loaded again.
- `rider_poses`: a sling that trails the arm and whips out at the release, and a stone that leaves the cup, flies and is
  loaded again before the clip ends.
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


RIDER_RULE = {
    "release_share": 0.95,       # of the throw: the stone leaves when the arm has turned this far (a sling lets go earlier)
    "launch_degrees": 30.0,      # above level, toward the front: the way the stone leaves
    "gravity": 0.009,            # of the arm's reach per frame squared (9.8 m/s2 at 30 frames a second for a 1.2 m arm)
    "speed_limit": 0.28,         # of the arm's reach per frame, so that the stone is seen for some frames
    "flight_frames": 14,         # it shrinks away over the last three of them
    "load_frames": 6,            # it grows back in the cup over the clip's last frames, once the arm is down
    "hidden": 0.01,              # the scale of a stone that is not there (never 0: the bone must stay invertible)
    "hang_clear_degrees": 25.0,  # an empty sling hangs straight down, but keeps this far behind the arm
    "hang_share": 0.16,          # of the clip: from the release to hanging
}


def _about_x(point, degrees: float, scale: float = 1.0) -> np.ndarray:
    out = np.eye(4)
    out[:3, :3] = rotation_matrix((1.0, 0.0, 0.0), degrees) * scale
    out[:3, 3] = np.asarray(point, float) - out[:3, :3] @ np.asarray(point, float)
    return out


def _load_poses(load, parent, release, rule, reach, sign, turned):
    """Keep the thrown load in world space until it returns to the moving cup."""
    frames = len(parent)
    load = np.asarray(load, float)
    at = np.array([p[:3, :3] @ load + p[:3, 3] for p in parent])
    speed = min(float(np.linalg.norm(np.diff(at[:release + 1], axis=0), axis=1).max(initial=0.0)), rule["speed_limit"] * reach)
    angle = math.radians(rule["launch_degrees"])
    velocity = speed * np.array([0.0, -sign * math.cos(angle), math.sin(angle)])
    poses = []
    for f in range(frames):
        n, scale, place = f - release, 1.0, at[f]
        if n > 0:
            place = at[release] + velocity * n - np.array([0.0, 0.0, 0.5 * rule["gravity"] * reach * n * n])
            scale = min(1.0, (rule["flight_frames"] - n) / 3.0)
            if n >= rule["flight_frames"]:
                place, scale = at[f], (f - (frames - 1 - rule["load_frames"])) / rule["load_frames"]
        scale = max(rule["hidden"], min(1.0, scale))
        world = np.eye(4)
        # it keeps its turn in the air, and turns back to its cup slowly while it is not seen
        back = _smooth(np.array((n - rule["flight_frames"]) / max(frames - 1 - release - rule["flight_frames"] - rule["load_frames"], 1)))
        turn = turned[f] if n <= 0 else turned[release] + (turned[f] - turned[release]) * float(back)
        world[:3, :3] = rotation_matrix((1.0, 0.0, 0.0), sign * turn) * scale
        world[:3, 3] = place - world[:3, :3] @ load
        poses.append(np.linalg.inv(parent[f]) @ world)
    return np.array(poses)


def rider_poses(turns: Sequence[float], sign: float, pivot, tip, sling=None, load=None, rule: dict = None) -> dict:
    """What rides on a throwing arm, per frame, as each bone's own pose under its parent: {"sling": (F, 4, 4) under the arm,
    "load": (F, 4, 4) under the sling, or the arm when there is none}. `turns` are the arm's signed turns about x in degrees,
    `sling` is where the sling hangs on the arm, `load` the stone's middle. Rest and last frame are the modelled pose."""

    rule = {**RIDER_RULE, **(rule or {})}
    pivot, tip = np.asarray(pivot, float), np.asarray(tip, float)
    turns = np.asarray(turns, float)
    frames, arm = len(turns), sign * turns
    reach = float(np.linalg.norm(tip - pivot))
    release = int(np.argmax(arm >= rule["release_share"] * arm.max() - 1e-6))
    heading = lambda v: math.degrees(math.atan2(v[2], sign * v[1]))  # 0 to the back, 90 up, 180 to the front
    arm_poses = swing_matrices(pivot, (1.0, 0.0, 0.0), turns)
    out, parent, turned = {}, arm_poses, arm.copy()  # `turned`: the turn of what carries the stone
    if sling is not None:
        sling = np.asarray(sling, float)
        hangs = np.asarray(load if load is not None else sling - [0.0, 0.0, 1.0], float) - sling
        rest, line = heading(hangs), heading(sling - pivot)
        whip = (line - rest) % 360.0  # so far it turns on the arm until it lies in the arm's own line
        length = float(np.linalg.norm(hangs))
        world = np.zeros(frames)
        for f in range(frames):
            if f <= release:
                world[f] = rest + arm[f] + whip * arm[f] / arm[release]
            else:
                thrown = rest + arm[release] + whip
                down = max(-90.0, line + arm[f] - 180.0 + rule["hang_clear_degrees"])
                fall = float(_smooth(np.array((f - release) / max(rule["hang_share"] * frames, 1.0))))
                world[f] = thrown + (down - thrown) * fall
            # the pouch never goes below where it lies at rest: it slides along its trough until the arm lifts it off
            height = arm_poses[f][:3, :3] @ sling + arm_poses[f][:3, 3]
            above = (height[2] - (sling[2] + hangs[2])) / length
            if above < 1.0 and math.sin(math.radians(world[f])) < -above:
                world[f] = -180.0 + math.degrees(math.asin(max(-1.0, above)))
        out["sling"] = np.array([_about_x(sling, sign * (world[f] - rest - arm[f])) for f in range(frames)])
        parent = np.array([a @ s for a, s in zip(arm_poses, out["sling"])])
        turned = world - rest
    if load is not None:
        out["load"] = _load_poses(load, parent, release, rule, reach, sign, turned)
    return out


BOW_RULE = {
    "shot_frame": 3,             # the cord is let go here
    "snap_frames": 3,            # and is straight this many frames later
    "flight_frames": 11,         # of the bolt, counted from then: it shrinks away over the last three
    "draw_share": (0.40, 0.90),  # of the clip: the cord is drawn back slowly between these
    "load_frames": 6,            # the bolt lies on the rail again over the clip's last frames
    "hidden": 0.01,
    "kick_share": 0.15,          # of the gun's recoil that the carriage of a machine without powder keeps in its attack
}


def _bolt_pose(f, bolt, along, rule, frames, shot, straight, travel, gone):
    """Travel with the cord, then move freely until the next loading cycle."""
    n, scale, place = f - straight, 1.0, gone if f <= straight else 0.0
    if 0 < n < rule["flight_frames"]:
        place = travel + n * travel / (straight - shot)
        scale = (rule["flight_frames"] - n) / 3.0
    elif n > 0:
        scale = (f - (frames - 1 - rule["load_frames"])) / rule["load_frames"]
    scale = max(rule["hidden"], min(1.0, scale))
    flown = np.eye(4)
    flown[:3, :3] *= scale
    flown[:3, 3] = bolt - along * place - scale * bolt
    return flown


def bow_poses(frames: int, pivots, tips, nock, bolt, rule: dict = None) -> dict:
    """A bolt thrower's shot, per frame, as each bone's own pose under its parent: {"bow_1", "bow_2" (under the body), "cord_1",
    "cord_2" (each under its bow arm), "barrel": the bolt (under the body)}. `pivots` are the two arms' axles in their springs,
    `tips` where each half of the cord is tied, `nock` where the halves meet on the drawn bolt, `bolt` the bolt's middle. Each half
    keeps its length: the arms turn forward until the cord is straight, which carries the nock along the rail."""

    rule = {**BOW_RULE, **(rule or {})}
    pivots, tips, nock, bolt = [np.asarray(p, float) for p in pivots], [np.asarray(p, float) for p in tips], np.asarray(nock, float), np.asarray(bolt, float)
    along = nock - np.mean(tips, axis=0)  # from the tips' line back to the nock
    across = _unit(tips[0] - tips[1])
    along = _unit(along - across * (along @ across))
    up = _unit(np.cross(across, along))
    middle = nock

    def pose(k, turn):
        """The arm's turn about `up` (degrees, toward the front), its cord half's turn under it, and how far the nock went."""
        side = 1.0 if (tips[k] - middle) @ across > 0 else -1.0
        arm = np.eye(4)
        arm[:3, :3] = rotation_matrix(up, turn * side * spin)
        arm[:3, 3] = pivots[k] - arm[:3, :3] @ pivots[k]
        tip = arm[:3, :3] @ tips[k] + arm[:3, 3]
        length = float(np.linalg.norm((nock - tips[k]) - up * ((nock - tips[k]) @ up)))
        wide = abs(float((tip - middle) @ across))
        back = math.sqrt(max(length * length - wide * wide, 0.0))
        new = tip - across * float((tip - middle) @ across) + along * back
        before, after = nock - tips[k], new - tip
        angle = lambda v: math.degrees(math.atan2(v @ along, v @ across))
        cord = np.eye(4)
        cord[:3, :3] = arm[:3, :3].T @ rotation_matrix(np.cross(across, along), angle(after) - angle(before))
        cord[:3, 3] = tips[k] - cord[:3, :3] @ tips[k]
        return arm, cord, float((nock - new) @ along), length - wide

    spin = 1.0
    if (rotation_matrix(up, 5.0) @ (tips[0] - pivots[0]) - (tips[0] - pivots[0])) @ along > 0:
        spin = -1.0
    spin *= 1.0 if (tips[0] - middle) @ across > 0 else -1.0
    full = 0.0
    while full < 60.0 and pose(0, full + 0.1)[3] > 1e-3 * np.linalg.norm(tips[0] - nock):
        full += 0.1
    shot, straight = int(rule["shot_frame"]), int(rule["shot_frame"] + rule["snap_frames"])
    first, last = (int(round(s * (frames - 1))) for s in rule["draw_share"])
    travel = pose(0, full)[2]
    table = np.linspace(0.0, full, 200)
    went = np.array([pose(0, t)[2] for t in table])
    out = {key: [] for key in ("bow_1", "bow_2", "cord_1", "cord_2", "barrel")}
    for f in range(frames):
        if f <= shot or f >= last:
            gone = 0.0
        elif f <= straight:
            gone = travel * ((f - shot) / (straight - shot)) ** 1.5
        elif f <= first:
            gone = travel
        else:
            gone = travel * (1.0 - float(_smooth(np.array((f - first) / max(last - first, 1)))))
        turn = float(np.interp(gone, went, table))
        for k in (0, 1):
            arm, cord, _g, _l = pose(k, turn)
            out[f"bow_{k + 1}"].append(arm)
            out[f"cord_{k + 1}"].append(cord)
        out["barrel"].append(_bolt_pose(f, bolt, along, rule, frames, shot, straight, travel, gone))
    return {key: np.array(value) for key, value in out.items()}


WEIGHT_SWAY = 9.0  # degrees a hinged counterweight swings past plumb after the throw; it dies out


def weight_poses(turns: Sequence[float], sign: float, hinge) -> np.ndarray:
    """A counterweight hinged on the short end of a throwing arm, per frame, as its own pose under the arm: it stays upright
    while the arm turns, and sways out after the throw. Rest and last frame are the modelled pose."""

    turns = np.asarray(turns, float)
    frames, arm = len(turns), sign * turns
    top = int(np.argmax(arm))
    n = np.arange(frames) - top
    sway = np.where(n > 0, np.sin(np.maximum(n, 0) * 0.35) * np.exp(-np.maximum(n, 0) / 14.0), 0.0) * WEIGHT_SWAY
    sway *= _smooth(np.clip((frames - 1 - np.arange(frames)) / max(0.3 * frames, 1.0), 0.0, 1.0))
    return np.array([_about_x(hinge, -turns[f] + sign * sway[f]) for f in range(frames)])


HAUL_TURN = 30.0  # degrees: the most the winch turns in one frame (faster, it reads as a flicker and fails UNIT-ANIM-SPIN)


def haul_poses(ropes: Sequence[Tuple[Sequence[float], np.ndarray]], segments: int, winch=None) -> dict:
    """The ropes from a winch to what it draws, per frame, each bone's own pose under the body: "haul_<rope>_<segment>" and "winch".

    `ropes` holds, per rope, where it leaves the winch and the (F, 3) track of the point it is tied to. A rope is `segments` equal
    pieces, all modelled in the same place, one rest length long: they slide out of each other as the rope runs out, so it neither
    stretches nor thins. The winch turns about x as the first rope runs out and is wound in, at most HAUL_TURN a frame."""

    out = {}
    runs = None
    for r, (start, track) in enumerate(ropes):
        start, track = np.asarray(start, float), np.asarray(track, float)
        line = track - start
        lengths = np.linalg.norm(line, axis=1)
        rest, unit = lengths[0], line / lengths[:, None]
        runs = lengths - rest if runs is None else runs
        for i in range(segments):
            poses = []
            for f in range(len(track)):
                axis = np.cross(unit[0], unit[f])
                degrees = math.degrees(math.atan2(float(np.linalg.norm(axis)), float(unit[0] @ unit[f])))
                m = np.eye(4)
                m[:3, :3] = rotation_matrix(axis, degrees) if degrees > 1e-6 else np.eye(3)
                m[:3, 3] = start + unit[f] * (max(lengths[f] - rest, 0.0) * i / max(segments - 1, 1)) - m[:3, :3] @ start
                poses.append(m)
            out[f"haul_{r + 1}_{i + 1}"] = np.array(poses)
    if winch is not None:
        winch = np.asarray(winch, float)
        reach = max(float(np.linalg.norm((np.asarray(ropes[0][0], float) - winch)[1:])), 1e-6)
        turns = np.degrees(runs / reach)
        fastest = float(np.abs(np.diff(turns)).max(initial=0.0))
        turns = turns * min(1.0, HAUL_TURN / max(fastest, 1e-9))
        out["winch"] = np.array([_about_x(winch, t) for t in turns])
    return out


def shot_seconds(frames: int, moving: dict, fps: float = 30.0) -> float:
    """When the shot of a job's `moving_parts` is heard in its attack: as the stone leaves the arm, or the cord is let go."""

    if moving.get("bow"):
        return int({**BOW_RULE, **(moving.get("shot") or {})}["shot_frame"]) / fps
    if not moving.get("arm"):
        return 0.0
    angles = swing_angles(frames, {**RULE, **(moving.get("swing") or {})})
    share = {**RIDER_RULE, **(moving.get("throw") or {})}["release_share"]
    return int(np.argmax(angles >= share * angles.max() - 1e-6)) / fps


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
