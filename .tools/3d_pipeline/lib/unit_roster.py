"""Resolve the country's actual sprite variants and protect the installed game's names.

Read only the entity registries under gfx/entities, including installed DLC. A
weapon, a crewman or a cavalry rider can share the sprite prefix without being
another level of that sprite.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from . import pdx_script, unit_complete, unit_output

# These names overlap common game files or generic sprites even on a computer
# without the game. With a game folder use its actual names as well.
COMMON = frozenset({
    "infantry", "cavalry", "artillery", "motorized", "tanks", "planes", "ships", "howitzers", "transport",
    "light_armor", "medium_armor", "heavy_armor", "light_plane", "medium_plane", "heavy_plane", "destroyer",
})
VARIANT = r"(?:_\d+)?(?:_(?:alt|var)_\d+)*(?:_snow|_desert)?_entity(?:_snow|_desert)?"
SUFFIXES = (".asset", ".gfx")
CREW_SPRITES = {"artillery", "anti_tank", "super_heavy_artillery", "motorized", "motorized_military_police"}


def game_folder(explicit: Path | None) -> Path | None:
    if explicit is None:
        from wire_unit import game_dir

        explicit = game_dir()
        if explicit is None or not (explicit / "gfx/entities").is_dir():
            return None
    if not (explicit / "gfx/entities").is_dir():
        raise ValueError(f"no gfx/entities in {explicit}. Give --game the Hearts of Iron IV folder")
    return explicit.resolve()


def registries(game):
    """The game and its installed packs can each define a country model."""
    folders = [game]
    for layer in ("dlc", "integrated_dlc"):
        folders.extend(sorted(p for p in (game / layer).glob("*") if p.is_dir()))
    for folder in folders:
        for path in sorted((folder / "gfx/entities").glob("*")):
            if path.suffix.casefold() in SUFFIXES and path.is_file():
                yield path.name, path.read_text(encoding="utf-8-sig", errors="replace")
        if folder != game:
            for pack in sorted(folder.glob("*.zip")):
                yield from packed_registries(pack)


def packed_registries(path):
    try:
        with ZipFile(path) as pack:
            for key in pack.namelist():
                relative = Path(key)
                if relative.parent.as_posix().casefold() == "gfx/entities" and relative.suffix.casefold() in SUFFIXES:
                    yield relative.name, pack.read(key).decode("utf-8-sig", errors="replace")
    except BadZipFile as error:
        raise ValueError(f"cannot read {path.name}. Check the installed DLC files") from error


def attached_crew(block, entities=None):
    """A clone may replace just the infantry and inherit the gun or vehicle separately."""
    slots, seen = {}, set()
    while block:
        for attachment in reversed(pdx_script.get_all(block, "attach")):
            if isinstance(attachment, list):
                slots.setdefault(pdx_script.get(attachment, "name"), attachment)
        # A cavalry rider also uses an infantry slot, but has no gun or vehicle.
        if "infantry" in slots and ("artillery" in slots or "vehicle" in slots):
            return pdx_script.get(slots["infantry"], "infantry")
        parent = pdx_script.get(block, "clone")
        if not entities or not isinstance(parent, str) or parent in seen:
            break
        seen.add(parent)
        block = entities.get(parent)
    return None


def with_crew(frame, name, crew):
    """Use a country's own infantry on its gun or vehicle, including winter uniforms."""
    def on_frame(match):
        if match.group(2) == "infantry":
            return f'{match.group(1)}"{crew}"'
        return match.group(0)

    frame = unit_complete.ENTITY_NAME.sub(lambda m: f'{m.group(1)}"{name}"', frame, count=1)
    return unit_complete.ATTACH_LINE.sub(on_frame, frame)


