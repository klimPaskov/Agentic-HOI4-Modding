"""The skin stress gate: does a unit's skin hold under every motion its body plan may play, not only under its own clips?

The route used to fit each unit's weights to that run's own clips, and a skin fitted that way passes those clips and fails others. Played on
each other's exported skins (2026-11-28, five Tripo humanoids, every unit's clips on every unit's skin), the failures followed the skin, not
the clips: one skin failed none of the five clip sets, another all five, and a skin that passed its own gentle clips failed three foreign
sets. A skin that passes a wide set of motions keeps passing clips it never saw. So the gate plays a fixed stress set on the skin, before
any clip is chosen, with the kit's own skin measures:

- the shoulder swell and the girdle's tear (`lib/tripo_shoulder`),
- the share of the mesh's edges stretched past 1.5 times or squashed under 0.5 times in the worst frame (`pdx_deform.deformation_report`),
judged against the range of motion's own limits (`ROM_*_LIMIT`, calibrated below) or, for an added clip set, the clip limits of
TRIPO-SHOULDER-TEAR and -SWELL.

The stress set is the body plan's range of motion, made here by rule on the standard humanoid skeleton (`rom_clips`), plus any clip sets
the caller adds (other units' exported `.mesh` and `.anim` files, played on this skin by each bone's world turn from rest, `retarget`).
The range of motion is aimed in the body's own axes (up, the character's left, forward), so it does not depend on an A or T rest pose.
Numpy only: no Blender, no heavy slot.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.spatial.transform import Rotation, Slerp

from lib import pdx_deform, pdx_motion, tripo_shoulder

FPS = 30.0
FRAMES = 31

# Limits on the range of motion, set 2026-11-29 on five exported Tripo humanoids whose skins were also judged by every other unit's clips
# (worst value over the eight range-of-motion clips, girdle / swell / edge share):
#   held under foreign clips:   demon_g 0.032 / 0.023 / 0.006    zombie_s 0.070 / 0.045 / 0.014
#   failed under foreign clips: hobgoblin 0.100 / 0.068 / 0.054  rider r7 0.108 / 0.076 / 0.018  mage r8 0.074 / 0.042 / 0.052
# Each limit sits between the worst held skin and the failing skins it separates: the rider and the hobgoblin by the girdle and the swell,
# the hobgoblin and the robed mage by the edges. The range of motion moves each limb alone, so it stresses the girdle less than a whole
# made clip, and its limits are lower than the clip limits of TRIPO-SHOULDER-TEAR and -SWELL, which judge the added clip sets.
ROM_GIRDLE_LIMIT = 0.085
ROM_SWELL_LIMIT = 0.058
ROM_EDGE_SHARE_LIMIT = 0.03

HUMANOID_BONES = ("Hips", "LeftUpLeg", "LeftLeg", "LeftFoot", "LeftToeBase", "RightUpLeg", "RightLeg", "RightFoot", "RightToeBase",
                  "Spine", "Spine01", "Spine02", "LeftShoulder", "LeftArm", "LeftForeArm", "LeftHand", "neck", "Head",
                  "RightShoulder", "RightArm", "RightForeArm", "RightHand")

# Each key: (time 0..1, {bone: aim in body axes}, extra). An aim is (lateral, up, forward), lateral toward the bone's own side (the left
# side's bones toward the character's left, the right side's toward the right). Centre bones read lateral toward the left. A bone's aim
# is the direction from its joint to its child's joint. Extra: "drop" (the hips lowered by this share of the height), "pitch" (the hips
# turned back about the lateral axis, degrees, positive falls backward), "yaw" (the hips turned about up, degrees, positive to the left).
ARMS = ("Arm", "ForeArm")
ROM: Dict[str, List[Tuple[float, Dict[str, Tuple[float, float, float]], Dict[str, float]]]] = {
    "rom_side_raise": [(0.5, {"LeftArm": (0.26, 0.97, 0.0), "LeftForeArm": (0.26, 0.97, 0.0),
                              "RightArm": (0.26, 0.97, 0.0), "RightForeArm": (0.26, 0.97, 0.0)}, {})],
    "rom_front_raise": [(0.5, {"LeftArm": (0.15, 0.8, 0.58), "LeftForeArm": (0.15, 0.8, 0.58),
                               "RightArm": (0.15, 0.8, 0.58), "RightForeArm": (0.15, 0.8, 0.58)}, {})],
    "rom_strike": [(0.4, {"RightArm": (0.25, 0.75, -0.6), "RightForeArm": (0.1, 0.2, -0.97)}, {"yaw": -25}),
                   (0.75, {"RightArm": (0.1, -0.35, 0.93), "RightForeArm": (-0.1, -0.7, 0.7),
                           "LeftArm": (0.3, -0.3, 0.9), "LeftForeArm": (-0.4, 0.8, 0.45)}, {"yaw": 25})],
    "rom_guard": [(0.5, {"LeftArm": (0.35, -0.25, 0.9), "LeftForeArm": (-0.45, 0.8, 0.4),
                         "RightArm": (0.35, -0.25, 0.9), "RightForeArm": (-0.45, 0.8, 0.4)}, {})],
    "rom_across": [(0.5, {"LeftArm": (-0.55, -0.15, 0.82), "LeftForeArm": (-0.95, 0.05, 0.3),
                          "RightArm": (-0.55, -0.15, 0.82), "RightForeArm": (-0.95, 0.05, 0.3)}, {})],
    "rom_lunge": [(0.5, {"LeftUpLeg": (0.05, -0.35, 0.94), "LeftLeg": (0.0, -1.0, 0.05), "RightUpLeg": (0.05, -0.75, -0.66),
                         "RightLeg": (0.0, -0.55, -0.83), "Spine": (0.0, 0.85, 0.53)}, {"drop": 0.12})],
    "rom_bend_twist": [(0.5, {"Spine": (0.0, 0.75, 0.66), "Spine01": (0.25, 0.75, 0.6), "Spine02": (0.3, 0.8, 0.5)}, {"yaw": 30})],
    "rom_fall_back": [(0.6, {"LeftArm": (0.9, 0.3, -0.3), "RightArm": (0.9, 0.3, -0.3), "LeftUpLeg": (0.1, -0.9, 0.4),
                             "RightUpLeg": (0.1, -0.9, 0.4)}, {"pitch": 75})],
}


class StressError(RuntimeError):
    pass


@dataclass
class ClipStress:
    source: str  # "rom" or the clip set's name
    clip: str
    girdle: float
    swell: float
    stretched_share: float
    squashed_share: float
    worst_frame: int

    def limits(self) -> Tuple[float, float, Optional[float]]:
        """(girdle, swell, edge share) limits: the range of motion's own, or for an added clip set the shoulder checks' clip limits and no
        edge limit (a made clip's stretch is judged by UNIT-ANIM-STRETCH on the unit's own clips)."""

        if self.source == "rom":
            return ROM_GIRDLE_LIMIT, ROM_SWELL_LIMIT, ROM_EDGE_SHARE_LIMIT
        return tripo_shoulder.GIRDLE_LIMIT, tripo_shoulder.SWELL_LIMIT, None

    def failures(self) -> List[str]:
        girdle, swell, edges = self.limits()
        out = []
        if self.girdle > girdle:
            out.append(f"girdle {self.girdle:.3f} > {girdle}")
        if self.swell > swell:
            out.append(f"swell {self.swell:.3f} > {swell}")
        worst = max(self.stretched_share, self.squashed_share)
        if edges is not None and worst > edges:
            out.append(f"edges {worst:.3f} > {edges}")
        return out


@dataclass
class StressReport:
    rows: List[ClipStress] = field(default_factory=list)
    note: str = ""

    @property
    def failed(self) -> List[ClipStress]:
        return [row for row in self.rows if row.failures()]


# ---- the body's axes and the world pose ------------------------------------------------------------------------------------

def _world_bind(mesh: pdx_deform.SkinnedMesh) -> np.ndarray:
    return np.linalg.pinv(mesh.inverse_bind)


def body_axes(mesh: pdx_deform.SkinnedMesh) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(up, left, forward) unit vectors of a humanoid's rest pose: up from the hips to the head, left from the right upper arm to the left,
    forward the way the toes point."""

    index = {name: i for i, name in enumerate(mesh.bones)}
    need = ("Hips", "Head", "LeftArm", "RightArm")
    if any(name not in index for name in need):
        raise StressError(f"not a standard humanoid skeleton: it lacks {', '.join(n for n in need if n not in index)}")
    joints = pdx_motion.rest_joints(mesh)
    up = joints[index["Head"]] - joints[index["Hips"]]
    up /= np.linalg.norm(up)
    left = joints[index["LeftArm"]] - joints[index["RightArm"]]
    left -= up * float(left @ up)
    left /= np.linalg.norm(left)
    # The bone names fix the handedness: Mixamo and the kit's export are right-handed, Y up, the character's left on its LeftArm side, so
    # forward is left x up. The toe joints are not used: on Tripo exports they can sit behind the foot joint.
    forward = np.cross(left, up)
    return up, left, forward


