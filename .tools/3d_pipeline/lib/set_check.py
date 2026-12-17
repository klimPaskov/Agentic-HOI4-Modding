"""The set check: faults that show only when finished 3D units are laid side by side. Pure Python and numpy, no Blender.

A unit passes `check_unit_files.py` alone and can still stand wrong in a set: a tank at 1.6 times its vanilla size, a goblin in the
colours of nothing else in the mod, a unit turned on its side. `read_unit` measures one unit's finished game files (`.mesh` and its
diffuse `.dds`), `check_set` judges all of them, and `batch_run.py` sheets the result. Rules, in the kit's style:

- SET-SCALE (error): the unit's size on the map is outside vanilla's for its type. A humanoid type (`unit_types.json` body `humanoid`) is
  held to the infantry reference (`asset_profiles.json`, profile `humanoid_unit`, `vanilla_reference`: mesh height 7.3518 at entity
  scale 0.8, runtime 5.8815) within 0.75 to 1.30 times. A static kind (`config/static_kinds.json`: vehicle, plane, ship, building,
  landmark, artillery) is held to the range of its measured vanilla models (`size.per_model[].runtime`), with the kit's own main measure
  (`static_kinds.main_measure`) times the entity scale. Outside the range by up to 15 % is a warning, further is an error. A type with
  no vanilla number (a mount, a beast) is compared with the median of the same type in the set (warning, three or more of a type).
- SET-PALETTE (warning): the unit's mean diffuse colour is far from the set's median colour (distance over 0.35 in RGB, or a value, the
  mean of the brightest channel, off by more than 0.30). Needs three or more textured units.
- SET-FACING (error for a static kind, warning for a creature): the unit does not face the way vanilla's do. PDX space has y up and the
  front toward -z. A static kind uses the route's own rule (`static_kinds.facing_quarter_turns`). A humanoid is read from its feet: the
  toes lie ahead of the shins, and so is a large biped's. A quadruped is read from its long axis, which runs along z. A winged body has no
  facing rule (its wings widen the span).
- SET-UNIT-FILES (error): the unit's mesh could not be read, so the other rules could not run on it.
"""

from __future__ import annotations

import json
import statistics
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import model_dds, pdx_deform
from . import static_kinds as sk

CONFIG = Path(__file__).resolve().parents[1] / "config"
HUMANOID_BAND = (0.75, 1.30)  # error band around the vanilla infantry's runtime height
STATIC_MARGIN = 0.15  # beyond vanilla's measured range by this share is an error, inside it a warning
PALETTE_DISTANCE = 0.35
PALETTE_VALUE = 0.30
MEDIAN_BAND = (0.67, 1.5)
FOOT_SHARE, SHIN_LOW, SHIN_HIGH = 0.04, 0.12, 0.30
FOOT_SHIFT_MIN = 0.015  # a feet shift under this share of the height says nothing about the facing
FRONT_NAMES = {0: "-z (front)", 1: "-x", 2: "+z", 3: "+x"}


@dataclass
class UnitFacts:
    name: str
    unit_type: str
    mesh: str = ""
    kind: str = ""  # "humanoid", "creature" or a static kind
    size: Optional[float] = None  # on the map (game units): the measure times the entity scale
    size_label: str = "height"
    scale: Optional[float] = None
    scale_source: str = ""
    vanilla: Optional[Dict[str, float]] = None  # {"low", "reference", "high"}
    rgb: Optional[Tuple[float, float, float]] = None
    value: Optional[float] = None
    facing: str = "unknown"  # "ok", "wrong", "unknown", "none"
    facing_note: str = ""
    error: str = ""
    extra: Dict[str, object] = field(default_factory=dict)

    def to_json(self) -> dict:
        return asdict(self)


def _config(name: str) -> dict:
    return json.loads((CONFIG / name).read_text(encoding="utf-8"))


def kind_of(unit_type: str) -> str:
    """"humanoid" for a humanoid-bodied unit type, a static kind for a static model, else "creature"."""

    if unit_type in sk.KINDS:
        return unit_type
    types = _config("unit_types.json")["types"]
    return "humanoid" if types.get(unit_type, {}).get("body") == "humanoid" else "creature"


def body_of(unit_type: str) -> str:
    """The unit type's body (`unit_types.json`): humanoid, large_biped, quadruped, winged_quadruped, or "" for a static kind or none."""

    return str(_config("unit_types.json")["types"].get(unit_type, {}).get("body") or "")


def find_mesh(folder: Path, name: str = "") -> Optional[Path]:
    """The unit's mesh in a folder of game files: `name` if given, else the shallowest, first sorted, skipping `previous_*` folders."""

    meshes = [m for m in Path(folder).rglob("*.mesh") if not any(p.startswith("previous") for p in m.relative_to(folder).parts)]
    if name:
        meshes = [m for m in meshes if m.name == name or m.stem == name]
    return min(meshes, key=lambda m: (len(m.relative_to(folder).parts), str(m))) if meshes else None


