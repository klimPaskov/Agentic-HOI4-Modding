"""The clips of an armed soldier: legs and trunk from the free library, moved onto his own body, and written as .anim. No Blender.

    python class_clips.py <body .mesh> --clips <folder of GLB clips> --out <folder> --stem <name>

Arms and gun are set by gun_clips.py, which knows the six roles. What belongs to every armed body is here: the library clips, the body, feet that
stand still on the ground, a dead man who lies flat, and the weapon that leaves his hands."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation as Ro

K = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(K), str(K / "tripo")]
import death_pick
import lib.tripo_arm_seat as TA
from lib import clip_transfer as CT, pdx_deform as D
from lib.tripo_arm_seat import get

TA._DTYPES[5122] = np.int16
Y, Z = np.array([0, 1.0, 0]), np.array([0, 0, 1.0])
SIDES = (("Left", "_l"), ("Right", "_r"))
CENTRE = {"Hips": "pelvis", "Spine": "spine_01", "Spine1": "spine_02", "Spine2": "spine_03", "Neck": "neck_01", "Head": "head"}
LIMB = {"Shoulder": "clavicle", "Arm": "upperarm", "ForeArm": "lowerarm", "Hand": "hand", "UpLeg": "thigh", "Leg": "calf", "Foot": "foot", "ToeBase": "ball"}
MAP = {**CENTRE, **{a + k: v + s for a, s in SIDES for k, v in LIMB.items()}}
CHAIN = {a + x: a + y for a, _ in SIDES for x, y in (("Arm", "ForeArm"), ("ForeArm", "Hand"), ("UpLeg", "Leg"), ("Leg", "Foot"), ("Foot", "ToeBase"))}
RENAMED = {"Spine01": "Spine1", "Spine02": "Spine2", "neck": "Neck"}
ARM = ("Shoulder", "Arm", "ForeArm", "Hand")
FPS = 30.0
TURN_CAP = 33.0  # degrees a frame: the fastest joint of the game's own infantry turns 37. Faster moments are stretched, the rest keeps its time
DROP_SECONDS = 0.42


def unit(v): return v / max(float(np.linalg.norm(v)), 1e-12)
def rot(m): r = m[:3, :3]; return r / np.cbrt(np.linalg.det(r))
def arc(a, b):
    a, b = unit(a), unit(b); v = np.cross(a, b); s, c = np.linalg.norm(v), a @ b
    if s < 1e-9: return np.eye(3)
    return Ro.from_rotvec(v / s * np.arctan2(s, c)).as_matrix()
def frame2(a, b): a = unit(a); b = unit(b - (b @ a) * a); return np.stack([a, b, np.cross(a, b)], 1)
def smooth(x): x = np.clip(x, 0, 1); return x * x * (3 - 2 * x)
def slerp(A, B, w): return Ro.from_rotvec(Ro.from_matrix(B @ A.T).as_rotvec() * w).as_matrix() @ A


class Clip:
    """A library clip: joint worlds sampled at any share of its length."""

    def __init__(self, path):
        r = self.r = CT.Rig(path); sk = r.doc["skins"][0]
        ib = get(r.doc, r.blob, sk["inverseBindMatrices"]).astype(float).reshape(-1, 4, 4).transpose(0, 2, 1)
        self.R0 = {**r.rest_world, **{j: np.linalg.inv(m) for j, m in zip(sk["joints"], ib)}}
        self.ch = next(iter(r.clips().values()))
        for q in self.ch.values():
            for p, (t, v) in list(q.items()):
                if p == "rotation" and np.abs(v).max() > 2: q[p] = (t, v / 32767.0)
        self.T = max(t[-1] for q in self.ch.values() for t, _ in q.values()); self.cache = {}
    def ix(self, n): return self.r.joints[MAP[n]]
    def rest(self, n): return self.R0[self.ix(n)]
    def at(self, share):
        x = round(float(share) * self.T, 5)
        if x not in self.cache: self.cache[x] = self.r.world_at({n: {p: CT.sample(t, v, x, p) for p, (t, v) in q.items()} for n, q in self.ch.items()})
        return self.cache[x]


class Body:
    """The exported body in a right-handed space that faces +Z."""

    def __init__(self, path):
        m = self.mesh = D.load_mesh(path); self.names = [RENAMED.get(b.split(":")[-1], b.split(":")[-1]) for b in m.bones]
        # a left-handed body is mirrored for the work, so one set of right-handed clips serves both hands
        w_ = self.names.index("Weapon"); self.left = self.names[m.parents[w_]] == "LeftHand"; self.F = np.diag([-1.0 if self.left else 1.0, 1, -1, 1])
        if self.left: self.names = [n.replace("Left", "#").replace("Right", "Left").replace("#", "Right") for n in self.names]
        self.rest = [self.F @ b @ self.F for b in np.linalg.inv(m.inverse_bind)]; self.ib = [np.linalg.inv(b) for b in self.rest]
        self.P = m.positions * np.diag(self.F)[:3]; self.H = float(np.ptp(self.P[:, 1])); self.par = m.parents
        self.i = {n: k for k, n in enumerate(self.names)}; self.lead = m.joints[np.arange(len(self.P)), m.weights.argmax(1)]
        if "Shield" in self.i and not (self.lead == self.i["Shield"]).any(): self.names[self.i.pop("Shield")] = "no shield"  # the bone is there, nothing hangs on it: it stays with its hand
        self.kids = {k: [c for c in range(len(self.par)) if self.par[c] == k] for k in range(len(self.par))}
        depth = lambda k: 0 if self.par[k] < 0 else 1 + depth(self.par[k]); self.order = sorted(range(len(self.par)), key=depth)
        self.set_fists(); self.set_weapon(path)

    def set_fists(self):
        self.tight = False; self.way, self.bend, self.left_gap = 1, 0.0, 0.0; self.inward = 0.0; fa_ = unit(self.pos("LeftHand") - self.pos("LeftForeArm")); self.fist_left = unit(Z - (Z @ fa_) * fa_); self.left_way = 0; hl_ = self.P[self.lead == self.i["LeftHand"]]; self.palm_left = (np.median(hl_, 0) if len(hl_) else self.pos("LeftHand")) - self.pos("LeftHand"); self.props = [self.i[b] for b in ("Weapon", "Shield", "String", "StringTop", "StringEnd", "Arrow") if b in self.i]; self.flesh = ~np.isin(self.lead, self.props); self.flesh_bones = [k for k in range(len(self.par)) if k not in self.props]

    def set_weapon(self, path):
        """The weapon's axis, its edge and the middle of both fists, as the weapon file tells them."""
        w = self.P[self.lead == self.i["Weapon"]]
        if not len(w): return
        c = w.mean(0); ax = np.linalg.svd(w - c, full_matrices=False)[2][0]; ax = ax if ax[1] > 0 else -ax  # butt to head, as the model holds it
        s = (w - c) @ ax; self.shaft = (c + ax * s.min(), ax, float(np.ptp(s))); top = w[s > s.min() + 0.62 * np.ptp(s)]; low = w[s < s.min() + 0.5 * np.ptp(s)]; q = (top.mean(0) - low.mean(0)); q = q - (q @ ax) * ax; self.edge = unit(q) if np.linalg.norm(q) > 0.012 * self.H else None  # an axe's blade stands out to one side
        told = Path(path).parent / "weapon.json"; g_ = Path(path).parent / "grips.json"; self.tight = g_.is_file()
        if self.tight: j_ = json.loads(g_.read_text(encoding="utf-8")); s_ = "Left" if self.left else "Right"; o_ = "Right" if self.left else "Left"; f_ = np.diag(self.F)[:3]; self.middle = np.array(j_[s_]["middle"]) * f_; self.middle_left, self.line_left = np.array(j_[o_]["middle"]) * f_, np.array(j_[o_]["line"]) * f_
        if told.is_file(): q = np.array(json.loads(told.read_text(encoding="utf-8"))["edge"]) * np.diag(self.F)[:3]; self.edge = unit(q - (q @ ax) * ax)  # the weapon file knows its edge, also of a blade with two sides
        self.shaft = (self.shaft[0] + (low.mean(0) - c) - ((low.mean(0) - c) @ ax) * ax, ax, self.shaft[2]); self.own_grip = float(np.clip((self.pos("RightHand") - self.shaft[0]) @ ax / self.shaft[2], 0.02, 0.98))
        if self.tight: self.shaft = (self.shaft[0] + (self.middle - self.shaft[0]) - ((self.middle - self.shaft[0]) @ ax) * ax, ax, self.shaft[2]); self.palm_left, self.fist_left = self.middle_left - self.pos("LeftHand"), self.line_left; self.own_grip = float(np.clip((self.middle - self.shaft[0]) @ ax / self.shaft[2], 0.02, 0.98))
    def pos(self, n): return self.rest[self.i[n]][:3, 3]
    def turn(self, G, k, piv, R):
        M = np.eye(4); M[:3, :3] = R; M[:3, 3] = piv - R @ piv; st = [k]
        while st: x = st.pop(); G[x] = M @ G[x]; st += self.kids[x]
    def reach(self, G, a, b, c, goal, pole):
        """Two-bone reach of joint c to `goal`, its middle joint toward `pole`. The end keeps its turn."""
        a, b, c = (self.i[x] for x in (a, b, c)); pa, pb, pc = (G[x][:3, 3].copy() for x in (a, b, c)); l1, l2 = np.linalg.norm(pb - pa), np.linalg.norm(pc - pb); keep = G[c][:3, :3].copy()
        ax = goal - pa; d = min(np.linalg.norm(ax), (l1 + l2) * 0.985); d = max(d, abs(l1 - l2) * 1.05); ax = unit(ax); pole = unit(pole - (pole @ ax) * ax); x = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
        nb = pa + ax * x + pole * np.sqrt(max(l1 * l1 - x * x, 0)); nc = pa + ax * d
        self.turn(G, a, pa, arc(pb - pa, nb - pa)); self.turn(G, b, nb, arc(G[c][:3, 3] - nb, nc - nb)); self.turn(G, c, G[c][:3, 3].copy(), keep @ np.linalg.inv(G[c][:3, :3]))
    def skin(self, G, which=None):
        M = np.stack(G) @ np.stack(self.ib); out = np.zeros_like(self.P)
        for k in range(self.mesh.joints.shape[1]):
            j, w = np.clip(self.mesh.joints[:, k], 0, None), self.mesh.weights[:, k]; on = w > 0; out[on] += w[on, None] * (np.einsum("vij,vj->vi", M[j[on], :3, :3], self.P[on]) + M[j[on], :3, 3])
        return out