def _rotation_between(u: np.ndarray, v: np.ndarray) -> np.ndarray:
    u, v = u / np.linalg.norm(u), v / np.linalg.norm(v)
    axis = np.cross(u, v)
    s, c = float(np.linalg.norm(axis)), float(u @ v)
    if s < 1e-9:
        if c > 0:
            return np.eye(3)
        other = np.array([1.0, 0, 0]) if abs(u[0]) < 0.9 else np.array([0, 1.0, 0])
        axis = np.cross(u, other)
        return Rotation.from_rotvec(axis / np.linalg.norm(axis) * np.pi).as_matrix()
    return Rotation.from_rotvec(axis / s * np.arctan2(s, c)).as_matrix()


def _order(parents: Sequence[int]) -> List[int]:
    order, seen = [], set()

    def visit(i: int) -> None:
        if i in seen:
            return
        if parents[i] >= 0:
            visit(parents[i])
        seen.add(i)
        order.append(i)

    for i in range(len(parents)):
        visit(i)
    return order


def _animation(mesh: pdx_deform.SkinnedMesh, world_rot: np.ndarray, root_shift: np.ndarray) -> pdx_deform.Animation:
    """An Animation from per-frame world rotations (F, B, 3, 3) of every bone, with the bind's local translations and the root moved."""

    bind = _world_bind(mesh)
    frames = world_rot.shape[0]
    channels = {}
    for j, name in enumerate(mesh.bones):
        p = mesh.parents[j]
        if p < 0:
            local = world_rot[:, j]
            t = np.tile(bind[j, :3, 3], (frames, 1)) + root_shift
        else:
            local = np.linalg.inv(world_rot[:, p]) @ world_rot[:, j]
            t = np.tile((np.linalg.inv(bind[p]) @ bind[j])[:3, 3], (frames, 1))
        channels[name] = {"t": t, "q": Rotation.from_matrix(local).as_quat(), "s": np.ones(frames)}
    return pdx_deform.Animation(fps=FPS, frames=frames, channels=channels)


