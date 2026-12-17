"""Move the base game's infantry clips onto a Tripo-rigged humanoid (Mixamo joint names), reading them from the user's own game folder.

The kit never ships the game's clips. The user's game folder is read at run time and only the retargeted clips go into the user's mod.
Maths only (numpy) on the `.mesh` and `.anim` bytes and on the GLB's own arrays: no Blender.

1. `load_vanilla` reads the 33-joint infantry skeleton (bind pose, parents) with `pdx_deform`, and `read_clip` a clip from it.
2. `SourceRig` turns that skeleton into a Mixamo-named source rig in glTF space, in the form `clip_transfer` expects. The game's space has x
   flipped against a glTF's (its Left joints lie at +x and the toes point to -z), so every position is turned by `FLIP` (z negated) and every
   rotation conjugated with it. The joints map as follows.
   - `Hip` is `Hips`; the legs, shoulders, arms, forearms, hands and toes keep their names.
   - `back_mid` is spread over `Spine`, `Spine1` and `Spine2`: each gets a third of the local rotation about the same axis, so the three
     together turn exactly as `back_mid` does.
   - `head` goes over `Neck` (0.3 of the rotation) and `Head` (the rest).
   - `ForeArmRoll`'s twist goes into `ForeArm`: the forearm takes the roll's turn and the hand's offset is carried into the forearm's frame.
   - `Root` stays as a parent of the hips and is not a joint of the map.
3. `retarget_clip` moves each clip with `clip_transfer.transfer_clip` (each joint's world turn from rest, the limbs solved as two-bone chains,
   the hips scaled by the ratio of hip heights), keeps the clip's frame count and its frame rate, and levels the feet on the ground.
4. `add_attach_bones` adds the game's attach points (`Left_Hand_node` to `_4`, `Right_Hand_node` to `_4`, `mid_back_node`, `Root_node_1` and
   `_2`) as unskinned child bones of the target at the game's offsets, turned by the arm's own direction and scaled by the ratio of the two
   figures' heights.
5. `foot_slide` and `hand_hold` judge a moved clip.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from . import clip_transfer as CT
from . import pdx_deform
from .clip_transfer import Rig, TransferError, arc, body_frame, matrix_to_quat, mirrored, rotation_part, side_swapped
from .tripo_arm_seat import get, short

FLIP = np.diag([1.0, 1.0, -1.0])
FLIP4 = np.diag([1.0, 1.0, -1.0, 1.0])

SIDES = ("Left", "Right")
# vanilla joint -> Mixamo joint, one to one
ONE_TO_ONE: Dict[str, str] = {"Hip": "Hips"}
for _side in SIDES:
    for _name in ("Shoulder", "Arm", "ForeArm", "Hand", "UpLeg", "Leg", "Foot", "ToeBase"):
        ONE_TO_ONE[f"{_side}{_name}"] = f"{_side}{_name}"
# vanilla joint -> the Mixamo joints that share its rotation, with each one's share of the turn (they add up to one)
SPLITS: Dict[str, Tuple[Tuple[str, float], ...]] = {
    "back_mid": (("Spine", 1 / 3), ("Spine1", 1 / 3), ("Spine2", 1 / 3)),
    "head": (("Neck", 0.3), ("Head", 0.7)),
}
ROLLS: Dict[str, str] = {f"{side}ForeArmRoll": f"{side}ForeArm" for side in SIDES}
# Mixamo joint -> its parent in the source rig
MIXAMO_PARENT: Dict[str, str] = {"Hips": "Root", "Spine": "Hips", "Spine1": "Spine", "Spine2": "Spine1", "Neck": "Spine2", "Head": "Neck"}
for _side in SIDES:
    MIXAMO_PARENT.update({
        f"{_side}Shoulder": "Spine2", f"{_side}Arm": f"{_side}Shoulder", f"{_side}ForeArm": f"{_side}Arm", f"{_side}Hand": f"{_side}ForeArm",
        f"{_side}UpLeg": "Hips", f"{_side}Leg": f"{_side}UpLeg", f"{_side}Foot": f"{_side}Leg", f"{_side}ToeBase": f"{_side}Foot",
    })
REQUIRED = tuple(sorted(set(ONE_TO_ONE) | set(SPLITS) | set(ROLLS) | {"Root"}))
# attach point -> (vanilla parent, Mixamo parent); a Mixamo parent of None puts the bone beside the hips' parent, on the ground
ATTACH: Dict[str, Tuple[str, Optional[str]]] = {}
for _side in SIDES:
    for _n in ("", "_2", "_3", "_4"):
        ATTACH[f"{_side}_Hand_node{_n}"] = (f"{_side}Hand", f"{_side}Hand")
ATTACH["mid_back_node"] = ("back_mid", "Spine2")
ATTACH["Root_node_1"] = ("Root", None)
ATTACH["Root_node_2"] = ("Root", None)

FOOT_JOINTS = ("Foot", "ToeBase", "Toe_End")
PLANT_SHARE = 0.01  # a toe within this share of the figure's height of its rest height is planted
SLIDE_LIMIT = 0.02  # a planted foot moves less than this share of the height between two consecutive frames
HOLD_LIMIT = 0.02  # the weapon's node stays within this share of the height of its rest offset from the hand


class RetargetError(TransferError):
    pass


# ---- the game's skeleton and clips ------------------------------------------------------------------


@dataclass
class VanillaSkeleton:
    """The game's skeleton: joint names, parent indices (-1 for a root) and each joint's bind world transform in the game's own space."""

    names: List[str]
    parents: List[int]
    world: np.ndarray  # (N, 4, 4)

    def index(self, name: str) -> int:
        return self.names.index(name)

    def has(self, name: str) -> bool:
        return name in self.names

    def position(self, name: str) -> np.ndarray:
        """A joint's bind position in glTF space."""

        return (FLIP4 @ self.world[self.index(name)] @ FLIP4)[:3, 3].copy()