def pose(b, src, shares, hips_from):
    """The body's joint worlds for one frame: legs and torso from src['body'], each arm from its own clip."""
    G = [None] * len(b.par); ahead = lambda l, r: unit(np.cross((l - r) * [1, 0, 1], Y)); fr = lambda z: np.stack([np.cross(Y, z), Y, z], 1); tz = ahead(b.pos("LeftUpLeg"), b.pos("RightUpLeg"))
    for k in b.order:
        n, p = b.names[k], b.par[k]
        if p < 0 and n not in MAP: G[k] = b.rest[k].copy(); continue
        G[k] = (G[p] @ b.ib[p] @ b.rest[k]) if p >= 0 else b.rest[k].copy()
        if n not in MAP: continue
        part = "right" if n.startswith("Right") and n[5:] in ARM else "left" if n.startswith("Left") and n[4:] in ARM else "body"; c = src[part]; B = fr(tz) @ fr(ahead(c.rest("LeftUpLeg")[:3, 3], c.rest("RightUpLeg")[:3, 3])).T
        W = c.at(shares[part]); al = np.eye(3)
        if n in CHAIN: al = arc(b.pos(CHAIN[n]) - b.pos(n), B @ (c.rest(CHAIN[n])[:3, 3] - c.rest(n)[:3, 3]))
        if n.endswith("Hand"): al = arc(b.pos(n) - b.pos(n.replace("Hand", "ForeArm")), B @ (c.rest(n)[:3, 3] - c.rest(n.replace("Hand", "ForeArm"))[:3, 3]))
        R = B @ rot(W[c.ix(n)]) @ rot(c.rest(n)).T @ B.T @ al @ rot(b.rest[k]); t = G[k][:3, 3].copy()
        if n == "Hips": s = b.pos("Hips")[1] / c.rest("Hips")[1, 3]; t = b.pos("Hips") + s * (B @ (W[c.ix(n)][:3, 3] - hips_from(c)))
        G[k] = np.eye(4); G[k][:3, :3] = R; G[k][:3, 3] = t
    return G