# ---- the range of motion ---------------------------------------------------------------------------------------------------

def _first_child(mesh: pdx_deform.SkinnedMesh, j: int) -> Optional[int]:
    kids = [k for k, p in enumerate(mesh.parents) if p == j]
    if not kids:
        return None
    named = {mesh.bones[k]: k for k in kids}
    for want in ("ForeArm", "Hand", "Leg", "Foot", "Spine01", "Spine02", "neck", "Head", "LeftArm", "RightArm"):
        for name, k in named.items():
            if name.endswith(want) and not name.startswith(("LeftShoulder", "RightShoulder")):
                return k
    return kids[0]


def _key_rotations(mesh: pdx_deform.SkinnedMesh, aims: Dict[str, Tuple[float, float, float]], extra: Dict[str, float]) -> np.ndarray:
    """(B, 3, 3) world-axis turn of each bone at one key: the hips by `extra`, then each aimed bone onto its aim, in chain order."""

    up, left, forward = body_axes(mesh)
    joints = pdx_motion.rest_joints(mesh)
    chain = np.tile(np.eye(3), (len(mesh.bones), 1, 1))
    for j in _order(mesh.parents):
        name = mesh.bones[j]
        p = mesh.parents[j]
        parent_chain = chain[p] if p >= 0 else np.eye(3)
        own = np.eye(3)
        if p < 0:
            own = (Rotation.from_rotvec(up * np.radians(extra.get("yaw", 0.0)))
                   * Rotation.from_rotvec(-left * np.radians(extra.get("pitch", 0.0)))).as_matrix()
        elif name in aims:
            child = _first_child(mesh, j)
            if child is not None:
                lateral, u, f = aims[name]
                side = -left if name.startswith("Right") else left
                target = lateral * side + u * up + f * forward
                current = parent_chain @ (joints[child] - joints[j])
                own = _rotation_between(current, target)
        chain[j] = own @ parent_chain if p >= 0 else own
    return chain