def vanilla_files(game: Path, mesh: str, clip: Optional[str] = None) -> Path:
    base = Path(game) / "gfx" / "models" / "units"
    return base / (f"{mesh}.mesh" if clip is None else f"{mesh}_{clip}.anim")


def load_vanilla(game: Path, mesh: str = "GER_infantry") -> VanillaSkeleton:
    path = vanilla_files(game, mesh)
    if not path.is_file():
        raise RetargetError(f"the game folder has no {path.name} under gfx/models/units ({game})")
    loaded = pdx_deform.load_mesh(path)
    return VanillaSkeleton(list(loaded.bones), list(loaded.parents), np.linalg.inv(loaded.inverse_bind))


def read_clip(game: Path, mesh: str, clip: str) -> pdx_deform.Animation:
    path = vanilla_files(game, mesh, clip)
    if not path.is_file():
        raise RetargetError(f"the game folder has no {path.name} under gfx/models/units ({game})")
    return pdx_deform.load_anim(path)


def check_covers(skeleton: VanillaSkeleton) -> None:
    missing = [name for name in REQUIRED if not skeleton.has(name)]
    if missing:
        raise RetargetError(f"the skeleton lacks joints of the map: {', '.join(missing)}")


# ---- quaternion helpers (x, y, z, w) ------------------------------------------------------------------


def q_mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ax, ay, az, aw = a[..., 0], a[..., 1], a[..., 2], a[..., 3]
    bx, by, bz, bw = b[..., 0], b[..., 1], b[..., 2], b[..., 3]
    return np.stack([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz], axis=-1)


def q_conj(q: np.ndarray) -> np.ndarray:
    return q * np.array([-1.0, -1.0, -1.0, 1.0])


