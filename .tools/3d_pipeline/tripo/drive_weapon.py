"""Drive a held polearm's own bone by a rule per role, instead of the hand's turn and a clearance search (numpy, seconds a unit).

    py -3.13 -B drive_weapon.py <split.glb> --out <rigged.glb> --clips idle=<clip>,move=<clip>,attack=<clip>,defend=<clip>,retreat=<clip>,death=<clip>
        [--report drive_report.json] [--split-report grip_report.json] [--hand RightHand] [--thrust-from defend]

The input is `tripo/split_weapon.py`'s result with `--no-clearance`: the body `tripo_part_0`, the weapon `tripo_part_1` rigid on its own
`Weapon` bone under the hand, the arm hold in the held clips and the drop in the death. Tripo's clips are made for an empty hand, so a weapon
that only follows the hand swings 30 to 50 degrees with the arm, crosses the legs, and in an empty-hand chop goes flat through the belly; a
frame-by-frame clearance search fixed the body hits but took 38.6 machine minutes for one unit (a total conversion mod's spear levy,
2026-12-19) and still swung the spear. Here the weapon bone is set per frame by a rule, so the clearance holds by construction:

- Held roles (idle, move, defend, retreat): the grip point stays on the hand (carried rigidly by the hand from rest), the haft keeps a
  fixed lean from upright toward the unit's facing (`ROLE_LEAN`: a carried spear tips forward in a gait so its butt clears the ground),
  and its roll turns with the hips. Where the butt would go under the ground the haft slides up through the fist.
- Attack: the attack clip takes the body motion of another role's clip (`--thrust-from`, the defend clip by default: a braced stance,
  where Tripo's chop bends the body over the hand) and the spear is levelled along the facing in the fist, head a little down and inward,
  blended in over the first 15% of the clip and out over the last 15%.
- Death: the grip rule up to the split stage's release frame, keeping the haft `DEATH_LANE_SHARE` of the height beside the torso as the
  body folds, blended over `BLEND_FRAMES` into the split stage's own drop, which is kept unchanged after the release.

On the levy against the clearance route (same file, same clips, fresh Sonnet review: clearly better): the spear rigid, upright within
6 degrees in idle, no far point in the body in any role (the clearance route: 10% in defend, the chop flat through the belly), a level
thrust instead of the chop, 4 s instead of 38.6 machine minutes. Exit 0 when written, 2 when the input has no `Weapon` bone or no
`tripo_part_1`.
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

import numpy as np

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT))
sys.path.insert(0, str(PIPELINE_ROOT / "tripo"))

import clip_check as cc
from lib import tripo_arm_seat as G

UP = np.array([0.0, 1.0, 0.0])  # GLB is y-up; Tripo models face +z at rest
FRONT = np.array([0.0, 0.0, 1.0])
# In the retreat the spear trails, its head back over the shoulder: tipped forward in the run it read as a charge (the levy's review, 2026-12-19).
ROLE_LEAN = {"idle": 6.0, "move": 20.0, "defend": -8.0, "retreat": -30.0}
# A bow is held upright in the bow hand, a little forward on the march, tipped well forward and down in defend (lowered).
BOW_LEAN = {"idle": 0.0, "move": 8.0, "defend": 35.0, "retreat": 20.0}
THRUST_DOWN = 8.0
THRUST_INWARD = 15.0
BLEND_SHARE = 0.15
DEATH_LANE_SHARE = 0.26
BLEND_FRAMES = 6
FALL_SHARE = 0.3  # the weapon is let go once the hips have come down this share of their fall in the death
WEAPON_DROP_FRAMES = 10  # and reaches the ground beside the body this many frames later
RELEASE_TURN_PER_FRAME = 20.0  # degrees: the death's blend into the drop turns the weapon no faster (vanilla's fastest joint: 37)
GROUND_MARGIN_SHARE = 0.005
ROLES = ("idle", "move", "attack", "defend", "retreat", "death")
# The rule tables by weapon class. A polearm (spear, pike, halberd, long axe) is carried upright with a lean per role and thrusts level
# on a braced body. A one-handed weapon (sword, axe, mace, club) keeps the picture's angle to the body in the held roles, so it hangs or
# rests as it was drawn, and in the attack follows the forearm's swing, keeping the picture's angle to the forearm: the empty-hand chop
# becomes a cut, whatever the wrist does.
CLASSES = ("polearm", "one_handed", "bow")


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
    """The rotation by `degrees` about the unit `axis` (Rodrigues)."""

    r = np.radians(degrees)
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + np.sin(r) * k + (1 - np.cos(r)) * (k @ k)


def steady_blend(R, S, w, previous):
    """(R turned the share `w` of the way to S, the rotation vector used). Near a half turn the shortest way's axis flips from frame to
    frame, and a blend through it spun the goblin's weapon 140 degrees in one frame at the death's release: the rotation vector is kept on
    the side of the previous frame's, going the long way round instead when the short way would flip."""

    from scipy.spatial.transform import Rotation

    vector = Rotation.from_matrix(S @ R.T).as_rotvec()
    angle = float(np.linalg.norm(vector))
    if previous is not None and angle > 1e-9 and float(vector @ previous) < 0:
        vector = vector - 2 * np.pi * vector / angle
    return Rotation.from_rotvec(w * vector).as_matrix() @ R, vector


def yaw(angle):
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def smooth(x):
    x = float(np.clip(x, 0, 1))
    return x * x * (3 - 2 * x)


def quat(m):
    from scipy.spatial.transform import Rotation

    return Rotation.from_matrix(m).as_quat()  # x y z w, glTF's order


def slerp(a, b, s):
    from scipy.spatial.transform import Rotation, Slerp

    return Slerp([0, 1], Rotation.from_matrix(np.stack([a, b])))(s).as_matrix()


def add_accessor(doc, blob, values):
    values = np.asarray(values, np.float32)
    scalar = values.ndim == 1
    while len(blob) % 4:
        blob.append(0)
    start = len(blob)
    blob.extend(values.tobytes())
    doc["bufferViews"].append({"buffer": 0, "byteOffset": start, "byteLength": values.nbytes})
    accessor = {"bufferView": len(doc["bufferViews"]) - 1, "componentType": 5126, "count": len(values),
                "type": "SCALAR" if scalar else {3: "VEC3", 4: "VEC4"}[values.shape[1]]}
    if scalar:  # a time input carries its range (glTF)
        accessor.update({"min": [float(values.min())], "max": [float(values.max())]})
    doc["accessors"].append(accessor)
    doc["buffers"][0]["byteLength"] = len(blob)
    return len(doc["accessors"]) - 1


def parse_clips(text):
    out = {}
    for item in text.split(","):
        role, _, clip = item.partition("=")
        if role.strip() not in ROLES or not clip.strip():
            raise SystemExit(f"drive_weapon: --clips wants role=clip for {', '.join(ROLES)}, got {item!r}")
        out[role.strip()] = clip.strip()
    missing = [r for r in ROLES if r not in out]
    if missing:
        raise SystemExit(f"drive_weapon: --clips has no clip for {', '.join(missing)}")
    return out


def find_clip(doc, prefix):
    names = [a["name"] for a in doc["animations"] if a["name"].startswith(prefix)]
    if len(names) != 1:
        raise SystemExit(f"drive_weapon: {prefix!r} names {len(names)} clips: {names}")
    return names[0]


