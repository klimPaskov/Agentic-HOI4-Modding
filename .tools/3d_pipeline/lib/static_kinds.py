"""Rules for static and rigid-part models (building, landmark, ship, vehicle, plane, artillery, motorised) on the Tripo route.

Every number a rule uses is measured from vanilla files by `calibrate_static_kinds.py` and stored in
`config/static_kinds.json` with the files it came from. This module holds the parts that run without
Blender, so the tests can reach them and the Blender stage (`tripo/static_model_blender.py`) imports them:

- reading vanilla `pdxmesh`, `entity` and `animation` definitions from `.asset` and `.gfx` text;
- the geometry rules on plain arrays: which way the model faces, how big it is, where it is cut into rigid
  parts (a tank's hull, turret and barrel, a plane's propeller, a towed gun's barrel and wheels) and where a ship's
  waterline lies;
- retargeting a vanilla clip onto the model's own pivots (the role clips), and the motions vanilla lacks
  (a propeller's spin, a turret's turn before the shot);
- the `pdxmesh`, entity and animation text a mod needs.

Coordinates: geometry rules work in Blender space (x lateral, y along the model with the front toward -y,
z up). Vanilla files are in PDX space (x lateral, y up, z along the model with the front toward -z);
`io_pdx_mesh` swaps y and z (`SPACE_MATRIX`), and so does `to_blender`.
"""

from __future__ import annotations

import heapq
import json
import math
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
CONFIG = PIPELINE_ROOT / "config" / "static_kinds.json"
KINDS = ("building", "landmark", "ship", "vehicle", "plane", "artillery", "motorised")
HOI4_FPS = 30
# io_pdx_mesh's SPACE_MATRIX: PDX (x, y up, z) <-> Blender (x, y, z up). It is its own inverse.
SWAP = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, 1.0, 0.0]])


def loose_wheel_parts(points: np.ndarray, triangles: np.ndarray, wheel: np.ndarray) -> int:
    """Count detached strips that would orbit the axle. Allow separate concentric hub parts."""
    faces = triangles[wheel[triangles].all(axis=1)]
    if not len(faces):
        return 0
    q = points[wheel]
    hub = (q[:, 1:].min(0) + q[:, 1:].max(0)) / 2
    radius = np.linalg.norm(q[:, 1:] - hub, axis=1).max()
    # Ignore UV splits. Two detached parts can touch, so use the lower bound on
    # their triangle distances rather than insisting they share vertex indices.
    _, welded = np.unique(points.round(5), axis=0, return_inverse=True)
    labels = triangle_pieces(welded.ravel()[faces])
    low, high = points[faces].min(1), points[faces].max(1)
    loose = 0
    for label in np.unique(labels):
        own = labels == label
        if own.all():
            break
        lo, hi = low[own].min(0), high[own].max(0)
        if np.max(hi - lo) < .15 * radius:
            continue
        if np.linalg.norm((lo[1:] + hi[1:]) / 2 - hub) < .25 * radius:
            part = points[np.unique(faces[own])]
            if rim_coverage(part, np.r_[0., hub]) >= .75:
                continue
        close = ~own & (high >= lo - .02 * radius).all(1) & (low <= hi + .02 * radius).all(1)
        if not any(((high[close] >= a - .02 * radius) & (low[close] <= b + .02 * radius)).all(1).any()
                   for a, b in zip(low[own], high[own])):
            loose += 1
    return loose


TREAD_SPEED = 1.6  # tiles per second. Eight links per second on the generated five-link tread.


def tread_scroll(folder: Path, contract: dict) -> float:
    """Preview the speed actually registered for this tank. A loose model uses the stock rate."""
    rule = contract.get("rules", {}).get("tracks")
    if not rule:
        return 0.0
    gfx = next((p for p in folder.parents if p.name.lower() == "gfx"), None)
    if gfx:
        asset = gfx / "entities" / f"{folder.name}.asset"
        if asset.is_file():
            match = re.search(r"\btexture_anim_speed\s*=\s*([0-9.]+)", asset.read_text(encoding="utf-8-sig"))
            return float(match.group(1)) if match else 0.0
    return float(rule.get("texture_anim_speed") or 0.0)


# --------------------------------------------------------------------------------------------------
# Configuration


def load_kinds(path: Optional[Path] = None) -> dict:
    """The measured kind contracts (`config/static_kinds.json`)."""

    return json.loads((path or CONFIG).read_text(encoding="utf-8"))["kinds"]


def kind_contract(kind: str, path: Optional[Path] = None) -> dict:
    kinds = load_kinds(path)
    if kind not in kinds:
        raise KeyError(f"unknown model_kind {kind!r}; known: {', '.join(sorted(kinds))}")
    return kinds[kind]


DETAIL_KINDS = ("artillery", "plane", "vehicle")


def with_detail(contract: dict, extra: int) -> dict:
    """The contract with its triangle budget raised by `extra` (a job's `detail_triangles`) for a gun, plane or tank whose
    source model carries more shape than vanilla's budget holds: a field gun of 10,000 triangles taken to vanilla's 2,669
    lost the spokes of its wheels and the edge of its trails. Every other rule of the kind stays, a plane's propeller too.
    STATIC-TRIANGLES-RAISED warns, as for `with_running_gear`."""

    if not extra:
        return contract
    if extra < 0 or contract["kind"] not in DETAIL_KINDS:
        raise ValueError(f"detail_triangles is a positive raise for {', '.join(DETAIL_KINDS)}, not {extra!r} for a {contract['kind']}")
    budget = contract["triangle_budget"]
    return {**contract, "triangle_budget": {**budget, "value": budget["value"] + int(extra), "detail": int(extra), "vanilla": budget.get("vanilla", budget["value"])}}


def with_moving_parts(contract: dict, thrower: str, axles: int = 1, riders: Sequence[str] = (), haul: Tuple[int, int] = (0, 0)) -> dict:
    """The towed-gun contract for a machine whose file names its moving nodes (a job's `moving_parts`): `thrower` is what
    fires it, "barrel" (slides back and runs out, as vanilla's gun), "bolt" (is drawn back slowly and shoots forward) or
    "arm" (turns about its axle, `static_swing`, checked by STATIC-SWING), and every axle past the first gets a wheel bone
    of its own. An arm and a bolt burn no powder, so only the tyre dust stays of the gun's particles. `riders` hang on an
    arm: "sling" (whips out at the release) and "load" (the stone, which leaves it: `static_swing.rider_poses`),
    "weight" (a hinged counterweight that stays upright: `static_swing.weight_poses`), "bow" on a bolt.
    `haul` is how many ropes run from a winch to what it draws, and of how many pieces each (`static_swing.haul_poses`)."""

    if contract["kind"] != "artillery":
        raise ValueError(f"moving_parts belongs to an artillery job, not to a {contract['kind']}")
    if thrower not in ("barrel", "bolt", "arm"):
        raise ValueError(f"moving_parts names a barrel, a bolt or an arm, not {thrower!r}")
    allowed = {"arm": {"sling", "load", "weight"}, "bolt": {"bow"}}.get(thrower, set())
    if set(riders) - allowed:
        raise ValueError(f"a sling, a load and a weight ride on an arm, a bow shoots a bolt: {', '.join(riders)} on a {thrower}")
    first, body = contract["parts"]["wheels"], contract["parts"]["body"]
    hung, base = {}, contract["parts"]["barrel"]
    for rider in ("sling", "load"):  # the stone lies in the sling where there is one
        if rider in riders:
            hung[rider] = base
            base = f"arm_{rider}"
    if "weight" in riders:
        hung["weight"] = contract["parts"]["barrel"]
    if "bow" in riders:  # two bow arms in the carriage, half a cord on each
        hung = {"bow_1": body, "bow_2": body, "cord_1": "arm_bow_1", "cord_2": "arm_bow_2"}
    extra = [f"{first}_{k}" for k in range(2, axles + 1)]
    if haul[0]:
        hung = {**hung, "winch": body, **{f"haul_{r}_{i}": body for r in range(1, haul[0] + 1) for i in range(1, haul[1] + 1)}}
    out = {**contract, "thrower": thrower,
           "skeleton": {**contract["skeleton"], "bones": contract["skeleton"]["bones"] + [{"name": b, "parent": body, "head_share": None} for b in extra]
                        + [{"name": f"arm_{r}", "parent": p, "head_share": None} for r, p in hung.items()]},
           "parts": {**contract["parts"], **{f"wheels_{k + 2}": b for k, b in enumerate(extra)}, **{r: f"arm_{r}" for r in hung}},
           "mounts": {**contract["mounts"], **{b: body for b in extra}, **{f"arm_{r}": p for r, p in hung.items()}},
           "thrown": [f"arm_{r}" for r in hung if r == "load"] + ([contract["parts"]["barrel"]] if "bow" in riders else [])}
    if thrower != "barrel" and (contract.get("entity") or {}).get("particles"):
        particles = contract["entity"]["particles"]
        out["entity"] = {**contract["entity"], "particles": {**particles, "states": {s: [p for p in names if "tyre_tracks" in p] for s, names in particles["states"].items()}}}
    return out


def with_running_gear(contract: dict, extra: int) -> dict:
    """The contract with its triangle budget raised by `extra` for a tracked vehicle's running gear (tracks, bogies and
    wheels), which a detailed model made in parts cannot fit into vanilla's budget without crumpling, or for a living
    flyer on the plane kind (`creature_triangles`: a dragon or a griffin has wings, claws and a neck that vanilla's
    2,252 triangles for an aircraft wear away). The raise stays
    visible: STATIC-TRIANGLES-RAISED warns on every check, because the model then has more triangles than any vanilla
    model of its kind and the user decides whether to accept that."""

    if not extra:
        return contract
    if extra < 0 or not (contract.get("rules", {}).get("tracks") or contract["kind"] == "plane"):
        raise ValueError(f"running_gear_triangles is a positive raise for a tracked vehicle kind (creature_triangles for a plane), "
                         f"not {extra!r} for a {contract['kind']}")
    raised = dict(contract)
    raised["triangle_budget"] = {**contract["triangle_budget"], "value": contract["triangle_budget"]["value"] + int(extra),
                                 "running_gear": int(extra), "vanilla": contract["triangle_budget"]["value"]}
    if contract["kind"] == "plane":
        raised["rules"] = {**contract["rules"], "propeller": None}
    return raised


def with_size_reference(contract: dict, reference: Optional[str]) -> dict:
    """The contract sized to one named vanilla model of the kind instead of the median: `reference` is one of
    `size.per_model` (its path, or its file stem such as `USA_tank_light`). The model gets that model's runtime measure
    and the game-size sheet draws it beside the model. Vanilla's light tanks differ by nation (2.13 to 2.94 at runtime),
    and a US M2A4 sized to the median, the Italian tank, read as two thirds to four fifths of it to two reviewers,
    while it was 104 % of vanilla's US light tank. None or an empty name keeps the median.

    A named model sets the size by the area the map camera sees alone: the height and footprint bound (`span_bound`)
    holds the median reference's own shares (the Italian tank's), which do not fit another model. Kept, it held the tall
    M2A4 to the Italian tank's height share against the lower US tank's measure, and its body covered 86 % of the US
    tank's camera area: two more reviewers saw it 15 to 25 % smaller than the US tank beside it.

    A vehicle named so is sized by its footprint (`footprint`, the square root of its length times width) to the named
    model's (`size.per_model[].footprint`, D-134), and its height follows its own proportions: the map camera looks down,
    so the ground a vehicle covers is what reads as its size. At equal camera area the tall M2A4 covered 82 % of the US
    tank's footprint and stood 106 % of its height, while the real M2A4 and M3 cover about the same ground. A kind
    without per-model footprints is sized by its main measure to the named model's."""

    if not reference:
        return contract
    size = contract.get("size", {})
    rows = size.get("per_model") or []
    row = next((r for r in rows if r.get("rel") == reference or Path(str(r.get("rel"))).stem == reference), None)
    if row is None or not row.get("runtime"):
        names = ", ".join(Path(str(r.get("rel"))).stem for r in rows if r.get("runtime"))
        raise ValueError(f"size_reference {reference!r} is not one of the {contract['kind']} references with an entity scale: {names}")
    sized = dict(contract)
    entity_scale = float(contract["entity"]["scale"])
    sized["size"] = {**size, "runtime": float(row["runtime"]), "source": float(row["runtime"]) / entity_scale,
                     "nearest": {"rel": row["rel"], "measure": row["measure"], "scale": row["scale"], "runtime": row["runtime"]},
                     "reference_named": row["rel"], "median_runtime": size.get("runtime")}
    sized["size"].pop("span_bound", None)
    if row.get("footprint") and row.get("scale"):
        runtime = float(row["footprint"]) * float(row["scale"])
        sized["size"].update(basis="footprint", runtime=runtime, source=runtime / entity_scale)
    return sized


def footprint(points: np.ndarray) -> float:
    """The square root of a model's length times its width (Blender axes: x across, y along)."""

    span = np.ptp(np.asarray(points, dtype=float), axis=0)
    return float(math.sqrt(span[0] * span[1]))


def recoil_share(barrel_scale: float, clip_scale: float) -> float:
    """How much of vanilla's barrel motion (already at the model's scale, `clip_scale`) a tank's barrel makes: vanilla's
    share of its own barrel length (`barrel_scale`, the model's barrel over vanilla's), and never less than vanilla's
    recoil at the model's scale. The M2A4's short 37 mm gun, held to its own length, recoiled a few pixels and two strict
    reviewers saw no firing motion in the attack."""

    return max(barrel_scale / max(clip_scale, 1e-9), 1.0)


def to_blender(vector: Sequence[float]) -> np.ndarray:
    return SWAP @ np.asarray(vector, dtype=float)


def matrix_to_blender(matrix: np.ndarray) -> np.ndarray:
    """A 4x4 PDX-space transform as the same transform in Blender space."""

    swap = np.eye(4)
    swap[:3, :3] = SWAP
    return swap @ matrix @ swap


# --------------------------------------------------------------------------------------------------
# Vanilla definitions: a small Clausewitz reader that keeps each block's text span


_TOKEN = re.compile(r'"[^"]*"|[{}=]|[^\s{}="]+')


def _blank_comments(text: str) -> str:
    """Replace `# ...` comments (outside quotes) with spaces, so token offsets still index the original text."""

    out, quoted, comment = [], False, False
    for char in text:
        if comment:
            if char == "\n":
                comment = False
                out.append(char)
            else:
                out.append(" ")
            continue
        if char == '"':
            quoted = not quoted
        elif char == "#" and not quoted:
            comment = True
            out.append(" ")
            continue
        out.append(char)
    return "".join(out)


def parse_script(text: str) -> list:
    """Parse Clausewitz text into nested `[key, value, (start, end)]` items; a block's value is a list.

    `start, end` index the original text, so a block's text can be copied. Bare values in a list (`{ 1 2 }`)
    are items with the key None.
    """

    clean = _blank_comments(text)
    tokens = [(m.group(0), m.start(), m.end()) for m in _TOKEN.finditer(clean)]
    position = 0

    def block(level: int) -> Tuple[list, int]:
        nonlocal position
        items: list = []
        while position < len(tokens):
            token, start, end = tokens[position]
            if token == "}":
                position += 1
                return items, end
            if token in ("{", "="):
                position += 1
                if token == "{":
                    value, close = block(level + 1)
                    items.append([None, value, (start, close)])
                continue
            position += 1
            if position < len(tokens) and tokens[position][0] == "=":
                position += 1
                if position < len(tokens) and tokens[position][0] == "{":
                    position += 1
                    value, close = block(level + 1)
                    items.append([token.strip('"'), value, (start, close)])
                elif position < len(tokens):
                    value_token, _value_start, value_end = tokens[position]
                    position += 1
                    items.append([token.strip('"'), value_token.strip('"'), (start, value_end)])
            else:
                items.append([None, token.strip('"'), (start, end)])
        return items, len(text)

    items, _end = block(0)
    return items


def scalar(items: list, key: str) -> Optional[str]:
    for name, value, _span in items:
        if name == key and isinstance(value, str):
            return value
    return None


def scan_definitions(game: Path, folders: Sequence[str] = ("gfx/entities", "gfx/models")) -> dict:
    """Every `pdxmesh`, `entity` and model `animation` block below `folders` of the game (first definition wins)."""

    found: dict = {"pdxmesh": {}, "entity": {}, "animation": {}}

    def walk(items: list, path: Path, text: str, is_asset: bool) -> None:
        for name, value, span in items:
            if not isinstance(value, list):
                continue
            if name in ("pdxmesh", "entity") or (name == "animation" and is_asset and scalar(value, "file")):
                key = scalar(value, "name")
                if key and key not in found[name]:
                    entry = {"source": path.relative_to(game).as_posix(), "text": text[span[0]: span[1]]}
                    for field in ("file", "pdxmesh", "scale"):
                        if scalar(value, field) is not None:
                            entry[field] = scalar(value, field)
                    if name == "pdxmesh":
                        entry["animations"] = {scalar(v, "id"): scalar(v, "type") for n, v, _s in value if n == "animation" and isinstance(v, list)}
                        entry["meshsettings"] = [
                            {f: scalar(v, f) for f in ("name", "index", "texture_diffuse", "texture_normal", "texture_specular", "shader")}
                            for n, v, _s in value if n == "meshsettings" and isinstance(v, list)
                        ]
                    found[name][key] = entry
            else:
                walk(value, path, text, is_asset)

    for folder in folders:
        base = game / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if path.suffix.lower() not in (".asset", ".gfx") or not path.is_file():
                continue
            text = path.read_bytes().decode("utf-8-sig", errors="replace")
            walk(parse_script(text), path, text, path.suffix.lower() == ".asset")
    return found


def entity_scale(definitions: dict, mesh_rel: str) -> Optional[dict]:
    """The runtime scale of a mesh file: the entity's scale times its pdxmesh's, over the entities that show it.

    The most common value wins (a mesh shown by several entities usually has one scale). None when no entity shows it.
    """

    meshes = {name for name, entry in definitions["pdxmesh"].items() if entry.get("file", "").replace("\\", "/").lower() == mesh_rel.lower()}
    scales: Dict[float, List[str]] = {}
    for name, entity in definitions["entity"].items():
        if entity.get("pdxmesh") in meshes:
            mesh_scale = float(definitions["pdxmesh"][entity["pdxmesh"]].get("scale", 1.0))
            value = round(float(entity.get("scale", 1.0)) * mesh_scale, 4)
            scales.setdefault(value, []).append(name)
    if not scales:
        return None
    value = max(scales, key=lambda v: (len(scales[v]), -v))
    return {"scale": value, "entities": sorted(scales[value])[:4], "pdxmeshes": sorted(meshes)}


# --------------------------------------------------------------------------------------------------
# Geometry rules (Blender space: x lateral, y along the model, front toward -y, z up)


def surface_samples(positions: np.ndarray, triangles: np.ndarray, count: int = 60000, seed: int = 7) -> np.ndarray:
    """Points spread over the surface by area, so slice widths do not depend on how densely a part is meshed."""

    if len(triangles) == 0:
        return positions.copy()
    a, b, c = (positions[triangles[:, k]] for k in range(3))
    area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    total = float(area.sum())
    if total <= 0:
        return positions.copy()
    rng = np.random.default_rng(seed)
    chosen = rng.choice(len(triangles), size=count, p=area / total)
    u, v = rng.random(count), rng.random(count)
    flip = u + v > 1
    u[flip], v[flip] = 1 - u[flip], 1 - v[flip]
    return a[chosen] + (b[chosen] - a[chosen]) * u[:, None] + (c[chosen] - a[chosen]) * v[:, None]


def _extent(points: np.ndarray, axis: int) -> float:
    return float(np.ptp(points[:, axis])) if len(points) else 0.0


def _slice_widths(points: np.ndarray, along: int, across: int, edges: np.ndarray, trim: float = 1.0) -> np.ndarray:
    """Width across `across` of the points in each bin along `along` (trimmed percentiles, so a stray sample does not count)."""

    widths = np.zeros(len(edges) - 1)
    for k in range(len(edges) - 1):
        inside = points[(points[:, along] >= edges[k]) & (points[:, along] < edges[k + 1])]
        if len(inside) >= 8:
            low, high = np.percentile(inside[:, across], [trim, 100 - trim])
            widths[k] = high - low
    return widths


SHIP_TIP_SHARE = 0.04  # of the hull's length at either end: where the bow is told from the stern


def facing_quarter_turns(points: np.ndarray, kind: str, rule: Optional[dict] = None) -> int:
    """How many quarter turns about z (counter-clockwise seen from above) put the model's front toward -y.

    - vehicle: the long horizontal axis is the hull; the front is the end the turret (`turret_cut` with `rule`, the
      contract's turret rule) reaches further past its own middle: the barrel.
    - ship: the long horizontal axis is the hull; the bow is the end whose last 4 % is narrower (a
      stern is cut square). Over a longer stretch a bow gun or a stern mast decides instead: the last 15 % by width times
      height turned 6 of 29 vanilla ships round, this turns 2.
    - plane: the long horizontal axis is the wingspan, so the fuselage runs across it; the nose is the end
      nearer the wing (the slab of greatest span), as on every single-engine fighter.
    - artillery: the long horizontal axis runs from the muzzle to the trail; the front is the end whose last 15 %
      reaches higher (the barrel stands up there, the trail's spade lies on the ground at the other end).
    - building, landmark: no front; 0.
    """

    if kind in ("building", "landmark"):
        return 0
    span = np.ptp(points[:, :2], axis=0)
    long_axis = int(np.argmax(span))
    along = long_axis if kind in ("vehicle", "ship", "artillery", "motorised") else 1 - long_axis
    across = 1 - along
    centre = (points[:, along].min() + points[:, along].max()) / 2
    if kind == "motorised":
        from lib import motorised

        front_is_low = motorised.cab_at_low_end(points, along)
    elif kind == "artillery":
        length = np.ptp(points[:, along])
        low_end = points[points[:, along] < points[:, along].min() + 0.15 * length]
        high_end = points[points[:, along] > points[:, along].max() - 0.15 * length]
        front_is_low = float(low_end[:, 2].max()) > float(high_end[:, 2].max())
    elif kind == "vehicle":
        # the barrel: the turret (found from the height slices alone) reaches further past its own middle toward the front
        cut = turret_cut(points, rule)["cut_z"] if rule else points[:, 2].min() + 0.6 * np.ptp(points[:, 2])
        top = points[points[:, 2] >= cut]
        middle = float(np.median(top[:, along]))
        front_is_low = (middle - top[:, along].min()) > (top[:, along].max() - middle)
    elif kind == "ship":
        low, high = float(points[:, along].min()), float(points[:, along].max())
        tip = SHIP_TIP_SHARE * (high - low)
        low_width, high_width = _slice_widths(points, along, across, np.array([low, low + tip, high - tip, high + 1e-9]))[[0, 2]]
        front_is_low = low_width < high_width
    else:
        edges = np.linspace(points[:, along].min(), points[:, along].max(), 41)
        widths = _slice_widths(points, along, across, edges)
        wing = (edges[int(np.argmax(widths))] + edges[int(np.argmax(widths)) + 1]) / 2
        front_is_low = wing < centre
    # the front's current direction: (axis, sign); the turn takes it to (1, -1)
    direction = {(0, -1): 1, (0, 1): 3, (1, -1): 0, (1, 1): 2}  # a quarter turn takes -x to -y, +y to -x, +x to +y
    sign = -1 if front_is_low else 1
    return direction[(along, sign)]


def rotate_quarter_turns(points: np.ndarray, turns: int) -> np.ndarray:
    turns %= 4
    out = points.copy()
    for _ in range(turns):
        out[:, 0], out[:, 1] = -out[:, 1].copy(), out[:, 0].copy()
    return out


FRONT_TURNS = {"-y": 0, "-x": 1, "+y": 2, "+x": 3}


# The map camera's elevation in degrees (review_render.py's `hoi4` view, the HOI4 map angle).
MAP_CAMERA_ELEVATION = 55.0
# A landmark is tall and thin when its height is over this many times the larger side of its upper half
# (kit rule; vanilla's Big Ben and Eiffel tower are, its palaces and castles are not).
TALL_LANDMARK = 2.0


def tall_base_share(contract: dict) -> Optional[float]:
    """The widest base a tall and thin landmark may have as a share of its height (the contract's `size.tall_base`)."""

    tall_base = contract.get("size", {}).get("tall_base")
    return float(tall_base["max_share"]) if tall_base else None


def span_bound(contract: dict) -> Optional[dict]:
    """The height and footprint a kind's model may have, as shares of its main measure (the contract's `size.span_bound`:
    its vanilla reference's own shares, plus the margin), or None when the kind has no such bound."""

    bound = contract.get("size", {}).get("span_bound")
    if not bound:
        return None
    grow = 1.0 + float(bound["margin"])
    return {"height": float(bound["height_share"]) * grow, "footprint": float(bound["footprint_share"]) * grow,
            "height_reference": float(bound["height_share"]), "footprint_reference": float(bound["footprint_share"])}


def contract_measure(points: np.ndarray, contract: dict, kind: Optional[str] = None) -> float:
    """The main measure with the contract's bounds (a tall landmark's base, a vehicle's height and footprint), or the
    footprint when the contract is sized to a named model by it (`with_size_reference`)."""

    if contract.get("size", {}).get("basis") == "footprint":
        return footprint(points)
    return main_measure(points, kind or contract["kind"], tall_base_share(contract), span_bound(contract))


