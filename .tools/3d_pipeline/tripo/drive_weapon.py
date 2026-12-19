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


def drive(src: Path, out: Path, clips: dict, hand: str, thrust_from: str, release_frame: int) -> dict:
    doc, blob = G.read_glb(src)
    names = {role: find_clip(doc, clip) for role, clip in clips.items()}
    copy_body_motion(doc, names["attack"], names[thrust_from])
    G.write_glb(out, doc, blob)  # the rig reads the attack's new body motion
    rig = cc.Rig(str(out), "tripo_part_0", "tripo_part_1")
    if rig.weapon is None:
        raise SystemExit(2)
    d = Driver(rig, hand)
    tracks_by = {n: t for n, t, e in rig.clips()}
    report = {"height": d.H, "release_frame": release_frame, "thrust_from": names[thrust_from], "clips": {}}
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
        for k, t in enumerate(times):
            Wt = rig.joint_worlds(rig.pose_for(tracks, float(t)))
            if role == "death" and k >= release_frame:
                L = np.linalg.inv(Wt[d.hi]) @ Wt[d.wj]  # the split stage's drop, unchanged
                T.append(L[:3, 3])
                Q.append(quat(L[:3, :3]))
                continue
            R, P = d.hold(Wt, ROLE_LEAN.get(role, ROLE_LEAN["idle"]))
            if role == "attack" and end > 0:
                s = float(t) / end
                w = smooth(s / BLEND_SHARE) * (1 - smooth((s - (1 - BLEND_SHARE)) / BLEND_SHARE))
                R = slerp(R, d.level(Wt), w) if 0 < w < 1 else (d.level(Wt) if w >= 1 else R)
            if role == "death":
                P = d.lane(Wt, P, DEATH_LANE_SHARE)
                if k > release_frame - BLEND_FRAMES:
                    w = smooth((k - (release_frame - BLEND_FRAMES)) / BLEND_FRAMES)
                    S = Wt[d.wj] @ np.linalg.inv(d.J0)
                    P = d.above_ground(R, P)
                    R = slerp(R, S[:3, :3], w)
                    P = (1 - w) * P + w * (S[:3, :3] @ d.g0 + S[:3, 3])
            P = d.above_ground(R, P)
            tr, q = d.local(Wt, R, P)
            T.append(tr)
            Q.append(q)
        Q = np.array(Q)
        for i in range(1, len(Q)):
            if Q[i] @ Q[i - 1] < 0:
                Q[i] = -Q[i]
        channels = {c["target"]["path"]: anim["samplers"][c["sampler"]] for c in anim["channels"] if c["target"]["node"] == d.weapon_node}
        for path, values in (("translation", np.array(T)), ("rotation", Q)):
            if path not in channels:
                anim["samplers"].append({"input": dense, "output": 0, "interpolation": "LINEAR"})
                anim["channels"].append({"sampler": len(anim["samplers"]) - 1, "target": {"node": d.weapon_node, "path": path}})
                channels[path] = anim["samplers"][-1]
            channels[path]["input"] = dense
            channels[path]["output"] = add_accessor(doc, blob, values)
        report["clips"][name] = {"role": role, "frames": len(times)}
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
    report = drive(args.glb, args.out, clips, args.hand, args.thrust_from, int(release))
    if args.report:
        args.report.write_text(json.dumps(report, indent=1), encoding="utf-8", newline="\n")
    print(f"drive_weapon: wrote {args.out} ({len(report['clips'])} clips driven)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
