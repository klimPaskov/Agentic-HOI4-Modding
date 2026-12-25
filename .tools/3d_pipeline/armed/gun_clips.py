"""The gun class: six clips for a body with a rifle in both hands. Called by class_clips.py.

Legs and torso come from the free library. The gun is placed first: at the shoulder when he fires, across the chest when he carries it. Then both
fists close on their own places of it, the right one at the wrist of the stock, the left one under the fore-end, and the arms follow."""
import json,sys
from pathlib import Path
import numpy as np
if __package__:
    from . import class_clips as C
    from . import field_motion, port, rifle_aim, rifle_drop, stock_fit
else:
    C = sys.modules.get("class_clips") or sys.modules["__main__"]
    import field_motion
    import port
    import rifle_aim
    import rifle_drop
    import stock_fit
from tripo.clip_check import points_inside_skin as inside

Ro, Y, Z, arc, frame2, rot, set_prop, slerp, smooth, unit = (getattr(C, x) for x in "Ro Y Z arc frame2 rot set_prop slerp smooth unit".split())
X = np.array([1.0, 0, 0])
ROLES = {
    "idle": dict(body="rifle-idle", right="rifle-idle", left="rifle-idle", seconds=5.2, breathe=0.012, look=24.0, sway=True, gun="low"),
    "move": dict(body="walk", right="walk", left="walk", feet=True, chin=6.0, gun="port"),
    "attack": dict(body="rifle-fire", right="rifle-fire", left="rifle-fire", play=(0.0, 0.0), seconds=2.0, gun="fire"),
    # The relaxed crouch rotates the forearms away from the gun. Keep the
    # firing grip without playing a shot while the legs and chest still move.
    "defend": dict(body="crouch-idle", right="rifle-fire", left="rifle-fire", arm_pose=0., seconds=3.0, breathe=0.012, gun="aim"),
    "retreat": dict(body="rifle-run", right="rifle-run", left="rifle-run", seconds=0.73, feet=True, field_run=True, hunch=8.0, gun="port"),
    "death": dict(body="death-b", right="death-b", left="death-b", play=(0.0667, .95), seconds=1.77, gun="port"),
}
SHOTS = (0.10, 0.43, 0.76)  # when he fires, as shares of the clip
SLANT = 16.0  # degrees
KICK = 0.026  # how far the gun comes back into the shoulder, in heights


def kick(t):
    """How far a shot throws him back at this share of the clip, 0 to 1."""
    return sum(float(np.exp(-(t - q) * 14.0) * (1 - np.exp(-(t - q) * 160.0))) if t >= q else 0.0 for q in SHOTS)


class Gun:
    def __init__(self, b, folder):
        j = json.loads((Path(folder) / "weapon.json").read_text(encoding="utf-8")); f = np.diag(b.F)[:3]; v = lambda k: np.array(j[k]) * f; self.line, self.top, self.grip, self.fore, self.butt = v("line"), v("top"), v("grip"), v("fore"), v("butt"); self.off = 0.0; self.ways = {}; self.push = np.zeros(3); self.turns = 16; self.worst = np.zeros(2)
        self.units_per_metre = j.get("units_per_metre", b.H / 1.8)
        self.rake = port.FORWARD
        arm = [b.pos("Right" + part) for part in ("Arm", "ForeArm", "Hand")]
        self.reach = .95 * (np.linalg.norm(arm[1] - arm[0]) + np.linalg.norm(arm[2] - arm[1]))
        self.near = float((self.grip - self.butt) @ self.line); self.far = float((self.fore - self.grip) @ self.line)
        grips = json.loads((Path(folder) / "grips.json").read_text(encoding="utf-8"))
        radius = grips["Right" if b.left else "Left"]["radius"] * b.H
        self.seats = stock_fit.fore_positions(b, self, radius)
        self.wide = not any(x <= .80 and penalty < 25 for x, (_, penalty) in self.seats.items())


def slant(a, d, most=SLANT):
    """The stock runs a little slanted through a real fist: up to SLANT degrees of the turn are left to the wrist's own ease."""
    a = unit(a); x = np.arccos(np.clip(a @ d, -1, 1)); m = np.radians(most); return d if x < 1e-6 else unit(Ro.from_rotvec(unit(np.cross(d, a)) * min(x, m)).as_matrix() @ d)


