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

import clip_check as cc  # noqa: E402
from lib import tripo_arm_seat as G  # noqa: E402

UP = np.array([0.0, 1.0, 0.0])  # GLB is y-up; Tripo models face +z at rest
FRONT = np.array([0.0, 0.0, 1.0])
ROLE_LEAN = {"idle": 6.0, "move": 20.0, "defend": -8.0, "retreat": 35.0}
THRUST_DOWN = 8.0
THRUST_INWARD = 15.0
BLEND_SHARE = 0.15
DEATH_LANE_SHARE = 0.26
BLEND_FRAMES = 6
GROUND_MARGIN_SHARE = 0.005
ROLES = ("idle", "move", "attack", "defend", "retreat", "death")
# The rule tables by weapon class. A polearm (spear, pike, halberd, long axe) is carried upright with a lean per role and thrusts level
# on a braced body. A one-handed weapon (sword, axe, mace, club) keeps the picture's angle to the body in the held roles, so it hangs or
# rests as it was drawn, and in the attack follows the forearm's swing, keeping the picture's angle to the forearm: the empty-hand chop
# becomes a cut, whatever the wrist does.
CLASSES = ("polearm", "one_handed")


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
    while len(blob) % 4:
        blob.append(0)
    start = len(blob)
    blob.extend(values.tobytes())
    doc["bufferViews"].append({"buffer": 0, "byteOffset": start, "byteLength": values.nbytes})
    doc["accessors"].append({"bufferView": len(doc["bufferViews"]) - 1, "componentType": 5126, "count": len(values),
                             "type": {3: "VEC3", 4: "VEC4"}[values.shape[1]]})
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


def copy_body_motion(doc, target, source):
    """The `target` clip takes the `source` clip's samplers and channels under its own name."""

    src = next(a for a in doc["animations"] if a["name"] == source)
    dst = next(a for a in doc["animations"] if a["name"] == target)
    dst["samplers"] = [dict(s) for s in src["samplers"]]
    dst["channels"] = copy.deepcopy(src["channels"])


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


SHIELD_FACE = {"idle": 45.0, "move": 55.0, "attack": 15.0, "defend": 10.0, "retreat": 75.0, "death": 60.0}
SHIELD_DROP_FRAMES = 8
SHIELD_LIE_SHARE = 0.18


class ShieldDriver:
    """A shield cut onto its own bone `Shield` under the other hand (`split_weapon.py --cut-shield`). Bound to the hand it took the empty
    arm's turn and read as a tray carried flat before the chest, edge-on to the enemy. Here it stays where the hand carries it, upright,
    its face turned from the unit's facing toward its own side by `SHIELD_FACE` degrees for the role (near front in attack and defend,
    toward the side on the march and in a retreat). In the death it is let go at the weapon's release and lies face up on the ground
    beside the body, `SHIELD_LIE_SHARE` of the height out from the hips on its own side."""

    def __init__(self, rig, other):
        self.rig = rig
        names = {n.get("name", "").split(":")[-1]: i for i, n in enumerate(rig.nodes)}
        self.node = names["Shield"]
        self.hi, self.hips, self.sj = (rig.joints.index(names[n]) for n in (other, "Hips", "Shield"))
        fore, upper = other.replace("Hand", "ForeArm"), other.replace("Hand", "Arm")
        self.fi, self.ai = rig.joints.index(names[fore]), rig.joints.index(names[upper])
        self.nodes = {"fore": names[fore], "hand": names[other]}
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

    def facing(self, Wt):
        return unit((Wt[self.hips][:3, :3] @ np.linalg.inv(self.W0[self.hips][:3, :3]) @ FRONT) * [1, 0, 1])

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

    def local(self, Wt, R, P):
        M = np.eye(4)
        M[:3, :3], M[:3, 3] = R, P - R @ self.c0
        L = np.linalg.inv(Wt[self.hi]) @ M @ self.J0
        return L[:3, 3], quat(L[:3, :3])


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

    poses = [rig.joint_worlds(rig.pose_for(tracks, float(t))) for t in times]
    W0 = sd.W0
    turn = shield_clearance(sd, rig, poses, role)
    hand_rel = np.linalg.inv(W0[sd.fi]) @ W0[sd.hi]
    shield_rel = np.linalg.inv(W0[sd.hi]) @ W0[sd.sj]
    lie = sd.lying(poses[0], poses[-1]) if role == "death" else None
    out = {"fore": ([], []), "hand": ([], []), "shield": ([], [])}

    def add(key, L):
        out[key][0].append(L[:3, 3])
        out[key][1].append(quat(L[:3, :3]))

    for k, Wt in enumerate(poses):
        R = sd.hold(Wt, role, turn[k])[0]
        Wf = np.eye(4)
        Wf[:3, :3], Wf[:3, 3] = R @ W0[sd.fi][:3, :3], Wt[sd.fi][:3, 3]
        w = smooth((k - release_frame) / SHIELD_DROP_FRAMES) if lie is not None and k >= release_frame else 0.0
        if w > 0:
            Wf[:3, :3] = slerp(Wf[:3, :3], Wt[sd.fi][:3, :3], w)
        Wh = Wf @ hand_rel
        add("fore", np.linalg.inv(Wt[sd.ai]) @ Wf)
        add("hand", hand_rel)
        if lie is not None and k >= release_frame:
            Wr = poses[release_frame]
            Wf0 = np.eye(4)
            Wf0[:3, :3], Wf0[:3, 3] = sd.hold(Wr, role, turn[release_frame])[0] @ W0[sd.fi][:3, :3], Wr[sd.fi][:3, 3]
            S0 = Wf0 @ hand_rel @ shield_rel  # the shield where it was let go
            M = np.eye(4)
            M[:3, :3] = slerp(S0[:3, :3] @ np.linalg.inv(sd.J0[:3, :3]), lie[0], w)
            c_from = S0[:3, :3] @ np.linalg.inv(sd.J0[:3, :3]) @ sd.c0 + (S0[:3, 3] - S0[:3, :3] @ np.linalg.inv(sd.J0[:3, :3]) @ sd.J0[:3, 3])
            P = (1 - w) * c_from + w * lie[1]
            M[:3, 3] = P - M[:3, :3] @ sd.c0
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


