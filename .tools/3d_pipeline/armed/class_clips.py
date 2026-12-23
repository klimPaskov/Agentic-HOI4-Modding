"""One body, one weapon class, one clip library: write a unit's six clips as .anim, no Blender.

    py -3.13 -B class_clips.py <body .mesh> --class spear_shield --clips <folder of GLB clips> --out <folder> --stem <name>

The body is an exported .mesh on Tripo's humanoid rig with the bones `Weapon` and `Shield`. A class says for each role which clip moves the
legs and the torso and which moves each arm. Every joint takes the clip's turn from rest, after its limb was turned from the body's rest to the
clip's, so any body takes any clip. What is held follows its hand. General rules then make it a unit's clip, the same for every body:
the thrust drives the weapon hand from behind the chest to a full reach with the lunge, the shield faces the enemy from the forearm, planted
feet keep one ground speed in a walk, nothing goes under the ground, and in the death both hands let go as the knees give way."""
import argparse, json, sys, time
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
F4 = np.diag([1.0, 1, -1, 1])
SIDES = (("Left", "_l"), ("Right", "_r"))
CENTRE = {"Hips": "pelvis", "Spine": "spine_01", "Spine1": "spine_02", "Spine2": "spine_03", "Neck": "neck_01", "Head": "head"}
LIMB = {"Shoulder": "clavicle", "Arm": "upperarm", "ForeArm": "lowerarm", "Hand": "hand", "UpLeg": "thigh", "Leg": "calf", "Foot": "foot", "ToeBase": "ball"}
MAP = {**CENTRE, **{a + k: v + s for a, s in SIDES for k, v in LIMB.items()}}
CHAIN = {a + x: a + y for a, _ in SIDES for x, y in (("Arm", "ForeArm"), ("ForeArm", "Hand"), ("UpLeg", "Leg"), ("Leg", "Foot"), ("Foot", "ToeBase"))}
RENAMED = {"Spine01": "Spine1", "Spine02": "Spine2", "neck": "Neck"}
ARM = ("Shoulder", "Arm", "ForeArm", "Hand")

# role: body clip, right arm clip, left arm clip, seconds (None: the clip's own), and the rules that apply
CLASSES = {
    "spear_shield": {
        "idle": dict(body="polearm-idle", right="polearm-idle", left="polearm-idle", carry=5.0, seconds=5.2, breathe=0.012, look=24.0, sway=True, plant=True, side_shield=True),
        "move": dict(body="walk", right="polearm-idle", left="polearm-idle", carry=10.0, feet=True, side_shield=True, chin=8.0),
        "attack": dict(body="spear-thrust", right="spear-thrust", left="idle-shield", play=(0.0, 0.70), seconds=1.6, over="thrust", feet="still"),
        "defend": dict(body="defend", right="defend", left="defend", seconds=2.0, level=12.0, breathe=0.012),
        "retreat": dict(body="polearm-run", right="polearm-idle", left="polearm-idle", seconds=0.95, carry=30.0, grip=0.27, hunch=26.0, feet=True, side_shield=True),
        "death": dict(body="death-a", right="death-a", left="death-a", seconds=2.9, carry=6.0, let_go=True, side_shield=True),
    },
    "one_hand": {
        "idle": dict(body="one-hand-weapon-idle", right="one-hand-weapon-idle", left="one-hand-weapon-idle", level=56.0, aside=75.0, seconds=5.2, breathe=0.012, look=24.0, sway=True, side_shield=True),
        "move": dict(body="walk", right="polearm-idle", left="walk", left_shield="polearm-idle", swing=7.0, level=58.0, aside=75.0, feet=True, side_shield=True, chin=8.0),
        "attack": dict(body="spear-thrust", right="spear-thrust", left="one-hand-weapon-idle", left_shield="idle-shield", play=(0.10, 0.60), seconds=1.4, over="chop", feet="step"),
        "defend": dict(body="defend", right="defend", left="defend", seconds=2.0, level=52.0, aside=8.0, port=(0.10, 0.06, -0.15), breathe=0.012, bare=dict(sway=True, body="sword-block", right="sword-block", left="idle-shield", play=(0.18, 0.50), swing_back=True, held=True)),
        "retreat": dict(body="polearm-run", right="polearm-idle", left="jog", left_shield="polearm-idle", swing=9.0, seconds=0.95, level=42.0, aside=50.0, hunch=26.0, feet=True, side_shield=True),
        "death": dict(body="death-a", right="death-a", left="death-a", seconds=2.9, level=56.0, aside=75.0, let_go=True, side_shield=True),
    },
    "two_hand": {
        "idle": dict(body="polearm-idle", right="polearm-idle", left="polearm-idle", carry=6.0, plant=True, seconds=5.2, breathe=0.012, look=24.0, sway=True),
        "move": dict(body="walk", right="polearm-idle", left="idle-shield", level=58.0, aside=62.0, two=True, port=(0.12, -0.10, 0.03), feet=True, chin=8.0),
        "attack": dict(body="spear-thrust", right="spear-thrust", left="spear-thrust", play=(0.10, 0.60), seconds=1.6, over="chop", two=True, feet="step"),
        "defend": dict(body="sword-block", right="sword-block", left="idle-shield", play=(0.18, 0.50), swing_back=True, level=26.0, aside=27.0, two=True, port=(0.22, -0.13, 0.02), sway=True, seconds=2.4, breathe=0.012),
        "retreat": dict(body="polearm-run", right="polearm-idle", left="idle-shield", seconds=0.95, level=52.0, aside=55.0, two=True, port=(0.11, -0.12, 0.06), hunch=22.0, feet=True),
        "death": dict(body="death-a", right="death-a", left="death-a", seconds=2.9, carry=6.0, let_go=True),
    },
    # seated: the origin is the mount's saddle point. The mount's own clip carries him, so his clip holds only what he does himself
    "rider_lance": {
        "idle": dict(body="mount-idle", right="polearm-idle", left="mount-idle", carry=4.0, seconds=5.2, breathe=0.014, look=30.0, sway_seat=True, rein=0.0, grip=0.36, beside=(0.05, -0.27, 0.15), seat=True),
        "move": dict(body="mount-idle", right="polearm-idle", left="mount-idle", carry=8.0, seconds=1.3, bob=2, give=15.0, turn=13.0, rise=0.045, lean=6.0, rein=0.05, grip=0.36, beside=(0.06, -0.26, 0.15), seat=True),
        "attack": dict(body="mount-idle", right="spear-thrust", left="mount-idle", seconds=1.9, charge=True, pulse=True, bob=3, give=9.0, rise=0.07, lean=20.0, rein=0.06, grip=0.27, seat=True),
        "defend": dict(body="mount-idle", right="spear-thrust", left="mount-idle", seconds=3.0, level=9.0, breathe=0.030, seat=True, lean=15.0, rein=0.02, grip=0.30, beside=(0.10, -0.20, 0.12), parry=0.03, search=13.0),
        "retreat": dict(body="mount-idle", right="polearm-idle", left="mount-idle", carry=26.0, seconds=0.9, bob=1, give=17.0, turn=7.0, rise=0.08, lean=30.0, rein=0.08, grip=0.36, beside=(0.06, -0.24, 0.15), seat=True),
        "death": dict(body="mount-idle", right="polearm-idle", left="mount-idle", carry=4.0, grip=0.36, beside=(0.05, -0.27, 0.15), rein=0.0, seat=True, thrown="death-b"),
    },
    "rider_blade": {
        "idle": dict(body="mount-idle", right="polearm-idle", left="mount-idle", level=68.0, aside=10.0, seconds=5.2, breathe=0.014, look=30.0, sway_seat=True, rein=0.0, beside=(0.09, -0.22, 0.11), seat=True),
        "move": dict(body="mount-idle", right="polearm-idle", left="mount-idle", level=64.0, aside=10.0, seconds=1.3, bob=2, give=15.0, turn=13.0, rise=0.045, lean=6.0, rein=0.05, beside=(0.09, -0.21, 0.11), seat=True),
        "attack": dict(body="mount-idle", right="spear-thrust", left="mount-idle", seconds=1.9, over="chop", down=(0.26, -0.26, 0.17), pulse=True, bob=3, give=9.0, rise=0.07, lean=14.0, rein=0.06, seat=True),
        "defend": dict(body="mount-idle", right="spear-thrust", left="mount-idle", seconds=3.0, level=22.0, aside=-52.0, breathe=0.030, seat=True, lean=12.0, rein=0.02, beside=(0.20, 0.15, 0.07), parry=0.035, search=16.0),
        "retreat": dict(body="mount-idle", right="polearm-idle", left="mount-idle", level=40.0, aside=14.0, seconds=0.9, bob=1, give=17.0, turn=7.0, rise=0.08, lean=30.0, rein=0.08, beside=(0.08, -0.21, 0.12), seat=True),
        "death": dict(body="mount-idle", right="polearm-idle", left="mount-idle", level=66.0, aside=10.0, beside=(0.09, -0.22, 0.11), rein=0.0, seat=True, thrown="death-b"),
    },
}
CLASSES["bow"] = CLASSES["rider_bow"] = CLASSES["rifle"] = {}  # their roles and rules are in bow_clips.py
OWN_GRIP = {"one_hand", "rider_blade"}  # the hand stays where the model holds the weapon
FPS = 30.0
TURN_CAP = 33.0  # degrees a frame: the fastest joint of the game's own infantry turns 37. Faster moments are stretched, the rest keeps its time
DROP_SECONDS = 0.42
WRIST = np.radians(75)
SWUNG_WRIST = 42.0  # degrees: a sword, axe or halberd follows the arm where the wrist would have to bend further
OVER_BACK, OVER_TOP, OVER_OUT = (-0.20, 0.15, 0.10), 0.07, (0.46, 0.03, 0.02)  # the hand from its shoulder: ahead, up, out to its own side. The arc between them rises by OVER_TOP
GRIP_TWO = (0.42, 0.14)  # both hands on a long haft, from the butt: the right hand near the head, the left at the butt end, low before the body
TWO_UP = (0.04, 0.14, 0.10)  # the right hand over the shoulder, clear of the joint itself
TWO_DOWN = (0.30, -0.17, -0.14)  # where the right hand ends the blow
TWO_ACROSS = 66.0  # how far the haft turns across him in the blow
TWO_LIFT = 0.09  # and how far up, so the butt passes above the leg that steps
TWO_LATE = 0.4  # with a long haft he steps first and strikes as the foot lands, so the butt passes a leg that is down
TWO_MID = (-0.02, 0.18)  # how far a two-handed haft comes forward and inward in the middle of the swing, in heights
GRIP_CARRY, GRIP_THRUST = 0.46, 0.30  # where the hand holds a shaft, from its butt, carried and in the thrust
THRUST_BACK, THRUST_OUT, THRUST_DROP, THRUST_SIDE = -0.20, 0.46, 0.10, 0.03  # the weapon hand from its shoulder, in heights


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
        self.tight = False; self.way, self.bend, self.left_gap = 1, 0.0, 0.0; self.inward = 0.0; fa_ = unit(self.pos("LeftHand") - self.pos("LeftForeArm")); self.fist_left = unit(Z - (Z @ fa_) * fa_); self.left_way = 0; hl_ = self.P[self.lead == self.i["LeftHand"]]; self.palm_left = (np.median(hl_, 0) if len(hl_) else self.pos("LeftHand")) - self.pos("LeftHand"); self.props = [self.i[b] for b in ("Weapon", "Shield", "String", "StringTop", "StringEnd", "Arrow") if b in self.i]; self.flesh = ~np.isin(self.lead, self.props); self.flesh_bones = [k for k in range(len(self.par)) if k not in self.props]
        w = self.P[self.lead == self.i["Weapon"]]
        if not len(w): return  # a bow: bow_clips.py knows what he holds
        c = w.mean(0); ax = np.linalg.svd(w - c, full_matrices=False)[2][0]; ax = ax if ax[1] > 0 else -ax  # butt to head, as the model holds it
        s = (w - c) @ ax; self.shaft = (c + ax * s.min(), ax, float(np.ptp(s))); top = w[s > s.min() + 0.62 * np.ptp(s)]; low = w[s < s.min() + 0.5 * np.ptp(s)]; q = (top.mean(0) - low.mean(0)); q = q - (q @ ax) * ax; self.edge = unit(q) if np.linalg.norm(q) > 0.012 * self.H else None  # an axe's blade stands out to one side
        told = Path(path).parent / "weapon.json"; g_ = Path(path).parent / "grips.json"; self.tight = g_.is_file()
        if self.tight: j_ = json.loads(g_.read_text(encoding="utf-8")); s_ = "Left" if self.left else "Right"; o_ = "Right" if self.left else "Left"; f_ = np.diag(self.F)[:3]; self.middle = np.array(j_[s_]["middle"]) * f_; self.middle_left, self.line_left = np.array(j_[o_]["middle"]) * f_, np.array(j_[o_]["line"]) * f_
        if told.is_file(): q = np.array(json.loads(told.read_text(encoding="utf-8"))["edge"]) * np.diag(self.F)[:3]; self.edge = unit(q - (q @ ax) * ax)  # the weapon file knows its edge, also of a blade with two sides
        self.shaft = (self.shaft[0] + (low.mean(0) - c) - ((low.mean(0) - c) @ ax) * ax, ax, self.shaft[2]); self.own_grip = float(np.clip((self.pos("RightHand") - self.shaft[0]) @ ax / self.shaft[2], 0.02, 0.98))
        if self.tight: self.shaft = (self.shaft[0] + (self.middle - self.shaft[0]) - ((self.middle - self.shaft[0]) @ ax) * ax, ax, self.shaft[2]); self.palm_left, self.fist_left = self.middle_left - self.pos("LeftHand"), self.line_left; self.own_grip = float(np.clip((self.middle - self.shaft[0]) @ ax / self.shaft[2], 0.02, 0.98))
        if "Shield" in self.i:
            v = self.P[self.lead == self.i["Shield"]]; self.sc = v.mean(0); n = np.linalg.svd(v - self.sc, full_matrices=False)[2][2]
            self.sn = n if (self.sc - self.pos("Hips")) @ n > 0 else -n  # out of the plate's front
            e_, w_ = self.pos("LeftForeArm"), self.pos("LeftHand"); fa = unit(w_ - e_); a_ = self.P[np.isin(self.lead, [self.i["LeftForeArm"], self.i["LeftHand"]])]; z_ = (a_ - e_) @ fa; a_ = a_[z_ > 0.35 * np.linalg.norm(w_ - e_)]; z_ = (a_ - e_) @ fa
            self.arm_r = float(np.percentile(np.linalg.norm(a_ - e_ - z_[:, None] * fa, axis=1), 98)) + 0.004 * self.H; d_ = (v - self.sc) @ self.sn; rim = np.linalg.norm(v - self.sc - d_[:, None] * self.sn, axis=1); self.plate_back = float(-np.percentile(d_[rim < 0.6 * rim.max()], 2)) if (rim < 0.6 * rim.max()).any() else 0.0
            told_ = Path(path).parent / "shield.json"; self.shield_up = None
            if told_.is_file():
                j_ = json.loads(told_.read_text(encoding="utf-8"))
                if j_["long"] > 1.2: d2_ = (v - self.sc) @ self.sn; r2_ = np.linalg.norm(v - self.sc - d2_[:, None] * self.sn, axis=1); near_ = r2_ < 0.055 * self.H; self.long_back = float(-np.percentile(d2_[near_], 4)) if near_.sum() > 6 else self.plate_back; self.shield_up = unit(np.array(j_["up"]) * np.diag(self.F)[:3])  # a long shield has a top and hangs upright
            self.sr = float(np.percentile(np.linalg.norm(v - self.sc, axis=1), 98)); self.strapped = self.tight and told_.is_file() and bool(json.loads(told_.read_text(encoding="utf-8")).get("strapped"))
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


