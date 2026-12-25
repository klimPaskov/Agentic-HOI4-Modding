"""Measure vanilla buildings, landmarks, ships, tanks, planes and towed guns, to set the static-model route's contracts.

Usage (from the repository root):

    py -3.13 -B .tools/3d_pipeline/calibrate_static_kinds.py ["<HOI4 install>"] --out .tools/3d_pipeline/config/static_kinds.json
    py -3.13 -B .tools/3d_pipeline/calibrate_static_kinds.py --kind artillery

`--kind` measures only the kinds named and keeps every other kind's block in the `--out` file as it is.

For each kind it reads a fixed set of vanilla models (`REFERENCES`) with `lib/pdx_binary.py` and
`lib/pdx_deform.py`, resolves their entity scale from `gfx/entities` and `gfx/models`, and writes what
`tripo/static_model.py` and the STATIC-* checks use, each with the files it came from:

- the size (the kind's main measure at runtime, the median over the set) and the entity scale;
- the triangle budget (the most detailed model of the set) and the texture size (the median);
- the shader, the specular level and the glossiness distribution of the set's specular maps;
- the `Collision` box (its share of the visible box), the bones, their rest places as a share of the visible box,
  and the locators of the kind's entity reference;
- the vanilla clip each role retargets, and the numbers of the split rules (turret, barrel, waterline).

Rerun after a game update. The game folder defaults to the one `.tools/lib/game.py` finds.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

PIPELINE = Path(__file__).resolve().parent
sys.path.insert(0, str(PIPELINE))

from lib import model_dds, pdx_binary, pdx_deform
from lib import static_kinds as sk

UNITS = "gfx/models/units"
# Vanilla's towed guns are building models: the gun entity (`artillery_gun_entity`, gfx/entities/units_artillery.asset) shows
# `unit_artillery_mesh` (gfx/entities/buildings.gfx), and vanilla's artillery entities attach it with a crew to an empty frame.
GUNS = "gfx/models/buildings"
# The road trucks. FIN_motorized_snow is a propeller-driven sled and motorized_frame is the crew attachment.
TRUCKS = [f"{UNITS}/vehicles/{tag}_motorized_01.mesh" for tag in ("generic", "GER", "SOV", "US")]
TRUCK = TRUCKS[0]
# The vanilla models each kind is measured on. Destroyed variants, jets, trains and the one-section wall are left out:
# they are not what the kind's Tripo model replaces. The artillery set is vanilla's two towed field guns (the generic gun and
# the British 25-pounder); its anti-tank guns are smaller guns and its super-heavy gun is a tracked self-propelled model.
REFERENCES = {
    "motorised": TRUCKS,
    "vehicle": [f"{UNITS}/tanks/{tag}_tank_light.mesh" for tag in ("ENG", "FRA", "generic", "GER", "ITA", "JAP", "SOV", "USA")]
    + [f"{UNITS}/tanks/FIN_light_armor.mesh"],
    "plane": [f"{UNITS}/planes/{tag}_plane_light.mesh" for tag in ("ENG", "FRA", "GER", "ITA", "JAP", "SOV", "USA")]
    + [f"{UNITS}/planes/FIN_light_plane_0.mesh", f"{UNITS}/planes/FIN_light_plane_2.mesh", f"{UNITS}/planes/JAP_light_plane_1.mesh",
       f"{UNITS}/planes/JAP_light_plane_3.mesh", f"{UNITS}/planes/generic_plane_light.mesh"],
    "ship": [f"{UNITS}/ships/generic_destroyer.mesh"],
    "building": [f"gfx/models/buildings/facility_{name}.mesh" for name in ("land", "air", "naval", "nuclear")],
    "landmark": [f"gfx/models/buildings/landmarks/landmark_{name}.mesh" for name in (
        "big_ben", "bojnice_castle", "colosseum", "cristo_redentor", "eiffel_tower", "forbidden_city", "hagia_sophia",
        "hakko_ichiu", "hofburg_palace", "kremlin", "nanjing_presidential_palace", "national_diet", "prague_castle",
        "reichstag", "sadabad_complex", "statue_of_liberty", "taj_mahal", "tokyo_imperial_palace", "volkshalle")],
    "artillery": [f"{GUNS}/artillery.mesh", f"{GUNS}/ENG_artillery.mesh"],
}
# Vanilla models a job may name as `size_reference` (they get a `size.per_model` row) without moving the kind's median size: a
# battleship sized to the destroyer, the only ship the median is measured on, reads as a fat destroyer beside it.
SIZE_EXTRAS = {
    "ship": [f"{UNITS}/ships/{name}.mesh" for name in ("generic_light_cruiser", "generic_heavy_cruiser", "generic_battleship", "generic_super_heavy_battleship", "generic_carrier")],
    "vehicle": [f"{UNITS}/tanks/{name}.mesh" for name in ("generic_tank_medium", "generic_tank_heavy", "ENG_tank_heavy", "SOV_tank_heavy", "GER_tank_heavy")],
    "plane": [f"{UNITS}/planes/{name}.mesh" for name in ("ENG_plane_medium", "generic_plane_medium", "generic_plane_heavy")],
}
# The triangle budget and texture size: the most detailed vanilla model of the whole kind, not only of the size set
# (a destroyer is the size a ship is drawn at, but vanilla draws ships with up to the budget of its most detailed one).
# Destroyed variants, test meshes and one-triangle formation frames are left out.
BUDGET_GLOBS = {
    "motorised": TRUCKS,
    "vehicle": [f"{UNITS}/tanks/*.mesh"],
    "plane": [f"{UNITS}/planes/*.mesh"],
    "ship": [f"{UNITS}/ships/*.mesh"],
    "building": ["gfx/models/buildings/*.mesh"],
    "landmark": ["gfx/models/buildings/landmarks/*.mesh"],
    # every towed gun vanilla draws with the gun skeleton (the field guns and the anti-tank guns; the frame is one triangle)
    "artillery": [f"{GUNS}/*artillery*.mesh", f"{GUNS}/*anti_tank*.mesh"],
}
BUDGET_SKIP = ("destroyed", "TEST_", "test_")
# A ship's waterline is measured over every vanilla ship with the two-bone contract, not only the size reference.
WATERLINE_REFERENCES = [f"{UNITS}/ships/generic_destroyer.mesh", f"{UNITS}/ships/support_ship.mesh", f"{UNITS}/ships/generic_freighter.mesh"]
# The model whose entity, skeleton, locators and clips the kind copies (the destroyer is the ship the size is measured
# for; the light tank's clips are the ones vanilla light tanks play; its death comes from a heavy tank, since light
# tanks have none).
ENTITY_REFERENCE = {
    "motorised": TRUCK,
    "vehicle": f"{UNITS}/tanks/GER_tank_light.mesh",
    "plane": f"{UNITS}/planes/ENG_plane_light.mesh",
    "ship": f"{UNITS}/ships/generic_destroyer.mesh",
    "building": "gfx/models/buildings/facility_land.mesh",
    "landmark": None,  # the landmark nearest the median size
    "artillery": f"{GUNS}/artillery.mesh",  # artillery_gun_entity, the gun every vanilla artillery entity attaches
}
CLIPS = {
    "motorised": {role: (TRUCK, f"{TRUCK[:-5]}_{anim}.anim") for role, anim in (("idle", "idle"), ("move", "moving"))},
    "vehicle": {"idle": (f"{UNITS}/tanks/GER_tank_light.mesh", f"{UNITS}/tanks/GER_tank_light_idle.anim"),
                "move": (f"{UNITS}/tanks/GER_tank_light.mesh", f"{UNITS}/tanks/GER_tank_light_moving.anim"),
                "attack": (f"{UNITS}/tanks/GER_tank_light.mesh", f"{UNITS}/tanks/GER_tank_light_attack.anim"),
                "death": (f"{UNITS}/tanks/GER_tank_heavy.mesh", f"{UNITS}/tanks/GER_tank_heavy_death.anim")},
    "plane": {"idle": (f"{UNITS}/planes/ENG_plane_light.mesh", f"{UNITS}/planes/fighter_default_idle.anim")},
    "ship": {role: (f"{UNITS}/ships/generic_destroyer.mesh", f"{UNITS}/ships/generic_destroyer_{role}.anim") for role in ("idle", "attack", "defend", "death")},
    "building": {},
    "landmark": {},
    # the generic gun's own clips; vanilla's gun has no death clip (artillery_gun_entity's death state plays idle)
    "artillery": {role: (f"{GUNS}/artillery.mesh", f"{GUNS}/artillery_{anim}.anim") for role, anim in (("idle", "idle"), ("move", "moving"), ("attack", "attack"))},
}
# The skeleton each kind rebuilds (vanilla's names). A tank keeps vanilla's hull and gun bones; its wheels are not rebuilt
# (a Tripo tank has no separate wheels). A ship keeps vanilla's two-bone contract; a plane vanilla's root plus a propeller.
SKELETON = {
    # Each detected road wheel gets its own pivot. The vanilla weapon and spare controls have no part to carry.
    "motorised": ["root", "chassi"],
    "vehicle": ["root", "tank_base", "chassie", "turret", "barrel_base", "barrel_tip", "wheel_suspention"],
    "plane": ["root"],
    "ship": ["root", "ship"],
    "building": [],
    "landmark": None,  # the majority of the set
    # the generic gun's five bones: the carriage on orient_base (its pivot is the trail's spade on the ground), both wheels on
    # wheel_base (the axle), the gun on barrel_base and its muzzle end on barrel_end (the muzzle locator's bone)
    "artillery": ["root", "orient_base", "wheel_base", "barrel_base", "barrel_end"],
}
# Bones a rigid part of the model follows wholly, and the part each is mounted on (STATIC-PART-GAP).
PARTS = {
    "motorised": {"body": "chassi"},
    # A Tripo barrel is one tube: it follows vanilla's barrel_base, the outer tube. Vanilla's barrel_tip is an inner tube
    # that slides back into it on the shot (most of the barrel's length), so a one-piece barrel on it all but vanishes.
    "vehicle": {"body": "chassie", "turret": "turret", "barrel": "barrel_base", "tracks": "wheel_suspention"},
    "plane": {"body": "root", "propeller": "propeller"},
    "ship": {"body": "ship"},
    "landmark": {"body": "root"},
    "building": {},
    # A Tripo gun's barrel is one tube: it follows barrel_base, which recoils it along its axis. Vanilla's barrel_end slides a
    # second, inner tube further back; a one-piece tube on it would sink into the gun, so barrel_end carries only the muzzle locator.
    "artillery": {"body": "orient_base", "wheels": "wheel_base", "barrel": "barrel_base"},
}
MOUNTS = {"vehicle": {"turret": "chassie", "barrel_base": "turret"}, "plane": {"propeller": "root"},
          "artillery": {"wheel_base": "orient_base", "barrel_base": "orient_base"}}
# Kit rules that vanilla cannot measure, each with its reason:
# - a rigid part may lift off its mount by 1 % of the main measure in a clip (half a pixel at game size);
# - a plane's propeller is looked for in the front fifth of the fuselage and ends where the disc narrows to 60 % of
#   its span (vanilla planes have no separate propeller part to measure);
# - a propeller turns 0.4 of a four-blade period a frame at most, so it never strobes backward, and at most 90 % of
#   the fastest vanilla air and naval joint (`deformation_calibration.json`, UNIT-ANIM-SPIN).
GAP_SHARE = 0.01
PROPELLER_RULE = {"search_share": 0.2, "width_threshold": 0.6, "source": "kit rule: vanilla planes have no separate propeller part"}


def _game_dir() -> Path:
    spec = importlib.util.spec_from_file_location("kit_game", PIPELINE.parent / "lib" / "game.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.game_dir()


def visible_points(mesh) -> np.ndarray:
    visible = ~mesh.collision if len(mesh.collision) else np.ones(len(mesh.positions), dtype=bool)
    return np.array([sk.to_blender(p) for p in mesh.positions[visible]])


def measure_mesh(game: Path, rel: str) -> dict:
    path = game / rel
    root = pdx_binary.read(path)
    summary = pdx_binary.summarize_mesh(root)
    mesh = pdx_deform.load_mesh(path)
    points = visible_points(mesh)
    low, high = points.min(axis=0), points.max(axis=0)
    shader_tris: Dict[str, int] = {}
    textures, most = {}, -1
    for stream in summary.streams:
        if stream.material_shader.lower() == "collision":
            continue
        shader_tris[stream.material_shader] = shader_tris.get(stream.material_shader, 0) + stream.triangles
        if stream.textures and stream.triangles > most:  # the body's maps, not a track strip's
            textures, most = stream.textures, stream.triangles
    collision = None
    if mesh.collision.any():
        box = np.array([sk.to_blender(p) for p in mesh.positions[mesh.collision]])
        names = [s.shape for s in summary.streams if s.material_shader.lower() == "collision"]
        collision = {"low": box.min(axis=0), "high": box.max(axis=0), "name": names[0] if names else "collisionShape"}
    heads = {name: sk.to_blender(head) for name, head in sk.bone_rest_heads(mesh).items()}
    parents = {name: (mesh.bones[p] if p >= 0 else None) for name, p in zip(mesh.bones, mesh.parents)}
    locators = []
    node = root.child("locator")
    for loc in (node.children if node is not None else []):
        p = loc.properties.get("p")
        parent = loc.properties.get("pa")
        if not p:
            continue
        local = sk.to_blender([float(v) for v in p])
        world = local + (heads.get(str(parent[0]), np.zeros(3)) if parent else 0)
        locators.append({"name": loc.name, "parent": str(parent[0]) if parent else None, "world": world})
    return {
        "rel": rel, "mesh": mesh, "points": points, "low": low, "high": high,
        "triangles": sum(s.triangles for s in summary.streams if s.material_shader.lower() != "collision"),
        "shaders": shader_tris, "textures": textures, "collision": collision, "bones": mesh.bones, "parents": parents,
        "heads": heads, "locators": locators, "skinned": mesh.skinned,
    }


def share_in_box(point, low, high) -> List[float]:
    span = np.maximum(np.asarray(high) - np.asarray(low), 1e-9)
    return [round(float(v), 4) for v in (np.asarray(point) - np.asarray(low)) / span]


def texture_stats(game: Path, measured: List[dict]) -> dict:
    """Largest diffuse size, and the specular maps' level (green) and glossiness (alpha) quantiles, averaged."""

    sizes, levels, quantiles, files = [], [], [], []
    for entry in measured:
        folder = (game / entry["rel"]).parent
        diffuse, specular = entry["textures"].get("diff"), entry["textures"].get("spec")
        if diffuse and (folder / diffuse).is_file():
            sizes.append(int(model_dds.read_header((folder / diffuse).read_bytes())["width"]))
        if specular and (folder / specular).is_file():
            try:
                pixels = model_dds.decode_top_level((folder / specular).read_bytes())
            except (ValueError, model_dds.DdsError):
                continue
            levels.append(float(np.median(pixels[..., 1])))
            alpha = pixels[..., 3].ravel().astype(float)
            quantiles.append(np.percentile(alpha, np.arange(101)))
            files.append(f"{(folder / specular).relative_to(game).as_posix()}")
    return {
        # the most detailed model's size, like the triangle budget: a generated atlas needs every texel vanilla allows
        "texture_size": int(max(sizes)) if sizes else 1024,
        "specular_level": int(round(float(np.median(levels)))) if levels else 32,
        "gloss_quantiles": [round(float(v), 2) for v in np.mean(quantiles, axis=0)] if quantiles else None,
        "texture_sources": files,
    }


