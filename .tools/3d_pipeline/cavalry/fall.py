"""Release the rider from a tipping saddle, then bake the world-space fall back onto the moving attachment."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from armed import class_clips as C

RELEASE = 13
IMPACT = 36


def shift(frame, delta):
    for m in frame:
        m[:3, 3] += delta


def roll_shield(b, end):
    """The shield is strapped to the left arm. Roll it onto the upper side of the sleeve."""
    if "Shield" not in b.i:
        return
    fore, hand, shield = (b.i[name] for name in ("LeftForeArm", "LeftHand", "Shield"))
    elbow = end[fore][:3, 3].copy()
    axis = C.unit(end[hand][:3, 3] - elbow)
    points = b.P[b.lead == shield]
    plate = (end[fore] @ b.ib[fore])[:3, :3] @ (points.mean(0) - b.pos("LeftForeArm"))
    rot = C.frame2(axis, C.Y) @ C.frame2(axis, plate).T
    b.turn(end, fore, elbow, rot)
    end[hand] = end[fore] @ b.ib[fore] @ b.rest[hand]
    end[shield] = end[hand] @ b.ib[hand] @ b.rest[shield]
    # The arm can finish across the lap in a standing death clip. Bring it to
    # the side before interpolating, so the rim misses the rising thigh.
    upper = b.i["LeftArm"]
    pivot = end[upper][:3, 3].copy()
    reach = C.unit((end[hand][:3, 3] - pivot) * [1, 0, 1])
    across = C.unit((pivot - end[b.i["RightArm"]][:3, 3]) * [1, 0, 1])
    b.turn(end, upper, pivot, C.arc(reach, across))


def landing(b, start, side, horse):
    src = C.Clip(Path(C.__file__).parent / "clips/death-a.glb")
    parts = dict.fromkeys(("body", "left", "right"), src)
    end = C.pose(b, parts, dict.fromkeys(parts, 1.), lambda c: c.at(0)[c.ix("Hips")][:3, 3])
    C.lay_legs(b, [[m.copy() for m in start], end])
    # One leg folds outwards against the ground, while the other trails the hips.
    near, far = ("Left", "Right") if side < 0 else ("Right", "Left")
    for limb, yaw in ((near + "UpLeg", 35), (near + "Leg", -51), (far + "UpLeg", -10)):
        C.turn_all(b, b.i[limb], C.Y, end, np.radians(yaw * side))
    root = b.i["Hips"]
    b.turn(end, root, end[root][:3, 3].copy(), Rotation.from_euler("y", side * 19, degrees=True).as_matrix())
    roll_shield(b, end)
    points = b.skin(end)[b.lead != b.i["Weapon"]]
    flank = np.max(side * horse[:, 0])
    space = .054 * b.H
    shift(end, [side * (flank + space - np.min(side * points[:, 0])), -points[:, 1].min(), -points[:, 2].mean()])
    return end


def release(b, frames, k, side):
    """Carry the prop's momentum away from the animal. Its lowest point limits the tip as it rolls flat."""
    i = b.i["Weapon"]
    pts = b.P[b.lead == i]
    pivot = pts.mean(0)
    rel = pts - pivot
    start = frames[k][i] @ b.ib[i]
    r0 = start[:3, :3]
    centre = start[:3, 3] + r0 @ pivot
    d = C.unit(b.shaft[1])
    flat = C.Z * (np.sign(C.Z @ r0 @ d) or 1)
    r1 = C.arc(r0 @ d, flat) @ r0
    options = [Rotation.from_rotvec(flat * a).as_matrix() @ r1 for a in np.linspace(-np.pi, np.pi, 61)]
    r1 = min(options, key=lambda r: np.ptp(rel @ r[1]) + .002 * b.H * np.linalg.norm(r - r0))
    end = b.skin(frames[-1])[b.lead != i]
    outside = np.max(side * end[:, 0]) + .045 * b.H
    target = np.array([side * (outside - np.min(side * (rel @ r1[0]))), -(rel @ r1[1]).min(), centre[2]])
    # A full spear can still be half a body off the floor when its tip starts
    # to turn. Fall butt-first, then let the shaft rotate on that contact.
    flight = 17
    last = max(0, k - 1)
    prev = frames[last][i] @ b.ib[i]
    speed = (centre - (prev[:3, 3] + prev[:3, :3] @ pivot))[1] / b.H
    down = max(.032, -speed)
    slide = np.ptp(rel @ r1[2]) - np.ptp(rel @ r0[2])
    for j in range(k + 1, len(frames)):
        ticks = min(flight, j - k)
        t = ticks / flight
        turn = .12 * t + .88 * t ** 3
        rot = C.slerp(r0, r1, turn)
        # Match the sideways momentum until impact. Friction slows the final skid.
        travel = (t - max(0., t - .7) ** 2 / .6) / .85
        pos = centre + travel * (target - centre)
        pos[2] += flat[2] * .26 * max(0., slide) * turn
        floor = -(rel @ rot[1]).min()
        drop = down * ticks + .5 * (9.81 / 1.8) * (ticks / C.FPS) ** 2
        pos[1] = max(floor, centre[1] - b.H * drop) if ticks < flight else floor
        C.set_prop(b, frames[j], "Weapon", rot, pivot, pos)