def wrist(a):
    """How far a hand turns when `a` is asked of it: a wrist bends so far, and eases off before it would have to flip over."""
    return a if a <= WRIST else WRIST * float(np.sin(np.pi / 2 * (np.pi - a) / (np.pi - WRIST)))


def spare_wrist(b, G, d):
    """The elbow swings round the line from shoulder to hand until the forearm stands as square to the shaft as it can: a fist holds a shaft square."""
    s, e, h = (b.i["Right" + x] for x in ("Arm", "ForeArm", "Hand")); S, E, W = (G[x][:3, 3].copy() for x in (s, e, h)); ax = W - S; L = np.linalg.norm(ax)
    if L < 1e-6: return
    ax = ax / L; best = None
    for grid in (np.arange(-80, 81, 5.0), np.arange(-5, 5.1, 0.5), np.arange(-0.5, 0.51, 0.05)):  # finer and finer, so the elbow never moves in steps
        mid = best[1] if best else 0.0
        for a in mid + grid:
            R = Ro.from_rotvec(ax * np.radians(a)).as_matrix(); f = unit(W - (S + R @ (E - S))); lean = np.degrees(np.arcsin(np.clip(abs(f @ d), 0, 1))); c = max(0.0, lean - 20.0) ** 2 + (0.55 * a) ** 2
            if best is None or c < best[0]: best = (c, a)
    if best[1]: keep = G[h].copy(); b.turn(G, s, S, Ro.from_rotvec(ax * np.radians(best[1])).as_matrix()); G[h] = keep


def hold_weapon(b, G, d, share, ease=1.0, by_forearm=False, front=None):
    """The shaft through the fist along `d`, held at `share` of its length from the butt. The hand turns with it."""
    butt, ax, L = b.shaft; h = b.i["RightHand"]
    palm0 = butt + ax * float((b.pos("RightHand") - butt) @ ax); off = palm0 - b.pos("RightHand")
    if b.tight:  # the fist was fitted to its shaft: the shaft never leaves the fist, so the hand turns with it all the way
        if ease == 1: spare_wrist(b, G, d)
        fa = b.i["RightForeArm"]; now = rot(G[fa]) @ rot(b.rest[fa]).T; b.bend = max(b.bend, float(np.degrees(np.arccos(np.clip(unit(now @ ax) @ (d * b.way), -1, 1))))); af_ = unit(G[h][:3, 3] - G[fa][:3, 3]); Q_, x_ = rolled(af_, now @ ax, d * b.way); x_ = x_ * ease; Q_ = Ro.from_rotvec(af_ * x_).as_matrix(); b.turn(G, fa, G[fa][:3, 3].copy(), Ro.from_rotvec(af_ * 0.6 * x_).as_matrix()); b.wrist = max(getattr(b, "wrist", 0.0), float(np.degrees(np.arccos(np.clip(unit(Q_ @ now @ ax) @ (d * b.way), -1, 1)))) if ease == 1 else 0.0); l_ = unit(Q_ @ now @ ax); v_ = Ro.from_matrix(arc(l_, d * b.way)).as_rotvec(); a_ = float(np.linalg.norm(v_)); most = np.radians(SWUNG_WRIST) if by_forearm == "blade" or b.edge is not None else np.pi; soft = a_ if a_ <= 0.7 * most else most * (0.7 + 0.3 * float(np.tanh((a_ / most - 0.7) / 0.3))); R = Ro.from_rotvec(v_ * (soft / max(a_, 1e-9))).as_matrix() @ Q_ @ now; R = R if ease == 1 else slerp(rot(G[h]) @ rot(b.rest[h]).T, R, ease); G[h] = G[h].copy(); G[h][:3, :3] = R @ rot(b.rest[h]); at = G[h][:3, 3] + R @ (b.middle - b.pos("RightHand")); shaft = R @ ax * b.way; Rw = arc(ax, shaft)
        if b.edge is not None: e = (d[1] * front - (d @ front) * Y) if front is not None and by_forearm == "blade" else R @ b.edge * 1.0; e = e - (e @ shaft) * shaft; Rw = frame2(shaft, e if np.linalg.norm(e) > 1e-3 else R @ b.edge) @ frame2(ax, b.edge).T
        else: Rw = R if b.way > 0 else arc(R @ ax, shaft) @ R
        b.lean = max(getattr(b, "lean", 0.0), float(np.degrees(np.arcsin(np.clip(abs(unit(G[h][:3, 3] - G[fa][:3, 3]) @ shaft), 0, 1)))) if ease == 1 else 0.0); set_prop(b, G, "Weapon", Rw, butt + ax * share * L, at); return
    m = b.i["RightForeArm"] if by_forearm else h; now = rot(G[m]) @ rot(b.rest[m]).T; way = b.way; b.bend = max(b.bend, float(np.degrees(np.arccos(np.clip(unit(now @ ax) @ (d * way), -1, 1))))); v_ = Ro.from_matrix(arc(now @ ax, d * way)).as_rotvec(); a_ = float(np.linalg.norm(v_)); lim = wrist(a_) if by_forearm else a_; R = Ro.from_rotvec(v_ * (lim / max(a_, 1e-9))).as_matrix() @ now  # a wrist bends so far and eases off before it would have to flip over. the smallest turn of the hand that brings its fist's axis onto `d`
    if by_forearm == "blade" and b.edge is not None and front is not None:  # a swung blade: the hand turns with the haft it grips, as far as a wrist bends
        e = d[1] * front - (d @ front) * Y; e = e if np.linalg.norm(e) > 1e-3 else front; Rw = frame2(d, e) @ frame2(ax, b.edge).T; v = Ro.from_matrix(Rw @ now.T).as_rotvec(); a_ = np.linalg.norm(v); R = Ro.from_rotvec(v * (wrist(a_) / max(a_, 1e-9))).as_matrix() @ now
    if ease < 1: R = slerp(now, R, ease)
    Rh = R @ rot(b.rest[h]); G[h] = G[h].copy(); G[h][:3, :3] = Rh; at = G[h][:3, 3] + R @ off
    if way < 0: R = Ro.from_rotvec(np.pi * unit(np.cross(d, unit(G[b.i["RightForeArm"]][:3, 3] - G[h][:3, 3]) + 1e-3 * Y))).as_matrix() @ R
    if ease == 1: R = arc(R @ ax, d) @ R  # the shaft keeps its line, also where the wrist has stopped
    if b.edge is not None and front is not None and ease == 1:  # the blade's edge goes ahead of the blow, whatever way the fist is turned
        e = d[1] * front - (d @ front) * Y; e = e if np.linalg.norm(e) > 1e-3 else front
        R = frame2(d, e) @ frame2(ax, b.edge).T
    set_prop(b, G, "Weapon", R, butt + ax * share * L, at)


def rolled(ax, a, d):
    """The forearm rolls about its own length, as a real one does, before the wrist has to bend. At most 100 degrees."""
    p, q = a - (a @ ax) * ax, d - (d @ ax) * ax
    if np.linalg.norm(p) < 1e-6 or np.linalg.norm(q) < 1e-6: return np.eye(3), 0.0
    x = float(np.clip(np.arctan2(np.cross(p, q) @ ax, p @ q), -np.radians(100), np.radians(100))); return Ro.from_rotvec(ax * x).as_matrix(), x


