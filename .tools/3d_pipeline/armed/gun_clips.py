"""The gun class: six clips for a body with a rifle in both hands. Called by class_clips.py.

Legs and torso come from the free library. The gun is placed first: at the shoulder when he fires, across the chest when he carries it. Then both
fists close on their own places of it, the right one at the wrist of the stock, the left one under the fore-end, and the arms follow."""
import json,sys
from pathlib import Path
import numpy as np
C = sys.modules.get("class_clips") or sys.modules["__main__"]
Ro, Y, Z, arc, frame2, rot, set_prop, slerp, smooth, unit = (getattr(C, x) for x in "Ro Y Z arc frame2 rot set_prop slerp smooth unit".split())
X = np.array([1.0, 0, 0])
ROLES = {
    "idle": dict(body="rifle-idle", right="rifle-idle", left="rifle-idle", seconds=5.2, breathe=0.012, look=24.0, sway=True, gun="low"),
    "move": dict(body="walk", right="walk", left="walk", feet=True, chin=6.0, gun="port"),
    "attack": dict(body="rifle-fire", right="rifle-fire", left="rifle-fire", play=(0.0, 0.0), seconds=2.0, gun="fire"),
    "defend": dict(body="crouch-idle", right="crouch-idle", left="crouch-idle", seconds=3.0, breathe=0.012, gun="aim"),
    "retreat": dict(body="rifle-run", right="rifle-run", left="rifle-run", seconds=0.80, feet=True, hunch=14.0, gun="port"),
    "death": dict(body="death-a", right="death-a", left="death-a", seconds=2.9, gun="port"),
}
SHOTS = (0.10, 0.43, 0.76)  # when he fires, as shares of the clip
SLANT = 16.0  # degrees
KICK = 0.026  # how far the gun comes back into the shoulder, in heights


def kick(t):
    """How far a shot throws him back at this share of the clip, 0 to 1."""
    return sum(float(np.exp(-(t - q) * 14.0) * (1 - np.exp(-(t - q) * 160.0))) if t >= q else 0.0 for q in SHOTS)


class Gun:
    def __init__(self, b, folder):
        j = json.loads((Path(folder) / "weapon.json").read_text(encoding="utf-8")); f = np.diag(b.F)[:3]; v = lambda k: np.array(j[k]) * f; self.line, self.top, self.grip, self.fore, self.butt = v("line"), v("top"), v("grip"), v("fore"), v("butt"); self.off = 0.0; self.ways = {}; self.push = np.zeros(3); self.tilt = 1.0; self.turns = 16; self.worst = np.zeros(2)
        self.near = float((self.grip - self.butt) @ self.line); self.far = float((self.fore - self.grip) @ self.line)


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


def take(b, w, G, how, t=0.0, x=0.0):
    H = b.H; f = C.facing(b, G) if how not in ("fire", "aim") else Z; left = np.cross(Y, f); s = G[b.i["RightArm"]][:3, 3]; s2 = G[b.i["LeftArm"]][:3, 3]; chest = (s + s2) / 2
    if how in ("fire", "aim"):
        k = kick(t) if how == "fire" else 0.0; d = unit(f + Y * (0.0 + 0.11 * k) + 0.02 * left * np.sin(x)); butt = s + H * (f * (0.045 - KICK * k) + left * 0.030 + Y * 0.012); grip = butt + d * w.near; top = Y
    elif how == "port": d = unit(0.50 * left + 0.80 * Y + 0.34 * f); grip = chest + H * (-0.055 * left - 0.225 * Y + 0.155 * f); top = f - 0.2 * left
    else: d = unit(0.62 * left - 0.42 * Y + 0.62 * f); grip = chest + H * (-0.105 * left - 0.240 * Y + 0.115 * f); top = Y + 0.3 * f
    grip = grip + H * (w.push[0] * f - w.push[1] * left + w.push[2] * Y)  # as far from the body as clear() found
    ra = [b.pos("Right" + q) for q in ("Arm", "ForeArm", "Hand")]; far = 0.95 * (np.linalg.norm(ra[1] - ra[0]) + np.linalg.norm(ra[2] - ra[1])); away = grip - s; grip = s + away * min(1.0, far / max(np.linalg.norm(away), 1e-9))  # never further than his arm reaches
    d = unit(d); R = frame2(d, unit(top - (top @ d) * d)) @ frame2(w.line, w.top).T; arm = [b.pos("Left" + q) for q in ("Arm", "ForeArm", "Hand")]; reach = 0.93 * (np.linalg.norm(arm[1] - arm[0]) + np.linalg.norm(arm[2] - arm[1])); low = lambda a, side: unit(-Y * np.cos(np.radians(a)) + side * np.sin(np.radians(a)) - 0.25 * f)
    fore = lambda x: grip + R @ (w.fore - w.grip) * x
    if how not in w.ways:  # once for a clip: the elbows and the place on the fore-end that leave both wrists straightest
        def bend(side, at, a, out): Q = [g.copy() for g in G]; off = w.off; w.off = 0.0; fist(b, w, Q, side, at, d, low(a, out)); e = w.off; w.off = off; return w.bend + 0.5 * max(0.0, np.degrees(abs(w.roll)) - 60) + 4000 * max(0.0, e - 0.002)
        w.ways[how] = (min(range(0, 91, 15), key=lambda a: bend("Right", grip, a, -left)), *min(((a, x) for a in range(-30, 76, 15) for x in (0.62, 0.7, 0.8, 0.9, 1.0) if np.linalg.norm(fore(x) - s2) < reach or x == 0.62), key=lambda q: bend("Left", fore(q[1]), q[0], left)))
    r_, l_, x_ = w.ways[how]; w.share = x_; fist(b, w, G, "Right", grip, d, low(r_, -left)); br = w.bend; fist(b, w, G, "Left", fore(x_), d, low(l_, left)); w.worst = np.maximum(w.worst, (br, w.bend))
    place(b, w, G, grip, d, top)  # last, because the weapon hangs on the right hand and went with the arm


