"""Find paired wing propellers from the spinner tips and fit the blade planes to the actual airframe."""

from __future__ import annotations

import numpy as np


def wing_discs(points: np.ndarray) -> dict:
    """Only accept matched discs. Two thin, radial blade sets must narrow to a hub before the cowlings.

    A glazed nose can extend between the engines. Measure each side by itself. A tail-dragger's
    shafts slope with respect to the ground so a horizontal axis would make the blades wobble.
    """

    width, length = np.ptp(points[:, :2], axis=0)
    if min(width, length) <= 0:
        return {}
    mid = (points[:, 0].max() + points[:, 0].min()) / 2
    discs = {}
    for side, bone in ((-1, "propeller"), (1, "propeller_right")):
        side_points = points[side * (points[:, 0] - mid) > 0.05 * width]
        if len(side_points) < 100:
            return {}
        tip = side_points[:, 1].min()
        if tip > points[:, 1].min() + 0.18 * length:
            return {}
        front = side_points[side_points[:, 1] < tip + 0.095 * length]
        nose = front[front[:, 1] < tip + 0.02 * length]
        if len(nose) < 5 or np.ptp(nose[:, 0]) > width * 0.055:
            return {}
        centre = nose.mean(axis=0)
        radial = (front - centre)[:, [0, 2]]
        radius = np.linalg.norm(radial, axis=1)
        outer = radius > 0.06 * width
        if outer.sum() < 60 or radius.max() > 0.21 * width:
            return {}
        # The blade tips are spaced around the shaft and leave large open arcs in between.
        angles = np.arctan2(*radial[outer].T)
        if abs(np.mean(np.exp(1j * angles))) > 0.25 or max(abs(np.mean(np.exp(n * 1j * angles))) for n in (3, 4)) < 0.65:
            return {}
        a, b, c = np.linalg.lstsq(np.c_[radial[outer], np.ones(outer.sum())], front[outer, 1], rcond=None)[0]
        axis = np.array([-a, 1.0, -b])
        axis /= np.linalg.norm(axis)
        if axis[1] < 0.92:
            return {}
        centre += axis * ((c - centre[1]) * axis[1])
        depth = (front - centre) @ axis
        reach = float(radius.max())
        if np.ptp(depth[outer]) > 0.2 * reach:
            return {}
        # Cut behind the trailing edges where the cross-section has shrunk back to the spinner.
        gap = depth[outer].max() + 0.022 * reach
        shaft = radius[np.abs(depth - gap) < reach * 0.012]
        if len(shaft) < 3 or shaft.max() > 0.4 * reach:
            return {}
        if centre[2] - reach < points[:, 2].min() or abs(centre[0] - mid) - reach < 0.02 * width:
            return {}
        discs[bone] = dict(hub=(centre + axis * gap).tolist(), axis=axis.tolist(), radius=reach,
                           side=side, inner=float(mid + side * 0.05 * width))
    one, two = discs.values()
    opposite = np.array(one["hub"])
    opposite[0] = 2 * mid - opposite[0]
    if np.linalg.norm(opposite - two["hub"]) > 0.15 * one["radius"] or abs(two["radius"] / one["radius"] - 1) > 0.15:
        return {}
    return discs


def spin_findings(mesh, anims, spin):
    """Verify every weighted rotor against the fuselage, independently of idle bob and bank."""

    from lib import pdx_deform

    body = mesh.bones.index("root")
    owner = mesh.joints[np.arange(len(mesh.joints)), np.argmax(mesh.weights, axis=1)]
    expected = {"propeller", "propeller_right"} if "propeller_right" in mesh.bones else {"propeller"}
    findings = []
    for path in anims:
        matrices = pdx_deform.skinning_matrices(mesh, pdx_deform.load_anim(path))
        inverse = np.linalg.inv(matrices[:, body])
        for bone in sorted(expected):
            if bone not in mesh.bones:
                continue  # STATIC-BONES
            index = mesh.bones.index(bone)
            if not np.any((owner == index) & ~mesh.collision):
                if len(expected) > 1:
                    findings.append(("STATIC-PROPELLER", "error", f"{bone} has no blades attached. Check the two spinner cuts."))
                continue
            rotations = (inverse @ matrices[:, index])[:, :3, :3]
            changes = rotations[1:] @ rotations[:-1].transpose(0, 2, 1)
            degrees = np.degrees(np.arccos(np.clip((np.trace(changes, axis1=1, axis2=2) - 1) / 2, -1, 1)))
            if not len(changes) or not np.allclose(degrees, spin["degrees_per_frame"], atol=0.1) or not np.allclose(changes, changes[0], atol=1e-4):
                findings.append(("STATIC-PROPELLER", "error", f"{path.name}: {bone} is stuck or changes speed or direction. Inspect its axis and keys."))
    return findings