def facing(b, G): return unit((rot(G[b.i["Hips"]]) @ rot(b.rest[b.i["Hips"]]).T @ Z) * [1, 0, 1])


def set_prop(b, G, name, R, at_rest, at):
    """Put a prop's bone so that its rest point `at_rest` lies at `at`, turned by R from rest."""
    k = b.i[name]; M = np.eye(4); M[:3, :3] = R; M[:3, 3] = at - R @ at_rest; G[k] = M @ b.rest[k]


def turn_all(b, j, rv, G, w): b.turn(G, j, G[j][:3, 3].copy(), Ro.from_rotvec(rv * w).as_matrix())


def lay(b, F, share, base, j, c, pts, lo, hi):
    """Joint j turns until the points that hang on it touch the ground of the chest."""
    axis = lambda G: np.cross(Y, unit((G[c][:3, 3] - G[j][:3, 3]) * [1, 0, 1]))
    def low(x): G = [g.copy() for g in F[-1]]; turn_all(b, j, axis(G), G, x); return b.skin(G)[pts, 1].min() - base - 0.002 * b.H
    lo, hi = np.radians(lo), np.radians(hi)
    if low(hi) > 0: x_ = hi
    elif low(lo) < 0: x_ = lo
    else:
        for _ in range(12): m_ = (lo + hi) / 2; lo, hi = (m_, hi) if low(m_) > 0 else (lo, m_)
        x_ = lo
    for q, G in enumerate(F):
        if share[q] > 0: turn_all(b, j, axis(G), G, x_ * share[q])
    return abs(float(np.degrees(x_)))