def q_fraction(q: np.ndarray, share: float) -> np.ndarray:
    """`share` of a rotation about its own axis, along the short way round (the three thirds of a spine compose to the whole)."""

    q = np.asarray(q, float)
    q = q / np.maximum(np.linalg.norm(q, axis=-1, keepdims=True), 1e-12)
    q = np.where(q[..., 3:4] < 0, -q, q)
    vector = q[..., :3]
    sine = np.linalg.norm(vector, axis=-1, keepdims=True)
    angle = 2.0 * np.arctan2(sine, q[..., 3:4])
    axis = np.divide(vector, sine, out=np.zeros_like(vector), where=sine > 1e-12)
    half = share * angle / 2.0
    return np.concatenate([axis * np.sin(half), np.cos(half)], axis=-1)


def quat_to_matrices(q: np.ndarray) -> np.ndarray:
    return pdx_deform._quaternion_matrices(np.asarray(q, float).reshape(-1, 4))


def flip_quats(q: np.ndarray) -> np.ndarray:
    """The game's rotations in glTF space: the rotation conjugated with the z flip is the same turn about (-x, -y, z)."""

    return np.asarray(q, float) * np.array([-1.0, -1.0, 1.0, 1.0])


# ---- the source rig -------------------------------------------------------------------------------


class NodeRig(Rig):
    """A rig made from plain glTF-style node dicts (name, translation, rotation, children), with no file behind it."""

    def __init__(self, nodes: List[dict], joints: Optional[Dict[str, int]] = None):
        self.doc = {"nodes": nodes}
        self.blob = bytearray()
        self.nodes = nodes
        self.parent = {child: i for i, node in enumerate(self.nodes) for child in node.get("children", [])}
        self.joints = dict(joints) if joints is not None else {short(node.get("name", "")): i for i, node in enumerate(nodes)}
        self.order = self._order()
        self.rest_world = self.world_at({})


def refresh(rig: Rig) -> None:
    """Recompute a rig's parents, joints and rest transforms after nodes were added to its document."""

    rig.nodes = rig.doc["nodes"]
    rig.parent = {child: i for i, node in enumerate(rig.nodes) for child in node.get("children", [])}
    if rig.doc.get("skins"):
        rig.joints = {short(rig.nodes[j].get("name", "")): j for j in rig.doc["skins"][0]["joints"]}
        rig._alias_canonical()
    rig.order = rig._order()
    rig.rest_world = rig.world_at({})


def _locals_in_gltf(skeleton: VanillaSkeleton) -> Dict[str, Tuple[np.ndarray, np.ndarray]]:
    """Each joint's bind local (rotation quaternion, translation) in glTF space."""

    world = np.array([FLIP4 @ w @ FLIP4 for w in skeleton.world])
    out = {}
    for i, name in enumerate(skeleton.names):
        local = world[i] if skeleton.parents[i] < 0 else np.linalg.inv(world[skeleton.parents[i]]) @ world[i]
        out[name] = (matrix_to_quat(rotation_part(local)), local[:3, 3].copy())
    return out


def map_locals(local: Dict[str, Tuple[np.ndarray, np.ndarray]]) -> Dict[str, Tuple[np.ndarray, np.ndarray]]:
    """The game's local (rotations (F, 4), translations (F, 3)), in glTF space, as the Mixamo joints' own, by the map of the module text."""

    out: Dict[str, Tuple[np.ndarray, np.ndarray]] = {"Root": local["Root"]}
    for vanilla, mixamo in ONE_TO_ONE.items():
        out[mixamo] = local[vanilla]
    for vanilla, parts in SPLITS.items():
        q, t = local[vanilla]
        for name, share in parts:
            out[name] = (q_fraction(q, share), t * share)
    for roll, forearm in ROLLS.items():
        side = roll[: -len("ForeArmRoll")]
        q_fa, t_fa = out[forearm]
        q_roll, t_roll = local[roll]
        out[forearm] = (q_mul(q_fa, q_roll), t_fa)
        hand_q, hand_t = out[f"{side}Hand"]
        carried = np.einsum("fji,fj->fi", quat_to_matrices(q_roll), t_roll)  # R_roll^T t_roll
        out[f"{side}Hand"] = (hand_q, hand_t + carried)
    return out


