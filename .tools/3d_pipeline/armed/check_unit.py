"""check_unit.py <folder of a built unit> [more]: the measured check over every frame of the six clips. No picture, no model, some seconds a unit.

Prints one line for each fault and PASS or FAIL. A unit goes to a reviewer only after PASS. Lengths are in percent of the body's height."""

import json
import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

K = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(K), str(K / "tripo")]
import clip_check as cc
from lib import pdx_deform as D

FPS = 30.0
ROLES = ("idle", "move", "attack", "defend", "retreat", "death")
SIDES = ("Right", "Left")
LIMIT = dict(ground=1.0,  # body over or under the ground, in clips where he stands
             dead_part=4.0, dead_arm=5.0,  # lowest point of any limb, trunk or head of a dead man over the ground
             thing_lies=1.5,  # the fallen gun over or under the ground
             fall=0.60,  # seconds from the hand to the ground
             fist=1.6,  # middle of a fist to the middle of the gun: a gun is not round, sights and bolt lie on one side
             closed=8,  # of 12 sides of the gun that have hand near them
             in_arm=1.0, in_legs=2.0, stock_in_legs=1., in_head=4.0, in_trunk=6.0,  # share of the gun inside each, percent of its points. A cheek rests on the stock
             butt=2.5, press=1.5,  # butt to the shoulder when he aims, and the end of the stock that may press into the cloth there
             hand=10.0,  # share of a hand inside the rest of the body
             torn=8, joint=48.0, wrist=75.0)
PARTS = {"legs": ("UpLeg", "Leg"), "feet": ("Foot", "ToeBase"), "arms": ("Arm", "ForeArm"), "hands": ("Hand",), "trunk": ("Hips", "Spine", "Spine01", "Spine02", "Shoulder"), "head": ("neck", "Neck", "Head")}
PAIRED = ("legs", "feet", "arms", "hands")


def unit(v): return v / max(float(np.linalg.norm(v)), 1e-12)


def base(name): return name.replace("Left", "").replace("Right", "")


class Role:
    """One clip: the joints and the skin of every frame. `go` is the frame in which the gun leaves the hands."""

    def __init__(self, unit_, name):
        self.name = name; self.M = D.skinning_matrices(unit_.m, D.load_anim(next(unit_.folder.glob(f"*_{name}.anim")))); self.n = len(self.M); go = unit_.told["roles"][name].get("let_go_frame") if name == "death" else None
        self.go = self.n if go is None else go; self.held = range(min(self.go, self.n)); self.skin = [D.skin(unit_.m, x) for x in self.M]