def lay_limbs(b, F, share, base, sd):
    """Knee, foot, elbow and hand of one side come down to the ground."""
    out = 0.0
    for up, dn, own in (("UpLeg", "Leg", ("Leg",)), ("Leg", "Foot", ("Foot", "ToeBase")), ("Arm", "ForeArm", ("ForeArm",)), ("ForeArm", "Hand", ("Hand",))):
        j, c = b.i[sd + up], b.i[sd + dn]; pts = np.isin(b.lead, [b.i[sd + x] for x in own if sd + x in b.i]) & b.flesh
        if pts.any(): out = max(out, lay(b, F, share, base, j, c, pts, -40, 60))
    return out


def lay_legs(b, F):
    """A dead man lies on his chest: the feet stretch out, then knees, feet, elbows and hands come down to where the chest lies, not the chest up
    to where the toes stand."""
    chest = np.array([G[b.i["Neck"]][1, 3] for G in F]); share = smooth((((chest[0] - chest) / max(chest[0] - chest[-1], 1e-9)) - 0.72) / 0.26); out = 0.0; H = b.H
    limb = [b.i[s + x] for s in ("Left", "Right") for x in ("Leg", "Foot", "ToeBase", "Arm", "ForeArm", "Hand") if s + x in b.i]; trunk = b.flesh & ~np.isin(b.lead, limb); P = b.skin(F[-1]); base = float(np.partition(P[trunk, 1], 12)[12])
    if P[b.flesh, 1].max() - base > 0.45 * H: return -1  # he does not lie
    # hips and coat may lie lower than the chest: then the back bends until the chest lies too, and the head comes down after it
    chest_ = np.isin(b.lead, [b.i[x] for x in ("Spine1", "Spine2", "Spine01", "Spine02", "LeftShoulder", "RightShoulder") if x in b.i]) & b.flesh; head_ = b.lead == b.i["Head"]
    if chest_.any(): out = max(out, lay(b, F, share, base, b.i["Spine"], b.i["Neck"], chest_, 0, 28))
    if head_.any(): out = max(out, lay(b, F, share, base, b.i["Neck"], b.i["Head"], head_, -35, 35))
    for sd in ("Left", "Right"):  # the feet go on from the shins
        f, t, k = b.i[sd + "Foot"], b.i[sd + "ToeBase"], b.i[sd + "Leg"]
        for q, G in enumerate(F):
            if share[q] > 0: a = unit(G[t][:3, 3] - G[f][:3, 3]); d = unit(unit(G[f][:3, 3] - G[k][:3, 3]) * [1, 0.35, 1]); v = Ro.from_matrix(arc(a, d)).as_rotvec(); n = np.linalg.norm(v); turn_all(b, f, v * min(1.0, 1.15 / max(n, 1e-9)), G, share[q])
        out = max(out, lay_limbs(b, F, share, base, sd))
    return round(out)


def plant_feet(b, F):
    """On guard the front foot stands flat and the toes of the other one touch the ground."""
    for G in F:
        z = {s: G[b.i[s + "Foot"]][:3, 3] @ facing(b, G) for s in ("Left", "Right")}; P = b.skin(G); base = P[b.flesh, 1].min()
        for s in ("Left", "Right"):
            k = b.i[s + "Foot"]; own = np.isin(b.lead, [k, b.i[s + "ToeBase"]]) & b.flesh
            if s == max(z, key=z.get): R = rot(G[k]) @ rot(b.rest[k]).T; a = unit((R @ Z) * [1, 0, 1]); G[k] = G[k].copy(); G[k][:3, :3].copy(); b.turn(G, k, G[k][:3, 3].copy(), np.stack([np.cross(Y, a), Y, a], 1) @ rot(b.rest[k]) @ rot(G[k]).T)
            up = b.skin(G)[own, 1].min() - base
            if up > 0.001 * b.H: b.reach(G, s + "UpLeg", s + "Leg", s + "Foot", G[k][:3, 3] - Y * up, G[b.i[s + "Leg"]][:3, 3] - (G[b.i[s + "UpLeg"]][:3, 3] + G[k][:3, 3]) / 2)