def main_measure(points: np.ndarray, kind: str, base_share: Optional[float] = None, bound: Optional[dict] = None) -> float:
    """The size a kind is scaled by: for a tank, the area the map camera sees (its length times its width and height
    as seen from the camera's 55 degree elevation, square-rooted) and the same for a building; a ship's length; a plane's
    wingspan; a landmark's largest side, or its height when it is tall and thin.

    A tank sized on its length came out bulkier than vanilla's, sized on length and height it came out smaller in the
    map view (a taller, shorter hull covers less ground): reviewers compare what the camera shows, so the measure is that.
    A tall and thin landmark (`tall_and_thin`: an obelisk, a tower) is sized on its height, so a wide paved base
    round it does not shrink it to a needle. Its base is bounded as well: when its largest horizontal side is over
    `base_share` (vanilla's widest base of a tall and thin landmark, as a share of its height) times the height the
    model would get, it is sized on the base (`largest side / base_share`), so a wide plaza does not read as a larger
    monument than vanilla's.

    A vehicle's height and footprint are bounded the same way (`bound`, from `span_bound`): when its height or the
    square root of its length times its width is over the share of the measure vanilla's reference tank has (plus a
    small margin), it is sized on that instead (the span divided by the share), so a tall Tripo tank sized on the area
    the camera sees does not stand taller than vanilla's beside it (reviewers saw one 15 to 50 % taller). Held to the height
    alone, such a tank's footprint came out 70 to 80 % of vanilla's, so the bounds are balanced: the measure is the mean of the
    ones at which the height and the footprint equal vanilla's, where that is larger than the bounds alone give.
    """

    span = np.ptp(points, axis=0)
    if kind in ("vehicle", "artillery", "motorised"):
        # a towed gun is measured as a tank is: what the map camera sees of it (it has no span bound of its own)
        elevation = math.radians(MAP_CAMERA_ELEVATION)
        seen = float(math.sqrt(span[1] * (span[0] * math.sin(elevation) + span[2] * math.cos(elevation))))
        if bound:
            height_of, footprint_of = float(span[2]), float(math.sqrt(span[0] * span[1]))
            footprint_limited = max(seen, footprint_of / bound["footprint"])
            limited = max(footprint_limited, height_of / bound["height"])
            if "height_reference" in bound:
                # Balanced: a tall Tripo tank held to vanilla's height (plus the margin) came out 70 to 80 % of vanilla's footprint, a
                # flat slab at map size. The measure at which the height is vanilla's, and the one at which the footprint is, differ;
                # their mean gives each the same error from vanilla's (taller by as much as the footprint is shorter), so the worse of
                # the two is as small as it can be. It relaxes only the height bound, only down from what the height bound gave, and
                # never past the footprint bound or what the camera sees (`seen`).
                balanced = (height_of / bound["height_reference"] + footprint_of / bound["footprint_reference"]) / 2
                return max(footprint_limited, min(limited, balanced))
            return limited
        return seen
    if kind == "ship":
        return float(span[1])
    if kind == "plane":
        return float(span[0])
    if kind == "building":
        # as a tank: what the map camera sees, the footprint's long side times its short side and the height at the
        # camera's elevation (a factory with tall chimneys sized on its footprint read bulkier than vanilla's facility)
        elevation = math.radians(MAP_CAMERA_ELEVATION)
        long_side, short_side = max(span[0], span[1]), min(span[0], span[1])
        return float(math.sqrt(long_side * (short_side * math.sin(elevation) + span[2] * math.cos(elevation))))
    if kind == "landmark" and tall_and_thin(points):
        height = float(span[2])
        if base_share:
            return max(height, float(max(span[0], span[1])) / base_share)
        return height
    return float(span.max())


def tall_and_thin(points: np.ndarray) -> bool:
    """A landmark that stands more than `TALL_LANDMARK` times as tall as its upper half is wide (an
    obelisk or a tower; a paved base or a plinth round it does not count)."""

    z0, height = points[:, 2].min(), float(np.ptp(points[:, 2]))
    upper = points[points[:, 2] > z0 + 0.5 * height]
    if len(upper) < 4:
        return False
    footprint = float(max(np.ptp(upper[:, 0]), np.ptp(upper[:, 1])))
    return height > TALL_LANDMARK * footprint


def waterline_height(points: np.ndarray, width_share: float) -> float:
    """The height where a hull's beam first reaches `width_share` of its widest, above the keel.

    A hull's sides run nearly upright from the waterline up, and curve in below it toward the keel.
    """

    hull_top = points[:, 2].min() + 0.6 * np.ptp(points[:, 2])
    low = points[points[:, 2] <= hull_top]
    edges = np.linspace(low[:, 2].min(), hull_top, 61)
    widths = _slice_widths(low, 2, 0, edges)
    widest = widths.max()
    for k, width in enumerate(widths):
        if width >= width_share * widest:
            return float(edges[k])
    return float(edges[0])


def placement(points: np.ndarray, kind: str, contract: dict) -> Tuple[float, np.ndarray]:
    """Scale and translation that give the model its kind's vanilla size and position.

    The main measure becomes the contract's `size.source`. Across, the model is centred where vanilla's are
    (`size.centre_share`, a share of the main measure). Up, the lowest point goes to vanilla's ground (`size.ground_share`),
    except a ship, whose waterline (`waterline.width_share`) goes to z = 0, and a building or landmark on a plinth, which
    sinks at most half the plinth (`plinth_height`), so the ground does not show through it.
    """

    size = contract["size"]
    scale = size["source"] / max(contract_measure(points, contract, kind), 1e-9)
    scaled = points * scale
    low, high = scaled.min(axis=0), scaled.max(axis=0)
    centre_share = np.asarray(size["centre_share"], dtype=float)
    target_centre = centre_share * size["source"]
    offset = np.zeros(3)
    offset[:2] = target_centre[:2] - (low[:2] + high[:2]) / 2
    if kind == "ship":
        # The beam rule finds the waterline of a hull with upright sides. A round-bottomed hull (a cog) is widest at its rail, so the rule
        # puts the waterline there and sinks nearly the whole hull, which the route then cut at vanilla's draft: the cog showed mast and
        # sail standing in the sea. The keel never goes deeper than vanilla's draft below the waterline,
        # so the waterline never rises above the keel plus that draft, and the hull above it is kept.
        waterline = waterline_height(scaled, contract["waterline"]["width_share"])
        draft = contract["waterline"]["draft_share"] * size["source"]
        offset[2] = -min(waterline, float(low[2]) + draft)
    else:
        ground = size["ground_share"] * size["source"]
        if kind in ("building", "landmark") and ground < 0:
            # vanilla sinks its foundations; a generated model often stands on a thin plinth, which sinks at most halfway
            ground = max(ground, -0.5 * plinth_height(scaled))
        offset[2] = ground - low[2]
    return float(scale), offset


def plinth_height(points: np.ndarray, share: float = 0.9) -> float:
    """How tall the base a model stands on is: from its lowest point up to where its footprint first narrows below
    `share` of the bottom's (a plinth wider than the building on it); the whole height when it never narrows."""

    z0, height = points[:, 2].min(), float(np.ptp(points[:, 2]))
    edges = np.linspace(z0, z0 + height, 81)
    widths = _slice_widths(points, 2, 0, edges) * _slice_widths(points, 2, 1, edges)
    filled = np.nonzero(widths > 0)[0]
    if not len(filled):
        return height
    bottom = widths[filled[0]]
    for k in filled[1:]:
        if widths[k] < share * bottom:
            return float(edges[k] - z0)
    return height


def slice_areas(points: np.ndarray, edges: np.ndarray, cell: float) -> np.ndarray:
    """Plan-view area of the points in each height bin: occupied cells of a `cell`-sized grid, times the cell's area."""

    areas = np.zeros(len(edges) - 1)
    for k in range(len(edges) - 1):
        inside = points[(points[:, 2] >= edges[k]) & (points[:, 2] < edges[k + 1])]
        if len(inside):
            cells = np.unique(np.floor(inside[:, :2] / cell).astype(np.int64), axis=0)
            areas[k] = len(cells) * cell * cell
    return areas


SLICES = 80


HULL_LEVEL_SHARE = 0.1  # of the turret's height above its cut: the band of hull roof the cut leaves just above itself (kit rule)
RING_PERCENTILE = 5.0  # the ring's radius: the closest crossings of the cut plane, which are the turret's own wall (hull fittings lie farther out)


def ring_footprint(positions: np.ndarray, triangles: np.ndarray, cut_z: float, centre: np.ndarray) -> float:
    """The radius of a turret's ring on its hull: the lowest twentieth of the distances, from the turret's axis, at which
    the model's edges cross the cut plane. The turret's wall is the closest thing to cross it; fittings and fenders cross
    farther out. `positions` are in the model's placed Blender space."""

    corners = np.asarray(positions)[np.asarray(triangles)]
    crossings = []
    for k in range(3):
        p, q = corners[:, k], corners[:, (k + 1) % 3]
        straddle = (p[:, 2] - cut_z) * (q[:, 2] - cut_z) < 0
        p, q = p[straddle], q[straddle]
        share = ((cut_z - p[:, 2]) / (q[:, 2] - p[:, 2]))[:, None]
        crossings.append((p + share * (q - p))[:, :2])
    if not sum(len(c) for c in crossings):
        raise ValueError("nothing crosses the turret's cut plane")
    distance = np.linalg.norm(np.concatenate(crossings) - np.asarray(centre, dtype=float)[:2], axis=1)
    return float(np.percentile(distance, RING_PERCENTILE))


def hull_level_pieces(piece_points, cut_z: float, top_z: float, centre: np.ndarray, radius: float, share: float = HULL_LEVEL_SHARE) -> List[int]:
    """The pieces above a turret's cut that are hull roof the cut only clipped: pieces (each an array of its vertices) that
    lie wholly within `share` of the turret's height above the cut and wholly outside the ring, so nothing of them is
    over the turret's seat. A Smart Mesh's roof plates and bolts lie a hair above the cut: carried off with the turret they
    leave a hole in the hull roof and hang in the air beside the blown-off turret. They stay on the hull."""

    reach = cut_z + share * max(top_z - cut_z, 1e-9)
    centre = np.asarray(centre, dtype=float)[:2]
    keep = []
    for k, points in enumerate(piece_points):
        points = np.asarray(points, dtype=float)
        if len(points) and float(points[:, 2].max()) <= reach and float(np.linalg.norm(points[:, :2] - centre, axis=1).min()) >= radius:
            keep.append(k)
    return keep


