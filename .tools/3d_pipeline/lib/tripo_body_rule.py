"""A held weapon's attack and guard posed by targets on the body, and the place beside a fallen body where its weapon and shield lie.
No Blender: numpy on the rig's joint worlds (`tripo/clip_check.Rig`), used by `tripo/drive_weapon.py`.

Why targets and not joint angles: a fresh review of a spear levy (run g15, 2026-12-20) read its thrust, posed as upper arm and elbow
angles over the idle's body, as a spear lowered across the shield. The spear was level, but the hand moved 0.08 of the height, the feet and
torso stood still, and the hand held the spear at its middle, so half the shaft ran back past the head. Its defend kept the clip's own
arm, which flings out in `hit_to_body_01`: the export's speed easing changed that arm and the spear, still set against the hand, swung 50
degrees ("a wave, not a guard"). And in its death the spear and shield, laid a fixed share of the height to one side of the hips,
landed across the torso and over the feet, because the body turns as it falls.

So each pose here is a set of places measured on the body itself:

1. The body: the hips go forward and down (`lunge`, `drop`), the lead foot (the one on the side away from the weapon hand) steps
   forward and the other stays planted (two-bone reach on each leg, knees forward), and the torso leans and turns at the lowest spine
   bone (`lean` forward, `twist` bringing the weapon shoulder forward).
2. The arms: each hand reaches a point given in heights from its own shoulder (ahead along the hips' facing, up, out to its own side),
   elbow out and down (two-bone reach).
3. A plan is a list of keys over the clip's share, each key one such pose. `None` at the ends gives the clip back, so the loop starts and
   ends on the clip's own pose; between keys every number eases smoothly.

The fallen props lie on the ground beside the body's own footprint at the end of the death: parallel to the body's long axis, on the side
the hand was when it let go, stepped out until no point of the prop lies within `LIE_MARGIN_SHARE` of the height of the body (or of a prop
already laid there) seen from above.
"""

from __future__ import annotations

from typing import Dict, Iterable, Tuple

import numpy as np

UP = np.array([0.0, 1.0, 0.0])  # GLB is y-up
FRONT = np.array([0.0, 0.0, 1.0])  # Tripo models face +z at rest

LEGS = ("Left", "Right")
JOINTS = ("Hips", "Spine", "LeftUpLeg", "LeftLeg", "LeftFoot", "RightUpLeg", "RightLeg", "RightFoot",
          "LeftArm", "LeftForeArm", "LeftHand", "RightArm", "RightForeArm", "RightHand")

# The spear's thrust, over the clip's share: hand (ahead, up, out) from the weapon shoulder, then lean, twist (degrees), hips lunge and
# drop, lead foot step and lift (heights). Braced at the side, drawn back with the weight on the back foot and the lead foot lifting,
# driven out with a step and the arm almost straight, held, and back to the brace.
_BRACE = ((0.02, -0.14, 0.14), 0.0, -8.0, 0.0, 0.01, 0.0, 0.0)
_DRAWN = ((-0.10, -0.08, 0.17), -4.0, -20.0, -0.01, 0.02, 0.0, 0.03)
_STRUCK = ((0.26, -0.09, 0.08), 14.0, 22.0, 0.06, 0.04, 0.10, 0.0)
THRUST_PLAN = ((0.0, None), (0.18, _BRACE), (0.34, _DRAWN), (0.52, _STRUCK), (0.64, _STRUCK), (0.88, _BRACE), (1.0, None))
THRUST_GRIP_SHARE = 0.3  # in the thrust the hand holds the shaft this share of its length from the butt (the picture's grip is mid-shaft)
THRUST_DOWN = 0.0  # the spear is level in the thrust: tipped down, its butt rose through the forearm of the straight arm
ATTACK_SECONDS = 1.8  # the attack clip is cut to this length: one thrust (the levy's chop clip was 5.5 s, 7 s after the export)

# The guard: the weapon hand held at its idle place against the clip's recoil, its spear leaning a little forward; the shield up before
# the chest and chin (`tripo/drive_weapon.ShieldDriver.guard_arm`). A spear leaning 40 degrees from a low hand ran its butt through the
# legs, and the clearance tipped it across the body.
GUARD_HAND = (0.18, -0.04, 0.22)
GUARD_SHIELD = (0.18, 0.08, 0.08)  # the shield's centre from its shoulder: ahead, up, in toward the body's middle
GUARD_LEAN = 25.0  # the spear leans this far forward from upright in the guard
GUARD_BODY = (-4.0, 0.0, 0.0, 0.02, 0.0, 0.0)  # lean, twist, lunge, drop, step, lift: braced back on bent knees
GUARD_RAMP = 0.2  # the guard comes in over this share of the clip and goes over the last

