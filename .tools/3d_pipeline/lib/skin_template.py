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
4. Hard rounds. After the first fit the gate runs on the whole stress set (and the unit's own clips). When clips still fail, every
   `HARD_STRIDE`th frame of each failing clip (at most `HARD_FRAMES` in all, the most varied) joins the training frames at `HARD_WEIGHT`, and the fit runs again from its own result, at
   most `HARD_ROUNDS` times. A round is kept only when it leaves fewer failing clips (then less excess past the limits). The limits never
   change. The bulky builds (wide shoulders, a deep chest) failed on poses the farthest-point sample of the library had left out.
5. The unit's own exported clips (its made attack and death, which it plays in game) train the fit beside the library when given (`own`).
6. Weight inpainting (D-210, `lib/weight_inpaint.py`). When the first fit leaves clips failing, the girdle's weights are also rebuilt from
   the surface around it (the closest outside point's weights where distance and normal agree, a harmonic fill elsewhere) and fitted
   as a second start. The start that scores lower is kept, and the hard rounds go on from it. The score judges as the gate does
   (`_score`): first the failing clips step 7 would not forgive, then every failing clip.
7. The bulky fallback (D-210). Only for a bulky build (`motion_base.is_bulky`): when after the rounds only library sets fail, those sets are
   left out of the judgement and reported (`SkinResult.left_out`, the CLI's `left_out`: set, clip and numbers). The motion base then
   does not use them either. The range of motion and the unit's own clips are never left out: a failure there still fails the unit. When
   every library set fails there is no fallback: the unit fails.
`fit_skin` does 1 to 6, `fit_skin_result` also returns the left-out sets. `tripo/skin_template.py` writes the result into the unit's `.mesh` and runs the gate.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np

from lib import pdx_deform, skin_stress, stretch_smooth, tripo_shoulder, weight_fit, weight_inpaint

STANDARD_BONES = skin_stress.HUMANOID_BONES
WEAPON_BONE = "Weapon"
CHAIN_REGIONS = ("cloak", "wings")
FRAMES_PER_CLIP = 10
LIBRARY_FRAMES = 400  # about the frames of the 6 sets the method was measured with (36 clips of 10)
ITERATIONS = 400  # 150 left orc run2's own attack at girdle 0.173, 400 passes it (2026-11-29)
AREA_WEIGHT = 4.0
AREA_TOLERANCE = 1.2
HARD_ROUNDS = 2
HARD_WEIGHT = 3.0
HARD_STRIDE = 2
HARD_FRAMES = 300  # at most this many hard frames, picked as the most varied: the bulky hobgoblin's 562 ran out of memory (2026-11-29)
LOCK_SHARE = 0.01  # a row with more than this weight on a bone outside the standard set keeps its weights


class TemplateError(RuntimeError):
    pass


@dataclass
class SkinResult:
    mesh: pdx_deform.SkinnedMesh
    left_out: List[dict] = field(default_factory=list)  # {"set", "clip", "girdle", "swell", "stretched_share", "squashed_share", "failures"}
    start: str = "export"  # which start the first fit kept: "export" or "inpainted"
    note: str = ""  # why a bulky unit got no fallback, when every library set fails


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


def _excess(row: skin_stress.ClipStress) -> float:
    girdle, swell, edges = row.limits()
    over = max(row.girdle - girdle, 0.0) + max(row.swell - swell, 0.0)
    if edges is not None:
        over += max(max(row.stretched_share, row.squashed_share) - edges, 0.0)
    return over


def every_set_fails(report: skin_stress.StressReport, library: Sequence[str]) -> bool:
    return bool(library) and set(library) <= {row.source for row in report.rows if row.failures()}


def left_out(report: skin_stress.StressReport, library: Sequence[str], bulky: bool) -> Optional[List[dict]]:
    """The bulky fallback (D-210): the failing library clips as rows of numbers when the unit is bulky, every failing clip belongs
    to a library set (named in `library`) and at least one library set holds, else None. The range of motion and the unit's own clips
    never count as left out, and a non-bulky unit gets no fallback. An empty list means nothing fails."""

    if not bulky:
        return None
    failing = [row for row in report.rows if row.failures()]
    if any(row.source not in library for row in failing) or every_set_fails(report, library):
        return None
    return [{"set": row.source, "clip": row.clip, "girdle": round(row.girdle, 4), "swell": round(row.swell, 4),
             "stretched_share": round(row.stretched_share, 4), "squashed_share": round(row.squashed_share, 4),
             "failures": row.failures()} for row in failing]


def _score(report: skin_stress.StressReport, library: Sequence[str] = (), bulky: bool = False) -> tuple:
    """Lower is better: (clips the gate would fail the unit on, their excess, all failing clips, their excess). The first two are 0 when
    the bulky fallback would pass the unit, so a skin the gate passes always beats one it fails."""

    failing = [row for row in report.rows if row.failures()]
    blocking = failing if left_out(report, library, bulky) is None else []
    return (len(blocking), round(sum(_excess(row) for row in blocking), 6), len(failing), round(sum(_excess(row) for row in failing), 6))


def girdle_region(mesh: pdx_deform.SkinnedMesh) -> np.ndarray:
    mask = np.zeros(len(mesh.positions), bool)
    for side in tripo_shoulder.girdle_regions(mesh).values():
        mask |= side
    return mask


def _inpainted(mesh: pdx_deform.SkinnedMesh, canon: np.ndarray, locked: np.ndarray, standard: List[int], others: List[int]) -> pdx_deform.SkinnedMesh:
    """`mesh` with its girdle's standard-bone weights rebuilt by weight inpainting (step 6), the other rows' weights as they were."""

    dense = stretch_smooth.dense_weights(mesh)
    filled = weight_inpaint.inpaint(mesh, girdle_region(mesh) & ~locked, columns=standard)
    filled[:, others] = dense[:, others]
    sums = filled.sum(axis=1, keepdims=True)
    filled = np.divide(filled, sums, out=dense.copy(), where=sums > 1e-9)
    joints, weights = stretch_smooth.sparse_rows(filled[canon])
    return replace(mesh, joints=joints.astype(mesh.joints.dtype), weights=weights.astype(mesh.weights.dtype))


def _clip_frames(mesh: pdx_deform.SkinnedMesh, row: skin_stress.ClipStress, sets: Dict[str, Path], stride: int) -> List[np.ndarray]:
    """Every `stride`th frame (and the worst one) of one stress clip on `mesh`, as skinning matrices."""

    if row.source == "rom":
        anim = skin_stress.rom_clips(mesh)[row.clip]
    else:
        source, clips = skin_stress.clip_set(sets[row.source])
        anim = skin_stress.retarget(source, clips[row.clip], mesh)
    matrices = pdx_deform.skinning_matrices(mesh, anim)
    keep = sorted(set(range(0, len(matrices), max(stride, 1))) | {min(max(row.worst_frame, 0), len(matrices) - 1)})
    return [matrices[i] for i in keep]


def fit_skin(mesh: pdx_deform.SkinnedMesh, sets: Optional[Sequence[Path]] = None, iterations: int = ITERATIONS,
             area_weight: float = AREA_WEIGHT, area_tolerance: float = AREA_TOLERANCE, own: Sequence[Path] = (),
             rounds: int = HARD_ROUNDS, log=None) -> pdx_deform.SkinnedMesh:
    """`mesh` with its standard-bone weights fitted to the stress set (`sets`: the motion library's sets when None), plus the clip sets in
    `own` (the unit's own exported `.mesh`, whose clips it plays), then up to `rounds` hard rounds (step 4 above)."""

    return fit_skin_result(mesh, sets, iterations, area_weight, area_tolerance, own, rounds, log).mesh


class _Fit:
    """What every fit of one unit shares: the mesh's welded geometry, the training frames and the gate's score."""

    def __init__(self, mesh: pdx_deform.SkinnedMesh, sets: List[Path], own: List[Path], bulky: Optional[bool]) -> None:
        from lib import motion_base  # imported here: the motion base imports the stress gate, not this module, but it is heavy

        self.mesh, self.judged = mesh, [*sets, *own]
        self.library = [skin_stress._set_stem(p) for p in sets]
        self.named = {skin_stress._set_stem(p): p for p in self.judged}
        self.forgiving = motion_base.is_bulky(mesh) if bulky is None else bulky
        self.canon = pdx_deform.weld(mesh.positions, max(mesh.height, 1e-6) * 1e-5)
        self.edges = pdx_deform.mesh_edges(mesh)
        dense = stretch_smooth.dense_weights(mesh)
        self.standard = [mesh.bones.index(b) for b in STANDARD_BONES]
        self.others = [i for i in range(len(mesh.bones)) if i not in self.standard]
        self.locked = dense[:, self.others].sum(axis=1) > LOCK_SHARE if self.others else np.zeros(len(dense), bool)
        self.region = np.zeros(len(mesh.positions), bool)
        self.region[np.unique(self.edges)] = True
        self.region &= ~self.locked
        self.allowed = np.zeros_like(dense, dtype=bool)
        self.allowed[:, self.standard] = True
        self.base = stress_matrices(mesh, sets)
        for path in own:
            source, clips = skin_stress.clip_set(path)
            for anim in clips.values():
                matrices = pdx_deform.skinning_matrices(mesh, skin_stress.retarget(source, anim, mesh))
                self.base.extend(matrices[np.unique(np.linspace(0, len(matrices) - 1, FRAMES_PER_CLIP).round().astype(int))])

    def once(self, start: pdx_deform.SkinnedMesh, hard: List[np.ndarray], iterations: int, area: weight_fit.AreaTerm) -> pdx_deform.SkinnedMesh:
        """One fit from `start` on the training frames, plus the `hard` frames at their higher weight."""

        weights = np.concatenate([np.ones(len(self.base)), np.full(len(hard), HARD_WEIGHT)])
        fitted = weight_fit.fit_dense(start, self.base + hard, self.edges, self.region, allowed=self.allowed, iterations=iterations,
                                      area=area, frame_weights=weights)
        joints, weights_ = stretch_smooth.sparse_rows(fitted[self.canon])
        return replace(self.mesh, joints=joints.astype(self.mesh.joints.dtype), weights=weights_.astype(self.mesh.weights.dtype))

    def stress(self, candidate: pdx_deform.SkinnedMesh) -> skin_stress.StressReport:
        return skin_stress.stress(candidate, self.judged)

    def score(self, candidate: pdx_deform.SkinnedMesh) -> tuple:
        return _score(self.stress(candidate), self.library, self.forgiving)

    def more_hard_frames(self, best: pdx_deform.SkinnedMesh, hard: List[np.ndarray]) -> Optional[List[np.ndarray]]:
        """`hard` with the frames of the clips `best` still fails, at most `HARD_FRAMES` of them, or None when no clip fails."""

        failing = [row for row in self.stress(best).rows if row.failures()]
        if not failing:
            return None
        out = list(hard)
        for row in failing:
            out.extend(_clip_frames(self.mesh, row, self.named, HARD_STRIDE))
        if len(out) > HARD_FRAMES:
            keep = _farthest(np.stack([m[self.standard, :3, :3].ravel() for m in out]), HARD_FRAMES)
            out = [out[i] for i in keep]
        return out


def _checked_sets(mesh: pdx_deform.SkinnedMesh, sets: Optional[Sequence[Path]]) -> List[Path]:
    missing = [b for b in STANDARD_BONES if b not in mesh.bones]
    if missing:
        raise TemplateError(f"not a standard humanoid skeleton: it lacks {', '.join(missing)}")
    if tripo_shoulder.shoulder_rig(mesh) is None:
        raise TemplateError("no head and two upper arms under one chest")
    sets = skin_stress.library_sets() if sets is None else list(sets)
    if not sets:
        raise TemplateError(f"the motion library is empty ({skin_stress.LIBRARY})")
    return sets


def fit_skin_result(mesh: pdx_deform.SkinnedMesh, sets: Optional[Sequence[Path]] = None, iterations: int = ITERATIONS,
                    area_weight: float = AREA_WEIGHT, area_tolerance: float = AREA_TOLERANCE, own: Sequence[Path] = (),
                    rounds: int = HARD_ROUNDS, log=None, inpaint: bool = True, bulky: Optional[bool] = None) -> SkinResult:
    """`fit_skin` with the bulky fallback's left-out sets. `inpaint` allows step 6's second start, `bulky` overrides `is_bulky(mesh)`."""

    say = log or (lambda line: None)
    fit = _Fit(mesh, _checked_sets(mesh, sets), [Path(p) for p in own], bulky)
    area = weight_fit.AreaTerm(_girdle_triangles(mesh, fit.canon), area_weight, area_tolerance)
    best = fit.once(mesh, [], iterations, area)
    best_score = fit.score(best)
    start = "export"
    say(f"fit round 1: {best_score[2]} failing clips (excess {best_score[3]})")
    if inpaint and best_score[2]:
        # step 6: the girdle's weights rebuilt from the surface around it (weight inpainting), fitted as a second start
        alternative = fit.once(_inpainted(mesh, fit.canon, fit.locked, fit.standard, fit.others), [], iterations, area)
        score = fit.score(alternative)
        say(f"inpainted start: {score[2]} failing clips (excess {score[3]})" + ("" if score < best_score else ", not kept"))
        if score < best_score:
            best, best_score, start = alternative, score, "inpainted"
    hard: List[np.ndarray] = []
    for number in range(rounds):
        more = fit.more_hard_frames(best, hard)
        if more is None:
            break
        hard = more
        candidate = fit.once(best, hard, iterations, area)
        score = fit.score(candidate)
        say(f"hard round {number + 1}: {len(hard)} hard frames, {score[2]} failing clips (excess {score[3]})"
            + ("" if score < best_score else ", not kept"))
        if score >= best_score:
            break
        best, best_score = candidate, score
    out = SkinResult(best, [], start)
    if best_score[2]:
        _fall_back(out, fit.stress(best), fit.library, fit.forgiving, say)
    return out


def _fall_back(out: SkinResult, report: skin_stress.StressReport, library: List[str], bulky: bool, log) -> None:
    """Step 7 on the kept fit: the left-out sets, or why a bulky unit gets none."""

    out.left_out = left_out(report, library, bulky) or []
    if bulky and every_set_fails(report, library):
        out.note = f"no bulky fallback: all {len(library)} library sets fail, so the skin method failed on this body: report it"
    if out.left_out or out.note:
        log(out.note or "bulky fallback: left out " + ", ".join(sorted({row["set"] for row in out.left_out})))