def unseat(b, frame, launch, end, side, t):
    """Tip over the saddle with the horse, freeing both feet before the far leg crosses the back."""
    hip = b.i["Hips"]
    start = launch[hip][:3, 3]
    target = start + (end[hip][:3, 3] - start) * [t, t * t, t]
    # The stirrups initially carry the rider upwards. Fall under gravity once clear.
    target += b.H * 4 * t * (1 - t) * np.array([-.025 * side, .112, 0.])
    # Momentum carries the rider ahead of the collapsing flank after both
    # feet have come free. Keep the final pose clear in a side view.
    target += C.Z * (.42 * b.H * C.smooth((t - .36) / .64))
    shift(frame, target - frame[hip][:3, 3])
    spread = min(1., t / .19) * C.smooth((.85 - t) / .40)
    # Bring the knees slightly in again after the boots have cleared the
    # saddle. Holding the exit angle strains the inside of the thigh.
    relax = 10 * C.smooth((t - .18) / .12)
    for name, sign in (("LeftUpLeg", 1), ("RightUpLeg", -1)):
        j = b.i[name]
        angle = sign * ((23 if sign != side else 20) - relax) * spread
        b.turn(frame, j, frame[j][:3, 3].copy(), Rotation.from_euler("z", angle, degrees=True).as_matrix())
    roll = -side * 35 * np.sin(np.pi * t) ** 1.35
    b.turn(frame, hip, target, Rotation.from_euler("z", roll, degrees=True).as_matrix())


def withdraw(b, frame, start, saddle, t):
    """Slide the boots back through the moving irons before the legs swing apart."""
    free = C.smooth((t - .10) / .26)
    if free >= 1:
        return
    slide = C.smooth(t / .11)
    lift = C.smooth((t - .075) / .12)
    # As the toe leaves the tread, swing the ankle away from the wide
    # haunch. Pulling it straight back drags the calf through the flank.
    across = .035 * (C.smooth((t - .048) / .042) + lift)
    for side, sign in (("Left", 1), ("Right", -1)):
        thigh, knee, foot = (side + joint for joint in ("UpLeg", "Leg", "Foot"))
        ankle = frame[b.i[foot]]
        held = saddle @ start[b.i[foot]]
        # Clear the tread but keep the toe below the arch while pulling out.
        held[:3, 3] += saddle[:3, :3] @ np.array([sign * across, .004 + .06 * lift, -.057 * slide]) * b.H
        goal = (1 - free) * held[:3, 3] + free * ankle[:3, 3]
        pole = frame[b.i[knee]][:3, 3] - frame[b.i[thigh]][:3, 3]
        pole += saddle[:3, 0] * (sign * .13 * slide * (1 - free) * b.H)
        b.reach(frame, thigh, knee, foot, goal, pole)
        pivot = frame[b.i[foot]][:3, 3].copy()
        desired = C.slerp(C.rot(held), C.rot(ankle), free)
        b.turn(frame, b.i[foot], pivot, desired @ C.rot(frame[b.i[foot]]).T)


def fall(b, start, saddles, horse):
    side = np.sign(saddles[-1, 0, 3] - saddles[0, 0, 3]) or 1
    off, land = RELEASE, IMPACT
    launch = [saddles[off] @ m for m in start]
    end = landing(b, launch, side, horse)
    frames = []
    for k, saddle in enumerate(saddles):
        if k <= off:
            frame = [saddle @ m for m in start]
            flex = C.smooth(k / off)
            i = b.i["Spine"]
            b.turn(frame, i, frame[i][:3, 3].copy(), Rotation.from_euler("x", 15 * flex, degrees=True).as_matrix())
            if "Shield" in b.i:
                # The knee rises under the rim as the rider pitches forward.
                # Open the shoulder with the whole forearm still strapped in.
                j = b.i["LeftArm"]
                lift = Rotation.from_euler("z", 5 * flex, degrees=True).as_matrix()
                b.turn(frame, j, frame[j][:3, 3].copy(), lift)
            launch = frame
        else:
            t = min(1., (k - off) / (land - off))
            frame = C.mix(b, launch, end, C.smooth(t))
            unseat(b, frame, launch, end, side, t)
            withdraw(b, frame, start, saddle, t)
            low = b.skin(frame)[b.lead != b.i["Weapon"], 1].min()
            shift(frame, C.Y * max(0, -low))
        frames.append(frame)
    release(b, frames, off, side)
    return [[np.linalg.inv(saddle) @ m for m in frame] for saddle, frame in zip(saddles, frames)]