def copy_body_motion(doc, target, source, blob=None):
    """The `target` clip takes the `source` clip's samplers and channels under its own name, cut to the target's own length (with
    `blob`): the levy's 368-frame idle made its attack a 15-second thrust."""

    src = next(a for a in doc["animations"] if a["name"] == source)
    dst = next(a for a in doc["animations"] if a["name"] == target)
    end = max((float(np.max(G.get(doc, blob, s["input"]))) for s in dst["samplers"]), default=0.0) if blob is not None else None
    dst["samplers"] = [dict(s) for s in src["samplers"]]
    dst["channels"] = copy.deepcopy(src["channels"])
    if end is None or end <= 0:
        return
    cut_inputs = {}
    for sampler in dst["samplers"]:
        times = np.asarray(G.get(doc, blob, sampler["input"]), float).ravel()
        keep = times <= end + 1e-6
        if keep.all():
            continue
        keep[: max(int(keep.sum()), 1)] = True
        if sampler["input"] not in cut_inputs:
            cut_inputs[sampler["input"]] = add_accessor(doc, blob, times[keep])
        values = np.asarray(G.get(doc, blob, sampler["output"]), float)
        sampler["output"] = add_accessor(doc, blob, values.reshape(len(times), -1)[keep])
        sampler["input"] = cut_inputs[sampler["input"]]


class Driver:
    def __init__(self, rig, hand):
        self.rig = rig
        names = {n.get("name", "").split(":")[-1]: i for i, n in enumerate(rig.nodes)}
        for need in (hand, "Hips", "Weapon"):
            if need not in names:
                raise SystemExit(2)
        self.weapon_node = names["Weapon"]
        self.hi, self.hips, self.wj = (rig.joints.index(names[n]) for n in (hand, "Hips", "Weapon"))
        fore = hand.replace("Hand", "ForeArm")
        self.fi = rig.joints.index(names[fore]) if fore in names else None
        W0 = self.W0 = rig.joint_worlds({})
        body0 = rig.skin(rig.body, rig.skin_mats(W0))
        weap0 = self.weap0 = rig.skin(rig.weapon, rig.skin_mats(W0))
        self.H = float(np.ptp(body0[:, 1]))
        self.ground = float(body0[:, 1].min())
        c0 = weap0.mean(0)
        ax = np.linalg.svd(weap0 - c0)[2][0]
        proj = (weap0 - c0) @ ax
        self.head_up = unit(ax if weap0[proj.argmax(), 1] > weap0[proj.argmin(), 1] else -ax)  # butt to head
        palm0 = W0[self.hi][:3, 3]
        self.g0 = c0 + ((palm0 - c0) @ self.head_up) * self.head_up  # the grip: the axis point nearest the hand
        self.J0 = W0[self.wj]
        self.side = float((self.g0 - W0[self.hips][:3, 3]) @ unit(np.cross(UP, FRONT)))

    def facing(self, Wt):
        return unit((Wt[self.hips][:3, :3] @ np.linalg.inv(self.W0[self.hips][:3, :3]) @ FRONT) * [1, 0, 1])

    def turn(self, Wt):
        f = self.facing(Wt)
        return f, yaw(np.arctan2(np.cross(FRONT, f)[1], FRONT @ f))

    def grip(self, Wt):
        return (Wt[self.hi] @ np.linalg.inv(self.W0[self.hi]) @ np.append(self.g0, 1))[:3]

    def hold(self, Wt, lean):
        f, R_yaw = self.turn(Wt)
        target = unit(UP * np.cos(np.radians(lean)) + f * np.sin(np.radians(lean)))
        return rot_between(R_yaw @ self.head_up, target) @ R_yaw, self.grip(Wt)

    def tip_out(self, Wt, R, angle):
        """`R` tipped `angle` degrees about the facing, so the head leans out to the weapon's own side about the grip."""

        if not angle:
            return R
        out = unit(np.cross(UP, self.facing(Wt))) * (np.sign(self.side) or 1.0)
        a = np.radians(angle)
        return rot_between(UP, unit(UP * np.cos(a) + out * np.sin(a))) @ R

    def picture(self, Wt):
        """The picture's angle to the body, turned with the hips."""

        return self.turn(Wt)[1], self.grip(Wt)

    def swing(self, Wt):
        """The picture's angle to the forearm, carried by the forearm's direction (elbow to wrist) without the wrist's own turn."""

        if self.fi is None:
            return self.turn(Wt)[1]
        f0 = unit(self.W0[self.hi][:3, 3] - self.W0[self.fi][:3, 3])
        ft = unit(Wt[self.hi][:3, 3] - Wt[self.fi][:3, 3])
        return rot_between(f0, ft)

    def level(self, Wt):
        f, R_yaw = self.turn(Wt)
        out = unit(np.cross(UP, f)) * (np.sign(self.side) or 1.0)
        fy = unit(f * np.cos(np.radians(THRUST_INWARD)) - out * np.sin(np.radians(THRUST_INWARD)))
        dirn = unit(fy * np.cos(np.radians(THRUST_DOWN)) - UP * np.sin(np.radians(THRUST_DOWN)))
        return rot_between(R_yaw @ self.head_up, dirn) @ R_yaw

    def lane(self, Wt, P, share):
        out = unit(np.cross(UP, self.facing(Wt))) * (np.sign(self.side) or 1.0)
        gap = (P - Wt[self.hips][:3, 3]) @ out
        return P + out * (share * self.H - gap) if gap < share * self.H else P

    def above_ground(self, R, P):
        low = (P + (self.weap0 - self.g0) @ R.T)[:, 1].min()
        floor = self.ground + GROUND_MARGIN_SHARE * self.H
        if low < floor:
            P = P + (R @ self.head_up) * (floor - low) / max(float((R @ self.head_up)[1]), 0.2)
        return P

    def local(self, Wt, R, P):
        M = np.eye(4)
        M[:3, :3], M[:3, 3] = R, P - R @ self.g0
        L = np.linalg.inv(Wt[self.hi]) @ M @ self.J0
        return L[:3, 3], quat(L[:3, :3])


SHIELD_FACE = {"idle": 20.0, "move": 25.0, "attack": 15.0, "defend": 10.0, "retreat": 50.0, "death": 30.0}
SHIELD_DROP_FRAMES = 16
SHIELD_LIE_SHARE = 0.04
# How far the shield arm's upper arm swings forward about the shoulder per role, so the shield is carried in front of the body
# instead of trailing beside it (a fresh review of the levy: "faces the flank and trails behind").
SHIELD_ARM_FORWARD = {"idle": 35.0, "move": 35.0, "attack": 40.0, "defend": 45.0, "retreat": 20.0, "death": 20.0}


# A one-handed cut by rule, over the attack's body: (share of the clip, upper arm's angle from straight down toward the front, elbow bend).
# Tripo's chop is made for an empty hand and has no wind-up, so the weapon arm is posed here: raised over the shoulder with the forearm
# folded back in the first third, cut down through the middle, held, and given back to the clip's own arm at the end.
CUT_KEYS = ((0.0, None, None), (0.12, 130.0, 80.0), (0.3, 175.0, 120.0), (0.45, 70.0, 5.0), (0.65, 50.0, 15.0), (1.0, None, None))
# A polearm's thrust by the same arm rule, over the idle's body: braced with the forearm level, drawn back, driven forward with the arm
# almost straight, held, and back to the brace. The defend clip's body under a level spear (the old rule) raised the spear over the head
# with the shaft across it and made the attack the same clip as the defend (UNIT-ANIM-SAME, the levy, 2026-12-19).
THRUST_KEYS = ((0.0, None, None), (0.15, 30.0, 60.0), (0.35, -10.0, 85.0), (0.5, 75.0, 12.0), (0.62, 72.0, 15.0), (0.85, 30.0, 60.0),
               (1.0, None, None))