class SourceRig:
    """The game's skeleton as a Mixamo-named rig in glTF space, and a way to read a clip as that rig's channels."""

    def __init__(self, skeleton: VanillaSkeleton):
        check_covers(skeleton)
        self.skeleton = skeleton
        bind = _locals_in_gltf(skeleton)
        mapped = map_locals({k: (q[None], t[None]) for k, (q, t) in bind.items()})
        names = ["Root"] + [n for n in MIXAMO_PARENT]
        nodes = [{"name": n, "translation": [float(v) for v in mapped[n][1][0]], "rotation": [float(v) for v in mapped[n][0][0]]} for n in names]
        index = {n: i for i, n in enumerate(names)}
        for child, parent in MIXAMO_PARENT.items():
            nodes[index[parent]].setdefault("children", []).append(index[child])
        self.index = index
        self.rig = NodeRig(nodes, {n: i for n, i in index.items() if n != "Root"})

    def channels(self, anim: pdx_deform.Animation) -> Dict[int, Dict[str, Tuple[np.ndarray, np.ndarray]]]:
        frames = max(anim.frames, 1)
        times = np.arange(frames) / max(anim.fps, 1e-6)
        local: Dict[str, Tuple[np.ndarray, np.ndarray]] = {}
        for name in self.skeleton.names:
            channel = anim.channels.get(name)
            if channel is None:
                continue
            q = flip_quats(channel["q"])
            t = channel["t"] @ FLIP
            local[name] = (q / np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-12), t)
        bind = _locals_in_gltf(self.skeleton)
        for name in self.skeleton.names:
            if name not in local:
                local[name] = (np.tile(bind[name][0], (frames, 1)), np.tile(bind[name][1], (frames, 1)))
        mapped = map_locals(local)
        return {self.index[n]: {"rotation": (times, mapped[n][0]), "translation": (times, mapped[n][1])} for n in self.index}


# ---- measuring a rig ----------------------------------------------------------------------------


def rig_height(rig: Rig) -> float:
    """The rest height from the lowest foot joint to the head joint."""

    feet = [rig.rest_world[rig.joints[n]][1, 3] for n in foot_names(rig)]
    head = rig.rest_world[rig.joints["Head"]][1, 3]
    return float(head - min(feet))


def foot_names(rig: Rig) -> List[str]:
    return [f"{side}{n}" for side in SIDES for n in FOOT_JOINTS if f"{side}{n}" in rig.joints]


def joint_positions(rig: Rig, times: np.ndarray, tracks: Dict[int, Dict[str, np.ndarray]], names: Optional[Iterable[str]] = None) -> Dict[str, np.ndarray]:
    """name -> (F, 3) world positions of the rig's joints, played with `tracks` (node -> path -> per-frame values)."""

    names = list(rig.joints) if names is None else list(names)
    out = {n: np.zeros((len(times), 3)) for n in names}
    for f in range(len(times)):
        overrides = {node: {path: values[f] for path, values in paths.items()} for node, paths in tracks.items()}
        world = rig.world_at(overrides)
        for n in names:
            out[n][f] = world[rig.joints[n]][:3, 3]
    return out


# ---- the attach points -------------------------------------------------------------------------------