def rolled(ax, a, d):
    """The forearm rolls about its own length, as a real one does, before the wrist has to bend. At most 100 degrees."""
    p, q = a - (a @ ax) * ax, d - (d @ ax) * ax
    if np.linalg.norm(p) < 1e-6 or np.linalg.norm(q) < 1e-6: return np.eye(3), 0.0
    x = float(np.arctan2(np.cross(p, q) @ ax, p @ q)); x = float(np.clip(x, -np.radians(100), np.radians(100))); return Ro.from_rotvec(ax * x).as_matrix(), x


def stand_to_gun(b, G, lean, turn):
    """The left shoulder comes forward, so that the left hand reaches the fore-end, and the back stands up. The face stays to the enemy."""
    s, n, h = (b.i[q] for q in ("Spine", "Neck", "Head")); up = unit(G[n][:3, 3] - G[s][:3, 3]); want = unit(Y * np.cos(np.radians(lean)) + Z * np.sin(np.radians(lean))); rot(G[h]).copy(); C.facing(b, G)
    b.turn(G, s, G[s][:3, 3].copy(), arc(up, want)); across = unit((G[b.i["LeftArm"]][:3, 3] - G[b.i["RightArm"]][:3, 3]) * [1, 0, 1]); now = np.degrees(np.arctan2(across[2], across[0])); b.turn(G, s, G[s][:3, 3].copy(), Ro.from_euler("y", now - turn, degrees=True).as_matrix())
    b.turn(G, h, G[h][:3, 3].copy(), arc(rot(G[h]) @ rot(b.rest[h]).T @ Z, Z))


def fist(b, w, G, side, at, d, pole):
    """This fist closes round the gun at `at`, its opening along `d`. The hand turns as little as it can from its forearm."""
    arm, fore, hand = (b.i[side + x] for x in ("Arm", "ForeArm", "Hand")); line, mid = (b.shaft[1], b.middle) if side == "Right" else (b.line_left, b.middle_left); goal = at.copy()
    for _ in range(w.turns):
        b.reach(G, side + "Arm", side + "ForeArm", side + "Hand", goal, pole); now = rot(G[fore]) @ rot(b.rest[fore]).T; roll, x = rolled(unit(G[hand][:3, 3] - G[fore][:3, 3]), now @ line, d); l = roll @ now @ line; w.roll = x; w.bend = float(np.degrees(np.arccos(np.clip(unit(l) @ d, -1, 1)))); R = arc(l, slant(l, d, SLANT if side == "Right" else 6.0)) @ roll @ now; got = G[hand][:3, 3] + R @ (mid - b.pos(side + "Hand")); goal = goal + 0.55 * (at - got)
    ax = unit(G[hand][:3, 3] - G[fore][:3, 3]); b.turn(G, fore, G[fore][:3, 3].copy(), Ro.from_rotvec(ax * 0.6 * w.roll).as_matrix())  # the sleeve goes with it
    G[hand] = G[hand].copy(); G[hand][:3, :3] = R @ rot(b.rest[hand]); w.off = max(w.off, float(np.linalg.norm(got - at)) / b.H); return got


def place(b, w, G, grip, d, top):
    d = unit(d); top = unit(top - (top @ d) * d); R = frame2(d, top) @ frame2(w.line, w.top).T; set_prop(b, G, "Weapon", R, w.grip, grip); return grip + R @ (w.fore - w.grip), d


def elbow_angles(b, w, pose, grip, aim, left, low, fore):
    """Choose one pair of elbow angles and one supporting grip for a whole action."""
    def bend(side, at, angle, out):
        trial = [g.copy() for g in pose]
        previous, w.off = w.off, 0.
        fist(b, w, trial, side, at, aim, low(angle, out))
        error, w.off = w.off, previous
        return w.bend + .5 * max(0., np.degrees(abs(w.roll)) - 60) + 4000 * max(0., error - .002)

    right = min(range(0, 91, 15), key=lambda a: bend("Right", grip, a, -left))
    arm = [b.pos("Left" + part) for part in ("Arm", "ForeArm", "Hand")]
    reach = .93 * (np.linalg.norm(arm[1] - arm[0]) + np.linalg.norm(arm[2] - arm[1]))
    shoulder = pose[b.i["LeftArm"]][:3, 3]
    distance = {x: np.linalg.norm(fore(x) - shoulder) for x in w.seats}
    nearest = min(w.seats, key=distance.get)
    safe = min(w.seats, key=lambda x: w.seats[x][1])
    options = [x for x in w.seats if x in (nearest, safe) or distance[x] < reach]
    if w.wide:
        options = [x for x in options if w.seats[x][1] <= w.seats[safe][1] + 8]
    holds = [(a, x) for a in range(-30, 76, 15) for x in options]
    def cost(pair):
        angle, share = pair
        return bend("Left", fore(share), angle, left) + w.seats[share][1]
    return (right, *min(holds, key=cost))