CUT_LEAD = 25.0
CUT_OUT = 15.0  # the arm leans out to its own side by this much, so it clears the head on the way up


def arm_subtree(rig, top):
    """Joint indices of node `top` and everything below it."""

    node_to_joint = {n: j for j, n in enumerate(rig.joints)}
    below, stack = [], [top]
    while stack:
        n = stack.pop()
        if n in node_to_joint:
            below.append(node_to_joint[n])
        stack.extend(rig.nodes[n].get("children", []))
    return np.array(below)


def rotate_about(Wt, joints, R, pivot):
    S = np.eye(4)
    S[:3, :3], S[:3, 3] = R, pivot - R @ pivot
    out = Wt.copy()
    out[joints] = np.einsum("ij,kjl->kil", S, Wt[joints])
    return out


class Cut:
    """Poses the weapon arm for a one-handed cut by `CUT_KEYS`, layered on the attack clip's body."""

    def __init__(self, rig, hand, side, keys=None):
        self.keys = keys or CUT_KEYS
        names = {n.get("name", "").split(":")[-1]: i for i, n in enumerate(rig.nodes)}
        upper, fore = hand.replace("Hand", "Arm"), hand.replace("Hand", "ForeArm")
        self.ok = all(n in names for n in (upper, fore, hand, "Hips"))
        if not self.ok:
            return
        node_to_joint = {n: j for j, n in enumerate(rig.joints)}
        self.ai, self.fi, self.hi = (rig.joints.index(names[n]) for n in (upper, fore, hand))
        self.hips = rig.joints.index(names["Hips"])
        self.up_tree, self.fore_tree = arm_subtree(rig, names[upper]), arm_subtree(rig, names[fore])
        parent = next(i for i, n in enumerate(rig.nodes) if names[upper] in n.get("children", []))
        self.pi = node_to_joint[parent]
        self.nodes = {"upper": names[upper], "fore": names[fore]}
        self.W0 = rig.joint_worlds({})
        self.side = side

    def at(self, s):
        """(weight, upper arm angle, elbow bend) at share `s` of the clip."""

        keys = getattr(self, "keys", CUT_KEYS)
        for (s0, a0, b0), (s1, a1, b1) in zip(keys, keys[1:]):
            if s <= s1:
                x = smooth((s - s0) / max(s1 - s0, 1e-9))
                if a0 is None:
                    return x, a1, b1
                if a1 is None:
                    return 1 - x, a0, b0
                return 1.0, a0 + (a1 - a0) * x, b0 + (b1 - b0) * x
        return 0.0, 0.0, 0.0

    def dirn(self, Wt, deg):
        """The direction `deg` degrees from straight down toward the unit's front, leaning out to the arm's side by `CUT_OUT`."""

        f = unit((Wt[self.hips][:3, :3] @ np.linalg.inv(self.W0[self.hips][:3, :3]) @ FRONT) * [1, 0, 1])
        out = unit(np.cross(UP, f)) * (np.sign(self.side) or 1.0)
        r = np.radians(deg)
        return unit(-UP * np.cos(r) + f * np.sin(r) + out * np.tan(np.radians(CUT_OUT)))

    def weapon(self, d, Wt, s):
        """The weapon carried on from the forearm, its head `CUT_LEAD` degrees further down the cut: back down behind the shoulder in
        the wind-up, out ahead of the fist at the blow. Keeping the picture's angle to the forearm (a weapon held upright at the side)
        pointed the head back at the body at the blow."""

        w, a, b = self.at(s)
        f, R_yaw = d.turn(Wt)
        return w, self.swing(Wt, R_yaw @ d.head_up, a + b - CUT_LEAD) @ R_yaw

    def swing(self, Wt, head, deg):
        """The turn that carries the weapon's head from `head` to `dirn(deg)` as a swing about the arm's side axis. The shortest turn from
        the head to each target swings its axis round fast when the target passes near the head (the head straight up in the wind-up), and
        the goblin's weapon rolled 67 degrees in one frame (UNIT-ANIM-SPIN, vanilla 37). Up first, then a turn of `deg` - 180 about the axis
        across the body, then the small lean out: each part changes smoothly with `deg`."""

        upright = self.dirn(Wt, 180.0)
        f = unit((Wt[self.hips][:3, :3] @ np.linalg.inv(self.W0[self.hips][:3, :3]) @ FRONT) * [1, 0, 1])
        turn = axis_turn(unit(np.cross(f, UP)), deg - 180.0)
        return rot_between(turn @ upright, self.dirn(Wt, deg)) @ turn @ rot_between(head, upright)

    def pose(self, Wt, s):
        w, a, b = self.at(s)
        if w <= 0:
            return Wt

        def dirn(deg):
            return self.dirn(Wt, deg)

        shoulder = Wt[self.ai][:3, 3]
        R1 = slerp(np.eye(3), self.carry(Wt, Wt[self.fi][:3, 3] - shoulder, a), w)
        W1 = rotate_about(Wt, self.up_tree, R1, shoulder)
        elbow = W1[self.fi][:3, 3]
        R2 = slerp(np.eye(3), self.carry(Wt, W1[self.hi][:3, 3] - elbow, a + b), w)
        return rotate_about(W1, self.fore_tree, R2, elbow)

    def carry(self, Wt, bone, deg):
        """The turn that carries a bone's direction to `dirn(deg)` as a swing about the arm's side axis, then the small rest. The shortest
        turn from an arm hanging down to one raised over the head is nearly a half turn whose axis is undefined, and it rolled the goblin's
        hand 88 degrees in one frame (UNIT-ANIM-SPIN)."""

        f = unit((Wt[self.hips][:3, :3] @ np.linalg.inv(self.W0[self.hips][:3, :3]) @ FRONT) * [1, 0, 1])
        now = np.degrees(np.arctan2(float(bone @ f), float(-(bone @ UP))))
        turn = axis_turn(unit(np.cross(f, UP)), deg - now)
        return rot_between(turn @ bone, self.dirn(Wt, deg)) @ turn

    def tracks(self, Wt, W2):
        return {"upper": np.linalg.inv(Wt[self.pi]) @ W2[self.ai], "fore": np.linalg.inv(W2[self.ai]) @ W2[self.fi]}