def aimed_clip(mesh: pdx_deform.SkinnedMesh, keys, frames: int = FRAMES) -> pdx_deform.Animation:
    """A clip from rest through each key and back to rest (unless the last key is at time 1), slerped per bone."""

    height = float(np.ptp(mesh.positions[:, 1])) if len(mesh.positions) else 1.0
    up, _left, _forward = body_axes(mesh)
    times = [0.0] + [k[0] for k in keys]
    chains = [np.tile(np.eye(3), (len(mesh.bones), 1, 1))] + [_key_rotations(mesh, k[1], k[2]) for k in keys]
    drops = [0.0] + [k[2].get("drop", 0.0) for k in keys]
    if times[-1] < 1.0:
        times.append(1.0)
        chains.append(chains[0])
        drops.append(0.0)
    t = np.linspace(0.0, 1.0, frames)
    bind = _world_bind(mesh)[:, :3, :3]
    world = np.empty((frames, len(mesh.bones), 3, 3))
    for j in range(len(mesh.bones)):
        slerp = Slerp(times, Rotation.from_matrix(np.stack([c[j] for c in chains])))
        world[:, j] = slerp(t).as_matrix() @ bind[j]
    shift = -np.interp(t, times, drops)[:, None] * height * up[None]
    return _animation(mesh, world, shift)


def rom_clips(mesh: pdx_deform.SkinnedMesh) -> Dict[str, pdx_deform.Animation]:
    missing = [b for b in ("Hips", "Spine", "Spine01", "Spine02", "Head", "LeftArm", "LeftForeArm", "RightArm", "RightForeArm",
                           "LeftUpLeg", "LeftLeg", "RightUpLeg", "RightLeg") if b not in mesh.bones]
    if missing:
        raise StressError(f"the humanoid range of motion needs the standard skeleton, missing: {', '.join(missing)}")
    return {name: aimed_clip(mesh, keys) for name, keys in ROM.items()}


# ---- other clip sets -------------------------------------------------------------------------------------------------------

def retarget(source: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, target: pdx_deform.SkinnedMesh) -> pdx_deform.Animation:
    """`anim` of `source` carried onto `target` by each bone's world turn from rest. The target keeps its bone lengths, the root's travel
    is scaled by height, and bones the source has not keep their bind pose under their parent."""

    frames = max(anim.frames, 1)
    sw = pdx_deform.skinning_matrices(source, anim) @ _world_bind(source)[None]
    s0, d0 = _world_bind(source), _world_bind(target)
    si = {b: i for i, b in enumerate(source.bones)}
    world = np.empty((frames, len(target.bones), 3, 3))
    shift = np.zeros((frames, 3))
    h_s, h_d = float(np.ptp(source.positions[:, 1])), float(np.ptp(target.positions[:, 1]))
    for j in _order(target.parents):
        name = target.bones[j]
        p = target.parents[j]
        if name in si:
            i = si[name]
            world[:, j] = (sw[:, i, :3, :3] @ np.linalg.inv(s0[i, :3, :3])[None]) @ d0[j, :3, :3][None]
            if p < 0:
                shift = (sw[:, i, :3, 3] - s0[i, :3, 3]) * (h_d / max(h_s, 1e-9))
        elif p >= 0:
            world[:, j] = world[:, p] @ (np.linalg.inv(d0[p, :3, :3]) @ d0[j, :3, :3])[None]
        else:
            world[:, j] = d0[j, :3, :3][None]
    out = _animation(target, world, shift)
    out.fps = anim.fps
    return out


SKELETON_SUFFIX = ".skeleton.json"
LIBRARY = Path(__file__).resolve().parents[1] / "assets" / "motion" / "humanoid"


def _set_stem(path: Path) -> str:
    return path.name[: -len(SKELETON_SUFFIX)] if path.name.endswith(SKELETON_SUFFIX) else path.stem