def inside(P, X, T):
    """Which points lie in the body: three rays each, a face counts when a ray goes through it. Only faces near the gun are looked at."""
    vote = np.zeros(len(P), int)
    if not len(P): return vote > 0
    for d in ((0.13, 0.98, 0.09), (0.97, 0.11, 0.19), (-0.17, 0.08, 0.98)):
        z = unit(np.array(d)); x = unit(np.cross(z, [0.3, 0.5, 0.8])); y = np.cross(z, x); q = P @ np.stack([x, y, z], 1); V = X @ np.stack([x, y, z], 1); t = V[T]
        t = t[((t[:, :, :2].max(1) >= q[:, :2].min(0)) & (t[:, :, :2].min(1) <= q[:, :2].max(0))).all(1) & (t[:, :, 2].max(1) >= q[:, 2].min())]
        a, e1, e2 = t[:, 0], t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]; det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]; ok = np.abs(det) > 1e-12; a, e1, e2, det = a[ok], e1[ok], e2[ok], det[ok]
        r0, r1 = q[:, None, 0] - a[None, :, 0], q[:, None, 1] - a[None, :, 1]; u = (r0 * e2[:, 1] - r1 * e2[:, 0]) / det; v = (e1[:, 0] * r1 - e1[:, 1] * r0) / det; hit = (u >= 0) & (v >= 0) & (u + v <= 1) & (a[:, 2] + u * e1[:, 2] + v * e2[:, 2] > q[:, None, 2]); vote += np.abs((hit * np.sign(det)).sum(1)) > 0.5
    return vote >= 2