# A bow's shot by rule over the attack's body: both arms posed by direction in the body's frame (ahead, up, out to the arm's own side).
# The bow arm rises straight ahead at shoulder height. The string arm's elbow goes out and back, its forearm folded forward to the face:
# a full draw. Each key is (share of the clip, bow arm (upper, fore), string arm (upper, fore)); None gives the arm back to the clip.
_AIM = ((1.0, 0.08, 0.12), (1.0, 0.08, 0.12))
_DRAW = ((-0.35, 0.05, 1.0), (0.7, 0.1, -0.75))
_NOCK = ((0.35, -0.4, 0.6), (0.9, 0.5, -0.5))
_LOW = ((0.35, -1.0, 0.2), (0.8, -0.6, 0.1))
_REST = ((0.05, -1.0, 0.25), (0.25, -1.0, 0.1))
# Defend: the bow lowered in front, its arm hanging forward and down, the string hand at rest (the clip's guard raised it to the face).
LOWER_KEYS = ((0.0, None, None), (0.15, _LOW, _REST), (0.85, _LOW, _REST), (1.0, None, None))
DRAW_KEYS = ((0.0, None, None), (0.15, _AIM, _NOCK), (0.3, _AIM, _DRAW), (0.65, _AIM, _DRAW), (0.72, _AIM, _NOCK), (0.85, _AIM, _NOCK),
             (1.0, None, None))


class Draw:
    """Poses both arms for a bow's shot by `DRAW_KEYS`, layered on the attack clip's body."""

    def __init__(self, rig, bow_hand, side, keys=None):
        self.keys = keys or DRAW_KEYS
        names = {n.get("name", "").split(":")[-1]: i for i, n in enumerate(rig.nodes)}
        string_hand = "RightHand" if "Left" in bow_hand else "LeftHand"
        self.ok = "Hips" in names and all(h.replace("Hand", x) in names for h in (bow_hand, string_hand) for x in ("Arm", "ForeArm", "Hand"))
        if not self.ok:
            return
        node_to_joint = {n: j for j, n in enumerate(rig.joints)}
        self.hips = rig.joints.index(names["Hips"])
        self.W0 = rig.joint_worlds({})
        self.arms, self.nodes = [], {}
        for key, hand, sgn in (("bow", bow_hand, np.sign(side) or 1.0), ("string", string_hand, -(np.sign(side) or 1.0))):
            upper, fore = hand.replace("Hand", "Arm"), hand.replace("Hand", "ForeArm")
            parent = next(i for i, n in enumerate(rig.nodes) if names[upper] in n.get("children", []))
            self.arms.append({"key": key, "sgn": sgn, "ai": node_to_joint[names[upper]], "fi": node_to_joint[names[fore]],
                              "hi": node_to_joint[names[hand]], "pi": node_to_joint[parent],
                              "up_tree": arm_subtree(rig, names[upper]), "fore_tree": arm_subtree(rig, names[fore])})
            self.nodes[key + "_upper"], self.nodes[key + "_fore"] = names[upper], names[fore]

    def at(self, s):
        keys = getattr(self, "keys", DRAW_KEYS)
        for (s0, b0, t0), (s1, b1, t1) in zip(keys, keys[1:]):
            if s <= s1:
                x = smooth((s - s0) / max(s1 - s0, 1e-9))
                if b0 is None:
                    return x, b1, t1
                if b1 is None:
                    return 1 - x, b0, t0
                mix = lambda p, q, x=x: tuple(tuple(a + (b - a) * x for a, b in zip(u, v)) for u, v in zip(p, q))
                return 1.0, mix(b0, b1), mix(t0, t1)
        return 0.0, None, None

    def pose(self, Wt, s):
        w, bow, string = self.at(s)
        if w <= 0:
            return Wt
        f = unit((Wt[self.hips][:3, :3] @ np.linalg.inv(self.W0[self.hips][:3, :3]) @ FRONT) * [1, 0, 1])
        side = unit(np.cross(UP, f))
        for arm, dirs in zip(self.arms, (bow, string)):
            out = side * arm["sgn"]
            vec = lambda d, out=out: unit(f * d[0] + UP * d[1] + out * d[2])
            shoulder = Wt[arm["ai"]][:3, 3]
            R1 = slerp(np.eye(3), rot_between(Wt[arm["fi"]][:3, 3] - shoulder, vec(dirs[0])), w)
            Wt = rotate_about(Wt, arm["up_tree"], R1, shoulder)
            elbow = Wt[arm["fi"]][:3, 3]
            R2 = slerp(np.eye(3), rot_between(Wt[arm["hi"]][:3, 3] - elbow, vec(dirs[1])), w)
            Wt = rotate_about(Wt, arm["fore_tree"], R2, elbow)
        return Wt

    def tracks(self, Wt, W2):
        out = {}
        for arm in self.arms:
            out[arm["key"] + "_upper"] = np.linalg.inv(Wt[arm["pi"]]) @ W2[arm["ai"]]
            out[arm["key"] + "_fore"] = np.linalg.inv(W2[arm["ai"]]) @ W2[arm["fi"]]
        return out


class ShieldDriver:
    """A shield cut onto its own bone `Shield` under the other hand (`split_weapon.py --cut-shield`). Bound to the hand it took the empty
    arm's turn and read as a tray carried flat before the chest, edge-on to the enemy. Here it stays where the hand carries it, upright,
    its face turned from the unit's facing toward its own side by `SHIELD_FACE` degrees for the role (near front in attack and defend,
    toward the side on the march and in a retreat). In the death it is let go at the weapon's release and falls face up beside the body."""

    def __init__(self, rig, other):
        self.rig = rig
        names = {n.get("name", "").split(":")[-1]: i for i, n in enumerate(rig.nodes)}
        self.node = names["Shield"]
        self.hi, self.hips, self.sj = (rig.joints.index(names[n]) for n in (other, "Hips", "Shield"))
        fore, upper = other.replace("Hand", "ForeArm"), other.replace("Hand", "Arm")
        self.fi, self.ai = rig.joints.index(names[fore]), rig.joints.index(names[upper])
        self.nodes = {"fore": names[fore], "hand": names[other], "upper": names[upper]}
        node_to_joint = {n: j for j, n in enumerate(rig.joints)}
        below, stack = [], [names[upper]]
        while stack:
            n = stack.pop()
            if n in node_to_joint:
                below.append(node_to_joint[n])
            stack.extend(rig.nodes[n].get("children", []))
        self.subtree = np.array(below)
        parent = next(i for i, n in enumerate(rig.nodes) if names[upper] in n.get("children", []))
        self.pi = node_to_joint[parent]

        W0 = self.W0 = rig.joint_worlds({})
        body0 = rig.skin(rig.body, rig.skin_mats(W0))
        s0 = self.s0 = rig.skin(rig.weapon, rig.skin_mats(W0))
        self.H, self.ground = float(np.ptp(body0[:, 1])), float(body0[:, 1].min())
        self.c0 = s0.mean(0)
        n0 = np.linalg.svd(s0 - self.c0)[2][2]
        hand0 = W0[self.hi][:3, 3]
        self.n0 = unit(n0 if (self.c0 - hand0) @ n0 >= 0 else -n0)  # the face, away from the arm
        self.u0 = unit(UP - (UP @ self.n0) * self.n0)
        self.thick = float(np.ptp((s0 - self.c0) @ self.n0))
        self.radius = float(np.linalg.norm(s0 - self.c0, axis=1).max())
        self.side = np.sign(float((self.c0 - W0[self.hips][:3, 3]) @ unit(np.cross(UP, FRONT)))) or -1.0
        self.J0 = W0[self.sj]
        self.frame0 = np.stack([self.n0, self.u0, np.cross(self.n0, self.u0)], 1)

    def arm_forward(self, Wt, role, w=1.0):
        """`Wt` with the shield arm swung forward about the shoulder by the role's `SHIELD_ARM_FORWARD` (times `w`), the arm's whole
        subtree carried with it."""

        a = np.radians(SHIELD_ARM_FORWARD[role]) * w
        if not a:
            return Wt
        f = self.facing(Wt)
        R = rot_between(-UP, unit(-UP * np.cos(a) + f * np.sin(a)))
        S = np.eye(4)
        pivot = Wt[self.ai][:3, 3]
        S[:3, :3], S[:3, 3] = R, pivot - R @ pivot
        out = Wt.copy()
        out[self.subtree] = np.einsum("ij,kjl->kil", S, Wt[self.subtree])
        return out

    def facing(self, Wt):
        return unit((Wt[self.hips][:3, :3] @ np.linalg.inv(self.W0[self.hips][:3, :3]) @ FRONT) * [1, 0, 1])

    def lying(self, W_first, W_end):
        """Face up on the ground on the shield's own side, clear of the fallen body: the side is taken from the clip's first frame (a body
        lying face down turns the hips' forward axis to the ground), and the shield's edge lies `SHIELD_LIE_SHARE` of the height past
        the body's furthest point on that side."""

        f = self.facing(W_first)
        out = unit(np.cross(UP, f)) * self.side
        body = self.rig.skin(self.rig.body, self.rig.skin_mats(W_end))
        hips = W_end[self.hips][:3, 3]
        reach = float(((body - hips) @ out).max())
        P = hips + out * (reach + SHIELD_LIE_SHARE * self.H * 0.5 + self.radius)
        P[1] = self.ground + self.thick / 2 + GROUND_MARGIN_SHARE * self.H
        return self.orient(UP, f), P

    def orient(self, n, u):
        u = unit(u - (u @ n) * n)
        return np.stack([n, u, np.cross(n, u)], 1) @ self.frame0.T

    def hold(self, Wt, role, extra=0.0):
        f = self.facing(Wt)
        out = unit(np.cross(UP, f)) * self.side
        a = np.radians(min(90.0, SHIELD_FACE[role] + extra))
        R = self.orient(unit(f * np.cos(a) + out * np.sin(a)), UP)
        hand = (Wt[self.hi] @ np.linalg.inv(self.W0[self.hi]) @ np.append(self.c0, 1))[:3]
        return R, hand

    def local(self, Wt, R, P):
        M = np.eye(4)
        M[:3, :3], M[:3, 3] = R, P - R @ self.c0
        L = np.linalg.inv(Wt[self.hi]) @ M @ self.J0
        return L[:3, 3], quat(L[:3, :3])