class _Placement:
    """What every attach point needs of the two figures: the body frames, the height ratio and whether the sides are named the other way."""

    def __init__(self, target: Rig, source: SourceRig):
        self.target, self.source, self.skeleton = target, source, source.skeleton
        self.frame = body_frame(target) @ body_frame(source.rig).T
        self.ratio = rig_height(target) / max(rig_height(source.rig), 1e-12)
        self.swap = mirrored(target) != mirrored(source.rig)

    def on_the_ground(self, offset: np.ndarray, node_rotation: np.ndarray) -> Tuple[Optional[int], np.ndarray, np.ndarray]:
        """A point of the game's `Root`: below the hips, on the ground, beside the hips' parent."""

        target = self.target
        hips = target.rest_world[target.joints["Hips"]][:3, 3]
        toe = min(target.rest_world[target.joints[n]][1, 3] for n in foot_names(target))
        game_toe = min(self.source.rig.rest_world[self.source.rig.joints[n]][1, 3] for n in foot_names(self.source.rig))
        base = np.array([hips[0], toe - self.ratio * game_toe, hips[2]])
        return target.parent.get(target.joints["Hips"]), base + self.ratio * self.frame @ offset, self.frame @ node_rotation

    def on_a_joint(self, vanilla_parent: str, mixamo_parent: str, offset: np.ndarray, node_rotation: np.ndarray):
        """A point on a body joint, turned by the arc that takes the game's arm axis to the target's when it hangs off a hand."""

        target, skeleton = self.target, self.skeleton
        mapped = side_swapped(mixamo_parent) if self.swap else mixamo_parent
        holder = target.joints.get(mapped)
        if holder is None:
            return None
        side = vanilla_parent[: -len("Hand")] if vanilla_parent.endswith("Hand") else ""
        align = self.frame
        if side:
            own = side_swapped(side) if self.swap else side
            forearm = target.rest_world[target.joints[f"{own}ForeArm"]][:3, 3]
            hand = target.rest_world[target.joints[mapped]][:3, 3]
            align = arc(self.frame @ (skeleton.position(f"{side}Hand") - skeleton.position(f"{side}ForeArm")), hand - forearm) @ self.frame
        return holder, target.rest_world[holder][:3, 3] + self.ratio * align @ offset, align @ node_rotation


def _register(target: Rig, name: str, holder: Optional[int], world: np.ndarray, prefix: str) -> None:
    holder_world = target.rest_world[holder] if holder is not None else np.eye(4)
    local = np.linalg.inv(holder_world) @ world
    target.nodes.append({"name": prefix + name, "translation": [float(v) for v in local[:3, 3]],
                         "rotation": [float(v) for v in matrix_to_quat(rotation_part(local))]})
    index = len(target.nodes) - 1
    if holder is not None:
        target.nodes[holder].setdefault("children", []).append(index)
    if target.doc.get("skins"):
        target.doc["skins"][0]["joints"].append(index)
    target.joints[name] = index


def add_attach_bones(target: Rig, source: SourceRig, only: Optional[Sequence[str]] = None) -> List[str]:
    """Add the game's attach points to `target` as unskinned child bones (in the skin's joint list, so an exporter keeps them). Returns their names.

    Each offset is the game's own, turned by the arc that takes the source's arm axis (forearm to hand) to the target's and by the body frames,
    then scaled by the ratio of the two figures' heights. A target that names its sides the other way round gets the bone on the same side of
    the body."""

    placement = _Placement(target, source)
    skeleton = source.skeleton
    hips_node = target.nodes[target.joints["Hips"]].get("name", "Hips")
    prefix = hips_node.rsplit(":", 1)[0] + ":" if ":" in hips_node else ""
    added: List[str] = []
    worlds: List[np.ndarray] = []
    for name, (vanilla_parent, mixamo_parent) in ATTACH.items():
        if (only is not None and name not in only) or not skeleton.has(name) or name in target.joints:
            continue
        node_world = FLIP4 @ skeleton.world[skeleton.index(name)] @ FLIP4
        parent_world = FLIP4 @ skeleton.world[skeleton.index(vanilla_parent)] @ FLIP4
        offset, node_rotation = node_world[:3, 3] - parent_world[:3, 3], rotation_part(node_world)
        placed = placement.on_the_ground(offset, node_rotation) if mixamo_parent is None else placement.on_a_joint(vanilla_parent, mixamo_parent, offset, node_rotation)
        if placed is None:
            continue
        holder, position, rotation = placed
        world = np.eye(4)
        world[:3, :3], world[:3, 3] = rotation, position
        _register(target, name, holder, world, prefix)
        worlds.append(world)
        added.append(name)
    skin = (target.doc.get("skins") or [{}])[0]
    if added and "inverseBindMatrices" in skin:
        old = get(target.doc, target.blob, skin["inverseBindMatrices"])
        extra = np.array([np.linalg.inv(w).T.reshape(16) for w in worlds])
        skin["inverseBindMatrices"] = CT._append(target.doc, target.blob, np.concatenate([old[: len(skin["joints"]) - len(added)], extra]), "MAT4")
    refresh(target)
    return added


