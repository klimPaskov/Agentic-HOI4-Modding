"""Bake the kit's measured quadruped actions and ground them on the exported skin."""

from __future__ import annotations

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.spatial.transform import Rotation

from adapter import quadruped_layout as quad
from armed import class_clips as body
from cavalry.horse import PDX, torso_vertices
from lib import pdx_deform as deform

# Both skeletons play the same frame interval, including the loop return or terminal hold.
STEPS = {"idle": 108, "move": 26, "attack": 54, "defend": 68, "retreat": 21, "death": 60}

# Degrees from the bind pose, starting at touchdown. The fore knee folds
# backwards to gather the hoof, while the hind hock folds forwards.
SEGMENTS = ("Upper", "Lower", "Cannon", "Hoof")
STRIDE = STEPS["attack"] // 3
CONTACT = {"Rear_Left": 0, "Rear_Right": 2, "Front_Left": 7, "Front_Right": 9}
SWING = {
    "Front": CubicSpline([0, 3, 6, 9, 12, 15, 18], [
        (-21, -19, 5, 6), (-5, -4, 9, 0), (17, 15, 7, 0), (14, -12, 60, 16),
        (-6, -32, 87, 30), (-24, -31, 33, 17), (-21, -19, 5, 6)], bc_type="periodic"),
    "Rear": CubicSpline([0, 3, 6, 9, 12, 15, 18], [
        (-22, -9, -9, 8), (-7, 15, -16, 5), (18, 24, -6, -3), (24, 25, -19, 12),
        (4, 44, -80, 24), (-16, 23, -61, 21), (-22, -9, -9, 8)], bc_type="periodic"),
}


def charge(rows, t):
    """Three four-beat gallop strides with the longest reach under the lance thrust."""
    phase = (t * STEPS["attack"]) % STRIDE
    thrust = np.sin(np.pi * t) ** 4
    for limb, contact in CONTACT.items():
        angles = SWING[limb.split("_")[0]]((phase - contact) % STRIDE)
        for segment, angle in zip(SEGMENTS, angles):
            rows[f"{limb}_{segment}"] = [(quad.X_AXIS, angle * (.92 + .12 * thrust))]
    wave = 2 * np.pi * phase / STRIDE
    rows["Spine"] = [(quad.X_AXIS, -3 * np.sin(wave))]
    rows["Neck_01"] = [(quad.X_AXIS, 12 + 8 * thrust + 4 * np.cos(wave))]
    rows["Neck_02"] = [(quad.X_AXIS, 5 + 4 * thrust)]
    rows["Head"] = [(quad.X_AXIS, 3 - 3 * np.cos(wave))]


def buckle(rows, t):
    """Fold into the fall once the boots have cleared. Keep the lower legs on the ground."""
    roll = rows["__root_roll__"][0][1]
    lower = "Right" if roll < 0 else "Left"
    for limb in CONTACT:
        front = limb.startswith("Front")
        below = limb.endswith(lower)
        start = .42 if below else .47
        fold = body.smooth((t - start) / .22)
        relax = body.smooth((t - .69) / .27)
        if front:
            target = (-14, -12, 46, 8) if below else (-9, -8, 78, 13)
        else:
            target = (6, 24, -33, 9) if below else (-9, 39, -61, 12)
        for segment, angle in zip(SEGMENTS, target):
            key = f"{limb}_{segment}"
            turns = rows.get(key, [])
            original = sum(deg for axis, deg in turns if axis == quad.X_AXIS)
            # Keep the lateral droop selected from actual torso and hoof contact.
            side = [(axis, deg) for axis, deg in turns if axis != quad.X_AXIS]
            angle *= 1 + .16 * (1 - relax)
            rows[key] = [(quad.X_AXIS, original + fold * (angle - original)), *side]


def turn(rows):
    result = np.eye(3)
    for axis, degrees in rows:
        result = Rotation.from_rotvec(np.array(axis) * np.radians(degrees)).as_matrix() @ result
    return PDX @ result @ PDX


def fold_iron(layout, rows, t):
    """Unwind the freed leather and fold the lower iron under the girth before the flank hits."""
    roll = layout.landmarks.get("death", {}).get("roll", 0.)
    side, sign = ("Right", -1) if roll < 0 else ("Left", 1)
    name = "Stirrup_" + side
    if name not in layout.names():
        return
    hinge = layout.bone(name)
    span = hinge.head[2] - hinge.tail[2]
    slide = body.smooth((t - .40) / .16)
    fold = body.smooth((t - .42) / .18)
    rows[name] = [(quad.Z_AXIS, sign * 70 * fold), (quad.Y_AXIS, sign * 47 * fold)]
    rows["__leather__"] = (name, .74 * span * slide)


