"""The humanoid motion base (D-183): a unit's idle, move, retreat and defend made from the motion library, distinct per type in its mod.

A type's attack and death stay its own made clips. The other four roles come from the body plan's proven base, the kit's humanoid motion
library (`lib/skin_stress.LIBRARY`, fetched by `tripo/motion_library.py fetch`), whose clips the template's skin was fitted to:

1. **Candidates.** Every library set's clip of the role, carried onto the unit's skeleton (`skin_stress.retarget`: each bone's world turn
   from rest, the unit's own bone lengths, the root's travel scaled by height).
2. **Layers per type** (`Layers`), all on the standard bones' local turns, so they work on any standard humanoid:
   - `tempo` plays the clip faster or slower (a loop stays a loop).
   - `amplitude` scales every bone's turn about the clip's mean pose (bigger or smaller motion).
   - `lean` bends the spine forward (positive) or back, and the head takes back `HEAD_KEEP` of it so the eyes stay level.
   - `stance` turns each thigh outward and each foot back by the same angle (a wider, heavier stance).
   - carry: for a unit that holds a weapon, the arm (or both arms, when the other hand rests on the weapon in the unit's own idle) keeps
     the unit's own grip (the mean pose of its own exported idle) and only `swing` of the library arm's motion. The weapon is held as the
     unit's own export holds it, never as another unit held another weapon. Only a real weapon is carried (`weapon_hands`: at least
     `weapon_contract.MIN_LENGTH` of the height long). Claws and long fingers leave the hand free.
   - free hands: a free hand that sinks into the body has its upper arm turned out from the body (`clear_free_hands`), the same angle
     in every frame, up to `ABDUCT_MAX`.
   After the layers the whole clip turns about the up axis by its mean hip turn (`hip_turn`), so it faces the unit's front on average: a
   library unit that stood sideways in its defend or idle would otherwise turn this unit sideways too. Then every frame is put back on
   the ground: the hips move so the lowest foot is where it was before the layers.
3. **Gates**, each clip on this unit's skin, with the route's own limits (nothing here loosens a check): the skin stress clip limits
   (girdle and swell, `skin_stress.measure`), TRIPO-BODY-PASS and TRIPO-LIMB-WARP (`body_pass`), TRIPO-WEAPON-IN-BODY (`weapon_body`),
   the hips facing within the role's `MAX_TURN` of the front in every frame (TRIPO-BASE-FACING), a free hand at most
   `MAX_FREE_HAND_INSIDE` inside the body (TRIPO-FREE-HAND-IN-BODY), each role reading as itself (`role_faults`: a move walks,
   TRIPO-BASE-NO-GAIT; a retreat walks back or turns away, TRIPO-BASE-RETREAT-IN-PLACE; a defend holds a stance `MIN_POSE_GAP` from the
   idle, TRIPO-BASE-DEFEND-AS-IDLE), and the four roles distinct from each other by `DISTINCT_RATIO` of their motion, where a tempo change
   alone does not count within one unit.
4. **Distinct in the mod.** The mod's record (`<mod root>/.hoi4_3d/motion_base.json`, beside the clip claims of `lib/anim_claims.py`)
   lists every earlier unit's source clip and layers. Each of them is rebuilt on this unit's skeleton, and a candidate must differ from
   every one of the same role by at least `DISTINCT_RATIO` of the larger clip's motion (`pdx_motion.clip_distance`), with a different
   tempo counting as a difference (`TEMPO_STEP`). Among the passing candidates the most distinct one wins. A reskin of the same people
   (`reskin_of`) is not compared with the unit it reskins.
5. **Varied retreats.** A retreat that walks backward (`retreat_gait.retreat_kind`) is refused when it would bring the mod's backward share
   past TRIPO-RETREAT-VARIETY's limit, a retreat of a kind the mod has fewest of is preferred, and a backward walk loses every tie.

`build` returns the four clips and a report. `tripo/motion_base.py` writes them into the unit's files and adds the unit to the record.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.spatial.transform import Rotation

from lib import body_pass, pdx_deform, pdx_motion, retreat_gait, skin_stress, tripo_shoulder, weapon_body

ROLES = ("idle", "move", "retreat", "defend")
RECORD = Path(".hoi4_3d") / "motion_base.json"
SCHEMA = "1.0.0"
SPINE = ("Spine", "Spine01", "Spine02")
HEAD_KEEP = 0.6
ARM_CHAIN = ("Shoulder", "Arm", "ForeArm", "Hand")
TWO_HAND_REACH = 0.08  # the other hand within this share of the height of the weapon in the unit's own idle holds it too
DISTINCT_RATIO = 0.25  # two units' clips of one role differ by at least this share of the larger clip's motion (UNIT-ANIM-SAME uses 0.12)
TEMPO_STEP = 0.12  # tempos this far apart (as a ratio) make two clips distinct on their own
# The layer grid, searched in an order fixed by the unit type, so two types start from different layers even in an empty mod.
TEMPOS = (1.0, 0.86, 1.16)
AMPLITUDES = (1.0, 0.8, 1.2)
LEANS = (0.0, 7.0, -4.0)
STANCES = (0.0, 5.0)
SWING = 0.35
LAYERS_PER_SET = 12  # layer combinations scored per library set, the first of the type's order (the whole grid took 8 min a unit)
# The route's limits (tripo/owner_motion_checks.py), repeated here so the base never picks a clip the route would fail.
MAX_PASS_SHARE = 0.014
MAX_LIMB_CHANGE = 0.10
MAX_WEAPON_INSIDE = 0.49
MAX_BACKWARD_SHARE = 0.35
MIN_RETREATS = 3
# Degrees the hip line may turn from the front in any frame of a base clip, per role: a stance may stand side-on more than a loop that
# plays all the time. The exported Tripo units' own clips turn up to 32.
MAX_TURN = {"idle": 20.0, "move": 20.0, "defend": 40.0, "retreat": 40.0}
MAX_FREE_HAND_INSIDE = 0.02  # a free hand's share behind the body's skin in any frame (the hand that sank into the belly read 0.055 to 0.12)
ABDUCT_STEP = 6.0  # degrees the free upper arm turns out from the body per try when its hand sinks in
ABDUCT_MAX = 30.0
MIN_POSE_GAP = 0.06  # defend holds a stance apart from idle: the mean joint gap of their mean poses, as a share of the height
#                      (made defends 0.067 to 0.084, a library defend that read as idle 0.041)


class BaseError(RuntimeError):
    pass


@dataclass(frozen=True)
class Layers:
    tempo: float = 1.0
    amplitude: float = 1.0
    lean: float = 0.0
    stance: float = 0.0
    swing: float = SWING


@dataclass
class Choice:
    role: str
    source: str  # the library set
    layers: Layers
    kind: str = ""  # a retreat's kind
    distance: Optional[float] = None  # the smallest distance to the mod's other units' clips of the role, as a share of motion
    numbers: Dict[str, object] = field(default_factory=dict)

    def record(self) -> dict:
        return {"set": self.source, "layers": asdict(self.layers), "kind": self.kind}


# ---- quaternion helpers (x, y, z, w, as the .anim files and scipy store them) ---------------------------------------------------

def _rot(q: np.ndarray) -> Rotation:
    return Rotation.from_quat(np.asarray(q, float))


def _mean(q: np.ndarray) -> Rotation:
    return _rot(q).mean()


def _world_bind(mesh: pdx_deform.SkinnedMesh) -> np.ndarray:
    return np.linalg.inv(mesh.inverse_bind)


def _local_axis(mesh: pdx_deform.SkinnedMesh, bone: str, world_axis: np.ndarray) -> np.ndarray:
    rotation = _world_bind(mesh)[mesh.bones.index(bone), :3, :3]
    rotation = rotation / np.cbrt(max(abs(np.linalg.det(rotation)), 1e-12))
    axis = rotation.T @ world_axis
    return axis / max(np.linalg.norm(axis), 1e-12)


def _turn(channels: Dict[str, Dict[str, np.ndarray]], bone: str, axis: np.ndarray, degrees: float) -> None:
    if bone in channels and abs(degrees) > 1e-9:
        extra = Rotation.from_rotvec(axis * np.radians(degrees))
        channels[bone]["q"] = (_rot(channels[bone]["q"]) * extra).as_quat()


# ---- layers ----------------------------------------------------------------------------------------------------------------

def _copy(anim: pdx_deform.Animation) -> pdx_deform.Animation:
    return pdx_deform.Animation(anim.fps, anim.frames, {b: {k: np.array(v, float) for k, v in c.items()} for b, c in anim.channels.items()})


def retime(anim: pdx_deform.Animation, tempo: float) -> pdx_deform.Animation:
    """`anim` played `tempo` times as fast, as a loop: the new frames sample the old ones evenly, wrapping at the end."""

    if abs(tempo - 1.0) < 1e-9 or anim.frames < 2:
        return _copy(anim)
    frames = max(int(round(anim.frames / tempo)), 2)
    at = np.arange(frames) * (anim.frames / frames)
    low = np.floor(at).astype(int) % anim.frames
    high = (low + 1) % anim.frames
    share = (at - np.floor(at))[:, None]
    channels = {}
    for bone, channel in anim.channels.items():
        q = np.asarray(channel["q"], float)
        a, b = q[low], q[high]
        b = np.where((a * b).sum(axis=1, keepdims=True) < 0, -b, b)
        mixed = a * (1 - share) + b * share
        t = np.asarray(channel["t"], float)
        s = np.asarray(channel["s"], float).reshape(len(q), -1)
        channels[bone] = {"q": mixed / np.linalg.norm(mixed, axis=1, keepdims=True), "t": t[low] * (1 - share) + t[high] * share,
                          "s": (s[low] * (1 - share) + s[high] * share).reshape(frames, *np.shape(channel["s"])[1:])}
    return pdx_deform.Animation(anim.fps, frames, channels)


def _scale_about_mean(q: np.ndarray, centre: Rotation, gain: float) -> np.ndarray:
    return (centre * Rotation.from_rotvec((centre.inv() * _rot(q)).as_rotvec() * gain)).as_quat()


def weapon_hands(mesh: pdx_deform.SkinnedMesh, own_idle: Optional[pdx_deform.Animation]) -> Dict[str, np.ndarray]:
    """Hand bone name -> its weapon's vertices, for the hands that hold a real weapon. Claws and long fingers reach past the grip too
    (`weapon_body.weapon_vertices`), but a weapon is at least `weapon_contract.MIN_LENGTH` of the height long in the unit's own idle; a
    clawed hand stays a free hand, swings with the library arm and is kept out of the body."""

    from lib import weapon_contract

    carried = weapon_body.weapon_vertices(mesh)
    if not carried or own_idle is None:
        return carried if own_idle is None else {}
    return {hand: carried[hand] for hand in weapon_contract.analyse(mesh, own_idle)}


def free_hands(mesh: pdx_deform.SkinnedMesh, carry: Dict[str, np.ndarray]) -> List[str]:
    """The hands the carry does not hold on a weapon."""

    return [side + "Hand" for side in ("Left", "Right") if side + "Hand" in mesh.bones and side + "Hand" not in carry]


def free_hand_inside(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, hand: str, step: int = weapon_body.FRAME_STEP) -> float:
    """The largest share of a free hand's vertices (fingers and claws included) behind the body's skin in any sampled frame."""

    index = mesh.bones.index(hand)
    vertices = np.nonzero(np.isin(pdx_deform.dominant_bones(mesh), weapon_body._descendants(mesh, index)))[0]
    if not len(vertices):
        return 0.0
    shares = weapon_body.inside_shares(mesh, anim, hand, vertices, step)
    return float(np.nanmax(shares)) if np.isfinite(shares).any() else 0.0


def clear_free_hands(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, hands: Sequence[str]) -> pdx_deform.Animation:
    """The clip with each free hand that sinks into the body moved out: its upper arm turns away from the body's middle in `ABDUCT_STEP`
    steps, the same angle in every frame, until the hand is out (`MAX_FREE_HAND_INSIDE`) or `ABDUCT_MAX` is reached. The gate still
    measures the result."""

    _up, left, forward = skin_stress.body_axes(mesh)
    out = anim
    for hand in hands:
        side = hand[: -len("Hand")]
        arm = side + "Arm"
        if arm not in out.channels or free_hand_inside(mesh, out, hand) <= MAX_FREE_HAND_INSIDE:
            continue
        hand_i, hips_i = mesh.bones.index(hand), mesh.bones.index("Hips")
        rest = pdx_motion.rest_joints(mesh)
        outward = 1.0 if float((rest[hand_i] - rest[hips_i]) @ left) > 0 else -1.0

        def spread(clip: pdx_deform.Animation) -> float:
            joints = pdx_motion.posed_joints(mesh, clip)
            return float(((joints[:, hand_i] - joints[:, hips_i]) @ left).mean()) * outward

        def turned(degrees: float, sign: float) -> pdx_deform.Animation:
            trial = _copy(out)
            _turn(trial.channels, arm, _local_axis(mesh, arm, forward * sign), degrees)
            return trial

        # which way about the front axis takes this hand away from the body's middle
        sign = 1.0 if spread(turned(ABDUCT_STEP, 1.0)) > spread(turned(ABDUCT_STEP, -1.0)) else -1.0
        steps = int(round(ABDUCT_MAX / ABDUCT_STEP))
        for step in range(1, steps + 1):
            trial = turned(ABDUCT_STEP * step, sign)
            if free_hand_inside(mesh, trial, hand) <= MAX_FREE_HAND_INSIDE or step == steps:
                out = trial
                break
    return out


def free_hand_faults(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, free: Sequence[str]) -> Tuple[List[str], Dict[str, float]]:
    """TRIPO-FREE-HAND-IN-BODY for each free hand deeper than `MAX_FREE_HAND_INSIDE` in the body in any sampled frame."""

    faults, numbers = [], {}
    for hand in free:
        share = free_hand_inside(mesh, anim, hand)
        numbers[f"free_{hand}"] = round(share, 4)
        if share > MAX_FREE_HAND_INSIDE:
            faults.append(f"TRIPO-FREE-HAND-IN-BODY {hand} {share:.3f}")
    return faults, numbers


def pose_gap(mesh: pdx_deform.SkinnedMesh, first: pdx_deform.Animation, second: pdx_deform.Animation) -> float:
    """The mean distance between two clips' mean poses, per joint, as a share of the height (a held stance, unlike `distinctness`)."""

    a, b = pdx_motion.body_poses(mesh, first).mean(axis=0), pdx_motion.body_poses(mesh, second).mean(axis=0)
    return float(np.linalg.norm(a - b, axis=1).mean())