def turret_cut(points: np.ndarray, rule: dict) -> dict:
    """Where a tank's turret sits on its hull, from the plan-view area of its height slices.

    The hull's area is the median slice area between half of `rule.search_from` and `rule.search_from` of the height.
    A slice can start the turret when the run above it is turret-sized: its median slice and nine in ten of its slices
    cover less than `rule.area_threshold` of the hull (the first slice too), and it is at least `rule.min_height_share` of the height tall (half
    the shortest vanilla turret, so a hatch is not a turret). Of those, the turret starts where the step from the three
    slices below to the run's median is largest: the hull roof (a flat deck, so a wide slice) sits right under the turret, and
    a superstructure under the turret is a smaller step than the turret's own.
    """

    z0, height = points[:, 2].min(), np.ptp(points[:, 2])
    length = float(np.ptp(points[:, :2], axis=0).max())  # either way round: the cut is found before the front is
    edges = np.linspace(z0, z0 + height, SLICES + 1)
    shortest = int(np.ceil(rule.get("min_height_share", 0.0) * SLICES))
    areas = slice_areas(points, edges, rule.get("cell_share", 0.02) * length)
    start = max(int(rule["search_from"] * SLICES), 2)
    band = areas[max(start // 2, 1): start]
    hull = float(np.median(band[band > 0])) if (band > 0).any() else float(areas.max())
    best, cut = 0.0, None
    for k in range(start, SLICES - max(shortest, 3)):
        above = areas[k:][areas[k:] > 0]
        if len(above) < max(shortest, 3) or areas[k] <= 0:
            continue
        typical = float(np.median(above))
        # the run above must be the turret's size: its typical slice and nine in ten of its slices under the threshold
        if typical >= rule["area_threshold"] * hull or (above >= rule["area_threshold"] * hull).mean() > 0.1 or areas[k] >= rule["area_threshold"] * hull:
            continue
        step = float(areas[max(k - 3, 0): k].max()) / typical
        if step > best:  # on a tie the lower slice: the turret's bottom, not a slice inside it
            best, cut = step, k
    if cut is None:
        raise ValueError("no turret found: no slice above the hull covers less than the hull to the top")
    cut_z = float(edges[cut])
    return {"cut_z": cut_z, "hull_area": hull, "turret_area": float(np.median(areas[cut:][areas[cut:] > 0])), "step": round(best, 3)}


def barrel_cut(points: np.ndarray, cut_z: float, rule: dict) -> dict:
    """Where the barrel leaves the turret: walking back from the turret's front (-y), the first slice that is no longer
    thin (narrower and lower than `rule.width_threshold` of the turret body, and within twice the muzzle's size)."""

    turret = points[points[:, 2] >= cut_z]
    edges = np.linspace(turret[:, 1].min(), turret[:, 1].max(), 121)
    widths = _slice_widths(turret, 1, 0, edges)
    heights = _slice_widths(turret, 1, 2, edges)
    body = float(np.percentile(widths[widths > 0], 75))
    body_height = float(np.percentile(heights[heights > 0], 75))
    filled = np.nonzero(widths > 0)[0]
    if len(filled) < 3:
        raise ValueError("no barrel found: nothing reaches forward from the turret")
    muzzle_width = float(np.median(widths[filled[:3]]))
    muzzle_height = float(np.median(heights[filled[:3]]))
    # A barrel is thin against the turret (vanilla's barrels are `rule.width_share` of its width) and keeps about its
    # muzzle's size back to the mantlet (kit rule: within twice it, for a taper or a muzzle brake).
    # The height is held to the same share of the turret's larger size: the share is measured on widths, and a low turret
    # (a dome a quarter as tall as it is wide) made a round barrel as tall as it is wide read as not thin.
    tall = rule["width_threshold"] * max(body_height, body)
    thin = (widths > 0) & (widths < min(rule["width_threshold"] * body, 2 * muzzle_width)) & (heights < min(tall, 2 * muzzle_height))
    if not thin[filled[0]]:
        raise ValueError("no barrel found: the turret's front is not thin")
    cut = next((k for k in range(filled[0], len(thin)) if not thin[k] and widths[k] > 0), None)
    if cut is None or cut <= filled[0] + 1:
        raise ValueError("no barrel found: the thin run in front of the turret is too short")
    # a round turret's front is narrow too, but only for a sliver: a barrel is at least `rule.min_length_share` of
    # the turret's length (half vanilla's shortest)
    if edges[cut] - edges[filled[0]] < rule.get("min_length_share", 0.0) * (edges[-1] - edges[cut]):
        raise ValueError("no barrel found: the thin run in front of the turret is shorter than any vanilla barrel")
    cut_y = float(edges[cut])
    barrel = turret[turret[:, 1] < cut_y]
    if len(barrel) < 20:
        raise ValueError("no barrel found: the thin run in front of the turret is empty")
    near = barrel[barrel[:, 1] > cut_y - 0.1 * (cut_y - barrel[:, 1].min())]
    pivot = [float(np.median(near[:, 0])), cut_y, float(np.median(near[:, 2]))]
    muzzle = [pivot[0], float(barrel[:, 1].min()), pivot[2]]
    return {"cut_y": cut_y, "pivot": pivot, "muzzle": muzzle, "length": float(cut_y - barrel[:, 1].min()), "turret_body_width": body}


def propeller_cut(points: np.ndarray, rule: dict) -> dict:
    """Where a single-engine plane's propeller ends, walking the slices of the front `rule.search_share` of the fuselage
    from the nose.

    The blade disc is the widest slice met before the span first falls under `rule.width_threshold` of the widest so
    far (so a wing root further back, wider still, is never taken for it). Behind the disc the propeller ends at the
    cowling: the first slice no wider than the narrowest slice of the stretch behind it (plus a tenth), so a blade root
    or a spinner skirt stays with the blades and the cowling stays with the body. The hub is the middle of the blades.
    """

    y0, length = points[:, 1].min(), np.ptp(points[:, 1])
    fuselage = points[np.abs(points[:, 0] - np.median(points[:, 0])) < 0.5 * np.ptp(points[:, 0])]
    edges = np.linspace(y0, y0 + rule["search_share"] * length, 61)
    widths = _slice_widths(fuselage, 1, 0, edges, trim=0.2)
    heights = _slice_widths(fuselage, 1, 2, edges, trim=0.2)
    disc = np.maximum(widths, heights)
    peak, drop = 0, None
    for k in range(len(disc)):
        if disc[k] > disc[peak]:
            peak = k
        elif disc[peak] > 0 and 0 < disc[k] < rule["width_threshold"] * disc[peak]:
            drop = k
            break
    if drop is None or disc[peak] <= 0:
        raise ValueError("no propeller found: no blade disc ahead of the cowling")
    stretch = disc[drop: drop + max(3, len(disc) // 3)]
    floor = float(stretch[stretch > 0].min())
    end = drop + int(np.argmax((stretch > 0) & (stretch <= 1.1 * floor)))
    cut_y = float(edges[end])
    blades = points[points[:, 1] < cut_y]
    hub = [float((blades[:, 0].min() + blades[:, 0].max()) / 2), float(blades[:, 1].min()), float((blades[:, 2].min() + blades[:, 2].max()) / 2)]
    return {"cut_y": cut_y, "hub": hub, "disc_span": float(disc[peak])}


def try_propeller_cut(points: np.ndarray, rule: dict) -> Optional[dict]:
    """`propeller_cut`, or None for a plane with no blade disc at its nose: a twin-engined one carries its propellers on the wings, a
    jet or a glazed nose has none. Vanilla's planes have no propeller part at all (their only bone is `root`), so such a plane stays
    one rigid body, and the propeller bone the contract asks for sits at the nose with no vertices."""

    if not rule:  # a living flyer (`with_running_gear` on the plane kind): its head is no blade disc
        return None
    try:
        return propeller_cut(points, rule)
    except ValueError:
        return None


BARREL_SLICES = 120  # slices along a towed gun's length that gun_barrel walks
BARREL_REACH = 1.5  # kit rule: a face belongs to the barrel when its centre lies within this many barrel radii of the bore's axis
BARREL_GAP_SLICES = 2  # kit rule: the walk crosses at most this many empty slices (sparse samples on a thin barrel)


def _walk_barrel(points: np.ndarray, bins: np.ndarray, edges: np.ndarray, first: int, start: list, muzzle_size: float, growth: float):
    """`gun_barrel`'s walk from the muzzle's slice back: each slice's points near the line fitted through the slices so far,
    until a slice grows past `growth` times the barrel's size or more than `BARREL_GAP_SLICES` slices in a row are empty.
    Returns the walked slices' middles, their centres (x, z) and the slice the barrel stops at (None when it never stops)."""

    window = 2.0 * max(muzzle_size, 1e-9)
    ys: List[float] = []
    centres: List[List[float]] = []
    sizes: List[float] = []
    stop, misses = None, 0
    for k in range(first, BARREL_SLICES):
        if len(ys) >= 2:
            recent = slice(-8, None)
            fit_x = np.polyfit(ys[recent], [c[0] for c in centres[recent]], 1)
            fit_z = np.polyfit(ys[recent], [c[1] for c in centres[recent]], 1)
            middle = (edges[k] + edges[k + 1]) / 2
            predicted = [float(np.polyval(fit_x, middle)), float(np.polyval(fit_z, middle))]
        else:
            predicted = centres[-1] if centres else start
        inside = points[(bins == k) & (np.abs(points[:, 0] - predicted[0]) <= window) & (np.abs(points[:, 2] - predicted[1]) <= window)]
        if len(inside) < 3:
            misses += 1
            if misses > BARREL_GAP_SLICES:
                stop = k - misses + 1
                break
            continue
        misses = 0
        size = float(max(np.percentile(inside[:, 0], 99) - np.percentile(inside[:, 0], 1), np.percentile(inside[:, 2], 99) - np.percentile(inside[:, 2], 1)))
        typical = min(muzzle_size, float(np.median(sizes))) if len(sizes) >= 3 else muzzle_size
        if size > growth * typical:
            stop = k
            break
        ys.append(float((edges[k] + edges[k + 1]) / 2))
        centres.append([float((inside[:, 0].min() + inside[:, 0].max()) / 2), float((inside[:, 2].min() + inside[:, 2].max()) / 2)])
        sizes.append(size)
    return ys, centres, stop


def gun_barrel(points: np.ndarray, rule: dict) -> dict:
    """A towed gun's barrel, walked back from the muzzle (the front, -y) along its own axis, which may be elevated.

    The muzzle's size is the largest extent (across or up) of the three front-most slices. Each later slice looks only
    near the axis so far (a box of twice the muzzle's size round the line fitted through the slices walked), so a wheel
    or a trail beside the barrel does not count. The barrel goes on while a slice keeps within `rule.growth` times its
    size (the smaller of the muzzle's and the median so far, so a muzzle brake does not widen it) and ends where the
    cradle, the shield or the breech starts. It must be at least `rule.min_length_share` of the gun's length (half
    vanilla's shortest), and its muzzle at most `rule.max_width_share` of the gun's width (a gun whose front is a wheel or
    a shield has no barrel to find).

    Returns the cut (`pivot`, where the bore's axis meets the cradle, and `axis`, the unit bore direction toward the
    muzzle), the `muzzle` point, the `length` along the axis, the `radius` (the barrel's surface from the axis, 99th
    percentile) and `cut_y`."""

    y0, length = float(points[:, 1].min()), float(np.ptp(points[:, 1]))
    width = float(np.ptp(points[:, 0]))
    edges = np.linspace(y0, y0 + length, BARREL_SLICES + 1)
    bins = np.clip(np.digitize(points[:, 1], edges) - 1, 0, BARREL_SLICES - 1)
    filled = np.unique(bins)
    if len(filled) < 3:
        raise ValueError("no barrel found: the gun has fewer than three slices")
    front = points[np.isin(bins, filled[:3])]
    muzzle_size = float(max(np.ptp(front[:, 0]), np.ptp(front[:, 2])))
    if muzzle_size > rule["max_width_share"] * width:
        raise ValueError(f"no barrel found: the front is {muzzle_size / max(width, 1e-9):.0%} of the gun's width, wider than a barrel")
    window = 2.0 * max(muzzle_size, 1e-9)
    start = [float(np.median(front[:, 0])), float(np.median(front[:, 2]))]
    ys, centres, stop = _walk_barrel(points, bins, edges, int(filled[0]), start, muzzle_size, rule["growth"])
    if stop is None or len(ys) < 3:
        raise ValueError("no barrel found: nothing thin runs back from the front")
    cut_y = float(edges[stop])
    if cut_y - y0 < rule["min_length_share"] * length:
        raise ValueError(f"no barrel found: the thin run at the front is {(cut_y - y0) / length:.0%} of the gun's length, shorter than any vanilla barrel")
    fit_x = np.polyfit(ys, [c[0] for c in centres], 1)
    fit_z = np.polyfit(ys, [c[1] for c in centres], 1)
    axis = -np.array([fit_x[0], 1.0, fit_z[0]])
    axis /= np.linalg.norm(axis)
    line = lambda y: np.array([np.polyval(fit_x, y), y, np.polyval(fit_z, y)])
    muzzle = line(y0)
    near = points[(points[:, 1] >= y0) & (points[:, 1] <= cut_y)]
    offset = near - muzzle
    radial = np.linalg.norm(offset - np.outer(offset @ axis, axis), axis=1)
    radius = float(np.percentile(radial[radial <= window], 99)) if (radial <= window).any() else muzzle_size / 2
    # an elevated barrel's cut, square to its axis, leans back at the top: it is moved forward until it stays in front of
    # the cradle's slice across the whole barrel
    lean = radius * math.hypot(axis[0], axis[2]) / max(abs(axis[1]), 1e-6)
    pivot = line(cut_y - lean)
    return {"pivot": [float(v) for v in pivot], "axis": [float(v) for v in axis], "muzzle": [float(v) for v in muzzle],
            "length": float(np.linalg.norm(pivot - muzzle)), "radius": radius, "cut_y": float(cut_y - lean), "muzzle_size": muzzle_size,
            "elevation_degrees": round(math.degrees(math.atan2(axis[2], math.hypot(axis[0], axis[1]))), 2)}


def tube_recoil(mesh, anim, axis: Sequence[float], tube: str, carriage: str) -> np.ndarray:
    """Per frame of a vanilla towed gun's clip, how far its barrel tube (`tube`, the bone the muzzle locator rides on)
    has moved back along the barrel's axis (`axis`, Blender space, toward the muzzle) relative to the carriage
    (`carriage`): vanilla's recoil as the player sees it at the muzzle, the sleeve's slide and the tube's own together."""

    from lib import pdx_deform

    inverse = np.array([ib if abs(np.linalg.det(ib)) > 1e-9 else np.eye(4) for ib in mesh.inverse_bind])
    skinnable = type(mesh)(**{**mesh.__dict__, "inverse_bind": inverse})
    matrices = pdx_deform.skinning_matrices(skinnable, anim)
    head = bone_rest_heads(skinnable)[tube]
    t, c = mesh.bones.index(tube), mesh.bones.index(carriage)
    back = -np.asarray(axis, dtype=float)
    out = []
    for f in range(matrices.shape[0]):
        relative = np.linalg.inv(matrices[f, c]) @ matrices[f, t]
        out.append(float(to_blender(relative[:3, :3] @ head + relative[:3, 3] - head) @ back))
    return np.asarray(out)


def in_barrel(centres: np.ndarray, barrel: dict, reach: float = BARREL_REACH) -> np.ndarray:
    """Which points (face centres) lie on a towed gun's barrel (`gun_barrel`): in front of its cut, no further than
    its muzzle, and within `reach` barrel radii of the bore's axis."""

    centres = np.atleast_2d(np.asarray(centres, dtype=float))
    pivot, axis = np.asarray(barrel["pivot"], dtype=float), np.asarray(barrel["axis"], dtype=float)
    offset = centres - pivot
    along = offset @ axis
    radial = np.linalg.norm(offset - np.outer(along, axis), axis=1)
    return (along > 0) & (along <= barrel["length"] + reach * barrel["radius"]) & (radial <= reach * barrel["radius"])


def gun_wheels(points: np.ndarray, triangles: np.ndarray, rule: dict) -> List[dict]:
    """A towed gun's two road wheels (separate pieces, `running_gear` with the gun's wheel rule): the largest round piece
    on each side of the middle, left (+x) first. Fewer than two when the model has no separate wheel on a side."""

    found = running_gear(points, triangles, rule)["wheels"]
    middle = (points[:, 0].min() + points[:, 0].max()) / 2
    wheels = []
    for side in (1.0, -1.0):
        on_side = [w for w in found if np.sign(w["centre"][0] - middle) == side]
        if on_side:
            wheels.append(max(on_side, key=lambda w: w["radius"]))
    return wheels if len(wheels) == 2 else fused_gun_wheels(points, triangles) or wheels


FUSED_SLAB_SHARE = 0.15  # of the half-width: the outer slab a fused wheel's outline is read from
FUSED_RIM = (0.86, 1.04)  # the tyre lies between these shares of the radius
FUSED_GAP = 0.05  # of the radius: how far a wheel cut off one skin stands clear of the carriage
FUSED_PRESS = 0.12  # of the radius: a carriage part reaching no further than this into the drum is pressed back to the cut
FUSED_SECTORS = 11  # of twelve round the axle: how many the outer slab's tyre must reach


def _sectors(points: np.ndarray, centre: np.ndarray, radius: float) -> int:
    """How many of the twelve sectors round the axle (side view) hold a point on the tyre."""

    offset = points[:, 1:] - centre[1:]
    radial = np.linalg.norm(offset, axis=1)
    rim = offset[(radial > FUSED_RIM[0] * radius) & (radial < FUSED_RIM[1] * radius)]
    return len(set(((np.arctan2(rim[:, 1], rim[:, 0]) + np.pi) / (2 * np.pi) * 12).astype(int) % 12))


def _pieces(count: int, triangles: np.ndarray) -> np.ndarray:
    """Per vertex the number of its index-connected piece."""

    label = np.arange(count)
    while True:
        low = label[triangles].min(axis=1)
        new = label.copy()
        for k in range(3):
            np.minimum.at(new, triangles[:, k], low)
        new = new[new]
        if (new == label).all():
            return np.unique(label, return_inverse=True)[1]
        label = new


def fused_gun_wheels(points: np.ndarray, triangles: np.ndarray) -> List[dict]:
    """The two road wheels of a gun made as one closed skin (an HD model), or an empty list. On each outer side the slab's
    pieces along the gun are tried as a circle standing on the ground (a trail's spade or a shield can reach as far out).
    Find the tyre's inner edge around the whole rim. The wheel is every vertex inside that drum, so its faces come off
    along the tyre's inner edge, where the axle and the carriage meet it."""

    points = np.asarray(points, dtype=float)
    low, high = points.min(axis=0), points.max(axis=0)
    middle, half, floor, run = (low[0] + high[0]) / 2, (high[0] - low[0]) / 2, low[2], high[1] - low[1]
    wheels = []
    for side in (1.0, -1.0):
        out = side * (points[:, 0] - middle)
        slab = points[out > half * (1 - FUSED_SLAB_SHARE)]
        along = np.sort(slab[:, 1])
        cuts = [-np.inf, *((along[1:] + along[:-1]) / 2)[np.diff(along) > 0.02 * run], np.inf]
        best = None
        for start, stop in zip(cuts, cuts[1:]):
            piece = slab[(slab[:, 1] > start) & (slab[:, 1] <= stop)]
            if len(piece) < 24 or np.ptp(piece[:, 1]) < 0.08 * run:
                continue
            radius = float(np.ptp(piece[:, 1]) / 2)
            centre = np.array([0.0, piece[:, 1].min() + radius, floor + radius])
            reached = _sectors(piece, centre, radius)
            if reached >= FUSED_SECTORS and (best is None or reached > best[0]):
                best = (reached, centre, radius)
        if best is None:
            return []
        _reached, centre, radius = best
        radial = np.linalg.norm(points[:, 1:] - centre[1:], axis=1)
        # A dense brake lever or trail reaches the top of the wheel on some guns.
        # Give each sector one vote so these fixed fittings stay on the carriage.
        rim = (radial > FUSED_RIM[0] * radius) & (radial < FUSED_RIM[1] * radius) & (out > 0.35 * half)
        offsets = points[rim, 1:] - centre[1:]
        sector = ((np.arctan2(offsets[:, 1], offsets[:, 0]) + np.pi) * (6 / np.pi)).astype(int) % 12
        inner = float(np.median([out[rim][sector == i].min() for i in np.unique(sector)]))
        mask = (radial < FUSED_RIM[1] * radius) & (out >= inner - 2e-3 * run)
        # once the wheel is cut off (static_model_blender) it is a piece of its own: then only that piece, not the axle's cap beside it
        faces = np.asarray(triangles, dtype=np.int64)
        label = _pieces(len(points), faces)
        outside = np.zeros(label.max() + 1, dtype=bool)
        outside[label[~mask]] = True
        whole = mask & ~outside[label]
        vertices = np.nonzero(whole if whole.sum() >= 0.5 * mask.sum() else mask)[0]
        centre[0] = middle + side * (inner + half) / 2
        wheels.append({"centre": centre, "radius": radius, "vertices": vertices, "inner": middle + side * inner, "fused": True})
    return wheels


def rim_coverage(points: np.ndarray, centre: np.ndarray, sectors: int = 12) -> float:
    """The share of the `sectors` angular sectors round the axle (seen from the side) that the piece's outer vertices
    (beyond half its largest radius) reach: 1 for a round wheel, under a half for a coarse polygon or an arm."""

    offset = points[:, 1:] - centre[1:]
    radii = np.linalg.norm(offset, axis=1)
    outer = offset[radii > 0.5 * radii.max()] if len(radii) and radii.max() > 0 else offset
    angles = np.arctan2(outer[:, 1], outer[:, 0])
    return len(set(((angles + np.pi) / (2 * np.pi) * sectors).astype(int) % sectors)) / sectors


def half_turn_mismatch(points: np.ndarray, centre: np.ndarray, radius: float) -> float:
    """How far a piece's vertices land from its own vertices when turned half a turn about the axle (seen from the side),
    the 90th percentile as a share of its radius: 0 for a wheel with hub and spokes, large for an arm."""

    offset = points[:, 1:] - centre[1:]
    turned = -offset
    gaps = np.sqrt(((offset[:, None, :] - turned[None, :, :]) ** 2).sum(axis=2)).min(axis=1)
    return float(np.percentile(gaps, 90) / max(radius, 1e-9))


TRACK_FILL_MAX = 0.5  # kit rule: the most of its side box a track run's side view may fill


def side_fill(points: np.ndarray, triangles: np.ndarray, vertices: np.ndarray) -> float:
    """The share of a piece's side-view box (along the hull and up) that its side view covers, at 128 pixels."""

    from lib import tripo_shape

    mine = np.zeros(len(points), dtype=bool)
    mine[np.asarray(vertices, dtype=np.int64)] = True
    faces = np.asarray(triangles, dtype=np.int64)
    faces = faces[mine[faces].all(axis=1)]
    if not len(faces):
        return 0.0
    used, inverse = np.unique(faces, return_inverse=True)
    q = points[used][:, 1:]
    low, span = q.min(axis=0), np.maximum(np.ptp(q, axis=0), 1e-12)
    return float(tripo_shape.rasterize((q - low) / span, inverse.reshape(-1, 3), 128).mean())


def running_gear(points: np.ndarray, triangles: np.ndarray, rule: dict) -> dict:
    """A tank's road wheels and track runs, from its separate pieces (a Smart Mesh tank models them apart).

    Pieces are the position-welded connected shells. Of those on the outer side (centre at least `rule.x_share` of the
    half-width out) and in the lower half:
    - a track run is a piece at least `rule.track_length_share` of the hull's length long whose side view fills at most
      `TRACK_FILL_MAX` of its box (a loop, not a band with its bogies);
    - a wheel is a round piece (its length and height within `rule.round_ratio` of each other, thinner across than
      round) whose diameter lies in `rule.diameter_share` (of the hull's length), whose top stays under the track's, and
      whose vertices spread from its centre no more than vanilla's wheels' do (`rule.radius_spread`), reach round it as
      far as theirs (`rule.rim_coverage`), and look the same turned half a turn (`rule.symmetry`, `half_turn_mismatch`)
      unless the rim closes a full circle. Pieces whose centres lie within half
      a radius of each other (a tyre and its hub) are one wheel.
    Returns {"wheels": [{"centre", "radius", "vertices"}], "tracks": vertex indices}, wheels ordered front to back and
    left before right, and the vertex indices index `points`.
    """

    from lib import tripo_shape

    size = float(np.ptp(points, axis=0).max())
    welded = tripo_shape.weld(points, size * 1e-5)
    low, high = points.min(axis=0), points.max(axis=0)
    span = high - low
    centre_x = (low[0] + high[0]) / 2
    half = span[0] / 2
    pieces = []
    for shell in tripo_shape.shells(points, triangles, size * 1e-5):
        vertices = np.nonzero(np.isin(welded, shell))[0]
        q = points[vertices]
        qlo, qhi = q.min(axis=0), q.max(axis=0)
        e, c = qhi - qlo, (qlo + qhi) / 2
        if abs(c[0] - centre_x) < rule["x_share"] * half or c[2] > (low[2] + high[2]) / 2:
            continue
        pieces.append((vertices, c, e))
    # a track run is a loop: seen from the side it fills little of its box (Smart Mesh runs 0.13 to 0.21). A long piece that
    # fills it (a parts export's track band with its bogies and fender, 0.76) is no run: scrolled, its wheels would wear tread.
    tracks = [v for v, _c, e in pieces if e[1] >= rule["track_length_share"] * span[1] and side_fill(points, triangles, v) <= TRACK_FILL_MAX]
    # a wheel sits inside the track loop: its top under the track's top (with a margin)
    track_top = max((points[v][:, 2].max() for v in tracks), default=high[2]) + rule["top_margin_share"] * span[2]
    lo_d, hi_d = rule["diameter_share"]
    round_pieces = []
    for vertices, c, e in pieces:
        diameter = max(e[1], e[2])
        if e[1] >= rule["track_length_share"] * span[1]:
            continue
        if not (lo_d * span[1] <= diameter <= hi_d * span[1]):
            continue
        if not (1 / rule["round_ratio"] <= e[1] / max(e[2], 1e-9) <= rule["round_ratio"]) or e[0] > diameter:
            continue
        if c[2] + e[2] / 2 > track_top:
            continue
        # a wheel's vertices keep about one distance from its axle; a bogie bracket or a spiked arm does not
        radii = np.linalg.norm(points[vertices][:, 1:] - c[1:], axis=1)
        if radii.mean() > 0 and radii.std() / radii.mean() > rule.get("radius_spread", np.inf):
            continue
        # and it is round about its axle: its rim goes round (a coarse piece would turn like a spinning diamond), and
        # either it looks the same turned half a turn (hub and spokes, as vanilla's wheels) or its rim closes a full
        # circle (a toothed sprocket). A bogie arm does neither.
        coverage = rim_coverage(points[vertices], c)
        if coverage < rule.get("rim_coverage", 0.0):
            continue
        if coverage < 1.0 and half_turn_mismatch(points[vertices], c, diameter / 2) > rule.get("symmetry", np.inf):
            continue
        round_pieces.append([vertices, c, diameter / 2])
    wheels = []
    for vertices, c, radius in sorted(round_pieces, key=lambda p: -p[2]):
        for wheel in wheels:
            if np.linalg.norm(wheel["centre"][1:] - c[1:]) < 0.5 * wheel["radius"] and np.sign(wheel["centre"][0] - centre_x) == np.sign(c[0] - centre_x):
                wheel["vertices"] = np.concatenate([wheel["vertices"], vertices])
                break
        else:
            wheels.append({"centre": c.copy(), "radius": float(radius), "vertices": vertices})
    wheels.sort(key=lambda w: (w["centre"][1], w["centre"][0]))
    return {"wheels": wheels, "tracks": np.concatenate(tracks) if tracks else np.zeros(0, dtype=np.int64)}


def box_point(low: Sequence[float], high: Sequence[float], share: Sequence[float]) -> List[float]:
    low, high = np.asarray(low, dtype=float), np.asarray(high, dtype=float)
    return [float(v) for v in low + (high - low) * np.asarray(share, dtype=float)]


# --------------------------------------------------------------------------------------------------
# Clips: vanilla's motion, retargeted onto the model's pivots


def _quaternion_from_matrix(m: np.ndarray) -> np.ndarray:
    """(w, x, y, z) of a 3x3 rotation (orthonormalised first)."""

    u, _s, vt = np.linalg.svd(m)
    r = u @ vt
    if np.linalg.det(r) < 0:
        u[:, -1] *= -1
        r = u @ vt
    w = math.sqrt(max(0.0, 1 + r[0, 0] + r[1, 1] + r[2, 2])) / 2
    x = math.sqrt(max(0.0, 1 + r[0, 0] - r[1, 1] - r[2, 2])) / 2
    y = math.sqrt(max(0.0, 1 - r[0, 0] + r[1, 1] - r[2, 2])) / 2
    z = math.sqrt(max(0.0, 1 - r[0, 0] - r[1, 1] + r[2, 2])) / 2
    x = math.copysign(x, r[2, 1] - r[1, 2])
    y = math.copysign(y, r[0, 2] - r[2, 0])
    z = math.copysign(z, r[1, 0] - r[0, 1])
    q = np.array([w, x, y, z])
    return q / np.linalg.norm(q)


def quaternion_matrix(q: Sequence[float]) -> np.ndarray:
    w, x, y, z = np.asarray(q, dtype=float) / np.linalg.norm(q)
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def _slerp(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    if np.dot(a, b) < 0:
        b = -b
    dot = float(np.clip(np.dot(a, b), -1, 1))
    if dot > 0.9995:
        q = a + t * (b - a)
        return q / np.linalg.norm(q)
    angle = math.acos(dot)
    return (math.sin((1 - t) * angle) * a + math.sin(t * angle) * b) / math.sin(angle)


def bone_rest_heads(mesh) -> Dict[str, np.ndarray]:
    """Each bone's rest position (PDX space) from a `pdx_deform.SkinnedMesh`."""

    heads = {}
    for name, inverse in zip(mesh.bones, mesh.inverse_bind):
        world = np.linalg.inv(inverse) if abs(np.linalg.det(inverse)) > 1e-9 else np.eye(4)
        heads[name] = world[:3, 3]
    return heads


def local_motion(mesh, anim) -> Dict[str, dict]:
    """Each animated bone's motion relative to its parent's, per frame: a rotation (w, x, y, z) about the bone's
    rest position and that position's displacement, both in Blender space.

    From the skinning matrices M (bind pose to frame) of `lib.pdx_deform`: a bone's local motion is
    L = inverse(M_parent) M_bone, the pivot is the bone's rest head c, the displacement is L c - c.
    """

    from lib import pdx_deform

    inverse = np.array([ib if abs(np.linalg.det(ib)) > 1e-9 else np.eye(4) for ib in mesh.inverse_bind])
    mesh = type(mesh)(**{**mesh.__dict__, "inverse_bind": inverse})
    matrices = pdx_deform.skinning_matrices(mesh, anim)
    heads = bone_rest_heads(mesh)
    out = {}
    for index, name in enumerate(mesh.bones):
        if name not in anim.channels:
            continue
        parent = mesh.parents[index]
        frames = []
        for f in range(matrices.shape[0]):
            local = matrices[f, index] if parent < 0 else np.linalg.inv(matrices[f, parent]) @ matrices[f, index]
            local = matrix_to_blender(local)
            c = to_blender(heads[name])
            moved = local[:3, :3] @ c + local[:3, 3]
            frames.append((_quaternion_from_matrix(local[:3, :3]), moved - c))
        out[name] = {"q": np.array([q for q, _d in frames]), "d": np.array([d for _q, d in frames])}
    return out


def resample(motion: Dict[str, dict], source_fps: float, target_fps: int = HOI4_FPS, count: Optional[int] = None) -> Tuple[Dict[str, dict], int]:
    """The same motion at `target_fps`, keeping its length in seconds (rotations slerped, displacements linear).

    With `count`, the clip is stretched to exactly that many frames instead (a spin that must close a whole turn)."""

    frames = len(next(iter(motion.values()))["q"]) if motion else 1
    seconds = (frames - 1) / source_fps if frames > 1 else 0.0
    if count is None:
        count = max(int(round(seconds * target_fps)) + 1, 2)
    step = (frames - 1) / max(count - 1, 1)
    out = {}
    for name, channel in motion.items():
        qs, ds = [], []
        for k in range(count):
            t = k * step
            i = min(int(math.floor(t)), frames - 1)
            j = min(i + 1, frames - 1)
            u = t - i
            qs.append(_slerp(channel["q"][i], channel["q"][j], u))
            ds.append(channel["d"][i] * (1 - u) + channel["d"][j] * u)
        out[name] = {"q": np.array(qs), "d": np.array(ds)}
    return out, count


def rotation_angle(q: Sequence[float]) -> float:
    return math.degrees(2 * math.acos(min(1.0, abs(float(q[0]) / float(np.linalg.norm(q))))))


def smoothstep(t: float) -> float:
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


def spin_frames(seconds: float, degrees_per_frame: float, fps: int = HOI4_FPS) -> int:
    """A looping spin's frame count: about `seconds` long and a whole number of turns, so the loop does not jump."""

    per_turn = 360.0 / degrees_per_frame
    turns = max(1, round(seconds * fps / per_turn))
    return int(round(turns * per_turn)) + 1


def axis_quaternion(axis: Sequence[float], degrees: float) -> np.ndarray:
    axis = np.asarray(axis, dtype=float) / np.linalg.norm(axis)
    half = math.radians(degrees) / 2
    return np.concatenate([[math.cos(half)], math.sin(half) * axis])


LANDING_CLEARANCE_SHARE = 0.1  # of the blown-off part's own plan size (kit rule)


def landing_shift(free: np.ndarray, body: np.ndarray, clearance_share: float = LANDING_CLEARANCE_SHARE) -> np.ndarray:
    """The horizontal shift that takes a blown-off part (`free`, its points where it lands) out of the body's box,
    with a clearance of `clearance_share` of the part's plan size: a reviewer read a turret landed flush against the
    track run as lying on it.

    Nothing when their boxes (the body's grown by the clearance in plan) do not overlap. Otherwise the shorter of the
    four ways out along x or y: a turret that lands against the hull's side moves sideways off it, one that lands on its
    deck moves off the nearer end.
    """

    flo, fhi, blo, bhi = free.min(axis=0), free.max(axis=0), body.min(axis=0), body.max(axis=0)
    clearance = clearance_share * float(max(fhi[0] - flo[0], fhi[1] - flo[1]))
    blo, bhi = blo - [clearance, clearance, 0.0], bhi + [clearance, clearance, 0.0]
    if (np.minimum(fhi, bhi) - np.maximum(flo, blo) <= 0).any():
        return np.zeros(3)
    ways = [(bhi[0] - flo[0], (1, 0)), (fhi[0] - blo[0], (-1, 0)), (bhi[1] - flo[1], (0, 1)), (fhi[1] - blo[1], (0, -1))]
    distance, (dx, dy) = min(ways, key=lambda way: way[0])
    return np.array([dx * distance, dy * distance, 0.0])


def flight_progress(centres: np.ndarray) -> np.ndarray:
    """How far along its flight a part is in each frame (0 at the start, 1 where it lands), by distance from the start."""

    travel = np.linalg.norm(centres - centres[0], axis=1)
    total = float(np.linalg.norm(centres[-1] - centres[0]))
    return np.clip(travel / total, 0.0, 1.0) if total > 1e-9 else np.zeros(len(centres))


def upright_turn(world: np.ndarray) -> np.ndarray:
    """The rotation (3x3) that takes a part's rest up axis, as `world` (4x4) carries it, back to world up: the
    smallest turn that sets a blown-off turret down on its flat base."""

    up = world[:3, :3] @ np.array([0.0, 0.0, 1.0])
    up = up / np.linalg.norm(up)
    target = np.array([0.0, 0.0, 1.0])
    axis = np.cross(up, target)
    sine, cosine = float(np.linalg.norm(axis)), float(np.dot(up, target))
    if sine < 1e-9:
        if cosine > 0:
            return np.eye(3)
        axis = np.cross(up, [1.0, 0.0, 0.0])
        axis = axis if np.linalg.norm(axis) > 1e-6 else np.cross(up, [0.0, 1.0, 0.0])
        return quaternion_matrix(axis_quaternion(axis / np.linalg.norm(axis), 180.0))
    angle = math.degrees(math.atan2(sine, cosine))
    return quaternion_matrix(axis_quaternion(axis / sine, angle))


def ground_lift(lowest, sink: float = 0.0) -> np.ndarray:
    """Per frame, how far to lift a model whose lowest point goes below the ground (by more than `sink`)."""

    return np.maximum(0.0, -(np.asarray(lowest, dtype=float) + sink))


CARRIAGE_LIFT_MARGIN = 0.9  # kit rule: a towed gun's carriage pitch is scaled to this share of STATIC-WHEEL-GROUND's limit


def _carriage_wheel_lift(qs, ds, pivot: np.ndarray, wheels: np.ndarray, body: np.ndarray, share: float) -> float:
    """The most the wheels' lowest point leaves the ground in a clip whose carriage turns by `share` of its channel's
    turns (quaternions `qs`, w first, about `pivot`) and moves by its `ds`, after the whole gun is lifted out of the ground
    as the route lifts it (`ground_lift` on the lowest point of `body`)."""

    rest_low = float(wheels[:, 2].min())
    identity = np.array([1.0, 0.0, 0.0, 0.0])
    worst = 0.0
    for q, d in zip(qs, ds):
        turn = quaternion_matrix(_slerp(identity, np.asarray(q, dtype=float), share))
        place = lambda points, turn=turn, d=d: (points - pivot) @ turn.T + pivot + np.asarray(d, dtype=float)
        lift = max(0.0, -float(place(body)[:, 2].min()))
        worst = max(worst, abs(float(place(wheels)[:, 2].min()) + lift - rest_low))
    return worst


def tow_pitch(carriage, wheels, centre, radius, worlds, body_bone, axle_bone):
    """Pitch a towed gun about its moving axle until the rear spades clear the road.

    The stock carriage rocks about the trail end in both idle and travel. That leaves
    a long split trail dragging along the road. One pitch across the move retains the
    original suspension and closes the loop. Ignore carriages without a long trail.
    """
    centre = np.asarray(centre)
    arm = np.max(carriage[:, 1]) - centre[1]
    if arm < 1.5 * radius:
        return 0.0
    spades = carriage[(carriage[:, 1] > centre[1] + 0.68 * arm) & (carriage[:, 2] < centre[2])]
    if not len(spades):
        return 0.0
    pitch = 0.0
    for world in worlds:
        pivot = _apply(world[axle_bone], centre[None])[0]
        floor = _apply(world[axle_bone], wheels)[:, 2].min()
        trailing = _apply(world[body_bone], spades) - pivot
        y, z = trailing[:, 1], trailing[:, 2]
        target = floor + 0.32 * radius - pivot[2]
        needed = np.arcsin(np.clip(target / np.hypot(y, z), -1, 1)) - np.arctan2(z, y)
        pitch = max(pitch, float(needed.max()))
    if pitch > math.radians(18):
        raise ValueError("Check the trail length, wheel centres and gun facing. The spades require over 18 degrees of towing pitch.")
    return pitch


def carriage_pitch_share(qs, ds, pivot: Sequence[float], wheels: np.ndarray, body: np.ndarray, limit: float) -> float:
    """The share of vanilla's carriage turn (its orient_base channel, `qs` and `ds`, about `pivot`) a towed gun plays, so
    its wheels leave the ground by at most `limit` (`CARRIAGE_LIFT_MARGIN` of STATIC-WHEEL-GROUND's limit). Vanilla's
    gun rocks about a point near its trail's end: a model whose trail is longer for its height (the lever from that point
    to the axle) lifts its wheels further by the same turn. 1.0 when vanilla's full turn stays within the limit."""

    pivot = np.asarray(pivot, dtype=float)
    wheels, body = np.asarray(wheels, dtype=float), np.asarray(body, dtype=float)
    if _carriage_wheel_lift(qs, ds, pivot, wheels, body, 1.0) <= limit:
        return 1.0
    low, high = 0.0, 1.0
    for _ in range(20):
        middle = (low + high) / 2
        if _carriage_wheel_lift(qs, ds, pivot, wheels, body, middle) <= limit:
            low = middle
        else:
            high = middle
    return low


FLIGHT_EASE_FRAMES = 4  # a flight lift grows and fades over this many frames each side


def flight_clearance(free_frames: Sequence[np.ndarray], body_frames: Sequence[np.ndarray], flying: Sequence[bool],
                     margin: float = 0.0, ease: int = FLIGHT_EASE_FRAMES) -> np.ndarray:
    """Per frame of a death, how far to lift a part blown off the body (a tank's turret, its points each frame) so it
    passes over the body (its points each frame): while the part's plan box overlaps the body's, its lowest point stays
    above the highest body point near it, plus `margin`.
    The lift is eased in and out over `ease` frames each side, so the flight bends over the hull instead of jumping. A
    part already clear (beside the body, or above it) gets none, and so does a frame before the part leaves (`flying`
    false), where it still sits in its mount. On the M2A4 sized to the US tank's footprint the
    turret, turning upright on its way off, passed through the hull roof in frame 30 (STATIC-PART-CLIP, 35 edges)."""

    need = np.zeros(len(free_frames))
    for f, (free, body) in enumerate(zip(free_frames, body_frames)):
        free, body = np.asarray(free, float), np.asarray(body, float)
        if not flying[f] or not len(free) or not len(body):
            continue
        low, high = free[:, :2].min(axis=0), free[:, :2].max(axis=0)
        body_low, body_high = body[:, :2].min(axis=0), body[:, :2].max(axis=0)
        if np.any(high < body_low) or np.any(low > body_high):
            continue  # beside the body, not over it
        # a coarse roof has few vertices: the body's points near the part (its box grown by a quarter of the body's
        # plan) give the height, or the body's top when none is near
        reach = 0.25 * float(np.max(body_high - body_low))
        near = body[np.all(body[:, :2] >= low - reach, axis=1) & np.all(body[:, :2] <= high + reach, axis=1)]
        top = float((near if len(near) else body)[:, 2].max())
        need[f] = max(0.0, top + margin - float(free[:, 2].min()))
    lifts = need.copy()
    for f in np.nonzero(need > 0)[0]:
        for k in range(1, ease + 1):
            share = 1.0 - k / (ease + 1)
            for g in (f - k, f + k):
                if 0 <= g < len(lifts):
                    lifts[g] = max(lifts[g], need[f] * share)
    return np.where(np.asarray(flying, dtype=bool), lifts, 0.0)


# --------------------------------------------------------------------------------------------------
# Scrolling tracks: vanilla's tanks draw their track runs with `PdxMeshAdvancedAnim` on a small tread texture whose
# v runs along the hull, and the entity's `texture_anim_speed` scrolls it


def ground_tank(worlds, tracks, moving):
    """Keep the contact patch planted even when the stock hull suspension moves a fused track."""
    points = np.vstack(list(tracks.values()))
    height = np.ptp(points[:, 2])
    supports = {b: p[p[:, 2] <= points[:, 2].min() + 0.02 * height] for b, p in tracks.items()}
    lifts = []
    for world in worlds:
        if moving:
            # Soften roll and pitch, preserving heading and all relative motion.
            # Otherwise grounding the low side lifts the far track clear of the road.
            bone = max(supports, key=lambda b: len(supports[b]))
            up = world[bone][:3, 2]
            angle = math.acos(np.clip(up[2], -1, 1))
            if angle > 1e-6:
                axis = np.cross(up, [0., 0., 1.])
                axis /= np.linalg.norm(axis)
                half = angle * 0.42
                turn = quaternion_matrix(np.r_[math.cos(half), axis * math.sin(half)])
                for matrix in world.values():
                    matrix[:3] = turn @ matrix[:3]
        lowest = min(float(_apply(world[b], p)[:, 2].min()) for b, p in tracks.items())
        for matrix in world.values():
            matrix[2, 3] -= lowest
        lifts.append(-lowest)
    return np.asarray(lifts)


def fused_tread_faces(points: np.ndarray, triangles: np.ndarray) -> list:
    """Find the exposed tread on a welded hull. Leave the wheel faces, deck and guards on their atlas.

    Two long continuous strips at ground level identify the run widths. On each side project
    the lower flank into the YZ plane and follow its outer envelope from the front idler to
    the rear sprocket, omitting the top (usually covered by a fender). Both sides must fit.
    """
    samples = surface_samples(points, triangles)
    low, high = samples.min(axis=0), samples.max(axis=0)
    width, length, height = high - low
    middle = (low[0] + high[0]) / 2
    base = samples[samples[:, 2] < low[2] + 0.008 * height]
    if not len(base) or np.mean(np.abs(base[:, 0] - middle) < 0.12 * width) > 0.02:
        return []
    runs = []
    for sign in (-1, 1):
        x = sign * (base[:, 0] - middle)
        floor = base[x > 0]
        if len(floor) < 30 or np.ptp(floor[:, 1]) < 0.40 * length or np.max(np.diff(np.sort(floor[:, 1]))) > 0.08 * length:
            return []
        inner, outer = np.percentile(x[x > 0], [1, 99])
        breadth = outer - inner
        if inner < 0.15 * width or not 0.06 * width < breadth < 0.32 * width:
            return []
        side = sign * (points[:, 0] - middle)
        strip = (side > inner - 0.10 * breadth) & (side < outer + 0.10 * breadth) & (points[:, 2] < low[2] + 0.43 * height)
        yz = points[strip, 1:]
        hull = _hull_2d(yz)
        if len(hull) < 6:
            return []
        edge = np.roll(hull, -1, axis=0) - hull
        normal = np.stack([edge[:, 1], -edge[:, 0]], axis=1)
        normal /= np.linalg.norm(normal, axis=1, keepdims=True)
        exposed = normal[:, 1] < 0.65
        if not exposed.any():
            return []
        # Distance to a supporting line of the tread. A tyre or hub further in stays still.
        n = normal[exposed]
        depth = (hull[exposed] * n).sum(axis=1) - yz @ n.T
        # Include the plate edges visible in profile. The outer fifth of a run's
        # breadth reaches their full depth, short of the wheels and suspension.
        strip[strip] = depth.min(axis=1) < 0.20 * breadth
        faces = np.flatnonzero(strip[triangles].all(axis=1))
        if not len(faces) or np.ptp(points[triangles[faces], 1]) < 0.6 * length:
            return []
        runs.extend(faces.tolist())
    return runs


def track_uvs(points: np.ndarray, v_per_length: float, v_sign: float = 1.0) -> np.ndarray:
    """(u, v) of track-run vertices (Blender space): u across the run (its x span mapped onto 0.03 to 0.97, as
    vanilla's track UVs), v along the hull (y times `v_per_length`, growing toward the rear when `v_sign` is 1, as
    vanilla's do), so the tread tiles along the run and the shader's scroll moves it along the hull."""

    points = np.asarray(points, dtype=float)
    x = np.abs(points[:, 0] - (points[:, 0].min() + points[:, 0].max()) / 2) if np.ptp(points[:, 0]) > 0 else np.zeros(len(points))
    # each side's run maps its own width: |x| from the inner to the outer edge of the runs
    inner, outer = x.min(), x.max()
    u = 0.03 + 0.94 * (x - inner) / max(outer - inner, 1e-9)
    v = v_sign * v_per_length * (points[:, 1] - points[:, 1].min())
    return np.stack([u, v], axis=1)


def _hull_2d(points: np.ndarray) -> np.ndarray:
    """The convex hull of 2D points, counter-clockwise (Andrew's monotone chain)."""

    pts = sorted(set(map(tuple, np.round(np.asarray(points, dtype=float), 9))))
    if len(pts) < 3:
        return np.asarray(pts, dtype=float)

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return np.asarray(lower[:-1] + upper[:-1], dtype=float)


def loop_positions(points: np.ndarray) -> Tuple[np.ndarray, float]:
    """How far round a track loop (seen from the side, y and z) each point lies, and the loop's length.

    The loop is the convex outline of the run's side view. Each point takes the place of its nearest point on that
    outline, measured from the front end of the ground run and growing toward the rear along it (vanilla's v grows
    toward the rear on the ground run), so it goes up the rear wrap, forward along the top run and down the front wrap.
    """

    side = np.asarray(points, dtype=float)[:, 1:3]
    hull = _hull_2d(side)
    if len(hull) < 3:
        return side[:, 0] - side[:, 0].min(), float(np.ptp(side[:, 0]))
    # counter-clockwise seen with y right and z up runs rearward (+y) along the bottom: start at the bottom's front end
    low = side[:, 1].min() + 0.02 * np.ptp(side[:, 1])
    bottom = np.nonzero(hull[:, 1] <= low)[0]
    start = int(bottom[np.argmin(hull[bottom, 0])]) if len(bottom) else int(np.argmin(hull[:, 1]))
    hull = np.roll(hull, -start, axis=0)
    ends = np.roll(hull, -1, axis=0)
    lengths = np.linalg.norm(ends - hull, axis=1)
    offsets = np.concatenate([[0.0], np.cumsum(lengths)[:-1]])
    total = float(lengths.sum())
    best = np.full(len(side), np.inf)
    place = np.zeros(len(side))
    for a, b, length, offset in zip(hull, ends, lengths, offsets):
        if length <= 0:
            continue
        t = np.clip(((side - a) @ (b - a)) / (length * length), 0.0, 1.0)
        distance = np.linalg.norm(side - (a + t[:, None] * (b - a)), axis=1)
        closer = distance < best
        best[closer] = distance[closer]
        place[closer] = offset + t[closer] * length
    return place, total


def track_face_uvs(points: np.ndarray, faces: Sequence[Sequence[int]], v_per_length: float, v_sign: float = 1.0) -> List[np.ndarray]:
    """Each face's corner UVs on a tank's track runs (Blender space points, faces as indices into them).

    u runs across the run as `track_uvs`. v runs round the loop each side's run makes (`loop_positions`), at the
    density vanilla's ground run has, rounded to a whole number of tread tiles a loop so the seam does not jump. A
    reviewer saw a loop's curved ends as see-through when v ran along the hull: a near-upright face at the end got one
    texel row of the tread stretched over it. A face across the seam takes the next tile, so it does not smear the
    whole loop's tread over itself.
    """

    points = np.asarray(points, dtype=float)
    uv = track_uvs(points, v_per_length, v_sign)
    middle = (points[:, 0].min() + points[:, 0].max()) / 2
    v = np.zeros(len(points))
    period = np.zeros(len(points))
    for side in (points[:, 0] < middle, points[:, 0] >= middle):
        if side.sum() < 3:
            continue
        place, total = loop_positions(points[side])
        tiles = max(1, int(round(total * v_per_length)))
        v[side] = v_sign * place * tiles / max(total, 1e-9)
        period[side] = tiles
    out = []
    for face in faces:
        corners = np.array([[uv[i, 0], v[i]] for i in face])
        first = corners[0, 1]
        for k in range(1, len(corners)):
            p = period[face[k]]
            if p > 0 and abs(corners[k, 1] - first) > p / 2:
                corners[k, 1] -= p * np.sign(corners[k, 1] - first)
        out.append(corners)
    return out


# --------------------------------------------------------------------------------------------------
# Surface cleanup before export: needle slivers, loose open flakes and flat one-sided cards (kit rules, each measured on
# the Smart Mesh light tank tank_sm4; every share is of the model's size, its largest side)

NEEDLE_ASPECT = 20.0  # longest edge over the height on it: a needle
NEEDLE_PROTRUSION = 0.5  # its tip stands off the rest of the surface by half its length or more
FLAKE_SIZE_SHARE = 0.05  # a loose open piece no larger than this
FLAKE_THICKNESS_SHARE = 0.01  # and no thicker than this
FLAKE_OPEN_SHARE = 0.5  # with at least half of its edges open
CARD_FLATNESS = 0.02  # an open piece whose thickness is under this share of its own largest side is a flat card
CARD_MIN_SHARE = 0.05  # and at least this large (a smaller one is a flake)
CARD_THICKNESS_SHARE = 0.01  # a card is given this thickness
CARD_SIDE_SHARE = 0.25  # but at most this share of its own smallest side
CARD_CONTACT_SHARE = 0.2  # a piece nearer the sheet than this share of the thickness already rests against it
CARD_GAP_USE = 0.8  # each side grows into at most this share of the gap to the nearest other piece


def _edge_faces(triangles: np.ndarray) -> Dict[Tuple[int, int], List[int]]:
    faces: Dict[Tuple[int, int], List[int]] = {}
    for index, triangle in enumerate(np.asarray(triangles)):
        for k in range(3):
            a, b = int(triangle[k]), int(triangle[(k + 1) % 3])
            faces.setdefault((min(a, b), max(a, b)), []).append(index)
    return faces


def open_edge_count(triangles: np.ndarray) -> int:
    """Edges used by one triangle only (the cyan open edges of the diagnostics), on welded vertex indices."""

    return sum(1 for faces in _edge_faces(triangles).values() if len(faces) == 1)


LINING_DEGREES = 15.0  # a lined sheet takes the joined faces this close to its rim face's facing (the vehicle sheets' angle)


def long_rim_faces(points: np.ndarray, triangles: np.ndarray, limit: float, degrees: float = LINING_DEGREES) -> Tuple[List[int], List[int], int]:
    """The faces on open rims longer than `limit` edges, counted as UNIT-HOLE counts them (open edges joined through
    their vertices, coincident vertices welded): (the faces that own such an open edge, the joined faces that lie
    within `degrees` of one of them and complete its sheet, the longest open rim's edges).

    A one-sided sheet whose rim is that long (a cog's deck panels and aftercastle planking, which a Smart Mesh lays
    against the hull without sharing an edge) shows the water through it from behind, because the game culls back faces.
    The route gives these faces a back side."""

    points, triangles = np.asarray(points, dtype=float), np.asarray(triangles, dtype=np.int64)
    if not len(triangles):
        return [], [], 0
    step = max(float(np.ptp(points, axis=0).max()), 1e-9) * 1e-5
    _unique, canon = np.unique(np.round(points / step).astype(np.int64), axis=0, return_inverse=True)
    welded = canon.ravel()[triangles]
    edges = {key: faces for key, faces in _edge_faces(welded).items() if key[0] != key[1]}
    open_edges = [key for key, faces in edges.items() if len(faces) == 1]
    parent: Dict[int, int] = {}

    def find(a: int) -> int:
        while parent.setdefault(a, a) != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for a, b in open_edges:
        parent[find(a)] = find(b)
    rims: Dict[int, list] = {}
    for key in open_edges:
        rims.setdefault(find(key[0]), []).append(key)
    longest = max((len(rim) for rim in rims.values()), default=0)
    rim_faces = sorted({edges[key][0] for rim in rims.values() if len(rim) > limit for key in rim})
    if not rim_faces:
        return [], [], longest
    corners = points[triangles]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1)[:, None], 1e-30)
    neighbours: Dict[int, set] = {}
    for faces in edges.values():
        if len(faces) == 2:
            neighbours.setdefault(faces[0], set()).add(faces[1])
            neighbours.setdefault(faces[1], set()).add(faces[0])
    cosine = math.cos(math.radians(degrees))
    taken = set(rim_faces)
    sheet: List[int] = []
    for seed in rim_faces:
        queue = [seed]
        while queue:
            face = queue.pop()
            for other in neighbours.get(face, ()):
                if other not in taken and float(normals[other] @ normals[seed]) >= cosine:
                    taken.add(other)
                    sheet.append(other)
                    queue.append(other)
    return rim_faces, sorted(sheet), longest


def triangle_pieces(triangles: np.ndarray) -> np.ndarray:
    """For each triangle the index of its piece (triangles joined through shared vertices)."""

    triangles = np.asarray(triangles, dtype=np.int64)
    parent = np.arange(int(triangles.max()) + 1 if len(triangles) else 0)

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b, c in triangles:
        ra = find(a)
        for other in (b, c):
            ro = find(other)
            if ro != ra:
                parent[ro] = ra
    roots = np.array([find(int(t[0])) for t in triangles], dtype=np.int64)
    _unique, labels = np.unique(roots, return_inverse=True)
    return labels.ravel()


def _nearest(queries: np.ndarray, points: np.ndarray, chunk: int = 256) -> np.ndarray:
    """The distance from each query point to the nearest of `points` (numpy only: Blender's Python has no SciPy)."""

    out = np.full(len(queries), np.inf)
    if not len(points):
        return out
    for start in range(0, len(queries), chunk):
        block = queries[start: start + chunk]
        out[start: start + chunk] = np.sqrt(((block[:, None, :] - points[None, :, :]) ** 2).sum(axis=2)).min(axis=1)
    return out


def _surface_points(points: np.ndarray, triangles: np.ndarray, per_triangle: int = 6) -> np.ndarray:
    """A few points on every triangle (its corners, edge middles and centre), so a small triangle is not missed."""

    a, b, c = (points[triangles[:, k]] for k in range(3))
    samples = [a, b, c, (a + b) / 2, (b + c) / 2, (c + a) / 2, (a + b + c) / 3][: max(per_triangle, 1) + 1]
    return np.concatenate(samples)


# A generated ship's rigging defects (ships only). All shares are of the model's longest side.
ROPE_WIDTH = 0.005    # a face no wider than this is part of a thin strand (a rope tube)
STRAND_SPAN = 0.08    # a strand with a smaller box diagonal is a fitting, not a rope
LOOSE_OUTSIDE = 0.04  # a strand that swings this far outside the outline of everything else
LOOSE_TOUCH = 0.006   # a small fitting this near to a piece that is kept hangs on it
LOOSE_BOW = 0.01      # and bends this far off its own straight axis holds nothing: a loose loop
WEB_LENGTH = 0.25     # a face of a rope at least this long
WEB_WIDTH = 5.0       # and this many times wider than the rope's other faces
WEB_CLEAR = 0.0125    # hanging this far clear of the solid parts is a web the generator stretched along the rope
SLACK_BOW = 0.15      # a rope that leaves the line between its ends by this share of that line's length
SLACK_DEPTH = 0.013   # and by at least this much of the model
SLACK_DROP = 0.05     # and hangs below that line by this share of its length
SLACK_CLEAR = 0.02    # with the bowed part this far from every solid part is a slack bight: it holds nothing


def _outline_support(points: np.ndarray, count: int = 4000) -> Tuple[np.ndarray, np.ndarray]:
    """`count` directions spread over the sphere and how far the points reach along each (their convex outline)."""

    k = np.arange(count) + 0.5
    z = 1.0 - 2.0 * k / count
    turn = math.pi * (1.0 + 5.0 ** 0.5) * k
    ring = np.sqrt(1.0 - z * z)
    directions = np.stack([ring * np.cos(turn), ring * np.sin(turn), z], axis=1)
    reach = np.full(count, -np.inf)
    for start in range(0, len(points), 4096):
        reach = np.maximum(reach, (points[start: start + 4096] @ directions.T).max(axis=0))
    return directions, reach


def _grid_points(points: np.ndarray, triangles: np.ndarray, spacing: float) -> np.ndarray:
    """Points on every triangle no farther than about `spacing` apart."""

    out = []
    for a, b, c in points[triangles]:
        steps = max(1, int(math.ceil(max(np.linalg.norm(b - a), np.linalg.norm(c - a), np.linalg.norm(c - b)) / spacing)))
        i, j = np.meshgrid(np.arange(steps + 1), np.arange(steps + 1), indexing="ij")
        inside = (i + j) <= steps
        u, v = i[inside] / steps, j[inside] / steps
        out.append(a + (b - a) * u[:, None] + (c - a) * v[:, None])
    if not out:
        return np.zeros((0, 3))
    cells = np.concatenate(out)
    _unique, first = np.unique(np.round(cells / (spacing / 2)).astype(np.int64), axis=0, return_index=True)
    return cells[first]


def _tube_ends(points: np.ndarray, welded: np.ndarray, triangles: np.ndarray, faces: np.ndarray) -> Tuple[np.ndarray, np.ndarray, float]:
    """The two ends of a rope piece (the pair of its points farthest apart along its edges) and its longest side branch:
    how much further the way from one end to the other gets by going through some third point, halved."""

    position, adjacent = {}, {}
    for f in faces:
        for k in range(3):
            a, b = int(welded[f][k]), int(welded[f][(k + 1) % 3])
            position[a], position[b] = points[triangles[f][k]], points[triangles[f][(k + 1) % 3]]
            length = float(np.linalg.norm(position[a] - position[b]))
            adjacent.setdefault(a, {})[b] = length
            adjacent.setdefault(b, {})[a] = length

    def farthest(start):
        reached, queue = {start: 0.0}, [(0.0, start)]
        while queue:
            travelled, here = heapq.heappop(queue)
            if travelled > reached[here]:
                continue
            for there, length in adjacent[here].items():
                if travelled + length < reached.get(there, math.inf):
                    reached[there] = travelled + length
                    heapq.heappush(queue, (travelled + length, there))
        return reached

    first = farthest(next(iter(adjacent)))
    first = max(first, key=first.get)
    forward = farthest(first)
    last = max(forward, key=forward.get)
    back = farthest(last)
    branch = max((forward[p] + back.get(p, 0.0) - forward[last]) / 2 for p in forward)
    return position[first], position[last], float(branch)


def _floating_fittings(points, triangles, pieces, in_strand, size):
    """Find small fittings outside the hull that touch no retained piece."""
    small = np.array([np.linalg.norm(np.ptp(points[triangles[pieces == k].ravel()], axis=0)) < STRAND_SPAN * size
                      for k in range(int(pieces.max()) + 1)])
    floating = np.zeros(len(triangles), dtype=bool)
    large = ~in_strand & ~small[pieces]
    if large.any():
        body = points[np.unique(triangles[large])]
        low, high = body.min(axis=0) - LOOSE_OUTSIDE * size, body.max(axis=0) + LOOSE_OUTSIDE * size
        for k in np.flatnonzero(small):
            faces = np.flatnonzero((pieces == k) & ~in_strand)
            own = points[np.unique(triangles[faces])]
            if len(faces) and bool(np.any(np.all(own < low, axis=0) | np.all(own > high, axis=0))):
                floating[faces] = True
        # what touches a kept piece hangs on it, piece by piece out from the hull: an oar's blade on its shaft
        waiting = [int(k) for k in np.unique(pieces[floating])]
        spacing = LOOSE_TOUCH * size
        kept = _grid_points(points, triangles[~floating], spacing) if waiting else np.zeros((0, 3))
        while waiting and len(kept):
            held = []
            for k in waiting:
                own = _grid_points(points, triangles[pieces == k], spacing)
                near = kept[np.all((kept >= own.min(axis=0) - spacing) & (kept <= own.max(axis=0) + spacing), axis=1)]
                if len(near) and any(float(np.min(np.linalg.norm(near - q, axis=1))) <= spacing for q in own):
                    held.append((k, own))
            if not held:
                break
            for k, _own in held:
                floating[pieces == k] = False
                waiting.remove(k)
            kept = np.vstack([own for _k, own in held])
    return floating


def rigging_defects(points: np.ndarray, triangles: np.ndarray) -> Tuple[List[int], List[int], int]:
    """A generated sailing ship's rigging defects: (the faces of its loose rope loops, the faces of its webs, the loops).
    The points are z-up.

    The ship's outline is the convex outline of everything but its strands and any small fitting that floats wholly outside
    the box of the larger pieces (hull, spars, sails): that fitting is cut too, with the loops,
    unless it touches a piece that stays (an oar's blade on its shaft). A loose loop is a strand of thin faces that swings out past the
    outline and is bent: rigging that holds something runs within that outline (stays, shrouds, taut sheets) or straight to its end
    (a bowsprit stay, a yard). A slack bight is a loose loop too, inside the outline or out: a single rope (no side
    branch) that leaves the line between its own ends in a deep curve, hangs below it, and bows through free air. A web is one very long, much wider face stretched between a rope's strands in free air (a
    cream strip along a stay once textured). Coincident points are welded; the faces are indices into `triangles`."""

    points, triangles = np.asarray(points, dtype=float), np.asarray(triangles, dtype=np.int64)
    if not len(triangles):
        return [], [], 0
    size = float(np.ptp(points, axis=0).max())
    _unique, canon = np.unique(np.round(points / (size * 1e-5)).astype(np.int64), axis=0, return_inverse=True)
    welded = canon.ravel()[triangles]
    a, b, c = (points[triangles[:, k]] for k in range(3))
    longest = np.maximum.reduce([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1), np.linalg.norm(a - c, axis=1)])
    width = np.linalg.norm(np.cross(b - a, c - a), axis=1) / np.maximum(longest, 1e-12)
    thin = np.flatnonzero(width <= ROPE_WIDTH * size)

    # the strands: thin faces joined through shared edges
    parent = {int(f): int(f) for f in thin}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for faces in _edge_faces(welded[thin]).values():
        for other in faces[1:]:
            parent[find(int(thin[other]))] = find(int(thin[faces[0]]))
    groups: Dict[int, List[int]] = {}
    for f in thin:
        groups.setdefault(find(int(f)), []).append(int(f))
    strands = [faces for faces in groups.values()
               if np.linalg.norm(np.ptp(points[triangles[faces].ravel()], axis=0)) >= STRAND_SPAN * size]

    loops: List[int] = []
    count = 0
    pieces = triangle_pieces(welded)
    in_strand = np.zeros(len(triangles), dtype=bool)
    for faces in strands:
        in_strand[faces] = True
    floating = _floating_fittings(points, triangles, pieces, in_strand, size)
    loops.extend(np.flatnonzero(floating).tolist())
    rest = points[np.unique(triangles[~in_strand & ~floating])]
    if strands and len(rest):
        directions, reach = _outline_support(rest)
        for faces in strands:
            own = points[np.unique(triangles[faces])]
            outside = float((own @ directions.T - reach).max())
            if outside <= LOOSE_OUTSIDE * size:
                continue
            centred = own - own.mean(axis=0)
            axis = np.linalg.svd(centred, full_matrices=False)[2][0]
            if float(np.linalg.norm(centred - np.outer(centred @ axis, axis), axis=1).max()) > LOOSE_BOW * size:
                loops.extend(faces)
                count += 1

    median = np.array([float(np.median(width[pieces == k])) for k in range(int(pieces.max()) + 1)])
    rope = median[pieces] <= ROPE_WIDTH * size
    solid = _grid_points(points, triangles[~rope], WEB_CLEAR * size) if (~rope).any() else np.zeros((0, 3))

    # the slack bights: rope pieces hanging in a deep curve through free air
    cut = set(loops)
    for k in np.flatnonzero(median <= ROPE_WIDTH * size):
        faces = np.flatnonzero(pieces == k)
        own = points[np.unique(triangles[faces])]
        if not len(solid) or cut & set(faces.tolist()) or np.linalg.norm(np.ptp(own, axis=0)) < STRAND_SPAN * size:
            continue
        if np.percentile(width[faces], 95) > ROPE_WIDTH * size:  # a finely cut sail has narrow faces and wide ones
            continue
        start, end, branch = _tube_ends(points, welded, triangles, faces)
        chord = float(np.linalg.norm(end - start))
        if chord <= 0 or branch > STRAND_SPAN * size:  # one rope, not several shrouds joined at the masthead
            continue
        along = (end - start) / chord
        off = own - start - np.outer(np.clip((own - start) @ along, 0.0, chord), along)
        away = np.linalg.norm(off, axis=1)
        bow = float(away.max())
        if bow < max(SLACK_BOW * chord, SLACK_DEPTH * size) or float((-off[:, 2]).max()) < SLACK_DROP * chord:
            continue
        if float(np.median(_nearest(own[away > 0.6 * bow], solid, chunk=64))) > SLACK_CLEAR * size:
            loops.extend(faces.tolist())
            count += 1

    # the webs: in a piece that is mostly rope, a long wide face away from every piece that is not rope
    wanted = np.flatnonzero(rope & (longest > WEB_LENGTH * size) & (width > WEB_WIDTH * median[pieces]))
    webs: List[int] = []
    if len(wanted):
        for f in wanted:
            corners = points[triangles[f]]
            probes = np.array([corners.mean(axis=0)] + [(corners[k] + corners[(k + 1) % 3]) / 2 for k in range(3)])
            if float(np.median(_nearest(probes, solid, chunk=4))) > WEB_CLEAR * size:
                webs.append(int(f))
    return sorted(set(loops)), webs, count


def _ray_hits(corners: np.ndarray, origin: np.ndarray, direction: np.ndarray, skip: int, eps: float) -> bool:
    """Whether the ray from `origin` along `direction` meets any triangle (`corners`, n x 3 x 3) other than `skip` farther than `eps`
    (Moller-Trumbore, numpy)."""

    a, b, c = corners[:, 0], corners[:, 1], corners[:, 2]
    e1, e2 = b - a, c - a
    h = np.cross(direction, e2)
    det = (e1 * h).sum(axis=1)
    ok = np.abs(det) > 1e-14
    inv = 1.0 / np.where(ok, det, 1.0)
    s = origin - a
    u = (s * h).sum(axis=1) * inv
    q = np.cross(s, e1)
    v = (q @ direction) * inv
    t = (e2 * q).sum(axis=1) * inv
    hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > eps)
    hit[skip] = False
    return bool(hit.any())


WALL_SHARE = 0.001  # of the model's surface: a triangle is a wall (not a speck) when its area is at least this share


def inside_out_walls(points: np.ndarray, triangles: np.ndarray, share: float = WALL_SHARE) -> List[int]:
    """Triangles of a wall that faces into the model: nothing stands behind its back, so seen from outside it is culled and the
    inside shows through, while its front looks into the model's own surface. A ray from its centre along its normal
    meets the model, and one along the reverse normal escapes. (A roof or hull side is the other way round, and a thin
    one-sided plate such as a fender lets both rays escape: neither is listed.) A Smart Mesh tank's lower rear plate came
    out this way: the rear showed the hull's floor, pale like a roof, through it."""

    points = np.asarray(points, dtype=float)
    triangles = np.asarray(triangles, dtype=np.int64)
    corners = points[triangles]
    cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    area = np.linalg.norm(cross, axis=1) / 2.0
    normal = cross / np.maximum(2.0 * area[:, None], 1e-18)
    eps = 1e-4 * float(np.linalg.norm(np.ptp(points, axis=0)))
    found = []
    for i in np.where(area >= share * area.sum())[0]:
        centre = corners[i].mean(axis=0)
        if _ray_hits(corners, centre, normal[i], i, eps) and not _ray_hits(corners, centre, -normal[i], i, eps):
            found.append(int(i))
    return found


def small_pieces(points: np.ndarray, triangles: np.ndarray, share: float, min_triangles: int = 4) -> List[np.ndarray]:
    """The triangles (index arrays) of each separate piece, joined by shared vertices, whose bounding box diagonal is at most
    `share` of the whole model's and that has at least `min_triangles`: a Smart Mesh tank's bolts, hooks and fittings."""

    triangles = np.asarray(triangles, dtype=np.int64)
    if not len(triangles):
        return []
    parent = np.arange(len(points))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b, c in triangles:
        ra, rb, rc = root(a), root(b), root(c)
        parent[rb] = ra
        parent[rc] = ra
    owner = np.array([root(t[0]) for t in triangles])
    whole = float(np.linalg.norm(np.ptp(points, axis=0)))
    pieces = []
    for key in np.unique(owner):
        chosen = np.where(owner == key)[0]
        if len(chosen) < min_triangles:
            continue
        corners = points[np.unique(triangles[chosen])]
        if float(np.linalg.norm(np.ptp(corners, axis=0))) <= share * whole:
            pieces.append(chosen)
    return pieces


def needle_triangles(points: np.ndarray, triangles: np.ndarray, size: Optional[float] = None) -> List[int]:
    """Needle slivers that stick out of a surface: a triangle whose longest edge is over `NEEDLE_ASPECT` times its
    height, with one of its two long edges open, whose tip (the corner across its shortest edge) stands off every
    other triangle not touching it by `NEEDLE_PROTRUSION` of its length. A thin part modelled closed (a barrel, an
    antenna) has no open edge and is never one."""

    points, triangles = np.asarray(points, dtype=float), np.asarray(triangles, dtype=np.int64)
    if not len(triangles):
        return []
    edges = _edge_faces(triangles)
    a, b, c = (points[triangles[:, k]] for k in range(3))
    lengths = np.stack([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1), np.linalg.norm(a - c, axis=1)], axis=1)
    area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    longest = lengths.max(axis=1)
    aspect = longest * longest / np.maximum(2 * area, 1e-18)
    candidates = np.nonzero(aspect > NEEDLE_ASPECT)[0]
    if not len(candidates):
        return []
    samples = _surface_points(points, triangles)
    owner = np.tile(np.arange(len(triangles)), len(samples) // len(triangles))
    vertex_faces: Dict[int, set] = {}
    for index, triangle in enumerate(triangles):
        for v in triangle:
            vertex_faces.setdefault(int(v), set()).add(index)
    found = []
    for i in candidates:
        t = triangles[i]
        short = int(np.argmin(lengths[i]))
        tip = int(t[(short + 2) % 3])
        long_edges = [(int(t[(short + 1) % 3]), tip), (tip, int(t[short]))]
        if not any(len(edges[(min(u, w), max(u, w))]) == 1 for u, w in long_edges):
            continue
        touching = set().union(*(vertex_faces[int(v)] for v in t))
        reach = NEEDLE_PROTRUSION * longest[i]
        others = ~np.isin(owner, sorted(touching))
        if not (np.linalg.norm(samples[others] - points[tip], axis=1) < reach).any():
            found.append(int(i))
    return found


def _piece_shape(points: np.ndarray) -> Tuple[np.ndarray, float, float, float, np.ndarray]:
    """A piece's main axes (rows), its thickness along the last, its largest and smallest in-plane side, centre."""

    centre = points.mean(axis=0)
    _u, _s, axes = np.linalg.svd(points - centre, full_matrices=False)
    spans = np.ptp((points - centre) @ axes.T, axis=0)
    return axes, float(spans[2]), float(spans[0]), float(spans[1]), centre


def loose_flakes(points: np.ndarray, triangles: np.ndarray, size: float) -> List[np.ndarray]:
    """Tiny loose flakes: pieces no larger than `FLAKE_SIZE_SHARE` of the model and no thicker than
    `FLAKE_THICKNESS_SHARE`, at least `FLAKE_OPEN_SHARE` of whose edges are open (a few unclosed triangles, such as a
    Smart Mesh tank's fender gussets, which reviewers saw as stray spikes along the hull). Each as its triangle indices."""

    points, triangles = np.asarray(points, dtype=float), np.asarray(triangles, dtype=np.int64)
    labels = triangle_pieces(triangles)
    out = []
    for piece in np.unique(labels):
        chosen = np.nonzero(labels == piece)[0]
        edges = _edge_faces(triangles[chosen])
        if sum(1 for f in edges.values() if len(f) == 1) < FLAKE_OPEN_SHARE * len(edges):
            continue
        q = points[np.unique(triangles[chosen])]
        if float(np.ptp(q, axis=0).max()) > FLAKE_SIZE_SHARE * size or len(q) < 3:
            continue
        _axes, thickness, _long, _short, _centre = _piece_shape(q)
        if thickness <= FLAKE_THICKNESS_SHARE * size:
            out.append(chosen)
    return out


def flat_cards(points: np.ndarray, triangles: np.ndarray, size: float) -> List[dict]:
    """Flat one-sided cards: pieces with open edges whose thickness is under `CARD_FLATNESS` of their own largest side
    and that are at least `CARD_MIN_SHARE` of the model (a Smart Mesh tank's drive sprocket and bogie arms, single
    sheets with open rims that read as paper cutouts). Each as {"triangles", "normal", "centre", "long", "short"}."""

    points, triangles = np.asarray(points, dtype=float), np.asarray(triangles, dtype=np.int64)
    labels = triangle_pieces(triangles)
    out = []
    for piece in np.unique(labels):
        chosen = np.nonzero(labels == piece)[0]
        edges = _edge_faces(triangles[chosen])
        if not any(len(f) == 1 for f in edges.values()):
            continue
        q = points[np.unique(triangles[chosen])]
        if len(q) < 3:
            continue
        axes, thickness, long_side, short_side, centre = _piece_shape(q)
        if long_side < CARD_MIN_SHARE * size or thickness > CARD_FLATNESS * long_side:
            continue
        out.append({"triangles": chosen, "normal": axes[2], "centre": centre, "long": long_side, "short": short_side})
    return out


def card_thickness(card: dict, points: np.ndarray, triangles: np.ndarray, size: float) -> float:
    """How thick to make a flat card: `CARD_THICKNESS_SHARE` of the model, at most `CARD_SIDE_SHARE` of the card's own
    smallest side, and no more than the gap to the nearest other piece in front of or behind it (inside its outline),
    so the thickened card touches nothing it did not touch. A piece that already passes through the card (a track belt
    round a sprocket, a hub through an arm) or rests against it (within `CARD_CONTACT_SHARE` of the thickness: the
    bracket an arm is bolted to) does not bound it: thickening adds no new contact there."""

    points, triangles = np.asarray(points, dtype=float), np.asarray(triangles, dtype=np.int64)
    wanted = min(CARD_THICKNESS_SHARE * size, CARD_SIDE_SHARE * card["short"])
    labels = triangle_pieces(triangles)
    mine = set(int(t) for t in card["triangles"])
    own_piece = labels[next(iter(mine))]
    card_samples = _surface_points(points, triangles[sorted(mine)])
    normal, centre = np.asarray(card["normal"], dtype=float), np.asarray(card["centre"], dtype=float)
    flat = card_samples - np.outer((card_samples - centre) @ normal, normal)
    gap = np.inf
    for piece in np.unique(labels):
        if piece == own_piece:
            continue
        others = _surface_points(points, triangles[labels == piece])
        depth = (others - centre) @ normal
        nearby = np.abs(depth) <= wanted
        if not nearby.any():
            continue
        projected = others[nearby] - np.outer(depth[nearby], normal)
        inside = _nearest(projected, flat) <= wanted
        if not inside.any():
            continue
        d = depth[nearby][inside]
        if d.min() < -1e-6 * size and d.max() > 1e-6 * size:
            continue  # it already passes through the card
        if float(np.abs(d).min()) <= CARD_CONTACT_SHARE * wanted:
            continue  # it already rests against the card (a bracket the arm is bolted to)
        gap = min(gap, float(np.abs(d).min()))
    # the thickness is centred on the sheet: each side grows by half of it, and stops short of the gap
    return float(max(0.0, min(wanted, 2 * CARD_GAP_USE * gap)))


def track_ground_findings(lowest_per_frame, rest_lowest: float, height: float, share: float, clip: str, wheels: bool = False) -> List[Tuple[str, str, str]]:
    """STATIC-TRACK-GROUND for one clip: the running gear's lowest point leaves the ground (or sinks into it) by more
    than `share` of the height in some frame (the contract's `rules.move_ground.max_share`, vanilla's light tanks' hull
    bob on their suspension). With `wheels` (a towed gun) it is STATIC-WHEEL-GROUND, and the share is the most vanilla's
    towed guns' wheels leave or sink into the ground in their clips."""

    offsets = np.asarray(lowest_per_frame, dtype=float) - rest_lowest
    if not len(offsets):
        return []
    limit = share * height
    worst = int(np.argmax(np.abs(offsets)))
    if abs(offsets[worst]) > limit:
        way = "lifts off" if offsets[worst] > 0 else "sinks into"
        if wheels:
            return [("STATIC-WHEEL-GROUND", "error", f"{clip} frame {worst}: the wheels' lowest point {way} the ground by {abs(offsets[worst]):.3f} ({abs(offsets[worst]) / height:.1%} of the height); a towed gun's wheels stay on the ground (at most {share:.1%} of the height, vanilla's)")]
        return [("STATIC-TRACK-GROUND", "error", f"{clip} frame {worst}: the tracks' lowest point {way} the ground by {abs(offsets[worst]):.3f} ({abs(offsets[worst]) / height:.1%} of the height); the running gear stays on the ground, only the hull bobs on its suspension (at most {share:.1%} of the height, vanilla's)")]
    return []


CUT_SLIVER_SHARE = 0.05  # of the turret's height above its cut (kit rule)


def cut_slivers(piece_heights, cut_z: float, top_z: float, share: float = CUT_SLIVER_SHARE) -> List[int]:
    """The turret pieces that are only the clipped tops of hull fittings: pieces (each its vertices' heights) lying
    wholly within `share` of the turret's height above the cut. A reviewer saw them hang in the air beside a blown-off
    turret (a Smart Mesh tank's fender corners and bolts, 1 to 3 cm above the cut). They stay on the hull."""

    reach = cut_z + share * max(top_z - cut_z, 1e-9)
    return [k for k, heights in enumerate(piece_heights) if len(heights) and float(np.max(heights)) <= reach]


def tread_links(rows) -> int:
    """How many track links a tread tile holds: the runs of dark rows (the gaps between links, darker than the mean by
    a standard deviation) along it, counted round the tile because it repeats."""

    rows = np.asarray(rows, dtype=float)
    dark = rows < rows.mean() - rows.std()
    if not dark.any():
        return 1
    starts = dark & ~np.roll(dark, 1)
    return max(1, int(starts.sum()) or 1)


TREAD_LUMA_FLOOR = 0.7  # of vanilla's tread luma: a run darker than this loses its links (kit rule)


def tread_target_luma(luma: float, tone: float, floor: float = TREAD_LUMA_FLOOR) -> float:
    """The mean luma a tread is drawn at: no brighter than vanilla's light tanks' treads (`tone`, a run painted in a
    light hull colour is darkened to it) and no darker than `floor` of it. The M2A4 Smart Mesh tank's run was painted
    near black (median texel 24, 24, 22), so its tread's plates, grousers and gaps all read as one black band at close
    up and at game size; vanilla's treads average 96.5."""

    return min(max(luma, floor * tone), tone)


def tread_colour_at(colour, luma: float, target: float) -> np.ndarray:
    """`colour` brought to a tread mean luma of `target` (from `luma`), keeping its hue: scaled when that stays in range,
    else mixed toward a grey of the target luma, so a near-black run keeps its own tint."""

    colour = np.asarray(colour, dtype=float)[:3]
    scale = target / max(luma, 1e-6)
    if float(colour.max()) * scale <= 255.0:
        return colour * scale
    grey = np.full(3, target / max(luma, 1e-6) * float(colour @ np.array([0.299, 0.587, 0.114])))
    return np.clip(grey, 0, 255)


def tread_images(colour, links: int, size=(64, 32)) -> dict:
    """A tileable tread (RGBA arrays, width across the run, height along it): `links` track links a tile, each a plate
    with a raised grouser across it and a dark gap after it, a guide line down the middle, darker edges. `colour` is
    the model's own track colour (its median texel), so the tread matches the texture Tripo painted.
    Returns {"diffuse", "normal" (PDX layout: tangent x in green, y in alpha, blue black), "specular"}."""

    width, height = size
    v = (np.arange(height) + 0.5) / height * links % 1.0
    u = (np.arange(width) + 0.5) / width
    # height field along a link: a gap (low, at least one texel row so every link shows its gap), the plate, a grouser
    # bar (high) at a third
    gap = max(0.21, 1.1 * links / height)
    along = np.where(v < gap, 0.0, np.where(np.abs(v - 0.47) < 0.13, 1.0, 0.48))
    across = 1.0 + 0.12 * (np.abs(u - 0.5) < 0.04)
    relief = along[:, None] * across[None, :]
    # A profile view only sees the ends of the shoes. Show the bright exposed
    # hinge pins and a little variation in wear between successive steel plates.
    edge = np.abs(u - 0.5) > 0.28
    pin = np.abs(v - 0.52) < 0.17
    relief[np.ix_(pin, edge)] = 1.3
    plate = np.floor((np.arange(height) + 0.5) * links / height)
    wear = 1 + 0.22 * np.cos(2 * np.pi * plate / links)
    shade = 0.13 + 1.04 * relief * wear[:, None]
    base = np.asarray(colour, dtype=float)[:3]
    diffuse = np.clip(base[None, None, :] * shade[..., None], 0, 255)
    gy, gx = np.gradient(relief)
    normal = np.zeros((height, width, 4))
    normal[..., 1] = np.clip(128 - 90 * gx, 0, 255)
    normal[..., 3] = np.clip(128 - 90 * gy, 0, 255)
    specular = np.zeros((height, width, 4))
    specular[..., 1] = 40
    specular[..., 2] = 60 * relief  # worn grousers shine a little
    specular[..., 3] = 30 + 40 * relief
    rgba = np.concatenate([diffuse, np.full((height, width, 1), 255.0)], axis=2)
    return {"diffuse": rgba.astype(np.uint8), "normal": normal.astype(np.uint8), "specular": specular.astype(np.uint8)}


# --------------------------------------------------------------------------------------------------
# Mod text


def pdxmesh_text(name: str, mesh_file: str, animations: Dict[str, str], settings: List[dict], scale: Optional[float] = None) -> str:
    lines = ["\tpdxmesh = {", f'\t\tname = "{name}_mesh"', f'\t\tfile = "{mesh_file}"']
    for role, animation in animations.items():
        lines.append(f'\t\tanimation = {{ id = "{role}" type = "{animation}" }}')
    if scale is not None:
        lines.append(f"\t\tscale = {scale:g}")
    for setting in settings:
        lines += ["", "\t\tmeshsettings = {", f'\t\t\tname = "{setting["name"]}"', f"\t\t\tindex = {setting.get('index', 0)}"]
        for key in ("texture_diffuse", "texture_normal", "texture_specular"):
            lines.append(f'\t\t\t{key} = "{setting[key]}"')
        lines += [f'\t\t\tshader = "{setting["shader"]}"', "\t\t}"]
    lines.append("\t}")
    return "\n".join(lines)


_NODE = re.compile(r'node\s*=\s*"?([A-Za-z0-9_]+)"?')
_ANIMATION = re.compile(r'animation\s*=\s*"?([A-Za-z0-9_]+)"?')


_PARTICLE = re.compile(r'(?<![A-Za-z0-9_])particle\s*=\s*"?([A-Za-z0-9_]+)"?')  # not keep_particle
_STATE = re.compile(r'state\s*=\s*\{\s*name\s*=\s*"?([A-Za-z0-9_]+)"?')


def state_particles(entity: str) -> Dict[str, List[str]]:
    """The particles each state of an entity fires, in event order, by state name (a state's events sit on the lines of
    its block, as vanilla writes them)."""

    out: Dict[str, List[str]] = {}
    state, depth = None, 0
    for line in entity.splitlines():
        opened = _STATE.search(line)
        if opened and state is None:
            state, depth = opened.group(1), 0
            out.setdefault(state, [])
        if state is not None:
            out[state] += [m.group(1) for m in _PARTICLE.finditer(line)]
            depth += line.count("{") - line.count("}")
            if depth <= 0:
                state = None
    return out


def kin_entities(names: Sequence[str], reference: str) -> List[str]:
    """Vanilla's entities of the reference's kind: the reference and every entity named like it under another country
    tag (`GER_light_armor_entity` -> `USA_light_armor_entity`, `destroyer_entity` -> `ENG_destroyer_entity`)."""

    suffix = re.sub(r"^[A-Za-z]{2,4}_(?=.+_entity$)", "", reference) if re.match(r"^[A-Z]{2,4}_", reference) else reference
    pattern = re.compile(r"^(?:[A-Za-z]{2,}_)?" + re.escape(suffix) + "$")
    return sorted(n for n in names if pattern.match(n))


def majority_particles(texts: Sequence[str]) -> Dict[str, List[str]]:
    """For each state, the set of particles most of these entities fire in it (sorted), over the entities that have the
    state; a state fired with no particle by most of them maps to []."""

    from collections import Counter

    seen: Dict[str, Counter] = {}
    for text in texts:
        for state, particles in state_particles(text).items():
            seen.setdefault(state, Counter())[tuple(sorted(set(particles)))] += 1
    return {state: list(counts.most_common(1)[0][0]) for state, counts in sorted(seen.items())}


def foreign_particles(entity: str, majority: Dict[str, List[str]], own_prefix: str = "") -> List[Tuple[str, str]]:
    """(state, particle) for each vanilla particle a state fires that vanilla's entities of the kind do not fire there
    (`majority`). A particle the mod registers itself (named with `own_prefix`) is the unit's own effect, not judged."""

    out = []
    for state, particles in state_particles(entity).items():
        if state not in majority:
            continue
        for particle in particles:
            if own_prefix and particle.startswith(own_prefix):
                continue
            if particle not in majority[state]:
                out.append((state, particle))
    return out


def conform_particles(entity: str, majority: Dict[str, List[str]]) -> Tuple[str, List[str]]:
    """The entity with each state's vanilla particles set to the ones vanilla's entities of the kind fire there: an event
    line firing a foreign particle becomes one line per particle the state lacks, at the same node and with the same
    keep_particle (the line's sound stays on the first). Returns the text and what changed."""

    fired_by = state_particles(entity)
    out, changes, added = [], [], {}
    state, depth = None, 0
    for line in entity.splitlines():
        opened = _STATE.search(line)
        if opened and state is None:
            state, depth = opened.group(1), 0
        fired = _PARTICLE.search(line) if state is not None else None
        if fired and state in majority and fired.group(1) not in majority[state]:
            # the particles the state lacks are added once, on its first foreign line
            done = added.setdefault(state, set())
            missing = [p for p in majority[state] if p not in fired_by.get(state, []) and p not in done]
            for k, particle in enumerate(missing):
                text = line.replace(fired.group(0), f'particle = "{particle}"', 1)
                out.append(re.sub(r"\s*sound\s*=\s*\{[^{}]*\}", "", text) if k else text)
                done.add(particle)
                changes.append(f"{state}: + {particle}")
            changes.append(f"{state}: - {fired.group(1)}")
            sound = re.search(r"sound\s*=\s*\{[^{}]*\}", line)
            if sound and not missing:  # the particle goes, the shot is still heard (a throwing arm has no powder smoke)
                time = re.search(r"time\s*=\s*[\d.]+", line)
                out.append(f"\t\tevent = {{ {time.group(0) if time else 'time = 0'} {sound.group(0)} }}")
        else:
            out.append(line)
        if state is not None:
            depth += line.count("{") - line.count("}")
            if depth <= 0:
                state = None
    return "\n".join(out), changes


def entity_text(reference_text: str, name: str, pdxmesh: str, nodes: Sequence[str], animations: Sequence[str], scale: Optional[float],
                aliases: Optional[Dict[str, str]] = None) -> str:
    """Vanilla's entity for the kind, renamed onto the model: its states and events stay; an event at a node the
    model lacks is dropped, a state playing a role the kind folds into another (`aliases`, the contract's
    `role_aliases`) plays that one, a state playing an animation the model lacks plays `idle` (or is dropped when there
    is none), and the scale is the one the model was sized for."""

    nodes, animations = set(nodes), list(animations)
    # The entity's own name is the block's first `name =` (vanilla writes it first; states come after).
    reference_text = re.sub(r'name\s*=\s*"?[A-Za-z0-9_]+"?', f'name = "{name}_entity"', reference_text, count=1)
    out = []
    for line in reference_text.splitlines():
        stripped = line.strip()
        if re.match(r"pdxmesh\s*=", stripped):
            line = re.sub(r'pdxmesh\s*=\s*"?[A-Za-z0-9_]+"?', f'pdxmesh = "{pdxmesh}"', line, count=1)
        elif re.match(r"scale\s*=", stripped):
            continue
        node = _NODE.search(line)
        if node and node.group(1) not in nodes and line.count("{") == line.count("}"):
            continue
        played = _ANIMATION.search(line)
        if played and "state" in line and played.group(1) in (aliases or {}):
            line = line.replace(played.group(0), f'animation = "{aliases[played.group(1)]}"', 1)
            played = _ANIMATION.search(line)
        if played and "state" in line and played.group(1) not in animations:
            if not animations:
                continue
            line = line.replace(played.group(0), f'animation = "{"idle" if "idle" in animations else animations[0]}"', 1)
        if re.match(r"default_state\s*=", stripped) and not animations:
            continue
        out.append(line)
    # the closing brace of the block: put the scale before it
    while out and not out[-1].strip():
        out.pop()
    if scale is not None and out and out[-1].strip() == "}":
        out.insert(len(out) - 1, f"\tscale = {scale:g}")
    return "\n".join(out)


def animation_text(animation: str, file_name: str) -> str:
    return f'animation = {{\n\tname = "{animation}"\n\tfile = "{file_name}"\n}}'


# --------------------------------------------------------------------------------------------------
# Checks on the exported files (STATIC-* rules)


def _structure(summary, contract: dict) -> List[Tuple[str, str, str]]:
    """STATIC-BONES, STATIC-LOCATORS, STATIC-COLLISION and STATIC-SHADER on a mesh summary."""

    findings: List[Tuple[str, str, str]] = []
    kind = contract["kind"]
    wanted_bones = [bone["name"] for bone in contract.get("skeleton", {}).get("bones", [])] + contract.get("extra_bones", [])
    missing = [bone for bone in wanted_bones if bone not in summary.bones]
    if missing:
        findings.append(("STATIC-BONES", "error", f"missing bones {', '.join(missing)}; vanilla's clips and entity use them"))
    missing = [loc["name"] for loc in contract.get("locators", []) if loc["name"] not in summary.locators]
    if missing:
        findings.append(("STATIC-LOCATORS", "error", f"missing locators {', '.join(missing)}; vanilla's entity places its effects there"))
    if contract.get("collision"):
        boxes = [s for s in summary.streams if s.material_shader.lower() == "collision"]
        if len(boxes) != 1 or boxes[0].vertices != 8:
            findings.append(("STATIC-COLLISION", "error", f"{len(boxes)} Collision shape(s) ({', '.join(str(b.vertices) for b in boxes)} vertices); vanilla {kind}s carry one 8-vertex box, the selection shape"))
    elif any(s.material_shader.lower() == "collision" for s in summary.streams):
        findings.append(("STATIC-COLLISION", "warning", f"a Collision shape on a {kind}; vanilla {kind}s have none"))
    shaders = {s.material_shader for s in summary.streams if s.material_shader.lower() != "collision"}
    allowed = {contract["shader"]} | ({contract["rules"]["tracks"]["shader"]} if contract.get("rules", {}).get("tracks") else set())
    if not shaders <= allowed or contract["shader"] not in shaders:
        findings.append(("STATIC-SHADER", "error", f"rendered with {', '.join(sorted(shaders))}; vanilla {kind}s use {contract['shader']}"))
    return findings


def _moving_mounts(mesh, anims, contract, measure):
    kind = contract["kind"]
    findings = []
    # The number of axles and propellers depends on the source, not the reference skeleton.
    if kind == "plane" and contract.get("spin") and mesh.skinned and "root" in mesh.bones:
        from lib import static_propellers

        if "propeller_right" in mesh.bones:
            contract = dict(contract, mounts={**contract["mounts"], "propeller_right": "root"})
        findings += static_propellers.spin_findings(mesh, anims, contract["spin"])
    elif kind == "motorised" and mesh.skinned:
        from lib import motorised

        contract = dict(contract, mounts={bone: "chassi" for bone in mesh.bones if bone.startswith("wheel_")})
        findings += motorised.findings(mesh, anims, measure)
    return contract, findings


def kind_findings(mesh_path: Path, contract: dict, anims: Sequence[Path] = ()) -> List[Tuple[str, str, str]]:
    """The kind's contract checked on an exported mesh: (rule, severity, message) for each problem.

    - STATIC-SIZE: the main measure is within 2 % of vanilla's (the size the entity scale was chosen for). A tall and
      thin landmark's measure is its height, or its base over vanilla's widest base share when the base is wider. A
      vehicle's is its height or footprint over vanilla's reference shares when either is larger (`span_bound`).
    - STATIC-TRIANGLES: no more triangles than the most detailed vanilla model of the kind.
    - STATIC-BONES, STATIC-LOCATORS: the bones and locators vanilla's entity and clips use are there.
    - STATIC-COLLISION: a kind whose vanilla models carry a `Collision` box has one 8-vertex box.
    - STATIC-RIGID: every rendered vertex of a rigid-part kind follows one bone wholly (weight 1.0), so no part bends.
    - STATIC-SHADER: the rendered shapes use the kind's vanilla shader.
    - STATIC-GROUND: a land model's lowest point sits on the ground, a ship's waterline at zero (keel below it at most
      vanilla's draft).
    - STATIC-PART-GAP: in every frame of every clip (deaths excepted), each rigid part stays on the part it is mounted on
      (no gap wider than `rigid.max_gap_share` of the main measure opens between them).
    - STATIC-LANDING: at a death's last frame a part blown off its mount lies flat on its base on the ground.
    - STATIC-PART-CLIP: in no frame of any clip does a part mounted on the body (a turret with its gun) pass into it.
    - STATIC-DEATH-RIGID: in every frame of a death, a part blown off its mount flies with everything mounted on it as one rigid body (no two points change their distance).
    - STATIC-TRACK-GROUND: a welded tank's hull stays planted in every clip including death. Separate tracks and
      towed wheels keep their calibrated suspension tolerance (STATIC-WHEEL-GROUND on the gun).
    - STATIC-WRECK: a tank that retains its turret ends with a dropped gun or a lasting hull tilt.
    - STATIC-WHEELS: a towed gun's wheel bone carries a wheel on each side, and its move turns them (`_gun_findings`).
    - STATIC-RECOIL: a towed gun's barrel recoils along its own axis in the attack and runs out again (`_gun_findings`).
    - STATIC-SHADOW: the colour texture has no cast shadow painted into it (`lib/static_delight.py`).
    - STATIC-SLAB: a building's or landmark's base slab is flat, square and shades flat (`lib/static_slab.py`).
    - STATIC-YARD: a map building's ground yard reaches no further past the building than a thin skirt
      (`lib/static_yard.py`).
    """

    from lib import pdx_binary, pdx_deform

    findings: List[Tuple[str, str, str]] = []
    summary = pdx_binary.summarize_mesh(pdx_binary.read(mesh_path))
    mesh = pdx_deform.load_mesh(mesh_path)
    visible = ~mesh.collision if len(mesh.collision) else np.ones(len(mesh.positions), dtype=bool)
    points = np.array([to_blender(p) for p in mesh.positions[visible]])
    kind = contract["kind"]
    measure = contract_measure(points, contract)
    contract, moving = _moving_mounts(mesh, anims, contract, measure)
    findings.extend(moving)
    target = contract["size"]["source"]
    if abs(measure - target) > 0.02 * target:
        findings.append(("STATIC-SIZE", "error", f"the {contract['size']['measure']} is {measure:.3f}; vanilla {kind}s measure {target:.3f} at entity scale {contract['entity']['scale']:g} (median of {len(contract['references'])} models)"))
    triangles = sum(s.triangles for s in summary.streams if s.material_shader.lower() != "collision")
    budget = contract["triangle_budget"]["value"]
    if triangles > budget:
        findings.append(("STATIC-TRIANGLES", "error", f"{triangles} triangles; the most detailed vanilla {kind} ({contract['triangle_budget']['mesh']}) has {budget}"))
    if contract["triangle_budget"].get("running_gear"):
        vanilla = contract["triangle_budget"]["vanilla"]
        findings.append(("STATIC-TRIANGLES-RAISED", "warning",
                         f"{triangles} triangles against a budget raised by {contract['triangle_budget']['running_gear']} for the {'creature' if kind == 'plane' else 'running gear'}; "
                         f"the most detailed vanilla {kind} has {vanilla}. Ask the user before shipping a model over vanilla's budget"))
    elif contract["triangle_budget"].get("detail"):
        findings.append(("STATIC-TRIANGLES-RAISED", "warning",
                         f"{triangles} triangles against a budget raised by {contract['triangle_budget']['detail']} for detail; the most detailed vanilla {kind} has "
                         f"{contract['triangle_budget']['vanilla']}. Fine for a unit a few divisions use, too much for one that fills the map"))
    findings += _structure(summary, contract)
    findings += _surface_findings(mesh_path, mesh, visible, kind)
    if contract.get("rigid") and mesh.skinned:
        partial = int((mesh.weights[visible].max(axis=1) < 0.999).sum())
        if partial:
            findings.append(("STATIC-RIGID", "error", f"{partial} vertices are shared between bones; every part of a {kind} is rigid (weight 1.0 on one bone), or it bends"))
    low = float(points[:, 2].min())
    if kind == "ship":
        # the route cuts a hull at vanilla's draft when its keel goes deeper than the draft and 1 % of the length
        draft = contract["waterline"]["draft_share"] * target + 0.01 * target
        if low < -draft - 1e-4:
            findings.append(("STATIC-GROUND", "error", f"the keel is {-low:.3f} below the waterline; vanilla ships draw at most {draft:.3f}"))
    else:
        expected = contract["size"]["ground_share"] * target
        # a building or landmark on a thin plinth sinks less than vanilla's foundations (placement), never above ground
        sunk_less = kind in ("building", "landmark") and expected - 0.01 * target <= low <= 0.01 * target
        # a plane flies: it may sit higher than vanilla's (lifted so its propeller's disc clears the ground), never lower
        sunk_less = sunk_less or (kind == "plane" and low >= expected - 0.01 * target)
        if abs(low - expected) > 0.01 * target and not sunk_less:
            findings.append(("STATIC-GROUND", "error", f"the lowest point is at {low:.3f}; vanilla {kind}s sit at {expected:.3f}"))
    if contract.get("rigid") and mesh.skinned and anims:
        findings += _part_gaps(mesh, visible, anims, contract, measure)
        findings += _landing(mesh, visible, anims, contract)
        findings += _track_ground(mesh, visible, anims, contract)
        findings += _part_clips(mesh, visible, anims, contract)
        findings += _death_rigid(mesh, visible, anims, contract, measure)
    if contract.get("rigid") and mesh.skinned:
        findings += _gun_findings(mesh, visible, anims, contract, measure)
    return findings


def gear_points(mesh, visible: np.ndarray, gear_bone: str) -> Optional[np.ndarray]:
    """The visible vertices a tank's running gear carries: those whose strongest bone is `gear_bone` (vanilla's
    `wheel_suspention`) or a bone directly under it (the wheels). None when the mesh has fewer than three."""

    if gear_bone not in mesh.bones:
        return None
    root = mesh.bones.index(gear_bone)
    gear = {root} | {i for i, parent in enumerate(mesh.parents) if parent == root}
    dominant = mesh.joints[np.arange(len(mesh.joints)), np.argmax(mesh.weights, axis=1)]
    chosen = visible & np.isin(dominant, sorted(gear))
    return chosen if chosen.sum() >= 3 else None


def gear_lowest_per_frame(mesh, chosen: np.ndarray, anim) -> List[float]:
    """The lowest point (game y, up) of the chosen vertices in every frame of a loaded clip."""

    from lib import pdx_deform

    inverse = np.array([ib if abs(np.linalg.det(ib)) > 1e-9 else np.eye(4) for ib in mesh.inverse_bind])
    skinnable = type(mesh)(**{**mesh.__dict__, "inverse_bind": inverse})
    matrices = pdx_deform.skinning_matrices(skinnable, anim)
    return [float(pdx_deform.skin(skinnable, matrices[f])[chosen][:, 1].min()) for f in range(matrices.shape[0])]


def _fused_ground(mesh, visible, anims, body):
    """A welded track has no suspension travel of its own. Check the actual hull against ground zero."""
    from lib import pdx_deform

    missing = [("STATIC-TRACK-GROUND", "error", "No weighted tracks or hull to measure. Bind the running gear to the chassis or its suspension.")]
    if body not in mesh.bones or not anims:
        return missing
    index = mesh.bones.index(body)
    chosen = visible & np.any((mesh.joints == index) & (mesh.weights >= 0.999), axis=1)
    if chosen.sum() < 3:
        return missing
    height = float(np.ptp(mesh.positions[visible, 1]))
    points = mesh.positions[chosen]
    findings = []
    for path in anims:
        anim = pdx_deform.load_anim(path)
        if not anim.frames:
            findings.append(("STATIC-TRACK-GROUND", "error", f"{path.name} has no frames for the hull contact check"))
            continue
        # Rigid weights let us take just the vertical row of the transform per frame.
        rows = pdx_deform.skinning_matrices(mesh, anim)[:, index, 1]
        lowest = np.array([np.min(points @ row[:3]) + row[3] for row in rows])
        worst = int(np.argmax(np.abs(lowest)))
        if not np.isfinite(lowest).all() or abs(lowest[worst]) > 0.01 * height:
            findings.append(("STATIC-TRACK-GROUND", "error",
                             f"{path.name} frame {worst + 1}: welded hull bottom is {lowest[worst]:+.3f} "
                             f"({lowest[worst] / max(height, 1e-9):+.1%} of height). Keep it within 1% of ground in every pose."))
    return findings


def _track_ground(mesh, visible, anims, contract) -> List[Tuple[str, str, str]]:
    """Measure separate suspension travel or, for a fused tank, hull contact in every clip."""

    from lib import pdx_deform

    rule = (contract.get("rules") or {}).get("move_ground")
    parts = contract.get("parts") or {}
    wheels = "tracks" not in parts and "wheels" in parts  # a towed gun: its wheel bone carries both wheels
    gear_bone = parts.get("tracks") or parts.get("wheels")
    chosen = gear_points(mesh, visible, gear_bone)
    if contract.get("kind") == "vehicle" and chosen is None:
        return _fused_ground(mesh, visible, anims, parts.get("body"))
    if not rule or chosen is None:
        return []
    rest = np.array([to_blender(p) for p in mesh.positions[chosen]])
    height = float(np.ptp(np.array([to_blender(p) for p in mesh.positions[visible]])[:, 2]))
    findings = []
    for anim_path in anims:
        if wheels and anim_path.stem.endswith("_death"):
            continue
        lowest = gear_lowest_per_frame(mesh, chosen, pdx_deform.load_anim(anim_path))
        findings += track_ground_findings(lowest, float(rest[:, 2].min()), height, float(rule["max_share"]), anim_path.name, wheels)
    if wheels:
        # at rest a towed gun stands on its wheels (and its trail): wheels in the air or sunk show at once
        ground = float(np.array([to_blender(p) for p in mesh.positions[visible]])[:, 2].min())
        gap = float(rest[:, 2].min()) - ground
        if abs(gap) > float(rule["max_share"]) * height:
            findings.append(("STATIC-WHEEL-GROUND", "error", f"at rest the wheels' lowest point is {gap:.3f} from the ground ({abs(gap) / height:.1%} of the height); a towed gun stands on its wheels (within {float(rule['max_share']):.1%}, vanilla's)"))
    return findings


def _surface_findings(mesh_path: Path, mesh, visible: np.ndarray, kind: str) -> List[Tuple[str, str, str]]:
    """STATIC-SHADOW (every kind: a shadow painted into the colour texture) and STATIC-SLAB (a building's or landmark's
    base slab that is warped), see `lib/static_delight.py` and `lib/static_slab.py`."""

    from lib import static_delight, static_slab

    findings = static_delight.shadow_findings(mesh_path, mesh_path.with_name(f"{mesh_path.stem}_diffuse.dds"))
    if len(mesh.normals) == len(mesh.positions):
        rendered = mesh.triangles[visible[mesh.triangles].all(axis=1)]
        share = leaning_share(mesh.positions, mesh.normals, rendered)
        if share > SHADING_FAIL_SHARE:
            findings.append(("STATIC-SHADING", "error", f"{share:.1%} of the surface has a corner whose shading normal leans more than {SHADING_LEAN_DEGREES:g} degrees from its own face "
                             f"(at most {SHADING_FAIL_SHARE:.0%}); such corners smear plain faces with streaks and make a flat lid look like a cone"))
    if kind in ("building", "landmark") and len(mesh.normals) == len(mesh.positions):
        points = np.array([to_blender(p) for p in mesh.positions])
        normals = np.array([to_blender(p) for p in mesh.normals])
        triangles = mesh.triangles[visible[mesh.triangles].all(axis=1)]
        findings += static_slab.slab_findings(points, triangles, normals)
        if kind == "building":
            from lib import static_yard

            findings += static_yard.yard_findings(points, triangles)
    return findings


SHADING_LEAN_DEGREES = 45.0  # the route's crease angle (40 degrees) and a margin
SHADING_FAIL_SHARE = 0.01  # STATIC-SHADING fails when corners leaning further cover more than this share of the surface


def leaning_share(positions: np.ndarray, normals: np.ndarray, triangles: np.ndarray, degrees: float = SHADING_LEAN_DEGREES) -> float:
    """The share of the surface (by area) on triangles with a corner whose stored normal leans more than `degrees` from
    the triangle's own normal ((p1 - p0) x (p2 - p0), the side `pdx_deform.surface_report` calls outward). The route
    shades smooth only across faces within its crease angle, so no corner of a face should lean further."""

    p, t = np.asarray(positions, float), np.asarray(triangles, np.int64).reshape(-1, 3)
    if not len(t):
        return 0.0
    face = np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])
    area = np.linalg.norm(face, axis=1)
    keep = area > 1e-12 * max(float(area.max()), 1e-30)
    face = face[keep] / area[keep, None]
    stored = np.asarray(normals, float)[t[keep]]
    stored = stored / np.maximum(np.linalg.norm(stored, axis=2, keepdims=True), 1e-12)
    worst = np.einsum("tk,tjk->tj", face, stored).min(axis=1)
    leaning = worst < math.cos(math.radians(degrees))
    return float(area[keep][leaning].sum() / max(float(area[keep].sum()), 1e-30))


