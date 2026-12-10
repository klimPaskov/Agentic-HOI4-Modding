"""The entity of a unit that wears vanilla's rifle infantry rig (the vanilla rig trial, D-329). No Blender, no game files.

A body bound to the vanilla German infantry skeleton (`adapter/vanilla_rig.py`) plays vanilla's own rifle clips and carries vanilla's own rifle, so
its entity names vanilla's animation types and weapon entities and copies none of their files. This writes the two blocks a mod needs from a
small JSON spec:

- the `pdxmesh` block for a `.gfx` file: the new mesh with vanilla's animation ids mapped to vanilla's animation types
  (`gfx/models/units/animation.asset`, for example `GER_infantry_rifle_idle_animation` playing `GER_infantry_idle_rifle.anim`);
- the `entity` block for an `.asset` file with vanilla's states (`infantry_rifle_entity` in `gfx/entities/units_infantry.asset`) and vanilla's
  four rifle attachments: `rifle1` on `Right_Hand_node`, `rifle2` on `Left_Hand_node` (this one carries the muzzle flash and the shot sound),
  `rifle3` on `mid_back_node` (the slung rifle of the long idles) and `rifle4` on `Root_node_2`. These nodes are bones of
  `GER_infantry.mesh`, so the new mesh keeps them by keeping vanilla's skeleton.

Spec keys: `name` (the entity is `<name>_entity`, the mesh `<name>_mesh`), `mesh_file` (the game path of the new `.mesh`), and optionally
`textures` (a stem for `<stem>_diffuse.dds`, `_normal.dds`, `_specular.dds`, default `name`), `shader`, `scale` (default 0.8, vanilla's),
`nation` (default `GER`, the prefix of vanilla's animation types and weapon entities), `clips` (animation id to animation type, overriding
vanilla's), `states` (a list of state lines replacing vanilla's) and `props` (true to add vanilla's lighter and cigarette attachments).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List

NAME = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
GAME_PATH = re.compile(r"^gfx/models/units/[A-Za-z0-9_./-]+\.mesh$")
NATION = re.compile(r"^[A-Z]{3}$")
SHADER = "PdxMeshAdvanced"
SCALE = 0.8

# animation id -> the suffix of vanilla's animation type, `<nation>_infantry_rifle_<suffix>_animation` unless the entry is complete
CLIPS: Dict[str, str] = {
    "idle": "idle", "attack": "attack", "support_attack": "support_attack", "charge_rifle": "charge", "charge_rifle_shoot": "charge_shoot",
    "move": "moving", "march_move": "march", "retreat": "retreat", "death": "death",
    "long_idle01": "long_idle_01", "long_idle02": "long_idle_02", "long_idle03": "long_idle_03", "long_idle04": "long_idle_04",
    "long_idle05": "long_idle_05",
}
# These vanilla types do not follow the rifle naming: `<nation>_infantry_<name>_animation`
PLAIN_CLIPS: Dict[str, str] = {"training": "idle_training", "jumping_jacks": "jumping_jacks", "pushup": "pushup", "guard_rifle": "guard_rifle", "aim_exercise": "aim_exercise"}

# vanilla's infantry_rifle_entity states, in vanilla's order
STATES: List[str] = [
    'state = { name = "attack" animation = "charge_rifle" animation_blend_time = 0.0 animation_speed = 1.0 looping = no next_state = "attack" chance = 2 propagate_state = { rifle2 = "idle" } }',
    'state = { name = "attack" animation = "charge_rifle_shoot" animation_blend_time = 0.0 animation_speed = 1.0 looping = no next_state = "attack" chance = 1 }',
    'state = { name = "defend" animation = "attack" animation_blend_time = 0.3 animation_speed = 1.0 }',
    'state = { name = "support_attack" animation = "support_attack" animation_blend_time = 0.3 animation_speed = 1.0 }',
    'state = { name = "move" animation = "move" animation_blend_time = 1.0 animation_speed = 1.0 chance = 1 event = { sound = { soundeffect = "infantry_move_animation" } } }',
    'state = { name = "move" animation = "march_move" animation_blend_time = 1.0 animation_speed = 1.0 chance = 1 event = { sound = { soundeffect = "infantry_move_animation" } } }',
    'state = { name = "retreat" animation = "retreat" animation_blend_time = 0.3 animation_speed = 1.0 }',
    'state = { name = "death" animation = "death" animation_blend_time = 0.3 animation_speed = 1.0 }',
    'state = { name = "idle" animation = "idle" animation_blend_time = 0.3 animation_speed = 1.0 chance = 15 looping = no }',
    'state = { name = "idle" animation = "long_idle02" animation_blend_time = 0.3 animation_speed = 1.0 chance = 1 looping = no }',
    'state = { name = "idle" animation = "long_idle04" animation_blend_time = 0.3 animation_speed = 1.0 chance = 1 looping = no }',
    'state = { name = "idle" animation = "long_idle05" animation_blend_time = 0.3 animation_speed = 1.0 chance = 1 looping = no }',
    'state = { name = "training" animation = "training" animation_blend_time = 0.3 animation_speed = 1.0 chance = 2 looping = no }',
    'state = { name = "training" animation = "jumping_jacks" animation_blend_time = 0.3 animation_speed = 1.0 chance = 1 looping = no }',
    'state = { name = "training" animation = "pushup" animation_blend_time = 0.3 animation_speed = 1.0 chance = 1 looping = no }',
    'state = { name = "training" animation = "guard_rifle" animation_blend_time = 0.3 animation_speed = 1.0 chance = 1 looping = no }',
    'state = { name = "training" animation = "aim_exercise" animation_blend_time = 0.3 animation_speed = 1.0 chance = 1 looping = no }',
]
# Vanilla's long_idle03 plays the lighter and a smoke particle on the head, so it is only written with `props`.
PROP_STATE = (
    'state = { name = "idle" animation = "long_idle03" animation_blend_time = 0.3 animation_speed = 1.0 chance = 1 looping = no '
    'propagate_state = { lighter = "smoke" } event = { time = 0 node = "head" particle = "cigarette_smoke_particle" keep_particle = yes } }'
)

# (attach name, node, weapon entity suffix) as vanilla's GER_infantry_entity writes them
RIFLE_ATTACH = [("rifle1", "Right_Hand_node", "right"), ("rifle2", "Left_Hand_node", "left"), ("rifle3", "mid_back_node", "long_idle"), ("rifle4", "Root_node_2", "right")]
PROP_ATTACH = [("lighter", "Right_Hand_node_4", "lighter_entity"), ("cigarette1", "Right_Hand_node_2", "cigarette_entity"),
               ("cigarette_package1", "Right_Hand_node_3", "cigarette_package_entity"), ("cigarette_package2", "Left_Hand_node_2", "cigarette_package_entity"),
               ("cigarette2", "Root_node_1", "cigarette_entity")]


class SpecError(ValueError):
    pass


def validate(spec: Dict[str, object]) -> Dict[str, object]:
    if not isinstance(spec, dict):
        raise SpecError("the spec must be an object")
    unknown = set(spec) - {"name", "mesh_file", "textures", "shader", "scale", "nation", "clips", "states", "props"}
    if unknown:
        raise SpecError("unknown spec keys: " + ", ".join(sorted(unknown)))
    if not isinstance(spec.get("name"), str) or not NAME.match(spec["name"]):
        raise SpecError("name must be lower case letters, digits and underscores")
    if not isinstance(spec.get("mesh_file"), str) or not GAME_PATH.match(spec["mesh_file"]) or ".." in spec["mesh_file"]:
        raise SpecError("mesh_file must be a game path under gfx/models/units ending in .mesh")
    if not NATION.match(str(spec.get("nation", "GER"))):
        raise SpecError("nation must be three capital letters")
    scale = spec.get("scale", SCALE)
    if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not 0 < scale <= 5:
        raise SpecError("scale must be a number above 0 and at most 5")
    clips = spec.get("clips", {})
    if not isinstance(clips, dict) or any(k not in all_clip_ids() or not isinstance(v, str) or not re.match(r"^[A-Za-z0-9_]+$", v) for k, v in clips.items()):
        raise SpecError("clips maps a vanilla animation id to an animation type name")
    states = spec.get("states")
    if states is not None and (not isinstance(states, list) or not states or any(not isinstance(s, str) or not s.startswith("state = {") for s in states)):
        raise SpecError("states must be a list of state = { ... } lines")
    return spec


def all_clip_ids() -> List[str]:
    return list(CLIPS) + list(PLAIN_CLIPS)


def clip_types(spec: Dict[str, object]) -> Dict[str, str]:
    """Animation id -> animation type name, vanilla's with the spec's overrides on top."""

    nation = str(spec.get("nation", "GER"))
    types = {key: f"{nation}_infantry_rifle_{suffix}_animation" for key, suffix in CLIPS.items()}
    types.update({key: f"{nation}_infantry_{suffix}_animation" for key, suffix in PLAIN_CLIPS.items()})
    types.update(spec.get("clips", {}))
    return types


def pdxmesh_block(spec: Dict[str, object]) -> str:
    name, textures = str(spec["name"]), str(spec.get("textures", spec["name"]))
    lines = [
        "\tpdxmesh = {",
        f'\t\tname = "{name}_mesh"',
        f'\t\tfile = "{spec["mesh_file"]}"',
        "\t\tmeshsettings = {",
        '\t\t\tname = "shape_0"',
        "\t\t\tindex = 0",
        f'\t\t\ttexture_diffuse = "{textures}_diffuse.dds"',
        f'\t\t\ttexture_normal = "{textures}_normal.dds"',
        f'\t\t\ttexture_specular = "{textures}_specular.dds"',
        f'\t\t\tshader = "{spec.get("shader", SHADER)}"',
        "\t\t}",
    ]
    for clip_id, clip_type in clip_types(spec).items():
        lines.append(f'\t\tanimation = {{ id = "{clip_id}" type = "{clip_type}" }}')
    lines.append("\t}")
    return "\n".join(lines) + "\n"


def entity_block(spec: Dict[str, object]) -> str:
    name, nation = str(spec["name"]), str(spec.get("nation", "GER"))
    props = bool(spec.get("props", False))
    states = list(spec.get("states") or STATES)
    if props and not spec.get("states"):
        states.insert(states.index(next(s for s in states if '"long_idle04"' in s)), PROP_STATE)
    lines = ["entity = {", f'\tname = "{name}_entity"', f'\tpdxmesh = "{name}_mesh"', '\tdefault_state = "idle"']
    lines += [f"\t{state}" for state in states]
    for attach, node, kind in RIFLE_ATTACH:
        lines.append(f'\tattach = {{ name = "{attach}" {node} = "{nation}_infantry_weapon_rifle_{kind}_entity" }}')
    if props:
        lines += [f'\tattach = {{ name = "{attach}" {node} = "{entity}" }}' for attach, node, entity in PROP_ATTACH]
    lines += [f"\tscale = {float(spec.get('scale', SCALE)):g}", "}"]
    return "\n".join(lines) + "\n"


def render(spec: Dict[str, object]) -> Dict[str, str]:
    """The `.gfx` text (the pdxmesh block, to paste inside `objectTypes = { }`) and the `.asset` text (the entity)."""

    validate(spec)
    return {"gfx": pdxmesh_block(spec), "asset": entity_block(spec)}


def vanilla_names(spec: Dict[str, object]) -> Dict[str, List[str]]:
    """Every vanilla name the blocks refer to, for a check against the game folder: animation types (in `gfx/models/units/animation.asset`)
    and weapon and prop entities (in `gfx/entities/*.asset`)."""

    validate(spec)
    nation = str(spec.get("nation", "GER"))
    entities = sorted({f"{nation}_infantry_weapon_rifle_{kind}_entity" for _, _, kind in RIFLE_ATTACH})
    if spec.get("props"):
        entities += sorted({entity for _, _, entity in PROP_ATTACH})
    return {"animations": sorted(set(clip_types(spec).values())), "entities": entities}


def missing_in_game(spec: Dict[str, object], game_dir: Path) -> List[str]:
    """Names of `vanilla_names` that no file of the game folder defines. Reads the game files, writes nothing."""

    names = vanilla_names(spec)
    animation_text = (Path(game_dir) / "gfx" / "models" / "units" / "animation.asset").read_text(encoding="utf-8-sig", errors="replace")
    entity_text = "\n".join(p.read_text(encoding="utf-8-sig", errors="replace") for p in (Path(game_dir) / "gfx" / "entities").glob("*.asset"))
    missing = [n for n in names["animations"] if f'name = "{n}"' not in animation_text]
    return missing + [n for n in names["entities"] if f'name = "{n}"' not in entity_text]


def write_files(spec_path: Path, out_dir: Path) -> List[Path]:
    """Read the JSON spec and write `<name>.gfx` and `<name>.asset` into `out_dir`, which must already exist."""

    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    text = render(spec)
    out = []
    for suffix, key in ((".gfx", "gfx"), (".asset", "asset")):
        path = Path(out_dir) / (str(spec["name"]) + suffix)
        header = "objectTypes = {\n" if key == "gfx" else ""
        footer = "}\n" if key == "gfx" else ""
        path.write_bytes((header + text[key] + footer).encode("utf-8"))
        out.append(path)
    return out
