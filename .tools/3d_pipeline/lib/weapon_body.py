"""A weapon in the hand stays out of the body (TRIPO-WEAPON-IN-BODY).

`pdx_motion.prop_clearance` judges a weapon that is its own mesh shape. A Tripo weapon is skinned to the hand bone inside the one body shape,
so this module finds it from the skin instead: the vertices the hand bone (or a finger below it) carries that lie at least `GRIP_REACH` of the
height from the hand joint. In every sampled frame it counts the share of those points that sit behind the nearest surface of the body
(the hand, its forearm and every bone below them are left out: a grip closes round the shaft by design), the measure `prop_clearance` uses.
A review of 39 animated units (2026-11-29) failed units whose weapon went into the body. The limit and the numbers it was set on are in `docs/3d-units.md`.
"""

from __future__ import annotations

from typing import Dict, List

import numpy as np
from scipy.spatial import cKDTree

from . import pdx_deform, pdx_motion

GRIP_REACH = 0.06
SAMPLES = 256
BODY_FACES = 8000
FRAME_STEP = 2
DEPTH = 0.08  # a weapon point deeper than this share of the height behind the nearest body face counts as inside (shallower is a graze)


def _descendants(mesh: pdx_deform.SkinnedMesh, root: int) -> List[int]:
    out, stack = [], [root]
    while stack:
        node = stack.pop()
        out.append(node)
        stack.extend(i for i, parent in enumerate(mesh.parents) if parent == node)
    return out


def weapon_vertices(mesh: pdx_deform.SkinnedMesh) -> Dict[str, np.ndarray]:
    """Hand bone name -> the indices of the vertices of the weapon it carries (empty dict for an unarmed unit)."""

    if not mesh.skinned or not len(mesh.positions):
        return {}
    joints = pdx_motion.rest_joints(mesh)
    dominant = pdx_deform.dominant_bones(mesh)
    height = max(mesh.height, 1e-6)
    found = {}
    for index, name in enumerate(mesh.bones):
        if "hand" not in name.lower():
            continue
        carried = np.nonzero(np.isin(dominant, _descendants(mesh, index)))[0]
        if not len(carried):
            continue
        reach = np.linalg.norm(mesh.positions[carried] - joints[index], axis=1)
        if reach.max() >= 2 * GRIP_REACH * height:
            found[name] = carried[reach >= GRIP_REACH * height]
    return found


def _inside_share(points: np.ndarray, surface: np.ndarray, normals: np.ndarray, depth: float) -> float:
    """`pdx_motion.inside_share` with a k-d tree for the nearest face centre (the same measure, 30 times quicker on every frame of a clip)."""

    if not len(points) or not len(surface):
        return 0.0
    _distance, nearest = cKDTree(surface).query(points)
    offset = points - surface[nearest]
    close = np.linalg.norm(offset, axis=1) < depth
    behind = np.einsum("ij,ij->i", offset, normals[nearest]) < 0.0
    return float((close & behind).mean())


def inside_shares(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, hand: str, vertices: np.ndarray, step: int = FRAME_STEP) -> np.ndarray:
    """(F,) the share of the weapon's sampled points behind the body's nearest face in each sampled frame (NaN for a frame not sampled).

    The body is every face that is not the weapon's and not the weapon hand's own hold (hand, forearm, fingers), so the other arm, its hand
    included, is part of the body: a weapon through the other forearm counts. `step` 1 samples every frame."""

    height = max(mesh.height, 1e-6)
    index = mesh.bones.index(hand)
    held = set(pdx_motion._holding_bones(mesh, index))
    dominant = pdx_deform.dominant_bones(mesh)
    weapon = np.zeros(len(mesh.positions), bool)
    weapon[vertices] = True
    triangle_bone = dominant[mesh.triangles[:, 0]]
    body = mesh.triangles[~weapon[mesh.triangles].any(axis=1) & ~np.isin(triangle_bone, list(held))]
    faces = body[pdx_motion._evenly(np.arange(len(body)), BODY_FACES)] if len(body) else body
    sample = pdx_motion._evenly(vertices, SAMPLES)
    matrices = pdx_deform.skinning_matrices(mesh, anim)
    shares = np.full(matrices.shape[0], np.nan)
    for frame in range(0, matrices.shape[0], step):
        moved = pdx_deform.skin(mesh, matrices[frame])
        centres, normals = pdx_motion.face_centres(moved, faces)
        shares[frame] = _inside_share(moved[sample], centres, normals, DEPTH * height)
    return shares


def worst_inside(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, step: int = FRAME_STEP) -> Dict[str, float]:
    """Hand bone name -> the worst share of its weapon inside the body in any sampled frame of the clip (`step` 1: every frame)."""

    return {hand: float(np.nanmax(inside_shares(mesh, anim, hand, vertices, step))) for hand, vertices in weapon_vertices(mesh).items()}