LANDING_TILT_DEGREES = 5.0  # a blown-off part lies flat within this (kit rule, "a few degrees")
LANDING_GAP_SHARE = 0.01  # and its lowest point within this share of the height of the ground


def landed_pose(last: np.ndarray, points: np.ndarray) -> Tuple[float, float]:
    """How a part lies under its last skinning matrix (PDX space): the degrees between its rest up axis and world up,
    and the height of its lowest point above the ground (Blender z)."""

    up = SWAP @ last[:3, :3] @ SWAP @ np.array([0.0, 0.0, 1.0])
    tilt = math.degrees(math.acos(float(np.clip(up[2] / np.linalg.norm(up), -1, 1))))
    lowest = float(min(to_blender(p)[2] for p in _apply(last, np.asarray(points, float))))
    return tilt, lowest


WRECK_GUN_DEGREES = 12.0
WRECK_HULL_DEGREES = 8.0


def settle_wreck(worlds, drop):
    """If the mantlet cannot droop, roll the unit onto one track and leave it there."""
    if drop is not None and drop[-1] >= WRECK_GUN_DEGREES:
        return False
    phase = np.clip(np.linspace(0, 1, len(worlds)) / 0.65, 0, 1)
    for world, t in zip(worlds, phase):
        half = math.radians(13.) * 0.5 * (t * t * (3 - 2 * t))
        turn = quaternion_matrix([math.cos(half), 0., math.sin(half), 0.])
        for matrix in world.values():
            matrix[:3] = turn @ matrix[:3]
    return True


