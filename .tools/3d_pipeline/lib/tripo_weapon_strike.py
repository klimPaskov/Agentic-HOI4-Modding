"""An armed unit's attack posed as a weapon blow by rule (`"attack_pose": "chop" | "thrust" | "slash"` in a job's `tripo` block). No Blender.

Why. The owner's verdicts on about 50 animated units (2026-11-29) failed most attacks for one reason: they do not read as a strike. Tripo's
text-to-motion turns "a fast chop" into a slow gesture, its free library has no weapon blow, and a clip made for an empty hand does not become a
weapon swing. The checks measured the result but nothing made the blow. The one attack the route poses by rule, the unarmed slam
(`lib/tripo_slam.py`: three key poses and one fast eased move), is the pattern that reads. This module does the same for a held weapon.

What a blow needs to read at 60 to 200 pixels: a wind-up the eye can catch, one fast move toward the front, a held impact, and a recovery. The
body leads: the torso turns and leans into the blow while the arm comes through. The weapon's head leads the swing, never the butt.

How, on the exported files, before the weights are fitted:

1. The torso, the neck, the head, both arms and the weapon bone hold the idle's first frame (the clip's own gesture goes). The hips and legs keep
   the clip's own motion, as the slam does.
2. A schedule of key poses per blow style (`STYLES`): the stance, the wind-up, the impact. The weapon arm's upper arm and forearm take
   directions in the frame of the unit's front, the world's up and the arm's own side. The hand turns by the smallest turn that points the weapon
   (from the hand joint to its tip) along the style's head direction, so the head leads the blow by construction. The other arm counter-swings.
   The torso leans and turns about the up axis so the weapon shoulder goes back in the wind-up and through at the impact.
3. Timing in seconds (`PHASES`): into the wind-up, a short hold, the strike in `STRIKE_SECONDS` eased in so it is fastest at the impact, a held
   impact, and a recovery to the stance. A long clip repeats the blow (`CYCLE_SECONDS`), so the attack loop never stands still for seconds.
   The first and last frames are the stance, so the loop does not pop.

The result is measured with the kit's own numbers (`lib/strike_path.attack_paths` on the weapon tip, `lib/weapon_body.worst_inside`), and the
fresh reviewer still judges the stills.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import body_pass, pdx_deform, pdx_motion, strike_path, tripo_guard, tripo_pose, weapon_body
from .pdx_binary import read

ARMS = tripo_guard.ARMS
TORSO = tripo_guard.TORSO
HEAD = ("neck", "Neck", "Head")
WEAPON_WORDS = ("weapon",)

# Directions in the weapon side's frame: (front, up, out toward the weapon arm's side). Upper arm, forearm, weapon head (hand joint to tip).
# Torso: lean back in degrees (negative leans forward), turn in degrees (positive takes the weapon shoulder back).
# Off arm: (upper arm, forearm) in the off side's own frame (front, up, out toward the off side).
STYLES: Dict[str, Dict[str, dict]] = {
    # An overhead chop (axe, mace, hammer, club, a sword brought down): the weapon cocked up and back over the shoulder, then brought down in
    # front of the body. The head points up and back in the wind-up and forward and down at the impact.
    "chop": {
        "wind": {"upper": (-0.15, 0.6, 0.78), "fore": (-0.55, 0.8, -0.2), "head": (-0.75, -0.2, -0.3), "lean": 12.0, "turn": 20.0,
                 "off": ((0.55, -0.1, 0.5), (0.85, 0.35, 0.15))},
        # The arm comes down in front and partly out to the weapon side, not along the line from the shoulder: a haft held part way up has its butt behind the
        # palm, and with the arm in line the butt went into the unit's own shoulder (a total conversion mod's goblin and hobgoblin, 11 to 16% of the weapon
        # inside, 2026-12-04).
        # The blow lands forward and well out to the weapon side, the head angled outward: brought straight down in front, the weapon lay
        # along the unit's own leg from the designer's 3/4 camera and did not read (a total conversion mod's goblin's axe covered the body's outline in 98%
        # of its points on screen, 36% with these keys, 2026-12-04). A torso turned far into the blow also read as a cut to a profile view.
        "impact": {"upper": (0.5, -0.4, 0.85), "fore": (0.55, -0.45, 0.7), "head": (0.45, -0.7, 0.9), "lean": -10.0, "turn": -6.0,
                   "off": ((-0.35, -0.85, 0.4), (-0.15, -0.95, 0.25))},
        # After the impact the weapon is lifted back to the cocked pose, then lowered to the stance: both are the clean paths of the
        # stroke and the wind-up run backward. A follow-through down past the body put a long haft into the unit's own legs, shoulder or
        # head (a total conversion mod's orc 19.8%, hobgoblin 17%, 2026-12-04).
        "follow": "wind",
    },
    # A thrust (spear, pike, lance, a sword's point): the hand drawn back beside the hip with the point forward, then driven straight ahead.
    "thrust": {
        "wind": {"upper": (-0.55, -0.6, 0.55), "fore": (0.45, -0.3, 0.2), "head": (0.97, 0.12, -0.1), "lean": 6.0, "turn": 30.0,
                 "off": ((0.6, -0.3, 0.45), (0.9, 0.2, 0.0))},
        "impact": {"upper": (0.8, 0.05, 0.12), "fore": (0.97, 0.05, -0.08), "head": (0.97, 0.0, -0.15), "lean": -16.0, "turn": -22.0,
                   "off": ((-0.4, -0.85, 0.35), (-0.2, -0.95, 0.2))},
    },
    # A side slash (sword, sabre, an axe swung flat): the weapon cocked out to the weapon side, then swept across the front to the other side.
    "slash": {
        "wind": {"upper": (-0.25, 0.35, 0.9), "fore": (-0.35, 0.45, 0.8), "head": (-0.45, 0.55, 0.65), "lean": 4.0, "turn": 35.0,
                 "off": ((0.6, -0.2, 0.5), (0.9, 0.3, 0.1))},
        "impact": {"upper": (0.8, -0.05, -0.35), "fore": (0.6, -0.15, -0.75), "head": (0.45, -0.25, -0.85), "lean": -12.0, "turn": -30.0,
                   "off": ((-0.4, -0.8, 0.45), (-0.2, -0.9, 0.35))},
    },
}

# (phase, seconds, from pose, to pose, easing). "stance" is the idle's first frame.
PHASES: Tuple[Tuple[str, float, str, str, str], ...] = (
    ("wind_up", 0.40, "stance", "wind", "smooth"),
    ("cocked", 0.14, "wind", "wind", "smooth"),
    ("strike", 0.14, "wind", "impact", "in"),
    ("impact", 0.17, "impact", "impact", "smooth"),
    ("follow", 0.80, "impact", "follow", "smooth"),  # slow, so the lift back reads as a reset, not a second blow
    ("recover", 0.30, "follow", "stance", "smooth"),
)
STRIKE_SECONDS = 0.14
CYCLE_SECONDS = 2.0  # a clip longer than this repeats the blow, one per cycle, each ending on the stance
OFF_ARM_WEIGHT = 0.8  # the other arm's counter-swing goes most of the way to its pose
MAX_WRIST_DEGREES = 80.0
HEAD_END_SHARE = 0.2  # the share of the weapon's length at each end whose width is compared
HEAD_WIDER = 1.3  # the head's end must be this much wider than the other end, else the farthest end from the hand leads
TORSO_SMOOTH_SECONDS = 0.08  # the torso's lean and turn are smoothed over this (a Gaussian's sigma), see _torso_curves
TURN_MARGIN = 2.0  # degrees under UNIT-ANIM-SPIN's limit the fastest joint may turn per frame


def _ease(t: float, kind: str) -> float:
    t = float(np.clip(t, 0.0, 1.0))
    return t ** 2.2 if kind == "in" else t * t * (3.0 - 2.0 * t)


def phase_spans(frames: int, fps: float, strike_seconds: float = STRIKE_SECONDS) -> List[Tuple[str, int, int]]:
    """Every phase's (name, first frame, last frame) over the clip, the blow repeated once per `CYCLE_SECONDS`; frames outside a phase are the
    stance. A clip too short for one whole blow has its phases scaled down to fit."""

    duration = frames / max(fps, 1e-6)
    phases = [(p[0], strike_seconds if p[0] == "strike" else p[1]) for p in PHASES]
    blow = sum(p[1] for p in phases)
    cycles = max(1, int(round(duration / CYCLE_SECONDS)))
    span = duration / cycles
    scale = min(1.0, (span * 0.95) / blow)
    out: List[Tuple[str, int, int]] = []
    for cycle in range(cycles):
        start = cycle * span + max(0.0, (span - blow * scale) * 0.1)
        for name, seconds in phases:
            end = start + seconds * scale
            out.append((name, int(round(start * fps)), max(int(round(end * fps)) - 1, int(round(start * fps)))))
            start = end
    return out


def schedule(frames: int, fps: float, strike_seconds: float = STRIKE_SECONDS) -> List[Tuple[str, str, float]]:
    """Per frame: (from pose, to pose, eased share between them). Stance frames are ("stance", "stance", 0)."""

    plan: List[Tuple[str, str, float]] = [("stance", "stance", 0.0)] * frames
    spans = phase_spans(frames, fps, strike_seconds)
    lookup = {p[0]: p for p in PHASES}
    for name, first, last in spans:
        _n, _s, a, b, easing = lookup[name]
        for frame in range(max(first, 0), min(last, frames - 1) + 1):
            t = (frame - first + 1) / max(last - first + 1, 1)
            plan[frame] = (a, b, _ease(t, easing))
    plan[0] = ("stance", "stance", 0.0)
    plan[-1] = ("stance", "stance", 0.0)
    return plan


def weapon_bone(mesh: pdx_deform.SkinnedMesh) -> Optional[Tuple[str, str]]:
    """(the weapon bone, the hand that holds it), or None for a unit without a weapon bone under a hand."""

    for index, name in enumerate(mesh.bones):
        if any(word in name.lower() for word in WEAPON_WORDS):
            parent = mesh.parents[index]
            while parent >= 0:
                if mesh.bones[parent] in ("LeftHand", "RightHand"):
                    return name, mesh.bones[parent]
                parent = mesh.parents[parent]
    return None


def weapon_head(mesh: pdx_deform.SkinnedMesh, weapon: str) -> Optional[int]:
    """The vertex at the far end of the weapon's head: along the weapon's long axis, the end whose cross-section is wider (a blade, an axe
    head, a mallet), not the end farthest from the hand. A poleaxe held near its head has its butt farthest from the hand (a total conversion mod's orc,
    2026-12-04), and a blow led by the farthest point swung the butt first. A weapon with no wider end (a plain staff) gives the farthest end."""

    index = mesh.bones.index(weapon)
    dominant = pdx_deform.dominant_bones(mesh)
    points_index = np.nonzero(dominant == index)[0]
    if len(points_index) < 8:
        return None
    points = mesh.positions[points_index]
    centre = points.mean(axis=0)
    _u, _s, vt = np.linalg.svd(points - centre, full_matrices=False)
    axis = vt[0]
    along = (points - centre) @ axis
    span = float(along.max() - along.min())
    if span <= 1e-9:
        return None
    radial = np.linalg.norm((points - centre) - np.outer(along, axis), axis=1)
    end_share = HEAD_END_SHARE * span
    high = along >= along.max() - end_share
    low = along <= along.min() + end_share
    spread_high = float(np.percentile(radial[high], 90)) if high.any() else 0.0
    spread_low = float(np.percentile(radial[low], 90)) if low.any() else 0.0
    if max(spread_high, spread_low) < HEAD_WIDER * min(spread_high, spread_low):
        hand = mesh.parents[index]
        joint = np.linalg.inv(mesh.inverse_bind)[hand][:3, 3]
        return int(points_index[np.linalg.norm(points - joint, axis=1).argmax()])
    return int(points_index[along.argmax()] if spread_high >= spread_low else points_index[along.argmin()])


def _frame_world(mesh: pdx_deform.SkinnedMesh, channels: dict, fps: float, frame: int) -> Tuple[np.ndarray, np.ndarray]:
    one = {name: {key: value[frame : frame + 1] for key, value in channel.items()} for name, channel in channels.items()}
    rotations, positions = tripo_pose._world_rotations(mesh, pdx_deform.Animation(fps, 1, one))
    return rotations[0], positions[0]


def _set(channels: dict, mesh: pdx_deform.SkinnedMesh, name: str, frame: int, world: np.ndarray, rotations: np.ndarray) -> None:
    index = mesh.bones.index(name)
    parent = mesh.parents[index]
    above = rotations[parent] if parent >= 0 else np.eye(3)
    q = tripo_pose._quaternion_from_matrix(above.T @ world)
    old = channels[name]["q"][frame]
    channels[name]["q"][frame] = q if float(q @ old) >= 0 else -q


def _angle(a: np.ndarray, b: np.ndarray) -> float:
    return math.degrees(math.acos(float(np.clip(tripo_guard._unit(a) @ tripo_guard._unit(b), -1.0, 1.0))))


def _mix(a, b, t: float) -> np.ndarray:
    return tripo_guard._unit((1.0 - t) * np.asarray(a, float) + t * np.asarray(b, float))


def strike_attack(mesh_path: Path, anim_path: Path, front: np.ndarray, style: str, idle_path: Optional[Path] = None,
                  out_path: Optional[Path] = None, turn_limit: Optional[float] = None) -> Dict[str, object]:
    """Pose the exported attack as a weapon blow of `style` (see the module text). Writes `out_path` (default: in place) and returns a record.

    The strike is as short as UNIT-ANIM-SPIN allows: no joint may turn further in one frame than `turn_limit` (default: vanilla's fastest,
    from the kit's calibration, less a margin), so a blow that would turn too fast is given one more frame at a time."""

    if style not in STYLES:
        raise ValueError(f"attack_pose {style!r} is not one of {', '.join(STYLES)}")
    if turn_limit is None:
        turn_limit = _turn_limit()
    seconds = STRIKE_SECONDS
    record: Dict[str, object] = {}
    for _attempt in range(8):
        record = _strike_once(mesh_path, anim_path, front, style, idle_path, out_path, seconds)
        if not record.get("changed"):
            return record
        mesh = pdx_deform.load_mesh(mesh_path)
        turn = pdx_motion.fastest_turn(mesh, pdx_deform.load_anim(Path(out_path) if out_path else Path(anim_path)))
        record["fastest_turn"] = {"degrees": round(turn.degrees, 1), "joint": turn.joint, "frame": turn.frame, "limit": round(turn_limit, 1)}
        if turn.degrees <= turn_limit:
            break
        if not out_path:
            raise RuntimeError("strike_attack in place needs a clip it can rewrite from: pass out_path when the blow may need a retry")
        seconds += 1.0 / max(float(pdx_deform.load_anim(anim_path).fps or 30.0), 1.0)
    record["strike_seconds"] = round(seconds, 3)
    return record


def _turn_limit() -> float:
    import json

    path = Path(__file__).resolve().parents[1] / "config" / "deformation_calibration.json"
    try:
        limit = float(json.loads(path.read_text(encoding="utf-8"))["groups"]["organic"]["turn_per_frame"]["value"])
    except (OSError, ValueError, KeyError, TypeError):
        limit = 37.0
    return limit - TURN_MARGIN


def _strike_once(mesh_path: Path, anim_path: Path, front: np.ndarray, style: str, idle_path: Optional[Path], out_path: Optional[Path],
                 strike_seconds: float) -> Dict[str, object]:

    if style not in STYLES:
        raise ValueError(f"unknown blow style {style!r}: one of {', '.join(sorted(STYLES))}")
    mesh = pdx_deform.load_mesh(mesh_path)
    anim = pdx_deform.load_anim(anim_path)
    held_weapon = weapon_bone(mesh)
    if held_weapon is None:
        return {"changed": False, "note": "the rig has no weapon bone under a hand (an armed unit's grip stage makes one)"}
    weapon, hand_name = held_weapon
    if any(name not in mesh.bones for name in ("Spine02",) + ARMS["Left"] + ARMS["Right"]):
        return {"changed": False, "note": "the rig lacks the kit's chest or arm bones"}
    side = "Left" if hand_name.startswith("Left") else "Right"
    off_side = "Right" if side == "Left" else "Left"
    tip_vertex = weapon_head(mesh, weapon)
    if tip_vertex is None:
        return {"changed": False, "note": f"no weapon found on {weapon}"}
    fps = float(anim.fps or 30.0)
    up = np.array([0.0, 1.0, 0.0])
    front = tripo_guard._unit(np.asarray(front, float) - (np.asarray(front, float) @ up) * up)
    chest = mesh.bones.index("Spine02")
    rest = np.linalg.inv(mesh.inverse_bind)
    rest_joints = rest[:, :3, 3]
    outward = {}
    lateral = tripo_guard._unit(np.cross(up, front))
    for name, (upper, _fore, _hand) in ARMS.items():
        away = rest_joints[mesh.bones.index(upper)] - rest_joints[chest]
        away = away - (away @ up) * up - (away @ front) * front
        outward[name] = tripo_guard._unit(away) if np.linalg.norm(away) > 1e-9 else (lateral if name == "Left" else -lateral)
    chest_bind = rest[chest][:3, :3]
    chest_rest = chest_bind / np.cbrt(abs(np.linalg.det(chest_bind)))
    torso = [name for name in TORSO if name in mesh.bones]
    leaning = "Spine01" if "Spine01" in mesh.bones else torso[0]
    upright = torso + [name for name in HEAD if name in mesh.bones]
    held = upright + [bone for arm in ARMS.values() for bone in arm] + [weapon]
    channels = {name: {key: value.copy() for key, value in channel.items()} for name, channel in anim.channels.items()}
    stance = pdx_deform.load_anim(idle_path) if idle_path and Path(idle_path).is_file() else None
    for name in held:
        if name not in channels:
            continue
        source = stance.channels[name]["q"][0] if stance is not None and name in stance.channels else channels[name]["q"][0]
        channels[name]["q"][:] = source
    if stance is not None:  # the torso, neck and head hold the idle's own turn in the world (the clip's hips may be tilted)
        idle_world, _ = tripo_pose._world_rotations(mesh, pdx_deform.Animation(stance.fps, 1, {n: {k: v[:1] for k, v in c.items()}
                                                                                                    for n, c in stance.channels.items()}))
        for frame in range(anim.frames):
            for name in upright:
                rotations, _p = _frame_world(mesh, channels, fps, frame)
                _set(channels, mesh, name, frame, idle_world[0, mesh.bones.index(name)], rotations)
    # The stance's own directions, in the chest's frame, and the weapon's tip in the hand's frame.
    rotations0, positions0 = _frame_world(mesh, channels, fps, 0)
    turn0 = rotations0[chest] @ chest_rest.T
    hand_index = mesh.bones.index(hand_name)
    hand_world0 = np.eye(4)
    hand_world0[:3, :3], hand_world0[:3, 3] = rotations0[hand_index], positions0[hand_index]
    one = {n: {k: v[:1] for k, v in c.items()} for n, c in channels.items()}
    tip0 = pdx_deform.skin(mesh, pdx_deform.skinning_matrices(mesh, pdx_deform.Animation(fps, 1, one))[0])[tip_vertex]
    tip_local = rotations0[hand_index].T @ (tip0 - positions0[hand_index])

    def axes_of(name: str) -> np.ndarray:
        return np.stack([front, up, outward[name]], axis=1)

    base: Dict[str, np.ndarray] = {}
    for name, (upper, fore, hand) in ARMS.items():
        for bone, child in ((upper, fore), (fore, hand)):
            i, c = mesh.bones.index(bone), mesh.bones.index(child)
            base[bone] = axes_of(name).T @ turn0.T @ tripo_guard._unit(positions0[c] - positions0[i])
    base["head"] = axes_of(side).T @ turn0.T @ tripo_guard._unit(rotations0[hand_index] @ tip_local)
    keys = STYLES[style]
    turn_sign = -1.0 if float(np.cross(up, outward[side]) @ front) > 0 else 1.0
    if float(np.cross(up, outward[side]) @ front) == 0.0:
        turn_sign = 1.0

    def pose(name: str) -> dict:
        if name == "stance":
            return {"upper": base[ARMS[side][0]], "fore": base[ARMS[side][1]], "head": base["head"], "lean": 0.0, "turn": 0.0,
                    "off": (base[ARMS[off_side][0]], base[ARMS[off_side][1]])}
        found = keys.get(name, keys["impact"])  # a style without a follow-through holds the impact into the recovery
        return keys[found] if isinstance(found, str) else found

    upper, fore, hand = ARMS[side]
    off_upper, off_fore, off_hand = ARMS[off_side]
    chain = [upper, fore, hand, off_upper, off_fore]  # parents before children
    PARENT_IN_CHAIN = {fore: upper, hand: fore, off_fore: off_upper}

    def torso_pose(frame: int, lean: float, twist: float) -> Tuple[np.ndarray, np.ndarray]:
        """Lean and turn the torso in one frame; returns the frame's world rotations and the chest's own turn."""

        rotations, _positions = _frame_world(mesh, channels, fps, frame)
        body_turn = rotations[chest] @ chest_rest.T
        # the lean is about the body's own side axis (up x front): a positive lean turns the chest back
        lean_turn = tripo_pose._axis_angle(tripo_guard._unit(np.cross(up, body_turn @ front)), -lean)
        yaw = tripo_pose._axis_angle(up, turn_sign * twist)
        _set(channels, mesh, leaning, frame, yaw @ lean_turn @ rotations[mesh.bones.index(leaning)], rotations)
        rotations, _positions = _frame_world(mesh, channels, fps, frame)
        return rotations, rotations[chest] @ chest_rest.T

    def relative(frame: int) -> Dict[str, np.ndarray]:
        rotations, _positions = _frame_world(mesh, channels, fps, frame)
        body_turn = rotations[chest] @ chest_rest.T
        return {bone: body_turn.T @ rotations[mesh.bones.index(bone)] for bone in chain}

    def apply(frame: int, rotations: np.ndarray, body_turn: np.ndarray, rel: Dict[str, np.ndarray]) -> None:
        for bone in chain:
            world = body_turn @ rel[bone]
            _set(channels, mesh, bone, frame, world, rotations)
            rotations[mesh.bones.index(bone)] = world

    def solve_key(frame: int, key: str, start: Dict[str, np.ndarray]) -> Tuple[Dict[str, np.ndarray], float]:
        """The key pose's arm rotations against the chest: each bone takes the smallest turn from `start` (the pose before it in the blow)
        onto its direction, the hand the smallest capped turn that points the weapon along the head direction."""

        target = keys[key]
        rotations, body_turn = torso_pose(frame, target["lean"], target["turn"])
        apply(frame, rotations, body_turn, start)
        for bone, child, aim, arm in ((upper, fore, target["upper"], side), (fore, hand, target["fore"], side),
                                      (off_upper, off_fore, _mix(base[off_upper], target["off"][0], OFF_ARM_WEIGHT), off_side),
                                      (off_fore, off_hand, _mix(base[off_fore], target["off"][1], OFF_ARM_WEIGHT), off_side)):
            rotations, positions = _frame_world(mesh, channels, fps, frame)
            i, c = mesh.bones.index(bone), mesh.bones.index(child)
            turn = tripo_guard._arc(positions[c] - positions[i], body_turn @ axes_of(arm) @ np.asarray(aim, float), 1.0)
            _set(channels, mesh, bone, frame, turn @ rotations[i], rotations)
            if bone == fore:  # the hand rides on the forearm with its key hold
                rotations, positions = _frame_world(mesh, channels, fps, frame)
                hand_world = rotations[mesh.bones.index(hand)]
                head_now = hand_world @ tip_local
                aim_head = base["head"] if isinstance(target["head"], str) else np.asarray(target["head"], float)  # "stance": the stance's own angle
                head_target = body_turn @ axes_of(side) @ tripo_guard._unit(aim_head)
                wrist = _angle(head_now, head_target)
                hand_turn = tripo_guard._arc(head_now, head_target, min(1.0, MAX_WRIST_DEGREES / max(wrist, 1e-9)))
                _set(channels, mesh, hand, frame, hand_turn @ hand_world, rotations)
        return relative(frame), wrist

    plan = schedule(anim.frames, fps, strike_seconds)
    # A key is solved on a scratch frame of the clip. The torso lean is applied to the frame's own rotation, so the frame is put back before
    # the pass below poses it, or its torso leans twice and snaps (about 30 degrees a frame on a total conversion mod's goblin, 2026-12-04).
    before_keys = {name: channel["q"].copy() for name, channel in channels.items()}
    scratch: List[int] = []
    stance_rel = relative(0)
    key_rel: Dict[str, Dict[str, np.ndarray]] = {"stance": stance_rel}
    wrist_worst = 0.0
    previous = stance_rel
    for key in ("wind", "impact", "follow"):  # in the blow's order, each from the pose before it, so no turn goes the long way
        if key not in keys:
            key_rel[key] = previous
            continue
        if isinstance(keys[key], str):  # a key named after an earlier one reuses its solved pose exactly ("follow": "wind")
            key_rel[key] = key_rel[keys[key]]
            previous = key_rel[key]
            continue
        found = next((f for f, (a_name, b_name, _t) in enumerate(plan) if b_name == key), None)
        if found is None:
            continue
        key_rel[key], wrist = solve_key(found, key, previous)
        scratch.append(found)
        wrist_worst = max(wrist_worst, min(wrist, MAX_WRIST_DEGREES))
        previous = key_rel[key]
    for frame in scratch:
        for name, channel in channels.items():
            channel["q"][frame] = before_keys[name][frame]
    lean_curve, turn_curve = _torso_curves(plan, pose, fps)
    for frame, (a_name, b_name, t) in enumerate(plan):
        if a_name == "stance" and b_name == "stance":
            if abs(lean_curve[frame]) > 0.05 or abs(turn_curve[frame]) > 0.05:  # the smoothed torso runs a little past its phases
                torso_pose(frame, float(lean_curve[frame]), float(turn_curve[frame]))
            continue
        rotations, body_turn = torso_pose(frame, float(lean_curve[frame]), float(turn_curve[frame]))
        ra, rb = key_rel.get(a_name, stance_rel), key_rel.get(b_name, stance_rel)
        # The upper arms turn against the chest, every bone below against its parent: two bones slerped against the chest separately can
        # take opposite ways round, and the joint between them spins.
        mixed: Dict[str, np.ndarray] = {}
        for bone in chain:
            parent = PARENT_IN_CHAIN.get(bone)
            if parent is None:
                mixed[bone] = _slerp_matrix(ra[bone], rb[bone], t)
            else:
                local = _slerp_matrix(ra[parent].T @ ra[bone], rb[parent].T @ rb[bone], t)
                mixed[bone] = mixed[parent] @ local
        apply(frame, rotations, body_turn, mixed)
    data = bytearray(Path(anim_path).read_bytes())
    info = read(anim_path).child("info")
    keyed = [joint.name for joint in info.children if "q" in str((joint.properties.get("sa") or [""])[0])]
    joints = [name for name in held if name in keyed]
    missing = [name for name in (leaning, weapon) + ARMS[side] + ARMS[off_side] if name not in keyed]
    if missing:
        return {"changed": False, "note": f"the clip does not key the rotation of {', '.join(missing)}"}
    result = pdx_deform.Animation(anim.fps, anim.frames, channels)
    tripo_pose._write_rotations(data, keyed, joints, result, np.ones(anim.frames))
    target = Path(out_path) if out_path else Path(anim_path)
    target.write_bytes(bytes(data))
    return {"changed": True, "style": style, "hand": hand_name, "frames": int(anim.frames),
            "phases": [list(p) for p in phase_spans(anim.frames, fps, strike_seconds)], "wrist_turn_max": round(wrist_worst, 1), "joints": joints}


def _torso_curves(plan, pose, fps: float) -> Tuple[np.ndarray, np.ndarray]:
    """The torso's lean and turn in every frame: the key poses' values along the plan, smoothed over TORSO_SMOOTH_SECONDS. The arm's stroke
    is a few frames long, and a torso keyed with it threw the whole upper body round about 46 degrees in four frames, which read as a cut to a
    profile view (a total conversion mod's goblin, 2026-12-04). Smoothed, the body starts into the blow a little before the arm, as a real one does."""

    lean = np.zeros(len(plan))
    turn = np.zeros(len(plan))
    for frame, (a_name, b_name, t) in enumerate(plan):
        if a_name == "stance" and b_name == "stance":
            continue
        a, b = pose(a_name), pose(b_name)
        lean[frame] = (1.0 - t) * a["lean"] + t * b["lean"]
        turn[frame] = (1.0 - t) * a["turn"] + t * b["turn"]
    sigma = max(TORSO_SMOOTH_SECONDS * fps, 1e-6)
    reach = int(math.ceil(3 * sigma))
    weights = np.exp(-0.5 * (np.arange(-reach, reach + 1) / sigma) ** 2)
    weights /= weights.sum()

    def smooth(values: np.ndarray) -> np.ndarray:
        padded = np.concatenate([np.full(reach, values[0]), values, np.full(reach, values[-1])])
        return np.convolve(padded, weights, mode="valid")

    return smooth(lean), smooth(turn)


def _slerp_matrix(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    qa, qb = tripo_pose._quaternion_from_matrix(a), tripo_pose._quaternion_from_matrix(b)
    if float(qa @ qb) < 0:
        qb = -qb
    q = tripo_pose.slerp(qa, qb, float(t))
    return pdx_deform._quaternion_matrices(np.asarray(q, float)[None])[0]


def measure(mesh_path: Path, anim_path: Path) -> Dict[str, object]:
    """The kit's own numbers for an attack: the weapon tip's stroke (`strike_path`) and the weapon in the body (`weapon_body`)."""

    mesh = pdx_deform.load_mesh(mesh_path)
    anim = pdx_deform.load_anim(anim_path)
    paths = strike_path.attack_paths(mesh, anim)
    tip = {name: row for name, row in paths.items() if name.endswith(":tip")}
    held = weapon_bone(mesh)
    head = weapon_head(mesh, held[0]) if held else None
    if head is not None:
        tracks, reference, front, height = strike_path.end_tracks(mesh, anim)
        matrices = pdx_deform.skinning_matrices(mesh, anim)
        track = np.stack([pdx_deform.skin(mesh, matrices[f])[head] for f in range(anim.frames)])
        tip[f"{held[1]}:head"] = strike_path.path_numbers(track, reference, front, height, float(anim.fps or 30.0))
    turn = pdx_motion.fastest_turn(mesh, anim)
    change, bone = body_pass.limb_warp(mesh, anim)
    return {"tip": tip, "weapon_in_body": weapon_body.worst_inside(mesh, anim), "pass": body_pass.pass_through(mesh, anim),
            "limb_warp": {"change": change, "bone": bone}, "fastest_turn": {"degrees": round(turn.degrees, 1), "joint": turn.joint}}