LIE_MARGIN_SHARE = 0.03
LIE_STEP_SHARE = 0.01


def unit(v):
    return v / max(float(np.linalg.norm(v)), 1e-12)


def rot_between(a, b):
    a, b = unit(a), unit(b)
    v, c = np.cross(a, b), float(a @ b)
    if c < -0.999999:
        p = unit(np.cross(a, [1, 0, 0] if abs(a[0]) < 0.9 else [0, 1, 0]))
        return 2 * np.outer(p, p) - np.eye(3)
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k / (1 + c)


def axis_turn(axis, degrees):
    r = np.radians(degrees)
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + np.sin(r) * k + (1 - np.cos(r)) * (k @ k)


def smooth(x):
    x = float(np.clip(x, 0, 1))
    return x * x * (3 - 2 * x)


def rotate_about(Wt, joints, R, pivot):
    S = np.eye(4)
    S[:3, :3], S[:3, 3] = R, pivot - R @ pivot
    out = Wt.copy()
    out[joints] = np.einsum("ij,kjl->kil", S, Wt[joints])
    return out


def subtree(rig, top) -> np.ndarray:
    node_to_joint = {n: j for j, n in enumerate(rig.joints)}
    below, stack = [], [top]
    while stack:
        n = stack.pop()
        if n in node_to_joint:
            below.append(node_to_joint[n])
        stack.extend(rig.nodes[n].get("children", []))
    return np.array(below, int)


def _frame(axis, normal):
    axis = unit(axis)
    normal = unit(normal - (normal @ axis) * axis)
    return np.stack([axis, normal, np.cross(axis, normal)], 1)


def two_bone(Wt, upper_tree, lower_tree, a, b, c, target, pole, W0, pole0, w=1.0):
    """`Wt` with joint `a`'s subtree turned about `a` and joint `b`'s about `b` so joint `c` reaches `target` (as near as the two bones
    reach), the middle joint bent toward `pole`. Each bone's world turn is set from its rest turn (`W0`, bent toward `pole0` at rest)
    by the plane of the bend, so its roll follows the pole: the smallest turn from the clip's own bone onto each direction rolled the
    levy's forearm 128 degrees in one frame where the clip's arm pointed away from the target (UNIT-ANIM-SPIN, vanilla's fastest 37).
    Each bone turns the share `w` of the way from the clip's own, so a rule easing in does not snap the roll at its first frame."""

    S, E, T0 = Wt[a][:3, 3], Wt[b][:3, 3], Wt[c][:3, 3]
    la, lb = float(np.linalg.norm(E - S)), float(np.linalg.norm(T0 - E))
    reach = np.asarray(target, float) - S
    d = float(np.clip(np.linalg.norm(reach), abs(la - lb) + 1e-6, (la + lb) * 0.999))
    dirn = unit(reach)
    along = (la * la - lb * lb + d * d) / (2 * d)
    h = float(np.sqrt(max(la * la - along * along, 0.0)))
    bend = pole - (pole @ dirn) * dirn
    bend = unit(bend) if np.linalg.norm(bend) > 1e-9 else unit(np.cross(dirn, UP))
    upper = dirn * along + bend * h
    lower = dirn * d - upper
    normal = np.cross(dirn, bend)  # the bend's plane
    a0, b0 = W0[b][:3, 3] - W0[a][:3, 3], W0[c][:3, 3] - W0[b][:3, 3]
    normal0 = np.cross(unit(a0 + b0), pole0)
    R1 = _toward(Wt[a][:3, :3], _frame(upper, normal) @ _frame(a0, normal0).T @ W0[a][:3, :3], w)
    W1 = rotate_about(Wt, upper_tree, R1 @ np.linalg.inv(Wt[a][:3, :3]), S)
    R2 = _toward(W1[b][:3, :3], _frame(lower, normal) @ _frame(b0, normal0).T @ W0[b][:3, :3], w)
    return rotate_about(W1, lower_tree, R2 @ np.linalg.inv(W1[b][:3, :3]), W1[b][:3, 3])


def _toward(R, S, w):
    if w >= 1.0:
        return S
    if w <= 0.0:
        return R
    from scipy.spatial.transform import Rotation, Slerp

    return Slerp([0, 1], Rotation.from_matrix(np.stack([R, S])))(w).as_matrix()


def ease_plan(plan, s):
    """(weight, key) at share `s`: the weight rises from a `None` key and falls into one, and between two keys every number eases."""

    for (s0, k0), (s1, k1) in zip(plan, plan[1:]):
        if s <= s1:
            x = smooth((s - s0) / max(s1 - s0, 1e-9))
            if k0 is None and k1 is None:
                return 0.0, None
            if k0 is None:
                return x, k1
            if k1 is None:
                return 1.0 - x, k0
            return 1.0, _mix(k0, k1, x)
    return 0.0, None