def wreck_yaw(frames, clear_yaw):
    """A hit slews the gun off axis. Brake before the measured stop and leave the wreck there."""
    room = max(clear_yaw, key=abs)
    sweep = np.sign(room) * min(68.0, 0.85 * abs(room))
    t = np.clip((np.arange(frames) - 2) / max(1, min(frames - 3, 26)), 0.0, 1.0)
    return sweep * (1 - (1 - t)**3)


def dropped_gun(points, barrel, hull, hinge, bearing, yaw):
    """After traverse, let the disabled gun fall on its upper hinge. Stop short of the deck."""
    drop = np.zeros(len(yaw))
    start = int(np.flatnonzero(yaw == yaw[-1])[0])
    if start + 3 >= len(yaw) or not len(barrel) or not len(hull):
        return drop
    c, s = math.cos(math.radians(yaw[-1])), math.sin(math.radians(yaw[-1]))
    turn = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
    limit = 0
    for angle in range(2, 35, 2):
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        pitch = np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
        tilted = ((points - hinge) @ pitch.T + hinge - bearing) @ turn.T + bearing
        if tilted[barrel, 2].min() < 0 or part_crossings(tilted, barrel, points, hull):
            break
        limit = angle
    # Accelerate under gravity, then settle back a little on the stop.
    t = np.clip(np.arange(len(yaw) - start) / min(13, len(yaw) - start - 1), 0, 1)
    drop[start:] = limit * (t**2 - 0.06 * np.clip((np.arange(len(t)) - 13) / 4, 0, 1))
    return drop