def fall_frame(heights, share=FALL_SHARE):
    """The first frame at which the hips have come down `share` of their whole fall in the clip (the levy let its spear and shield go
    at 1.5 s while it still stood, and fell only from 2.0 s: the props hit the ground first). 0 for a clip with no fall."""

    heights = np.asarray(heights, float)
    if not len(heights):
        return 0
    drop = float(heights[0] - heights.min())
    if drop <= 0:
        return 0
    return int(np.argmax(heights[0] - heights >= share * drop))


def lying_drop(R, P, R_lie, P_lie, x):
    """The weapon `x` of the way through its fall from the let-go pose (R, P) to lying (R_lie, P_lie): it turns over evenly and drops as
    a body falls, slowly first."""

    return slerp(R, R_lie, smooth(x)), P + (P_lie - P) * (x * x)


def write_track(doc, blob, anim, dense, node, T, Q):
    """Write a bone's translation and rotation keys on the clip's densest time input, adding the channels if the clip had none."""

    Q = np.array(Q)
    for i in range(1, len(Q)):
        if Q[i] @ Q[i - 1] < 0:
            Q[i] = -Q[i]
    channels = {c["target"]["path"]: anim["samplers"][c["sampler"]] for c in anim["channels"] if c["target"]["node"] == node}
    for path, values in (("translation", np.asarray(T)), ("rotation", Q)):
        if path not in channels:
            anim["samplers"].append({"input": dense, "output": 0, "interpolation": "LINEAR"})
            anim["channels"].append({"sampler": len(anim["samplers"]) - 1, "target": {"node": node, "path": path}})
            channels[path] = anim["samplers"][-1]
        channels[path]["input"] = dense
        channels[path]["output"] = add_accessor(doc, blob, values)


SHIELD_TURN_STEP = 10.0
SHIELD_INSIDE_LIMIT = 0.01


