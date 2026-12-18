"""Make a wired 3D unit usable in a mod by reusing the game's own definitions, never by inventing new ones.

Two ways, as vanilla and published mods do it:

- **A country's model** (`use_for`): vanilla picks a country's model by entity name, `<TAG>_<sprite>_entity` or
  `<graphical culture>_<sprite>_entity` (for example `FIN_light_armor_entity`, `commonwealth_gfx_light_armor_entity` in
  `gfx/entities/units_tanks.asset`). A copy of the unit's entity under that name puts the model on the game's own
  sub-unit, whose definition, localisation, counters and sounds stay the game's.
- **A new sub-unit** (`new_sub_unit`): the game's sub-unit `template` is copied from `common/units` with a new id and
  `sprite = <stem>`, its `<id>` and `<id>_desc` localisation is written, and its two counter sprites
  (`GFX_unit_<stem>_icon_medium`, `_medium_white`) point at the template's own counter art in the game.

The functions here only build text. `wire_unit.py` puts it in the mod between its markers.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Optional, Tuple

TOKEN = re.compile(r"^[A-Za-z0-9_]+$")
ENTITY_NAME = re.compile(r'(?m)^(\s*name\s*=\s*)"([^"]+)"')
SPRITE_LINE = re.compile(r'(?m)^(\s*sprite\s*=\s*"?)([A-Za-z0-9_]+)')
COUNTER_SUFFIXES = (("_medium", "large counter"), ("_medium_white", "map counter"))


class CompleteError(ValueError):
    """The unit cannot be completed as asked; the message says why."""


def check_token(value: str, what: str) -> str:
    if not value or not TOKEN.match(value):
        raise CompleteError(f"{what} must be letters, digits and underscores, not {value!r}")
    return value


def read_lenient(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def _block_end(text: str, start: int) -> int:
    """The index just past the brace that closes the first `{` at or after `start`. Comments and strings do not count."""

    depth = 0
    index = start
    in_string = False
    opened = False
    while index < len(text):
        char = text[index]
        if in_string:
            in_string = char != '"'
        elif char == "#":
            newline = text.find("\n", index)
            index = len(text) if newline < 0 else newline
            continue
        elif char == '"':
            in_string = True
        elif char == "{":
            depth += 1
            opened = True
        elif char == "}":
            depth -= 1
            if opened and depth == 0:
                return index + 1
        index += 1
    raise CompleteError("unbalanced braces")


def game_subunit(game_dir: Optional[Path], unit_id: str) -> Tuple[str, str]:
    """(block text from its id to its closing brace, file name) of the game's sub-unit `unit_id` in `common/units`."""

    check_token(unit_id, "the sub-unit id")
    folder = game_dir / "common" / "units" if game_dir else None
    if folder is None or not folder.is_dir():
        raise CompleteError("the game folder was not found, so the game's sub-unit cannot be read (set HOI4_GAME_DIR)")
    opener = re.compile(rf"(?m)^[ \t]*{re.escape(unit_id)}\s*=\s*\{{")
    for path in sorted(folder.glob("*.txt")):
        text = read_lenient(path)
        match = opener.search(text)
        if match and "sub_units" in text[: match.start()]:
            start = match.start() + len(match.group(0)) - len(match.group(0).lstrip())
            return text[start : _block_end(text, start)], path.name
    raise CompleteError(f"the game defines no sub-unit {unit_id} in common/units")


PARENT_LINE = re.compile(r"(?m)^[ \t]*(archetype|parent)\s*=\s*\"?([A-Za-z0-9_]+)\"?")


def game_equipment_sprite(game_dir: Optional[Path], equipment_id: str) -> Tuple[str, str]:
    """(sprite, file name) of the game's equipment `equipment_id` in `common/units/equipment`, followed through its `parent`
    and `archetype` until one sets a sprite. Planes are picked this way: `medium_plane_airframe` sets `sprite = medium_plane`,
    and the game looks up `<TAG>_medium_plane_entity`."""

    check_token(equipment_id, "the equipment id")
    folder = game_dir / "common" / "units" / "equipment" if game_dir else None
    if folder is None or not folder.is_dir():
        raise CompleteError("the game folder was not found, so the game's equipment cannot be read (set HOI4_GAME_DIR)")
    texts = [(path.name, read_lenient(path)) for path in sorted(folder.glob("*.txt"))]
    seen = []
    current = equipment_id
    while current not in seen:
        seen.append(current)
        opener = re.compile(rf"(?m)^[ \t]*{re.escape(current)}\s*=\s*\{{")
        for name, text in texts:
            match = opener.search(text)
            if match:
                start = match.start() + len(match.group(0)) - len(match.group(0).lstrip())
                block = text[start : _block_end(text, start)]
                inner = block[block.index("{") + 1 :]
                sprite = SPRITE_LINE.search(inner)
                if sprite:
                    return sprite.group(2), name
                up = PARENT_LINE.search(inner)
                if not up:
                    raise CompleteError(f"the game's equipment {current} sets no sprite, parent or archetype")
                current = up.group(2)
                break
        else:
            raise CompleteError(f"the game defines no equipment {current} in common/units/equipment")
    raise CompleteError(f"the game's equipment {equipment_id} loops through {seen}")


def subunit_sprite(block: str) -> str:
    match = SPRITE_LINE.search(block)
    if not match:
        raise CompleteError("the game's sub-unit sets no sprite")
    return match.group(2)