def _bearing_fixed(matrices, inverse, index, part, mount):
    pivot = np.linalg.inv(inverse[index[part]])[:, 3]
    return np.allclose(matrices[:, index[part]] @ pivot, matrices[:, index[mount]] @ pivot, atol=1e-5, rtol=0)


def tank_end(mesh, matrices, parts):
    """Measure the last exported pose. A turn in azimuth alone does not disable a gun."""
    index = {name: i for i, name in enumerate(mesh.bones)}
    body, turret, barrel = (parts.get(name) for name in ("body", "turret", "barrel"))
    visible = ~mesh.collision if len(mesh.collision) else np.ones(len(mesh.positions), dtype=bool)
    weighted = set(mesh.joints[(mesh.weights > 0) & visible[:, None]])
    if index.get(body) not in weighted or not len(matrices):
        return "Cannot measure the wreck. Check the hull weights and death animation.", False
    if index.get(turret) in weighted:
        pivot = np.linalg.inv(mesh.inverse_bind[index[turret]])[:, 3]
        offset = (matrices[-1, index[turret]] - matrices[-1, index[body]]) @ pivot
        if np.linalg.norm(offset[:3]) > LANDING_GAP_SHARE * np.ptp(mesh.positions[visible, 1]):
            return "The turret leaves its mount. Inspect its landing beside the hull.", True
    # World Y is up. The muzzle points down -Z in the bind pose. Remove hull
    # rotation before measuring gun depression, so a sloping hull cannot count twice.
    hull = matrices[-1, index[body], :3, :3]
    up = hull[:, 1] / max(np.linalg.norm(hull[:, 1]), 1e-9)
    tilt = math.degrees(math.acos(np.clip(up[1], -1, 1)))
    drop = 0.
    if index.get(barrel) in weighted:
        rear = matrices[-1, index[barrel], :3, 2]
        drop = math.degrees(math.asin(np.clip(up @ rear / max(np.linalg.norm(rear), 1e-9), -1, 1)))
    direction = "elevation" if drop < -0.05 else "depression"
    note = f"The turret stays on the hull. Final hull tilt {tilt:.1f} degrees, gun {direction} relative to the hull {abs(drop):.1f} degrees."
    return note, tilt >= WRECK_HULL_DEGREES or drop >= WRECK_GUN_DEGREES


def tank_end_note(mesh_path: Path, death: Path) -> str:
    from lib import pdx_deform

    mesh = pdx_deform.load_mesh(mesh_path)
    matrices = pdx_deform.skinning_matrices(mesh, pdx_deform.load_anim(death))
    return tank_end(mesh, matrices, kind_contract("vehicle")["parts"])[0]


def _landing(mesh, visible, anims, contract) -> List[Tuple[str, str, str]]:
    """STATIC-LANDING: at a death's last frame every mounted part that left its mount lies on its base (its rest up
    axis within LANDING_TILT_DEGREES of world up) with its lowest point on the ground (within LANDING_GAP_SHARE of the
    height): a reviewer saw a turret propped on its rim, and one measured a third of the height in the air."""

    from lib import pdx_deform

    findings = []
    index = {name: i for i, name in enumerate(mesh.bones)}
    dominant = mesh.joints[np.arange(len(mesh.joints)), np.argmax(mesh.weights, axis=1)]
    height = float(np.ptp(np.array([to_blender(p) for p in mesh.positions[visible]])[:, 2]))
    inverse = np.array([ib if abs(np.linalg.det(ib)) > 1e-9 else np.eye(4) for ib in mesh.inverse_bind])
    skinnable = type(mesh)(**{**mesh.__dict__, "inverse_bind": inverse})
    for anim_path in anims:
        if not anim_path.stem.endswith("_death"):
            continue
        matrices = pdx_deform.skinning_matrices(skinnable, pdx_deform.load_anim(anim_path))
        if contract.get("kind") == "vehicle":
            note, disabled = tank_end(skinnable, matrices, contract["parts"])
            if not disabled:
                findings.append(("STATIC-WRECK", "error", f"{anim_path.name}: {note} "
                                 f"Drop the gun at least {WRECK_GUN_DEGREES:g} degrees or leave the hull tilted at least {WRECK_HULL_DEGREES:g} degrees."))
        left = set()
        for part in contract.get("mounts", {}):
            chosen = visible & (dominant == index[part]) if part in index else np.zeros(0, dtype=bool)
            if chosen.sum() >= 3:
                # The chassis pitches and settles. A slewing turret's centre moves, but
                # the bearing stays fixed to the chassis throughout the clip. Test the pivot.
                mount = contract["mounts"][part]
                if mount in index and _bearing_fixed(matrices, inverse, index, part, mount):
                    continue
                rest_centre = mesh.positions[chosen].mean(axis=0)
                if np.linalg.norm(_apply(matrices[-1, index[part]], rest_centre[None])[0] - rest_centre) >= LANDING_GAP_SHARE * height:
                    left.add(part)
        for part in sorted(left):
            if contract["mounts"][part] in left:
                continue  # it rides on a part that flew off (a barrel on its turret): that part is judged
            tilt, lowest = landed_pose(matrices[-1, index[part]], mesh.positions[visible & (dominant == index[part])])
            if tilt > LANDING_TILT_DEGREES or abs(lowest) > LANDING_GAP_SHARE * height:
                findings.append(("STATIC-LANDING", "error", f"{anim_path.name}: the {part} ends {tilt:.1f} degrees off its base and its lowest point {lowest:.3f} from the ground; a blown-off part lies flat on the ground (within {LANDING_TILT_DEGREES:g} degrees and {LANDING_GAP_SHARE:.0%} of the height)"))
    return findings