def take(b, w, G, how, t=0.0, x=0.0):
    """Position the gun, then solve the arm joints back from the two grips."""
    H = b.H
    f = C.facing(b, G) if how not in ("fire", "aim") else Z
    left = np.cross(Y, f)
    s = G[b.i["RightArm"]][:3, 3]
    chest = (s + G[b.i["LeftArm"]][:3, 3]) / 2
    if how in ("fire", "aim"):
        k = kick(t) if how == "fire" else 0.
        d = unit(f + Y * (.11 * k) + .02 * left * np.sin(x))
        butt = s + H * (f * (.045 - KICK * k) + left * .030 + Y * .012)
        grip = butt + d * w.near
        top = Y
    elif how == "port":
        d = unit(port.ACROSS * left + port.LIFT * Y + w.rake * f)
        grip = chest + H * (port.GRIP[0] * left + port.GRIP[1] * Y + port.GRIP[2] * f)
        top = f - .2 * left
    elif w.wide:
        d = unit(.86 * left - .24 * Y + .32 * f)
        grip = chest + H * (-.094 * left - .165 * Y + .126 * f)
        top = Y + .3 * f
    else:
        d = unit(.62 * left - .42 * Y + .62 * f)
        grip = chest + H * (-.105 * left - .240 * Y + .115 * f)
        top = Y + .3 * f
    grip = grip + H * (w.push[0] * f - w.push[1] * left + w.push[2] * Y)
    grip = port.within_reach(s, grip, w.reach)
    d = unit(d)
    R = frame2(d, unit(top - (top @ d) * d)) @ frame2(w.line, w.top).T

    def low(angle, side):
        theta = np.radians(angle)
        return unit(-Y * np.cos(theta) + side * np.sin(theta) - .25 * f)

    def fore(share):
        return grip + R @ (w.seats[share][0] - w.grip)

    if how not in w.ways:
        w.ways[how] = elbow_angles(b, w, G, grip, d, left, low, fore)
    right, support, w.share = w.ways[how]
    fist(b, w, G, "Right", grip, d, low(right, -left))
    bend = w.bend
    fist(b, w, G, "Left", fore(w.share), d, low(support, left))
    w.worst = np.maximum(w.worst, (bend, w.bend))
    # Set this last. The weapon hangs on the right hand and went with that arm.
    place(b, w, G, grip, d, top)
    if how in ("fire", "aim"):
        rifle_aim.cheek(b, G, grip, d, top)