@dataclass(frozen=True)
class Roster:
    name: str
    aliases: tuple[str, ...]
    sources: tuple[str, ...]
    game: Path | None
    crews: dict[str, str] = field(default_factory=dict)

    @property
    def filename(self):
        return ("zz_" if self.aliases else "") + self.name + ".asset"

    def variants(self, base):
        """Clone the new unit. A different crew needs its own frame with the same model."""
        if not self.aliases:
            return base.rstrip() + "\n"
        primary = self.aliases[0]
        if primary in self.crews:
            base = with_crew(base, primary, self.crews[primary])
        rows = [base.rstrip()]
        for name in self.aliases[1:]:
            crew = self.crews.get(name)
            if crew and crew != self.crews.get(primary):
                rows.append(with_crew(base, name, crew).rstrip())
            else:
                rows.append(f'entity = {{ clone = "{primary}" name = "{name}" }}')
        return "\n".join(rows) + "\n"

    def check_order(self, filename):
        late = [f for f in self.sources if f.casefold() >= filename.casefold()]
        if late:
            raise ValueError(f"{filename} must sort after {late[-1]} to override {self.aliases[0]}. "
                             f"Choose a later entity filename such as zzz_{self.name}.asset")

    def verify(self, directory):
        """Reopen the actual game text, including clone-only entities ignored by the general audit."""
        source = directory / "gfx/entities" / self.filename
        blocks = {}
        for key, block in pdx_script.parse(source.read_text(encoding="utf-8-sig")):
            if key == "entity" and isinstance(block, list):
                identifier = pdx_script.get(block, "name")
                if identifier in blocks:
                    raise ValueError(f"duplicate entity {identifier} in {source}")
                blocks[identifier] = block
        for expected in [self.name + "_entity", *self.aliases]:
            if expected not in blocks:
                raise ValueError(f"missing {expected} in {source}. Check the unit registration")
        for name in self.aliases:
            self._verify_variant(blocks, name, source)
        self.check_order(source.name)

    def _verify_variant(self, blocks, name, source):
        primary = self.aliases[0]
        crew = self.crews.get(name)
        if name != primary and (not crew or crew == self.crews.get(primary)):
            if pdx_script.get(blocks[name], "clone") != primary:
                raise ValueError(f"{name} must clone {primary} in {source}")
        elif crew:
            attachments = pdx_script.get_all(blocks[name], "attach")
            mounted = [v for a in attachments if isinstance(a, list) for _, v in a]
            if attached_crew(blocks[name]) != crew or self.name + "_entity" not in mounted:
                raise ValueError(f"{name} must attach {self.name}_entity and {crew} in {source}")

    def report(self):
        lines = []
        if not self.game:
            lines.append("No game folder found. Stock names could not be checked. Use --game with the game folder.")
            if self.aliases:
                lines.append("Only the base country sprite was written. Rebuild with --game to include installed variants.")
        if self.aliases:
            lines.append(f"{self.filename} defines {', '.join(self.aliases)}")
        return "\n".join(lines)


def _stock(game, files, identifiers, prefix, reject, *, inherit_crew):
    """Match only this unit's names. Skip parsing unrelated game files."""
    variants, sources, entities = set(), set(), {}
    pattern = re.compile(re.escape(prefix) + VARIANT, re.IGNORECASE)
    for filename, text in registries(game):
        if filename.casefold() in files:
            reject(f"the game already has gfx/entities/{filename}")
        lower = text.casefold()
        # A crew frame can clone another country's frame in a separate DLC.
        possible_parent = inherit_crew and ("attach" in lower or "clone" in lower)
        country_file = prefix and prefix.casefold() in lower
        if not (possible_parent or country_file or any(k in lower for k in identifiers)):
            continue
        for kind, name, block in unit_output.named_blocks(text):
            if name.casefold() in identifiers:
                reject(f"the game defines {name} in {filename}")
            if not prefix or kind != "entity":
                continue
            entities[name] = block
            if pattern.fullmatch(name):
                variants.add(name)
                sources.add(filename)
    parents = entities if inherit_crew else None
    crews = {name: crew for name in variants if (crew := attached_crew(entities[name], parents))}
    return variants, sources, crews


def plan(name, country, sprite, game, *, mod=None, parts=()):
    """Reserve game paths and names before conversion, even if staging without a mod."""
    prefix = f"{country}_{sprite}" if country else ""
    suggestion = f"{country.lower() if country else 'my'}_{sprite or 'unit'}_01"
    stems = (name, *(name + ending for ending in parts))
    own = {stem.casefold() + suffix for stem in stems for suffix in ("_entity", "_mesh")}
    owners = (name, name + "_rider") if "_rider" in parts else (name,)
    files = {stem.casefold() + suffix for stem in owners for suffix in SUFFIXES}
    if prefix:
        files.add(f"zz_{name.casefold()}.asset")

    def reject(why):
        raise ValueError(f"choose a new unit name instead of {name} because {why}. Try {suggestion}")

    if game:
        variants, sources, crews = _stock(game, files, own, prefix, reject,
                                          inherit_crew=bool(prefix) and sprite in CREW_SPRITES)
    else:
        variants, sources, crews = set(), set(), {}
        if COMMON.intersection(stems):
            reject("that name is reserved by the game")
    primary = f"{prefix}_entity"
    extra = sorted(variant for variant in variants if variant.casefold() != primary.casefold())
    aliases = (primary, *extra) if prefix else ()
    if own.intersection(alias.casefold() for alias in aliases):
        reject("the unit name would duplicate its country sprite")
    roster = Roster(name, aliases, tuple(sorted(sources)), game, crews)
    roster.check_order(roster.filename)
    if mod:
        unit_output.check_destination(mod, name, [*aliases, *own], files)
    return roster