# ---- retargeting a clip --------------------------------------------------------------------------------


@dataclass
class Check:
    name: str
    passed: bool
    value: float  # the worst share of the figure's height
    limit: float
    detail: Dict[str, object] = field(default_factory=dict)

    def line(self) -> str:
        return f"{self.name}: {'pass' if self.passed else 'FAIL'} worst {100 * self.value:.2f}% of the height (limit {100 * self.limit:.0f}%) {self.detail}"


@dataclass
class MovedClip:
    state: str
    times: np.ndarray
    tracks: Dict[int, Dict[str, np.ndarray]]
    fps: float
    frames: int
    ground_shift: float = 0.0  # the largest vertical shift the ground levelling made, as a share of the height
    checks: List[Check] = field(default_factory=list)


def level_on_ground(target: Rig, times: np.ndarray, tracks: Dict[int, Dict[str, np.ndarray]], tolerance: float = 0.002) -> float:
    """Lift the hips in every frame where the lowest foot joint sinks below the rest pose's ground, in place in `tracks`. Returns the largest
    lift as a share of the height. Nothing is ever lowered: the joints cannot tell a heel strike from a floating foot (the ankle is not the
    heel), so a frame whose toes are up keeps its height, and the mesh-based `pdx_ground` makes the final contact on the exported clip."""

    feet = foot_names(target)
    if not feet:
        return 0.0
    height = rig_height(target)
    ground = min(target.rest_world[target.joints[n]][1, 3] for n in feet)
    positions = joint_positions(target, times, tracks, feet)
    lowest = np.min([positions[n][:, 1] for n in feet], axis=0)
    gap = ground - lowest
    shift = np.where(gap > tolerance * height, gap, 0.0)
    hips = target.joints["Hips"]
    parent_world = target.rest_world[target.parent[hips]] if hips in target.parent else np.eye(4)
    for f in range(len(times)):
        tracks[hips]["translation"][f] = tracks[hips]["translation"][f] + np.linalg.solve(parent_world[:3, :3], np.array([0.0, shift[f], 0.0]))
    return float(np.abs(shift).max() / height) if len(shift) else 0.0


def retarget_clip(source: SourceRig, target: Rig, anim: pdx_deform.Animation, state: str, in_place: str = "mean", ground: bool = True) -> MovedClip:
    times, tracks = CT.transfer_clip(source.rig, target, source.channels(anim), in_place=in_place)
    moved = MovedClip(state, times, tracks, float(anim.fps), int(anim.frames))
    if ground:
        moved.ground_shift = level_on_ground(target, times, tracks)
    return moved


# ---- the checks ----------------------------------------------------------------------------------------


