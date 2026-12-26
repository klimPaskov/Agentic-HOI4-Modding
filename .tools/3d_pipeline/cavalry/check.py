"""Check both halves as one unit. Distances use the exported rider height unless specified."""

from __future__ import annotations

import json

import numpy as np

from armed import check_unit, class_clips
from armed.soldier import ROLES, Stop
from cavalry.fall import RELEASE
from cavalry.horse import torso_vertices
from cavalry.preview import clips
from cavalry.stirrups import flank_gap, plate_gap
from lib import pdx_deform as deform
from tripo.clip_check import InsideTest, points_inside_skin


def metadata(path, treads, rifle, irons):
    data = {"treads": {s: v.tolist() for s, v in treads.items()}, "rifle": rifle,
            "roles": {r: {"let_go_frame": RELEASE + 1 if r == "death" else None} for r in ROLES}}
    data["stirrups"] = irons.tolist()
    (path.parent / "class_clips.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    if not rifle:
        b = class_clips.Body(path)
        weapon = path.parent / "weapon.json"
        info = json.loads(weapon.read_text(encoding="utf-8"))
        info["line"] = (b.shaft[1] * [1, 1, -1]).tolist()
        weapon.write_text(json.dumps(info), encoding="utf-8")


def mount_edges(horse, scale):
    """Use the rider's tear limits on the horse as well, at the horse's own scale."""
    edges = deform.mesh_edges(horse)
    a, b = edges.T
    rest = np.linalg.norm(horse.positions[a] - horse.positions[b], axis=1)
    return edges, np.maximum(3 * rest, .05 * horse.height) * scale


def torn_edges(points, edges, limit):
    a, b = edges.T
    return int(np.count_nonzero(np.linalg.norm(points[a] - points[b], axis=1) > limit))


class Check(check_unit.Check):
    """Reuse the armed check on the fitted body and compare contacts in the actual game assembly."""

    def inspect(self, pose):
        r = check_unit.Role(self, pose.role)
        self.wrists(r)
        self.torn_skin(r)
        self.jerks(r)
        rifle = self.told["rifle"]
        if rifle and r.name == "attack":
            # Defend is a rear with the weapon carried across the chest.
            self.sight_line(r)
        for k in range(r.n):
            self.gun_in_body(r, k)
            if k not in r.held:
                continue
            self.hands_in_body(r, k)
            for side in ("Right", "Left") if rifle else ("Right",):
                self.fist_holds(r, side, k)
            if rifle and r.name == "attack":
                self.butt_at_shoulder(r, k)
        if not rifle and r.name == "attack":
            self.thrust(pose, r)
        self.contacts(pose, r)

    def thrust(self, pose, r):
        """Measure the hand relative to the saddle, so galloping alone cannot count as a thrust."""
        reach = np.array([-self.joint(m, "RightHand")[2] for m in r.M]) / pose.rider.height
        hit = int(reach.argmax())
        start = max(0, hit - round(.23 * pose.fps))
        travel = (reach[hit] - reach[start:hit + 1].min()) * 100
        self.keep("lance hand thrust %", travel)
        if travel < 24:
            self.bad(r.name, "weak lance thrust, hand advance %", travel, hit)
        shaft = r.M[hit, self.bones.index("Weapon"), :3, :3] @ np.asarray(self.gun["line"])
        forward = -pose.saddles[hit, 2, :3] @ shaft / pose.rs
        angle = np.degrees(np.arccos(np.clip(forward, -1, 1)))
        self.keep("lance angle at impact deg", angle)
        if angle > 12:
            self.bad(r.name, "lance not couched at impact, degrees", angle, hit)

    def contacts(self, pose, r):
        if pose.frames != r.n or not np.allclose(pose.rm, r.M):
            raise Stop(f"rider motion changed during export of {pose.role}, rebuild in an empty work folder")
        if r.name != "death":
            for matrices in (pose.hm, pose.rm):
                if not np.allclose(matrices[0], matrices[-1], atol=1e-5):
                    self.faults.append(f"{r.name} does not return to its starting pose")
        names = np.array(pose.rider.bones)[deform.dominant_bones(pose.rider)]
        lead = np.array(pose.horse.bones)[deform.dominant_bones(pose.horse)]
        H = pose.rider.height * pose.rs * pose.hs
        self.keep("standing rider map height", H)
        self.keep("horse map height", pose.horse.height * pose.hs)
        bind = np.linalg.inv(pose.horse.inverse_bind[pose.horse.bones.index("Saddle_Node")])
        self.keep("saddle map height", bind[1, 3] * pose.hs)
        edges, limit = mount_edges(pose.horse, pose.hs)
        for k in range(pose.frames):
            h, body, weapon, *shield = pose.points(k)
            torn = torn_edges(h, edges, limit)
            self.keep("torn horse edges", torn)
            if torn > check_unit.LIMIT["torn"]:
                self.bad(r.name, "torn horse skin, check leg and tail weights, edges", torn, k)
            low = min(p[:, 1].min() for p in (h, body, weapon, *shield)) / H
            self.keep("below ground %", -low * 100)
            if low < -.005:
                self.bad(r.name, "under the ground %", -low * 100, k)
            self.boots(pose, k, h, body, names, seated=k in r.held)
            if shield:
                self.shield_contact(pose, k, body, names, shield[0])
            self.clearance(pose, k, h, body, names, weapon, shield)
            if r.name == "death":
                r.skin[k] = (r.skin[k] @ pose.saddles[k, :3, :3].T + pose.saddles[k, :3, 3]) / pose.rs
                if k == r.n - 1:
                    torso = torso_vertices(lead, self.told["stirrups"])
                    gap = h[torso, 1].min() / (pose.horse.height * pose.hs)
                    self.keep("fallen horse torso gap %", gap * 100)
                    if gap > .01:
                        self.bad(r.name, "the horse is propped up off the ground %", gap * 100, k)
                    self.dead_man_lies(r)
                    self.gun_falls(r)
                    if not self.told["rifle"]:
                        self.lance_drop(pose, r)

    def lance_drop(self, pose, r):
        """A tip can be moving while the butt hangs in midair, even if the last frame passes."""
        start = r.go - 1
        after = min(r.n - 1, start + round(.2 * pose.fps))
        low = [r.skin[j][self.on, 1].min() for j in (start, after)]
        drop = (low[0] - low[1]) / pose.rider.height
        self.keep("lance butt drop after 0.2 s %", 100 * drop)
        if low[1] > .02 * pose.rider.height and drop < .04:
            self.bad(r.name, "lance hangs after release, drop %", 100 * drop, after)

    def shield_contact(self, pose, k, body, names, plate):
        """The horse can be clear while the shield passes through its owner's thigh."""
        if pose.role != "death":
            up = pose.saddles[k, :3, 1] * [1, 1, -1] / pose.rs
            head = body[names == "Head"]
            chin = np.quantile(head @ up, .02)
            rim = ((plate @ up).max() - chin) * 100 / (pose.rider.height * pose.rs * pose.hs)
            self.keep("shield rim above chin %", rim)
            if rim > 1:
                self.bad(pose.role, "shield covers face, height above chin %", rim, k)
        free = ~np.isin(names, ["LeftArm", "LeftForeArm", "LeftHand"])
        faces = pose.rider.triangles
        outside_sleeve = faces[free[faces].all(1)]
        samples = np.vstack((plate, plate[pose.models["shield"][0].triangles].mean(axis=1)))
        overlap = points_inside_skin(samples, body, outside_sleeve).mean() * 100
        self.keep("shield through rider %", overlap)
        if overlap > (0. if pose.role == "death" else 1.):
            self.bad(pose.role, "shield through rider %", overlap, k)
        if pose.role == "death":
            # A thin rim can admit the top of the knee between samples.
            shield = InsideTest(plate[pose.models["shield"][0].triangles])
            hits = int(shield(body[free]).sum())
            self.keep("body samples inside released shield", hits)
            if hits:
                self.bad(pose.role, "body samples inside shield", hits, k)

    def boots(self, pose, k, horse, points, names, seated):
        # Actual soles measured around the tread in the moving reference frame.
        node = pose.horse.bones.index("Saddle_Node")
        m = pose.hm[k, node]
        p = (points * [1, 1, -1] / pose.hs - m[:3, 3]) @ m[:3, :3]
        H = pose.rider.height * pose.rs
        # Compare an exiting boot with the moving iron, in the same saddle frame.
        mount = None
        if not seated or (k == 0 and pose.role == "idle"):
            mount = (horse * [1, 1, -1] / pose.hs - m[:3, 3]) @ m[:3, :3]
        for side, tread in self.told["treads"].items():
            foot = p[np.isin(names, [side + "Foot", side + "ToeBase"])] - tread
            if not seated:
                self.stirrup(pose, p, mount, names, side, tread, H, k)
                continue
            near = foot[np.linalg.norm(foot[:, [0, 2]], axis=1) < .043 * H]
            gap = abs(near[:, 1].min()) / H if len(near) else 1.
            self.keep(f"{side} sole gap %", gap * 100)
            if gap > .01:
                self.bad(pose.role, f"{side} boot off the stirrup %", gap * 100, k)
            if k == 0 and pose.role == "idle":
                self.stirrup(pose, p, mount, names, side, tread, H, k)

    def stirrup(self, pose, body, mount, names, side, tread, height, k):
        """Check contact on the actual exported plate. Also test both arms above it."""
        foot = np.isin(names, [side + "Foot", side + "ToeBase"])
        faces = pose.rider.triangles
        boot = body[faces[foot[faces].all(1)]] - tread
        select = np.zeros(len(pose.horse.positions), bool)
        select[self.told["stirrups"]] = True
        select &= pose.horse.positions[:, 0] * tread[0] > 0
        faces = pose.horse.triangles
        iron = mount[faces[select[faces].all(1)]] - tread
        points = np.vstack((iron[:, 0], iron.mean(1), (iron[:, 1] + iron[:, 2]) / 2))
        above = points if pose.role == "death" else points[points[:, 1] > .004 * height]
        hits = int(InsideTest(boot)(above).sum())
        self.keep(f"{side} stirrup samples inside boot", hits)
        if hits:
            self.bad(pose.role, f"{side} stirrup runs through boot, samples", hits, k)
        if pose.role == "death":
            return
        flank = mount[faces[~select[faces].any(1)]]
        overlap = -flank_gap(body[foot], flank, np.sign(tread[0])) / height
        self.keep(f"{side} boot through flank %", max(0., 100 * overlap))
        if overlap > .002:
            self.faults.append(f"{side} heel inside the horse. Check the saddle blanket and stirrup width")
        gap = abs(plate_gap(boot, iron, pose.horse.height)) / height
        self.keep(f"{side} plate gap %", gap * 100)
        if gap > .004:
            self.faults.append(f"{side} boot misses the plate. Check the stirrup tread and the boot sole")

    def clearance(self, pose, k, h, body, names, weapon, shield):
        inside = InsideTest(h[pose.horse.triangles])
        # The knee can be narrower than the tread on an armoured horse. Compare it
        # with the moving horse itself, in the same frame and scale as the hands.
        knees = [pose.rider.bones.index(side + "Leg") for side in ("Left", "Right")]
        world = pose.saddles[k] @ pose.rm[k, knees] @ pose.bind[knees]
        if inside(world[:, :3, 3] * [1, 1, -1] * pose.hs).any():
            self.bad(pose.role, "knee inside horse", 1., k)
        boots = body[np.isin(names, ["LeftFoot", "RightFoot", "LeftToeBase", "RightToeBase"])]
        shins = body[np.isin(names, ["LeftLeg", "RightLeg"])]
        for label, p, limit in [("weapon", weapon, 1.), ("hand", body[np.isin(names, ["LeftHand", "RightHand"])], 5.),
                                 ("boot", boots, 1.), ("shin", shins, 0.), *[("shield", q, 1.) for q in shield]]:
            sample = p if label == "shin" else p[::max(1, len(p) // 500)]
            percent = inside(sample).mean() * 100
            self.keep(f"{label} through horse %", percent)
            if percent > limit:
                self.bad(pose.role, f"{label} through horse %", percent, k)

    def pair(self, unit):
        self.fists_closed()
        if self.told["rifle"]:
            self.firing_grip()
        for pose in clips(unit):
            self.inspect(pose)
        for (role, what), events in self.seen.items():
            value, frame = max(events)
            self.faults.append(f"{role}: {what} {value:.2f} on frame {frame + 1} ({len(events)} frames)")
        return self.faults


def check(unit):
    result = Check(unit / "armed")
    faults = result.pair(unit)
    report = {"measurements": result.note, "faults": faults}
    if getattr(result, "trigger_review", False):
        report["review"] = "No distinct trigger guard. Check the grip marker or review/hands.png before reusing this weapon."
        print(report["review"], flush=True)
    (unit / "check.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    if faults:
        raise Stop("mounted check failed. Review the affected poses and source fit.\n" + "\n".join(faults))
    print("PASS mounted checks, six paired actions including the fall", flush=True)