def clip_entry(game: Path, mesh_rel: str, anim_rel: str) -> dict:
    anim = pdx_deform.load_anim(game / anim_rel)
    return {"mesh": mesh_rel, "anim": anim_rel, "fps": round(anim.fps, 4), "frames": anim.frames, "seconds": round((anim.frames - 1) / anim.fps, 3)}


def _width(points: np.ndarray, chosen: np.ndarray) -> float:
    return float(np.percentile(points[chosen, 0], 99) - np.percentile(points[chosen, 0], 1))


WHEEL_PREFIX = ("wheel_0", "wheel_1", "wheel_2")


def _wheel_shares(entry: dict):
    """(inner |x| as a share of the half-width, diameter as a share of the length, centre height as a share of the
    height) of each of a vanilla tank's wheel bones, from the vertices that bone carries."""

    mesh = entry["mesh"]
    points = np.array([sk.to_blender(p) for p in mesh.positions])
    dominant = mesh.joints[np.arange(len(mesh.joints)), np.argmax(mesh.weights, axis=1)]
    low, high = entry["low"], entry["high"]
    span, centre_x = high - low, (low[0] + high[0]) / 2
    rows = []
    for index, name in enumerate(mesh.bones):
        if not name.startswith(WHEEL_PREFIX):
            continue
        q = points[(dominant == index) & ~mesh.collision]
        if len(q) < 4:
            continue
        side = q[(q[:, 0] - centre_x) > 0] if ((q[:, 0] - centre_x) > 0).sum() >= len(q) / 3 else q
        e = np.ptp(side, axis=0)
        middle = (side.min(axis=0) + side.max(axis=0)) / 2
        radii = np.linalg.norm(side[:, 1:] - middle[1:], axis=1)
        rows.append((float(np.abs(q[:, 0] - centre_x).min() / (span[0] / 2)), float(max(e[1], e[2]) / span[1]),
                     float(((side[:, 2].min() + side[:, 2].max()) / 2 - low[2]) / span[2]),
                     float(radii.std() / radii.mean()) if radii.mean() > 0 else None,
                     sk.rim_coverage(side, middle),
                     sk.half_turn_mismatch(side, middle, max(e[1], e[2]) / 2)))
    return rows


