"""Parts of a body never pass through each other, and a limb never warps (TRIPO-BODY-PASS, TRIPO-LIMB-WARP).

The maintainer failed an elephant whose trunk goes through its tusks and several humanoids whose arms deform (2026-11-29).

- `pass_through`: per sampled frame, the share of the mesh's vertices that sit behind the nearest face of a part that is not their own
  neighbour in the skeleton (their dominant bones are `PASS_HOPS` or more steps apart) and were not behind it at rest: a trunk inside a tusk,
  a hand inside the chest. Depth counts from `PASS_DEPTH` of the height, so a skin touching a skin is no pass.
- `limb_warp`: the largest change of a limb bone's length from rest in any frame, over the rest length (a stretched or squashed arm), among
  the bones `LIMB_WORDS` name.
"""

from __future__ import annotations

from typing import Dict, Tuple

import numpy as np
from scipy.spatial import cKDTree

from . import pdx_deform, pdx_motion

PASS_HOPS = 3
PASS_DEPTH = 0.006
PASS_REACH = 0.05
VERTEX_SAMPLES = 6000
FRAME_COUNT = 12
LIMB_WORDS = ("arm", "hand", "shoulder", "upper", "lower", "trunk", "forearm", "leg", "thigh", "shin")


def _sampled_frames(count: int) -> np.ndarray:
    return np.unique(np.linspace(0, count - 1, min(FRAME_COUNT, count)).round().astype(int))


def _inside(moved: np.ndarray, vertices: np.ndarray, hops: np.ndarray, dominant: np.ndarray, faces: np.ndarray, face_bone: np.ndarray,
            reach: float, depth: float) -> np.ndarray:
    """(len(vertices),) True where the vertex is behind the nearest faces of a part more than PASS_HOPS bones away."""

    centres, normals = pdx_motion.face_centres(moved, faces)
    tree = cKDTree(centres)
    distance, nearest = tree.query(moved[vertices], k=6, distance_upper_bound=reach)
    out = np.zeros(len(vertices), bool)
    for column in range(distance.shape[1]):
        ok = np.isfinite(distance[:, column])
        index = np.where(ok, nearest[:, column], 0)
        far = ok & (hops[dominant[vertices], face_bone[index]] >= PASS_HOPS)
        behind = np.einsum("ij,ij->i", moved[vertices] - centres[index], normals[index]) < -depth
        out |= far & behind
    return out


def pass_through(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation) -> Dict[str, object]:
    """{"share": worst share of the sampled vertices newly inside a distant part, "frame": that frame, "rest": the share at rest, "bone": the bone most inside}."""

    if not mesh.skinned or not len(mesh.positions):
        return {"share": 0.0, "frame": 0, "rest": 0.0, "bone": ""}
    height = max(mesh.height, 1e-6)
    hops = pdx_deform.bone_hops(mesh.parents)
    dominant = np.clip(pdx_deform.dominant_bones(mesh), 0, None)
    used = np.unique(mesh.triangles)
    vertices = pdx_motion._evenly(used, VERTEX_SAMPLES)
    faces = mesh.triangles[pdx_motion._evenly(np.arange(len(mesh.triangles)), 20000)]
    face_bone = dominant[faces[:, 0]]
    reach, depth = PASS_REACH * height, PASS_DEPTH * height
    rest = _inside(mesh.positions, vertices, hops, dominant, faces, face_bone, reach, depth)
    matrices = pdx_deform.skinning_matrices(mesh, anim)
    worst, frame_at, bone = 0.0, 0, ""
    for frame in _sampled_frames(matrices.shape[0]):
        moved = pdx_deform.skin(mesh, matrices[frame])
        now = _inside(moved, vertices, hops, dominant, faces, face_bone, reach, depth) & ~rest
        share = float(now.mean())
        if share > worst:
            worst, frame_at = share, int(frame)
            names = dominant[vertices[now]]
            if len(names):
                values, counts = np.unique(names, return_counts=True)
                bone = mesh.bones[int(values[counts.argmax()])]
    return {"share": round(worst, 5), "frame": frame_at, "rest": round(float(rest.mean()), 5), "bone": bone}


def limb_warp(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation) -> Tuple[float, str]:
    """(largest limb bone length change over rest length, that bone) in any frame."""

    joints = pdx_motion.posed_joints(mesh, anim)
    rest = pdx_motion.rest_joints(mesh)
    worst, who = 0.0, ""
    for index, parent in enumerate(mesh.parents):
        name = mesh.bones[index].lower()
        if parent < 0 or not any(word in name for word in LIMB_WORDS):
            continue
        length = float(np.linalg.norm(rest[index] - rest[parent]))
        if length < 0.02 * max(mesh.height, 1e-6):
            continue
        change = float(np.abs(np.linalg.norm(joints[:, index] - joints[:, parent], axis=1) - length).max() / length)
        if change > worst:
            worst, who = change, mesh.bones[index]
    return round(worst, 4), who
