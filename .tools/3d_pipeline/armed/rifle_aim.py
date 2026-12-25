"""Seat an aimed rifle between the shooting shoulder and the aiming eye.

All coordinates here use the solver's right-handed world. The soldier looks
towards +Z and his shooting shoulder is on the -X side.
"""

from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from tripo.clip_check import points_inside_skin


def cheek(body, pose, grip, direction, top):
    """Bring the eye across to the sights without pushing the stock through the cheek."""
    across = (eye(body, pose) - grip) @ np.cross(top, direction) / body.H
    amount = np.clip((across - .013) / .010, 0., 1.)
    head = body.i["Head"]
    lean = Rotation.from_euler("zy", [7 * amount, -4 * amount], degrees=True).as_matrix()
    body.turn(pose, head, pose[head][:3, 3].copy(), lean)


def seat_head(body, pose, arc):
    """Lean at the neck base, then set the head angle independently of the neck."""
    neck, head = body.i["Neck"], body.i["Head"]
    pivot = pose[neck][:3, 3].copy()
    previous = pose[head].copy()
    towards_stock = np.array([-.32, .62, .715])
    body.turn(pose, neck, pivot, arc(previous[:3, 3] - pivot, towards_stock))
    tilt = Rotation.from_euler("xz", [12, 17], degrees=True).as_matrix()
    delta = tilt @ previous[:3, :3] @ np.linalg.inv(pose[head][:3, :3])
    body.turn(pose, head, pose[head][:3, 3].copy(), delta)


def eye(body, pose):
    """Estimate the right eye when the exported skeleton ends at the head joint."""
    head = body.i["Head"]
    offset = np.array([-.018, .044, .063]) * body.H
    return pose[head][:3, 3] + pose[head][:3, :3] @ body.ib[head][:3, :3] @ offset


def front_sight(points, grip, line, top, height):
    """Use the highest part of the final 9 cm, even if the GLB has no sight marker."""
    delta = points - grip
    along = delta @ line
    height_above_grip = (delta[along > along.max() - .05 * height] @ top).max()
    return float(np.clip(height_above_grip / height, .008, .046))


def offsets(body, weapon, pose):
    """Try the desired sight line first, then adjacent positions on the shoulder."""
    sight = front_sight(body.P[body.lead == body.i["Weapon"]], weapon.grip, weapon.line, weapon.top, body.H)
    target = (eye(body, pose) - pose[body.i["RightArm"]][:3, 3]) / body.H
    # Leave room for the cheek beside the stock. The rifle starts 3% left
    # and 1.2% above the shoulder in the common arm solver.
    across = float(np.clip(.030 - target[0] + .016, .018, .046))
    up = float(np.clip(target[1] - .012 - sight - .006, -.005, .045))
    moves = [(0., 0.), (.009, 0.), (-.008, 0.), (0., -.012), (0., .010),
             (.009, -.012), (-.008, -.012), (.018, -.012), (.009, .010)]
    aheads = (.024, .012, .036, .048, .060, .0) if weapon.wide else (.048, .060, .036, .072, .023)
    return [(ahead, across + dx, up + dy) for dx, dy in moves for ahead in aheads]


def shoulder_region(names, side="Right"):
    """Match the fitter's normalised joints as well as the exported skeleton."""
    return np.isin(names, [side + "Arm", side + "Shoulder", "Spine", "Spine1", "Spine2", "Spine01", "Spine02"])


class Contact:
    """A fixed stock may press into the shoulder but must stay clear of the face and arms."""

    def __init__(self, body):
        self.body = body
        names = np.asarray(body.names)[body.lead]
        triangles = body.mesh.triangles
        self.gun = names == "Weapon"
        self.weapon_faces = triangles[self.gun[triangles].all(1)]
        self.surface = triangles[(~self.gun)[triangles].all(1)]
        self.shoulder = shoulder_region(names)
        self.hands = [np.flatnonzero(names == s + "Hand")[::3] for s in ("Right", "Left")]
        torso = ~np.isin(names, ["Weapon", "LeftHand", "RightHand", "LeftForeArm", "RightForeArm"])
        self.torso = triangles[torso[triangles].all(1)]

    def measure(self, pose, weapon):
        b = self.body
        points = b.skin(pose)
        joint = b.i["Weapon"]
        butt = (pose[joint] @ b.ib[joint] @ np.append(weapon.butt, 1))[:3]
        gap = 100 * np.linalg.norm(points[self.shoulder] - butt, axis=1).min() / b.H
        samples = np.vstack([points[self.gun], points[self.weapon_faces].mean(1)])
        samples = samples[::max(1, len(samples) // 700)]
        samples = samples[np.linalg.norm(samples - butt, axis=1) > .015 * b.H]
        for side, middle in (("Right", b.middle), ("Left", b.middle_left)):
            h = b.i[side + "Hand"]
            centre = (pose[h] @ b.ib[h] @ np.append(middle, 1))[:3]
            samples = samples[np.linalg.norm(samples - centre, axis=1) > .055 * b.H]
        inside = points_inside_skin(samples, points, self.surface)
        contact = 100 * float(inside.sum()) / max(1, len(samples))
        hand = 100 * max(points_inside_skin(points[idx], points, self.torso).mean() for idx in self.hands)
        return gap, contact, hand


def fit(body, weapon, frames, ready, take, mode):
    """One shoulder seat for the whole clip. Test it both at rest and under recoil."""
    probe = Contact(body)
    indices = [0, round((len(frames) - 1) * (.11 if mode == "fire" else .25))]
    poses = []
    for index in indices:
        sample = [m.copy() for m in frames[index]]
        t = index / (len(frames) - 1)
        ready(sample, t)
        poses.append((sample, t))
    candidates = offsets(body, weapon, poses[0][0])
    _, centre, level = candidates[0]
    best = None
    weapon.turns = 16
    for z in candidates:
        cost = 33 * abs(z[1] - centre) + 52 * abs(z[2] - level) + 3 * abs(z[0] - .048)
        if best and cost >= best[0]:
            continue
        weapon.push = np.array(z)
        weapon.worst = np.zeros(2)
        weapon.off = 0.
        worst = 0.
        for base, t in poses:
            pose = [m.copy() for m in base]
            take(body, weapon, pose, mode, t, 2 * np.pi * t)
            gap, hit, palm = probe.measure(pose, weapon)
            worst = max(worst, hit)
            cost += 3 * max(0., gap - 1.85) + max(0., hit - 1.15) + .4 * max(0., palm - 3.)
            if best and cost >= best[0]:
                break
        cost += .08 * max(0., weapon.worst.max() - 69) + 400 * max(0., weapon.off - .004)
        if best is None or cost < best[0]:
            best = (cost, z, worst)
        if best[0] < .05:
            break
    weapon.push = np.array(best[1])
    weapon.turns = 16
    weapon.worst = np.zeros(2)
    weapon.off = 0.
    return best