class Check:
    """The body with its gun, the faults that were seen, and the worst value of everything that was measured."""

    def __init__(self, folder):
        read = lambda name: json.loads((folder / name).read_text(encoding="utf-8"))
        self.folder = folder; m = self.m = D.load_mesh(min(folder.glob("*.mesh"), key=lambda q: len(q.name))); self.P = m.positions; self.H = float(m.height); self.bones = [b.split(":")[-1] for b in m.bones]; self.bind = np.linalg.inv(m.inverse_bind); self.lead = m.joints[np.arange(len(self.P)), m.weights.argmax(1)]; self.name = np.array(self.bones)[self.lead]
        self.grips, self.told, self.gun = read("grips.json"), read("class_clips.json"), read("weapon.json"); self.on = self.name == "Weapon"; self.body = ~np.isin(self.name, ["Weapon", "Shield"]); T = m.triangles; self.skin_t = T[self.body[T].all(1)]; self.gun_t = T[self.on[T].all(1)]
        line = unit(np.array(self.gun["line"])); s = np.concatenate([self.P[self.on], self.P[self.gun_t].mean(1)]) @ line; self.from_butt = (s - s.min()) / self.H * 100
        self.of = {k: np.array([base(n) in v for n in self.name]) & self.body for k, v in PARTS.items()}; self.faults, self.seen, self.note = [], {}, {}

    def bad(self, role, what, value, frame): self.seen.setdefault((role, what), []).append((float(value), int(frame)))

    def keep(self, what, value): self.note[what] = max(self.note.get(what, -1e9), float(value))

    def joint(self, M, bone): i = self.bones.index(bone); return (M[i] @ self.bind[i])[:3, 3]

    def middle(self, M, side): return (M[self.bones.index(side + "Hand")] @ np.append(self.grips[side]["middle"], 1))[:3]

    def outside_fists(self, M, points): return np.all([np.linalg.norm(points - self.middle(M, s), axis=1) > 0.055 * self.H for s in self.grips], 0)

    # the closed shape of each fist, once: it does not change in the clips
    def fists_closed(self):
        for s, g in self.grips.items():
            P, H, T = self.P, self.H, self.m.triangles; own = (self.lead == self.bones.index(s + "Hand")) & (np.linalg.norm(P - np.array(g["middle"]), axis=1) < 0.11 * H); t = T[own[T].all(1)]; l = unit(np.array(g["line"])); u = unit(np.cross(l, [0.3, 1, 0.2])); w = np.cross(l, u)
            uv = np.array([(i, j, 6 - i - j) for i in range(7) for j in range(7 - i)], float) / 6; q = np.einsum("ui,tij->utj", uv, P[t]).reshape(-1, 3) - np.array(g["middle"]); a = np.arctan2(q @ w, q @ u); r = np.linalg.norm(q - (q @ l)[:, None] * l, axis=1); near = (np.abs(q @ l) < 0.030 * H) & (r < (g["radius"] + 0.011) * H)
            n = np.unique(np.floor((a[near] + np.pi) / (np.pi / 6))).size; self.keep(f"{s.lower()} fist closed on 12 sides", n)
            if n < LIMIT["closed"]: self.faults.append(f"{s.lower()} fist is open: hand on {n} of 12 sides of the gun")

    def on_the_ground(self, r):
        low = np.array([q[self.body, 1].min() for q in r.skin]) / self.H * 100
        for k in range(r.n):
            if low[k] < -LIMIT["ground"]: self.bad(r.name, "body under the ground", -low[k], k)
            if r.name in ("idle", "attack", "defend", "death") and low[k] > LIMIT["ground"]: self.bad(r.name, "body over the ground", low[k], k)
        if r.name != "defend": return
        for s in ("Left", "Right"):  # both soles bear him, unless he kneels
            on = np.isin(self.name, [s + "Foot", s + "ToeBase"]); v = max(q[on, 1].min() for q in r.skin) / self.H * 100
            if v > 2 * LIMIT["ground"]: self.bad(r.name, s.lower() + " foot in the air", v, 0)

    def dead_man_lies(self, r):
        for part, on in self.of.items():
            for s in ("Left", "Right") if part in PAIRED else ("",):
                own = on & np.array([x.startswith(s) for x in self.name]) if s else on
                if not own.any(): continue
                v = float(r.skin[-1][own, 1].min() / self.H * 100); self.keep("dead " + part + " over ground", v)
                if v > LIMIT["dead_arm" if part in ("arms", "legs") else "dead_part"]: self.bad(r.name, f"dead man's {s.lower()} {part} over the ground".replace("  ", " "), v, r.n - 1)

    def collapse(self, r):
        """Check the fall itself, then watch the landing through the last exported frame."""
        track = lambda bone: np.array([self.joint(m, bone) for m in r.M]) / self.H
        head, hips = track("Head"), track("Hips")
        third = (r.n - 1) // 3
        loss = head[0, 1] - head[third, 1]
        sway = np.ptp(hips[:, 0])
        self.keep("head drop at one third %", 100 * loss)
        self.keep("sideways fall %", 100 * sway)
        if loss < .12:
            self.bad(r.name, "still upright after a third, head drop %", 100 * loss, third)
        if sway < .02:
            self.bad(r.name, "hips fall straight down, lateral travel %", 100 * sway, r.n - 1)
        flex = []
        for side in SIDES:
            hip, knee, foot = (track(side + q) for q in ("UpLeg", "Leg", "Foot"))
            angle = [np.arccos(np.clip(unit(a) @ unit(b), -1, 1)) for a, b in zip(knee - hip, foot - knee)]
            flex.append(np.degrees(angle))
        gap = np.abs(flex[0] - flex[1])
        self.keep("knee angle difference during fall", gap[:2*third].max())
        if gap[:2*third].max() < 15:
            self.bad(r.name, "both knees buckle together, maximum difference in degrees", gap[:2*third].max(), third)
        if gap[-1] < 12:
            self.bad(r.name, "both legs finish alike, knee angle difference", gap[-1], r.n - 1)
        self.landing(r)

    def landing(self, r):
        """After first contact the limbs may settle, but must not lift off again."""
        clearance = {}
        for part, mask in self.of.items():
            for side in SIDES if part in PAIRED else ("",):
                own = mask & np.char.startswith(self.name, side)
                if own.any():
                    y = [x[own, 1].min() for x in r.skin]
                    clearance[(side + " " + part).strip()] = np.asarray(y) * 100 / self.H
        grounded = np.maximum.reduce([clearance[key] for key in ("trunk", "Left feet", "Right feet")])
        contact = np.flatnonzero(grounded < 2.)
        if not len(contact):
            self.bad(r.name, "chest and feet never settle on the ground, clearance %", grounded.min(), grounded.argmin())
            return
        start = contact[0]
        for part, heights in clearance.items():
            rebound = heights[start:] - np.minimum.accumulate(heights[start:])
            self.keep("rise after landing %", rebound.max())
            if rebound.max() > LIMIT["ground"]:
                self.bad(r.name, f"rise after landing ({part}), percent of height", rebound.max(), start + rebound.argmax())

    def running(self, r):
        """A low retreat needs a grounded support phase on each side and a repeating stride."""
        for side in SIDES:
            sole = np.isin(self.name, [side + "Foot", side + "ToeBase"])
            height = np.array([x[sole, 1].min() for x in r.skin]) / self.H * 100
            self.keep("retreat sole clearance %", height.max())
            if height.max() > 12:
                self.bad(r.name, f"{side} foot lifts too high, percent of height", height.max(), height.argmax())
            if (height <= 1.).mean() < .25:
                self.bad(r.name, f"{side} foot lacks a support phase, contact %", (height <= 1.).mean()*100, height.argmin())
            seam = np.linalg.norm(r.skin[-1][sole] - r.skin[0][sole], axis=1).max() / self.H * 100
            if seam > 1:
                self.bad(r.name, f"{side} foot jumps at the loop, percent of height", seam, r.n - 1)

    def gun_falls(self, r):
        y = np.array([q[self.on, 1].min() for q in r.skin]) / self.H * 100; cen = np.array([q[self.on].mean(0) for q in r.skin]); still = next((k for k in range(r.go, r.n) if np.linalg.norm(cen[k:] - cen[-1], axis=1).max() < 0.006 * self.H), r.n - 1); sec = (still - r.go + 1) / FPS; self.keep("Weapon falls s", sec); self.keep("Weapon lies at", y[-1])
        if sec > LIMIT["fall"]: self.bad(r.name, "the gun falls too slowly, seconds", sec, still)
        if y.min() < -LIMIT["ground"]:
            self.bad(r.name, "the gun goes underground, percent of height", -y.min(), y.argmin())
        if y[-1] > LIMIT["thing_lies"]: self.bad(r.name, "the gun hangs over the ground", y[-1], r.n - 1)
        top = float(np.median(r.skin[-1][self.on, 1]) / self.H * 100)
        if top > 7: self.bad(r.name, "the gun does not lie flat, middle over ground", top, r.n - 1)

    def outline(self, x, height):
        """Where the faces of the gun cross the plane of a fist."""
        pts = []
        for tr, z in zip(x, height):
            for i, j in ((0, 1), (1, 2), (2, 0)):
                if z[i] * z[j] < 0: w = z[i] / (z[i] - z[j]); pts.append(tr[i] * (1 - w) + tr[j] * w)
        return np.array(pts)

    def spin(self, r, k):
        """How many degrees the gun turns next to frame k. In the few frames of a fast swing nobody sees two percent."""
        i = self.bones.index("Weapon"); return max([float(np.degrees(np.arccos(np.clip((np.trace(r.M[x][i][:3, :3].T @ r.M[x + 1][i][:3, :3]) - 1) / 2, -1, 1)))) for x in (k - 1, k) if 0 <= x < r.n - 1] or [0])

    def fist_holds(self, r, s, k):
        """The gun where it passes this fist: the middle of its outline lies in the middle of the fist."""
        ln = unit(r.M[k][self.bones.index(s + "Hand")][:3, :3] @ unit(np.array(self.grips[s]["line"]))); x = r.skin[k][self.gun_t] - self.middle(r.M[k], s); height = x @ ln; hit = (height.min(1) < 0) & (height.max(1) > 0) & (np.linalg.norm(x.mean(1), axis=1) < 0.12 * self.H)
        if not hit.any(): self.bad(r.name, f"{s.lower()} fist holds nothing", 99, k); return
        pts = self.outline(x[hit], height[hit]); pts = pts - (pts @ ln)[:, None] * ln; near = pts[np.linalg.norm(pts, axis=1) < 0.045 * self.H]
        if not len(near): self.bad(r.name, f"{s.lower()} fist beside the gun", 9, k); return
        u = unit(np.cross(ln, [0.3, 1, 0.2])); w = np.cross(ln, u); c = np.array([(near @ u).max() + (near @ u).min(), (near @ w).max() + (near @ w).min()]) / 2; off = float(np.linalg.norm(c) / self.H * 100); self.keep(f"{s.lower()} fist off", off)
        if off > max(LIMIT["fist"], 2.2 if self.spin(r, k) > 12 else 0): self.bad(r.name, f"{s.lower()} fist off the middle of the gun", off, k)

    def firing_grip(self):
        """Check reach on the actual stock even when its centre runs through a closed hand."""
        from armed.stock_fit import guard_edge, index_reach

        side = self.bones[self.m.parents[self.bones.index("Weapon")]].removesuffix("Hand")
        hand = self.grips[side]
        units = self.gun.get("units_per_metre", self.H / 1.8)
        line, top = np.asarray(self.gun["line"]), np.asarray(self.gun["top"])
        axes = np.column_stack([np.cross(line, top), line, top])
        local = (self.P - self.gun["grip"]) @ axes / units
        faces = self.gun_t
        a, b = local[np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]).T]
        bar = guard_edge((a, b), 0.)
        if bar is None:
            # Straight stocks and long levers have no identifiable loop.
            self.trigger_review = True
            return
        reach = index_reach(self.P[self.name == side + "Hand"], hand["middle"], hand["line"], units)
        gap = 1000 * (bar - reach)
        self.keep("trigger guard to finger mm", gap)
        if gap > 18 or gap < -12:
            reason = "beyond the finger" if gap > 0 else "inside the firing hand"
            self.faults.append(f"the trigger guard lies {abs(gap):.0f} mm {reason}. Check the grip marker")

    def sight_line(self, r):
        """A chin-height rifle can pass a shoulder check. Check the estimated eye against the sights."""
        from armed.rifle_aim import front_sight

        weapon = self.bones.index("Weapon")
        head = self.bones.index("Head")
        left = self.bones[self.m.parents[weapon]] == "LeftHand"
        eye = self.bind[head][:3, 3] + self.H * np.array([.018 if left else -.018, .044, -.063])
        grip, line, top = (np.array(self.gun[q]) for q in ("grip", "line", "top"))
        sight = front_sight(self.P[self.on], grip, line, top, self.H)
        for k in r.held:
            hand = r.M[k][weapon]
            origin = (hand @ np.append(grip, 1))[:3]
            gaze = (r.M[k][head] @ np.append(eye, 1))[:3]
            level = (gaze - origin) @ (hand[:3, :3] @ top) / self.H
            gap = 100 * abs(level - sight)
            self.keep("eye to sight height %", gap)
            offset = 100 * abs((gaze - origin) @ (hand[:3, :3] @ np.cross(top, line))) / self.H
            self.keep("eye beside sights %", offset)
            if offset > 3.:
                self.bad(r.name, "sights too far to the side of the estimated eye, percent", offset, k)
            if gap > 3.:
                self.bad(r.name, "sights away from estimated eye height, percent", gap, k)

    def wrists(self, r):
        for k in r.held:
            for s in SIDES:
                e, h, i = self.joint(r.M[k], s + "ForeArm"), self.joint(r.M[k], s + "Hand"), self.bones.index(s + "Hand"); ax = unit(r.M[k][i][:3, :3] @ unit(self.bind[i][:3, 3] - self.bind[self.bones.index(s + "ForeArm")][:3, 3])); a = float(np.degrees(np.arccos(np.clip(ax @ unit(h - e), -1, 1)))); self.keep(f"{s.lower()} wrist deg", a)
                if a > LIMIT["wrist"]: self.bad(r.name, f"{s.lower()} wrist bent, degrees", a, k)

    def gun_in_body(self, r, k):
        X = r.skin[k]
        W = np.vstack([X[self.on], X[self.gun_t].mean(1)])
        # Only the hand closing around the stock, including the instant it opens, may obscure a contact.
        free = self.outside_fists(r.M[k], W) if k <= r.go else np.ones(len(W), dtype=bool)
        if r.name in ("attack", "defend"): free &= self.from_butt > LIMIT["press"]
        W = W[free]; W = W[:: max(1, len(W) // 500)]
        if not len(W): return
        inside = cc.points_inside_skin(W, X, self.skin_t)
        if not inside.any(): return
        near = np.where(self.body)[0]; who = self.name[near[cKDTree(X[near]).query(W[inside])[1]]]
        # A long stock can visibly cross a knee at less than 2% of the whole weapon.
        legs = LIMIT["stock_in_legs"] if "grip" in self.gun and k < r.go else LIMIT["in_legs"]
        for part, lim in (("arms", LIMIT["in_arm"]), ("hands", 3 * LIMIT["in_arm"]), ("legs", legs),
                          ("feet", LIMIT["in_arm"]), ("head", LIMIT["in_head"]), ("trunk", LIMIT["in_trunk"])):
            v = 100 * sum(base(x) in PARTS[part] for x in who) / len(W); self.keep(f"Weapon in {part} %", v)
            if v > lim: self.bad(r.name, f"the gun runs through his {part}, percent of it", v, k)

    def hands_in_body(self, r, k):
        for s in SIDES:
            own = self.name == s + "Hand"; rest = self.body & ~np.isin(self.name, [s + "Hand", s + "ForeArm"]); v = 100 * float(cc.points_inside_skin(r.skin[k][own], r.skin[k], self.skin_t[rest[self.skin_t].all(1)]).mean()); self.keep(f"{s.lower()} hand in body %", v)
            if v > LIMIT["hand"]: self.bad(r.name, f"his {s.lower()} hand is inside his body or gear, percent of it", v, k)

    def butt_at_shoulder(self, r, k):
        from armed.rifle_aim import shoulder_region

        weapon = self.bones.index("Weapon")
        side = self.bones[self.m.parents[weapon]].removesuffix("Hand")
        if not hasattr(self, "shoulder"):
            self.shoulder = shoulder_region(self.name, side)
        butt = (r.M[k][weapon] @ np.append(self.gun["butt"], 1))[:3]
        distance = np.linalg.norm(r.skin[k][self.shoulder] - butt, axis=1).min() / self.H * 100
        self.keep("butt to shoulder", distance)
        if distance > LIMIT["butt"]:
            self.bad(r.name, "butt away from the firing shoulder", distance, k)

    def torn_skin(self, r):
        t = self.skin_t; E = np.unique(np.sort(np.vstack([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), 1), axis=0); r0 = np.linalg.norm(self.P[E[:, 0]] - self.P[E[:, 1]], axis=1)
        for k in range(r.n):
            l = np.linalg.norm(r.skin[k][E[:, 0]] - r.skin[k][E[:, 1]], axis=1); n = int(((l > 3 * r0) & (l > 0.05 * self.H)).sum()); self.keep("torn edges", n)
            if n > LIMIT["torn"]: self.bad(r.name, "torn skin, edges", n, k)

    def jerks(self, r):
        for j, b in enumerate(self.bones):
            if b in ("Weapon", "Shield", "Hips"): continue
            p = self.m.parents[j]; R = np.array([r.M[k][p][:3, :3].T @ r.M[k][j][:3, :3] for k in range(r.n)]); tr = np.einsum("kji,kji->k", R[:-1], R[1:]); a = np.degrees(np.arccos(np.clip((tr / np.maximum(np.cbrt(np.linalg.det(R[:-1]) * np.linalg.det(R[1:])), 1e-9) - 1) / 2, -1, 1))); self.keep("fastest joint deg/frame", a.max())
            if a.max() > LIMIT["joint"]: self.bad(r.name, f"{b} jumps, degrees in one frame", a.max(), a.argmax())

    def role(self, name):
        r = Role(self, name)
        self.on_the_ground(r)
        if name == "death":
            self.dead_man_lies(r)
            self.gun_falls(r)
            self.collapse(r)
        if name == "retreat":
            self.running(r)
        self.wrists(r)
        if name in ("attack", "defend"):
            self.sight_line(r)
        for k in range(r.n):
            self.gun_in_body(r, k)
            if k < r.go:
                self.hands_in_body(r, k)
                for side in self.grips:
                    self.fist_holds(r, side, k)
                if name in ("attack", "defend"):
                    self.butt_at_shoulder(r, k)
        self.torn_skin(r)
        self.jerks(r)

    def run(self):
        self.fists_closed()
        self.firing_grip()
        for name in ROLES: self.role(name)
        for (role, what), v in self.seen.items():
            w = max(v); self.faults.append(f"{role}: {what} {w[0]:.1f}, worst frame {w[1]}, {len(v)} frames")
        return self.faults


def main():
    from loose import loose
    failed = 0
    for path in map(Path, sys.argv[1:]):
        folder = path / "armed" if (path / "armed").is_dir() else path; c = Check(folder); faults = c.run(); away = loose(path / "sep" if (path / "sep").is_dir() else folder); faults += [away] if away else []; failed += bool(faults)
        print(f"{'FAIL' if faults else 'PASS'} {path.name}")
        if getattr(c, "trigger_review", False):
            print("   No distinct trigger guard. Check review/hands.png or the grip marker before reusing this weapon.")
        for x in faults: print("   -", x)
        print("   measured:", ", ".join(f"{k} {v:.1f}" for k, v in c.note.items()))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.exit(main())