def looked_at(b):
    """What the search looks at: points of the gun (corners and faces), the triangles of the body, points of each hand, and the body without hands and forearms."""
    steel = b.lead == b.i["Weapon"]; tri = b.mesh.triangles; faces = tri[steel[tri].all(1)]; flesh = np.zeros(len(b.lead), bool); flesh[b.flesh] = True; sides = ("Right", "Left")

    def points(X): Q = np.vstack([X[steel], X[faces].mean(1)]); return Q[:: max(1, len(Q) // 700)]
    trunk = flesh & ~np.isin(b.lead, [b.i[q + x] for q in sides for x in ("ForeArm", "Hand")])
    return points, tri[flesh[tri].all(1)], {q: np.where(b.lead == b.i[q + "Hand"])[0][::3] for q in sides}, tri[trunk[tri].all(1)]


def clear(b, w, F, ready, how):
    """Fit the port or low carry once, including every held walking and running frame."""
    if how in ("fire", "aim"):
        return rifle_aim.fit(b, w, F, ready, take, how)
    points, T, hands, trunk = looked_at(b)
    look = [F[0], F[len(F) // 3], F[2 * len(F) // 3]]
    if how == "port":
        # A knee can cross the stock for just one frame. Reject the highest risks first.
        knees = [b.i[side + "Leg"] for side in ("Left", "Right")]
        risk = lambda pose: max(pose[i][1, 3] - pose[b.i["Hips"]][1, 3] for i in knees)
        look = [F[0], *sorted(F[1:], key=risk, reverse=True)]
        tries = port.candidates(b, w, F, C.facing, frame2)
    else:
        tries = [(12 * (p + 1.3 * q + 1.3 * u), (p, q, u), port.FORWARD)
                 for p in np.arange(0., .076, .015) for q in (0., .012, .024) for u in (0., .02, .04)]
    w.turns = 7
    best = None
    for priority, z, rake in sorted(tries):
        if best and priority >= best[0]:
            break
        w.push = np.array(z)
        w.rake = rake
        w.off, w.worst, worst = 0., np.zeros(2), 0.
        for initial in look:
            pose = [m.copy() for m in initial]
            ready(pose)
            take(b, w, pose, how)
            X = b.skin(pose)
            P = points(X)
            total = len(P)
            for side, mid in (("Right", b.middle), ("Left", b.middle_left)):
                h = b.i[side + "Hand"]
                c = (pose[h] @ b.ib[h] @ np.append(mid, 1))[:3]
                P = P[np.linalg.norm(P - c, axis=1) > .055 * b.H]
            hit = 100 * inside(P, X, T).sum() / total
            contact = sum(.4 * max(0., 100 * float(inside(X[h], X, trunk).mean()) - 3.) for h in hands.values())
            worst = max(worst, hit + contact)
            if best and max(0., worst - .3) + priority >= best[0]:
                look = [initial] + [x for x in look if x is not initial]
                break
        cost = max(0., worst - .3) + priority + .15 * max(0., w.worst.max() - 55) + 300 * max(0., w.off - .004)
        if best is None or cost < best[0]:
            best = (cost, z, worst, rake)
    w.push = np.array(best[1])
    w.rake = best[3]
    w.ways = {}
    w.off, w.worst, w.turns = 0., np.zeros(2), 16
    return best


def posture(b, w, how, G, t):
    if how in ("fire", "aim"):
        lean = 7. * (1. - kick(t)) if how == "fire" else (8.5 if w.wide else 14.)
        stand_to_gun(b, G, lean, 58. if w.wide else 48.)
        if w.wide:
            # Reach past the receiver by bringing the supporting shoulder forward.
            joint = b.i["LeftShoulder"]
            b.turn(G, joint, G[joint][:3, 3].copy(), Ro.from_euler("y", -25, degrees=True).as_matrix())
        rifle_aim.seat_head(b, G, arc)
    if how == "low":
        stand_to_gun(b, G, 3., 32. if w.wide else 24.)


def ground(b, frames, stride=False):
    """Keep the contact plane fixed throughout either support phase."""
    lows = np.array([b.skin(pose)[b.flesh, 1].min() for pose in frames])
    if stride:
        lows = np.minimum(lows, np.percentile(lows, 25))
    for pose, low in zip(frames, lows):
        for i in range(len(pose)):
            pose[i] = pose[i].copy()
            pose[i][1, 3] -= low


def make(b, lib, role, spec, folder):
    w = Gun(b, folder)
    F, note = C.make(b, lib, role, spec)
    how, go = spec["gun"], None
    if role == "retreat":
        field_motion.low_run(b, F)
    if role == "death":
        # Release at the recoil of the shoulders, before the rear knee crosses the stock.
        go = round(.10 * C.FPS)
        note["let_go_frame"] = go
    if role == "defend":
        C.plant_feet(b, F)

    def ready(G, t=0.0):
        posture(b, w, how, G, t)

    held = F if go is None else F[:go]
    found = clear(b, w, held, ready, how)
    note["gun_shift_pct"] = [round(100 * float(x), 1) for x in found[1]]
    note["gun_in_body_pct"] = round(found[2], 1)
    if how == "port":
        note["barrel_forward_deg"] = round(float(np.degrees(np.arctan2(w.rake, np.hypot(port.ACROSS, port.LIFT)))), 1)
    for k, G in enumerate(held):
        t = k / (len(F) - 1)
        ready(G, t)
        take(b, w, G, how, t, 2 * np.pi * t)
    if role == "defend":
        note["crouch_lift_pct"] = field_motion.crouch_height(b, F)
    if go is not None:
        field_motion.release(b, F, go, C.slerp)
        field_motion.settle_side(b, F)
    ground(b, F, spec.get("feet") is True)
    if go is not None:
        note["legs_laid_deg"] = C.lay_legs(b, F)
        ground(b, F)
        rifle_drop.drop(b, w, F, go, C.FPS)
    note["fist_off_pct"] = round(100 * w.off, 2)
    note["fore_share"] = round(w.share, 2)
    note["wrist_deg"] = [round(float(x)) for x in w.worst]
    note["ways"] = str(w.ways)
    return F, note