def find_diffuse(mesh: Path) -> Optional[Path]:
    near = mesh.with_name(mesh.stem + "_diffuse.dds")
    if near.is_file():
        return near
    found = sorted(mesh.parent.glob("*diffuse*.dds"))
    return found[0] if found else None


def entity_scale(folder: Path, mesh: Path) -> Optional[float]:
    """The runtime scale the unit's own entity text gives its mesh (entity times pdxmesh scale), or None when the folder holds none."""

    roots = [Path(folder)] + ([Path(folder).parent] if Path(folder).name == "game_files" else [])
    for root in roots:
        definitions = sk.scan_definitions(root, (".",))
        for rel in (mesh.relative_to(root).as_posix() if mesh.is_relative_to(root) else mesh.name, mesh.name):
            found = _scale_for(definitions, rel)
            if found is not None:
                return found
    return None


def _scale_for(definitions: dict, rel: str) -> Optional[float]:
    low = rel.lower()
    meshes = {n for n, e in definitions["pdxmesh"].items() if e.get("file", "").replace("\\", "/").lower().split("/")[-1] == low.split("/")[-1]}
    scales = [round(float(e.get("scale", 1.0)) * float(definitions["pdxmesh"][e["pdxmesh"]].get("scale", 1.0)), 4)
              for e in definitions["entity"].values() if e.get("pdxmesh") in meshes]
    return statistics.mode(scales) if scales else None


def vanilla_reference(kind: str) -> Tuple[Optional[Dict[str, float]], float]:
    """Vanilla's runtime size range for a kind, with the kit's default entity scale (runtime over source) for it."""

    if kind == "humanoid":
        ref = _config("asset_profiles.json")["profiles"]["humanoid_unit"]["vanilla_reference"]
        runtime = float(ref["runtime_height"])
        return {"low": runtime * HUMANOID_BAND[0], "reference": runtime, "high": runtime * HUMANOID_BAND[1]}, float(ref["entity_scale"])
    if kind in sk.KINDS:
        size = sk.load_kinds()[kind]["size"]
        runtimes = [float(m["runtime"]) for m in size["per_model"]]
        return ({"low": min(runtimes), "reference": float(size["runtime"]), "high": max(runtimes)},
                float(size["runtime"]) / float(size["source"]))
    return None, 1.0


def mean_colour(dds: Path) -> Tuple[Tuple[float, float, float], float]:
    """Mean RGB (0 to 1) of the diffuse's top level, and its value (the mean of each pixel's brightest channel)."""

    pixels = model_dds.decode_top_level(dds.read_bytes())[::4, ::4, :3].astype(float) / 255.0
    return tuple(float(c) for c in pixels.reshape(-1, 3).mean(axis=0)), float(pixels.max(axis=2).mean())  # type: ignore[return-value]


def facing_of(positions: np.ndarray, kind: str, body: str = "") -> Tuple[str, str]:
    """(state, note) for a unit's front. `positions` is in PDX space (y up, front toward -z), collision shapes left out."""

    if kind in ("building", "landmark"):
        return "none", "no front"
    if kind in sk.KINDS:
        turns = sk.facing_quarter_turns(positions @ sk.SWAP.T, kind)
        return ("ok", "front toward -z") if turns == 0 else ("wrong", f"front toward {FRONT_NAMES[(4 - turns) % 4]}, expected -z")
    if body in ("humanoid", "large_biped"):
        return _feet_facing(positions)
    if body != "quadruped":
        return "unknown", "no facing rule for this body (wings widen the span, so the long axis says nothing)"
    span = np.ptp(positions, axis=0)
    if span[0] > 1.3 * span[2]:
        return "wrong", f"wider across x ({span[0]:.1f}) than long along z ({span[2]:.1f}): it stands sideways"
    return "ok", "long axis along z"


def _feet_facing(positions: np.ndarray) -> Tuple[str, str]:
    low, height = float(positions[:, 1].min()), float(np.ptp(positions[:, 1]))
    rel = (positions[:, 1] - low) / max(height, 1e-9)
    feet, shins = positions[rel < FOOT_SHARE], positions[(rel > SHIN_LOW) & (rel < SHIN_HIGH)]
    if len(feet) < 4 or len(shins) < 4:
        return "unknown", "no feet or shins to read"
    shift = (feet[:, [0, 2]].mean(axis=0) - shins[:, [0, 2]].mean(axis=0)) / height
    if float(np.hypot(*shift)) < FOOT_SHIFT_MIN:
        return "unknown", "feet and shins line up, no front to read"
    if abs(shift[1]) >= abs(shift[0]):
        return ("ok", "toes toward -z") if shift[1] < 0 else ("wrong", "toes toward +z, expected -z")
    return "wrong", f"toes toward {'+x' if shift[0] > 0 else '-x'}, expected -z"