def foot_slide(rig: Rig, positions: Dict[str, np.ndarray], limit: float = SLIDE_LIMIT, plant: float = PLANT_SHARE) -> Check:
    """FOOT-SLIDE: while a toe is planted (within `plant` of the height above its rest height) it does not slide on the ground: between two
    consecutive planted frames it moves less than `limit` of the figure's height away from the clip's steady ground speed.

    The route plays a walk in place, so a planted foot runs backward at the speed the unit travels, the same for every planted foot. That
    speed is the mean step of all planted pairs of the clip (zero for an idle or an attack that stands); a step that differs from it is a slide.
    The game's own walk fails the plain test (its feet move 3% of the height a frame, as the body travels), so the plain test would judge the
    game's clip and not the move."""

    height = rig_height(rig)
    steps: List[np.ndarray] = []
    sides: List[int] = []
    for side in SIDES:
        name = f"{side}ToeBase" if f"{side}ToeBase" in positions else f"{side}Foot"
        if name not in positions:
            continue
        p = positions[name]
        rest_y = rig.rest_world[rig.joints[name]][1, 3]
        planted = (p[:, 1] - rest_y) < plant * height
        both = planted[:-1] & planted[1:]
        step = np.diff(p[:, [0, 2]], axis=0)[both] / height
        steps.append(step)
        sides.append(len(step))
    pooled = np.concatenate(steps) if steps else np.zeros((0, 2))
    if not len(pooled):
        return Check("FOOT-SLIDE", True, 0.0, limit, {"planted_pairs": 0, "ground_speed": 0.0})
    speed = pooled.mean(axis=0)
    deviation = np.linalg.norm(pooled - speed, axis=1)
    worst = float(deviation.max())
    return Check("FOOT-SLIDE", worst < limit, worst, limit,
                 {"planted_pairs": int(len(pooled)), "ground_speed": round(float(np.linalg.norm(speed)), 5), "plain_worst": round(float(np.linalg.norm(pooled, axis=1).max()), 5)})


def hand_hold(rig: Rig, positions: Dict[str, np.ndarray], node: str = "Right_Hand_node", hand: str = "RightHand",
              limit: float = HOLD_LIMIT) -> Check:
    """HAND-HOLD: the weapon's attach node stays within `limit` of the figure's height of its rest offset from the hand joint, in every frame."""

    height = rig_height(rig)
    rest = float(np.linalg.norm(rig.rest_world[rig.joints[node]][:3, 3] - rig.rest_world[rig.joints[hand]][:3, 3]))
    distance = np.linalg.norm(positions[node] - positions[hand], axis=1)
    worst = float(np.abs(distance - rest).max() / height)
    return Check("HAND-HOLD", worst < limit, worst, limit, {"rest_offset": round(rest / height, 4), "farthest": round(float(distance.max() / height), 4)})


def judge(target: Rig, moved: MovedClip) -> List[Check]:
    names = foot_names(target) + [n for n in ("Right_Hand_node", "RightHand") if n in target.joints]
    positions = joint_positions(target, moved.times, moved.tracks, names)
    checks = [foot_slide(target, positions)]
    if "Right_Hand_node" in target.joints:
        checks.append(hand_hold(target, positions))
    moved.checks = checks
    return checks


# ---- writing -------------------------------------------------------------------------------------------


def clips_into_glb(target: Rig, moved: Sequence[MovedClip], out_path: Path) -> None:
    """Write the target's GLB (with any attach bones added) holding only the moved clips, one animation per state."""

    from .tripo_arm_seat import write_glb

    doc, blob = target.doc, target.blob
    animations = []
    for clip in moved:
        time_accessor = CT._append(doc, blob, clip.times.reshape(-1, 1), "SCALAR")
        samplers, channels = [], []
        for node, paths in clip.tracks.items():
            for path, values in paths.items():
                samplers.append({"input": time_accessor, "output": CT._append(doc, blob, values, "VEC4" if path == "rotation" else "VEC3"),
                                 "interpolation": "LINEAR"})
                channels.append({"sampler": len(samplers) - 1, "target": {"node": node, "path": path}})
        animations.append({"name": clip.state, "samplers": samplers, "channels": channels,
                           "extras": {"fps": clip.fps, "frames": clip.frames, "source": "game infantry clip, retargeted"}})
    doc["animations"] = animations
    doc["buffers"][0]["byteLength"] = len(blob)
    write_glb(out_path, doc, blob)