def shield_clearance(sd, rig, poses, role):
    """Per frame, the extra turn of the shield's face toward its own side (in steps of `SHIELD_TURN_STEP` degrees, up to side-on) at which
    no more than `SHIELD_INSIDE_LIMIT` of its points further than 0.06 of the height from the strapped forearm are in the body. A braced clip brings the forearm
    across the chest, where a shield faced to the front cut the torso (17 to 20% of its points in attack and defend on a spear levy).
    The turns are then held over a few frames and eased, so the shield does not flick."""

    tri = rig.body["triangles"]  # the whole body, closed for the inside test
    W0 = sd.W0
    elbow, wrist = W0[sd.fi][:3, 3], W0[sd.hi][:3, 3]
    seg = wrist - elbow
    along = np.clip((sd.s0 - elbow) @ seg / (seg @ seg), 0, 1)
    off_arm = np.linalg.norm(sd.s0 - (elbow + along[:, None] * seg), axis=1) > 0.06 * sd.H  # the strap and the fist round the arm
    sample = sd.s0[off_arm][:: max(1, int(off_arm.sum()) // 200)]
    W0 = sd.W0
    hand_rel = np.linalg.inv(W0[sd.fi]) @ W0[sd.hi]
    to_shield = hand_rel @ np.linalg.inv(W0[sd.hi]) @ W0[sd.sj] @ np.linalg.inv(sd.J0)  # the shield's world move from the forearm's
    need = []
    for Wt in poses:
        Wt = sd.arm_forward(Wt, role)
        body = rig.skin(rig.body, rig.skin_mats(Wt))[:, :3]
        extra = 0.0
        while True:
            R = sd.hold(Wt, role, extra)[0]
            Wf = np.eye(4)
            Wf[:3, :3], Wf[:3, 3] = R @ W0[sd.fi][:3, :3], Wt[sd.fi][:3, 3]
            M = Wf @ np.linalg.inv(W0[sd.fi]) @ W0[sd.fi] @ to_shield
            pts = sample @ M[:3, :3].T + M[:3, 3]
            if float(cc.points_inside_mesh(pts, body[tri]).mean()) <= SHIELD_INSIDE_LIMIT or SHIELD_FACE[role] + extra >= 90.0:
                break
            extra += SHIELD_TURN_STEP
        need.append(extra)
    need = np.array(need)
    held = np.array([need[max(0, i - 3): i + 4].max() for i in range(len(need))])
    kernel = np.array([1, 2, 3, 2, 1], float) / 9
    padded = np.pad(held, 2, mode="edge")
    return np.maximum(np.convolve(padded, kernel, mode="valid"), need * 0)


def shield_track(sd, rig, tracks, times, role, release_frame):
    """The shield is strapped to the forearm, so the forearm and hand turn with it: the upper arm keeps the clip's pose, the forearm takes
    the shield's turn about the elbow (the picture's forearm-to-shield relation kept), the hand keeps its rest bend, and the shield bone
    its rest place on the hand. Turning the shield alone cut it through the forearm strapped behind it. In the death the arm blends back
    to the clip's own pose at the weapon's release, and the shield, let go, lies on the ground."""

    clip = [rig.joint_worlds(rig.pose_for(tracks, float(t))) for t in times]
    fade = [1.0 - (smooth((k - release_frame) / SHIELD_DROP_FRAMES) if role == "death" and k >= release_frame else 0.0)
            for k in range(len(clip))]
    poses = [sd.arm_forward(Wt, role, fade[k]) for k, Wt in enumerate(clip)]
    W0 = sd.W0
    turn = shield_clearance(sd, rig, clip, role)
    hand_rel = np.linalg.inv(W0[sd.fi]) @ W0[sd.hi]
    shield_rel = np.linalg.inv(W0[sd.hi]) @ W0[sd.sj]
    # A strapped shield stays on the arm in the death: let go, the part of it Tripo modelled round the forearm (in the body mesh,
    # skinned to the shield's bone by `fill_shield_bite`) stretched the body's skin from the arm to the shield lying on the ground.
    out = {"upper": ([], []), "fore": ([], []), "hand": ([], []), "shield": ([], [])}

    def add(key, L):
        out[key][0].append(L[:3, 3])
        out[key][1].append(quat(L[:3, :3]))

    lie = sd.lying(poses[0], poses[-1]) if role == "death" else None
    for k, Wt in enumerate(poses):
        R = sd.hold(Wt, role, turn[k])[0]
        Wf = np.eye(4)
        Wf[:3, :3], Wf[:3, 3] = R @ W0[sd.fi][:3, :3], Wt[sd.fi][:3, 3]
        w = smooth((k - release_frame) / SHIELD_DROP_FRAMES) if role == "death" and k >= release_frame else 0.0
        if w > 0:
            Wf[:3, :3] = slerp(Wf[:3, :3], Wt[sd.fi][:3, :3], w)
        Wh = Wf @ hand_rel
        add("upper", np.linalg.inv(Wt[sd.pi]) @ Wt[sd.ai])
        add("fore", np.linalg.inv(Wt[sd.ai]) @ Wf)
        add("hand", hand_rel)
        if lie is not None and k >= release_frame:  # let go at the weapon's release, it falls flat beside the body
            Wr = poses[release_frame]
            Wf0 = np.eye(4)
            Wf0[:3, :3], Wf0[:3, 3] = sd.hold(Wr, role, turn[release_frame])[0] @ W0[sd.fi][:3, :3], Wr[sd.fi][:3, 3]
            S0 = Wf0 @ hand_rel @ shield_rel
            R0 = S0[:3, :3] @ np.linalg.inv(sd.J0[:3, :3])
            c_from = R0 @ sd.c0 + (S0[:3, 3] - R0 @ sd.J0[:3, 3])
            M = np.eye(4)
            M[:3, :3] = slerp(R0, lie[0], w)
            M[:3, 3] = (1 - w) * c_from + w * lie[1] - M[:3, :3] @ sd.c0
            add("shield", np.linalg.inv(Wh) @ M @ sd.J0)
        else:
            add("shield", shield_rel)
    return out

HELD_ROLES = ("idle", "move", "defend", "retreat")
TIP_STEP = 10.0
TIP_MAX = 60.0
INSIDE_LIMIT = 0.01


def held_clear(points, body, triangles):
    return float(cc.points_inside_mesh(points, body[triangles]).mean()) <= INSIDE_LIMIT


def weapon_clearance(d, rig, tracks, times, base):
    """Per frame of a held role, how far (steps of `TIP_STEP` degrees, up to `TIP_MAX`) the weapon tips out to its own side about the
    grip before no more than `INSIDE_LIMIT` of its points further than 0.12 of the height from the grip are in the body. A clip that brings the holding
    hand across the chest otherwise drove the rule's weapon through the torso (a goblin's axe in a braced defend: 41% of it inside).
    The tips are held over a few frames and eased, so the weapon does not flick."""

    tri = rig.body["triangles"]  # the whole body: a mesh with the arm cut out is open, and the inside test needs it closed
    far = np.linalg.norm(d.weap0 - d.g0, axis=1) > 0.12 * d.H
    rel = (d.weap0 - d.g0)[far]
    rel = rel[:: max(1, len(rel) // 200)]
    need = []
    for t in times:
        Wt = rig.joint_worlds(rig.pose_for(tracks, float(t)))
        body = rig.skin(rig.body, rig.skin_mats(Wt))
        R, P = base(Wt)
        tip = 0.0
        while tip < TIP_MAX and not held_clear(P + rel @ d.tip_out(Wt, R, tip).T, body, tri):
            tip += TIP_STEP
        need.append(tip)
    need = np.array(need)
    if not need.any():
        return need
    held = np.array([need[max(0, i - 3): i + 4].max() for i in range(len(need))])
    return np.convolve(np.pad(held, 2, mode="edge"), np.array([1, 2, 3, 2, 1], float) / 9, mode="valid")


def add_typed(doc, blob, values, component, kind, target=None):
    """Append an accessor of any component type (`component` 5123 uint16, 5125 uint32, 5126 float) to the blob."""
    values = np.ascontiguousarray(values)
    while len(blob) % 4:
        blob.append(0)
    start = len(blob)
    blob.extend(values.tobytes())
    view = {"buffer": 0, "byteOffset": start, "byteLength": values.nbytes}
    if target:
        view["target"] = target
    doc["bufferViews"].append(view)
    acc = {"bufferView": len(doc["bufferViews"]) - 1, "componentType": component, "count": int(values.shape[0]), "type": kind}
    if kind == "VEC3" and component == 5126:
        acc["min"], acc["max"] = values.min(0).astype(float).tolist(), values.max(0).astype(float).tolist()
    doc["accessors"].append(acc)
    doc["buffers"][0]["byteLength"] = len(blob)
    return len(doc["accessors"]) - 1


ATTR_KIND = {"POSITION": ("VEC3", 5126, np.float32), "NORMAL": ("VEC3", 5126, np.float32),
             "TEXCOORD_0": ("VEC2", 5126, np.float32), "JOINTS_0": ("VEC4", 5123, np.uint16),
             "WEIGHTS_0": ("VEC4", 5126, np.float32)}


def move_faces_to_shield(doc, blob, mask, joint):
    """Move every body face that touches a bite vertex into the shield's own mesh, skinned wholly to the `Shield` joint. Only re-skinned,
    those vertices kept their triangles with the arm, and a shield let go in the death stretched the arm's skin to the ground after it.
    Needs one primitive each with the same material and attributes (Tripo's export); returns False to fall back to re-skinning."""

    nodes = {nd.get("name"): nd for nd in doc["nodes"] if "mesh" in nd}
    if "tripo_part_0" not in nodes or "tripo_part_2" not in nodes:
        return False
    bp_all = doc["meshes"][nodes["tripo_part_0"]["mesh"]]["primitives"]
    sp_all = doc["meshes"][nodes["tripo_part_2"]["mesh"]]["primitives"]
    if len(bp_all) != 1 or len(sp_all) != 1:
        return False
    bp, sp = bp_all[0], sp_all[0]
    if set(bp["attributes"]) != set(ATTR_KIND) or set(sp["attributes"]) != set(ATTR_KIND) or "indices" not in bp or "indices" not in sp:
        return False
    if bp.get("material") != sp.get("material"):
        return False
    faces = G.get(doc, blob, bp["indices"]).reshape(-1, 3).astype(np.int64)
    take = mask[faces].any(1)
    if not take.any():
        return False
    battr = {k: G.get(doc, blob, bp["attributes"][k]) for k in ATTR_KIND}
    sattr = {k: G.get(doc, blob, sp["attributes"][k]) for k in ATTR_KIND}
    sfaces = G.get(doc, blob, sp["indices"]).reshape(-1, 3).astype(np.int64)
    keep = faces[~take]
    used = np.unique(keep)
    remap = np.full(len(mask), -1, np.int64)
    remap[used] = np.arange(len(used))
    moved = np.unique(faces[take])
    mremap = np.full(len(mask), -1, np.int64)
    mremap[moved] = np.arange(len(moved)) + len(sattr["POSITION"])
    for k, (kind, comp, dt) in ATTR_KIND.items():
        rows = battr[k][moved].astype(dt)
        if k == "JOINTS_0":
            rows[:] = [joint, 0, 0, 0]
        if k == "WEIGHTS_0":
            rows[:] = [1.0, 0.0, 0.0, 0.0]
        bp["attributes"][k] = add_typed(doc, blob, battr[k][used].astype(dt), comp, kind, 34962)
        sp["attributes"][k] = add_typed(doc, blob, np.concatenate([sattr[k].astype(dt), rows]), comp, kind, 34962)
    bp["indices"] = add_typed(doc, blob, remap[keep].astype(np.uint32).reshape(-1), 5125, "SCALAR", 34963)
    sp["indices"] = add_typed(doc, blob, np.concatenate([sfaces, mremap[faces[take]]]).astype(np.uint32).reshape(-1), 5125, "SCALAR", 34963)
    return True


def fill_shield_bite(doc, blob, path, other):
    """Body vertices of the shield-hand's arm family that lie inside the shield's disc (within its thickness and radius) are the part
    of the shield the split stage left in the body: the stage cuts only what stands off the forearm, and Tripo models the shield's
    middle round the forearm. Turned with the shield's bone they would stay with the arm and show as a torn grey bite in the disc, so
    they are skinned wholly to the `Shield` joint. Returns how many were moved."""

    rig = cc.Rig(str(path), "tripo_part_0", "tripo_part_2")
    names = [x.split(":")[-1] for x in rig.joint_names]
    if "Shield" not in names:
        return 0
    W0 = rig.joint_worlds({})
    m = rig.skin_mats(W0)
    body, shield = rig.skin(rig.body, m), rig.skin(rig.weapon, m)
    c = shield.mean(0)
    n = np.linalg.svd(shield - c)[2][2]
    s = (shield - c) @ n
    radius = float(np.linalg.norm(shield - c, axis=1).max())
    d = (body - c) @ n
    radial = np.linalg.norm((body - c) - np.outer(d, n), axis=1)
    family = [i for i, x in enumerate(names) if x.startswith(other) or x == other.replace("Hand", "ForeArm")]
    weight = sum(rig.body["weights"][:, k] * np.isin(rig.body["joint_ids"][:, k], family) for k in range(4))
    H = float(np.ptp(body[:, 1]))
    mask = (d >= s.min() - 0.005 * H) & (d <= s.max() + 0.005 * H) & (radial <= 0.98 * radius) & (weight >= 0.5)
    if not mask.any():
        return 0
    joint = names.index("Shield")
    if move_faces_to_shield(doc, blob, mask, joint):
        return int(mask.sum())
    node = next(nd for nd in doc["nodes"] if nd.get("name") == "tripo_part_0" and "mesh" in nd)
    offset = 0
    for prim in doc["meshes"][node["mesh"]]["primitives"]:
        attr = prim["attributes"]
        count = doc["accessors"][attr["POSITION"]]["count"]
        local = mask[offset: offset + count]
        offset += count
        if not local.any() or "JOINTS_0" not in attr:
            continue
        ids = np.array(G.get(doc, blob, attr["JOINTS_0"]), dtype=np.uint16).reshape(count, 4)
        wts = np.array(G.get(doc, blob, attr["WEIGHTS_0"]), dtype=np.float32).reshape(count, 4)
        ids[local] = [joint, 0, 0, 0]
        wts[local] = [1.0, 0.0, 0.0, 0.0]
        attr["WEIGHTS_0"] = add_accessor(doc, blob, wts)
        while len(blob) % 4:
            blob.append(0)
        start = len(blob)
        blob.extend(ids.tobytes())
        doc["bufferViews"].append({"buffer": 0, "byteOffset": start, "byteLength": ids.nbytes})
        doc["accessors"].append({"bufferView": len(doc["bufferViews"]) - 1, "componentType": 5123, "count": count, "type": "VEC4"})
        doc["buffers"][0]["byteLength"] = len(blob)
        attr["JOINTS_0"] = len(doc["accessors"]) - 1
    return int(mask.sum())


def drive(src: Path, out: Path, clips: dict, hand: str, thrust_from: str, release_frame: int, weapon_class: str = "polearm") -> dict:
    doc, blob = G.read_glb(src)
    names = {role: find_clip(doc, clip) for role, clip in clips.items()}
    polearm, bow = weapon_class == "polearm", weapon_class == "bow"
    # A thrust, a cut or a shot is posed by rule over the idle's body: Tripo's chop folds the whole body forward and hid the blow
    copy_body_motion(doc, names["attack"], names["idle"], blob)
    G.write_glb(out, doc, blob)  # the rig reads the attack's new body motion
    other = "LeftHand" if "Right" in hand else "RightHand"
    bite = fill_shield_bite(doc, blob, out, other) if any(n.get("name") == "tripo_part_2" for n in doc["nodes"]) else 0
    if bite:
        G.write_glb(out, doc, blob)
    rig = cc.Rig(str(out), "tripo_part_0", "tripo_part_1")
    if rig.weapon is None:
        raise SystemExit(2)
    d = Driver(rig, hand)
    other = "LeftHand" if "Right" in hand else "RightHand"
    has_shield = any(n.get("name") == "tripo_part_2" and "mesh" in n for n in doc["nodes"]) and \
        any(n.get("name", "").split(":")[-1] == "Shield" for n in rig.nodes)
    sd = ShieldDriver(cc.Rig(str(out), "tripo_part_0", "tripo_part_2"), other) if has_shield else None
    tracks_by = {n: t for n, t, e in rig.clips()}
    report = {"height": d.H, "release_frame": release_frame, "class": weapon_class, "shield_bite_vertices": bite,
              "thrust_from": None, "clips": {}}
    role_of = {name: role for role, name in names.items()}
    for anim in doc["animations"]:
        name = anim["name"]
        role = role_of.get(name)
        if role is None:
            continue  # a clip no role uses keeps the split stage's weapon
        dense = max(anim["samplers"], key=lambda s: doc["accessors"][s["input"]]["count"])["input"]
        times = G.get(doc, blob, dense).ravel()
        end = float(times[-1]) if len(times) else 0.0
        tracks = tracks_by[name]
        T, Q = [], []
        cut = None
        if role == "attack" and end > 0:
            cut = Draw(rig, hand, d.side) if bow else Cut(rig, hand, d.side, THRUST_KEYS if polearm else None)
        elif role == "defend" and end > 0 and bow:
            cut = Draw(rig, hand, d.side, LOWER_KEYS)
        cut = cut if cut is not None and cut.ok else None
        arm_T, arm_Q = {}, {}
        if polearm:
            base = lambda Wt, role=role: d.hold(Wt, ROLE_LEAN.get(role, ROLE_LEAN["idle"]))
        elif bow:  # upright in the hand, the attack's draw too (the arms carry it to the aim)
            base = lambda Wt, role=role: d.hold(Wt, BOW_LEAN.get(role, 0.0))
        else:
            base = d.picture
        tip = weapon_clearance(d, rig, tracks, times, base) if role in HELD_ROLES else np.zeros(len(times))
        report_tip = float(tip.max()) if len(tip) else 0.0
        release_turn, blend, drop_from, let_go = None, BLEND_FRAMES, None, None
        if role == "death" and len(times):
            hips_heights = [rig.joint_worlds(rig.pose_for(tracks, float(t)))[d.hips][1, 3] for t in times]
            later = fall_frame(hips_heights)
            if later > release_frame:  # let go as the body falls, and lie beside where it lies (not the split stage's early drop)
                drop_from = later
                W_end = rig.joint_worlds(rig.pose_for(tracks, float(times[-1])))
                f0 = d.facing(rig.joint_worlds(rig.pose_for(tracks, float(times[0]))))
                aside = unit(np.cross(UP, f0)) * (np.sign(d.side) or 1.0)
                lie_at = W_end[d.hips][:3, 3] + aside * DEATH_LANE_SHARE * d.H
                lie_at[1] = d.ground
        if role == "death" and drop_from is None and 0 < release_frame < len(times):
            # The blend into the drop is as long as the turn it makes needs: a hold half a turn from the drop over 6 frames turned the
            # goblin's weapon 47 degrees a frame (vanilla's fastest joint: 37). Smoothstep's steepest step is 1.5 times the mean.
            from scipy.spatial.transform import Rotation

            Wr = rig.joint_worlds(rig.pose_for(tracks, float(times[release_frame])))
            gap = np.degrees(np.linalg.norm(Rotation.from_matrix((Wr[d.wj] @ np.linalg.inv(d.J0))[:3, :3] @ base(Wr)[0].T).as_rotvec()))
            blend = int(min(max(BLEND_FRAMES, np.ceil(1.5 * gap / RELEASE_TURN_PER_FRAME)), release_frame))
        for k, t in enumerate(times):
            Wt = rig.joint_worlds(rig.pose_for(tracks, float(t)))
            if cut is not None:
                W2 = cut.pose(Wt, float(t) / end)
                for key, L in cut.tracks(Wt, W2).items():
                    arm_T.setdefault(key, []).append(L[:3, 3])
                    arm_Q.setdefault(key, []).append(quat(L[:3, :3]))
                Wt = W2
            if drop_from is not None and k >= drop_from:
                if let_go is None:
                    R0, P0 = held
                    R_lie = rot_between(R0 @ d.head_up, unit(f0 + 0.15 * aside)) @ R0
                    let_go = (R0, P0, R_lie, d.above_ground(R_lie, lie_at))
                R, P = lying_drop(*let_go, min(1.0, (k - drop_from + 1) / WEAPON_DROP_FRAMES))
                tr, q = d.local(Wt, R, d.above_ground(R, P))
                T.append(tr)
                Q.append(q)
                continue
            if role == "death" and drop_from is None and k >= release_frame:
                L = np.linalg.inv(Wt[d.hi]) @ Wt[d.wj]  # the split stage's drop, unchanged
                T.append(L[:3, 3])
                Q.append(quat(L[:3, :3]))
                continue
            R, P = base(Wt)
            R = d.tip_out(Wt, R, tip[k])
            if role == "attack" and end > 0 and not bow:
                s = float(t) / end
                w = smooth(s / BLEND_SHARE) * (1 - smooth((s - (1 - BLEND_SHARE)) / BLEND_SHARE))
                if cut is not None and polearm:
                    w, A = cut.at(s)[0], d.level(Wt)
                elif cut is not None:
                    w, A = cut.weapon(d, Wt, s)
                else:
                    A = d.level(Wt) if polearm else d.swing(Wt)
                R = slerp(R, A, w) if 0 < w < 1 else (A if w >= 1 else R)
            if role == "death":
                P = d.lane(Wt, P, DEATH_LANE_SHARE)
                if drop_from is None and k > release_frame - blend:
                    w = smooth((k - (release_frame - blend)) / blend)
                    S = Wt[d.wj] @ np.linalg.inv(d.J0)
                    P = d.above_ground(R, P)
                    R, release_turn = steady_blend(R, S[:3, :3], w, release_turn)
                    P = (1 - w) * P + w * (S[:3, :3] @ d.g0 + S[:3, 3])
            if polearm or bow:
                P = d.above_ground(R, P)
            held = (R, P)
            tr, q = d.local(Wt, R, P)
            T.append(tr)
            Q.append(q)
        Q = np.array(Q)
        for i in range(1, len(Q)):
            if Q[i] @ Q[i - 1] < 0:
                Q[i] = -Q[i]
        write_track(doc, blob, anim, dense, d.weapon_node, np.array(T), Q)
        if cut is not None:
            for key in arm_Q:
                AQ = np.array(arm_Q[key])
                for i in range(1, len(AQ)):
                    if AQ[i] @ AQ[i - 1] < 0:
                        AQ[i] = -AQ[i]
                write_track(doc, blob, anim, dense, cut.nodes[key], np.array(arm_T[key]), AQ)
        if sd is not None:
            arm = shield_track(sd, rig, tracks, times, role, drop_from if drop_from is not None else release_frame)
            for key, node in (("upper", sd.nodes["upper"]), ("fore", sd.nodes["fore"]), ("hand", sd.nodes["hand"]), ("shield", sd.node)):
                write_track(doc, blob, anim, dense, node, *arm[key])
        report["clips"][name] = {"role": role, "frames": len(times), "shield": sd is not None, "tip_out_max": round(report_tip, 1),
                                 "cut_by_rule": cut is not None}
    G.write_glb(out, doc, blob)
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("glb", type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--clips", required=True)
    ap.add_argument("--report", type=Path)
    ap.add_argument("--split-report", type=Path, help="the split stage's report: the death's release frame")
    ap.add_argument("--hand", default="RightHand")
    ap.add_argument("--thrust-from", default="defend", choices=[r for r in ROLES if r not in ("attack", "death")])
    ap.add_argument("--release-frame", type=int, help="the death's release frame (default: from --split-report)")
    ap.add_argument("--class", dest="weapon_class", default="polearm", choices=CLASSES, help="the weapon's rule table")
    args = ap.parse_args(argv)
    clips = parse_clips(args.clips)
    release = args.release_frame
    if release is None and args.split_report and args.split_report.is_file():
        rel = json.loads(args.split_report.read_text(encoding="utf-8")).get("release", {})
        entry = next((v for k, v in rel.items() if k.startswith(clips["death"])), {})
        release = entry.get("release_frame")
    if release is None:
        print("drive_weapon: no release frame for the death (give --split-report or --release-frame)", file=sys.stderr)
        return 2
    args.out.parent.mkdir(parents=True, exist_ok=True)
    report = drive(args.glb, args.out, clips, args.hand, args.thrust_from, int(release), args.weapon_class)
    if args.report:
        args.report.write_text(json.dumps(report, indent=1), encoding="utf-8", newline="\n")
    print(f"drive_weapon: wrote {args.out} ({len(report['clips'])} clips driven)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
