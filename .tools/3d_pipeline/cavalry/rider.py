"""Solve the boots, reins and weapon in the moving saddle's frame."""

from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from armed import class_clips as C, gun_clips as gun
from armed.soldier import ROLES, Stop
from cavalry.fall import fall
from lib import pdx_deform as deform

X, Y, Z = np.eye(3)


def sole(b, side):
    """The ball of the foot rests on the tread. Use the actual boot sole below the toe joint."""
    foot, toe = b.pos(side + "Foot"), b.pos(side + "ToeBase")
    boot = b.P[np.isin(b.lead, [b.i[side + "Foot"], b.i[side + "ToeBase"]])]
    near = boot[np.abs(boot[:, 2] - toe[2]) < .033 * b.H]
    if not len(near):
        raise Stop(f"no boot at {side}ToeBase, check the foot weights in the rider's rest pose")
    return np.array([toe[0], near[:, 1].min(), toe[2]]) - foot


def seated(b, irons, rise):
    frame = [m.copy() for m in b.rest]
    offset = np.array([0, .068 + rise, -.008]) * b.H - b.pos("Hips")
    for m in frame:
        m[:3, 3] += offset
    for side, sign in (("Left", 1), ("Right", -1)):
        target = irons[side] - sole(b, side)
        # Knees point diagonally forward, out past the barrel of the horse.
        spread = max(.96, 7.5 * abs(irons[side][0]) / b.H)
        b.reach(frame, side + "UpLeg", side + "Leg", side + "Foot", target, Z + sign * spread * X)
        gap = np.linalg.norm(frame[b.i[side + "Foot"]][:3, 3] - target)
        if gap > .009 * b.H:
            raise Stop(f"the {side.lower()} boot cannot reach the iron. Check the saddle and rider proportions or increase --scale")
    return frame


def charge(t):
    """Couch on the first stride, strike on the second reach and recover on the third."""
    lower = C.smooth((t - .08) / .26) * C.smooth((.94 - t) / .26)
    thrust = C.smooth((t - .365) / .13) * C.smooth((.74 - t) / .20)
    return lower, thrust


def posture(b, frame, role, t):
    cycle = t * 2 * np.pi
    breath = np.sin(cycle)
    lean = {"idle": 3, "move": 8, "attack": 15, "defend": 7, "retreat": 19, "death": 3}[role]
    turn = 0.
    look = 0.
    if role == "idle":
        lean += 2 * np.sin(2 * cycle)
        turn, look = 8 * breath, 21 * breath
    elif role == "defend":
        lean += 17 * np.sin(np.pi * t) ** 2
        look = 13 * breath
    elif role == "attack":
        lower, thrust = charge(t)
        lean = 10 + 7 * lower + 14 * thrust + 2 * np.sin(3 * cycle)
        turn = 5 * lower - 22 * thrust
    else:
        lean += 4 * np.sin(cycle * (2 if role == "move" else 1))
        if role == "retreat":
            look = -35 * np.sin(np.pi * t) ** 2
    gun.stand_to_gun(b, frame, lean, turn)
    head = b.i["Head"]
    b.turn(frame, head, frame[head][:3, 3].copy(), Rotation.from_euler("y", look, degrees=True).as_matrix())


def rein(b, frame, role, t):
    arm, hand, fore = (b.i["Left" + name] for name in ("Arm", "Hand", "ForeArm"))
    shield = "Shield" in b.i
    guard = np.sin(t * np.pi) ** 2 if role == "defend" else 0
    # Keep the rim below the eyes and clear of the near knee. The elbow, cuff and boss move together.
    q = [.137, -.173 + .022 * guard, .13] if shield else [.012, -.105 + .03 * guard, .198]
    goal = frame[arm][:3, 3] + b.H * np.array(q)
    pole = X + .05 * Y - .74 * Z if shield else .6 * X - Y - .35 * Z
    b.reach(frame, "LeftArm", "LeftForeArm", "LeftHand", goal, pole)
    old = b.pos("LeftHand") - b.pos("LeftForeArm")
    new = frame[hand][:3, 3] - frame[fore][:3, 3]
    align = C.frame2(new, Y) @ C.frame2(old, b.line_left).T
    # Roll sleeve, hand and the strapped shield as one. A loose shield would slide along the arm.
    b.turn(frame, fore, frame[fore][:3, 3].copy(), align @ C.rot(b.rest[fore]) @ C.rot(frame[fore]).T)
    b.turn(frame, hand, frame[hand][:3, 3].copy(), align @ C.rot(b.rest[hand]) @ C.rot(frame[hand]).T)


