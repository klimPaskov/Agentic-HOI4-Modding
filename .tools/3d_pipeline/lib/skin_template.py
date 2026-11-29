"""The humanoid template: the standard skeleton and the one skin method every Tripo humanoid gets (D-182). Numpy only, no Blender.

The skeleton. Every humanoid works in the 22 kit bones (`STANDARD_BONES`, the same set `lib/tripo_rig` maps both Tripo rigs onto). Parts
the picture's answers call for are added beside them, never instead of them: the weapon bone for a unit that holds a weapon
(`tripo/pick_preset.py`'s `--weapon`), and secondary chains (a cloak, a robe's skirt, wings) from the job's `chains` (`lib/tripo_chains`).
`skeleton_plan` names them. The skin method below touches only the standard bones: rows on a weapon or chain bone keep their weights.

The skin method, measured 2026-11-29 on eight exported Tripo humanoids (slim and bulky, robed, a rider) against the skin stress gate:
1. Start from the unit's own exported skin (a copy from a donor body needs that donor's mesh, which the kit does not ship).
2. Fit its standard-bone weights with the kit's weight fit (`weight_fit.fit_dense`) to the body plan's whole stress set: the range of
   motion (`skin_stress.rom_clips`) plus every clip set of the motion library (`skin_stress.library_sets`, D-183's motion base, D-191),
   carried onto this skin. A fit to the range of motion alone, or to the unit's own clips, passes those and fails other motion (the bulky
   hobgoblin failed 13 of 24 other units' clips), while a fit to varied whole-body motion keeps passing motion it never saw.
3. The fit penalises the girdle's triangles' area growth as well as edge strain (`weight_fit.AreaTerm` on `tripo_shoulder.girdle_regions`),
   because the gate's girdle tear is area growth. Without it the bulky builds failed a held-out defend or death at the girdle.
`fit_skin` does all three. `tripo/skin_template.py` writes the result into the unit's `.mesh` and runs the gate.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np

from lib import pdx_deform, skin_stress, stretch_smooth, tripo_shoulder, weight_fit

STANDARD_BONES = skin_stress.HUMANOID_BONES
WEAPON_BONE = "Weapon"
CHAIN_REGIONS = ("cloak", "wings")
FRAMES_PER_CLIP = 10
LIBRARY_FRAMES = 400  # about the frames of the 6 sets the method was measured with (36 clips of 10)
ITERATIONS = 400  # 150 left orc run2's own attack at girdle 0.173, 400 passes it (2026-11-29)
AREA_WEIGHT = 4.0
AREA_TOLERANCE = 1.2
LOCK_SHARE = 0.01  # a row with more than this weight on a bone outside the standard set keeps its weights


class TemplateError(RuntimeError):
    pass


@dataclass
class SkeletonPlan:
    standard: Sequence[str]
    weapon_bone: Optional[str]
    chains: Sequence[str]


def skeleton_plan(answers: Dict[str, object], chains: Sequence[str] = ()) -> SkeletonPlan:
    """The humanoid's bones: the standard set, the weapon bone when the answers say it holds a weapon, and the job's chain regions."""

    unknown = [c for c in chains if c not in CHAIN_REGIONS]
    if unknown:
        raise TemplateError(f"unknown chain region: {', '.join(unknown)} (known: {', '.join(CHAIN_REGIONS)})")
    return SkeletonPlan(STANDARD_BONES, WEAPON_BONE if answers.get("weapon") else None, tuple(chains))


def _farthest(features: np.ndarray, count: int) -> np.ndarray:
    """Indices of `count` rows of `features` picked by farthest-point sampling, starting from the row farthest from the mean."""

    if len(features) <= count:
        return np.arange(len(features))
    picked = [int(np.argmax(np.linalg.norm(features - features.mean(axis=0), axis=1)))]
    distance = np.linalg.norm(features - features[picked[0]], axis=1)
    for _ in range(count - 1):
        picked.append(int(np.argmax(distance)))
        distance = np.minimum(distance, np.linalg.norm(features - features[picked[-1]], axis=1))
    return np.sort(np.array(picked))


def stress_matrices(mesh: pdx_deform.SkinnedMesh, sets: Sequence[Path], frames_per_clip: int = FRAMES_PER_CLIP,
                    library_frames: int = LIBRARY_FRAMES) -> List[np.ndarray]:
    """Skinning matrices of the stress set on `mesh`: the range of motion (`frames_per_clip` even samples per clip, all kept) and the
    clips of `sets`, of whose even samples at most `library_frames` are kept, picked by farthest-point sampling on the standard bones'
    turns from rest. A large library then costs the fit no more memory, and the frames it keeps are its most varied poses."""

    def samples(anim: pdx_deform.Animation) -> np.ndarray:
        matrices = pdx_deform.skinning_matrices(mesh, anim)
        return matrices[np.unique(np.linspace(0, len(matrices) - 1, frames_per_clip).round().astype(int))]

    out: List[np.ndarray] = [m for anim in skin_stress.rom_clips(mesh).values() for m in samples(anim)]
    pool: List[np.ndarray] = []
    for path in sets:
        source, clips = skin_stress.clip_set(path)
        for anim in clips.values():
            pool.extend(samples(skin_stress.retarget(source, anim, mesh)))
    if pool:
        standard = [mesh.bones.index(b) for b in STANDARD_BONES]
        features = np.stack([m[standard, :3, :3].ravel() for m in pool])
        out.extend(pool[i] for i in _farthest(features, library_frames))
    return out


def _girdle_triangles(mesh: pdx_deform.SkinnedMesh, canon: np.ndarray) -> np.ndarray:
    mask = np.zeros(len(mesh.positions), bool)
    for side in tripo_shoulder.girdle_regions(mesh).values():
        mask |= side
    tri = canon[mesh.triangles[mask[mesh.triangles].all(axis=1)]]
    tri = tri[(tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 0] != tri[:, 2])]
    return np.unique(np.sort(tri, axis=1), axis=0) if len(tri) else np.zeros((0, 3), np.int64)


def fit_skin(mesh: pdx_deform.SkinnedMesh, sets: Optional[Sequence[Path]] = None, iterations: int = ITERATIONS,
             area_weight: float = AREA_WEIGHT, area_tolerance: float = AREA_TOLERANCE) -> pdx_deform.SkinnedMesh:
    """`mesh` with its standard-bone weights fitted to the stress set (`sets`: the motion library's sets when None)."""

    missing = [b for b in STANDARD_BONES if b not in mesh.bones]
    if missing:
        raise TemplateError(f"not a standard humanoid skeleton: it lacks {', '.join(missing)}")
    if tripo_shoulder.shoulder_rig(mesh) is None:
        raise TemplateError("no head and two upper arms under one chest")
    sets = skin_stress.library_sets() if sets is None else list(sets)
    if not sets:
        raise TemplateError(f"the motion library is empty ({skin_stress.LIBRARY})")
    canon = pdx_deform.weld(mesh.positions, max(mesh.height, 1e-6) * 1e-5)
    edges = pdx_deform.mesh_edges(mesh)
    dense = stretch_smooth.dense_weights(mesh)
    standard = [mesh.bones.index(b) for b in STANDARD_BONES]
    others = [i for i in range(len(mesh.bones)) if i not in standard]
    locked = dense[:, others].sum(axis=1) > LOCK_SHARE if others else np.zeros(len(dense), bool)
    region = np.zeros(len(mesh.positions), bool)
    region[np.unique(edges)] = True
    region &= ~locked
    allowed = np.zeros_like(dense, dtype=bool)
    allowed[:, standard] = True
    area = weight_fit.AreaTerm(_girdle_triangles(mesh, canon), area_weight, area_tolerance)
    fitted = weight_fit.fit_dense(mesh, stress_matrices(mesh, sets), edges, region, allowed=allowed, iterations=iterations, area=area)
    joints, weights = stretch_smooth.sparse_rows(fitted[canon])
    return replace(mesh, joints=joints.astype(mesh.joints.dtype), weights=weights.astype(mesh.weights.dtype))