def carry_pose(mesh: pdx_deform.SkinnedMesh, own_idle: Optional[pdx_deform.Animation]) -> Dict[str, np.ndarray]:
    """Bone -> the unit's own grip (mean local turn in its own idle) for the weapon arm(s) and the weapon's bones. Empty when unarmed."""

    if own_idle is None:
        return {}
    held = weapon_hands(mesh, own_idle)
    if not held:
        return {}
    joints = pdx_motion.posed_joints(mesh, own_idle)[own_idle.frames // 2]
    positions = pdx_deform.skin(mesh, pdx_deform.skinning_matrices(mesh, own_idle)[own_idle.frames // 2])
    sides = set()
    for hand, vertices in held.items():
        side = "Left" if hand.lower().startswith("left") else "Right"
        sides.add(side)
        other = ("Right" if side == "Left" else "Left") + "Hand"
        if other in mesh.bones and len(vertices):
            reach = np.linalg.norm(positions[vertices] - joints[mesh.bones.index(other)], axis=1).min()
            if reach <= TWO_HAND_REACH * max(mesh.height, 1e-6):
                sides.add("Right" if side == "Left" else "Left")
    bones = [side + part for side in sorted(sides) for part in ARM_CHAIN]
    hands = [mesh.bones.index(h) for h in held]
    bones += [mesh.bones[i] for h in hands for i in weapon_body._descendants(mesh, h) if mesh.bones[i] not in skin_stress.HUMANOID_BONES]
    return {b: _mean(own_idle.channels[b]["q"]).as_quat() for b in bones if b in own_idle.channels}


def hip_turn(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation) -> np.ndarray:
    """Per frame, the degrees the hip line (right thigh to left thigh) turns about the up axis from the front, positive toward forward."""

    up, left, forward = skin_stress.body_axes(mesh)
    joints = pdx_motion.posed_joints(mesh, anim)
    line = joints[:, mesh.bones.index("LeftUpLeg")] - joints[:, mesh.bones.index("RightUpLeg")]
    return np.degrees(np.arctan2(line @ forward, line @ left))


def _face_front(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, root: str) -> None:
    """Turns the whole clip about the up axis by minus its mean hip turn (the root's turn and travel together)."""

    if root not in anim.channels:
        return
    mean = float(hip_turn(mesh, anim).mean())
    if abs(mean) < 1e-6:
        return
    up, left, forward = skin_stress.body_axes(mesh)
    sign = 1.0 if float(np.cross(up, left) @ forward) > 0 else -1.0  # a turn of +a about up moves left toward forward when sign > 0
    turn = Rotation.from_rotvec(up * np.radians(-mean * sign))
    channel = anim.channels[root]
    channel["q"] = (turn * _rot(channel["q"])).as_quat()
    channel["t"] = turn.apply(channel["t"])


def _lowest_feet(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation) -> np.ndarray:
    feet = [i for i, n in enumerate(mesh.bones) if n in ("LeftFoot", "RightFoot", "LeftToeBase", "RightToeBase")]
    return pdx_motion.posed_joints(mesh, anim)[:, feet, 1].min(axis=1)


def apply_layers(mesh: pdx_deform.SkinnedMesh, anim: pdx_deform.Animation, layers: Layers,
                 carry: Optional[Dict[str, np.ndarray]] = None) -> pdx_deform.Animation:
    """A carried library clip with a type's layers (see the module text), put back on the ground."""

    out = retime(anim, layers.tempo)
    ground = _lowest_feet(mesh, out)
    ch = out.channels
    for bone in skin_stress.HUMANOID_BONES:
        if bone in ch and bone not in (carry or {}):
            ch[bone]["q"] = _scale_about_mean(ch[bone]["q"], _mean(ch[bone]["q"]), layers.amplitude)
    root = next((b for b, p in zip(mesh.bones, mesh.parents) if p < 0), mesh.bones[0])
    if root in ch and layers.amplitude != 1.0:
        t = ch[root]["t"]
        ch[root]["t"] = t.mean(axis=0) + (t - t.mean(axis=0)) * layers.amplitude
    up, left, forward = skin_stress.body_axes(mesh)
    spine = [b for b in SPINE if b in ch]
    for bone in spine:
        _turn(ch, bone, _local_axis(mesh, bone, left), layers.lean / max(len(spine), 1))
    if "Head" in ch:
        _turn(ch, "Head", _local_axis(mesh, "Head", left), -layers.lean * HEAD_KEEP)
    for side, sign in (("Left", 1.0), ("Right", -1.0)):
        axis = forward * sign
        _turn(ch, side + "UpLeg", _local_axis(mesh, side + "UpLeg", axis), layers.stance)
        _turn(ch, side + "Foot", _local_axis(mesh, side + "Foot", axis), -layers.stance)
    for bone, grip in (carry or {}).items():
        if bone in ch:
            q = ch[bone]["q"]
            motion = (_mean(q).inv() * _rot(q)).as_rotvec() * layers.swing * layers.amplitude
            ch[bone]["q"] = (_rot(grip) * Rotation.from_rotvec(motion)).as_quat()
    _face_front(mesh, out, root)
    if root in ch:
        drop = _lowest_feet(mesh, out) - ground
        ch[root]["t"] = ch[root]["t"] - np.outer(drop, [0.0, 1.0, 0.0])
    return out


# ---- the type's layer order and distinctness ------------------------------------------------------------------------------

def layer_grid(unit_type: str, bulky: bool) -> List[Layers]:
    """Every layer combination, in an order fixed by the unit type (a heavier build starts slower and wider)."""

    grid = [Layers(t, a, l, s) for t, a, l, s in itertools.product(TEMPOS, AMPLITUDES, LEANS, STANCES)]
    seed = int(hashlib.sha256(unit_type.encode("utf-8")).hexdigest()[:8], 16)
    order = np.random.default_rng(seed).permutation(len(grid))
    grid = [grid[i] for i in order]
    if bulky:
        grid.sort(key=lambda l: (l.tempo > 1.0, -l.stance))
    return grid


def is_bulky(mesh: pdx_deform.SkinnedMesh) -> bool:
    """Shoulders wider than 0.3 of the height (the hobgoblin and the orcs; the slim units sit near 0.22)."""

    joints = pdx_motion.rest_joints(mesh)
    if "LeftArm" not in mesh.bones or "RightArm" not in mesh.bones:
        return False
    width = np.linalg.norm(joints[mesh.bones.index("LeftArm")] - joints[mesh.bones.index("RightArm")])
    return width / max(mesh.height, 1e-6) > 0.30


def distinctness(mesh: pdx_deform.SkinnedMesh, first: Tuple[pdx_deform.Animation, float], second: Tuple[pdx_deform.Animation, float]) -> float:
    """How distinct two clips of one role are on one skeleton, as a share of the larger clip's motion. A tempo ratio past `TEMPO_STEP`
    counts as fully distinct."""

    (a, tempo_a), (b, tempo_b) = first, second
    if abs(np.log(max(tempo_a, 1e-6) / max(tempo_b, 1e-6))) >= np.log(1 + TEMPO_STEP):
        return 1.0
    larger = max(pdx_motion.motion_amount(mesh, a), pdx_motion.motion_amount(mesh, b), 1e-6)
    return pdx_motion.clip_distance(mesh, a, b) / larger


# ---- the mod's record -----------------------------------------------------------------------------------------------------

def load_record(path: Optional[Path]) -> dict:
    if path is None or not Path(path).is_file():
        return {"schema_version": SCHEMA, "units": {}}
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_unit(path: Path, unit: str, entry: dict) -> None:
    """Add or replace one unit in the record, read again just before the write (the last writer keeps every other unit)."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = load_record(path)
    data["units"][unit] = entry
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    os.replace(temporary, path)


# ---- the build ------------------------------------------------------------------------------------------------------------

def role_faults(mesh: pdx_deform.SkinnedMesh, role: str, anim: pdx_deform.Animation, made: Dict[str, pdx_deform.Animation],
                gait: Optional[dict] = None) -> Tuple[List[str], Dict[str, object]]:
    """Each role reads as itself: a move walks (its feet on the ground slide at least `retreat_gait.MIN_SLIDE` heights a second), a
    retreat falls back (it walks backward or turns away, `retreat_gait.retreat_kind`), and a defend holds a stance at least `MIN_POSE_GAP`
    from the unit's idle. A unit without feet skips the gait checks."""

    faults, numbers = [], {}
    if role == "move":
        slide = retreat_gait.stance_slide(mesh, anim)
        numbers["slide"] = None if slide is None else round(slide, 3)
        if slide is not None and abs(slide) < retreat_gait.MIN_SLIDE:
            faults.append(f"TRIPO-BASE-NO-GAIT the move's feet slide {abs(slide):.3f} heights a second")
    if role == "retreat":
        gait = gait or retreat_gait.retreat_kind(mesh, anim, made.get("move"))
        numbers["slide"] = gait["slide"]
        if gait["slide"] is not None and gait["kind"] not in ("backward", "turned"):
            faults.append(f"TRIPO-BASE-RETREAT-IN-PLACE the retreat neither walks back nor turns away (slide {gait['slide']}, turn {gait['turn']})")
    if role == "defend" and "idle" in made:
        gap = pose_gap(mesh, anim, made["idle"])
        numbers["pose_gap"] = round(gap, 4)
        if gap < MIN_POSE_GAP:
            faults.append(f"TRIPO-BASE-DEFEND-AS-IDLE the defend's stance is {gap:.3f} from the idle's")
    return faults, numbers


def _in_place(gait: Optional[dict]) -> bool:
    return bool(gait) and gait["slide"] is not None and gait["kind"] not in ("backward", "turned")


def _gate(mesh: pdx_deform.SkinnedMesh, role: str, anim: pdx_deform.Animation, armed: bool, free: Sequence[str] = (),
          made: Optional[Dict[str, pdx_deform.Animation]] = None, gait: Optional[dict] = None) -> Tuple[List[str], Dict[str, object]]:
    faults, numbers = [], {}
    turn = float(np.abs(hip_turn(mesh, anim)).max())
    numbers["turn"] = round(turn, 1)
    if turn > MAX_TURN[role]:
        faults.append(f"TRIPO-BASE-FACING hips turn {turn:.0f} degrees from the front")
        return faults, numbers
    faults, more = role_faults(mesh, role, anim, made or {}, gait)
    numbers.update(more)
    if faults:
        return faults, numbers
    change, bone = body_pass.limb_warp(mesh, anim)
    numbers["warp"] = round(float(change), 4)
    if change > MAX_LIMB_CHANGE:
        faults.append(f"TRIPO-LIMB-WARP {bone} {change:.3f}")
    row = skin_stress.measure(mesh, {role: anim}, "base")[0]
    numbers.update(girdle=round(row.girdle, 4), swell=round(row.swell, 4))
    faults += [f"TRIPO-SKIN-STRESS {f}" for f in row.failures()]
    if faults:
        return faults, numbers
    crossing = body_pass.pass_through(mesh, anim)
    numbers["pass"] = round(float(crossing["share"]), 4)
    if crossing["share"] > MAX_PASS_SHARE:
        faults.append(f"TRIPO-BODY-PASS {crossing['share']:.4f} around {crossing['bone']}")
    if armed and not faults:
        for hand, share in weapon_body.worst_inside(mesh, anim).items():
            numbers[f"weapon_{hand}"] = round(float(share), 4)
            if share > MAX_WEAPON_INSIDE:
                faults.append(f"TRIPO-WEAPON-IN-BODY {hand} {share:.2f}")
    if not faults:
        more, shares = free_hand_faults(mesh, anim, free)
        faults += more
        numbers.update(shares)
    return faults, numbers


def build(mesh: pdx_deform.SkinnedMesh, unit: str, unit_type: str, own: Dict[str, pdx_deform.Animation], record: dict,
          library: Path = skin_stress.LIBRARY, reskin_of: Optional[str] = None, tries: int = 12,
          log=None) -> Tuple[Dict[str, pdx_deform.Animation], List[Choice], List[str]]:
    """The unit's four base clips, the choices behind them, and the roles no candidate passed (empty when all four are made)."""

    if tripo_shoulder.shoulder_rig(mesh) is None or any(b not in mesh.bones for b in skin_stress.HUMANOID_BONES):
        raise BaseError("not a standard humanoid skeleton: the humanoid motion base does not apply")
    sets = {skin_stress._set_stem(p): p for p in skin_stress.library_sets(library)}
    if not sets:
        raise BaseError(f"the motion library is empty ({library}): run tripo/motion_library.py fetch")
    loaded = {name: skin_stress.clip_set(path) for name, path in sets.items()}
    carry = carry_pose(mesh, own.get("idle"))
    armed = bool(weapon_body.weapon_vertices(mesh))
    free = free_hands(mesh, carry)
    grid = layer_grid(f"{unit_type}:{unit}", is_bulky(mesh))
    others = {u: e for u, e in record.get("units", {}).items() if u != unit and u != reskin_of and e.get("reskin_of") not in (unit,)}

    def carried(name: str, role: str) -> Optional[pdx_deform.Animation]:
        source, clips = loaded[name]
        return skin_stress.retarget(source, clips[role], mesh) if role in clips else None

    rival_cache: Dict[Tuple[str, str], List[Tuple[pdx_deform.Animation, float]]] = {}

    def rivals(role: str) -> List[Tuple[pdx_deform.Animation, float]]:
        if role not in rival_cache:
            found = []
            for entry in others.values():
                pick = entry.get("roles", {}).get(role)
                if pick and pick["set"] in loaded:
                    base = carried(pick["set"], role)
                    if base is not None:
                        layers = Layers(**pick["layers"])
                        found.append((apply_layers(mesh, base, layers, carry), layers.tempo))
            rival_cache[role] = found
        return rival_cache[role]

    kinds = [e.get("roles", {}).get("retreat", {}).get("kind", "") for e in others.values()]
    kinds = [k for k in kinds if k]
    out: Dict[str, pdx_deform.Animation] = {}
    choices: List[Choice] = []
    failed: List[str] = []
    for role in ROLES:
        scored = []
        # the first LAYERS_PER_SET layers of the type's order for every set, and the rest only when none of those is distinct enough
        for part in (grid[:LAYERS_PER_SET], grid[LAYERS_PER_SET:]):
            for name in sorted(loaded):
                base = carried(name, role)
                if base is None:
                    continue
                for layers in part:
                    anim = apply_layers(mesh, base, layers, carry)
                    gap = min([distinctness(mesh, (anim, layers.tempo), r) for r in rivals(role)], default=1.0)
                    inner = min([distinctness(mesh, (anim, 1.0), (out[r], 1.0)) for r in out], default=1.0)
                    gait = retreat_gait.retreat_kind(mesh, anim, out.get("move")) if role == "retreat" else None
                    scored.append((min(gap, 1.0), min(inner, 1.0), name, layers, anim, gait))
            if any(row[0] >= DISTINCT_RATIO and row[1] >= DISTINCT_RATIO for row in scored):
                break
        order = {layers: i for i, layers in enumerate(grid)}
        # distinct enough first, then a retreat of the kind the mod has fewest of, then the most distinct (in steps of a quarter), then the
        # type's own layer order
        # a footed retreat that stays in place cannot pass (TRIPO-BASE-RETREAT-IN-PLACE), so it is scored last
        scored.sort(key=lambda row: (not (row[0] >= DISTINCT_RATIO and row[1] >= DISTINCT_RATIO),
                                     _in_place(row[5]) if role == "retreat" else False,
                                     (kinds.count(row[5]["kind"]) + (row[5]["kind"] == "backward")) if role == "retreat" else 0,
                                     -int(min(row[0], row[1]) / 0.25), order[row[3]]))
        picked = None
        tried = 0
        seen_sources = set()
        for gap, inner, name, layers, anim, gait in scored:
            kind = str(gait["kind"]) if gait else ""
            if gap < DISTINCT_RATIO or inner < DISTINCT_RATIO:
                break
            if (name, layers.tempo, layers.amplitude) in seen_sources:
                continue
            if role == "retreat":
                together = kinds + [kind]
                if kind == "backward" and len(together) >= MIN_RETREATS and together.count("backward") / len(together) > MAX_BACKWARD_SHARE:
                    continue
            if free:
                anim = clear_free_hands(mesh, anim, free)
            faults, numbers = _gate(mesh, role, anim, armed, free, out, gait)
            tried += 1
            if log:
                log(f"{role}: {name} {asdict(layers)} distinct {gap:.2f}/{inner:.2f}: " + ("pass" if not faults else "; ".join(faults)))
            if not faults:
                picked = Choice(role, name, layers, kind, round(gap, 3), numbers)
                out[role] = anim
                break
            seen_sources.add((name, layers.tempo, layers.amplitude))
            if tried >= tries * 3:
                break
        if picked is None:
            failed.append(role)
        else:
            choices.append(picked)
    return out, choices, failed
