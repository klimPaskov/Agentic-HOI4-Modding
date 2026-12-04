"""A weapon is gripped by its haft, not by its head (TRIPO-GRIP-REVERSED).

A Tripo weapon is skinned to the hand bone inside the one body shape, so `weapon_body.weapon_vertices` finds it from the skin. This module poses
the mesh at the middle frame of the idle clip, takes the weapon's principal axis (SVD) and projects its points onto it relative to the hand
joint. The end farther from the hand is the far end. The width of an end is the 90th percentile of its points' distance from the axis within
that end's outer `END_SHARE` of the length. `ratio` is the far end's width over the near end's: a blade or axe head out beyond a gripped haft
reads above 1, a weapon held by its head (wide end at the hand, narrow haft pointing away) reads low.
A weapon shorter than `MIN_LENGTH` of the unit's height (a claw) carries no signal and is left out.
The limit and the numbers it was set on are in `docs/3d-units.md`: the margin is thin, because guns and staffs read low too.
"""

from __future__ import annotations

from typing import Dict

import numpy as np

from . import pdx_deform, pdx_motion, weapon_body

MIN_LENGTH = 0.3  # a weapon shorter than this share of the unit's height carries no signal
END_SHARE = 0.2  # the outer share of the weapon's length that measures an end's width
WIDTH_PERCENTILE = 90


def head_ratios(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation) -> Dict[str, dict]:
    """Hand bone name -> {"ratio": far width / near width, "length": the weapon's length as a share of the height}, in the idle clip's middle frame.
    Hands whose weapon is too short (or has no width at one end) are left out."""

    out: Dict[str, dict] = {}
    height = max(mesh.height, 1e-6)
    carried = weapon_body.weapon_vertices(mesh)
    if not carried:
        return out
    joints = pdx_motion.posed_joints(mesh, anim)
    frame = joints.shape[0] // 2
    posed = pdx_deform.skin(mesh, pdx_deform.skinning_matrices(mesh, anim)[frame])
    for hand, vertices in carried.items():
        points = posed[vertices]
        if len(points) < 8:
            continue
        centre = points.mean(axis=0)
        axis = np.linalg.svd(points - centre, full_matrices=False)[2][0]
        along = (points - joints[frame][mesh.bones.index(hand)]) @ axis
        low, high = float(along.min()), float(along.max())
        length = high - low
        if length < MIN_LENGTH * height:
            continue
        far_is_high = abs(high) > abs(low)
        across = np.linalg.norm((points - centre) - np.outer((points - centre) @ axis, axis), axis=1)
        place = (along - low) / length
        far = place > 1 - END_SHARE if far_is_high else place < END_SHARE
        near = place < END_SHARE if far_is_high else place > 1 - END_SHARE
        if not far.any() or not near.any():
            continue
        near_width = float(np.percentile(across[near], WIDTH_PERCENTILE))
        far_width = float(np.percentile(across[far], WIDTH_PERCENTILE))
        out[hand] = {"ratio": far_width / (near_width + 1e-9), "length": length / height}
    return out
