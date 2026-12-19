"""Plant a boot on the ground when a Tripo death ends with both feet in the air (TRIPO-DEATH-FEET).

A total conversion mod's goblin's made death (2026-11-29) lay face down with both boots 3.0% of the height above the ground for the last 15 frames, the lower one
too, while the legs' settle (`tripo_pose.settle_death_legs`) could not take its turn further without kicking a boot up (TRIPO-DEATH-LEG-KICK).
The check judges the lowest foot vertex of the two boots, so one boot on the ground answers it, and a lying body's leg turned a few degrees about
its hip, pitched down about the horizontal line square to the leg, puts a boot there: the foot lowers by the leg's horizontal reach times the angle.

The settle (`plant_death_boot`, run by `run_pilot.ground_exported_clip` after the legs', kick and upper-body settles): for each leg the smallest
pitch, in `STEP_DEGREES` steps up to `MAX_DEGREES`, that brings the lifted boots under `tripo_pose.DEATH_FEET_TARGET`, ramped in from the frame the
hips come down like the legs' settle. A pitch is refused when it makes a boot kick up past the kick limit or opens the thighs past the split
limit. The leg with the smaller pitch wins. Maths on the exported `.mesh` and `.anim`, no Blender.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

import numpy as np

from . import pdx_deform, pdx_motion, tripo_kick, tripo_pose, tripo_splay
from .pdx_binary import read

STEP_DEGREES = 1.0
MAX_DEGREES = 30.0
UP = np.array([0.0, 1.0, 0.0])


@dataclass
class PlantSettle:
    changed: bool
    joint: str = ""
    degrees: float = 0.0
    from_frame: int = 0
    height_before: float = 0.0
    height_after: float = 0.0
    note: str = ""


def _pitch_vectors(posed: np.ndarray, hip: int, ankle: int, weights: np.ndarray, degrees: float) -> np.ndarray:
    """(frames, 3) world rotation vectors turning the leg down about the horizontal line square to hip-to-ankle, `degrees` at full weight."""

    out = np.zeros((len(weights), 3))
    for frame in range(len(weights)):
        reach = posed[frame, ankle] - posed[frame, hip]
        axis = np.cross(UP, reach)
        norm = float(np.linalg.norm(axis))
        if norm > 1e-9 and weights[frame] > 0.0:
            out[frame] = axis / norm * np.radians(degrees) * weights[frame]
    return out


def plant_death_boot(mesh_path: Path, anim_path: Path, out_path: Path, exclude_bones: Sequence[str] = ()) -> PlantSettle:
    """Write `out_path`: `anim_path` with a leg pitched down about its hip so a boot rests on the ground (see the module text)."""

    from . import tripo_final_clearance as FC

    data = bytearray(Path(anim_path).read_bytes())
    mesh = pdx_deform.load_mesh(mesh_path)
    anim = pdx_deform.load_anim(anim_path)

    def unchanged(note: str, height: float = 0.0) -> PlantSettle:
        Path(out_path).write_bytes(bytes(data))
        return PlantSettle(False, height_before=height, height_after=height, note=note)

    legs = pdx_motion.find_legs(mesh)
    if len(legs.legs) != 2 or legs.pelvis < 0:
        return unchanged("no two legs and a pelvis found")
    before = tripo_pose.lifted_death_feet_height(mesh, anim, exclude_bones)
    if before <= tripo_pose.DEATH_FEET_LIMIT:
        return unchanged("the boots are on the ground", before)
    keyed = [joint.name for joint in read(anim_path).child("info").children if "q" in str((joint.properties.get("sa") or [""])[0])]
    onset = tripo_pose._lying_frame(mesh, anim, legs.pelvis)
    weights = tripo_pose._onset_ramp(anim.frames, onset, tripo_pose.LEG_SETTLE_MIN_FRAMES)
    posed = pdx_motion.posed_joints(mesh, anim)
    world = pdx_deform.skinning_matrices(mesh, anim) @ np.linalg.pinv(mesh.inverse_bind)[None]
    kick_ceiling = max(_kick_rise(mesh, anim, exclude_bones), tripo_kick.BOOT_RISE_LIMIT)
    split_before = tripo_splay.thigh_split(mesh, anim)
    split_ceiling = max(float(split_before.max()) if split_before is not None and len(split_before) else 0.0, tripo_splay.split_limit(mesh))
    best: Optional[tuple] = None
    for leg in legs.legs:
        name = mesh.bones[leg.hip]
        if name not in keyed:
            continue
        for degrees in np.arange(STEP_DEGREES, MAX_DEGREES + 1e-9, STEP_DEGREES):
            if best is not None and degrees >= best[0]:
                break
            vectors = _pitch_vectors(posed, leg.hip, leg.ankle, weights, float(degrees))
            q = FC._rotation_vectors_to_quaternions(world, int(mesh.parents[leg.hip]), leg.hip, anim.channels[name]["q"], vectors)
            channels = {key: dict(channel) for key, channel in anim.channels.items()}
            channels[name] = dict(anim.channels[name], q=q)
            result = pdx_deform.Animation(anim.fps, anim.frames, channels)
            if tripo_pose.lifted_death_feet_height(mesh, result, exclude_bones) > tripo_pose.DEATH_FEET_TARGET:
                continue
            split = tripo_splay.thigh_split(mesh, result)
            if _kick_rise(mesh, result, exclude_bones) > kick_ceiling + 1e-6 or (split is not None and len(split) and float(split.max()) > split_ceiling + 1e-6):
                continue
            best = (float(degrees), name, result)
            break
    if best is None:
        return unchanged("no pitch of a leg about its hip puts a boot on the ground within the kick and split limits", before)
    degrees, name, result = best
    tripo_pose._write_rotations(data, keyed, [name], result, weights)
    Path(out_path).write_bytes(bytes(data))
    return PlantSettle(True, name, degrees, onset, before, tripo_pose.lifted_death_feet_height(mesh, result, exclude_bones))


def _kick_rise(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, exclude_bones: Sequence[str]) -> float:
    numbers = tripo_kick.kick_numbers(mesh, anim, exclude_bones)
    return max((leg["rise"] for leg in (numbers or {}).get("legs", {}).values()), default=0.0)