def _part_gaps(mesh, visible, anims: Sequence[Path], contract: dict, measure: float) -> List[Tuple[str, str, str]]:
    from lib import pdx_deform

    mounts = contract.get("mounts", {})
    if not mounts:
        return []
    dominant = mesh.joints[np.arange(len(mesh.joints)), np.argmax(mesh.weights, axis=1)]
    index = {name: i for i, name in enumerate(mesh.bones)}
    limit = contract["rigid"]["max_gap_share"] * measure
    findings = []
    inverse = np.array([ib if abs(np.linalg.det(ib)) > 1e-9 else np.eye(4) for ib in mesh.inverse_bind])
    skinnable = type(mesh)(**{**mesh.__dict__, "inverse_bind": inverse})
    for anim_path in anims:
        if anim_path.stem.endswith("_death"):
            continue
        anim = pdx_deform.load_anim(anim_path)
        matrices = pdx_deform.skinning_matrices(skinnable, anim)
        worst = (0.0, "", 0)
        for part, base in mounts.items():
            if part not in index or base not in index or part in contract.get("thrown", ()):  # (a stone leaves its cup)
                continue
            a = visible & (dominant == index[part])
            b = visible & (dominant == index[base])
            if a.sum() < 3 or b.sum() < 3:
                continue
            seat = mount_surface(mesh.positions, mesh.triangles, b)
            rest_gap = _nearest_gap(mesh.positions[a], seat)
            low, high = mesh.positions[b].min(axis=0), mesh.positions[b].max(axis=0)
            for f in range(0, matrices.shape[0], max(1, matrices.shape[0] // 24)):
                pa = _apply(matrices[f, index[part]], mesh.positions[a])
                # a part that slides into its mount (a barrel recoiling into the turret) does not lift off it: any of
                # its points inside the mount's box, in the mount's own frame, means it is still seated
                local = _apply(np.linalg.inv(matrices[f, index[base]]), pa)
                if ((local >= low) & (local <= high)).all(axis=1).any():
                    continue
                pb = _apply(matrices[f, index[base]], seat)
                gap = _nearest_gap(pa, pb) - rest_gap
                if gap > worst[0]:
                    worst = (gap, part, f)
        if worst[0] > limit:
            findings.append(("STATIC-PART-GAP", "error", f"{anim_path.name} frame {worst[2]}: the {worst[1]} lifts {worst[0]:.3f} off the part it is mounted on (limit {limit:.3f}, {contract['rigid']['max_gap_share']:.0%} of the {contract['size']['measure']})"))
    return findings


def _edges_of(triangles: np.ndarray) -> np.ndarray:
    triangles = np.asarray(triangles, dtype=np.int64).reshape(-1, 3)
    return np.unique(np.sort(np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]]), axis=1), axis=0)


def edge_crossings(points: np.ndarray, edges: np.ndarray, corners: np.ndarray, eps: float = 1e-6) -> int:
    """How many of the segments (`points[edges]`) pass through the inside of any triangle (`corners`, (T, 3, 3)): the
    Moller-Trumbore test, ends and rims excluded by `eps`, so a part resting on another (touching) does not count."""

    return int(edge_crossing_mask(points, edges, corners, eps).sum())


def edge_crossing_mask(points: np.ndarray, edges: np.ndarray, corners: np.ndarray, eps: float = 1e-6) -> np.ndarray:
    """Which of the segments (`points[edges]`) pass through the inside of any triangle (`corners`), as `edge_crossings`."""

    if not len(edges) or not len(corners):
        return np.zeros(len(edges), dtype=bool)
    hits = np.zeros(len(edges), dtype=bool)
    # Broad phase (the same answer, far fewer pairs): edges are taken in order along their longest spread, a chunk of
    # them meets only the triangles whose box overlaps the chunk's box, grown by the test's own tolerance.
    pad = 1e-6 * max(1.0, float(np.abs(points).max(initial=0.0)))
    tri_low, tri_high = corners.min(axis=1) - pad, corners.max(axis=1) + pad
    a_all, b_all = points[edges[:, 0]], points[edges[:, 1]]
    middle = (a_all + b_all) / 2
    order = np.argsort(middle[:, int(np.argmax(np.ptp(middle, axis=0)))], kind="stable")
    for start in range(0, len(order), 256):
        pick = order[start : start + 256]
        a, b = a_all[pick], b_all[pick]
        low, high = np.minimum(a, b).min(axis=0), np.maximum(a, b).max(axis=0)
        near = np.nonzero((tri_high >= low).all(axis=1) & (tri_low <= high).all(axis=1))[0]
        if not len(near):
            continue
        tri = corners[near]
        v0 = tri[:, 0]
        e1, e2 = tri[:, 1] - v0, tri[:, 2] - v0
        direction = b - a
        h = np.cross(direction[:, None, :], e2[None])
        det = np.einsum("tk,etk->et", e1, h)
        ok = np.abs(det) > 1e-14
        inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
        s = a[:, None, :] - v0[None]
        u = inv * np.einsum("etk,etk->et", s, h)
        q = np.cross(s, e1[None])
        v = inv * np.einsum("ek,etk->et", direction, q)
        t = inv * np.einsum("tk,etk->et", e2, q)
        hits[pick] = (ok & (u > eps) & (v > eps) & (u + v < 1 - eps) & (t > eps) & (t < 1 - eps)).any(axis=1)
    return hits


def part_crossings(moving: np.ndarray, moving_triangles: np.ndarray, base: np.ndarray, base_triangles: np.ndarray,
                   modelled: Optional[Tuple[np.ndarray, np.ndarray]] = None) -> int:
    """Edges of either part that pass through the other's surface: a part that clips into the other (a turret's gun
    or fitting through the hull) has at least one; two parts that only touch or stand apart have none. `modelled`
    (`part_crossing_masks` at rest) leaves out the edges that already cross in the rest pose: a turret whose ring is
    modelled sunk into the hull roof turns inside it, unseen, and that is not a clip."""

    moving_hits, base_hits = part_crossing_masks(moving, moving_triangles, base, base_triangles)
    if modelled is not None:
        moving_hits, base_hits = moving_hits & ~modelled[0], base_hits & ~modelled[1]
    return int(moving_hits.sum() + base_hits.sum())