def shield_arm(b, G, f, side, g, w=1.0):
    """The arm in a strapped shield. g 0: carried at his side, forearm level and ahead. g 1: across the chest. The fist stands upright, so the
    plate does too, and plate, fist and forearm are one piece. With w below 1 the clip's own arm takes over."""
    s, e, h = (b.i["Left" + x] for x in ("Arm", "ForeArm", "Hand")); l1 = np.linalg.norm(b.pos("LeftForeArm") - b.pos("LeftArm")); l2 = np.linalg.norm(b.pos("LeftHand") - b.pos("LeftForeArm")); old = {q: np.linalg.inv(G[b.par[q]]) @ G[q] for q in (s, e, h)}; a = np.radians(86.0 * g)
    ue = unit(-Y + f * (-0.10 + 0.55 * g) + side * (0.22 + 0.28 * g)); fo = unit(f * np.cos(a) - side * np.sin(a) + Y * (0.02 + 0.10 * g)); b.arm_axes = np.stack([side, Y, f]); b.reach(G, "LeftArm", "LeftForeArm", "LeftHand", G[s][:3, 3] + ue * l1 + fo * l2 + np.array(getattr(b, "arm_shift", (0, 0, 0))) @ b.arm_axes * b.H, ue)
    fore = unit(G[h][:3, 3] - G[e][:3, 3]); fore0 = unit(b.pos("LeftHand") - b.pos("LeftForeArm")); R = frame2(fore, Y) @ frame2(fore0, b.line_left).T
    for q in (e, h): G[q] = G[q].copy(); G[q][:3, :3] = R @ b.rest[q][:3, :3]
    if w < 1:
        now = {q: np.linalg.inv(G[b.par[q]]) @ G[q] for q in (s, e, h)}
        for q in (s, e, h): M = old[q].copy(); M[:3, :3] = slerp(rot(old[q]), rot(now[q]), w) * np.cbrt(np.linalg.det(old[q][:3, :3])); G[q] = G[b.par[q]] @ M
    G[b.i["Shield"]] = G[h] @ b.ib[h] @ b.rest[b.i["Shield"]]


def lay_legs(b, F):
    """A dead man lies on his chest: the feet stretch out, then knees, feet, elbows and hands come down to where the chest lies, not the chest up
    to where the toes stand."""
    chest = np.array([G[b.i["Neck"]][1, 3] for G in F]); share = smooth((((chest[0] - chest) / max(chest[0] - chest[-1], 1e-9)) - 0.72) / 0.26); out = 0.0; H = b.H
    limb = [b.i[s + x] for s in ("Left", "Right") for x in ("Leg", "Foot", "ToeBase", "Arm", "ForeArm", "Hand") if s + x in b.i]; trunk = b.flesh & ~np.isin(b.lead, limb); P = b.skin(F[-1]); base = float(np.partition(P[trunk, 1], 12)[12])
    if P[b.flesh, 1].max() - base > 0.45 * H: return -1  # he does not lie
    def turn_all(j, rv, G, w): b.turn(G, j, G[j][:3, 3].copy(), Ro.from_rotvec(rv * w).as_matrix())
    def lay(j, c, pts, lo, hi):
        """Joint j turns until the points that hang on it touch the ground of the chest."""
        axis = lambda G: np.cross(Y, unit((G[c][:3, 3] - G[j][:3, 3]) * [1, 0, 1]))
        def low(x): G = [g.copy() for g in F[-1]]; turn_all(j, axis(G), G, x); return b.skin(G)[pts, 1].min() - base - 0.002 * H
        lo, hi = np.radians(lo), np.radians(hi)
        if low(hi) > 0: x_ = hi
        elif low(lo) < 0: x_ = lo
        else:
            for _ in range(12): m_ = (lo + hi) / 2; lo, hi = (m_, hi) if low(m_) > 0 else (lo, m_)
            x_ = lo
        for q, G in enumerate(F):
            if share[q] > 0: turn_all(j, axis(G), G, x_ * share[q])
        return abs(float(np.degrees(x_)))
    # hips and coat may lie lower than the chest: then the back bends until the chest lies too, and the head comes down after it
    chest_ = np.isin(b.lead, [b.i[x] for x in ("Spine1", "Spine2", "Spine01", "Spine02", "LeftShoulder", "RightShoulder") if x in b.i]) & b.flesh; head_ = b.lead == b.i["Head"]
    if chest_.any(): out = max(out, lay(b.i["Spine"], b.i["Neck"], chest_, 0, 28))
    if head_.any(): out = max(out, lay(b.i["Neck"], b.i["Head"], head_, -35, 35))
    for sd in ("Left", "Right"):  # the feet go on from the shins
        f, t, k = b.i[sd + "Foot"], b.i[sd + "ToeBase"], b.i[sd + "Leg"]
        for q, G in enumerate(F):
            if share[q] > 0: a = unit(G[t][:3, 3] - G[f][:3, 3]); d = unit(unit(G[f][:3, 3] - G[k][:3, 3]) * [1, 0.35, 1]); v = Ro.from_matrix(arc(a, d)).as_rotvec(); n = np.linalg.norm(v); turn_all(f, v * min(1.0, 1.15 / max(n, 1e-9)), G, share[q])
        for up, dn, own in (("UpLeg", "Leg", ("Leg",)), ("Leg", "Foot", ("Foot", "ToeBase")), ("Arm", "ForeArm", ("ForeArm",)), ("ForeArm", "Hand", ("Hand",))):
            j, c = b.i[sd + up], b.i[sd + dn]; pts = np.isin(b.lead, [b.i[sd + x] for x in own if sd + x in b.i]) & b.flesh
            if not pts.any(): continue
            out = max(out, lay(j, c, pts, -40, 60))
    return round(out)


def plant_feet(b, F):
    """On guard the front foot stands flat and the toes of the other one touch the ground."""
    for G in F:
        z = {s: G[b.i[s + "Foot"]][:3, 3] @ facing(b, G) for s in ("Left", "Right")}; P = b.skin(G); base = P[b.flesh, 1].min()
        for s in ("Left", "Right"):
            k = b.i[s + "Foot"]; own = np.isin(b.lead, [k, b.i[s + "ToeBase"]]) & b.flesh
            if s == max(z, key=z.get): R = rot(G[k]) @ rot(b.rest[k]).T; a = unit((R @ Z) * [1, 0, 1]); G[k] = G[k].copy(); old = G[k][:3, :3].copy(); b.turn(G, k, G[k][:3, 3].copy(), np.stack([np.cross(Y, a), Y, a], 1) @ rot(b.rest[k]) @ rot(G[k]).T)
            up = b.skin(G)[own, 1].min() - base
            if up > 0.001 * b.H: b.reach(G, s + "UpLeg", s + "Leg", s + "Foot", G[k][:3, 3] - Y * up, G[b.i[s + "Leg"]][:3, 3] - (G[b.i[s + "UpLeg"]][:3, 3] + G[k][:3, 3]) / 2)


def hold_shield(b, G, look):
    """The plate on the forearm, its front as near to `look` as the forearm allows."""
    f, h = b.i["LeftForeArm"], b.i["LeftHand"]; e, w = G[f][:3, 3], G[h][:3, 3]; fore = unit(w - e); n = unit(look - (look @ fore) * fore)
    fore0 = unit(b.pos("LeftHand") - b.pos("LeftForeArm")); n0 = unit(b.sn - (b.sn @ fore0) * fore0); R = frame2(n, fore) @ frame2(n0, fore0).T
    if b.shield_up is not None:  # a long shield hangs from the arm: its top stays up, its front turns only a little out of the level
        n = unit(look * [1, 0, 1] + 0.12 * Y); up = unit(Y - (Y @ n) * n); R = frame2(n, up) @ frame2(b.sn, b.shield_up).T; own = b.lead == h; fist = (np.c_[b.P[own], np.ones(own.sum())] @ (G[h] @ b.ib[h]).T)[:, :3]; c = np.median(fist, 0); front = float(((fist - c) @ n).max()) + b.long_back + 0.001 * b.H; set_prop(b, G, "Shield", R, b.sc, c + n * front); return  # its grip sits in the fist
    gap = b.arm_r + b.plate_back; set_prop(b, G, "Shield", R, b.sc, e + 0.72 * (w - e) + n * gap)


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