TRACK_SHADER = "PdxMeshAdvancedAnim"


def track_tone(game: Path, rels: List[str]) -> dict:
    """The tone of vanilla's light tanks' tread textures: each one's mean brightness (Rec. 601 luma, over all its texels, the grousers and
    the gaps included) and mean colour, and the median over the tanks. A Tripo tank's tracks are painted in the hull's colour."""

    rows = {}
    for rel in rels:
        root = pdx_binary.read(game / rel)
        for shape in root.child("object").children:
            for m in shape.children:
                if m.name == "mesh" and m.child("material") is not None and m.child("material").properties.get("shader") == [TRACK_SHADER]:
                    texture = (game / rel).parent / str(m.child("material").properties["diff"][0])
                    if texture.is_file():
                        mean = model_dds.decode_top_level(texture.read_bytes()).astype(float)[..., :3].mean(axis=(0, 1))
                        rows[rel] = mean
    colours = np.array(list(rows.values()))
    luma = colours @ np.array([0.299, 0.587, 0.114])
    return {"luma": round(float(np.median(luma)), 2), "colour": [round(float(v), 1) for v in np.median(colours, axis=0)],
            "per_model": {rel: round(float(l), 2) for rel, l in zip(rows, luma)},
            "source": f"the mean texel of the PdxMeshAdvancedAnim diffuse texture of {len(rows)} vanilla light tanks, the median of their luma"}


def track_rules(game: Path, rel: str, tone_rels: Optional[List[str]] = None) -> dict:
    """How vanilla's light tank draws its scrolling tracks: the stream with `PdxMeshAdvancedAnim`, its UV v growing
    along the hull on the ground run (the density per main measure and its sign), and its tread texture (size and the
    number of links a tile, from the dark gaps along its rows)."""

    root = pdx_binary.read(game / rel)
    streams = [m for shape in root.child("object").children for m in shape.children
               if m.name == "mesh" and m.child("material") is not None and m.child("material").properties.get("shader") == [TRACK_SHADER]]
    mesh = streams[0]
    points = np.array([sk.to_blender(p) for p in np.asarray(mesh.properties["p"], dtype=float).reshape(-1, 3)])
    uv = np.asarray(mesh.properties["u0"], dtype=float).reshape(-1, 2)
    side = points[:, 0] > (points[:, 0].min() + points[:, 0].max()) / 2
    bottom = side & (points[:, 2] < points[side, 2].min() + 0.1 * np.ptp(points[side, 2]))
    slope = float(np.polyfit(points[bottom, 1], uv[bottom, 1], 1)[0])
    whole = visible_points(pdx_deform.load_mesh(game / rel))
    measure = sk.main_measure(whole, "vehicle")
    texture = (game / rel).parent / str(mesh.child("material").properties["diff"][0])
    pixels = model_dds.decode_top_level(texture.read_bytes()).astype(float)
    rows = pixels[..., :3].mean(axis=(1, 2))
    return {
        "shader": TRACK_SHADER,
        "v_per_measure": round(abs(slope) * measure, 4),
        "v_sign": 1.0 if slope > 0 else -1.0,
        "texture_size": [int(pixels.shape[1]), int(pixels.shape[0])],
        "links": sk.tread_links(rows),
        "source": f"{rel}: its {TRACK_SHADER} stream's v along the ground run, and the rows of {texture.name}",
        **({"tone": track_tone(game, tone_rels)} if tone_rels else {}),
    }