def sole(b, F, s):
    """A foot in every frame: the way of the point that touches the ground (it rolls from heel to toe without sliding), and its height."""
    foot, toe = b.i[s + "Foot"], b.i[s + "ToeBase"]; on = np.where(np.isin(b.lead, [foot, toe]))[0]; low = b.P[on, 1] < np.percentile(b.P[on, 1], 45); on = on[low]; own = b.lead[on]; pts = []
    for G in F:
        p = np.vstack([(np.c_[b.P[on[own == k]], np.ones((own == k).sum())] @ (G[k] @ b.ib[k]).T)[:, :3] for k in (foot, toe)]); pts.append(p)
    way, out = np.zeros(3), []
    for k, p in enumerate(pts):
        if k: v = int((pts[k - 1][:, 1] + p[:, 1]).argmin()); way = way + p[v] - pts[k - 1][v]
        out.append([way[0], p[:, 1].min(), way[2]])
    return np.array(out)


def no_dip(b, F):
    """A walk: toes that push off may not sink below the level the standing sole has, else the whole man floats while he stands."""
    n = len(F) - 1; T = {s: sole(b, F, s) for s in ("Left", "Right")}; L, R = T["Left"], T["Right"]; sup = []
    for t, o in ((L, R), (R, L)):
        q = t[:n, 1] <= o[:n, 1]; sup.append((t, q, np.diff(t[:, 2])))
    back = np.sign(np.median(np.concatenate([d[q] for _, q, d in sup]))); level = float(np.median(np.concatenate([t[:n, 1][q & (d * back > 0)] for t, q, d in sup]))); most = 0.0
    for s, t in T.items():
        dip = np.maximum(0, level - t[:, 1]); most = max(most, float(dip.max()) / b.H)
        for k, G in enumerate(F):
            if dip[k] > 0: b.reach(G, s + "UpLeg", s + "Leg", s + "Foot", G[b.i[s + "Foot"]][:3, 3] + Y * dip[k], G[b.i[s + "Leg"]][:3, 3] - G[b.i[s + "UpLeg"]][:3, 3] + 0.3 * facing(b, G) * b.H * 0.1)
    return most


def pace(T, low, n):
    """How far a planted foot moves over the ground in each frame, one row a frame."""
    return np.vstack([np.diff(t, axis=0)[low[s] & np.roll(low[s], -1)][:, [0, 2]] for s, t in T.items()])


def stands(L, n):
    """The runs of frames in which a foot stands, across the seam of the loop."""
    first = int(np.where(~L)[0][0]); run, groups = [], []
    for a in range(first, first + n + 1):
        if a < first + n and L[a % n]: run.append(a)
        elif run: groups.append(run); run = []
    return groups