def lance(b, frame, role, t, saddle, extra):
    """A fixed grip on the haft. Compensate for the pitch of each stride in the weapon arm."""
    lower, strike = charge(t) if role == "attack" else (0., 0.)
    degrees = {"idle": 79, "move": 66, "attack": 48 - 44 * lower - 7 * strike, "defend": 31, "retreat": 54, "death": 79}[role]
    angle = np.radians(degrees)
    direction = C.unit(saddle[:3, :3].T @ (np.sin(angle) * Y + np.cos(angle) * Z) - .035 * X)
    arm, fore, hand = (b.i["Right" + n] for n in ("Arm", "ForeArm", "Hand"))
    reach = [-.166, -.186, .105]
    if role == "attack":
        reach = [-.15, -.19 + .038 * lower + .06 * strike, .038 - .132 * lower + .352 * strike]
    reach[0] -= extra
    goal = frame[arm][:3, 3] + np.array(reach) * b.H
    b.reach(frame, "RightArm", "RightForeArm", "RightHand", goal, -.7 * X - .47 * Y - .85 * Z)
    axis = C.unit(frame[hand][:3, 3] - frame[fore][:3, 3])
    now = C.rot(frame[fore]) @ C.rot(b.rest[fore]).T
    roll, twist = gun.rolled(axis, now @ b.shaft[1], direction)
    b.turn(frame, fore, frame[fore][:3, 3].copy(), Rotation.from_rotvec(.6 * twist * axis).as_matrix())
    line = roll @ now @ b.shaft[1]
    rot = C.arc(line, gun.slant(line, direction, 7)) @ roll @ now
    frame[hand][:3, :3] = rot @ C.rot(b.rest[hand])
    grip = frame[hand][:3, 3] + rot @ (b.middle - b.pos("RightHand"))
    weapon = C.arc(rot @ b.shaft[1], direction) @ rot
    C.set_prop(b, frame, "Weapon", weapon, b.middle, grip)


def ride(b, rifle, role, t, saddle, irons, extra=0.):
    beat = {"move": 2, "attack": 3, "retreat": 1}.get(role, 0)
    rise = .017 * np.sin(beat * np.pi * t) ** 2
    frame = seated(b, irons, rise)
    posture(b, frame, role, t)
    if rifle:
        # Higher than a standing carry, so the butt clears both the raised knee and the saddle.
        rifle.push = np.array([.015, .02, .095])
        gun.take(b, rifle, frame, "port", t)
    else:
        rein(b, frame, role, t)
        lance(b, frame, role, t, saddle, extra)
    return frame


def clearance(b, frames):
    """Keep the shaft outside the posed knee and coat. A single offset per clip avoids wrist chatter."""
    i = b.i["Weapon"]
    legs = np.isin(b.lead, [b.i["RightLeg"], b.i["RightUpLeg"]])
    start, axis, length = b.shaft
    margin = .016 * b.H
    gap = 0.
    for frame in frames:
        transform = frame[i] @ b.ib[i]
        butt = transform[:3, :3] @ start + transform[:3, 3]
        direction = transform[:3, :3] @ axis
        leg = b.skin(frame)[legs] - butt
        # Compare side silhouettes over the finite length of the shaft.
        t = np.clip((leg[:, 1:] @ direction[1:]) / (direction[1:] @ direction[1:]), 0, length)
        delta = leg - t[:, None] * direction
        near = np.linalg.norm(delta[:, 1:], axis=1) < margin
        gap = max(gap, margin - delta[near, 0].min(initial=margin))
    return gap / b.H


def fire(b, rifle, irons, count):
    """Brace on the saddle and fit one stock position through the entire recoil cycle."""
    base = seated(b, irons, 0.)
    frames = [[m.copy() for m in base] for _ in range(count)]

    def ready(frame, t):
        gun.posture(b, rifle, "fire", frame, t)

    gun.clear(b, rifle, frames, ready, "fire")
    for k, frame in enumerate(frames):
        t = k / (count - 1)
        ready(frame, t)
        gun.take(b, rifle, frame, "fire", t, 2 * np.pi * t)
    return frames


def action(b, rifle, role, saddles, irons):
    def poses(extra):
        return [ride(b, rifle, role, k / (len(saddles) - 1), s, irons, extra) for k, s in enumerate(saddles)]

    frames = fire(b, rifle, irons, len(saddles)) if rifle and role == "attack" else poses(0.)
    if not rifle:
        gap = clearance(b, frames)
        if gap > 0:
            frames = poses(gap + .003)
    frames[-1] = frames[0]
    return frames


def animate(path, mount, mesh, treads, scale, is_rifle):
    b = C.Body(path)
    b.H = np.ptp(b.P[b.flesh, 1])
    node = mesh.bones.index("Saddle_Node")
    bind = np.linalg.inv(mesh.inverse_bind[node])
    irons = {side: (q - bind[:3, 3]) * [1, 1, -1] / scale for side, q in treads.items()}
    start = None
    for role in ROLES:
        anim = deform.load_anim(mount.with_name(f"{mount.stem}_{role}.anim"))
        poses = deform.skinning_matrices(mesh, anim)
        saddles = b.F @ (poses[:, node] @ bind) @ b.F
        saddles[:, :3, 3] /= scale
        rifle = gun.Gun(b, path.parent) if is_rifle else None
        if role == "death":
            if start is None:
                raise Stop("build the seated idle pose before the fall")
            fallen = deform.skin(mesh, poses[-1]) * [1, 1, -1] / scale
            frames = fall(b, start, saddles, fallen)
        else:
            frames = action(b, rifle, role, saddles, irons)
            if role == "idle":
                start = frames[0]
        C.write(b, frames, path.with_name(f"{path.stem}_{role}.anim"))