def part_crossing_masks(moving: np.ndarray, moving_triangles: np.ndarray, base: np.ndarray, base_triangles: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Per edge of each part (in `_edges_of` order), whether it passes through the other's surface."""

    return (edge_crossing_mask(moving, _edges_of(moving_triangles), base[np.asarray(base_triangles).reshape(-1, 3)]),
            edge_crossing_mask(base, _edges_of(base_triangles), moving[np.asarray(moving_triangles).reshape(-1, 3)]))


MOUNT_SEAM_SHARE = CUT_SLIVER_SHARE  # of the mounted part's height above its cut: the band where a turret's sunk ring meets the hull roof


def mount_seam_masks(rest: np.ndarray, moving_triangles: np.ndarray, base_triangles: np.ndarray, up: int = 1) -> Tuple[np.ndarray, np.ndarray]:
    """Per edge of each part (in `_edges_of` order), whether it lies in the seam band where the mounted part meets its
    base: within `MOUNT_SEAM_SHARE` of the mounted part's height of its lowest point (the cut), in the rest pose. A
    Smart Mesh tank's turret ring is a faceted cylinder sunk into the hull roof, so as it turns its facets cross the
    roof's edges in that band (47 edges, all within 0.601 to 0.614 of the tank's height for a turret spanning 0.601
    to 0.906). A gun or fitting that clips the hull does so above the band. The same share keeps a piece the turret
    cut only clipped on the hull (`CUT_SLIVER_SHARE`)."""

    moving_edges, base_edges = _edges_of(moving_triangles), _edges_of(base_triangles)
    used = np.unique(np.asarray(moving_triangles).reshape(-1))
    if not len(used):
        return np.zeros(len(moving_edges), dtype=bool), np.zeros(len(base_edges), dtype=bool)
    low, high = float(rest[used, up].min()), float(rest[used, up].max())
    band = MOUNT_SEAM_SHARE * max(high - low, 1e-9)
    middle = lambda edges: (rest[edges[:, 0], up] + rest[edges[:, 1], up]) / 2 if len(edges) else np.zeros(0)
    return middle(moving_edges) <= low + band, np.abs(middle(base_edges) - low) <= band


TRAVERSE_STEP = 2.0  # degrees between the turret angles tried by turret_clear_yaw


def turret_clear_yaw(points: np.ndarray, moving_triangles: np.ndarray, base_triangles: np.ndarray, pivot: Sequence[float],
                     up: int = 2, step: float = TRAVERSE_STEP) -> Tuple[float, float]:
    """How far a tank's turret (`moving_triangles`, with its gun) turns each way about the `up` axis through `pivot`
    before an edge of it and the body (`base_triangles`) pass through each other, as STATIC-PART-CLIP counts them (edges
    crossing in the rest pose and the seam band at the cut left out). Returns (most negative, most positive) clear turn
    in degrees, each at most 180. A tall fitting on the turret can sweep through a deck fitting behind it: on the M2A4
    the anti-aircraft post's foot met a fitting 1.2 m from the turret's centre, so vanilla's idle traverse clipped it
    (STATIC-PART-CLIP, 14 edges)."""

    points = np.asarray(points, float)
    moving_triangles = np.asarray(moving_triangles).reshape(-1, 3)
    base_triangles = np.asarray(base_triangles).reshape(-1, 3)
    if not len(moving_triangles) or not len(base_triangles):
        return (-180.0, 180.0)
    rest_hits = part_crossing_masks(points, moving_triangles, points, base_triangles)
    seam = mount_seam_masks(points, moving_triangles, base_triangles, up)
    modelled = (rest_hits[0] | seam[0], rest_hits[1] | seam[1])
    axes = [a for a in range(3) if a != up]
    centre = np.asarray(pivot, float)
    used = np.unique(moving_triangles)
    reach = float(np.max(np.linalg.norm(points[used][:, axes] - centre[axes], axis=1)))
    low, high = float(points[used, up].min()), float(points[used, up].max())
    # only the body triangles the turret can sweep near are tested; the rest keep their edges but are moved out of reach
    corners = points[base_triangles]
    near = ((np.linalg.norm(corners[:, :, axes] - centre[axes], axis=2).min(axis=1) <= reach * 1.05)
            & (corners[:, :, up].max(axis=1) >= low - 1e-6) & (corners[:, :, up].min(axis=1) <= high + 1e-6))
    base_near = base_triangles[near]
    lookup = {tuple(e): k for k, e in enumerate(_edges_of(base_triangles))}
    near_edges = _edges_of(base_near)
    near_modelled = np.array([modelled[1][lookup[tuple(e)]] for e in near_edges], dtype=bool) if len(near_edges) else np.zeros(0, bool)
    turned = {}
    for side in (-1.0, 1.0):
        angle = 0.0
        while angle + step <= 180.0 + 1e-9:
            theta = math.radians(side * (angle + step))
            c, s = math.cos(theta), math.sin(theta)
            moved = points.copy()
            rel = points[used][:, axes] - centre[axes]
            moved[used, axes[0]] = centre[axes[0]] + c * rel[:, 0] - s * rel[:, 1]
            moved[used, axes[1]] = centre[axes[1]] + s * rel[:, 0] + c * rel[:, 1]
            hits = part_crossing_masks(moved, moving_triangles, moved, base_near)
            if (hits[0] & ~modelled[0]).any() or (hits[1] & ~near_modelled).any():
                break
            angle += step
        turned[side] = side * angle
    return (turned[-1.0], turned[1.0])


TURRET_FIXED_MESSAGE = ("the turret cannot turn even one step without its edges passing through the hull, so it is fixed: no clip but the death "
                        "turns it, and the shot is fired without a turn, the hull kicks back and settles instead")


def turret_is_fixed(clear: Tuple[float, float]) -> bool:
    """True when `turret_clear_yaw` found no clear turn on either side (less than one step), so the turret stays at rest."""

    return clear[0] > -TRAVERSE_STEP and clear[1] < TRAVERSE_STEP


# Vanilla's light tank (GER_tank_light_attack.anim, 76 frames at 15.2 fps) pitches its hull back 2.05 degrees and 0.061 along
# its length on the shot and has settled by frame 16 (about 32 frames at 30 fps). UNIT-ANIM-SAME measures the mean distance of
# one clip's poses from the other's, so a kick that settles that fast moved the move/attack distance of a fixed turret only
# from 9.6 % to 10 % (the limit is 12 %), and a bigger one made it worse (8.2 degrees: 8 %, the peak raised the clip's own
# motion). The same 2.05 degrees settling over 90 frames, the spring of a heavy hull, gave 15.8 % on the Smart Mesh tank.
FIXED_KICK = {"degrees": 2.05, "gain": 1.0, "settle_frames": 90}


def hull_kick(frames: int, recoil: np.ndarray, degrees: float, settle_frames: int) -> np.ndarray:
    """The hull's firing kick per frame (degrees of nose-up pitch, about the hull's cross axis): zero until the gun's
    first recoil frame, up to `degrees` in two frames, then back to rest over `settle_frames` on a half cosine, once.
    A turret that cannot turn plays this in place of the turn before the shot, so the attack still differs from the
    move clip (UNIT-ANIM-SAME), see `FIXED_KICK`."""

    kick = np.zeros(frames)
    peak = float(np.max(recoil)) if len(recoil) else 0.0
    moving = np.nonzero(np.asarray(recoil) > 0.05 * peak)[0] if peak > 0 else np.array([], dtype=int)
    first = int(moving[0]) if len(moving) else frames // 3
    for f in range(first, frames):
        into = f - first
        if into < 2:
            kick[f] = degrees * (into + 1) / 2.0
        elif into < 2 + settle_frames:
            kick[f] = degrees * 0.5 * (1.0 + math.cos(math.pi * (into - 2 + 1) / (settle_frames + 1)))
    return kick


def is_turret_turn_extra(extra: dict) -> bool:
    """A clip's extra turn about the up axis (the attack's turn before the shot)."""

    return extra.get("type") == "turn" and [float(v) for v in extra["axis"]] == [0.0, 0.0, 1.0]


def turret_turn_with_extras(twists: Sequence[float], extras: Sequence[dict]) -> np.ndarray:
    """The turret's whole turn a frame (degrees): its channel's twist plus every turn extra about the up axis. The attack's
    turn before the shot is part of the traverse, so it is scaled to the clear angle with it: played on top of scaled
    turns it swung a turret that cannot turn through the hull (STATIC-PART-CLIP at the attack's frame 42, 41 edges)."""

    total = np.asarray(twists, float).copy()
    for extra in extras:
        if is_turret_turn_extra(extra):
            total = total + np.asarray(extra["degrees"], float)
    return total


def scaled_turns(yaws: Sequence[float], clear: Tuple[float, float]) -> Tuple[np.ndarray, Tuple[float, float]]:
    """A clip's turret turns (degrees, one a frame, unwrapped) scaled toward the rest angle, each side by the one share
    that keeps its furthest turn inside `clear` (turret_clear_yaw), so the motion keeps its shape and timing and
    only turns less. Returns the new turns and the (negative, positive) shares used."""

    yaws = np.asarray(yaws, float)
    most, least = float(yaws.max(initial=0.0)), float(yaws.min(initial=0.0))
    positive = min(1.0, clear[1] / most) if most > 1e-9 else 1.0
    negative = min(1.0, clear[0] / least) if least < -1e-9 else 1.0
    return np.where(yaws >= 0, yaws * positive, yaws * negative), (negative, positive)


def _mounted_on(part: str, mounts: Dict[str, str]) -> set:
    """The part and every part mounted on it, through any number of mounts (a barrel on a turret)."""

    found = {part}
    changed = True
    while changed:
        changed = False
        for child, base in mounts.items():
            if base in found and child not in found:
                found.add(child)
                changed = True
    return found


def _part_clips(mesh, visible, anims: Sequence[Path], contract: dict) -> List[Tuple[str, str, str]]:
    """STATIC-PART-CLIP: in no frame of any clip does a part mounted on the body (a tank's turret, with the gun on it)
    pass into the body: no edge of either goes through the other's surface. The frames are sampled (at most 24 a
    clip); a death counts too, so a turret blown off clears the hull on its way."""

    from lib import pdx_deform

    mounts = contract.get("mounts", {})
    body = (contract.get("parts") or {}).get("body")
    if not mounts or body not in mesh.bones:
        return []
    index = {name: i for i, name in enumerate(mesh.bones)}
    dominant = mesh.joints[np.arange(len(mesh.joints)), np.argmax(mesh.weights, axis=1)]
    rendered = mesh.triangles[visible[mesh.triangles].all(axis=1)]
    owner = dominant[rendered[:, 0]]
    inverse = np.array([ib if abs(np.linalg.det(ib)) > 1e-9 else np.eye(4) for ib in mesh.inverse_bind])
    skinnable = type(mesh)(**{**mesh.__dict__, "inverse_bind": inverse})
    findings = []
    groups = [(part, sorted(index[b] for b in _mounted_on(part, mounts) if b in index)) for part, base in mounts.items() if base == body and part in index]
    base_triangles = rendered[owner == index[body]]
    parts = contract.get("parts") or {}
    gun = bool((contract.get("rules") or {}).get("recoil"))
    for anim_path in anims:
        matrices = pdx_deform.skinning_matrices(skinnable, pdx_deform.load_anim(anim_path))
        for part, bones in groups:
            moving_triangles = rendered[np.isin(owner, bones)]
            if not len(moving_triangles) or not len(base_triangles):
                continue
            worst = (0, 0)
            rest = np.asarray(mesh.positions, float)
            modelled = part_crossing_masks(rest, moving_triangles, rest, base_triangles)
            if gun and part == parts.get("barrel") and contract.get("thrower") != "arm":
                # a towed gun's barrel recoils along its own axis into its cradle, as vanilla's does
                centre, axis, _length = barrel_axis(rest[np.unique(moving_triangles)])
                slide = max(barrel_slide(matrices, index[part], index[body], centre, axis), 0.0)
                seam = recoil_seam_masks(rest, moving_triangles, base_triangles, slide)
            elif gun and part == parts.get("barrel") and contract.get("thrower") == "arm":
                seam = arm_seam_masks(rest, moving_triangles, base_triangles, _bone_head(mesh, index[part]))
            elif part in (parts.get("bow_1"), parts.get("bow_2")):
                seam = bow_seam_masks(rest, moving_triangles, base_triangles, _bone_head(mesh, index[part]))  # it turns in its spring
            elif contract.get("kind") == "motorised" and part.startswith("wheel_"):
                seam = hub_seam_masks(rest, moving_triangles, base_triangles, single=True)
            elif gun and part in wheel_bones(parts) + [parts.get("winch")]:
                seam = hub_seam_masks(rest, moving_triangles, base_triangles)  # a wheel turns on its axle
            else:
                seam = mount_seam_masks(rest, moving_triangles, base_triangles)
            modelled = (modelled[0] | seam[0], modelled[1] | seam[1])
            for f in range(0, matrices.shape[0], max(1, -(-matrices.shape[0] // 24))):
                posed = pdx_deform.skin(skinnable, matrices[f])
                crossings = part_crossings(posed, moving_triangles, posed, base_triangles, modelled)
                if crossings > worst[0]:
                    worst = (crossings, f)
            if worst[0]:
                findings.append(("STATIC-PART-CLIP", "error", f"{anim_path.name} frame {worst[1]}: {worst[0]} edges of the {part} and the {body} pass through each other; nothing mounted on the {body} may clip into it"))
    return findings


RECOIL_SEAM_MARGIN = 0.05  # of the barrel's length: the band round the breech a recoil may slide through (kit rule)
HUB_SHARE = 0.35  # of a towed gun's wheel radius: the hub and the axle stub it turns on (kit rule)


def barrel_axis(points: np.ndarray) -> Tuple[np.ndarray, np.ndarray, float]:
    """A barrel's middle, its axis (PDX space, the principal direction of its vertices, pointing to the muzzle: the
    model's front, PDX -z) and its length along that axis."""

    points = np.asarray(points, dtype=float)
    centre = points.mean(axis=0)
    axis = np.linalg.svd(points - centre, full_matrices=False)[2][0]
    if axis[2] > 0:
        axis = -axis
    along = (points - centre) @ axis
    return centre, axis, float(np.ptp(along)) if len(along) else 0.0


def barrel_slide(matrices: np.ndarray, part: int, body: int, centre: np.ndarray, axis: np.ndarray) -> float:
    """The furthest a barrel moves back (against `axis`) relative to the body in a clip (skinning matrices, PDX)."""

    return float(max(barrel_recoil(matrices, part, body, centre, axis), default=0.0))


def barrel_recoil(matrices: np.ndarray, part: int, body: int, centre: np.ndarray, axis: np.ndarray) -> List[float]:
    """Per frame, how far the barrel's middle has moved back along its axis, relative to the body."""

    out = []
    for f in range(matrices.shape[0]):
        relative = np.linalg.inv(matrices[f, body]) @ matrices[f, part]
        moved = _apply(relative, np.asarray(centre, float)[None])[0] - centre
        out.append(float(-moved @ axis))
    return out


def recoil_seam_masks(rest: np.ndarray, moving_triangles: np.ndarray, base_triangles: np.ndarray, slide: float) -> Tuple[np.ndarray, np.ndarray]:
    """Per edge of each part (in `_edges_of` order), whether it lies where a recoiling barrel slides into its cradle: the
    barrel's edges within `slide` of its breech, and the body's edges round the bore's axis (within `BARREL_REACH` of the
    barrel's radius) from the breech back by `slide` (each with `RECOIL_SEAM_MARGIN` of the barrel's length). A Tripo gun is
    one surface, so the cradle closes over the cut: a barrel that recoils as vanilla's passes through that lid."""

    moving_edges, base_edges = _edges_of(moving_triangles), _edges_of(base_triangles)
    used = np.unique(np.asarray(moving_triangles).reshape(-1))
    if not len(used):
        return np.zeros(len(moving_edges), dtype=bool), np.zeros(len(base_edges), dtype=bool)
    centre, axis, length = barrel_axis(rest[used])
    along = (rest[used] - centre) @ axis
    radial = np.linalg.norm(rest[used] - centre - np.outer(along, axis), axis=1)
    breech, radius = float(along.min()), float(np.percentile(radial, 99))
    margin = RECOIL_SEAM_MARGIN * length
    middle = lambda edges: (rest[edges[:, 0]] + rest[edges[:, 1]]) / 2 if len(edges) else np.zeros((0, 3))
    b = middle(base_edges)
    b_along = (b - centre) @ axis
    b_radial = np.linalg.norm(b - centre - np.outer(b_along, axis), axis=1)
    # (a barrel edge counts from its end nearer the breech: an HD barrel's edges run up to a third of its length)
    m_low = np.minimum((rest[moving_edges[:, 0]] - centre) @ axis, (rest[moving_edges[:, 1]] - centre) @ axis)
    return (m_low <= breech + slide + margin,
            (b_along >= breech - slide - margin) & (b_along <= breech + margin) & (b_radial <= BARREL_REACH * radius + margin))


def _near_hub(points: np.ndarray, hub: np.ndarray, across: Tuple[float, float], reach: float) -> np.ndarray:
    """Which points lie within the wheel's width (`across`, PDX x) and within `reach` of its axle (seen from the side)."""

    return (points[:, 0] >= across[0]) & (points[:, 0] <= across[1]) & (np.linalg.norm(points[:, 1:] - hub[1:], axis=1) <= reach)


def wheel_bones(parts: Dict[str, str]) -> List[str]:
    """The wheel bones of a towed gun's contract, one per axle (`with_moving_parts` adds the ones past the first)."""

    return [bone for part, bone in parts.items() if part == "wheels" or part.startswith("wheels_")]


def _bone_head(mesh, bone: int) -> np.ndarray:
    """Where a bone rests, from its inverse bind matrix."""

    return np.linalg.inv(np.asarray(mesh.inverse_bind[bone], dtype=float))[:3, 3]


ARM_SEAT = 0.12  # of a throwing arm's reach from its axle: the axle, its bearings and the rope round it (kit rule)


def arm_seam_masks(rest: np.ndarray, arm_triangles: np.ndarray, base_triangles: np.ndarray, pivot: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Per edge of each part (in `_edges_of` order), whether it lies at a throwing arm's axle: within `ARM_SEAT` of the
    arm's reach of the pivot, seen from the side. The arm turns there inside its bearings."""

    arm_edges, base_edges = _edges_of(arm_triangles), _edges_of(base_triangles)
    used = np.unique(np.asarray(arm_triangles).reshape(-1))
    if not len(used):
        return np.zeros(len(arm_edges), dtype=bool), np.zeros(len(base_edges), dtype=bool)
    reach = ARM_SEAT * float(np.linalg.norm(rest[used][:, 1:] - pivot[1:], axis=1).max())
    near = lambda edges: np.linalg.norm(((rest[edges[:, 0]] + rest[edges[:, 1]]) / 2 - pivot)[:, 1:], axis=1) <= reach if len(edges) else np.zeros(0, dtype=bool)
    return near(arm_edges), near(base_edges)


BOW_SEAT = 0.17  # of a bow arm's reach from where it turns: the skein of rope its root runs through (kit rule)


def bow_seam_masks(rest: np.ndarray, arm_triangles: np.ndarray, base_triangles: np.ndarray, pivot: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Per edge of each part (in `_edges_of` order), whether it lies in a bow arm's spring: its middle within `BOW_SEAT` of the
    arm's reach of the pivot. The arm turns a few degrees inside the twisted rope."""

    arm_edges, base_edges = _edges_of(arm_triangles), _edges_of(base_triangles)
    used = np.unique(np.asarray(arm_triangles).reshape(-1))
    if not len(used):
        return np.zeros(len(arm_edges), dtype=bool), np.zeros(len(base_edges), dtype=bool)
    reach = BOW_SEAT * float(np.linalg.norm(rest[used] - pivot, axis=1).max())
    near = lambda edges: np.linalg.norm((rest[edges[:, 0]] + rest[edges[:, 1]]) / 2 - pivot, axis=1) <= reach if len(edges) else np.zeros(0, dtype=bool)
    return near(arm_edges), near(base_edges)


def hub_seam_masks(rest: np.ndarray, wheel_triangles: np.ndarray, base_triangles: np.ndarray, share: float = HUB_SHARE,
                   single: bool = False) -> Tuple[np.ndarray, np.ndarray]:
    """Per edge of each part (in `_edges_of` order), whether it lies at a towed gun's wheel hub: within `share` of the
    wheel's radius of its axle (the line across, PDX x, through the middle of each wheel), and for the body within the
    wheel's own width. A wheel turning on its axle stub sweeps its hub's facets through the stub's."""

    wheel_edges, base_edges = _edges_of(wheel_triangles), _edges_of(base_triangles)
    used = np.unique(np.asarray(wheel_triangles).reshape(-1))
    if not len(used):
        return np.zeros(len(wheel_edges), dtype=bool), np.zeros(len(base_edges), dtype=bool)
    q = rest[used]
    middle_x = (q[:, 0].min() + q[:, 0].max()) / 2
    middle = lambda edges: (rest[edges[:, 0]] + rest[edges[:, 1]]) / 2 if len(edges) else np.zeros((0, 3))
    w, b = middle(wheel_edges), middle(base_edges)
    wheel_mask, base_mask = np.zeros(len(w), dtype=bool), np.zeros(len(b), dtype=bool)
    sides = [np.ones(len(q), dtype=bool)] if single else [q[:, 0] >= middle_x, q[:, 0] < middle_x]
    for side in sides:
        if side.sum() < 3:
            continue
        s = q[side]
        hub = (s.min(axis=0) + s.max(axis=0)) / 2
        radius = float(np.linalg.norm(s[:, 1:] - hub[1:], axis=1).max())
        reach = share * radius
        across = (float(s[:, 0].min()) - reach, float(s[:, 0].max()) + reach)
        wheel_mask |= _near_hub(w, hub, across, reach)
        base_mask |= _near_hub(b, hub, across, reach)
        if single:
            # A single axle edge may span the entire truck. Its midpoint lies between the wheels.
            # Both ends must stay within the axle cylinder and the edge must reach this hub.
            ends = rest[base_edges]
            axle = np.linalg.norm(ends[:, :, 1:] - hub[1:], axis=2).max(axis=1) <= reach
            base_mask |= axle & (ends[:, :, 0].min(axis=1) <= across[1]) & (ends[:, :, 0].max(axis=1) >= across[0])
    return wheel_mask, base_mask


def _wheel_turn_findings(skinnable, roles: Dict[str, Path], body: int, wheel: int, sides: List[np.ndarray], least: float) -> List[Tuple[str, str, str]]:
    """STATIC-WHEELS for the move: the wheel bone's turn about its axle against the body, times the wheels' mean radius
    (`sides`, each wheel's rest points), is at least `least`."""

    from lib import pdx_deform

    if "move" not in roles:
        return [("STATIC-WHEELS", "error", "no move clip; a towed gun's wheels turn in its move")]
    matrices = pdx_deform.skinning_matrices(skinnable, pdx_deform.load_anim(roles["move"]))
    angles = []
    for f in range(matrices.shape[0]):
        relative = np.linalg.inv(matrices[f, body]) @ matrices[f, wheel]
        angles.append(math.atan2(relative[2, 1], relative[1, 1]))
    turned = float(np.abs(np.diff(np.unwrap(angles))).sum()) if len(angles) > 1 else 0.0
    radii = []
    for q in sides:
        hub = (q.min(axis=0) + q.max(axis=0)) / 2
        radii.append(float(np.linalg.norm(q[:, 1:] - hub[1:], axis=1).max()))
    travel = turned * float(np.mean(radii))
    if travel < least:
        return [("STATIC-WHEELS", "error", f"{roles['move'].name}: the wheels' rims travel {travel:.3f} ({math.degrees(turned):.0f} degrees); a towed gun's move turns its wheels at least {least:.3f} at the rim (half of vanilla's)")]
    return []


def _swing_findings(skinnable, roles: Dict[str, Path], body: int, arm: int) -> List[Tuple[str, str, str]]:
    """STATIC-SWING for the attack: the arm's turn about the axle (PDX x) against the body, by `static_swing`'s rule."""

    from lib import pdx_deform, static_swing

    if "attack" not in roles:
        return [("STATIC-SWING", "error", "no attack clip; a throwing arm swings in its attack")]
    matrices = pdx_deform.skinning_matrices(skinnable, pdx_deform.load_anim(roles["attack"]))
    relative = [np.linalg.inv(m[body]) @ m[arm] for m in matrices]
    angles = np.degrees(np.unwrap([math.atan2(r[2, 1], r[1, 1]) for r in relative]))
    angles = angles - angles[0]
    return static_swing.swing_findings(angles if abs(angles.max()) >= abs(angles.min()) else -angles)


def _shot_findings(skinnable, roles: Dict[str, Path], body: int, bolt: int, points: np.ndarray, measure: float) -> List[Tuple[str, str, str]]:
    """STATIC-SHOT for the attack of a bolt thrower with a bow: the bolt leaves forward along its own line by at least its
    length, is never pulled back behind where it lies, and lies on the rail again at the end."""

    from lib import pdx_deform

    if "attack" not in roles:
        return [("STATIC-SHOT", "error", "no attack clip; a bolt thrower shoots in its attack")]
    matrices = pdx_deform.skinning_matrices(skinnable, pdx_deform.load_anim(roles["attack"]))
    centre, axis, length = barrel_axis(points)
    back = barrel_recoil(matrices, bolt, body, centre, axis)
    if -min(back) < length or max(back) > 0.02 * length or abs(back[-1]) > 0.02 * length:
        return [("STATIC-SHOT", "error", f"{roles['attack'].name}: the bolt goes {-min(back):.3f} forward and {max(back):.3f} back and ends {back[-1]:.3f} off its rest; it flies at least its length ({length:.3f}) and lies on the rail again")]
    return []


def _recoil_findings(skinnable, roles: Dict[str, Path], body: int, barrel: int, barrel_points: np.ndarray, rule: dict, measure: float) -> List[Tuple[str, str, str]]:
    """STATIC-RECOIL for the attack: the barrel moves back along its own axis against the body by at least
    `rule.min_share` of the main measure and is back within `rule.return_share` of its furthest at the last frame."""

    from lib import pdx_deform

    if "attack" not in roles:
        return [("STATIC-RECOIL", "error", "no attack clip; a towed gun's barrel recoils in its attack")]
    centre, axis, _length = barrel_axis(barrel_points)
    matrices = pdx_deform.skinning_matrices(skinnable, pdx_deform.load_anim(roles["attack"]))
    recoil = barrel_recoil(matrices, barrel, body, centre, axis)
    peak = max(recoil, default=0.0)
    least = float(rule["min_share"]) * measure
    if peak < least:
        return [("STATIC-RECOIL", "error", f"{roles['attack'].name}: the barrel recoils {peak:.3f} along its axis; at least {least:.3f} ({float(rule['min_share']):.1%} of the main measure {measure:.3f}, half of vanilla's least)")]
    if abs(recoil[-1]) > float(rule["return_share"]) * peak:
        return [("STATIC-RECOIL", "error", f"{roles['attack'].name}: the barrel ends {recoil[-1]:.3f} off its rest after a recoil of {peak:.3f}; it runs out again (within {float(rule['return_share']):.0%})")]
    return []


def _gun_findings(mesh, visible, anims: Sequence[Path], contract: dict, measure: float) -> List[Tuple[str, str, str]]:
    """STATIC-WHEELS and STATIC-RECOIL, a towed gun's moving parts (vanilla's artillery_gun_entity):

    - STATIC-WHEELS: the wheel bone carries a wheel on each side, and the move turns them on their axle so the rim
      travels at least `rules.wheel_turn.min_rim_share` of the main measure (half of vanilla's).
    - STATIC-RECOIL: the attack moves the barrel back along its own axis relative to the carriage by at least
      `rules.recoil.min_share` of the main measure (half of vanilla's least) and brings it back: at the last frame it is
      within `rules.recoil.return_share` of its furthest."""

    rules = contract.get("rules") or {}
    parts = contract.get("parts") or {}
    if not rules.get("recoil"):
        return []
    findings: List[Tuple[str, str, str]] = []
    index = {name: i for i, name in enumerate(mesh.bones)}
    dominant = mesh.joints[np.arange(len(mesh.joints)), np.argmax(mesh.weights, axis=1)]
    body, wheel_bone, barrel_bone = parts.get("body"), parts.get("wheels"), parts.get("barrel")
    rest = np.asarray(mesh.positions, float)
    middle_x = (rest[visible][:, 0].min() + rest[visible][:, 0].max()) / 2
    wheels = visible & (dominant == index[wheel_bone]) if wheel_bone in index else np.zeros(len(rest), dtype=bool)
    sides = [wheels & (rest[:, 0] >= middle_x), wheels & (rest[:, 0] < middle_x)]
    wheels_ok = all(s.sum() >= 3 for s in sides)
    if not wheels_ok:
        findings.append(("STATIC-WHEELS", "error", f"the {wheel_bone} bone carries {int(sides[0].sum())} vertices left and {int(sides[1].sum())} right; a towed gun's wheel bone carries both road wheels, "
                         "which the route finds as separate round pieces (a model with its wheels fused into the carriage has none)"))
    if wheels_ok and not contract.get("thrower"):
        loose = sum(loose_wheel_parts(rest, mesh.triangles, side) for side in sides)
        if loose:
            findings.append(("STATIC-WHEELS", "error", f"{loose} detached piece(s) turn beside the wheels. "
                             "Separate the tyres and hubs from the stationary frame before export."))
    barrel = visible & (dominant == index[barrel_bone]) if barrel_bone in index else np.zeros(len(rest), dtype=bool)
    if barrel.sum() < 3:
        findings.append(("STATIC-RECOIL", "error", f"the {barrel_bone} bone carries no barrel; a towed gun's barrel recoils on its own bone"))
    if not anims or body not in index:
        return findings
    inverse = np.array([ib if abs(np.linalg.det(ib)) > 1e-9 else np.eye(4) for ib in mesh.inverse_bind])
    skinnable = type(mesh)(**{**mesh.__dict__, "inverse_bind": inverse})
    roles = {Path(a).stem.rsplit("_", 1)[-1]: Path(a) for a in anims}
    turn_rule, recoil_rule = rules.get("wheel_turn"), rules["recoil"]
    if wheels_ok and turn_rule:
        findings += _wheel_turn_findings(skinnable, roles, index[body], index[wheel_bone], [rest[s] for s in sides], float(turn_rule["min_rim_share"]) * measure)
        for bone in wheel_bones(parts)[1:]:  # a machine on two or more axles turns them all
            own = visible & (dominant == index[bone]) if bone in index else np.zeros(len(rest), dtype=bool)
            both = [rest[own & (rest[:, 0] >= middle_x)], rest[own & (rest[:, 0] < middle_x)]]
            if any(len(s) < 3 for s in both):
                findings.append(("STATIC-WHEELS", "error", f"the {bone} bone carries no wheel on one side; the job names this axle's wheels in moving_parts"))
            else:
                findings += _wheel_turn_findings(skinnable, roles, index[body], index[bone], both, float(turn_rule["min_rim_share"]) * measure)
    if barrel.sum() >= 3 and barrel_bone in index and contract.get("thrower") == "arm":
        findings += _swing_findings(skinnable, roles, index[body], index[barrel_bone])
    elif barrel.sum() >= 3 and barrel_bone in index and barrel_bone in contract.get("thrown", ()):
        findings += _shot_findings(skinnable, roles, index[body], index[barrel_bone], rest[barrel], measure)
    elif barrel.sum() >= 3 and barrel_bone in index:
        findings += _recoil_findings(skinnable, roles, index[body], index[barrel_bone], rest[barrel], recoil_rule, measure)
    return findings


DEATH_RIGID_SHARE = 0.001  # of the main measure: a mounted part's pieces move apart by at most this in a death frame (kit rule: a tenth of a pixel at game size)


def rigid_drift(rest: np.ndarray, posed: np.ndarray, sample: int = 300) -> float:
    """The most any two of a part's points (a sample of them) have moved apart or together from the rest pose to a posed
    one: 0 for a part that moves as one rigid body."""

    rest, posed = np.asarray(rest, dtype=float), np.asarray(posed, dtype=float)
    step = max(1, len(rest) // sample)
    rest, posed = rest[::step], posed[::step]
    if len(rest) < 2:
        return 0.0
    before = np.linalg.norm(rest[:, None, :] - rest[None, :, :], axis=2)
    after = np.linalg.norm(posed[:, None, :] - posed[None, :, :], axis=2)
    return float(np.abs(after - before).max())


def _death_rigid(mesh, visible, anims: Sequence[Path], contract: dict, measure: float) -> List[Tuple[str, str, str]]:
    """STATIC-DEATH-RIGID: in every frame of a death, a part blown off its mount (a turret) and everything mounted on it
    (its gun, its hatches and fittings) fly as one rigid body: no two of their points change their distance from each
    other (within `DEATH_RIGID_SHARE` of the main measure). A piece with a channel of its own in the clip, or a part left
    on the hull, hangs in the air apart from the turret."""

    from lib import pdx_deform

    mounts = contract.get("mounts", {})
    body = (contract.get("parts") or {}).get("body")
    if not mounts or body not in mesh.bones:
        return []
    index = {name: i for i, name in enumerate(mesh.bones)}
    dominant = mesh.joints[np.arange(len(mesh.joints)), np.argmax(mesh.weights, axis=1)]
    inverse = np.array([ib if abs(np.linalg.det(ib)) > 1e-9 else np.eye(4) for ib in mesh.inverse_bind])
    skinnable = type(mesh)(**{**mesh.__dict__, "inverse_bind": inverse})
    findings = []
    for anim_path in anims:
        if not anim_path.stem.endswith("_death"):
            continue
        matrices = pdx_deform.skinning_matrices(skinnable, pdx_deform.load_anim(anim_path))
        for part, base in mounts.items():
            if base != body or part not in index:
                continue
            # A turret still bolted to the chassis may articulate at the gun hinge.
            # If either bearing leaves its mount even once, check the entire flight.
            if contract.get("kind") == "vehicle" and all(
                b in index and mounts[b] in index and _bearing_fixed(matrices, inverse, index, b, mounts[b])
                for b in _mounted_on(part, mounts)
            ):
                continue
            bones = sorted(index[b] for b in _mounted_on(part, mounts) if b in index)
            members = visible & np.isin(dominant, bones)
            if members.sum() < 2:
                continue
            rest = np.asarray(mesh.positions, float)[members]
            worst = (0.0, 0)
            for f in range(matrices.shape[0]):
                drift = rigid_drift(rest, pdx_deform.skin(skinnable, matrices[f])[members])
                if drift > worst[0]:
                    worst = (drift, f)
            if worst[0] > DEATH_RIGID_SHARE * measure:
                findings.append(("STATIC-DEATH-RIGID", "error", f"{anim_path.name} frame {worst[1]}: the pieces of the {part} (and what is mounted on it) move {worst[0]:.3f} apart from each other (limit {DEATH_RIGID_SHARE * measure:.3f}); a blown-off {part} flies as one rigid body"))
    return findings


def _apply(matrix: np.ndarray, points: np.ndarray) -> np.ndarray:
    return points @ matrix[:3, :3].T + matrix[:3, 3]


SEAT_SAMPLES = 20000
"""Points spread over a mount's surface for STATIC-PART-GAP: a reduced hull's top can be a few large triangles, and a
turned turret's ring then sits far from every hull vertex while it still rests on the hull. Dense enough (20,000) that
the spacing of the points on a hull's whole surface, tracks and sides included, stays well under the check's limit:
at 2,000 the twin-turret tank's seat was 0.025 apart, so its turn lifted the turret 0.070 by the check and 0.019 truly."""


def mount_surface(positions: np.ndarray, triangles: np.ndarray, mask: np.ndarray, count: int = SEAT_SAMPLES) -> np.ndarray:
    """The mount's surface as `count` points spread by area over its triangles (fixed seed, so a check repeats), for the
    distance from a mounted part to the surface it sits on rather than to the nearest vertex. A mount without
    triangles is its vertices."""

    points = positions[mask]
    tris = np.asarray(triangles, dtype=np.int64).reshape(-1, 3)
    tris = tris[mask[tris].all(axis=1)]
    if not len(tris):
        return points
    corners = positions[tris]
    area = 0.5 * np.linalg.norm(np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1)
    if area.sum() <= 0:
        return points
    rng = np.random.default_rng(0)
    pick = rng.choice(len(corners), count, p=area / area.sum())
    root, r2 = np.sqrt(rng.random(count)), rng.random(count)
    spread = (corners[pick, 0] * (1 - root)[:, None] + corners[pick, 1] * (root * (1 - r2))[:, None]
              + corners[pick, 2] * (root * r2)[:, None])
    # `_nearest_gap` keeps at most SEAT_SAMPLES points of the mount, so the spread replaces the vertices rather than joining them
    return spread


def _nearest_gap(a: np.ndarray, b: np.ndarray) -> float:
    """The smallest distance from the part `a` to `b` (sampled, so it stays fast on dense parts). A k-d tree finds it
    exactly on the same sample points as the distance matrix of `_nearest_gap_matrix`, in a few milliseconds, not 0.7 s;
    Where the tree is missing it keeps the matrix."""

    a = a[:: max(1, len(a) // 400)]
    b = b[:: max(1, len(b) // SEAT_SAMPLES)]
    try:
        from lib import nearest_point
    except ImportError:  # no SciPy here
        return _nearest_gap_matrix(a, b)
    return nearest_point.smallest_distance(a, b)


def _nearest_gap_matrix(a: np.ndarray, b: np.ndarray) -> float:
    """`_nearest_gap` by chunked distance matrices (the same sample points)."""

    a = a[:: max(1, len(a) // 400)]
    b = b[:: max(1, len(b) // SEAT_SAMPLES)]
    best = np.inf
    b_square = (b * b).sum(axis=1)
    for chunk in np.array_split(a, max(1, len(a) // 100)):
        square = (chunk * chunk).sum(axis=1)[:, None] + b_square[None, :] - 2.0 * chunk @ b.T
        best = min(best, float(np.sqrt(max(square.min(), 0.0))))
    return best


# --------------------------------------------------------------------------------------------------
# GLB geometry without Blender (for the plan and the tests)

_COMPONENTS = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
_WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def _accessor(document: dict, binary: bytes, index: int) -> np.ndarray:
    accessor = document["accessors"][index]
    view = document["bufferViews"][accessor["bufferView"]]
    dtype = np.dtype(_COMPONENTS[accessor["componentType"]])
    width = _WIDTH[accessor["type"]]
    start = int(view.get("byteOffset", 0)) + int(accessor.get("byteOffset", 0))
    stride = int(view.get("byteStride", 0)) or dtype.itemsize * width
    count = int(accessor["count"])
    raw = np.frombuffer(binary, dtype=np.uint8, count=stride * (count - 1) + dtype.itemsize * width, offset=start)
    rows = np.lib.stride_tricks.as_strided(raw, shape=(count, dtype.itemsize * width), strides=(stride, 1))
    return np.ascontiguousarray(rows).view(dtype).reshape(count, width)


def _node_matrix(node: dict) -> np.ndarray:
    if "matrix" in node:
        return np.asarray(node["matrix"], dtype=float).reshape(4, 4).T
    matrix = np.eye(4)
    if "scale" in node:
        matrix = np.diag(list(node["scale"]) + [1.0]) @ matrix
    if "rotation" in node:
        x, y, z, w = node["rotation"]
        rotation = np.eye(4)
        rotation[:3, :3] = quaternion_matrix([w, x, y, z])
        matrix = rotation @ matrix
    if "translation" in node:
        translation = np.eye(4)
        translation[:3, 3] = node["translation"]
        matrix = translation @ matrix
    return matrix


def read_glb_geometry(path: Path) -> Tuple[np.ndarray, np.ndarray]:
    """Every mesh of a GLB in Blender space (glTF y-up turned z-up, as Blender's importer does): positions and triangles."""

    from lib.texture_lineage import _read_glb

    document, binary = _read_glb(Path(path))
    positions, triangles, offset = [], [], 0

    def visit(index: int, parent: np.ndarray) -> None:
        nonlocal offset
        node = document["nodes"][index]
        world = parent @ _node_matrix(node)
        if "mesh" in node:
            for primitive in document["meshes"][node["mesh"]]["primitives"]:
                if primitive.get("mode", 4) != 4:
                    continue
                p = _accessor(document, binary, primitive["attributes"]["POSITION"]).astype(float)
                p = p @ world[:3, :3].T + world[:3, 3]
                t = _accessor(document, binary, primitive["indices"]).reshape(-1, 3).astype(np.int64) if "indices" in primitive else np.arange(len(p)).reshape(-1, 3)
                positions.append(p)
                triangles.append(t + offset)
                offset += len(p)
        for child in node.get("children", []):
            visit(child, world)

    scene = document.get("scenes", [{}])[document.get("scene", 0)]
    for root in scene.get("nodes", range(len(document.get("nodes", [])))):
        visit(root, np.eye(4))
    p = np.concatenate(positions)
    # glTF (x, y up, z toward the viewer) -> Blender (x, -z, y)
    return np.stack([p[:, 0], -p[:, 2], p[:, 1]], axis=1), np.concatenate(triangles)


def plan(points: np.ndarray, triangles: np.ndarray, contract: dict, front: Optional[str] = None) -> dict:
    """What the Blender stage will do to a model, run on its arrays: the turn, the size and place, the cuts."""

    kind = contract["kind"]
    samples = surface_samples(points, triangles)
    turns = FRONT_TURNS[front] if front else facing_quarter_turns(samples, kind, contract.get("rules", {}).get("turret"))
    samples = rotate_quarter_turns(samples, turns)
    scale, offset = placement(samples, kind, contract)
    placed = samples * scale + offset
    out = {"quarter_turns": turns, "scale": scale, "offset": [float(v) for v in offset],
           "low": [float(v) for v in placed.min(axis=0)], "high": [float(v) for v in placed.max(axis=0)], "triangles": int(len(triangles))}
    if kind == "vehicle":
        out["turret_cut"] = turret_cut(placed, contract["rules"]["turret"])
        out["barrel_cut"] = barrel_cut(placed, out["turret_cut"]["cut_z"], contract["rules"]["barrel"])
    elif kind == "motorised":
        from lib import motorised

        vertices = rotate_quarter_turns(np.asarray(points, dtype=float), turns) * scale + offset
        rule = contract["rules"]["wheels"]
        wheels = motorised.road_wheels(vertices, triangles, rule)
        fitted = motorised.fitted_axles(placed, rule)
        if len(fitted) > len(wheels):
            wheels = fitted
            out["fused_wheels"] = len(wheels)
        out["wheels"] = [{"centre": w["centre"].tolist(), "radius": w["radius"]} for w in wheels]
        out["axle_problem"] = motorised.axle_problem(wheels, float((vertices[:, 0].max() + vertices[:, 0].min()) / 2))
    elif kind == "plane":
        from lib import static_propellers

        rule = contract["rules"]["propeller"]
        discs = static_propellers.wing_discs(placed) if rule else {}
        out["propeller_cut"] = None if discs else try_propeller_cut(placed, rule)
        if discs:
            out["wing_discs"] = discs
    elif kind == "artillery" and contract.get("thrower"):
        out["moving_parts"] = contract["thrower"]  # the file names them, so nothing is looked for
    elif kind == "artillery":
        out["barrel"] = gun_barrel(placed, contract["rules"]["barrel"])
        vertices = rotate_quarter_turns(np.asarray(points, dtype=float), turns) * scale + offset
        out["wheels"] = [{"centre": [round(float(v), 4) for v in w["centre"]], "radius": round(w["radius"], 4)}
                         for w in gun_wheels(vertices, np.asarray(triangles, dtype=np.int64), contract["rules"]["wheels"])]
    elif kind == "ship":
        out["draft"] = contract["waterline"]["draft_share"] * contract["size"]["source"]
    return out