def read_unit(name: str, unit_type: str, folder: Path, mesh: str = "", entity_scale_override: Optional[float] = None) -> UnitFacts:
    """Measure one unit's finished game files. Never raises: a failure is recorded in `error`."""

    kind = kind_of(unit_type)
    facts = UnitFacts(name=name, unit_type=unit_type, kind=kind)
    try:
        path = find_mesh(Path(folder), mesh)
        if path is None:
            raise FileNotFoundError(f"no .mesh in {folder}")
        facts.mesh = str(path)
        loaded = pdx_deform.load_mesh(path)
        positions = loaded.positions[~loaded.collision] if loaded.collision.any() else loaded.positions
        _measure(facts, positions, Path(folder), path, entity_scale_override)
        diffuse = find_diffuse(path)
        if diffuse is not None:
            facts.rgb, facts.value = mean_colour(diffuse)
    except Exception as error:  # noqa: BLE001 - a bad file is a finding on that unit, never a stop for the set
        facts.error = f"{type(error).__name__}: {error}"
    return facts


def _measure(facts: UnitFacts, positions: np.ndarray, folder: Path, mesh: Path, override: Optional[float]) -> None:
    kind = facts.kind
    vanilla, default_scale = vanilla_reference(kind)
    scale = override if override else entity_scale(folder, mesh)
    facts.scale_source = "manifest" if override else ("entity text" if scale else "kit default")
    facts.scale = float(scale or default_scale)
    if kind in sk.KINDS:
        facts.size = float(sk.main_measure(positions @ sk.SWAP.T, kind)) * facts.scale
        facts.size_label = "size on the map"
    else:
        facts.size = float(np.ptp(positions[:, 1])) * facts.scale
    facts.vanilla = vanilla
    facts.facing, facts.facing_note = facing_of(positions, kind, body_of(facts.unit_type))


def _finding(rule: str, severity: str, unit: str, message: str, step: str) -> dict:
    return {"rule": rule, "severity": severity, "unit": unit, "message": message, "next": step}


def scale_findings(units: Sequence[UnitFacts]) -> List[dict]:
    out: List[dict] = []
    for u in (u for u in units if u.size is not None):
        if u.vanilla:
            out += _vs_vanilla(u)
    for kind in {u.kind for u in units if u.size is not None and not u.vanilla}:
        group = [u for u in units if u.kind == kind and u.size is not None and not u.vanilla]
        if len(group) >= 3:
            median = statistics.median(u.size for u in group if u.size)
            out += [_finding("SET-SCALE", "warning", u.name, f"size {u.size:.2f} is {u.size / median:.2f} times the median {median:.2f} of the {len(group)} "
                             f"{kind} units in the set (no vanilla number for the type)", "check the entity scale or rescale the mesh")
                    for u in group if u.size and not MEDIAN_BAND[0] <= u.size / median <= MEDIAN_BAND[1]]
    return out


def _vs_vanilla(u: UnitFacts) -> List[dict]:
    assert u.size is not None and u.vanilla is not None
    low, ref, high = u.vanilla["low"], u.vanilla["reference"], u.vanilla["high"]
    if low <= u.size <= high:
        return []
    error = u.size < low * (1 - STATIC_MARGIN) or u.size > high * (1 + STATIC_MARGIN)
    if u.kind == "humanoid":
        error = True
    message = (f"{u.size_label} {u.size:.2f} is {u.size / ref:.2f} times vanilla's {ref:.2f} for {u.unit_type} "
               f"(vanilla range {low:.2f} to {high:.2f}, scale {u.scale:g} from {u.scale_source})")
    return [_finding("SET-SCALE", "error" if error else "warning", u.name, message,
                     f"scale the game files by {ref / u.size:.2f} (or set the entity scale to {(u.scale or 1) * ref / u.size:.3f}) and run it again")]


def palette_findings(units: Sequence[UnitFacts]) -> List[dict]:
    coloured = [u for u in units if u.rgb is not None and u.value is not None]
    if len(coloured) < 3:
        return []
    median = np.median(np.array([u.rgb for u in coloured]), axis=0)
    median_value = float(np.median([u.value for u in coloured]))
    out = []
    for u in coloured:
        distance = float(np.linalg.norm(np.array(u.rgb) - median))
        shift = abs(float(u.value or 0.0) - median_value)
        if distance > PALETTE_DISTANCE or shift > PALETTE_VALUE:
            out.append(_finding("SET-PALETTE", "warning", u.name,
                                f"mean colour is {distance:.2f} from the set's median (limit {PALETTE_DISTANCE}) and its value {u.value:.2f} against {median_value:.2f}",
                                "retint the diffuse toward the set's palette, or accept it when the unit is meant to stand out"))
    return out


def facing_findings(units: Sequence[UnitFacts]) -> List[dict]:
    return [_finding("SET-FACING", "error" if u.kind in sk.KINDS else "warning", u.name, u.facing_note,
                     "turn the model about the up axis so its front points toward -z, then export again") for u in units if u.facing == "wrong"]


def check_set(units: Sequence[UnitFacts]) -> List[dict]:
    """Every finding over the set, in unit order: unreadable units first, then scale, palette and facing."""

    out = [_finding("SET-UNIT-FILES", "error", u.name, u.error, "give the unit's finished game files folder") for u in units if u.error]
    readable = [u for u in units if not u.error]
    out += scale_findings(readable) + palette_findings(readable) + facing_findings(readable)
    return out