def looked_at(b):
    """What the search looks at: points of the gun (corners and faces), the triangles of the body, points of each hand, and the body without hands and forearms."""
    steel = b.lead == b.i["Weapon"]; tri = b.mesh.triangles; faces = tri[steel[tri].all(1)]; flesh = np.zeros(len(b.lead), bool); flesh[b.flesh] = True; sides = ("Right", "Left")

    def points(X): Q = np.vstack([X[steel], X[faces].mean(1)]); return Q[:: max(1, len(Q) // 700)]
    trunk = flesh & ~np.isin(b.lead, [b.i[q + x] for q in sides for x in ("ForeArm", "Hand")])
    return points, tri[flesh[tri].all(1)], {q: np.where(b.lead == b.i[q + "Hand"])[0][::3] for q in sides}, tri[trunk[tri].all(1)]


def clear(b, w, F, ready, how):
    """Once for a clip: the smallest shift of the gun, away from him, to his right or up, that keeps it and both hands out of coat, legs, shoulder and cheek."""
    points, T, hands, trunk = looked_at(b); best = None
    look = [F[k] for k in np.unique(np.linspace(0, len(F) - 1, 11).astype(int)[:-1])] if how == "port" else [F[0], F[len(F) // 3], F[2 * len(F) // 3]]
    tries = sorted(((p, q, u) for p in np.arange(0, 0.076, 0.015) for q in ((0.0, 0.012, 0.024, 0.036) if how in ("fire", "aim") else (0.0, 0.012, 0.024)) for u in ((0.0, -0.02, 0.02) if how in ("fire", "aim") else (0.0, 0.02, 0.04))), key=lambda z: z[0] + 1.3 * z[1] + 1.3 * abs(z[2])); tries = [(*z, a) for z in tries for a in ((1.0, 0.5, 0.0) if how in ("fire", "aim") else (1.0,))]
    w.turns = 7; pay = lambda z: 0.3 * (1 - z[3]) + 12 * (z[0] + 1.3 * z[1] + 1.3 * abs(z[2]))
    for z in tries:
        if best is not None and pay(z) >= best[0]: continue
        w.push = np.array(z[:3]); w.tilt = z[3]; worst = 0.0; gap = 0.0; o = w.off, w.worst.copy(); w.off = 0.0; w.worst = np.zeros(2)
        for G0 in look:
            G = [g.copy() for g in G0]; ready(G); take(b, w, G, how); X = b.skin(G); P = points(X); all_ = len(P)  # corners and faces, as the check looks at them
            for side, m in (("Right", b.middle), ("Left", b.middle_left)): h = b.i[side + "Hand"]; c = (G[h] @ b.ib[h] @ np.append(m, 1))[:3]; P = P[np.linalg.norm(P - c, axis=1) > 0.055 * b.H]
            if how in ("fire", "aim"): h = b.i["Weapon"]; c = (G[h] @ b.ib[h] @ np.append(w.butt, 1))[:3]; gap = 100 * float(np.linalg.norm(X[b.flesh] - c, axis=1).min()) / b.H  # the butt stays at his shoulder
            worst = max(worst, 100 * inside(P, X, T).sum() / all_ + sum(0.4 * max(0.0, 100 * float(inside(X[h], X, trunk).mean()) - 3.0) for h in hands.values()))  # a hand may touch the coat, not dip into it
            if best is not None and max(0.0, worst - 0.3) + pay(z) + 2 * max(0.0, gap - 1.8) >= best[0]: look = [G0] + [x for x in look if x is not G0]; break  # this frame shows it: look at it first next time
        cost = max(0.0, worst - 0.3) + 0.3 * (1 - z[3]) + 2 * max(0.0, gap - 1.8) + 12 * (z[0] + 1.3 * z[1] + 1.3 * abs(z[2])) + 0.15 * max(0.0, w.worst.max() - 55) + 300 * max(0.0, w.off - 0.004); w.off, w.worst = o
        if best is None or cost < best[0]: best = (cost, z, worst)
        if best[0] < 12 * (z[0] + 1.3 * z[1] + 1.3 * abs(z[2])): break
    w.push = np.array(best[1][:3]); w.tilt = best[1][3]; w.ways = {}; w.turns = 16; return best


def make(b, lib, role, spec, folder):
    w = Gun(b, folder); F, note = C.make(b, lib, role, spec); n = len(F); how = spec["gun"]; go = None
    if role == "death": y = np.array([G[b.i["Hips"]][1, 3] for G in F]); go = int(np.argmax(y < y[0] - 0.16 * (y[0] - y.min()))); note["let_go_frame"] = go
    if role == "defend": C.plant_feet(b, F)
    def ready(G, t=0.0):
        if how in ("fire", "aim"): stand_to_gun(b, G, 7.0 - 7.0 * kick(t) if how == "fire" else 14.0, 48.0); q = b.i["Head"]; b.turn(G, q, G[q][:3, 3].copy(), Ro.from_euler("xz", [10.0 * w.tilt, 14.0 * w.tilt], degrees=True).as_matrix())  # his cheek comes to the stock
        if how == "low": stand_to_gun(b, G, 3.0, 24.0)
    found = clear(b, w, F if go is None else F[:go], ready, how); note["gun_shift_pct"], note["gun_in_body_pct"] = [round(100 * float(x), 1) for x in found[1]], round(found[2], 1)
    for k, G in enumerate(F):
        if go is not None and k >= go: continue
        t = k / (n - 1)
        ready(G, t); take(b, w, G, how, t, 2 * np.pi * t)
    stand = float(np.percentile([b.skin(G)[b.flesh, 1].min() for G in F], 25)) if spec.get("feet") is True else None
    for G in F:
        low = b.skin(G)[b.flesh, 1].min(); low = low if stand is None else min(low, stand)
        for q in range(len(G)): G[q] = G[q].copy(); G[q][1, 3] -= low
    if go is not None:
        note["legs_laid_deg"] = C.lay_legs(b, F)
        for G in F:
            low = b.skin(G)[b.flesh, 1].min()
            for q in range(len(G)): G[q] = G[q].copy(); G[q][1, 3] -= low
        C.drop(b, F, go)
    note["fist_off_pct"], note["fore_share"], note["wrist_deg"], note["ways"] = round(100 * w.off, 2), round(getattr(w, "share", 1.0), 2), [round(float(x)) for x in w.worst], str(w.ways); return F, note