def lock_feet(b, F, still=False):
    """Planted feet move back at one steady speed (`still`: they stay): the leg reaches the corrected ankle by its two bones."""
    n = len(F) - 1; H = b.H; T = {}
    for s in ("Left", "Right"):
        T[s] = sole(b, F, s)  # the whole sole: some land on the heel
    y0 = min(t[:, 1].min() for t in T.values()); low = {s: t[:n, 1] < y0 + 0.022 * H for s, t in T.items()}
    v = np.vstack([np.diff(t, axis=0)[low[s] & np.roll(low[s], -1)][:, [0, 2]] for s, t in T.items()])
    if not len(v): return 0.0
    if not still:  # a foot that skims the ground on its way forward is no planted foot: it is lifted clear
        w = np.median(v, 0)
        for s, t in T.items():
            go = np.diff(t, axis=0)[:, [0, 2]] @ w < 0; skim = low[s] & go & np.roll(go, 1); low[s] = low[s] & ~skim
        v = np.vstack([np.diff(t, axis=0)[low[s] & np.roll(low[s], -1)][:, [0, 2]] for s, t in T.items()])
        if not len(v): return 0.0
    v = v.mean(0) * (not still); worst = 0.0
    for s, t in T.items():
        L = low[s]
        if L.all() or not L.any(): continue
        first = int(np.where(~L)[0][0]); run, groups = [], []
        for a in range(first, first + n + 1):
            if a < first + n and L[a % n]: run.append(a)
            elif run: groups.append(run); run = []
        off = np.zeros((n, 2)); up = np.zeros(n)
        for g in groups:
            at = np.array([t[a % n][[0, 2]] + (a // n) * (t[n] - t[0])[[0, 2]] for a in g]); q = np.arange(len(g))[:, None] * v; d = q + (at - q).mean(0) - at
            for a, x in zip(g, d): off[a % n] = x
            for i in range(1, 5):
                for a, x in ((g[0] - i, d[0]), (g[-1] + i, d[-1])):
                    if not L[a % n]:
                        off[a % n] += x * float(smooth(1 - i / 5))
                        if np.linalg.norm(x) > 0.01 * H: up[a % n] = max(up[a % n], 0.03 * H * np.sin(np.pi * i / 5))  # a foot that goes elsewhere is lifted
        if not still:
            y = t[:n, 1] - y0 + up; i_ = np.arange(n); dist = np.array([min(((k - a) % n if (k - a) % n < n - (k - a) % n else n - (k - a) % n) for a in i_[L]) for k in i_]); up += np.maximum(0, 0.032 * H * np.clip(dist / 3.0, 0, 1) - y) * ~L
        for k, G in enumerate(F):
            o = off[k % n]; worst = max(worst, float(np.linalg.norm(o)) / H); a = G[b.i[s + "Foot"]][:3, 3]; b.reach(G, s + "UpLeg", s + "Leg", s + "Foot", a + [o[0], up[k % n], o[1]], G[b.i[s + "Leg"]][:3, 3] - G[b.i[s + "UpLeg"]][:3, 3])
    return worst


def lift_steps(b, F):
    """A foot that travels over the ground in a strike is lifted for its step, so it steps and does not slide."""
    n = len(F); H = b.H; top = 0.0
    for s in ("Left", "Right"):
        t = sole(b, F, s); v = np.linalg.norm(np.diff(t, axis=0)[:, [0, 2]], axis=1) / H
        go = np.append(v > 0.010, False) | np.append(False, v > 0.010); y = t[:, 1] - t[:, 1].min(); up = np.zeros(n); a = 0
        while a < n:
            if not go[a]: a += 1; continue
            z = a
            while z + 1 < n and go[z + 1]: z += 1
            if z > a + 1: q = np.arange(a, z + 1); up[a : z + 1] = np.maximum(0, 0.05 * H * np.clip(np.sin(np.pi * (q - a) / (z - a)), 0, 1) ** 0.6 - y[a : z + 1])
            a = z + 1
        for k_, G in enumerate(F):
            if up[k_] > 0: a_ = G[b.i[s + "Foot"]][:3, 3]; b.reach(G, s + "UpLeg", s + "Leg", s + "Foot", a_ + Y * up[k_], G[b.i[s + "Leg"]][:3, 3] - G[b.i[s + "UpLeg"]][:3, 3] + 0.3 * facing(b, G) * H * 0.1); top = max(top, up[k_] / H)
    return float(top)


class Mount:
    """The mount at rest around its saddle point, in the rider's own units (`scale`: rider height over mount height as the game has them)."""

    def __init__(self, path, rider_h, ratio=0.834):
        m = D.load_mesh(path); n = [x.split(":")[-1] for x in m.bones]; s = np.linalg.inv(m.inverse_bind)[n.index("Saddle_Node")][:3, 3]; self.scale = rider_h / (ratio * m.height); self.P = (m.positions - s) * [1, 1, -1] * self.scale; self.fall = []
        z = np.arange(0.06, -0.42, -0.02) * rider_h / ratio; mid = np.abs(self.P[:, 0]) < 0.03 * rider_h; top = np.array([self.P[mid & (np.abs(self.P[:, 2] - q) < 0.02 * rider_h), 1].max(initial=-9) for q in z]); dip = np.array([min(top[: k + 1].max(), top[k:].max()) - top[k] for k in range(len(z))]); k = int(dip.argmax())
        self.seat = np.array([0, top[k], z[k]]) if dip[k] > 0.03 * rider_h else np.zeros(3)
        ld = m.joints[np.arange(len(self.P)), m.weights.argmax(1)]; trunk = np.isin(ld, [k for k, x in enumerate(n) if "pine" in x or x in ("Root", "Saddle_Node", "Pelvis")]); h_ = rider_h / ratio; q = self.P[trunk & (np.abs(self.P[:, 0]) > 0.10 * h_) & (np.abs(self.P[:, 2] - self.seat[2]) < 0.22 * h_)]; self.tread = None
        if len(q) and q[:, 1].min() < self.seat[1] - 0.33 * h_: t_ = q[q[:, 1] < q[:, 1].min() + 0.02 * h_]; self.tread = np.array([np.abs(t_[:, 0]).mean(), t_[:, 1].mean(), t_[:, 2].mean()]) - self.seat  # the irons, where the mount has any
        self.P = self.P - self.seat  # the hollow of the saddle, where there is one: some models have their saddle point ahead of it
        f = next(iter(sorted(Path(path).parent.glob("*_death.anim"))), None)
        if f is not None:  # where the saddle goes when the mount falls, in the rider's space: at rest the saddle point is the origin
            i, F_ = n.index("Saddle_Node"), F4; bind = np.linalg.inv(m.inverse_bind)[i]; W = [F_ @ (M_[i] @ bind) @ F_ for M_ in D.skinning_matrices(m, D.load_anim(f))]; w0 = F_ @ bind @ F_
            last = D.skin(m, D.skinning_matrices(m, D.load_anim(f))[-1]); self.fallen = (last * [1, 1, -1] - w0[:3, 3]) * self.scale - self.seat
            for x in W: T = np.eye(4); T[:3, :3] = rot(x) @ rot(w0).T; T[:3, 3] = (x[:3, 3] - w0[:3, 3]) * self.scale - self.seat + T[:3, :3] @ self.seat; self.fall.append(T)
    def flank(self, y, z, r):
        """Half the width of the barrel at height y and place z."""
        q = self.P[(np.abs(self.P[:, 1] - y) < r) & (np.abs(self.P[:, 2] - z) < r)]; return (float(np.percentile(q[:, 0], 97)), float(np.percentile(q[:, 0], 3))) if len(q) > 8 else (0.1, -0.1)


def sit(b, F, mount, spec):
    """The seat on the saddle, the legs down the flanks, both feet at one height as in stirrups."""
    H = b.H; ankle = b.pos("LeftFoot")[1] - b.P[b.flesh, 1].min(); ball = 0.6 * float(np.linalg.norm((b.pos("LeftToeBase") - b.pos("LeftFoot")) * [1, 0, 1])); seat = b.lead == b.i["Hips"]; bones = [b.i[x] for x in ("LeftUpLeg", "RightUpLeg")]; n = len(F)
    for k, G in enumerate(F):
        x = 2 * np.pi * spec.get("bob", 0) * k / (n - 1)
        if spec.get("lean") or spec.get("bob"): b.turn(G, b.i["Spine"], G[b.i["Spine"]][:3, 3].copy(), Ro.from_rotvec([np.radians(spec.get("lean", 0) + (spec.get("give", 3.0) * np.sin(x + 0.8) if spec.get("bob") else 0)), np.radians(spec.get("turn", 0) * np.sin(x / 2 if spec.get("bob") == 2 else x)), 0]).as_matrix())
        if spec.get("lean") or spec.get("bob"): b.turn(G, b.i["Neck"], G[b.i["Neck"]][:3, 3].copy(), Ro.from_rotvec([np.radians(-0.8 * spec.get("lean", 0) - (0.7 * spec.get("give", 3.0) * np.sin(x + 0.8) if spec.get("bob") else 0)), 0, 0]).as_matrix())  # his eyes stay on the way ahead
        P = b.skin(G); h = G[b.i["Hips"]][:3, 3]; low = max(np.percentile(P[seat, 1], 3), 0.5 * (G[bones[0]][1, 3] + G[bones[1]][1, 3]) - 0.065 * H); d = np.array([-h[0], -low - 0.012 * H + (spec.get("rise", 0.012) * H * (1 + np.sin(x)) * 0.5 if spec.get("bob") else 0), -h[2] - 0.01 * H])
        for q in range(len(G)): G[q] = G[q].copy(); G[q][:3, 3] += d
        for s, j in (("Left", 0), ("Right", 1)):
            knee, foot = G[b.i[s + "Leg"]][:3, 3], G[b.i[s + "Foot"]][:3, 3]; sign = 1 if G[b.i[s + "UpLeg"]][0, 3] > 0 else -1; y, z = -0.33 * H, 0.05 * H; w = mount.flank(y, z, 0.05 * H)[0 if sign > 0 else 1]; wk = mount.flank(-0.10 * H, 0.10 * H, 0.05 * H)[0 if sign > 0 else 1]
            hip = G[b.i[s + "UpLeg"]][:3, 3]; b.reach(G, s + "UpLeg", s + "Leg", s + "Foot", np.array([w + sign * 0.045 * H, y, z]), np.array([wk + sign * 0.05 * H, -0.10 * H, 0.30 * H]) - hip)
            if mount.tread is not None: tx, ty, tz = mount.tread; b.reach(G, s + "UpLeg", s + "Leg", s + "Foot", np.array([sign * tx, ty + ankle + 0.006 * H, tz - ball]), np.array([sign * 0.45, 0.0, 1.0]))
            if s == "Left" and "rein" in spec: b.reach(G, "LeftArm", "LeftForeArm", "LeftHand", np.array([0.02 * H, (0.13 + getattr(b, "rein_up", 0.0)) * H + 0.02 * H * np.sin(x), (0.20 + spec["rein"] * np.sin(x + 0.4)) * H]), np.array([0.7, -0.6, -0.3]))
            toe = unit(G[b.i[s + "ToeBase"]][:3, 3] - G[b.i[s + "Foot"]][:3, 3]); b.turn(G, b.i[s + "Foot"], G[b.i[s + "Foot"]][:3, 3].copy(), arc(toe, unit(Z + 0.18 * sign * np.array([1.0, 0, 0]) + 0.05 * Y - 0.25 * Y)))


def make(b, lib, role, spec, own_grip=False, mount=None):
    if "Shield" in b.i and spec.get("left_shield"): spec = {**spec, "left": spec["left_shield"]}
    if "Shield" not in b.i and spec.get("bare"): spec = {**spec, **spec["bare"]}
    if spec.get("thrown") and mount: spec = {**spec, "seconds": (len(mount.fall) + 11) / FPS}
    src = {p: lib[spec[p]] for p in ("body", "right", "left")}; T = spec.get("seconds") or src["body"].T; n = int(round(T * FPS)) + 1; H = b.H; note = {}
    first = lambda c: c.rest("Hips")[:3, 3]; lo, hi = spec.get("play", (0.0, 1.0)); S = np.linspace(0, 1, n)
    if spec.get("swing_back"): S = 0.5 - 0.5 * np.cos(2 * np.pi * S)  # there and back, so a part of a clip loops
    S = lo + (hi - lo) * S; frame = lambda x: pose(b, src, dict.fromkeys(("body", "right", "left"), x), first); F = [frame(x) for x in S]
    if spec.get("feet") is True:  # a walk or a run goes round: the library's last frame is one step before its first, not the same moment
        r_ = 1.0 + (1.0 / 24) / src["body"].T; f0, f1 = frame(0.0), frame(1.0); F = [frame(x) if x <= 1 else mix(b, f1, f0, (x - 1) / (r_ - 1)) for x in np.linspace(0, r_, n)]
    for _ in range(2 if spec.get("feet") is not True else 0):
        L = np.array([[rot(G[b.par[k]]).T @ rot(G[k]) if b.par[k] >= 0 else rot(G[k]) for k in range(len(G))] for G in F]); tr = np.einsum("fkij,fkij->fk", L[:-1], L[1:]); w = np.degrees(np.arccos(np.clip((tr - 1) / 2, -1, 1)))[:, b.flesh_bones].max(1)
        if w.max() <= TURN_CAP: break
        w = np.maximum(w, np.maximum(np.append(w[1:], 0), np.append(0, w[:-1])) * 0.8); at = np.concatenate([[0], np.cumsum(np.maximum(1, w / TURN_CAP))]); m = int(np.ceil(at[-1])) + 1; S = np.interp(np.linspace(0, at[-1], m), at, S); F = [frame(x) for x in S]; note["stretched_from"] = note.get("stretched_from", n)
    n = len(F)
    if spec.get("over"):  # a part of a clip does not end where it began: the last third comes back to the first frame, so the blow repeats without a jump
        t0 = int(n * 0.66); first_ = [np.linalg.inv(F[0][b.par[k]]) @ F[0][k] if b.par[k] >= 0 else F[0][k] for k in range(len(b.par))]
        for k in range(t0, n):
            w = float(smooth((k - t0) / (n - 1 - t0))); G = F[k]; new = [None] * len(G)
            for q in b.order:
                L = np.linalg.inv(G[b.par[q]]) @ G[q] if b.par[q] >= 0 else G[q]; M = np.eye(4); M[:3, :3] = slerp(rot(L), rot(first_[q]), w); M[:3, 3] = (1 - w) * L[:3, 3] + w * first_[q][:3, 3]; new[q] = new[b.par[q]] @ M if b.par[q] >= 0 else M
            F[k] = new
    hip = np.array([G[b.i["Hips"]][:3, 3] for G in F]); mean = hip.mean(0)
    if role != "death":  # in place: the clip's mean level place, the lunge stays
        for G in F:
            for k in range(len(G)): G[k] = G[k].copy(); G[k][:3, 3] -= [mean[0] - b.pos("Hips")[0], 0, mean[2] - b.pos("Hips")[2]]
    if spec.get("breathe"):  # a held guard breathes, else the clip is a still
        for k, G in enumerate(F): b.turn(G, b.i["Spine"], G[b.i["Spine"]][:3, 3].copy(), Ro.from_rotvec([spec["breathe"] * 2.4 * np.sin(2 * np.pi * k / (n - 1)), 0, 0]).as_matrix())
    if spec.get("hunch"):  # he makes himself small as he runs, his head stays up
        for k, G in enumerate(F): b.turn(G, b.i["Spine"], G[b.i["Spine"]][:3, 3].copy(), Ro.from_euler("x", spec["hunch"], degrees=True).as_matrix()); b.turn(G, b.i["Neck"], G[b.i["Neck"]][:3, 3].copy(), Ro.from_euler("x", -0.55 * spec["hunch"], degrees=True).as_matrix())
    if (spec.get("sway") or spec.get("breathe")) and not spec.get("seat"):  # the weight goes from leg to leg, the knees give a little, the feet stay
        big = 1.0 if spec.get("sway") else 0.45
        for k, G in enumerate(F):
            x = 2 * np.pi * k / (n - 1); feet = {q: G[b.i[q + "Foot"]][:3, 3].copy() for q in ("Left", "Right")}; mv = np.array([0.022 * big * np.sin(x), -0.007 * big * (1 - np.cos(2 * x)), 0]) * H
            for q in range(len(G)): G[q] = G[q].copy(); G[q][:3, 3] += mv
            for q, at in feet.items(): b.reach(G, q + "UpLeg", q + "Leg", q + "Foot", at, G[b.i[q + "Leg"]][:3, 3] - G[b.i[q + "UpLeg"]][:3, 3] + 0.02 * H * Z)
    if spec.get("sway"):  # the weight goes from one leg to the other: the chest turns and leans a little, the feet stay
        for k, G in enumerate(F):
            x = 2 * np.pi * k / (n - 1); b.turn(G, b.i["Spine"], G[b.i["Spine"]][:3, 3].copy(), Ro.from_euler("yz", [11.0 * np.sin(x), 2.6 * np.sin(x + 0.6)], degrees=True).as_matrix())
    if spec.get("look") or spec.get("chin"):  # the head: up from the ground, and in an idle a slow look to both sides
        for k, G in enumerate(F):
            x = 2 * np.pi * k / (n - 1); q = b.i["Head"]; b.turn(G, q, G[q][:3, 3].copy(), Ro.from_euler("yx", [spec.get("look", 0) * (0.7 * np.sin(x) + 0.3 * np.sin(2 * x)), -spec.get("chin", 8.0)], degrees=True).as_matrix())
    if spec.get("feet") == "step": note["step_lift_pct"] = round(100 * lift_steps(b, F), 2)
    elif spec.get("feet"):
        if spec["body"] == "walk": note["toes_raised_pct"] = round(100 * no_dip(b, F), 2)
        note["feet_moved_pct"] = round(100 * max(lock_feet(b, F, spec["feet"] == "still") for _ in range(3)), 2)  # three passes: the moved leg changes which frames stand
    if spec.get("sway_seat"):  # an idle in the saddle: the chest turns and he shifts his seat
        for k, G in enumerate(F): x = 2 * np.pi * k / (n - 1); b.turn(G, b.i["Spine"], G[b.i["Spine"]][:3, 3].copy(), Ro.from_euler("yz", [14.0 * np.sin(x), 3.0 * np.sin(x + 0.6)], degrees=True).as_matrix())
    if spec.get("bow"): return F, note
    if spec.get("seat"): sit(b, F, mount, spec)
    shield = "Shield" in b.i; fwd = hip[:, 2] - hip[:, 2].min(); lunge = fwd / max(fwd.max(), 1e-9); go = None
    if spec.get("over"): lunge = np.clip(lunge - np.linspace(lunge[0], lunge[-1], n), 0, None); lunge = lunge / max(lunge.max(), 1e-9)
    if spec.get("pulse"):  # no legs to lunge with: the blow has its own time, the chest goes into it
        x = np.linspace(0, 1, n); lunge = np.where(x < 0.45, smooth((x - 0.24) / 0.17), 1 - smooth((x - (0.60 if spec.get("charge") else 0.50)) / (0.32 if spec.get("charge") else 0.40)))  # a lance stays out a moment, so that the charge is seen
        for k, G in enumerate(F): b.turn(G, b.i["Spine"], G[b.i["Spine"]][:3, 3].copy(), Ro.from_euler("yx", [-20.0 + 44.0 * lunge[k], 2.0 + 12.0 * lunge[k]], degrees=True).as_matrix()); b.turn(G, b.i["Neck"], G[b.i["Neck"]][:3, 3].copy(), Ro.from_euler("yx", [16.0 - 38.0 * lunge[k], -4.0 - 12.0 * lunge[k]], degrees=True).as_matrix())  # his eyes stay on the enemy

    if spec.get("let_go"):
        y = hip[:, 1]; go = int(np.argmax(y < y[0] - 0.16 * (y[0] - y.min()))); note["let_go_frame"] = go
    if go is not None and shield and not b.strapped:  # the shield arm hangs steady until he lets go, then the clip's own arm takes over
        steady = {**src, "left": lib["polearm-idle"]}; chain = [b.i["Left" + x] for x in ARM]
        for k in range(min(n, go + 14)):
            H_ = pose(b, steady, {"body": S[k], "right": S[k], "left": 0.0}, first); w = float(smooth((k - go + 2) / 14)); G = F[k]; loc = {q: np.linalg.inv(G[b.par[q]]) @ G[q] for q in chain}
            for q in chain:
                M = loc[q].copy(); M[:3, :3] = slerp(rot(np.linalg.inv(H_[b.par[q]]) @ H_[q]), rot(M), w); old = G[q]; new = G[b.par[q]] @ M; T_ = new @ np.linalg.inv(old); st = [q]
                while st: x = st.pop(); G[x] = T_ @ G[x]; st += b.kids[x]
    if spec.get("over"):
        for k, G in enumerate(F): p = float(smooth(lunge[k])); b.turn(G, b.i["Spine"], G[b.i["Spine"]][:3, 3].copy(), Ro.from_euler("yx", [-14.0 + 34.0 * p, 5.0 * p - 3.0], degrees=True).as_matrix())
    if role == "defend" and not spec.get("seat"): plant_feet(b, F)
    if shield and b.strapped:
        for k, G in enumerate(F): f = facing(b, G); shield_arm(b, G, f, np.cross(Y, f), (0.50 if role == "defend" else 0.25) if spec.get("seat") else 0.0 if spec.get("side_shield") else 0.55 if spec.get("over") else 0.85, 1.0 if go is None or k < go else 1 - float(smooth((k - go + 1) / 14)))
    base = [[g.copy() for g in G] for G in F]

    def arm(k, G, out, yaw, drop_by=0.0):
        """The weapon in frame k with the hand `out` heights further from the body and the shaft turned `yaw` degrees outward."""
        f = facing(b, G); side = np.cross(Y, f); y_ = np.radians(yaw + spec.get("aside", 0.0)); turned = f * np.cos(y_) - side * np.sin(y_); bend = -Y - 0.8 * side - 0.4 * f; ease = 1.0 if go is None or k < go else max(0.0, 1 - (k - go + 1) / 15)
        if ease == 0: return
        if spec.get("port"): s0 = G[b.i["RightArm"]][:3, 3]; b.reach(G, "RightArm", "RightForeArm", "RightHand", s0 + H * (spec["port"][0] * f + spec["port"][1] * Y + side * (spec["port"][2] - out)), -side - 0.6 * Y - 0.3 * f)
        if spec.get("swing"): b.turn(G, b.i["RightArm"], G[b.i["RightArm"]][:3, 3].copy(), Ro.from_rotvec(side * np.radians(-spec["swing"] * np.sin(2 * np.pi * k / (n - 1)))).as_matrix())
        if spec.get("held"):  # a swung weapon points where the clip's own hand points it: forward in the clip's rest pose
            c = src["right"]; W = c.at(S[k]); q = c.ix("RightHand"); z0 = unit(np.cross((c.rest("LeftUpLeg")[:3, 3] - c.rest("RightUpLeg")[:3, 3]) * [1, 0, 1], Y)); B = np.stack([np.cross(Y, Z), Y, Z], 1) @ np.stack([np.cross(Y, z0), Y, z0], 1).T
            d, grip = unit(B @ rot(W[q]) @ rot(c.R0[q]).T @ z0), b.own_grip
            if out: h = G[b.i["RightHand"]][:3, 3]; b.reach(G, "RightArm", "RightForeArm", "RightHand", h - side * out * H, G[b.i["RightForeArm"]][:3, 3] - G[b.i["RightArm"]][:3, 3])
        elif spec.get("over"):  # over the shoulder: seen from every side, clear of hip and shield
            p = float(smooth(lunge[k] if not spec.get("two") else (lunge[k] - TWO_LATE) / (0.96 - TWO_LATE))); s0 = G[b.i["RightArm"]][:3, 3]; q = (1 - p) * np.array(OVER_BACK if not spec.get("two") else TWO_UP) + p * np.array(TWO_DOWN if spec.get("two") else OVER_OUT if spec["over"] == "thrust" else (spec["down"] if spec.get("down") else (0.36, -0.06, 0.04) if shield else (0.36, -0.10, -0.10))); q[1] += (OVER_TOP if not spec.get("two") else TWO_LIFT) * np.sin(np.pi * p); q[2] += out - (TWO_MID[1] * np.sin(np.pi * p) if spec.get("two") else 0.0); q[0] += TWO_MID[0] * np.sin(np.pi * p) if spec.get("two") else 0.0  # two hands: the haft comes through in front of the chest
            for x in ("RightArm", "RightForeArm", "RightHand"):  # led from an arm held out to the side, never more than a quarter turn from any point of the blow
                j = b.i[x]; G[j] = G[b.par[j]] @ b.ib[b.par[j]] @ b.rest[j]
                for c_ in b.kids[j]: G[c_] = G[j] @ b.ib[j] @ b.rest[c_]
            c0 = chest_out(b, G, side) if spec["over"] == "thrust" else unit(0.75 * Y + 0.5 * f - 0.35 * side); b.turn(G, b.i["RightArm"], G[b.i["RightArm"]][:3, 3].copy(), arc(G[b.i["RightForeArm"]][:3, 3] - G[b.i["RightArm"]][:3, 3], c0)); b.turn(G, b.i["RightForeArm"], G[b.i["RightForeArm"]][:3, 3].copy(), arc(G[b.i["RightHand"]][:3, 3] - G[b.i["RightForeArm"]][:3, 3], c0))
            b.reach(G, "RightArm", "RightForeArm", "RightHand", s0 + H * (f * q[0] + Y * (q[1] + drop_by) - side * q[2]), -side + (0.35 if not spec.get("two") else -0.7) * Y - 0.3 * f)
            a = np.radians(-4.0 - 8.0 * p) if spec["over"] == "thrust" else np.radians((118.0 if not spec.get("two") else 124.0) - (148.0 if not spec.get("two") else 138.0) * p ** 1.3)
            if spec["over"] == "chop": z_ = np.radians(34.0 - 50.0 * p) if shield or spec.get("seat") else np.radians(-38.0 + 48.0 * p) if not spec.get("two") else np.radians(34.0 - TWO_ACROSS * float(smooth(p * 1.4))); turned = f * np.cos(z_) + side * np.sin(z_)  # from his own side down across the body, so the blow is seen from the front too
            d, grip = unit(turned * np.cos(a) + Y * np.sin(a)), 0.44
        elif spec.get("charge"):
            p = float(lunge[k]); down = float(smooth(p * 1.7)); s0 = G[b.i["RightArm"]][:3, 3]; q = (1 - p) * np.array([-0.17, -0.17, 0.10]) + p * np.array([0.33, -0.10, 0.07])
            b.reach(G, "RightArm", "RightForeArm", "RightHand", s0 + H * (f * q[0] + Y * (q[1] - drop_by) - side * (q[2] + out)), -side - 0.5 * Y - 0.6 * f); a = np.radians(12.0 - 19.0 * down); d = unit(turned * np.cos(a) + Y * np.sin(a)); grip = GRIP_THRUST
        elif spec.get("thrust"):
            p = float(smooth(lunge[k])); s0 = G[b.i["RightArm"]][:3, 3]
            b.reach(G, "RightArm", "RightForeArm", "RightHand", s0 + H * (f * ((0.02 if spec.get("couch") else THRUST_BACK) + (THRUST_OUT - (0.02 if spec.get("couch") else THRUST_BACK)) * p) - Y * (THRUST_DROP + (0.10 if spec.get("couch") else 0) + drop_by) - side * (THRUST_SIDE + (0.05 if spec.get("couch") else 0) + out)), bend); d, grip = unit(turned - 0.06 * Y), GRIP_THRUST
        else:
            if spec.get("beside"): x = np.array(spec["beside"], float) + spec.get("parry", 0.0) * np.sin(4 * np.pi * k / (n - 1)) * np.array([0.3, 1.0, 0.0]); s0 = G[b.i["RightArm"]][:3, 3]; b.reach(G, "RightArm", "RightForeArm", "RightHand", s0 + H * (x[0] * f + x[1] * Y - side * x[2]), -0.6 * side - 0.3 * Y - f)
            if spec.get("low_hand"): s0 = G[b.i["RightArm"]][:3, 3]; b.reach(G, "RightArm", "RightForeArm", "RightHand", s0 + H * (0.10 * f - 0.20 * Y - side * 0.09), -side - 0.5 * Y - 0.6 * f)
            if out: h = G[b.i["RightHand"]][:3, 3]; e = G[b.i["RightForeArm"]][:3, 3] - G[b.i["RightArm"]][:3, 3]; b.reach(G, "RightArm", "RightForeArm", "RightHand", h - side * out * ease * H, e - 0.3 * side * H * 0.1)
            if "level" in spec: a = np.radians(spec["level"]); d, grip = unit(turned * np.cos(a) + Y * np.sin(a)), GRIP_THRUST + 0.08
            else:
                a = np.radians(spec["carry"]); d, grip = unit(Y * np.cos(a) + f * np.sin(a) - side * np.sin(np.radians(yaw)) * 0.8), GRIP_CARRY
                if spec.get("feet") and "grip" not in spec: grip = float(np.clip((G[b.i["RightHand"]][1, 3] - b.P[b.flesh, 1].min() - 0.075 * H) / (max(d[1], 0.3) * b.shaft[2]), 0.16, grip))  # as he walks the butt stays clear of his feet
                if spec.get("plant"): low = min(G[b.i[x]][1, 3] - b.rest[b.i[x]][1, 3] for x in ("LeftToeBase", "RightToeBase")) + b.P[:, 1].min(); grip = float(np.clip((G[b.i["RightHand"]][1, 3] - low - 0.004 * H) / (d[1] * b.shaft[2]), 0.25, 0.75))  # the butt stands on the ground
        if spec.get("two") and b.inward: s1 = G[b.i["RightHand"]][:3, 3]; b.reach(G, "RightArm", "RightForeArm", "RightHand", s1 + side * b.inward * H, -side - 0.6 * Y - 0.3 * f)
        hold_weapon(b, G, d, GRIP_TWO[0] if spec.get("two") else b.own_grip if own_grip else spec.get("grip", grip), ease, "blade" if spec.get("over") == "chop" else bool(spec.get("thrust") or spec.get("over")), turned if spec.get("over") == "chop" else f)
        if shield and not b.strapped: hold_shield(b, G, (0.55 * f + side) if spec.get("side_shield") else f)
        if spec.get("two") and ease == 1:  # the other FIST closes on the haft where its arm can bring it, as near its own grip as it can
            M = G[b.i["Weapon"]] @ b.ib[b.i["Weapon"]]; butt, ax, L = b.shaft; k_ = b.i["LeftHand"]; at = lambda q: M[:3, :3] @ (butt + ax * q * L) + M[:3, 3]; dl = unit(M[:3, :3] @ ax); keep = [g.copy() for g in G]; best = None
            for q in np.arange(GRIP_TWO[1], GRIP_TWO[0] - 0.09, 0.03):
                for x in range(len(G)): G[x] = keep[x].copy()
                goal = at(q); wrist = goal
                for _ in range(4):
                    b.reach(G, "LeftArm", "LeftForeArm", "LeftHand", wrist, side * 0.8 - Y * 0.6 - 0.2 * f); now = rot(G[b.i["LeftForeArm"]]) @ rot(b.rest[b.i["LeftForeArm"]]).T; fist = unit(b.fist_left); way = b.left_way or (1 if (now @ fist) @ dl > 0 else -1); af_ = unit(G[k_][:3, 3] - G[b.i["LeftForeArm"]][:3, 3]); Q_, x_ = rolled(af_, now @ fist, dl * way); b.turn(G, b.i["LeftForeArm"], G[b.i["LeftForeArm"]][:3, 3].copy(), Ro.from_rotvec(af_ * 0.6 * x_).as_matrix()); Rl = arc(Q_ @ now @ fist, dl * way) @ Q_ @ now; G[k_][:3, :3] = Rl @ rot(b.rest[k_]); got = G[k_][:3, 3] + Rl @ b.palm_left; wrist = wrist + (goal - got) * 0.9
                gap = float(np.linalg.norm(got - goal)) / H
                if best is None or gap < best[0] - 0.004: best = (gap, [g.copy() for g in G], way)
                if gap < 0.008: break
            for x in range(len(G)): G[x] = best[1][x]
            if best[0] > 0.002:  # the last bit the haft gives: it leans in the right fist until it runs through the left one
                rm = (G[b.i["RightHand"]] @ b.ib[b.i["RightHand"]] @ np.append(b.middle, 1))[:3] if b.tight else at(GRIP_TWO[0]); lm = G[k_][:3, 3] + rot(G[k_]) @ rot(b.rest[k_]).T @ b.palm_left; v_ = Ro.from_matrix(arc(dl * np.sign(dl @ (lm - rm)), unit(lm - rm))).as_rotvec(); a_ = np.linalg.norm(v_); t_ = min(a_, np.radians(9.0)); b.turn(G, b.i["Weapon"], rm, Ro.from_rotvec(v_ * (t_ / max(a_, 1e-9))).as_matrix()); best = (best[0] * (1 - t_ / max(a_, 1e-9)), *best[1:])
            b.left_way = b.left_way or best[2]; b.left_gap = max(b.left_gap, best[0])

    b.inward, b.left_way = 0.0, 0
    if spec.get("two"):  # the main hand comes in front of the chest only as far as the other arm needs it
        tries = []
        for x in (0.0, 0.03, 0.06, 0.09):
            b.inward, b.left_gap, b.left_way, b.way = x, 0.0, 0, 1
            for k in range(0, n, max(1, n // 12)): arm(k, [g.copy() for g in base[k]], 0.0, 0.0)
            tries.append((b.left_gap, x))
            if b.left_gap < 0.012: break
        b.inward = min(tries, key=lambda t: t[0] + 0.05 * t[1])[1]; b.left_way = 0
    b.way = 1; turn_ = {}
    for w_ in (1, -1):
        b.way, b.bend = w_, 0.0
        for k in range(0, n if go is None else go, 2): arm(k, [g.copy() for g in base[k]], 0.0, 0.0)
        turn_[w_] = b.bend
    b.way = 1 if turn_[1] <= max(100.0, turn_[-1]) or (b.tight and b.edge is not None and not spec.get("two")) else -1; note["fist"] = "turned" if b.way < 0 else "as modelled"
    out, yaw, low, note["shaft_in_body_pct"] = clear_shaft(b, base, arm, go, (0.0, 0.05, 0.10, 0.15) if spec.get("thrust") else (0.0, 0.03, 0.06, 0.09) if spec.get("over") else (0.0, -0.04, -0.08, -0.12) if spec.get("seat") else (0.0,))
    b.left_gap = 0.0
    note["hand_out_pct"], note["shaft_out_deg"], note["hand_down_pct"] = round(100 * out, 1), yaw, round(100 * low, 1)
    for k, G in enumerate(F):
        arm(k, G, out, yaw, low); f = facing(b, G); side = np.cross(Y, f)  # his left
        if shield and not b.strapped: hold_shield(b, G, (0.55 * f + side) if spec.get("side_shield") else f)
    if spec.get("search"):  # on guard he looks over the field, the weapon goes with him
        for k, G in enumerate(F): b.turn(G, b.i["Spine"], G[b.i["Spine"]][:3, 3].copy(), Ro.from_euler("y", (spec["search"] * (0.5 - 0.5 * np.cos(2 * np.pi * k / (n - 1))) if spec.get("seat") else spec["search"] * np.sin(2 * np.pi * k / (n - 1))), degrees=True).as_matrix())
    if b.tight: note["wrist_lean_deg"], note["wrist_deg"] = round(getattr(b, "lean", 0.0)), round(getattr(b, "wrist", 0.0)); b.lean = b.wrist = 0.0
    if spec.get("two"): note["second_hand_off_pct"], note["hands_in_pct"] = round(100 * b.left_gap, 2), round(100 * b.inward)
    if spec.get("thrown"): thrown(b, F, mount, pose(b, {q: lib[spec["thrown"]] for q in src}, dict.fromkeys(src, 1.0), first), note)
    if spec.get("seat"):
        for G in F:
            for q in range(len(G)): G[q] = G[q].copy(); G[q][:3, 3] += mount.seat
    if role == "death" and not spec.get("seat"): note["legs_laid_deg"] = lay_legs(b, F)
    if not spec.get("seat"): go = ground(b, F, go, note, spec.get("feet") is True)
    if go is not None: drop(b, F, go)
    return F, note


def thrown(b, F, mount, lying, note):
    """The mount falls to its side and throws him: hit, he sways, leaves the saddle as it tips, and comes to lie beyond the mount's back. He is moved in
    the world and written in the saddle's own space, since the game hangs him on it."""
    H, n = b.H, len(F); T = mount.fall + [mount.fall[-1]] * n; floor = float(mount.P[:, 1].min()); roll = np.array([np.degrees(np.arccos(np.clip(T[k][1, 1], -1, 1))) for k in range(n)]); end = T[n - 1]; s = float(np.sign(end[0, 3] - T[0][0, 3]) or 1.0)
    off = int(np.argmax(roll > 14.0)); fly = 22; down = min(off + fly, n - 6)
    for k, G in enumerate(F):  # the blow: back, then limp over the neck
        x = k / max(off, 1); a = -11.0 * np.sin(np.pi * min(1.0, x * 1.4)) * (x < 0.72) + 24.0 * float(smooth((x - 0.55) / 0.6)); b.turn(G, b.i["Spine"], G[b.i["Spine"]][:3, 3].copy(), Ro.from_euler("x", a, degrees=True).as_matrix()); b.turn(G, b.i["Neck"], G[b.i["Neck"]][:3, 3].copy(), Ro.from_euler("x", 0.6 * a, degrees=True).as_matrix())
        if "RightHand" in b.i and a < 0: b.turn(G, b.i["RightHand"], G[b.i["RightHand"]][:3, 3].copy(), Ro.from_euler("x", -a, degrees=True).as_matrix())  # the wrist gives, the lance stays upright beside his leg
        for q in range(len(G)): G[q] = T[k] @ G[q]
        for q in range(len(G)): G[q] = G[q].copy(); G[q][1, 3] -= floor
    L = [g.copy() for g in lying]; note["legs_laid_deg"] = lay_legs(b, [[g.copy() for g in F[0]], L]); ya = Ro.from_euler("y", -s * 28.0, degrees=True).as_matrix(); b.turn(L, 0, L[0][:3, 3].copy(), ya); P = b.skin(L); f = P[b.flesh]; z0, z1 = np.percentile(f[:, 2] - f[:, 2].mean() + end[2, 3], [1, 99]); Q = mount.fallen; back = float((s * Q[(Q[:, 2] > z0 - 0.12 * H) & (Q[:, 2] < z1 + 0.12 * H), 0]).max()); lane = 0.14 * H if (b.lead == b.i["Weapon"]).any() else 0.05 * H; d = np.array([s * (back + lane) - (f[:, 0].min() if s > 0 else f[:, 0].max()), -f[:, 1].min(), end[2, 3] - f[:, 2].mean()])  # beyond the mount's back, with room for what he held between them
    for q in range(len(L)): L[q][:3, 3] += d
    right = "Weapon" in b.i and (b.lead == b.i["Weapon"]).any(); hip = b.i["Hips"]; start = [g.copy() for g in F[off]]
    for k in range(off, n):
        u = min(1.0, (k - off) / (down - off)); seat = F[k] if k < off + 5 else None; A = [g.copy() for g in start]; G = mix(b, A, L, float(smooth(u))); h0, h1 = start[hip][:3, 3], L[hip][:3, 3]; p = h0 + (h1 - h0) * float(smooth(u)); p[1] = h0[1] + (h1[1] - h0[1]) * u * u + 0.05 * H * np.sin(np.pi * u) * (1 - u); m = p - G[hip][:3, 3]
        for q in range(len(G)): G[q] = G[q].copy(); G[q][:3, 3] += m
        low = b.skin(G)[b.flesh, 1].min()
        if low < 0:
            for q in range(len(G)): G[q][1, 3] -= low
        for q in range(len(G)): F[k][q] = G[q]
        if right and k < off + 1: hd = b.i["RightHand"]; w_ = b.i["Weapon"]; F[k][w_] = G[hd] @ np.linalg.inv(start[hd]) @ start[w_]  # it goes with his hand until he is off the mount
    b.drop_to = np.array([s, 0, 0]); go = off + 1 if right else off + 2; b.drop_steps = 17 if right else None; b.drop_at = np.array([s * (back + 0.5 * lane), 0, end[2, 3] + 0.1 * H]) if right else None; note["let_go_frame"] = go; drop(b, F, go); b.drop_to = b.drop_at = b.drop_steps = None; note["thrown_frame"] = off; note["on_ground_frame"] = down
    for k, G in enumerate(F):
        M = np.linalg.inv(T[k])
        for q in range(len(G)): G[q][1, 3] += floor; G[q] = M @ G[q]


def clear_of_mount(b, lib, role, spec, own_grip, mount, path):
    """A rider's shield hangs over the neck of his mount. The arm that bears it goes up and out by the least that keeps the plate off the neck, the same
    for the whole clip. What he holds in the right hand is kept clear of the mount by clear_shaft."""
    b.under = None
    if not spec.get("seat"): return make(b, lib, role, spec, own_grip, mount)
    import check_unit as CU
    horse = CU.Mount(Path(path).parent, b.mesh); q = b.i.get("Shield"); T = np.array(horse.h.triangles); held = {}
    def neck(k):  # the mount in frame k, in the space the clip is made in
        if k not in held: S = horse.carry(role, np.eye(4)[None, None].repeat(k + 1, 0))[k][0]; held[k] = (((horse.skin(role, k) - S[:3, 3]) @ S[:3, :3]) * [1, 1, -1])[T]
        return held[k]
    b.under = lambda k: neck(int(k)) - mount.seat
    if q is None or not (b.lead == q).any() or not getattr(b, "strapped", False):  # the free hand on the reins lies over the neck, not in it
        best = None; mine = b.lead == b.i["LeftHand"]
        for up in (0.0, 0.03, 0.06, 0.09, 0.12):
            b.rein_up = up; F, note = make(b, lib, role, spec, own_grip, mount); go = note.get("thrown_frame") or len(F); h_, f_ = b.i["LeftHand"], b.i["LeftForeArm"]; ax0 = rot(b.rest[h_]).T @ unit(b.rest[h_][:3, 3] - b.rest[f_][:3, 3])
            for G in F[:go]:  # the free wrist gives before it bends further than a wrist does
                u, v = rot(G[h_]) @ ax0, unit(G[h_][:3, 3] - G[f_][:3, 3]); w_ = np.arccos(np.clip(u @ v, -1, 1)); t_ = w_ - np.radians(68.0)
                if t_ > 0: b.turn(G, h_, G[h_][:3, 3].copy(), Ro.from_rotvec(unit(np.cross(u, v)) * t_).as_matrix())
            c = max(float(CU.cc.points_inside_mesh(b.skin(F[k])[mine][::3], neck(int(k))).mean()) for k in np.linspace(0, go - 1, 16).astype(int))
            if best is None or c < best[0]: best = (c, F, note, up)
            if c < 0.015: break
        b.rein_up = 0.0; best[2]["rein_hand_up"], best[2]["rein_hand_in_mount_pct"] = best[3], round(100 * best[0], 1); return best[1], best[2]
    pts = b.P[b.lead == q]; pts = pts[:: max(1, len(pts) // 500)]
    def cut(F, note, more=np.zeros(3)):
        go = note.get("thrown_frame") or len(F); worst = 0.0
        for k in np.unique(np.linspace(0, go - 1, 7).astype(int)): M = F[k][q] @ b.ib[q]; worst = max(worst, float(CU.cc.points_inside_mesh(pts @ M[:3, :3].T + M[:3, 3] + more, neck(k)).mean()))
        return worst
    b.arm_shift = (0, 0, 0); F, note = make(b, lib, role, spec, own_grip, mount); best = (cut(F, note), F, note, (0, 0, 0)); first = best
    tries = sorted(((x_, y_, z_) for x_ in (0, 0.05, 0.10) for y_ in (0, 0.03, 0.06, 0.09, 0.12) for z_ in (0, -0.05, -0.10, -0.15)), key=lambda v: v[0] + 1.7 * v[1] + 0.8 * abs(v[2]))[1:]; made = 0
    for shift in tries if best[0] >= 0.004 else ():  # the plate goes about as far as the hand: only a place that promises to be free is really made
        if cut(first[1], first[2], np.array(shift) @ b.arm_axes * b.H) >= 0.004: continue
        b.arm_shift = shift; F, note = make(b, lib, role, spec, own_grip, mount); c = cut(F, note); made += 1
        if c < best[0]: best = (c, F, note, shift)
        if best[0] < 0.004 or made == 5: break
    b.arm_shift = (0, 0, 0); c, F, note, shift = best; note["shield_arm_moved"], note["shield_in_mount_pct"] = shift, round(100 * c, 1); return F, note


def chest_out(b, G, side): return unit(-side + 0.45 * Y)


def fastest(b, F):
    L = np.array([[rot(G[b.par[k]]).T @ rot(G[k]) if b.par[k] >= 0 else rot(G[k]) for k in range(len(G))] for G in F]); tr = np.einsum("fkij,fkij->fk", L[:-1], L[1:]); return np.degrees(np.arccos(np.clip((tr - 1) / 2, -1, 1)))[:, b.flesh_bones].max(1)


def mix(b, A, Z_, u):
    """The pose between two poses: every joint on its own parent, a prop in the world."""
    G = [None] * len(A)
    for k in b.order:
        if b.names[k] in ("String", "Arrow") and np.linalg.norm(Z_[k][:3, 3] - A[k][:3, 3]) > 0.10 * b.H: G[k] = (A[k] if u < 0.5 else Z_[k]).copy(); continue  # a string snaps and an arrow flies: nothing lies between
        held = b.tight and k in b.props and b.names[k] != "String" and b.names[k] != "Arrow" and not (b.names[k] == "Shield" and "String" not in b.i and not getattr(b, "strapped", False)) and all(np.linalg.norm((Q[k] @ b.ib[k] @ np.append(b.pos(b.names[b.par[k]]), 1) - Q[b.par[k]][:, 3])[:3]) < 0.75 * b.H for Q in (A, Z_)) and np.linalg.norm((np.linalg.inv(A[b.par[k]]) @ A[k] - np.linalg.inv(Z_[b.par[k]]) @ Z_[k])[:3, 3]) < 0.05 * b.H  # what a fist holds goes with the fist, also between two frames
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


def clear_shaft(b, base, arm, go, lows):
    """The smallest shift of the weapon hand, the same for the whole clip so nothing shakes, that keeps the shaft out of body and shield."""
    import clip_check as cc
    last = len(base) if go is None else go; ks = np.arange(0, last, 2) if last <= 64 else np.unique(np.linspace(0, last - 1, 32).round().astype(int)); w = np.where(b.lead == b.i["Weapon"])[0]; w = w[:: max(1, len(w) // 90)]; tri = b.mesh.triangles[b.flesh[b.mesh.triangles].all(1)]; best = None
    butt, ax, L = b.shaft; line = butt + ax * np.linspace(0, L, 120)[:, None]
    tries = sorted(((o, y, q) for o in (0, 0.02, 0.04, 0.06, 0.08, 0.10, 0.12) for y in (0, 5, 10, 16) for q in lows), key=lambda t: t[0] * 100 + t[1] * 0.5 + abs(t[2]) * 60)
    for out, yaw, low in tries:
        worst = 0.0; b.left_gap = 0.0
        for k in ks:
            G = [g.copy() for g in base[k]]; arm(k, G, out, yaw, low); cross = 0.0
            if "Shield" in b.i:
                M = G[b.i["Shield"]] @ b.ib[b.i["Shield"]]; N = G[b.i["Weapon"]] @ b.ib[b.i["Weapon"]]; q = line @ N[:3, :3].T + N[:3, 3] - (M[:3, :3] @ b.sc + M[:3, 3]); n = M[:3, :3] @ b.sn; z = q @ n; r = np.linalg.norm(q - z[:, None] * n, axis=1); cross = float(((np.abs(z) < 0.012 * b.H) & (r < b.sr + 0.012 * b.H)).any())
            worst = max(worst, 0.2 * cross, 3.0 * max(0.0, b.left_gap - 0.012))
            if best is not None and worst >= best[0]: break
            P = b.skin(G); N_ = G[b.i["Weapon"]] @ b.ib[b.i["Weapon"]]; q = np.vstack([P[w], line[::2] @ N_[:3, :3].T + N_[:3, 3]]); q = q[(np.linalg.norm(q - ((G[b.i["RightHand"]] @ b.ib[b.i["RightHand"]] @ np.append(b.middle, 1))[:3] if b.tight else G[b.i["RightHand"]][:3, 3]), axis=1) > (0.055 if b.tight else 0.11) * b.H) & (np.linalg.norm(q - np.median(P[b.lead == b.i["LeftHand"]], 0), axis=1) > 0.055 * b.H)]; worst = max(worst, 0.2 * cross + float(np.mean(cc.points_inside_mesh(q, P[tri]))))
            if getattr(b, "under", None) is not None:  # and out of the mount, the hand too
                near = b.under(k); hand = P[b.lead == b.i["RightHand"]][::4]; worst = max(worst, float(np.mean(cc.points_inside_mesh(q[::2], near))), 0.5 * float(np.mean(cc.points_inside_mesh(hand, near))))
            if best is not None and worst >= best[0]: break
        if best is None or worst < best[0]: best = (worst, out, yaw, low)
        if best[0] <= 0.02: break
    return best[1], best[2], best[3], round(100 * best[0], 1)


def ground(b, F, go, note, gait=False):
    """Each frame stands on its lowest flesh. What is held never goes under that ground."""
    def slide(M, q):
        """What stands upright slides through the fist along its own length, not sideways out of it."""
        a = unit((M @ b.ib[q])[:3, :3] @ b.shaft[1]) if b.names[q] == "Weapon" and getattr(b, "shaft", None) else Y; return a / a[1] if abs(a[1]) > 0.45 else Y
    role_let = go is not None; up_max = 0.0; stand = float(np.percentile([b.skin(G)[b.flesh, 1].min() for G in F], 25)) if gait else None  # in a run he leaves the ground for a moment and is not pulled down
    for k, G in enumerate(F):
        P = b.skin(G); low = P[b.flesh, 1].min(); low = low if stand is None else min(low, stand)
        if role_let and note.get("legs_laid_deg", -1) >= 0 and k >= go: low += 0.009 * b.H * float(smooth((k - go) / max(1.0, 0.6 * (len(F) - go))))  # a dead man's weight presses hem and pouches into the ground
        for q in range(len(G)): G[q][1, 3] -= low
        for q in b.props:
            up = low - P[b.lead == q, 1].min()
            if up > 0.008 * b.H and role_let and go is not None and 0 < go - k <= 12: go = note["let_go_frame"] = k  # its end meets the ground: he lets go now, it is not pushed through his fist
            if up > 0 and (go is None or k < go): G[q] = G[q].copy(); G[q][:3, 3] += slide(G[q], q) * up; up_max = max(up_max, up / b.H)
    note["held_lifted_pct"] = round(100 * float(up_max), 2); return go


def drop(b, F, go):
    """Weapon and shield leave the hands at frame `go`, fall in the time of a fall and lie flat beside where the body comes to rest."""
    H = b.H; end = b.skin(F[-1])[b.flesh]; c = end.mean(0); fl = end[:, [0, 2]] - c[[0, 2]]; long2 = np.linalg.svd(fl, full_matrices=False)[2][0]; lon = np.array([long2[0], 0, long2[1]]); lat = np.cross(Y, lon); n = len(F); steps = getattr(b, "drop_steps", None) or max(8, int(round(DROP_SECONDS * FPS)))
    for name in ("Weapon", "Shield"):
        if name not in b.i: continue
        if not (b.lead == b.i[name]).any(): continue
        q = b.i[name]; M0 = F[go - 1][q] @ b.ib[q]; pts = b.P[b.lead == q]; R0 = M0[:3, :3]; p0 = R0 @ pts.mean(0) + M0[:3, 3]; flat = b.shaft[1] if name == "Weapon" else b.sn
        want = unit((R0 @ flat) * [1, 0, 1]) if name == "Weapon" else Y; want = unit(lon * (np.sign(want @ lon) or 1.0)) if name == "Weapon" and getattr(b, "drop_at", None) is None else Z * (np.sign(want @ Z) or 1.0) if name == "Weapon" else want
        R1 = arc(R0 @ flat, want) @ R0; w = pts - pts.mean(0)
        if name == "Weapon":  # an axe does not stay on its edge: it rolls over until its middle lies low
            low = lambda R: -float((w @ R.T)[:, 1].min()); turns = [(low(Ro.from_rotvec(want * np.radians(d_)).as_matrix() @ R1), abs(d_), d_) for d_ in range(-90, 91, 5)]; best_ = min(x[0] for x in turns)
            if low(R1) > best_ + 0.03 * b.H: R1 = Ro.from_rotvec(want * np.radians(min((x for x in turns if x[0] < best_ + 0.004 * b.H), key=lambda x: x[1])[2])).as_matrix() @ R1
        L = w @ R1.T; plate = (pts - b.sc) @ b.sn > -0.012 * b.H if name == "Shield" and getattr(b, "strapped", False) else np.ones(len(pts), bool); s = float(np.sign((p0 - c) @ lat) or 1.0) if getattr(b, "drop_to", None) is None else float(np.sign(b.drop_to @ lat) or 1.0); reach = np.abs(fl @ np.array([lat[0], lat[2]])).max() + np.abs(L @ lat).max() + 0.02 * H
        p1 = c + lat * s * reach + lon * float(np.clip((p0 - c) @ lon, -0.3 * H, 0.3 * H)) if getattr(b, "drop_at", None) is None else b.drop_at.copy(); p1[1] = -L[plate, 1].min() + 0.004 * H
        for k in range(go, n):
            x = min(1.0, (k - go + 1) / steps); h = x * x if getattr(b, "drop_steps", None) is None else 0.45 * x + 0.55 * x * x; R = slerp(R0, R1, float(smooth(x)) if getattr(b, "drop_steps", None) is None else float(np.sin(0.5 * np.pi * x))); y_ = 1 - (1 - x) ** 2.4 if getattr(b, "drop_steps", None) is None else smooth(x); p = p0 + (p1 - p0) * [y_, 0, y_]; p[1] = p0[1] + (p1[1] - p0[1]) * h; low = (w[plate] @ R.T)[:, 1].min(); p[1] = max(p[1], -low + 0.002 * H)
            M = np.eye(4); M[:3, :3] = R; M[:3, 3] = p - R @ pts.mean(0); F[k][q] = M @ b.rest[q]


def write(b, F, path):
    m = b.mesh; n = len(F); ch = {x: {"t": np.zeros((n, 3)), "q": np.zeros((n, 4)), "s": np.ones(n)} for x in m.bones}
    for k, G in enumerate(F):
        W = [b.F @ g @ b.F for g in G]
        for i, x in enumerate(m.bones):
            L = W[i] if b.par[i] < 0 else np.linalg.inv(W[b.par[i]]) @ W[i]; q = Ro.from_matrix(rot(L)).as_quat(); ch[x]["t"][k] = L[:3, 3]; ch[x]["q"][k] = -q if k and q @ ch[x]["q"][k - 1] < 0 else q
    death_pick.write_anim(path, D.Animation(FPS, n, ch), m.bones)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("mesh", type=Path); ap.add_argument("--class", dest="cls", required=True, choices=sorted(CLASSES)); ap.add_argument("--clips", type=Path, required=True); ap.add_argument("--out", type=Path, required=True); ap.add_argument("--stem", required=True); ap.add_argument("--roles", nargs="*"); ap.add_argument("--report", type=Path); ap.add_argument("--mount", type=Path, help="the mount's .mesh with a Saddle_Node, for a rider class")
    a = ap.parse_args(); t0 = time.time(); a.out.mkdir(parents=True, exist_ok=True); b = Body(a.mesh); bow_ = __import__("bow_clips") if a.cls in ("bow", "rider_bow") else __import__("gun_clips") if a.cls == "rifle" else None; CLASSES.update({"rifle": bow_.ROLES} if a.cls == "rifle" else {"bow": bow_.ROLES, "rider_bow": bow_.RIDER} if bow_ else {}); mount = Mount(a.mount, b.H) if a.mount else None; spec = CLASSES[a.cls]; lib = {c: Clip(a.clips / f"{c}.glb") for c in {t[p] for s in spec.values() for t in (s, s.get("bare", {})) for p in ("body", "right", "left", "left_shield") if p in t} | {"polearm-idle"} | {s["thrown"] for s in spec.values() if "thrown" in s}}; rep = {}
    if not a.roles and len(spec) > 1:  # each clip in a process of its own, four at a time: a minute instead of three
        import subprocess, tempfile
        todo, run, base = list(spec), [], [sys.executable, "-B", str(Path(__file__).resolve()), str(a.mesh), "--class", a.cls, "--clips", str(a.clips), "--out", str(a.out), "--stem", a.stem, *(["--mount", str(a.mount)] if a.mount else [])]
        with tempfile.TemporaryDirectory() as tmp:
            while todo or run:
                while todo and len(run) < int(__import__("os").environ.get("CLIP_JOBS", 4)): r_ = todo.pop(0); run.append((r_, subprocess.Popen([*base, "--roles", r_, "--report", f"{tmp}/{r_}.json"], stdout=subprocess.DEVNULL, env={**__import__("os").environ, "OPENBLAS_NUM_THREADS": "2"})))
                r_, q_ = run.pop(0)
                if q_.wait(): [x.kill() for _, x in run]; raise SystemExit(f"clip {r_} failed")
                rep.update(json.loads(Path(f"{tmp}/{r_}.json").read_text(encoding="utf-8"))); print(r_, rep[r_], flush=True)
        (a.out / "class_clips.json").write_text(json.dumps({"class": a.cls, "seconds": round(time.time() - t0, 1), "roles": rep}, indent=1), encoding="utf-8", newline="\n"); print("seconds %.1f" % (time.time() - t0)); return
    for role in a.roles or spec:
        one = dict(spec[role]); F, note = bow_.make(b, lib, role, one, a.mesh.parent, mount) if bow_ else clear_of_mount(b, lib, role, one, a.cls in OWN_GRIP, mount, a.mount)
        cap = 47.0 if one.get("over") == "chop" else 35.0  # the game's own sabre cut turns the arm 48 to 52 degrees a frame, its riflemen 37
        F, went = retime(b, F, cap)
        if went is not None: note["stretched_to"] = len(F); note.update({"let_go_frame": int(np.floor(went(note["let_go_frame"] - 1))) + 1} if "let_go_frame" in note else {})
        write(b, F, a.out / f"{a.stem}_{role}.anim"); rep[role] = {"frames": len(F), **note}; print(role, rep[role], flush=True)
    num = lambda o: o.item() if hasattr(o, "item") else str(o)
    if a.report: a.report.write_text(json.dumps(rep, default=num), encoding="utf-8"); return
    (a.out / "class_clips.json").write_text(json.dumps({"class": a.cls, "seconds": round(time.time() - t0, 1), "roles": rep}, indent=1, default=num), encoding="utf-8", newline="\n"); print("seconds %.1f" % (time.time() - t0))


if __name__ == "__main__": main()