def alias_entity(entity_block: str, use_for: str, sprite: str) -> Tuple[str, str]:
    """(entity block renamed `<use_for>_<sprite>_entity`, that name): the same model under the name vanilla looks up."""

    check_token(use_for, "use_for (a country tag or graphical culture)")
    check_token(sprite, "the sub-unit's sprite")
    name = f"{use_for}_{sprite}_entity"
    renamed, count = ENTITY_NAME.subn(lambda m: f'{m.group(1)}"{name}"', entity_block, count=1)
    if not count:
        raise CompleteError("the entity block has no name line")
    return renamed, name


ATTACH_LINE = re.compile(r'(?m)^(\s*attach\s*=\s*\{\s*name\s*=\s*"?([A-Za-z0-9_]+)"?\s+[A-Za-z0-9_]+\s*=\s*)"([^"]+)"')


def game_entity(game_dir: Optional[Path], name: str) -> Optional[str]:
    """The game's `entity = { name = "<name>" ... }` block from `gfx/entities`, or None."""

    folder = game_dir / "gfx" / "entities" if game_dir else None
    if folder is None or not folder.is_dir():
        return None
    named = re.compile(rf'(?m)^\s*name\s*=\s*"{re.escape(name)}"')
    for path in sorted(folder.glob("*.asset")):
        text = read_lenient(path)
        hit = named.search(text)
        if not hit:
            continue
        start = text.rfind("entity", 0, hit.start())
        while start >= 0 and not re.match(r"entity\s*=\s*\{", text[start:]):
            start = text.rfind("entity", 0, start)
        if start >= 0:
            return text[start : _block_end(text, start)]
    return None


def alias_frame(frame_block: str, use_for: str, sprite: str, model_entity: str) -> Tuple[str, str]:
    """(the game's frame entity renamed `<use_for>_<sprite>_entity`, that name), its gun or vehicle attachment pointed at `model_entity`.

    The game's towed guns and motorised units are frames: `artillery_entity` attaches the gun (`artillery_gun_entity`) and the crew,
    `motorized_entity` the truck and the infantry. A model of the gun or the truck replaces that attachment, and the crew stays."""

    check_token(use_for, "use_for (a country tag or graphical culture)")
    name = f"{use_for}_{sprite}_entity"
    renamed, count = ENTITY_NAME.subn(lambda m: f'{m.group(1)}"{name}"', frame_block, count=1)
    if not count:
        raise CompleteError("the game's frame entity has no name line")
    replaced = [0]

    def point(match: "re.Match[str]") -> str:
        if match.group(2) == "infantry":
            return match.group(0)
        replaced[0] += 1
        return f'{match.group(1)}"{model_entity}"'

    renamed = ATTACH_LINE.sub(point, renamed)
    if replaced[0] != 1:
        raise CompleteError(f"the game's {sprite}_entity attaches {replaced[0]} parts besides its crew; expected one gun or vehicle")
    return renamed, name


def new_subunit(template_block: str, template_id: str, new_id: str, stem: str) -> str:
    """The template's block with the new id and `sprite = <stem>`, indented one tab inside `sub_units`."""

    check_token(new_id, "the new sub-unit id")
    body = template_block[len(template_block) - len(template_block.lstrip()) :]
    if not body.startswith(template_id):
        raise CompleteError(f"the template block does not start with {template_id}")
    body = new_id + body[len(template_id) :]
    body, count = SPRITE_LINE.subn(lambda m: f"{m.group(1)}{stem}", body, count=1)
    if not count:
        raise CompleteError("the template sets no sprite")
    lines = body.replace("\r\n", "\n").split("\n")
    first = lines[0]
    rest = [line if line.startswith("\t") or not line.strip() else "\t" + line for line in lines[1:]]
    return "\n".join(["\t" + first, *rest])


def counter_sprites(game_dir: Optional[Path], template_sprite: str, stem: str) -> Tuple[str, Dict[str, str]]:
    """The `spriteType` lines for `GFX_unit_<stem>_icon_medium` and `_medium_white`, on the art the game draws for the
    template's sprite, and {token: texture}."""

    path = game_dir / "interface" / "subuniticons.gfx" if game_dir else None
    if path is None or not path.is_file():
        raise CompleteError("the game's interface/subuniticons.gfx was not found")
    text = read_lenient(path)
    lines, textures = [], {}
    for suffix, _role in COUNTER_SUFFIXES:
        source = f"GFX_unit_{template_sprite}_icon{suffix}"
        match = re.search(rf'name\s*=\s*"{source}"([^}}]*)\}}', text)
        if not match:
            raise CompleteError(f"the game defines no {source} to borrow")
        texture = re.search(r'texture[fF]ile\s*=\s*"([^"]+)"', match.group(1))
        frames = re.search(r"noOfFrames\s*=\s*(\d+)", match.group(1))
        if not texture:
            raise CompleteError(f"{source} names no texture")
        token = f"GFX_unit_{stem}_icon{suffix}"
        textures[token] = texture.group(1)
        frames_text = f" noOfFrames = {frames.group(1)}" if frames else ""
        lines.append(f'\tspriteType = {{ name = "{token}" textureFile = "{texture.group(1)}"{frames_text} }}')
    return "\n".join(lines), textures


def localisation_file(new_id: str, name: str, description: str) -> bytes:
    """An `l_english` file with the sub-unit's two keys, UTF-8 with the byte order mark the game needs."""

    def quoted(value: str) -> str:
        return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")

    if not name.strip():
        raise CompleteError("the new sub-unit needs a name (--unit-name)")
    text = f'l_english:\n {new_id}:0 "{quoted(name)}"\n {new_id}_desc:0 "{quoted(description or name)}"\n'
    return b"\xef\xbb\xbf" + text.encode("utf-8")