def _mix(a, b, x):
    if isinstance(a, tuple):
        return tuple(_mix(p, q, x) for p, q in zip(a, b))
    return a + (b - a) * x


class BodyRule:
    """A rig's legs, spine and arms posed by places on the body. `ok` is false when the rig lacks one of `JOINTS`."""

    def __init__(self, rig, hand: str):
        names = {n.get("name", "").split(":")[-1]: i for i, n in enumerate(rig.nodes)}
        self.ok = all(n in names for n in JOINTS)
        if not self.ok:
            return
        node_to_joint = {n: j for j, n in enumerate(rig.joints)}
        self.rig, self.hand = rig, hand
        self.other = "LeftHand" if "Right" in hand else "RightHand"
        self.node = {n: names[n] for n in JOINTS}
        self.j = {n: node_to_joint[names[n]] for n in JOINTS}
        self.tree = {n: subtree(rig, names[n]) for n in JOINTS}
        self.parent = {n: node_to_joint.get(rig.parent.get(names[n])) for n in JOINTS}
        self.W0 = rig.joint_worlds({})
        body0 = rig.skin(rig.body, rig.skin_mats(self.W0))
        self.H = float(np.ptp(body0[:, 1]))
        lat = unit(np.cross(UP, FRONT))
        self.side = float(np.sign((self.W0[self.j[hand]][:3, 3] - self.W0[self.j["Hips"]][:3, 3]) @ lat)) or -1.0
        self.lead = "Left" if "Right" in hand else "Right"  # the foot away from the weapon hand steps

    def facing(self, Wt):
        h = self.j["Hips"]
        return unit((Wt[h][:3, :3] @ np.linalg.inv(self.W0[h][:3, :3]) @ FRONT) * [1, 0, 1])

    def frame(self, Wt, hand):
        """(ahead, up, out to `hand`'s own side) for places given from that hand's shoulder."""

        f = self.facing(Wt)
        side = self.side if hand == self.hand else -self.side
        return f, unit(np.cross(UP, f)) * side

    def place(self, Wt, hand, offset):
        f, out = self.frame(Wt, hand)
        shoulder = Wt[self.j[hand.replace("Hand", "Arm")]][:3, 3]
        return shoulder + self.H * (f * offset[0] + UP * offset[1] + out * offset[2])

    def body(self, Wt, lean=0.0, twist=0.0, lunge=0.0, drop=0.0, step=0.0, lift=0.0, w=1.0):
        """The body posed: hips moved, feet set (the lead foot stepped), torso leaned and turned."""

        f = self.facing(Wt)
        lat = unit(np.cross(UP, f))
        W = Wt.copy()
        if lunge or drop:
            W[self.tree["Hips"], :3, 3] += self.H * (f * lunge - UP * drop)
        for leg in LEGS:
            foot = self.j[leg + "Foot"]
            target = Wt[foot][:3, 3] + (self.H * (f * step + UP * lift) if leg == self.lead else 0.0)
            W = two_bone(W, self.tree[leg + "UpLeg"], self.tree[leg + "Leg"], self.j[leg + "UpLeg"], self.j[leg + "Leg"], foot,
                         target, f, self.W0, FRONT, w)
            W = rotate_about(W, self.tree[leg + "Foot"], Wt[foot][:3, :3] @ np.linalg.inv(W[foot][:3, :3]), W[foot][:3, 3])
        if lean or twist:
            out = lat * self.side
            turn_sign = float(np.sign(np.cross(UP, out) @ f)) or 1.0
            R = axis_turn(UP, twist * turn_sign) @ axis_turn(lat, lean)
            W = rotate_about(W, self.tree["Spine"], R, W[self.j["Spine"]][:3, 3])
        return W

    def reach(self, Wt, hand, target, w=1.0):
        arm, fore = hand.replace("Hand", "Arm"), hand.replace("Hand", "ForeArm")
        f, out = self.frame(Wt, hand)
        out0 = unit(np.cross(UP, FRONT)) * (self.side if hand == self.hand else -self.side)
        return two_bone(Wt, self.tree[arm], self.tree[fore], self.j[arm], self.j[fore], self.j[hand], target,
                        unit(0.3 * out - UP - 0.2 * f), self.W0, unit(0.3 * out0 - UP - 0.2 * FRONT), w)

    def locals(self, W, names: Iterable[str]) -> Dict[str, np.ndarray]:
        """Each named joint's local matrix in pose `W` (against its parent's posed world; the hips against their parent node's)."""

        out = {}
        for n in names:
            p = self.parent[n]
            parent = self.root_parent() if p is None else W[p]
            out[n] = np.linalg.inv(parent) @ W[self.j[n]]
        return out

    def root_parent(self):
        """The world of the hips' parent node, which no clip moves: the rest world of the hips against their rest local."""

        if not hasattr(self, "_root"):
            from clip_check import local_matrix  # tripo/ is on the path wherever a rig is read

            base = self.rig.base[self.node["Hips"]]
            self._root = self.W0[self.j["Hips"]] @ np.linalg.inv(local_matrix(*base))
        return self._root