def drive(src: Path, out: Path, clips: dict, hand: str, thrust_from: str, release_frame: int, weapon_class: str = "polearm") -> dict:
    doc, blob = G.read_glb(src)
    names = {role: find_clip(doc, clip) for role, clip in clips.items()}
    polearm = weapon_class == "polearm"
    if polearm:
        copy_body_motion(doc, names["attack"], names[thrust_from])
    G.write_glb(out, doc, blob)  # the rig reads the attack's new body motion
    rig = cc.Rig(str(out), "tripo_part_0", "tripo_part_1")
    if rig.weapon is None:
        raise SystemExit(2)
    d = Driver(rig, hand)
    other = "LeftHand" if "Right" in hand else "RightHand"
    has_shield = any(n.get("name") == "tripo_part_2" and "mesh" in n for n in doc["nodes"]) and \
        any(n.get("name", "").split(":")[-1] == "Shield" for n in rig.nodes)
    sd = ShieldDriver(cc.Rig(str(out), "tripo_part_0", "tripo_part_2"), other) if has_shield else None
    tracks_by = {n: t for n, t, e in rig.clips()}
    report = {"height": d.H, "release_frame": release_frame, "class": weapon_class,
              "thrust_from": names[thrust_from] if polearm else None, "clips": {}}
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
        base = (lambda Wt, role=role: d.hold(Wt, ROLE_LEAN.get(role, ROLE_LEAN["idle"]))) if polearm else d.picture
        tip = weapon_clearance(d, rig, tracks, times, base) if role in HELD_ROLES else np.zeros(len(times))
        report_tip = float(tip.max()) if len(tip) else 0.0
        for k, t in enumerate(times):
            Wt = rig.joint_worlds(rig.pose_for(tracks, float(t)))
            if role == "death" and k >= release_frame:
                L = np.linalg.inv(Wt[d.hi]) @ Wt[d.wj]  # the split stage's drop, unchanged
                T.append(L[:3, 3])
                Q.append(quat(L[:3, :3]))
                continue
            R, P = base(Wt)
            R = d.tip_out(Wt, R, tip[k])
            if role == "attack" and end > 0:
                s = float(t) / end
                w = smooth(s / BLEND_SHARE) * (1 - smooth((s - (1 - BLEND_SHARE)) / BLEND_SHARE))
                A = d.level(Wt) if polearm else d.swing(Wt)
                R = slerp(R, A, w) if 0 < w < 1 else (A if w >= 1 else R)
            if role == "death":
                P = d.lane(Wt, P, DEATH_LANE_SHARE)
                if k > release_frame - BLEND_FRAMES:
                    w = smooth((k - (release_frame - BLEND_FRAMES)) / BLEND_FRAMES)
                    S = Wt[d.wj] @ np.linalg.inv(d.J0)
                    P = d.above_ground(R, P)
                    R = slerp(R, S[:3, :3], w)
                    P = (1 - w) * P + w * (S[:3, :3] @ d.g0 + S[:3, 3])
            if polearm:
                P = d.above_ground(R, P)
            tr, q = d.local(Wt, R, P)
            T.append(tr)
            Q.append(q)
        Q = np.array(Q)
        for i in range(1, len(Q)):
            if Q[i] @ Q[i - 1] < 0:
                Q[i] = -Q[i]
        write_track(doc, blob, anim, dense, d.weapon_node, np.array(T), Q)
        if sd is not None:
            arm = shield_track(sd, rig, tracks, times, role, release_frame)
            for key, node in (("fore", sd.nodes["fore"]), ("hand", sd.nodes["hand"]), ("shield", sd.node)):
                write_track(doc, blob, anim, dense, node, *arm[key])
        report["clips"][name] = {"role": role, "frames": len(times), "shield": sd is not None, "tip_out_max": round(report_tip, 1)}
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