def pose(layout, role, t, rifle=False):
    style = quad.DEFAULT_STYLE[role]
    # A firing horse stands and braces.
    if rifle and role == "attack":
        style = "quadruped_brace"
    n = quad.frame_count(style) - int(style not in quad.LOOPING)
    rows = quad.pose_at(style, n * t, layout)
    if role == "attack" and not rifle:
        charge(rows, t)
    if role == "death":
        buckle(rows, t)
        fold_iron(layout, rows, t)
    if rifle and role == "attack":
        # Settle the weight back only slightly. The generic brace is for a much wider animal.
        for key in rows:
            share = .42 if key == "Head" else .18
            rows[key] = [(axis, share * angle) for axis, angle in rows[key]]
    if role == "retreat":
        # The unmounted gallop tosses the head back into a rider's hands.
        for key in ("Neck_01", "Head"):
            rows[key] = [(axis, .32 * angle) for axis, angle in rows[key]]
    if role == "defend":
        # Keep the rider balanced on the stirrups during the rear.
        rows["__root_pitch__"] = [(axis, .68 * angle) for axis, angle in rows.get("__root_pitch__", [])]
    return rows


def local(layout, rows):
    """The exported bind axes are identity. The kit gives each turn in armature axes."""
    root = np.eye(4)
    start = np.array(layout.bones[0].head) @ PDX
    pivot = start.copy()
    pivot[2] = layout.landmarks["rear_y"]
    if "__root_roll__" in rows:
        # Keep the falling torso over the hooves instead of pivoting about a planted foot.
        pivot = np.array(layout.bone("Spine").head) @ PDX
    root[:3, :3] = turn(sum((rows.get("__root_" + k + "__", []) for k in ("pitch", "yaw", "roll")), []))
    root[:3, 3] = pivot + root[:3, :3] @ (start - pivot)
    for axis, distance in rows.get("__root_shift__", []):
        root[:3, 3] += (np.array(axis) @ PDX) * distance
    bones = [root]
    for bone in layout.bones[1:]:
        m = np.eye(4)
        m[:3, :3] = turn(rows.get(bone.name, []))
        m[:3, 3] = (np.array(bone.head) - layout.bone(bone.parent).head) @ PDX
        if "__leather__" in rows and bone.name == rows["__leather__"][0]:
            m[1, 3] -= rows["__leather__"][1]
        bones.append(m)
    return np.array(bones)


def skin(mesh, frame):
    world = frame.copy()
    for i, parent in enumerate(mesh.parents):
        if parent >= 0:
            world[i] = world[parent] @ frame[i]
    return deform.skin(mesh, world @ mesh.inverse_bind)


def settle(mesh, layout):
    names = np.array(mesh.bones)[deform.dominant_bones(mesh)]
    torso = torso_vertices(names, layout.landmarks.get("stirrup_vertices", []))
    legs = np.array([s.startswith(("Front_", "Rear_")) for s in names])

    def heights(roll, lift, drop):
        layout.landmarks["death"] = {"roll": roll, "neck_lift": lift, "leg_drop": drop}
        return skin(mesh, local(layout, pose(layout, "death", 1)))[:, 1]

    def evaluate(roll, lift):
        y = heights(roll, lift, 0)
        return (y[torso].min() - y.min()) / mesh.height, names[y.argmin()]

    chosen = quad.choose_collapse(evaluate, (-92., 92.))

    def gap(share):
        y = heights(chosen["roll"], chosen["neck_lift"], share)
        return (y[legs].min() - y[torso].min()) / mesh.height

    chosen["leg_drop"] = quad.choose_leg_drop(gap)
    layout.landmarks["death"] = chosen


def animation(mesh, frames):
    channels = {}
    for i, name in enumerate(mesh.bones):
        rot = Rotation.from_matrix(frames[:, i, :3, :3]).as_quat()
        signs = np.sign(np.einsum("ij,ij->i", rot[1:], rot[:-1]))
        rot[1:] *= np.cumprod(np.where(signs < 0, -1, 1))[:, None]
        channels[name] = {"t": frames[:, i, :3, 3], "q": rot, "s": np.ones(len(frames))}
    return deform.Animation(body.FPS, len(frames), channels)


def animate(path, mesh, layout, rifle=False):
    settle(mesh, layout)
    for role, steps in STEPS.items():
        phases = np.linspace(0, 1, steps + 1)
        if role == "death":
            phases = np.minimum(1, phases * 1.21)
        frames = np.array([local(layout, pose(layout, role, t, rifle)) for t in phases])
        if role != "death":
            frames[-1] = frames[0]
        for k, frame in enumerate(frames):
            frame[0, 1, 3] -= skin(mesh, frame)[:, 1].min()
            if role == "attack" and not rifle:
                # All four hooves clear the ground between the leading forefoot and next hind strike.
                flight = max(0., (k % STRIDE - 15) / 3)
                frame[0, 1, 3] += mesh.height * .028 * 4 * flight * (1 - flight)
        clip = path.with_name(f"{path.stem}_{role}.anim")
        body.death_pick.write_anim(clip, animation(mesh, frames), mesh.bones)