class Thrust:
    """A polearm's thrust by `THRUST_PLAN` over the attack clip's body."""

    MOVED = ("Hips", "Spine", "LeftUpLeg", "LeftLeg", "LeftFoot", "RightUpLeg", "RightLeg", "RightFoot")

    def __init__(self, body: BodyRule):
        self.b = body
        self.ok = body.ok
        if self.ok:
            self.moved = self.MOVED + (body.hand.replace("Hand", "Arm"), body.hand.replace("Hand", "ForeArm"))
            self.nodes = {n: body.node[n] for n in self.moved}

    def at(self, s):
        return ease_plan(THRUST_PLAN, s)

    def pose(self, Wt, s):
        w, key = self.at(s)
        if w <= 0 or key is None:
            return Wt
        hand, lean, twist, lunge, drop, step, lift = key
        W = self.b.body(Wt, lean * w, twist * w, lunge * w, drop * w, step * w, lift * w, w)
        start = Wt[self.b.j[self.b.hand]][:3, 3] + (W[self.b.j[self.b.hand.replace("Hand", "Arm")]][:3, 3]
                                                     - Wt[self.b.j[self.b.hand.replace("Hand", "Arm")]][:3, 3])
        return self.b.reach(W, self.b.hand, start + (self.b.place(W, self.b.hand, hand) - start) * w, w)

    def tracks(self, Wt, W2):
        return self.b.locals(W2, self.moved)


class Guard:
    """A polearm guard over the defend clip's body: `GUARD_BODY` and the weapon hand at `GUARD_HAND`, eased in and out over
    `GUARD_RAMP` of the clip."""

    MOVED = Thrust.MOVED

    def __init__(self, body: BodyRule, shield: bool):
        self.b, self.shield = body, shield  # a shield's arm is posed by the shield's own driver, from its strap
        self.ok = body.ok
        if self.ok:
            self.moved = self.MOVED + (body.hand.replace("Hand", "Arm"), body.hand.replace("Hand", "ForeArm"))
            self.nodes = {n: body.node[n] for n in self.moved}

    def at(self, s):
        return ease_plan(((0.0, None), (GUARD_RAMP, 1), (1.0 - GUARD_RAMP, 1), (1.0, None)), s)

    def pose(self, Wt, s):
        w, key = self.at(s)
        if w <= 0 or key is None:
            return Wt
        W = self.b.body(Wt, *(v * w for v in GUARD_BODY), w=w)
        hand, shoulder = self.b.hand, self.b.hand.replace("Hand", "Arm")
        start = Wt[self.b.j[hand]][:3, 3] + (W[self.b.j[shoulder]][:3, 3] - Wt[self.b.j[shoulder]][:3, 3])
        return self.b.reach(W, hand, start + (self.b.place(W, hand, GUARD_HAND) - start) * w, w)

    def tracks(self, Wt, W2):
        return self.b.locals(W2, self.moved)


def footprint_axes(body_points: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(centre, long axis, across) of a body seen from above, all on the ground plane (y 0 in the axes)."""

    xz = body_points[:, [0, 2]]
    c = xz.mean(0)
    axis = np.linalg.svd(xz - c)[2][0]
    long_ = np.array([axis[0], 0.0, axis[1]])
    return np.array([c[0], 0.0, c[1]]), unit(long_), unit(np.cross(UP, long_))


def lie_beside(obstacles: np.ndarray, prop: np.ndarray, start: np.ndarray, away: np.ndarray, H: float,
               margin_share: float = LIE_MARGIN_SHARE, step_share: float = LIE_STEP_SHARE, limit_share: float = 1.5) -> np.ndarray:
    """The ground-plane shift (along `away`) from `start` at which no point of `prop` (relative to its place) lies within
    `margin_share` of the height `H` of any `obstacles` point, seen from above."""

    from scipy.spatial import cKDTree

    tree = cKDTree(obstacles[:, [0, 2]])
    away = unit(away * [1, 0, 1])
    k = 0.0
    while k < limit_share:
        at = start + away * k * H
        if tree.query((prop + at)[:, [0, 2]])[0].min() >= margin_share * H:
            return at
        k += step_share
    return start + away * limit_share * H