def skeleton_record(mesh: pdx_deform.SkinnedMesh) -> dict:
    """What a clip set needs of its unit to be carried onto another skin: the bones, their parents, the inverse bind matrices and the
    height. No vertex, triangle or texture (D-191: the kit's motion library ships clip sets and bind-pose skeletons, never meshes)."""

    return {"bones": list(mesh.bones), "parents": [int(p) for p in mesh.parents], "height": round(mesh.height, 6),
            "inverse_bind": [[round(float(v), 7) for v in m.ravel()] for m in mesh.inverse_bind]}


def load_skeleton(path: Path) -> pdx_deform.SkinnedMesh:
    """A `.skeleton.json` as a SkinnedMesh with two marker vertices spanning its height and no triangles."""

    data = json.loads(Path(path).read_text(encoding="utf-8"))
    height = float(data["height"])
    return pdx_deform.SkinnedMesh(positions=np.array([[0.0, 0.0, 0.0], [0.0, height, 0.0]]), triangles=np.zeros((0, 3), np.int64),
                                  joints=np.full((2, 4), -1, np.int32), weights=np.zeros((2, 4), np.float32), bones=list(data["bones"]),
                                  parents=[int(p) for p in data["parents"]],
                                  inverse_bind=np.array(data["inverse_bind"], float).reshape(-1, 4, 4))


def clip_set(mesh_path: Path) -> Tuple[pdx_deform.SkinnedMesh, Dict[str, pdx_deform.Animation]]:
    """A clip set: an exported unit's `.mesh` or a library `<set>.skeleton.json`, and its clips (`<stem>_<clip>.anim` beside it)."""

    mesh_path = Path(mesh_path)
    stem = _set_stem(mesh_path)
    mesh = load_skeleton(mesh_path) if mesh_path.name.endswith(SKELETON_SUFFIX) else pdx_deform.load_mesh(mesh_path)
    anims = {p.stem[len(stem) + 1:]: pdx_deform.load_anim(p) for p in sorted(mesh_path.parent.glob(stem + "_*.anim"))}
    return mesh, anims


def library_sets(root: Path = LIBRARY, leave_out: Sequence[str] = ()) -> List[Path]:
    """The motion library's clip sets (`<set>.skeleton.json`, D-183's motion base and the skin fit's training set), minus `leave_out`."""

    return [p for p in sorted(Path(root).glob("*" + SKELETON_SUFFIX)) if _set_stem(p) not in set(leave_out)]


# ---- the gate --------------------------------------------------------------------------------------------------------------

def measure(mesh: pdx_deform.SkinnedMesh, anims: Dict[str, pdx_deform.Animation], source: str) -> List[ClipStress]:
    _, shoulder = tripo_shoulder.shoulder_findings(mesh, anims)
    edges = max(len(pdx_deform.mesh_edges(mesh)), 1)
    rows = []
    for clip, anim in anims.items():
        report = pdx_deform.deformation_report(mesh, anim)
        s = shoulder.get(clip, {})
        rows.append(ClipStress(source, clip, float(s.get("girdle_share", 0.0)), float(s.get("worst_share", 0.0)),
                               report.stretched_edges / edges, report.squashed_edges / edges, report.worst_frame))
    return rows


def stress(mesh: pdx_deform.SkinnedMesh, extra: Sequence[Path] = (), rom: bool = True) -> StressReport:
    report = StressReport()
    if tripo_shoulder.shoulder_rig(mesh) is None:
        report.note = "no head and two upper arms under one chest: the humanoid stress set does not apply"
        return report
    if rom:
        report.rows += measure(mesh, rom_clips(mesh), "rom")
    for path in extra:
        source, anims = clip_set(path)
        report.rows += measure(mesh, {c: retarget(source, a, mesh) for c, a in anims.items()}, _set_stem(Path(path)))
    return report


def findings(report: StressReport) -> List[dict]:
    return [{"rule": "TRIPO-SKIN-STRESS", "subject": f"{row.source}:{row.clip}",
             "message": f"the skin fails the stress set in {row.source} clip {row.clip} (worst frame {row.worst_frame}): "
                        + ", ".join(row.failures()) + ". The skin method is at fault, not the clip: fix it in the body plan's template",
             "girdle": round(row.girdle, 4), "swell": round(row.swell, 4), "stretched_share": round(row.stretched_share, 4),
             "squashed_share": round(row.squashed_share, 4)} for row in report.failed]