def corrections(t, L, v, n, H):
    """For one foot and every frame: how far it moves over the ground, so that a standing foot keeps the steady speed, and how far it is lifted."""
    off = np.zeros((n, 2)); up = np.zeros(n)
    for g in stands(L, n):
        at = np.array([t[a % n][[0, 2]] + (a // n) * (t[n] - t[0])[[0, 2]] for a in g]); q = np.arange(len(g))[:, None] * v; d = q + (at - q).mean(0) - at
        for a, x in zip(g, d): off[a % n] = x
        for i in range(1, 5):
            for a, x in ((g[0] - i, d[0]), (g[-1] + i, d[-1])):
                if not L[a % n]:
                    off[a % n] += x * float(smooth(1 - i / 5))
                    if np.linalg.norm(x) > 0.01 * H: up[a % n] = max(up[a % n], 0.03 * H * np.sin(np.pi * i / 5))  # a foot that goes elsewhere is lifted
    return off, up


def lock_feet(b, F):
    """Planted feet move back at one steady speed: the leg reaches the corrected ankle by its two bones."""
    n = len(F) - 1; H = b.H; T = {s: sole(b, F, s) for s in ("Left", "Right")}  # the whole sole: some land on the heel
    y0 = min(t[:, 1].min() for t in T.values()); low = {s: t[:n, 1] < y0 + 0.022 * H for s, t in T.items()}; v = pace(T, low, n)
    if not len(v): return 0.0
    w = np.median(v, 0)
    for s, t in T.items():  # a foot that skims the ground on its way forward is no planted foot: it is lifted clear
        go = np.diff(t, axis=0)[:, [0, 2]] @ w < 0; skim = low[s] & go & np.roll(go, 1); low[s] = low[s] & ~skim
    v = pace(T, low, n)
    if not len(v): return 0.0
    v = v.mean(0); worst = 0.0
    for s, t in T.items():
        L = low[s]
        if L.all() or not L.any(): continue
        off, up = corrections(t, L, v, n, H)
        y = t[:n, 1] - y0 + up; i_ = np.arange(n); dist = np.array([min(((k - a) % n if (k - a) % n < n - (k - a) % n else n - (k - a) % n) for a in i_[L]) for k in i_]); up += np.maximum(0, 0.032 * H * np.clip(dist / 3.0, 0, 1) - y) * ~L
        for k, G in enumerate(F):
            o = off[k % n]; worst = max(worst, float(np.linalg.norm(o)) / H); a = G[b.i[s + "Foot"]][:3, 3]; b.reach(G, s + "UpLeg", s + "Leg", s + "Foot", a + [o[0], up[k % n], o[1]], G[b.i[s + "Leg"]][:3, 3] - G[b.i[s + "UpLeg"]][:3, 3])
    return worst


def frames_of(b, src, spec, note):
    """The library's clip on this body, frame by frame, slower where a joint would turn too fast."""
    seconds = spec.get("seconds") or src["body"].T; n = int(round(seconds * FPS)) + 1; lo, hi = spec.get("play", (0.0, 1.0)); S = lo + (hi - lo) * np.linspace(0, 1, n)
    first = lambda c: c.rest("Hips")[:3, 3]; frame = lambda x: pose(b, src, dict.fromkeys(("body", "right", "left"), x), first); F = [frame(x) for x in S]
    if spec.get("feet"):  # a walk or a run goes round: the library's last frame is one step before its first, not the same moment
        r_ = 1.0 + (1.0 / 24) / src["body"].T; f0, f1 = frame(0.0), frame(1.0); return [frame(x) if x <= 1 else mix(b, f1, f0, (x - 1) / (r_ - 1)) for x in np.linspace(0, r_, n)]
    for _ in range(2):
        w = fastest(b, F)
        if w.max() <= TURN_CAP: break
        w = np.maximum(w, np.maximum(np.append(w[1:], 0), np.append(0, w[:-1])) * 0.8); at = np.concatenate([[0], np.cumsum(np.maximum(1, w / TURN_CAP))]); m = int(np.ceil(at[-1])) + 1; S = np.interp(np.linspace(0, at[-1], m), at, S); F = [frame(x) for x in S]; note["stretched_from"] = note.get("stretched_from", n)
    return F


def in_place(b, F):
    """The clip's mean level place lies under him, the lunge stays."""
    mean = np.array([G[b.i["Hips"]][:3, 3] for G in F]).mean(0)
    for G in F:
        for k in range(len(G)): G[k] = G[k].copy(); G[k][:3, 3] -= [mean[0] - b.pos("Hips")[0], 0, mean[2] - b.pos("Hips")[2]]


def shift_weight(b, F, big):
    """The weight goes from leg to leg, the knees give a little, the feet stay."""
    for k, G in enumerate(F):
        x = 2 * np.pi * k / (len(F) - 1); feet = {q: G[b.i[q + "Foot"]][:3, 3].copy() for q in ("Left", "Right")}; mv = np.array([0.022 * big * np.sin(x), -0.007 * big * (1 - np.cos(2 * x)), 0]) * b.H
        for q in range(len(G)): G[q] = G[q].copy(); G[q][:3, 3] += mv
        for q, at in feet.items(): b.reach(G, q + "UpLeg", q + "Leg", q + "Foot", at, G[b.i[q + "Leg"]][:3, 3] - G[b.i[q + "UpLeg"]][:3, 3] + 0.02 * b.H * Z)


def liven(b, F, spec):
    """What the library's still poses lack: breath, weight, a look around, a low run."""
    n = len(F); bend = lambda G, name, R: b.turn(G, b.i[name], G[b.i[name]][:3, 3].copy(), R.as_matrix())
    if spec.get("breathe"):  # a held guard breathes, else the clip is a still
        for k, G in enumerate(F): bend(G, "Spine", Ro.from_rotvec([spec["breathe"] * 2.4 * np.sin(2 * np.pi * k / (n - 1)), 0, 0]))
    if spec.get("hunch"):  # he makes himself small as he runs, his head stays up
        for G in F: bend(G, "Spine", Ro.from_euler("x", spec["hunch"], degrees=True)); bend(G, "Neck", Ro.from_euler("x", -0.55 * spec["hunch"], degrees=True))
    if spec.get("sway") or spec.get("breathe"): shift_weight(b, F, 1.0 if spec.get("sway") else 0.45)
    if spec.get("sway"):  # the chest turns and leans a little with the weight
        for k, G in enumerate(F): x = 2 * np.pi * k / (n - 1); bend(G, "Spine", Ro.from_euler("yz", [11.0 * np.sin(x), 2.6 * np.sin(x + 0.6)], degrees=True))
    if spec.get("look") or spec.get("chin"):  # the head: up from the ground, and in an idle a slow look to both sides
        for k, G in enumerate(F): x = 2 * np.pi * k / (n - 1); bend(G, "Head", Ro.from_euler("yx", [spec.get("look", 0) * (0.7 * np.sin(x) + 0.3 * np.sin(2 * x)), -spec.get("chin", 8.0)], degrees=True))


def make(b, lib, role, spec):
    """Legs, trunk and head of one role. The arms still hang as in the library."""
    note = {}; F = frames_of(b, {p: lib[spec[p]] for p in ("body", "right", "left")}, spec, note)
    if role != "death": in_place(b, F)
    liven(b, F, spec)
    if spec.get("feet"):
        if spec["body"] == "walk": note["toes_raised_pct"] = round(100 * no_dip(b, F), 2)
        note["feet_moved_pct"] = round(100 * max(lock_feet(b, F) for _ in range(3)), 2)  # three passes: the moved leg changes which frames stand
    return F, note


def fastest(b, F):
    L = np.array([[rot(G[b.par[k]]).T @ rot(G[k]) if b.par[k] >= 0 else rot(G[k]) for k in range(len(G))] for G in F]); tr = np.einsum("fkij,fkij->fk", L[:-1], L[1:]); return np.degrees(np.arccos(np.clip((tr - 1) / 2, -1, 1)))[:, b.flesh_bones].max(1)


def mix(b, A, Z_, u):
    """The pose between two poses: every joint on its own parent, the weapon with the fist that holds it or free in the world."""
    G = [None] * len(A)
    for k in b.order:
        held = b.tight and k in b.props and all(np.linalg.norm((Q[k] @ b.ib[k] @ np.append(b.pos(b.names[b.par[k]]), 1) - Q[b.par[k]][:, 3])[:3]) < 0.75 * b.H for Q in (A, Z_)) and np.linalg.norm((np.linalg.inv(A[b.par[k]]) @ A[k] - np.linalg.inv(Z_[b.par[k]]) @ Z_[k])[:3, 3]) < 0.05 * b.H
        own = b.par[k] >= 0 and (k not in b.props or held); P_, Q_ = (np.linalg.inv(A[b.par[k]]) @ A[k], np.linalg.inv(Z_[b.par[k]]) @ Z_[k]) if own else (A[k], Z_[k]); M = np.eye(4)
        M[:3, :3] = slerp(rot(P_), rot(Q_), u) * np.cbrt(np.linalg.det(P_[:3, :3])); M[:3, 3] = (1 - u) * P_[:3, 3] + u * Q_[:3, 3]; G[k] = G[b.par[k]] @ M if own else M
    return G


def retime(b, F, cap):
    """Only the moments in which a joint turns faster than `cap` degrees a frame get more frames, the rest of the clip keeps its time."""
    went = None
    for _ in range(6):
        w = fastest(b, F)
        if w.max() <= cap: break
        wide = np.maximum(w, 0.75 * np.maximum(np.append(w[1:], 0), np.append(0, w[:-1]))); at = np.concatenate([[0], np.cumsum(np.maximum(1.0, wide / (cap - 2.0)))]); m = int(np.ceil(at[-1])) + 1; pos = np.interp(np.linspace(0, at[-1], m), at, np.arange(len(F))); new = []
        for x in pos:
            i = min(int(x), len(F) - 2); G = mix(b, F[i], F[i + 1], float(x - i))
            new.append(G)
        old, a_, n_ = went, at, m; went = (lambda f, old=old, a_=a_, n_=n_: np.interp(old(f) if old else f, np.arange(len(a_)), a_) * (n_ - 1) / a_[-1]); F = new
    return F, went


def drop(b, F, go):
    """The weapon leaves the hands at frame `go`, falls in the time of a fall and lies flat beside where the body comes to rest."""
    H = b.H; end = b.skin(F[-1])[b.flesh]; c = end.mean(0); fl = end[:, [0, 2]] - c[[0, 2]]; long2 = np.linalg.svd(fl, full_matrices=False)[2][0]; lon = np.array([long2[0], 0, long2[1]]); lat = np.cross(Y, lon); n = len(F); steps = max(8, int(round(DROP_SECONDS * FPS)))
    q = b.i["Weapon"]; M0 = F[go - 1][q] @ b.ib[q]; pts = b.P[b.lead == q]; R0 = M0[:3, :3]; p0 = R0 @ pts.mean(0) + M0[:3, 3]; flat = b.shaft[1]
    want = unit((R0 @ flat) * [1, 0, 1]); want = unit(lon * (np.sign(want @ lon) or 1.0)); R1 = arc(R0 @ flat, want) @ R0; w = pts - pts.mean(0)
    low = lambda R: -float((w @ R.T)[:, 1].min()); turns = [(low(Ro.from_rotvec(want * np.radians(d_)).as_matrix() @ R1), abs(d_), d_) for d_ in range(-90, 91, 5)]; best_ = min(x[0] for x in turns)  # it does not stay on its edge: it rolls over until its middle lies low
    if low(R1) > best_ + 0.03 * H: R1 = Ro.from_rotvec(want * np.radians(min((x for x in turns if x[0] < best_ + 0.004 * H), key=lambda x: x[1])[2])).as_matrix() @ R1
    L = w @ R1.T; s = float(np.sign((p0 - c) @ lat) or 1.0); reach = np.abs(fl @ np.array([lat[0], lat[2]])).max() + np.abs(L @ lat).max() + 0.02 * H
    p1 = c + lat * s * reach + lon * float(np.clip((p0 - c) @ lon, -0.3 * H, 0.3 * H)); p1[1] = -L[:, 1].min() + 0.004 * H
    for k in range(go, n):
        x = min(1.0, (k - go + 1) / steps); h = x * x; R = slerp(R0, R1, float(smooth(x))); y_ = 1 - (1 - x) ** 2.4; p = p0 + (p1 - p0) * [y_, 0, y_]; p[1] = p0[1] + (p1[1] - p0[1]) * h; low_ = (w @ R.T)[:, 1].min(); p[1] = max(p[1], -low_ + 0.002 * H)
        M = np.eye(4); M[:3, :3] = R; M[:3, 3] = p - R @ pts.mean(0); F[k][q] = M @ b.rest[q]


def write(b, F, path):
    m = b.mesh; n = len(F); ch = {x: {"t": np.zeros((n, 3)), "q": np.zeros((n, 4)), "s": np.ones(n)} for x in m.bones}
    for k, G in enumerate(F):
        W = [b.F @ g @ b.F for g in G]
        for i, x in enumerate(m.bones):
            L = W[i] if b.par[i] < 0 else np.linalg.inv(W[b.par[i]]) @ W[i]; q = Ro.from_matrix(rot(L)).as_quat(); ch[x]["t"][k] = L[:3, 3]; ch[x]["q"][k] = -q if k and q @ ch[x]["q"][k - 1] < 0 else q
    death_pick.write_anim(path, D.Animation(FPS, n, ch), m.bones)


def side_by_side(a, roles):
    """Each clip in a process of its own, four at a time or CLIP_JOBS: a minute instead of three."""
    todo, run, rep = list(roles), [], {}; base = [sys.executable, "-B", str(Path(__file__).resolve()), str(a.mesh), "--clips", str(a.clips), "--out", str(a.out), "--stem", a.stem]
    with tempfile.TemporaryDirectory() as tmp:
        while todo or run:
            while todo and len(run) < int(os.environ.get("CLIP_JOBS", 4)): r_ = todo.pop(0); run.append((r_, subprocess.Popen([*base, "--roles", r_, "--report", f"{tmp}/{r_}.json"], stdout=subprocess.DEVNULL, env={**os.environ, "OPENBLAS_NUM_THREADS": "2"})))
            r_, q_ = run.pop(0)
            if q_.wait(): [x.kill() for _, x in run]; raise SystemExit(f"clip {r_} failed")
            rep[r_] = json.loads(Path(f"{tmp}/{r_}.json").read_text(encoding="utf-8"))[r_]
    return rep


def one_role(a, b, gun, lib, role):
    F, note = gun.make(b, lib, role, dict(gun.ROLES[role]), a.mesh.parent)
    F, went = retime(b, F, 35.0)  # the game's own riflemen turn their fastest joint 37 degrees a frame
    if went is not None: note["stretched_to"] = len(F); note.update({"let_go_frame": int(np.floor(went(note["let_go_frame"] - 1))) + 1} if "let_go_frame" in note else {})
    write(b, F, a.out / f"{a.stem}_{role}.anim"); return {"frames": len(F), **note}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("mesh", type=Path); ap.add_argument("--clips", type=Path, required=True); ap.add_argument("--out", type=Path, required=True); ap.add_argument("--stem", required=True); ap.add_argument("--roles", nargs="*"); ap.add_argument("--report", type=Path)
    a = ap.parse_args(); t0 = time.time(); a.out.mkdir(parents=True, exist_ok=True); gun = __import__("gun_clips")
    if a.roles:
        b = Body(a.mesh); lib = {c: Clip(a.clips / f"{c}.glb") for c in {s[p] for s in gun.ROLES.values() for p in ("body", "right", "left")}}; rep = {r: one_role(a, b, gun, lib, r) for r in a.roles}
    else: rep = side_by_side(a, gun.ROLES)
    num = lambda o: o.item() if hasattr(o, "item") else str(o)
    if a.report: a.report.write_text(json.dumps(rep, default=num), encoding="utf-8"); return
    for role, note in rep.items(): print(role, note)
    (a.out / "class_clips.json").write_text(json.dumps({"class": "rifle", "seconds": round(time.time() - t0, 1), "roles": rep}, indent=1, default=num), encoding="utf-8", newline="\n"); print("seconds %.1f" % (time.time() - t0))


if __name__ == "__main__": main()
