"""Animated preview of a rigged Tripo GLB: a frame strip per clip with the faults drawn in, and the per-frame numbers behind them.

    py -3.13 -B .tools/3d_pipeline/tripo/motion_preview.py <unit.glb> --out <folder> [--frames 8] [--weapon tripo_part_1|none]
        [--weapon-box X0 Y0 Z0 X1 Y1 Z1] [--hand RightHand] [--json report.json]

A clip count is not a look at the motion. `clip_check.py` measures the body's stretch, and it skips a weapon that Tripo fused into the
body, so a unit can pass 9 of 10 clips with its spear bending like a bow and its bow hand open. Run this on the rigged GLB with its
clips, before the pilot spends its minutes, and give the strips to the fresh reviewer: a unit passes on the strips and the numbers, never
on a count.

For every clip it poses the skin at `--frames` evenly spaced times (numpy, no Blender, no heavy slot) and writes `<clip>.png`: one column
per frame, three rows (front, the left side, and the game's raised three-quarter view). Grey is the body. Red is every triangle with an
edge stretched past 1.5 times its rest length. Blue is the weapon. Green is the hand joint and yellow the weapon's grip point, so a hand
that leaves its grip shows as the two dots apart. `sheet.png` stacks every clip's strip for one review image.

The weapon is a separate mesh part (`--weapon`, default `tripo_part_1` when the file has it) or, for a weapon Tripo fused into the body,
the body vertices inside `--weapon-box` (rest pose, as shares of the body's bounding box: 0 0 0 is its left, bottom, back corner, 1 1 1
its right, top, front). A fused selection is only as good as its box: the strip draws it blue, so look that the blue is the weapon and
nothing else before trusting its bend number. A fused weapon that rides several bones is the fault this tool exists to show, and the
route that holds is a separate rigid weapon part on the hand bone, where the numbers are exact. Per frame it measures:

- `stretched_pct`: the share of body edges longer than 1.5 times rest (the limit is 5, as in `clip_check.py`);
- `weapon_bend_pct`: the largest change of distance between two weapon points, as a share of the weapon's length (a rigid weapon is 0,
  the limit is 3: past it the weapon visibly bends or stretches);
- `grip_drift_pct`: how far the grip point moved away from the hand joint since rest, as a share of the body height (the limit is 3:
  past it the hand has left its grip).

Each clip gets a verdict (`pass`, or `fail` with the reasons), `preview.json` holds the series, and the exit code is 1 when any clip
fails. The strips are what the reviewer judges: a clip whose numbers pass but whose strip shows a fault still fails review.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from clip_check import DEFAULT_WEAPON, NO_WEAPON, STRETCH_LONG, Rig, canonical_names

MAX_STRETCHED_PCT = 5.0
MAX_WEAPON_BEND_PCT = 3.0
MAX_GRIP_DRIFT_PCT = 3.0
CELL = 220
WEAPON_POINTS = 240
LIGHT = np.array([0.35, 0.55, 0.75])
LIGHT = LIGHT / np.linalg.norm(LIGHT)

# Views: (name, yaw degrees about the vertical, pitch degrees down). Tripo GLBs are Y-up and face +Z.
VIEWS = (("front", 0.0, 0.0), ("side", -90.0, 0.0), ("game", 30.0, 25.0))


def view_matrix(yaw: float, pitch: float) -> np.ndarray:
    a, b = math.radians(yaw), math.radians(pitch)
    turn = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    tilt = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
    return tilt @ turn


def edges_of(tri: np.ndarray) -> np.ndarray:
    return np.unique(np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1), axis=0)


def hand_joint(rig: Rig, wanted: str) -> int:
    names = canonical_names(rig.joint_names)
    for i, name in enumerate(names):
        if name == wanted:
            return i
    for i, name in enumerate(rig.joint_names):
        if name.lower().endswith(wanted.lower()):
            return i
    raise SystemExit(f"No joint named {wanted!r}; the joints are {rig.joint_names}")


def box_mask(rest: np.ndarray, box: Sequence[float]) -> np.ndarray:
    lo, hi = rest.min(axis=0), rest.max(axis=0)
    span = np.maximum(hi - lo, 1e-9)
    share = (rest - lo) / span
    b = np.asarray(box, float)
    return np.all((share >= b[:3]) & (share <= b[3:]), axis=1)


class Preview:
    def __init__(self, path: Path, weapon: Optional[str], weapon_box: Optional[Sequence[float]], hand: str):
        has_part = weapon == DEFAULT_WEAPON and any(n.get("name") == DEFAULT_WEAPON for n in Rig(path, "tripo_part_0", "none").nodes if "mesh" in n)
        weapon_name = weapon if (weapon not in (None, DEFAULT_WEAPON) or has_part) else "none"
        self.rig = rig = Rig(path, "tripo_part_0", weapon_name)
        self.rest_mats = rig.skin_mats(rig.joint_worlds({}))
        self.rest_body = rig.skin(rig.body, self.rest_mats)
        self.height = float(np.ptp(self.rest_body[:, 1]))
        tri = rig.body["triangles"]
        self.edges = edges_of(tri)
        self.rest_len = np.linalg.norm(self.rest_body[self.edges[:, 0]] - self.rest_body[self.edges[:, 1]], axis=1)
        self.keep = self.rest_len > 1e-6
        armed = rig.weapon is not None or weapon_box is not None
        self.hand = hand_joint(rig, hand) if armed else next((i for i, n in enumerate(canonical_names(rig.joint_names)) if n == hand), 0)
        self.box = None
        self.weapon_source = "none"
        if rig.weapon is not None:
            self.weapon_source = f"part {weapon_name}"
            self.weapon_rest = rig.skin(rig.weapon, self.rest_mats) if "joint_ids" in rig.weapon else rig.weapon["positions"]
        elif weapon_box is not None:
            self.box = box_mask(self.rest_body, weapon_box)
            if not self.box.any():
                raise SystemExit("--weapon-box holds no body vertex: widen it (shares of the body's bounding box, rest pose)")
            self.weapon_source = f"fused, {int(self.box.sum())} body vertices in the box"
            self.weapon_rest = self.rest_body[self.box]
        else:
            self.weapon_rest = None
        if self.weapon_rest is not None:
            pick = np.linspace(0, len(self.weapon_rest) - 1, min(WEAPON_POINTS, len(self.weapon_rest))).astype(int)
            self.pick = pick
            pts = self.weapon_rest[pick]
            self.pairs = np.array([(i, j) for i in range(len(pick)) for j in range(i + 1, len(pick))])
            self.pair_rest = np.linalg.norm(pts[self.pairs[:, 0]] - pts[self.pairs[:, 1]], axis=1)
            self.weapon_len = float(self.pair_rest.max())
            hand_rest = rig.joint_worlds({})[self.hand][:3, 3]
            self.grip = int(np.argmin(np.linalg.norm(self.weapon_rest - hand_rest, axis=1)))
            self.grip_rest = float(np.linalg.norm(self.weapon_rest[self.grip] - hand_rest))

    def weapon_now(self, mats: np.ndarray, body_now: np.ndarray) -> Optional[np.ndarray]:
        rig = self.rig
        if self.box is not None:
            return body_now[self.box]
        if rig.weapon is None:
            return None
        if "joint_ids" in rig.weapon:
            return rig.skin(rig.weapon, mats)
        hom = np.concatenate([self.weapon_rest, np.ones((len(self.weapon_rest), 1))], axis=1)
        return (hom @ mats[self.hand].T)[:, :3]

    def frame(self, tracks: dict, t: float) -> dict:
        rig = self.rig
        worlds = rig.joint_worlds(rig.pose_for(tracks, t))
        mats = rig.skin_mats(worlds)
        body = rig.skin(rig.body, mats)
        length = np.linalg.norm(body[self.edges[:, 0]] - body[self.edges[:, 1]], axis=1)
        ratio = np.where(self.keep, length / np.where(self.keep, self.rest_len, 1.0), 1.0)
        long_edge = ratio > STRETCH_LONG
        out = {"body": body, "hand": worlds[self.hand][:3, 3], "stretched_pct": 100.0 * float(long_edge[self.keep].mean()), "long_edges": self.edges[long_edge]}
        weapon = self.weapon_now(mats, body)
        out["weapon"] = weapon
        if weapon is not None:
            pts = weapon[self.pick]
            d = np.linalg.norm(pts[self.pairs[:, 0]] - pts[self.pairs[:, 1]], axis=1)
            out["weapon_bend_pct"] = 100.0 * float(np.abs(d - self.pair_rest).max()) / max(self.weapon_len, 1e-9)
            grip_now = float(np.linalg.norm(weapon[self.grip] - out["hand"]))
            out["grip_drift_pct"] = 100.0 * max(0.0, grip_now - self.grip_rest) / self.height
            out["grip_point"] = weapon[self.grip]
        return out


def draw_cell(pre: Preview, fr: dict, view: np.ndarray, centre: np.ndarray, scale: float) -> Image.Image:
    img = Image.new("RGB", (CELL, CELL), (236, 234, 228))
    draw = ImageDraw.Draw(img)
    tri = pre.rig.body["triangles"]
    layers = [(fr["body"], tri, "body")]
    weapon = fr.get("weapon")
    if weapon is not None and pre.box is None:
        layers.append((weapon, pre.rig.weapon["triangles"], "weapon"))
    long_vertices = np.zeros(len(fr["body"]), bool)
    long_vertices[fr["long_edges"].ravel()] = True
    polys = []
    for points, faces, kind in layers:
        p = (points - centre) @ view.T
        a, b, c = p[faces[:, 0]], p[faces[:, 1]], p[faces[:, 2]]
        normal = np.cross(b - a, c - a)
        norm = np.linalg.norm(normal, axis=1)
        shade = np.abs(normal @ LIGHT) / np.maximum(norm, 1e-12)
        depth = (a[:, 2] + b[:, 2] + c[:, 2]) / 3.0
        if kind == "body":
            stretched = long_vertices[faces].sum(axis=1) >= 2
            fused = pre.box[faces].all(axis=1) if pre.box is not None else np.zeros(len(faces), bool)
        else:
            stretched = np.zeros(len(faces), bool)
            fused = np.ones(len(faces), bool)
        for k in range(len(faces)):
            polys.append((depth[k], (a[k], b[k], c[k]), shade[k], stretched[k], fused[k]))
    polys.sort(key=lambda item: item[0])
    half = CELL / 2.0
    for _, corners, shade, stretched, fused in polys:
        xy = [(half + scale * q[0], CELL - 10 - scale * (q[1] + pre.height / 2.0)) for q in corners]
        level = 0.35 + 0.65 * shade
        if stretched:
            colour = (int(220 * level + 35), 30, 30)
        elif fused:
            colour = (40, int(90 * level + 40), int(200 * level + 55))
        else:
            g = int(200 * level + 30)
            colour = (g, g, g)
        draw.polygon(xy, fill=colour)
    for point, colour in ((fr.get("grip_point"), (240, 200, 0)), (fr["hand"], (0, 170, 60))):
        if point is None:
            continue
        q = (point - centre) @ view.T
        x, y = half + scale * q[0], CELL - 10 - scale * (q[1] + pre.height / 2.0)
        draw.ellipse((x - 4, y - 4, x + 4, y + 4), outline=colour, width=2)
    return img


def verdict(series: Dict[str, List[float]]) -> dict:
    reasons = []
    worst = {key: max(values) if values else 0.0 for key, values in series.items()}
    if worst["stretched_pct"] > MAX_STRETCHED_PCT:
        reasons.append(f"stretch {worst['stretched_pct']:.1f}% of edges (limit {MAX_STRETCHED_PCT})")
    if series.get("weapon_bend_pct") and worst["weapon_bend_pct"] > MAX_WEAPON_BEND_PCT:
        reasons.append(f"weapon bends {worst['weapon_bend_pct']:.1f}% of its length (limit {MAX_WEAPON_BEND_PCT})")
    if series.get("grip_drift_pct") and worst["grip_drift_pct"] > MAX_GRIP_DRIFT_PCT:
        reasons.append(f"hand leaves the grip by {worst['grip_drift_pct']:.1f}% of the height (limit {MAX_GRIP_DRIFT_PCT})")
    return {"verdict": "fail" if reasons else "pass", "reasons": reasons, "worst": {k: round(v, 2) for k, v in worst.items()}}


def safe(name: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name)[:48] or "clip"


def label(img: Image.Image, text: str, colour=(20, 20, 20)) -> None:
    ImageDraw.Draw(img).text((6, 4), text, fill=colour)


def preview(path: Path, out: Path, frames: int = 8, weapon: Optional[str] = DEFAULT_WEAPON, weapon_box=None, hand: str = "RightHand", only=None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    pre = Preview(path, weapon, weapon_box, hand)
    views = [(name, view_matrix(yaw, pitch)) for name, yaw, pitch in VIEWS]
    report = {"file": str(path), "weapon": pre.weapon_source, "hand": pre.rig.joint_names[pre.hand], "frames": frames, "body_height": round(pre.height, 4),
              "limits": {"stretched_pct": MAX_STRETCHED_PCT, "weapon_bend_pct": MAX_WEAPON_BEND_PCT, "grip_drift_pct": MAX_GRIP_DRIFT_PCT}, "clips": {}}
    strips = []
    for name, tracks, end in pre.rig.clips():
        if only and not any(name.startswith(o) for o in only):
            continue
        times = [end * i / max(frames - 1, 1) for i in range(frames)]
        poses = [pre.frame(tracks, t) for t in times]
        series: Dict[str, List[float]] = {"stretched_pct": [round(p["stretched_pct"], 2) for p in poses]}
        if pre.weapon_rest is not None:
            series["weapon_bend_pct"] = [round(p["weapon_bend_pct"], 2) for p in poses]
            series["grip_drift_pct"] = [round(p["grip_drift_pct"], 2) for p in poses]
        everything = np.concatenate([p["body"] for p in poses] + [p["weapon"] for p in poses if p.get("weapon") is not None])
        centre = (everything.max(axis=0) + everything.min(axis=0)) / 2.0
        centre[1] = everything[:, 1].min() + pre.height / 2.0
        reach = max(float(np.ptp(everything, axis=0).max()), pre.height)
        scale = (CELL - 24) / reach
        result = verdict(series)
        strip = Image.new("RGB", (CELL * frames, CELL * len(views) + 22), (255, 255, 255))
        for row, (view_name, view) in enumerate(views):
            for col, fr in enumerate(poses):
                cell = draw_cell(pre, fr, view, centre, scale)
                text = f"{view_name} {times[col]:.2f}s "
                if row == 0:
                    text += f" s{fr['stretched_pct']:.1f}"
                    if "weapon_bend_pct" in fr:
                        text += f" b{fr['weapon_bend_pct']:.1f} g{fr['grip_drift_pct']:.1f}"
                label(cell, text)
                strip.paste(cell, (col * CELL, 22 + row * CELL))
        head = f"{name[:60]}  {result['verdict'].upper()}  " + ("; ".join(result["reasons"]) or "stretch, weapon bend and grip within limits")
        label(strip, head, (170, 20, 20) if result["verdict"] == "fail" else (20, 110, 40))
        file = out / f"{safe(name)}.png"
        strip.save(file)
        strips.append(strip)
        report["clips"][name] = {"strip": file.name, "seconds": round(end, 2), "times": [round(t, 3) for t in times], "series": series, **result}
    if strips:
        width = max(s.width for s in strips)
        sheet = Image.new("RGB", (width, sum(s.height for s in strips)), (255, 255, 255))
        y = 0
        for s in strips:
            sheet.paste(s, (0, y))
            y += s.height
        sheet.save(out / "sheet.png")
    (out / "preview.json").write_text(json.dumps(report, indent=1), encoding="utf-8", newline="\n")
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("glb", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--frames", type=int, default=8)
    parser.add_argument("--weapon", default=DEFAULT_WEAPON, help="the weapon's mesh part, or none (default tripo_part_1 when the file has it)")
    parser.add_argument("--weapon-box", type=float, nargs=6, metavar=("X0", "Y0", "Z0", "X1", "Y1", "Z1"), help="a fused weapon: the rest-pose box, as shares of the body's bounding box")
    parser.add_argument("--hand", default="RightHand", help="the hand that holds the weapon (canonical joint name)")
    parser.add_argument("--clips", nargs="+", help="only clips whose names start with these")
    args = parser.parse_args(argv)
    weapon = None if args.weapon in NO_WEAPON else args.weapon
    report = preview(args.glb, args.out, args.frames, weapon, args.weapon_box, args.hand, args.clips)
    for name, clip in report["clips"].items():
        print(f"{clip['verdict']:4}  {name[:50]:50}  {'; '.join(clip['reasons'])}")
    print(f"weapon: {report['weapon']}; strips and sheet.png in {args.out}")
    return 1 if any(c["verdict"] == "fail" for c in report["clips"].values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