def wheel_rules(measured: List[dict]) -> dict:
    """The road-wheel and track rule (lib/static_kinds.running_gear), from vanilla's wheel bones, and its check on
    vanilla's own tanks: the share of their wheel-carried vertices it finds (recall) and of what it finds that is a wheel."""

    rows = [row for entry in measured for row in _wheel_shares(entry)]
    inner = [r[0] for r in rows]
    diameters = [r[1] for r in rows]
    road = sorted(diameters)[len(diameters) // 2]
    spreads = [r[3] for r in rows if r[3] is not None]
    rule = {
        "radius_spread": round(1.05 * max(spreads), 4),
        "rim_coverage": round(0.9 * min(r[4] for r in rows), 4),
        "symmetry": round(2.0 * max(r[5] for r in rows), 4),
        "x_share": round(0.9 * min(inner), 4),
        "diameter_share": [round(0.5 * min(diameters), 4), round(1.5 * max(diameters), 4)],
        "round_ratio": 1.67,
        "track_length_share": 0.5,
        "top_margin_share": 0.02,
        "road_wheel_diameter_share": round(road, 4),
        "source": f"{len(rows)} vanilla wheel bones: the innermost wheel at 0.9 of its share of the half-width, diameters from half the smallest to "
                  "1.5 times the largest, a vertex spread from the centre up to 1.05 times vanilla's widest, a rim reaching 0.9 of vanilla's least-covered sectors, half-turn symmetry within twice vanilla's worst unless the rim closes a circle; kit rules: round within 1.67, a track run is half the hull long, a wheel's top under the track's top",
    }
    validation = {}
    for entry in measured:
        mesh = entry["mesh"]
        visible = ~mesh.collision
        points = np.array([sk.to_blender(p) for p in mesh.positions])
        triangles = mesh.triangles[visible[mesh.triangles].all(axis=1)]
        found = sk.running_gear(points, triangles, rule)
        dominant = mesh.joints[np.arange(len(mesh.joints)), np.argmax(mesh.weights, axis=1)]
        truth = np.array([mesh.bones[j].startswith(WHEEL_PREFIX) if j >= 0 else False for j in dominant])
        chosen = np.concatenate([w["vertices"] for w in found["wheels"]]) if found["wheels"] else np.zeros(0, dtype=np.int64)
        if truth.any():
            validation[entry["rel"]] = {"wheels": len(found["wheels"]), "recall": round(float(np.isin(np.nonzero(truth)[0], chosen).mean()), 3),
                                        "precision": round(float(truth[chosen].mean()), 3) if len(chosen) else 0.0}
    rule["validation"] = validation
    return rule


def entity_particles(definitions: dict, reference: str) -> Optional[dict]:
    """The particles vanilla's entities of the reference's kind fire in each state (the set most of them fire), which the
    route writes into the model's entity and UNIT-PARTICLE-FOREIGN holds it to."""

    kin = sk.kin_entities(list(definitions["entity"]), reference)
    if not kin:
        return None
    states = sk.majority_particles([definitions["entity"][n]["text"] for n in kin])
    return {"states": {k: v for k, v in states.items() if v}, "entities": len(kin),
            "source": f"the particle set most of vanilla's {len(kin)} entities named like {reference} fire in each state"}


def vehicle_rules(game: Path, measured: List[dict]) -> dict:
    """The turret and barrel split thresholds, from vanilla's skinning: which vertices follow the turret, the barrel, the hull."""

    turret_shares, bottom_shares, barrel_shares, sources, turret_heights, barrel_lengths = [], [], [], [], [], []
    labelled = []
    for entry in measured:
        mesh = entry["mesh"]
        points, labels = labelled_samples(mesh)
        height = float(np.ptp(points[:, 2]))
        hull, turret = labels == "chassie", labels == "turret"
        barrel = np.isin(labels, ["barrel_base", "barrel_tip"])
        if hull.sum() < 200 or turret.sum() < 200:
            continue
        # the rule's own measure: the plan area of each height slice (sk.slice_areas), hull band against the slices
        # that are mostly turret
        edges = np.linspace(points[:, 2].min(), points[:, 2].max(), sk.SLICES + 1)
        areas = sk.slice_areas(points, edges, CELL_SHARE * float(np.ptp(points[:, 1])))
        bottom = float((np.percentile(points[turret, 2], 2) - points[:, 2].min()) / height)
        band = areas[max(int(0.75 * bottom * sk.SLICES) // 2, 1): max(int(0.75 * bottom * sk.SLICES), 2)]
        bins = np.clip(np.digitize(points[:, 2], edges) - 1, 0, sk.SLICES - 1)
        mostly = [k for k in range(sk.SLICES) if (bins == k).sum() > 20 and (turret | barrel)[bins == k].mean() > 0.8]
        if not mostly or not (band > 0).any():
            continue
        turret_shares.append(float(np.median(areas[mostly]) / np.median(band[band > 0])))
        bottom_shares.append(float((np.percentile(points[turret, 2], 2) - points[:, 2].min()) / height))
        turret_heights.append(float((np.percentile(points[turret, 2], 98) - np.percentile(points[turret, 2], 2)) / height))
        if barrel.sum() >= 50:
            barrel_shares.append(_width(points, barrel) / _width(points, turret))
            barrel_lengths.append(float(np.ptp(points[barrel, 1]) / np.ptp(points[turret, 1])))
        sources.append(entry["rel"])
        labelled.append((entry["rel"], points, labels))
    turret_share = float(np.median(turret_shares))
    barrel_share = float(np.median(barrel_shares))
    turret_rule = {
        "area_share": round(turret_share, 4),
        "area_threshold": round(math.sqrt(turret_share), 4),
        "search_from": round(0.75 * min(bottom_shares), 4),
        "cell_share": CELL_SHARE,
        "min_height_share": round(0.5 * min(turret_heights), 4),
        "source": f"plan area of the height slices that are mostly turret over the lower hull's (sk.slice_areas), over {len(sources)} vanilla light tanks; the threshold is their geometric middle, "
                  "the search starts at three quarters of the lowest turret bottom, and a turret is at least half as tall as the shortest",
    }
    # The rule run on vanilla's own tanks: the share of the surface it puts on the side vanilla's skinning does.
    validation = {}
    for rel, points, labels in labelled:
        try:
            cut = sk.turret_cut(points, turret_rule)["cut_z"]
        except ValueError as error:
            validation[rel] = str(error)
            continue
        upper = np.isin(labels, ["turret", "barrel_base", "barrel_tip"])
        judged = upper | (labels == "chassie")
        validation[rel] = round(float(((points[:, 2] >= cut) == upper)[judged].mean()), 4)
    turret_rule["validation"] = validation
    return {
        "turret": turret_rule,
        "barrel": {
            "width_share": round(barrel_share, 4),
            "width_threshold": round(math.sqrt(barrel_share), 4),
            "min_length_share": round(0.5 * min(barrel_lengths), 4),
            "source": f"barrel-weighted vs turret-weighted width over {len(barrel_shares)} vanilla light tanks; the threshold is their geometric middle; "
                      "a barrel is at least half as long, against its turret, as vanilla's shortest",
        },
    }


CELL_SHARE = 0.02  # plan-view grid cell, a share of the length: a tank's road wheel is about two cells


def labelled_samples(mesh, count: int = 60000):  # the count the Blender stage samples a model with
    """Surface samples of a vanilla mesh (Blender space) with the bone each sample's triangle follows most."""

    visible = ~mesh.collision
    triangles = mesh.triangles[visible[mesh.triangles].all(axis=1)]
    points = np.array([sk.to_blender(p) for p in mesh.positions])
    dominant = mesh.joints[np.arange(len(mesh.joints)), np.argmax(mesh.weights, axis=1)]
    a, b, c = (points[triangles[:, k]] for k in range(3))
    area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    rng = np.random.default_rng(7)
    chosen = rng.choice(len(triangles), size=count, p=area / area.sum())
    u, v = rng.random(count), rng.random(count)
    flip = u + v > 1
    u[flip], v[flip] = 1 - u[flip], 1 - v[flip]
    samples = a[chosen] + (b[chosen] - a[chosen]) * u[:, None] + (c[chosen] - a[chosen]) * v[:, None]
    labels = np.array([mesh.bones[j] if j >= 0 else "" for j in dominant[triangles[chosen, 0]]])
    return samples, labels


def ship_rules(game: Path, measured: List[dict]) -> dict:
    """The waterline: vanilla hulls end at z = 0; the beam there against the widest beam, and how far the keel goes below."""

    width_shares, drafts = [], []
    for entry in measured:
        pts = entry["points"]
        length = float(np.ptp(pts[:, 1]))
        near = pts[np.abs(pts[:, 2]) < 0.02 * length]
        hull = pts[pts[:, 2] < 0.6 * pts[:, 2].max()]
        if len(near) > 8:
            width_shares.append(float(np.ptp(near[:, 0]) / np.ptp(hull[:, 0])))
        drafts.append(float(-pts[:, 2].min() / length))
    return {"width_share": round(float(np.median(width_shares)), 4), "draft_share": round(float(np.median(drafts)), 4),
            "source": "beam at the waterline over the widest beam, and the keel's depth over the length, medians over " + ", ".join(e["rel"] for e in measured)}


def budget_models(game: Path, kind: str) -> List[dict]:
    """Every vanilla model of the kind (`BUDGET_GLOBS`) with a surface, for the triangle budget and texture size."""

    found = [measure_mesh(game, path.relative_to(game).as_posix()) for pattern in BUDGET_GLOBS[kind] for path in sorted(game.glob(pattern))
             if not any(skip in path.name for skip in BUDGET_SKIP)]
    return [e for e in found if e["triangles"] >= 200]


def _span(entry: dict) -> np.ndarray:
    return np.maximum(entry["high"] - entry["low"], 1e-9)


def collision_entry(measured: List[dict]) -> Optional[dict]:
    """The `Collision` box as shares of the visible box (medians), when most of the set carries one."""

    collisions = [e for e in measured if e["collision"]]
    if len(collisions) * 2 <= len(measured):
        return None
    shares = np.median([(e["collision"]["high"] - e["collision"]["low"]) / _span(e) for e in collisions], axis=0)
    centres = np.median([((e["collision"]["high"] + e["collision"]["low"]) / 2 - e["low"]) / _span(e) for e in collisions], axis=0)
    bottoms = np.median([(e["collision"]["low"][2] - e["low"][2]) / _span(e)[2] for e in collisions])
    names = [e["collision"]["name"] for e in collisions]
    return {"name": max(set(names), key=names.count), "size_share": [round(float(v), 4) for v in shares],
            "centre_share": [round(float(v), 4) for v in centres], "bottom_share": round(float(bottoms), 4),
            "source": f"Collision boxes of {len(collisions)} of {len(measured)} models, as shares of their visible box (medians)"}


def skeleton_entry(kind: str, measured: List[dict], ref_entry: dict) -> tuple:
    """The kind's bones (rest places as shares of the visible box, medians) and the reference's locators on them."""

    bones = SKELETON[kind]
    if bones is None:
        counts: Dict[int, int] = {}
        for e in measured:
            counts[len(e["bones"])] = counts.get(len(e["bones"]), 0) + 1
        common = max(counts, key=lambda n: (counts[n], -n))
        bones = ["root"] if common == 1 else []
    skeleton = []
    for bone in bones:
        holders = [e for e in measured if bone in e["heads"]] or ([ref_entry] if bone in ref_entry["heads"] else [])
        share = [round(float(v), 4) for v in np.median([share_in_box(e["heads"][bone], e["low"], e["high"]) for e in holders], axis=0)] if holders else [0.5, 0.5, 0.0]
        parent = ref_entry["parents"].get(bone) if bone in ref_entry["parents"] else (skeleton[-1]["name"] if skeleton else None)
        skeleton.append({"name": bone, "parent": parent, "head_share": share})
    locators = [{"name": loc["name"], "parent": loc["parent"], "share": share_in_box(loc["world"], ref_entry["low"], ref_entry["high"])}
                for loc in ref_entry["locators"] if not (loc["parent"] and loc["parent"] not in bones)]
    return skeleton, locators


def contract_role_aliases(game: Path, definitions: dict, clips: dict) -> dict:
    """A ship keeps only the roles vanilla's ships with the same two-bone contract play (`WATERLINE_REFERENCES` whose
    skeleton is `root` and `ship`: the support ship and the freighter play idle and death). The destroyer's attack and
    defend differ from its idle only by a gun turret's traverse, which a one-piece hull has not got, so a reviewer saw
    an attack that looks like idle. The entity plays idle for them, and its muzzle and water events show the shot."""

    played = set()
    for rel in WATERLINE_REFERENCES:
        mesh = pdx_deform.load_mesh(game / rel)
        if sorted(mesh.bones) != ["root", "ship"]:
            continue
        for entry in definitions["pdxmesh"].values():
            if entry.get("file", "").lower() == rel.lower():
                played.update(entry["animations"])
    return {role: "idle" for role in clips if played and role not in played}


def role_aliases(game: Path, clips: dict, bones: List[str]) -> dict:
    """Roles whose vanilla clips move the kind's own bones the same way (UNIT-ANIM-SAME's measure on the reference,
    with only the surface those bones carry): the later role is dropped, and the entity plays the earlier one for it.

    The destroyer's attack and defend differ only in a gun turret's turn; on a hull that is one rigid part they are one clip.
    """

    from lib import pdx_motion

    aliases: Dict[str, str] = {}
    roles = list(clips)
    for index, role in enumerate(roles):
        for earlier in roles[:index]:
            if earlier in aliases or role in aliases or clips[role]["mesh"] != clips[earlier]["mesh"]:
                continue
            mesh = pdx_deform.load_mesh(game / clips[role]["mesh"])
            dominant = mesh.joints[np.arange(len(mesh.joints)), np.argmax(mesh.weights, axis=1)]
            keep = np.isin(dominant, [i for i, name in enumerate(mesh.bones) if name in bones]) & ~mesh.collision
            if keep.sum() < 3:
                continue
            index_of = -np.ones(len(keep), dtype=np.int64)
            index_of[keep] = np.arange(int(keep.sum()))
            triangles = index_of[mesh.triangles[keep[mesh.triangles].all(axis=1)]]
            part = pdx_deform.SkinnedMesh(positions=mesh.positions[keep], triangles=triangles, joints=mesh.joints[keep], weights=mesh.weights[keep],
                                          bones=mesh.bones, parents=mesh.parents, inverse_bind=mesh.inverse_bind, skinned=mesh.skinned,
                                          collision=mesh.collision[keep], shape=mesh.shape[keep], normals=mesh.normals[keep])
            first, second = (pdx_deform.load_anim(game / clips[name]["anim"]) for name in (earlier, role))
            larger = max(pdx_motion.motion_amount(part, first), pdx_motion.motion_amount(part, second))
            if larger > 0 and pdx_motion.clip_distance(part, first, second) < pdx_motion.SAME_RATIO * larger:
                aliases[role] = earlier
    return aliases


def nearest_tall(kind: str, measured: List[dict], rows: List[dict], runtime: float) -> Optional[dict]:
    if kind != "landmark":
        return None
    tall = [r for r, e in zip(rows, measured) if r["runtime"] and sk.tall_and_thin(e["points"])]
    if not tall:
        return None
    best = min(tall, key=lambda r: abs(r["runtime"] - runtime))
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in best.items()}


def tall_base_entry(kind: str, measured: List[dict]) -> Optional[dict]:
    """How wide a base vanilla's tall and thin landmarks stand on, as a share of their height (the widest is the bound)."""

    if kind != "landmark":
        return None
    rows = []
    for entry in measured:
        if sk.tall_and_thin(entry["points"]):
            span = np.ptp(entry["points"], axis=0)
            base = float(max(span[0], span[1]))
            rows.append({"rel": entry["rel"], "height": round(float(span[2]), 4), "base": round(base, 4), "share": round(base / float(span[2]), 4)})
    if not rows:
        return None
    return {"max_share": max(r["share"] for r in rows), "models": rows,
            "about": "a tall and thin landmark is sized on its height unless its largest horizontal side is over max_share of that height, then on the base (largest side / max_share)"}


# A vehicle's height and footprint may exceed its vanilla reference's by this share (kit rule: under a pixel of the
# reference's height at game size, so a model never reads taller than vanilla's beside it).
SPAN_MARGIN = 0.05


def size_row(entry: dict, kind: str, definitions) -> dict:
    """One vanilla model's row in `size.per_model`: its main measure, entity scale and runtime measure, and for a vehicle or a towed gun its
    footprint (the square root of its length times width), which a job naming the model is sized to (sk.with_size_reference)."""

    scale = sk.entity_scale(definitions, entry["rel"])
    measure = sk.main_measure(entry["points"], kind)
    row = {"rel": entry["rel"], "measure": measure, "scale": scale["scale"] if scale else None,
           "runtime": measure * scale["scale"] if scale else None}
    if kind in ("vehicle", "artillery", "motorised"):
        row["footprint"] = sk.footprint(entry["points"])
    return row


def span_bound_entry(kind: str, measured: List[dict], nearest_rel: str) -> Optional[dict]:
    """A vehicle's height and footprint (the square root of its length times its width) as shares of its own main
    measure, on the vanilla model nearest the kind's median size (the one the game-size sheet draws beside it)."""

    if kind != "vehicle":
        return None
    entry = next(e for e in measured if e["rel"] == nearest_rel)
    span = np.ptp(entry["points"], axis=0)
    measure = sk.main_measure(entry["points"], kind)
    return {"reference": nearest_rel, "height_share": round(float(span[2]) / measure, 4),
            "footprint_share": round(float(math.sqrt(span[0] * span[1])) / measure, 4), "margin": SPAN_MARGIN,
            "about": "a vehicle whose height or footprint (square root of length x width) is over the reference's share of the main measure, plus the margin, is sized on that span instead; kit rule margin: under a pixel at game size"}


GEAR_BONE = "wheel_suspention"  # vanilla's bone for a tank's tracks; its wheels hang directly under it
GEAR_CLIPS = ("idle", "moving", "attack")  # every clip but the death keeps the tank on the ground


def move_ground_entry(game: Path, measured: List[dict]) -> dict:
    """How far vanilla's light tanks' running gear (tracks and wheels, `sk.gear_points`) leaves or sinks into the ground
    in their idle, move and attack: the largest offset of its lowest point from where it rests, as a share of the visible
    height. Vanilla's move bounces the whole tank, tracks with it, through `tank_base`, and the route plays that bounce
    as vanilla's, so a made tank's tracks may travel as far as vanilla's do."""

    rows = {}
    for entry in measured:
        mesh = entry["mesh"]
        visible = ~mesh.collision if len(mesh.collision) else np.ones(len(mesh.positions), dtype=bool)
        chosen = sk.gear_points(mesh, visible, GEAR_BONE)
        if chosen is None:
            continue
        rest = float(mesh.positions[chosen][:, 1].min())
        worst = 0.0
        for clip in GEAR_CLIPS:
            anim_path = game / entry["rel"].replace(".mesh", f"_{clip}.anim")
            if anim_path.is_file():
                lowest = np.array(sk.gear_lowest_per_frame(mesh, chosen, pdx_deform.load_anim(anim_path)))
                worst = max(worst, float(np.abs(lowest - rest).max()))
        if worst > 0:
            rows[entry["rel"]] = round(worst / float(np.ptp(entry["points"][:, 2])), 4)
    return {"max_share": max(rows.values()), "per_model": rows,
            "source": "the most the running gear's lowest point (tracks and wheels) leaves or sinks into the ground in vanilla light tanks' idle, moving and attack clips, as a share of the height; vanilla's move bounces the whole tank through tank_base"}


GUN_WHEEL = "wheel_base"  # vanilla's towed guns carry both road wheels on this bone
GUN_BARREL = ("barrel_pivot", "barrel_base", "barrel_end")  # the bones that carry vanilla's barrel, its sleeve and cradle
GUN_TUBE, GUN_CARRIAGE = "barrel_end", "orient_base"  # the tube the muzzle locator rides on, and the carriage it recoils against
# Kit rules for a towed gun, each with its reason:
# - a barrel keeps within twice its muzzle's size back to the cradle (as a tank's barrel, sk.barrel_cut);
# - at the attack's last frame the barrel is back within a tenth of its recoil (vanilla's is back at rest);
# - the model's barrel is one rigid tube cut where it meets the cradle, so it slides back at most half its own length:
#   vanilla's tube telescopes into a sleeve that recoils too, and a one-piece barrel sliding further pokes out behind
#   the breech;
# - a towed gun has no track run: the wheel rule's track length is out of reach (a long trail leg is not a track).
BARREL_GROWTH = 2.0
RECOIL_RETURN = 0.1
RECOIL_BARREL_SHARE = 0.3
NO_TRACKS = 2.0


def _gun_parts(entry: dict) -> Tuple[np.ndarray, np.ndarray]:
    """All the mesh's positions (Blender space) and each vertex's dominant bone index."""

    mesh = entry["mesh"]
    points = np.array([sk.to_blender(p) for p in mesh.positions])
    return points, mesh.joints[np.arange(len(mesh.joints)), np.argmax(mesh.weights, axis=1)]


def _gun_wheel_sides(entry: dict) -> List[np.ndarray]:
    """The visible vertices of each of a vanilla gun's two wheels (left, +x, first): the wheel bone's, split at the middle."""

    mesh = entry["mesh"]
    points, dominant = _gun_parts(entry)
    wheel = (dominant == mesh.bones.index(GUN_WHEEL)) & ~mesh.collision
    middle = (entry["low"][0] + entry["high"][0]) / 2
    return [points[wheel & (points[:, 0] > middle)], points[wheel & (points[:, 0] < middle)]]


def road_wheel_rule(measured: List[dict], truck: bool = False) -> dict:
    """Measure separate road wheels on guns and trucks. A truck's wheel_03 to wheel_07 carry the canvas cover.
    Only the front, back and optional tandem axle carry road wheels."""

    bones = ("wheel_01", "wheel_02", "wheel_08") if truck else (GUN_WHEEL,)
    rows = []
    for entry in measured:
        span, centre_x = entry["high"] - entry["low"], (entry["low"][0] + entry["high"][0]) / 2
        points, dominant = _gun_parts(entry)
        wheels = [(dominant == i) & ~entry["mesh"].collision for i, name in enumerate(entry["bones"]) if name in bones]
        for q in (points[wheel & (sign * (points[:, 0] - centre_x) > 0)] for wheel in wheels for sign in (1, -1)):
            if len(q) < 4:
                continue
            e = np.ptp(q, axis=0)
            middle = (q.min(axis=0) + q.max(axis=0)) / 2
            radii = np.linalg.norm(q[:, 1:] - middle[1:], axis=1)
            rows.append((float(np.abs(q[:, 0] - centre_x).min() / (span[0] / 2)), float(max(e[1], e[2]) / span[1]),
                         float(radii.std() / radii.mean()), sk.rim_coverage(q, middle), sk.half_turn_mismatch(q, middle, max(e[1], e[2]) / 2)))
    diameters = [r[1] for r in rows]
    rule = {
        "radius_spread": round(1.05 * max(r[2] for r in rows), 4),
        "rim_coverage": round(0.9 * min(r[3] for r in rows), 4),
        "symmetry": round(2.0 * max(r[4] for r in rows), 4),
        "x_share": round(0.9 * min(r[0] for r in rows), 4),
        "diameter_share": [round(0.5 * min(diameters), 4), round(1.5 * max(diameters), 4)],
        "round_ratio": 1.67,
        "track_length_share": NO_TRACKS,
        "top_margin_share": 0.02,
        "source": f"{len(rows)} vanilla {'truck' if truck else 'towed-gun'} wheels ({', '.join(bones)} on each side), the innermost at 0.9 of its share of the half-width, diameters from half the smallest to "
                  "1.5 times the largest, a vertex spread up to 1.05 times vanilla's widest, a rim reaching 0.9 of vanilla's least-covered sectors, half-turn symmetry within twice vanilla's worst unless the rim closes a circle; "
                  "kit rules as the tank's wheel rule, and no track run",
    }
    validation = {}
    for entry in measured:
        mesh = entry["mesh"]
        points, dominant = _gun_parts(entry)
        triangles = mesh.triangles[(~mesh.collision)[mesh.triangles].all(axis=1)]
        if truck:
            from lib import motorised

            found = motorised.road_wheels(points, triangles, rule)
        else:
            found = sk.gun_wheels(points, triangles, rule)
        truth = np.isin(dominant, [i for i, name in enumerate(mesh.bones) if name in bones]) & ~mesh.collision
        chosen = np.concatenate([w["vertices"] for w in found]) if found else np.zeros(0, dtype=np.int64)
        validation[entry["rel"]] = {"wheels": len(found), "recall": round(float(np.isin(np.nonzero(truth)[0], chosen).mean()), 3),
                                    "precision": round(float(truth[chosen].mean()), 3) if len(chosen) else 0.0}
    rule["validation"] = validation
    return rule


def gun_barrel_rule(measured: List[dict], reference: str) -> dict:
    """The towed gun's barrel rule (sk.gun_barrel): the walk run on vanilla's guns with no length bound gives each one's
    barrel length (a share of the gun's length) and muzzle size (a share of its width); a barrel is at least half as
    long as vanilla's shortest, and a muzzle at most twice vanilla's widest. Checked on vanilla's own guns: the share of the
    surface the rule puts on the barrel that vanilla's barrel bones carry, and the barrel's length."""

    provisional = {"growth": BARREL_GROWTH, "min_length_share": 0.0, "max_width_share": 1.0}
    found = {}
    for entry in measured:
        samples, labels = labelled_samples(entry["mesh"])
        found[entry["rel"]] = (samples, labels, sk.gun_barrel(samples, provisional))
    lengths = {rel: b["length"] / float(np.ptp(s[:, 1])) for rel, (s, _l, b) in found.items()}
    widths = {rel: b["muzzle_size"] / float(np.ptp(s[:, 0])) for rel, (s, _l, b) in found.items()}
    rule = {"growth": BARREL_GROWTH, "min_length_share": round(0.5 * min(lengths.values()), 4), "max_width_share": round(min(1.0, 2.0 * max(widths.values())), 4)}
    validation = {}
    for rel, (samples, labels, _barrel) in found.items():
        barrel = sk.gun_barrel(samples, rule)
        marked = sk.in_barrel(samples, barrel)
        truth = np.isin(labels, GUN_BARREL)
        validation[rel] = {"length": round(barrel["length"], 4), "length_share": round(lengths[rel], 4), "elevation_degrees": barrel["elevation_degrees"],
                           "precision": round(float(truth[marked].mean()), 3) if marked.any() else 0.0}
    rule.update({
        "reference_axis": [round(float(v), 4) for v in found[reference][2]["axis"]],
        "validation": validation,
        "source": f"sk.gun_barrel on {len(found)} vanilla towed guns: the barrel at least half the shortest one's share of the gun's length, the muzzle at most twice the widest one's share of its width; "
                  f"reference_axis is {reference}'s bore (its recoil is measured along it); kit rule: within {BARREL_GROWTH:g} times the muzzle's size to the cradle",
    })
    return rule


def _gun_turns(mesh, anim, bone: str) -> np.ndarray:
    motion = sk.local_motion(mesh, anim)
    q = np.asarray(motion[bone]["q"])
    return np.unwrap(2 * np.arctan2(q[:, 1] * np.sign(q[:, 0] + 1e-12), np.abs(q[:, 0])))


def vanilla_clip_rule(game: Path, kind: str, measured: List[dict]) -> dict:
    """Which of the unit rules about whole clips vanilla's own models of the kind fail: the roles whose clip moves no joint
    (UNIT-ANIM-STATIC) and the pairs of roles whose clips are nearer than `pdx_motion.SAME_RATIO` of the larger one's
    motion (UNIT-ANIM-SAME), each with its measured share. A towed gun's idle stands still, and its attack and move differ
    from the idle only by a small part (the barrel's recoil, the wheels' turn), which the kind's own rules check instead."""

    from lib import pdx_motion

    anims = {role: pdx_deform.load_anim(game / anim) for role, (_mesh, anim) in CLIPS[kind].items()}
    joints = {role: len(pdx_binary.summarize_anim(pdx_binary.read(game / anim)).animated_joints) for role, (_mesh, anim) in CLIPS[kind].items()}
    pairs: Dict[str, Dict[str, float]] = {}
    roles = list(anims)
    for entry in measured:
        mesh = entry["mesh"]
        motion = {role: pdx_motion.motion_amount(mesh, anim) for role, anim in anims.items()}
        for i, first in enumerate(roles):
            for second in roles[i + 1:]:
                larger = max(motion[first], motion[second])
                if larger <= 0:
                    continue
                share = pdx_motion.clip_distance(mesh, anims[first], anims[second]) / larger
                if share < pdx_motion.SAME_RATIO:
                    pairs.setdefault(f"{first}+{second}", {})[entry["rel"]] = round(share, 4)
    return {"still": sorted(role for role, count in joints.items() if count == 0), "same_pairs": pairs,
            "source": "vanilla's own clips of the kind on its reference models: roles whose clip animates no joint, and role pairs nearer than "
                      f"{pdx_motion.SAME_RATIO:.0%} of the larger clip's motion (pdx_motion.clip_distance). check_unit_files does not fail a model of the kind "
                      "for what vanilla's own models do; the kind's own rules (STATIC-RECOIL, STATIC-WHEELS) check what sets the clips apart"}


def gun_motion_rules(game: Path, measured: List[dict], barrel_rule: dict) -> dict:
    """What vanilla's towed guns do in their clips: how far the wheels leave or sink into the ground in any clip (a share of
    the height), how far the rim travels in the move (a share of the main measure), and how far the barrel recoils along
    its own axis in the attack (a share of its length)."""

    ground, rims, recoils = {}, {}, {}
    for entry in measured:
        rel, mesh = entry["rel"], entry["mesh"]
        inverse = np.array([ib if abs(np.linalg.det(ib)) > 1e-9 else np.eye(4) for ib in mesh.inverse_bind])
        skinnable = type(mesh)(**{**mesh.__dict__, "inverse_bind": inverse})
        _points, dominant = _gun_parts(entry)
        wheel = (dominant == mesh.bones.index(GUN_WHEEL)) & ~mesh.collision
        rest_low = float(np.array([sk.to_blender(p) for p in mesh.positions[wheel]])[:, 2].min())
        height = float(np.ptp(entry["points"][:, 2]))
        worst = 0.0
        for clip in ("idle", "moving", "attack"):
            anim_path = game / rel.replace(".mesh", f"_{clip}.anim")
            if not anim_path.is_file():
                continue
            anim = pdx_deform.load_anim(anim_path)
            matrices = pdx_deform.skinning_matrices(skinnable, anim)
            lowest = [float(pdx_deform.skin(skinnable, matrices[f])[wheel][:, 1].min()) for f in range(matrices.shape[0])]
            worst = max(worst, float(np.abs(np.asarray(lowest) - rest_low).max()) / height)
            if clip == "moving":
                radius = float(np.mean([np.linalg.norm(q[:, 1:] - ((q.min(axis=0) + q.max(axis=0)) / 2)[1:], axis=1).max() for q in _gun_wheel_sides(entry)]))
                turned = float(np.abs(np.diff(_gun_turns(mesh, anim, GUN_WHEEL))).sum())
                rims[rel] = round(turned * radius / sk.main_measure(entry["points"], "artillery"), 4)
            if clip == "attack":
                samples, _labels = labelled_samples(mesh)
                axis = sk.gun_barrel(samples, barrel_rule)["axis"]
                recoils[rel] = round(float(sk.tube_recoil(mesh, anim, axis, GUN_TUBE, GUN_CARRIAGE).max()) / sk.main_measure(entry["points"], "artillery"), 4)
        ground[rel] = round(worst, 4)
    return {
        "move_ground": {"max_share": max(ground.values()), "per_model": ground,
                        "source": f"the most the {GUN_WHEEL} bone's lowest point leaves or sinks into the ground in vanilla towed guns' idle, moving and attack clips, as a share of the height"},
        "wheel_turn": {"min_rim_share": round(0.5 * min(rims.values()), 4), "per_model": rims,
                       "source": f"how far the wheel rim travels in vanilla towed guns' moving clips ({GUN_WHEEL}'s turn about its axle times the wheel's radius) as a share of the main measure; at least half the least"},
        "recoil": {"min_share": round(0.5 * min(recoils.values()), 4), "return_share": RECOIL_RETURN, "max_barrel_share": RECOIL_BARREL_SHARE,
                   "tube": GUN_TUBE, "carriage": GUN_CARRIAGE, "per_model": recoils,
                   "source": f"the tube's ({GUN_TUBE}) furthest move back along the bore (sk.gun_barrel) against the carriage ({GUN_CARRIAGE}) in vanilla towed guns' attack clips (sk.tube_recoil), "
                             f"as a share of the main measure; at least half the least; kit rules: back within {RECOIL_RETURN:.0%} at the last frame, "
                             f"and at most {RECOIL_BARREL_SHARE:.0%} of the model's own barrel length (a one-piece barrel sliding further pokes out behind the breech)"},
    }


def add_kind_rules(contract: dict, game: Path, measured: list, definitions: dict, entity_name: str, reference: str, turn_limit: float) -> None:
    """The kind's own rules added to its contract: a tank's turret, wheels, tracks and ground, a plane's propeller, a ship's
    waterline, a towed gun's barrel, wheels and motion."""

    kind = contract["kind"]
    if kind == "vehicle":
        contract["rules"] = vehicle_rules(game, measured)
        contract["rules"]["wheels"] = wheel_rules(measured)
        contract["rules"]["tracks"] = track_rules(game, ENTITY_REFERENCE["vehicle"], [e["rel"] for e in measured])
        speed = re.search(r"texture_anim_speed\s*=\s*([0-9.]+)", definitions["entity"][entity_name]["text"])
        contract["rules"]["tracks"]["texture_anim_speed"] = float(speed.group(1)) if speed else None
        contract["rules"]["move_ground"] = move_ground_entry(game, measured)
    if kind == "plane":
        contract["rules"] = {"propeller": PROPELLER_RULE}
        contract["extra_bones"] = ["propeller"]
        spin = min(0.9 * turn_limit, 0.4 * 360 / 4)
        contract["spin"] = {"degrees_per_frame": round(spin, 2), "axis": [0.0, 1.0, 0.0],
                            "source": f"kit rule: 0.4 of a four-blade period and at most 90 % of vanilla's fastest air and naval joint ({turn_limit:.1f} degrees a frame)"}
    if kind == "ship":
        contract["waterline"] = ship_rules(game, [measure_mesh(game, rel) for rel in WATERLINE_REFERENCES])
    if kind == "artillery":
        contract["rules"] = {"barrel": gun_barrel_rule(measured, reference), "wheels": road_wheel_rule(measured)}
        contract["rules"].update(gun_motion_rules(game, measured, contract["rules"]["barrel"]))
        contract["rules"]["vanilla_clips"] = vanilla_clip_rule(game, kind, measured)
    if kind == "motorised":
        contract["rules"] = {"wheels": road_wheel_rule(measured, truck=True)}


def calibrate(game: Path, only: Optional[List[str]] = None) -> dict:
    definitions = sk.scan_definitions(game)
    turn_limit = json.loads((PIPELINE / "config" / "deformation_calibration.json").read_text(encoding="utf-8"))["groups"]["air_naval"]["turn_per_frame"]["value"]
    kinds = {}
    for kind, refs in REFERENCES.items():
        if only and kind not in only:
            continue
        measured = [measure_mesh(game, rel) for rel in refs if (game / rel).is_file()]
        rows = [size_row(entry, kind, definitions) for entry in measured]
        with_scale = [r for r in rows if r["runtime"]]
        runtime = float(np.median([r["runtime"] for r in with_scale]))
        reference = ENTITY_REFERENCE[kind] or min(with_scale, key=lambda r: abs(r["runtime"] - runtime))["rel"]
        ref_entry = next(e for e in measured if e["rel"] == reference)
        ref_scale = sk.entity_scale(definitions, reference)
        entity_name = ref_scale["entities"][0]
        source = runtime / ref_scale["scale"]
        main = [sk.main_measure(e["points"], kind) for e in measured]
        centre = np.median([((e["low"] + e["high"]) / 2) / m for e, m in zip(measured, main)], axis=0)
        ground = float(np.median([e["low"][2] / m for e, m in zip(measured, main)]))
        shaders: Dict[str, int] = {}
        for e in measured:
            for shader, tris in e["shaders"].items():
                shaders[shader] = shaders.get(shader, 0) + tris
        budget_set = budget_models(game, kind)
        budget = max(budget_set, key=lambda e: e["triangles"])
        collision = collision_entry(measured)
        skeleton, locators = skeleton_entry(kind, measured, ref_entry)
        clips = {role: clip_entry(game, *pair) for role, pair in CLIPS[kind].items()}
        # A towed gun's attack is a short recoil in a clip of 46 frames: on artillery.mesh its distance from the idle
        # (pdx_motion.clip_distance, 0.018) is under the SAME ratio of its motion (0.12 x 0.212), yet vanilla's gun entity
        # plays its own attack in attack, defend and support_attack. The kind keeps it.
        # A truck's main difference is the wheel spin. Its wheel bones are fitted to the GLB after calibration.
        aliases = role_aliases(game, clips, [bone["name"] for bone in skeleton]) if kind not in ("artillery", "motorised") else {}
        if kind == "ship":
            aliases.update(contract_role_aliases(game, definitions, clips))
        clips = {role: clip for role, clip in clips.items() if role not in aliases}
        stats = texture_stats(game, measured)
        stats["texture_size"] = texture_stats(game, budget_set)["texture_size"]
        if stats["gloss_quantiles"] is None and kind == "building":
            # vanilla facilities ship no specular map of their own; buildings take the landmarks' (the nearest kind)
            stats.update({k: v for k, v in texture_stats(game, [measure_mesh(game, rel) for rel in REFERENCES["landmark"]]).items() if k != "texture_size"})
        contract = {
            "kind": kind,
            "references": [e["rel"] for e in measured],
            "size": {
                "measure": {"vehicle": "area the map camera sees (square root)", "motorised": "area the map camera sees (square root)",
                            "artillery": "area the map camera sees (square root)", "ship": "length", "plane": "wingspan", "building": "area the map camera sees (square root)", "landmark": "largest side, or height when tall and thin (its base at most vanilla's widest share of it)"}[kind],
                "runtime": round(runtime, 4),
                "source": round(source, 4),
                "centre_share": [round(float(v), 4) for v in centre],
                "ground_share": round(ground, 4),
                "per_model": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in rows],
                # the vanilla model nearest the median size: the game-size review sheet draws the model beside it
                "nearest": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in min(with_scale, key=lambda r: abs(r["runtime"] - runtime)).items()},
                # a tall and thin landmark is compared with the tall and thin vanilla one nearest the median size
                "nearest_tall": nearest_tall(kind, measured, rows, runtime),
                "tall_base": tall_base_entry(kind, measured),
                "span_bound": span_bound_entry(kind, measured, min(with_scale, key=lambda r: abs(r["runtime"] - runtime))["rel"]),
                "about": "runtime = main measure x entity scale; the model is exported at runtime / the reference entity's scale",
            },
            "entity": {"reference": entity_name, "mesh": reference, "scale": ref_scale["scale"], "file": definitions["entity"][entity_name]["source"],
                       "entity_scale": float(definitions["entity"][entity_name].get("scale", 1.0)),
                       "pdxmesh_scale": float(definitions["pdxmesh"][definitions["entity"][entity_name]["pdxmesh"]].get("scale", 1.0)),
                       "pdxmesh": definitions["entity"][entity_name]["pdxmesh"],
                       "particles": entity_particles(definitions, entity_name)},
            "triangle_budget": {"value": int(budget["triangles"]), "mesh": budget["rel"], "models": len(budget_set)},
            "shader": max(shaders, key=shaders.get),
            **stats,
            "collision": collision,
            "skeleton": {"bones": skeleton, "source": "rest places as shares of the visible box, medians over the models that have the bone"},
            "locators": locators,
            "clips": clips,
            "role_aliases": aliases,
            "parts": PARTS[kind] if skeleton else {},
            "mounts": MOUNTS.get(kind, {}),
            "rigid": {"max_gap_share": GAP_SHARE, "source": "kit rule: half a pixel at game size"} if skeleton else None,
        }
        add_kind_rules(contract, game, measured, definitions, entity_name, reference, turn_limit)
        extras = [measure_mesh(game, rel) for rel in SIZE_EXTRAS.get(kind, []) if (game / rel).is_file()]
        extra_rows = [size_row(entry, kind, definitions) for entry in extras]
        contract["size"]["per_model"] += [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in extra_rows if r["runtime"]]
        kinds[kind] = contract
    return kinds


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("game", nargs="?", type=Path, help="the game folder (default: the one .tools/lib/game.py finds)")
    parser.add_argument("--out", type=Path, default=sk.CONFIG)
    parser.add_argument("--kind", action="append", choices=sorted(REFERENCES), help="measure only this kind (repeatable); the other kinds in --out stay as they are")
    args = parser.parse_args(argv)
    game = args.game or _game_dir()
    kinds = calibrate(game, args.kind)
    if args.kind:
        # the other kinds' blocks as they are in the file, in the file's order (a new kind goes last)
        kept = json.loads(args.out.read_text(encoding="utf-8"))["kinds"] if args.out.is_file() else {}
        merged = {kind: kinds.get(kind, block) for kind, block in kept.items()}
        merged.update({kind: block for kind, block in kinds.items() if kind not in merged})
        kinds = merged
    payload = {"_about": "Vanilla measurements for the static-model route (tripo/static_model.py) and its STATIC-* checks, from calibrate_static_kinds.py. Rerun after a game update; never edit a number by hand.",
               "kinds": kinds}
    args.out.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8", newline="\n")
    for kind, contract in kinds.items():
        if args.kind and kind not in args.kind:
            continue
        print(f"{kind}: {contract['size']['measure']} {contract['size']['source']} (runtime {contract['size']['runtime']}, scale {contract['entity']['scale']}), "
              f"budget {contract['triangle_budget']['value']}, shader {contract['shader']}, bones {[b['name'] for b in contract['skeleton']['bones']]}, "
              f"locators {len(contract['locators'])}, clips {list(contract['clips'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
