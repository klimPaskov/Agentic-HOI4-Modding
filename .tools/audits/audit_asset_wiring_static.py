#!/usr/bin/env python3
"""Static audit of a mod's sprite, entity, and asset wiring.

Answers three source-only questions:

1. Which `GFX_` names are referenced by script or GUI but registered in no
   `.gfx` file here and in no vanilla `.gfx` file? Those render as a missing
   sprite or log an error at load.
2. Which `GFX_` names are registered in this mod's `.gfx` files but referenced
   nowhere? Those are dead sprite definitions.
3. Which sprite, entity, or texture definitions point at a file that does not
   exist on disk?
4. Which mod-referenced vanilla GFX definitions point at a file that does not
   exist in the installed vanilla tree? This catches broken DLC reach-through
   such as a declared portrait sprite whose backing DDS is absent.

Vanilla reach-through is expected in places, so question 1 consults the vanilla
install before reporting a name as unresolved.

5. Which sprites and files the engine looks up implicitly from script or
   localisation data are missing in both the mod and the vanilla install? The
   engine derives these names from ids and fields rather than from a quoted
   GFX_ token, so the literal scan cannot see them. Each rule below was checked
   against the installed vanilla tree with `--calibrate-vanilla` before it is
   reported as a missing lookup:

   - idea pictures: `picture = x` resolves to `GFX_idea_x`; a visible idea
     without `picture` resolves to `GFX_idea_<id>`; hidden idea categories are
     not checked for the default name because they never draw an icon;
   - decisions: `icon = x` resolves to `GFX_decision_x`;
   - decision categories: `picture = x` or `icon = x` resolves to
     `GFX_decision_category_x`;
   - focus shine: a focus icon also needs `<icon>_shine` for its shine pulse;
   - subunit icons: `sprite = x` in `sub_units` resolves to
     `GFX_unit_x_icon_medium`;
   - text icons: `£name` in localisation resolves to `GFX_name`;
   - flags: a `gfx/flags/<TAG>*.tga` file, plus a `medium/` and `small/` file,
     for every real tag in `common/country_tags`. Vanilla ships ideology-suffixed
     flags, so the check accepts `<TAG>.tga` or `<TAG>_<suffix>.tga`. Cosmetic-tag
     flags are counted as missing like any other flag, because the mod sets them
     through `set_cosmetic_tag` and each one needs its own flag file;
   - achievement art: `gfx/achievements/<id>.dds` plus `_grey` and
     `_not_eligible` for every achievement id;
   - character portrait textures: quoted `.dds` or `.tga` paths in `portraits`.

   Dynamic constructions (a name ending in `_`, a prefix built from a variable)
   and documentation placeholders (a name seen only in `.md` files) are listed
   separately and never counted as missing. Technology pictures, equipment and
   MIO sprites, and scientist-trait or special-project icons have no implicit
   rule confirmed against vanilla; those entries are explicit `icon =` tokens
   that question 1 already covers.

6. Is a custom 3D model registered so that the game can load it? The `.gfx` and
   `.asset` files below `gfx/` and `interface/` of the mod are read for `pdxmesh` (name, file,
   animation ids and types, `meshsettings` names and textures), `entity` (name,
   `pdxmesh`, states, attaches) and `animation` (name, file) blocks, and
   `common/units` for the sub-unit `sprite` tokens. Names resolve against the mod
   first and then the installed game with every DLC package. Each rule below was
   measured on the installed game with `--calibrate-vanilla`:

   - `GFX-3D-MESH-MISSING`, `GFX-3D-ANIM-MISSING`: a `.mesh` or `.anim` file that
     does not exist. A `pdxmesh` `file` is a path from the mod root and an
     `animation` `file` is a name next to its `.asset`; both may also come from
     the game or a DLC package. `GFX-3D-FILE-PATH` (warning) is the same
     mistake when a file of that name exists elsewhere, because the declared path
     is then wrong even though the file is not lost;
   - `GFX-3D-ANIM-UNDEFINED`: a `pdxmesh` animation `type` that no `animation`
     block defines;
   - `GFX-3D-ENTITY-PDXMESH`: an `entity` whose `pdxmesh` names no `pdxmesh` in
     the mod or the game. An entity with only `clone` is not checked;
   - `GFX-3D-UNIT-ENTITY`: a `sprite = x` of a `sub_units` block with no entity
     named `x_entity`. Every sprite of every vanilla sub-unit has one, and the
     mod's own units follow the same naming;
   - `GFX-3D-MESHSETTINGS`: a `meshsettings` `name` that is not an object of the
     `.mesh` file, so the textures and shader of that block reach no object.
     The object names are read from the PDX binary mesh (`pdx_object_names`);
     `GFX-3D-MESHSETTINGS-CASE` (warning) is a name that differs only in case,
     and `GFX-3D-MESH-UNREADABLE` (warning) a mesh the reader cannot decode.
     The game itself ships stale names in 27 of 799 settings blocks, so the rule
     reports only definitions that belong to the audited mod;
   - `GFX-3D-TEXTURE-MISSING`: a `texture_diffuse`, `texture_normal` or
     `texture_specular` of a `meshsettings` block that exists in neither the
     mod nor the game. A texture is found by file name, as the game does;
   - `GFX-3D-STATE-ANIMATION`, `GFX-3D-ATTACH-ENTITY` (warnings): an entity
     state whose animation id its `pdxmesh` does not define, and an attach
     target that names no entity. The game ships a small share of both, so
     they never fail the run.

Usage:
	python .tools/audits/audit_asset_wiring_static.py
	python .tools/audits/audit_asset_wiring_static.py --json out.json
	python .tools/audits/audit_asset_wiring_static.py --calibrate-vanilla
	python .tools/audits/audit_asset_wiring_static.py --paths interface/x.gfx common/ideas/x.txt
	python .tools/audits/audit_asset_wiring_static.py --root path/to/mod   # audit another mod folder

Levels and exit status follow `.tools/lib/report.py`. Unresolved `GFX_` references, missing
files, missing vanilla backing files, missing implicit lookups and the `GFX-3D-` registration
errors above are `error`; unverified bare event pictures and the `GFX-3D-` warnings are
`warning`; dead registrations, dynamic prefixes and
documentation-only names are `review`. The command exits 1 when an error is reported,
unless `--fail-on none` is given. With `--paths` the console lists only the findings located
in those files or folders; a missing vanilla backing file is located in the vanilla tree and
therefore appears only in a run without `--paths`. `--root` audits another mod folder; paths
in the report are then relative to that folder.
"""

from __future__ import annotations

import argparse
import json
import posixpath
import re
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # .tools, for the shared lib package
from lib.game import game_dir, require_game_dir
from lib.clausewitz import pairs, parse, unquote
from lib.modindex import Store, files, kept, open_store, reading, tree
from lib.report import Finding, add_arguments, exit_code, merge_json, print_findings, relative, requested_paths, select

REPO_ROOT = Path(__file__).resolve().parents[2]
VANILLA_ROOT = game_dir()
STORE: Optional[Store] = None  # set by main(): per-file readings kept between runs (`lib/modindex.py`)


def mod_store(root: Path) -> Optional[Store]:
	"""The store for readings below `root`: only the audited mod has one, the game is kept as a whole."""
	return STORE if root == REPO_ROOT else None

EXCLUDED_TOP_LEVEL = {
	".git", ".tools", ".tmp", ".agents", ".claude", ".codex", ".cursor",
	".opencode", ".qoder", "docs", "history", "hoi4_wiki",
}

NAME_DEF = re.compile(r'name\s*=\s*"?(GFX_[A-Za-z0-9_]+)"?')
GFX_REF = re.compile(r"\bGFX_[A-Za-z0-9_]+")
TEXTURE_REF = re.compile(r'(?:texturefile|texture_diffuse|texture|fontfile)\s*=\s*"([^"]+)"')

# Clausewitz resolves entity textures and meshes by filename, searching the
# model folders recursively, not by the literal quoted path. A reference is
# therefore present when a file of that name exists anywhere under the model
# trees. Resolving the quoted string as a literal path reported every entity
# texture as missing.
def asset_search_dirs() -> Tuple[Path, ...]:
	"""Return the mod and vanilla asset trees searched by filename."""
	return (
		REPO_ROOT / "gfx",
		REPO_ROOT / "sound",
		REPO_ROOT / "music",
		VANILLA_ROOT / "gfx",
		VANILLA_ROOT / "sound",
		VANILLA_ROOT / "music",
		# DLC packages keep their engine-facing textures below their own package
		# roots. Include those trees so a vanilla sprite declaration is not
		# incorrectly reported as broken merely because its texture is supplied by
		# an installed DLC rather than the base game root.
		VANILLA_ROOT / "dlc",
		VANILLA_ROOT / "integrated_dlc",
	)

_ASSET_INDEX: Dict[str, int] = {}


ASSET_SUFFIXES = {".dds", ".tga", ".png", ".bmp", ".jpg", ".mesh", ".anim", ".wav", ".ogg"}


def count_assets(roots: Sequence[Path]) -> Dict[str, int]:
	counts: Dict[str, int] = {}
	for root in roots:
		if not root.is_dir():
			continue
		for path in root.rglob("*"):
			if path.suffix.lower() in ASSET_SUFFIXES and path.is_file():
				key = path.name.lower()
				counts[key] = counts.get(key, 0) + 1
	return counts


def build_asset_index() -> Dict[str, int]:
	"""Index every asset basename under the mod and vanilla asset trees."""
	if _ASSET_INDEX:
		return _ASSET_INDEX
	roots = asset_search_dirs()
	if STORE is None:
		_ASSET_INDEX.update(count_assets(roots))
		return _ASSET_INDEX
	_ASSET_INDEX.update(kept(STORE, "game_assets", "", lambda: count_assets([r for r in roots if r.parent != REPO_ROOT])))
	for folder in (r for r in roots if r.parent == REPO_ROOT):
		for path in files(STORE, REPO_ROOT, folder.name):
			if path.suffix.lower() in ASSET_SUFFIXES:
				key = path.name.lower()
				_ASSET_INDEX[key] = _ASSET_INDEX.get(key, 0) + 1
	return _ASSET_INDEX


def resolve_asset(reference: str) -> bool:
	"""Return True when an asset reference resolves to a real file.

	A `.tga` reference also resolves to a same-stem `.dds`. Vanilla declares many
	sprites as `.tga` while shipping only the `.dds` (for example `checkbox_small`
	and `closebutton_small`), and the engine loads them, so the extension alone
	does not make a texture missing.
	"""
	if not reference:
		return True
	normalised = reference.replace("\\", "/")
	if _resolve_exact(normalised):
		return True
	if normalised.lower().endswith(".tga"):
		return _resolve_exact(normalised[:-4] + ".dds")
	return False


def exists(root: Path, relative_path: str) -> bool:
	"""`is_file`, from the shared tree for a plain path inside the audited mod."""
	store = mod_store(root)
	if store is not None and posixpath.normpath(relative_path) == relative_path and not relative_path.startswith(("/", "..")) and ":" not in relative_path:
		return tree(root).has(relative_path)
	return (root / relative_path).is_file()


def _resolve_exact(normalised: str) -> bool:
	if "/" in normalised:
		for root in (REPO_ROOT, VANILLA_ROOT):
			if exists(root, normalised):
				return True
	basename = normalised.rsplit("/", 1)[-1].lower()
	return build_asset_index().get(basename, 0) > 0


FILE_REF = re.compile(r'"[^"]*?\.(?:dds|tga|png|bmp|jpg)"', re.IGNORECASE)

Row = Tuple[str, str, int, str]


class Findings:
	def __init__(self) -> None:
		self.unresolved_refs: List[Dict[str, object]] = []
		self.dead_definitions: List[Dict[str, object]] = []
		self.missing_files: List[Dict[str, str]] = []
		self.missing_vanilla_files: List[Dict[str, str]] = []
		self.registered_count = 0
		self.vanilla_registered = 0
		self.implicit_missing: List[Dict[str, str]] = []
		self.implicit_checked: Counter = Counter()
		self.implicit_ok_names: Set[str] = set()
		self.implicit_unverified: List[Dict[str, str]] = []
		self.dynamic_refs: List[Dict[str, object]] = []
		self.documentation_refs: List[Dict[str, object]] = []
		# One (rule, file, line, message) row per 3D model registration finding.
		self.registration: List[Row] = []


def read_text(path: Path) -> str:
	"""Read a source file, dropping whole-line comments so a commented-out sprite is neither a registration nor a use.

	Markdown keeps its headings, so only the Clausewitz-style sources are stripped.
	"""
	raw = path.read_bytes()
	if raw.startswith(b"\xef\xbb\xbf"):
		raw = raw[3:]
	text = raw.decode("utf-8", errors="replace")
	if path.suffix.lower() != ".md":
		text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
	return text


def walk_order(parts: Sequence[str]) -> List[Tuple[bool, str]]:
	"""The order the walk below gives on Windows: the first file that registers a name is the one a finding names."""
	return [(0 < depth < len(parts) - 1, part.upper()) for depth, part in enumerate(parts)]


def iter_source_files(root: Path, excluded: Set[str], pattern: str) -> Iterable[Path]:
	"""Skip excluded top-level trees before descending into their contents."""
	store = mod_store(root)
	if store is not None:
		for path in sorted(files(store, root, "", pattern), key=lambda p: walk_order(p.relative_to(root).parts)):
			if path.relative_to(root).parts[0] not in excluded:
				yield path
		return
	for entry in root.iterdir():
		if entry.name in excluded:
			continue
		if entry.is_file():
			if entry.match(pattern):
				yield entry
		else:
			yield from entry.rglob(pattern)


def file_registrations(path: Path) -> List[str]:
	return NAME_DEF.findall(read_text(path))


def scan_registered(root: Path, excluded: Set[str]) -> Dict[str, List[str]]:
	registered: Dict[str, List[str]] = defaultdict(list)
	if not root.is_dir():
		return registered
	for path in iter_source_files(root, excluded, "*.gfx"):
		parts = path.relative_to(root).parts
		if parts and parts[0] in excluded:
			continue
		try:
			names = reading(mod_store(root), "registrations", path, file_registrations)
		except OSError:
			continue
		rel = str(path)
		try:
			rel = str(path.relative_to(REPO_ROOT))
		except ValueError:
			pass
		for name in names:
			registered[name].append(rel)
	return registered


def collect_registered(root: Path, excluded: Set[str]) -> Dict[str, List[str]]:
	"""Return GFX names registered by `.gfx` files under root."""
	if root == VANILLA_ROOT and root != REPO_ROOT:
		return defaultdict(list, kept(STORE, "game_registrations", "", lambda: dict(scan_registered(root, excluded))))
	return scan_registered(root, excluded)


def file_references(path: Path) -> Tuple[Set[str], Set[str]]:
	text = read_text(path)
	defines = set(NAME_DEF.findall(text)) if path.suffix.lower() == ".gfx" else set()
	return set(GFX_REF.findall(text)), defines


def collect_references() -> Tuple[Dict[str, Set[str]], Set[str]]:
	"""Return GFX names referenced, and the names each `.gfx` file defines.

	A `.gfx` file mentions every sprite it defines via `name = "GFX_..."`, so a
	registration would otherwise count as its own reference and no registration
	could ever be dead. The defining files are returned so the caller can
	discount a name that appears only in its own definition.
	"""
	references: Dict[str, Set[str]] = defaultdict(set)
	defined_in: Dict[str, Set[str]] = defaultdict(set)
	for path in iter_source_files(REPO_ROOT, EXCLUDED_TOP_LEVEL, "*"):
		if path.suffix.lower() not in {".txt", ".gui", ".gfx", ".asset", ".yml", ".md"}:
			continue
		parts = path.relative_to(REPO_ROOT).parts
		if not parts or parts[0] in EXCLUDED_TOP_LEVEL or (STORE is None and not path.is_file()):
			continue
		try:
			names, defines = reading(STORE, "references", path, file_references)
		except OSError:
			continue
		rel = str(path.relative_to(REPO_ROOT))
		for name in names:
			references[name].add(rel)
		for name in defines:
			defined_in[name].add(rel)
	return references, defined_in


def file_textures(path: Path) -> List[Tuple[bool, str]]:
	return [(match.group(0).startswith("texture_diffuse"), match.group(1)) for match in TEXTURE_REF.finditer(read_text(path))]


def file_meshfiles(path: Path) -> List[str]:
	return re.findall(r'\bmeshfile\s*=\s*"([^"]+)"', read_text(path))


def audit_definitions(findings: Findings) -> None:
	"""Check that every texture or sprite file reference exists on disk."""
	for path in iter_source_files(REPO_ROOT, EXCLUDED_TOP_LEVEL, "*.gfx"):
		parts = path.relative_to(REPO_ROOT).parts
		if parts and parts[0] in EXCLUDED_TOP_LEVEL:
			continue
		try:
			textures = reading(STORE, "textures", path, file_textures)
		except OSError:
			continue
		rel = str(path.relative_to(REPO_ROOT))
		for diffuse, target in textures:
			if target.startswith(("gfx/", "GFX_")) and "/" not in target:
				continue
			if diffuse and parts[0] in MODEL_SOURCE_FOLDERS:
				continue  # a `meshsettings` texture of a model file: GFX-3D-TEXTURE-MISSING reports it, with its line
			if resolve_asset(target):
				continue
			findings.missing_files.append({"file": rel, "reference": target})


def audit_entities(findings: Findings) -> None:
	"""Check `.gfx` entity blocks for absent mesh and texture files, then the 3D model registration."""
	audit_model_registration(findings, [REPO_ROOT], game_model_roots())
	for path in iter_source_files(REPO_ROOT, EXCLUDED_TOP_LEVEL, "*.gfx"):
		parts = path.relative_to(REPO_ROOT).parts
		if parts and parts[0] in EXCLUDED_TOP_LEVEL:
			continue
		try:
			meshfiles = reading(STORE, "meshfiles", path, file_meshfiles)
		except OSError:
			continue
		rel = str(path.relative_to(REPO_ROOT))
		for target in meshfiles:
			if resolve_asset(target):
				continue
			findings.missing_files.append({"file": rel, "reference": target})


def audit_referenced_vanilla_definitions(
	findings: Findings, referenced_names: Set[str]
) -> None:
	"""Check backing files for vanilla GFX definitions used by the mod.

	The normal missing-file pass intentionally scans mod-owned `.gfx` files only.
	Vanilla reach-through is usually safe, but a declared vanilla sprite can still
	be unusable when its DLC declaration survives while the backing texture is
	absent from the installed tree. Restrict this pass to GFX names referenced by
	the mod so it does not turn the audit into a full vanilla-install linter.
	"""
	if not VANILLA_ROOT.is_dir() or not referenced_names:
		return
	for file, name, targets in kept(STORE, "game_definitions", "", vanilla_definitions):
		if name not in referenced_names:
			continue
		for target in targets:
			if resolve_asset(target):
				continue
			findings.missing_vanilla_files.append({"file": file, "reference": target, "name": name})


def vanilla_definitions() -> List[Tuple[str, str, List[str]]]:
	"""(file, sprite name, textures it names) for every sprite the installed game declares."""
	found: List[Tuple[str, str, List[str]]] = []
	for path in VANILLA_ROOT.rglob("*.gfx"):
		try:
			text = read_text(path)
		except OSError:
			continue
		matches = list(NAME_DEF.finditer(text))
		for index, match in enumerate(matches):
			end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
			targets = TEXTURE_REF.findall(text[match.end():end])
			if targets:
				found.append((str(path.relative_to(VANILLA_ROOT)), match.group(1), targets))
	return found


# ---------------------------------------------------------------------------
# Implicit engine lookups (question 5). Each extractor reads the same source
# layout from a root, so `--calibrate-vanilla` can measure the rule against the
# installed vanilla tree before the mod's expectations are trusted.
# ---------------------------------------------------------------------------

UPPER_KEY = re.compile(r"^[A-Z][A-Z0-9_]*$")
PORTRAIT_FILE = re.compile(r"\.(?:dds|tga)$", re.IGNORECASE)
BARE_EVENT_PICTURE = re.compile(r"\bpicture\s*=\s*([A-Za-z][A-Za-z0-9_]*)\b")
TEXT_ICON = re.compile(r"£([A-Za-z0-9_]+)")
IDEA_BODY_KEYS = {
	"picture", "modifier", "available", "allowed", "cost", "removal_cost",
	"ai_will_do", "on_add", "on_remove", "character", "ledger", "traits",
	"visible", "targeted_modifier", "equipment_bonus", "limit", "rule",
}
HIDDEN_IDEA_GROUPS = {"hidden_ideas"}

Expectation = Dict[str, object]


def parse_clausewitz(text: str) -> List[Tuple[Optional[str], object]]:
	"""Parse Clausewitz text into `(key, value)` pairs through the shared reader (`lib/clausewitz.py`)."""
	return list(pairs(parse(text)))


def _children(block: object) -> List[Tuple[Optional[str], object]]:
	return block if isinstance(block, list) else []


def _scalar(block: object, key: str) -> Optional[str]:
	for name, value in _children(block):
		if name == key and isinstance(value, str):
			return value
	return None


def _sub_blocks(block: object) -> List[Tuple[str, list]]:
	return [(name, value) for name, value in _children(block) if name is not None and isinstance(value, list)]


def _has_key(block: object, key: str) -> bool:
	return any(name == key for name, _ in _children(block))


def _find_blocks(block: object, key: str) -> List[list]:
	"""Return every sub-block stored under `key`, at any depth."""
	found: List[list] = []
	for name, value in _children(block):
		if name == key and isinstance(value, list):
			found.append(value)
		if isinstance(value, list):
			found.extend(_find_blocks(value, key))
	return found


def _rel(root: Path, path: Path) -> str:
	return str(path.relative_to(root)).replace("\\", "/")


def _files(root: Path, folder: str, pattern: str = "*.txt", skip_dirs: Tuple[str, ...] = ()) -> List[Path]:
	base = root / folder
	result = []
	for path in files(mod_store(root), root, folder, pattern):
		parts = path.relative_to(base).parts[:-1]
		if any(part in skip_dirs for part in parts):
			continue
		result.append(path)
	return result


def per_file(root: Path, kind: str, paths: Sequence[Path], read) -> List:
	"""The rows `read(path)` gives for every file, kept per file for the mod."""
	rows: List = []
	for path in paths:
		rows.extend(reading(mod_store(root), kind, path, read))
	return rows


def _parsed(path: Path) -> List[Tuple[Optional[str], object]]:
	try:
		return parse_clausewitz(read_text(path))
	except OSError:
		return []


def _looks_like_idea(block: object) -> bool:
	return any(name in IDEA_BODY_KEYS for name, _ in _children(block) if name is not None)


def _never_visible(block: object) -> bool:
	"""True for an idea that is never drawn: `visible = { always = no }`, or `allowed = { always = no }` (hidden carriers)."""
	for name, value in _children(block):
		if name in ("visible", "allowed") and isinstance(value, list) and _has_pair(value, "always", "no"):
			return True
	return False


def _has_pair(block: object, key: str, value_text: str) -> bool:
	return any(name == key and value == value_text for name, value in _children(block))


def _walk_ideas(block: object, group: Optional[str], depth: int, out: list) -> None:
	for key, sub in _sub_blocks(block):
		if _looks_like_idea(sub):
			out.append((key, sub, group))
		elif depth < 2:
			_walk_ideas(sub, key if group is None else group, depth + 1, out)


def _walk_with_icon(block: object, depth: int, out: list) -> None:
	for key, sub in _sub_blocks(block):
		if _scalar(sub, "icon") is not None:
			out.append((key, sub))
		elif depth < 2:
			_walk_with_icon(sub, depth + 1, out)


def expect_ideas(root: Path) -> List[Expectation]:
	def read(path: Path) -> List:
		rows: List = []
		for key, value in _parsed(path):
			if key != "ideas" or not isinstance(value, list):
				continue
			found: list = []
			_walk_ideas(value, None, 0, found)
			for idea_id, sub, group in found:
				picture = _scalar(sub, "picture")
				owner = f"{idea_id} ({group or 'ungrouped'})"
				if picture is not None:
					expected = picture if picture.startswith("GFX_") else f"GFX_idea_{picture}"
					rows.append(_row("idea_picture", "sprite", expected, path, root, owner))
				elif group not in HIDDEN_IDEA_GROUPS and not _never_visible(sub):
					rows.append(_row("idea_default", "sprite", f"GFX_idea_{idea_id}", path, root, owner))
		return rows

	return per_file(root, "expect_ideas", _files(root, "common/ideas"), read)


def expect_decisions(root: Path) -> List[Expectation]:
	def read(path: Path) -> List:
		rows: List = []
		found: list = []
		_walk_with_icon(_parsed(path), 0, found)
		for decision_id, sub in found:
			icon = _scalar(sub, "icon")
			expected = icon if icon.startswith("GFX_") else f"GFX_decision_{icon}"
			rows.append(_row("decision_icon", "sprite", expected, path, root, decision_id))
		return rows

	return per_file(root, "expect_decisions", _files(root, "common/decisions", skip_dirs=("categories",)), read)


def expect_decision_categories(root: Path) -> List[Expectation]:
	def read(path: Path) -> List:
		rows: List = []
		for key, sub in _sub_blocks(_parsed_block(path)):
			picture = _scalar(sub, "picture") or _scalar(sub, "icon")
			if picture is not None:
				expected = picture if picture.startswith("GFX_") else f"GFX_decision_category_{picture}"
				rows.append(_row("category_picture", "sprite", expected, path, root, key))
		return rows

	return per_file(root, "expect_decision_categories", _files(root, "common/decisions/categories"), read)


def _parsed_block(path: Path) -> list:
	return _parsed(path)


def expect_focus_shine(root: Path) -> List[Expectation]:
	def read(path: Path) -> List:
		rows: List = []
		found: list = []
		_walk_focus(_parsed(path), 0, found)
		for focus_id, icon in found:
			if icon.startswith("GFX_"):
				rows.append(_row("focus_shine", "sprite", f"{icon}_shine", path, root, focus_id))
		return rows

	return per_file(root, "expect_focus_shine", _files(root, "common/national_focus"), read)


def _walk_focus(block: object, depth: int, out: list) -> None:
	for _key, sub in _sub_blocks(block):
		focus_id = _scalar(sub, "id")
		icon = _scalar(sub, "icon")
		if focus_id is not None and icon is not None:
			out.append((focus_id, icon))
		elif depth < 3:
			_walk_focus(sub, depth + 1, out)


def expect_subunit_icons(root: Path) -> List[Expectation]:
	def read(path: Path) -> List:
		rows: List = []
		for key, value in _parsed(path):
			if key != "sub_units" or not isinstance(value, list):
				continue
			for unit_id, sub in _sub_blocks(value):
				sprite = _scalar(sub, "sprite")
				if sprite is not None:
					rows.append(_row("subunit_icon", "sprite", f"GFX_unit_{sprite}_icon_medium", path, root, unit_id))
		return rows

	return per_file(root, "expect_subunit_icons", _files(root, "common/units"), read)


def expect_text_icons(root: Path) -> List[Expectation]:
	rows: List[Expectation] = []
	seen: Set[str] = set()
	for path in _files(root, "localisation", "*.yml"):
		try:
			names = reading(mod_store(root), "text_icons", path, lambda p: list(dict.fromkeys(TEXT_ICON.findall(read_text(p)))))
		except OSError:
			continue
		for name in names:
			if name in seen:
				continue
			seen.add(name)
			expected = name if name.startswith("GFX_") else f"GFX_{name}"
			rows.append(_row("texticon", "sprite", expected, path, root, f"£{name}"))
	return rows


def _history_tags(root: Path) -> Set[str]:
	"""Tags that own a history/countries file. Placeholder tags in country_tags have no flag."""
	tags: Set[str] = set()
	for path in files(mod_store(root), root, "history/countries", "*.txt", recursive=False):
		match = re.match(r"^([A-Z][A-Z0-9_]*)[ -]", path.name)
		if match:
			tags.add(match.group(1))
	return tags


def tag_keys(path: Path) -> List[str]:
	return [key for key, value in _parsed(path)
		if key and isinstance(value, str) and UPPER_KEY.match(key) and value.startswith("countries/")]


def expect_flags(root: Path) -> List[Expectation]:
	rows: List[Expectation] = []
	tags: Dict[str, Path] = {}
	real_tags = _history_tags(root)
	for path in _files(root, "common/country_tags"):
		for key in reading(mod_store(root), "country_tags", path, tag_keys):
			if key in real_tags:
				tags.setdefault(key, path)
	# Vanilla ships ideology-suffixed flags (TAG_<ideology>.tga) for most real
	# tags and omits the bare TAG.tga, so a real tag resolves when any of its
	# base or ideology flag files exists in the same folder.
	for tag, path in sorted(tags.items()):
		rows.append(_row("flag_any", "prefix", f"gfx/flags/{tag}", path, root, tag))
		rows.append(_row("flag_medium", "prefix", f"gfx/flags/medium/{tag}", path, root, tag))
		rows.append(_row("flag_small", "prefix", f"gfx/flags/small/{tag}", path, root, tag))
	return rows


def expect_cosmetic_flags(root: Path) -> List[Expectation]:
	"""Cosmetic tag keys in common/countries/*cosmetic*; resolved like the base flags."""
	rows: List[Expectation] = []
	for path in _files(root, "common/countries"):
		if "cosmetic" not in path.name:
			continue
		for key in reading(mod_store(root), "cosmetic_keys", path, lambda p: [k for k, _ in _sub_blocks(_parsed_block(p))]):
			if UPPER_KEY.match(key):
				rows.append(_row("flag_cosmetic", "prefix", f"gfx/flags/{key}", path, root, key))
	return rows


def expect_achievements(root: Path) -> List[Expectation]:
	def read(path: Path) -> List:
		rows: List = []
		for key, sub in _sub_blocks(_parsed_block(path)):
			if not re.match(r"^[0-9A-Za-z_]+$", key) or not (_has_key(sub, "possible") or _has_key(sub, "happened")):
				continue
			rows.append(_row("achievement_base", "file", f"gfx/achievements/{key}.dds", path, root, key))
			rows.append(_row("achievement_grey", "file", f"gfx/achievements/{key}_grey.dds", path, root, key))
			rows.append(_row("achievement_not_eligible", "file", f"gfx/achievements/{key}_not_eligible.dds", path, root, key))
		return rows

	return per_file(root, "expect_achievements", _files(root, "common/achievements"), read)


def expect_portrait_textures(root: Path) -> List[Expectation]:
	def read(path: Path) -> List:
		rows: List = []
		for portraits in _find_blocks(_parsed(path), "portraits"):
			for value in _quoted_values(portraits):
				if PORTRAIT_FILE.search(value):
					rows.append(_row("portrait_texture", "asset", value, path, root, value))
		return rows

	return per_file(root, "expect_portrait_textures", _files(root, "common/characters"), read)


def _quoted_values(block: object) -> List[str]:
	values: List[str] = []
	for _, value in _children(block):
		if isinstance(value, str):
			values.append(value)
		elif isinstance(value, list):
			values.extend(_quoted_values(value))
	return values


def expect_bare_event_pictures(root: Path) -> List[Dict[str, str]]:
	def read(path: Path) -> List:
		rows: List = []
		text = read_text(path)
		for match in BARE_EVENT_PICTURE.finditer(text):
			if not match.group(1).startswith("GFX_"):
				rows.append({"family": "event_bare_picture", "file": _rel(root, path), "name": match.group(1)})
		return rows

	return per_file(root, "expect_bare_event_pictures", _files(root, "events", skip_dirs=()), read)


def _row(family: str, kind: str, expected: str, path: Path, root: Path, owner: str) -> Expectation:
	return {"family": family, "kind": kind, "expected": expected, "file": _rel(root, path), "owner": owner}


EXTRACTORS = (
	expect_ideas,
	expect_decisions,
	expect_decision_categories,
	expect_focus_shine,
	expect_subunit_icons,
	expect_text_icons,
	expect_flags,
	expect_cosmetic_flags,
	expect_achievements,
	expect_portrait_textures,
)


def collect_expectations(root: Path) -> List[Expectation]:
	rows: List[Expectation] = []
	for extractor in EXTRACTORS:
		rows.extend(extractor(root))
	return rows


def expectation_resolves(row: Expectation, sprites: Set[str], roots: Tuple[Path, ...]) -> bool:
	"""Return True when a sprite name or file expectation resolves."""
	expected = str(row["expected"])
	if row["kind"] == "sprite":
		return expected in sprites
	if row["kind"] == "asset":
		return resolve_asset(expected)
	if row["kind"] == "prefix":
		return any(flag_prefix_exists(root, expected) for root in roots)
	return any((root / expected).is_file() for root in roots)


def flag_prefix_exists(root: Path, prefix: str) -> bool:
	"""True when `<prefix>.tga` or `<prefix>_<suffix>.tga` exists under root."""
	folder, _, stem = prefix.rpartition("/")
	for path in files(mod_store(root), root, folder, f"{stem}*.tga", recursive=False):
		if path.name == f"{stem}.tga" or path.name.startswith(f"{stem}_"):
			return True
	return False


def run_calibration() -> int:
	"""Measure every implicit rule against the installed vanilla tree only."""
	vanilla_sprites = set(collect_registered(VANILLA_ROOT, set()))
	rows = collect_expectations(VANILLA_ROOT)
	tally: Dict[str, Counter] = defaultdict(Counter)
	samples: Dict[str, List[str]] = defaultdict(list)
	for row in rows:
		ok = expectation_resolves(row, vanilla_sprites, (VANILLA_ROOT,))
		tally[str(row["family"])]["checked"] += 1
		if ok:
			tally[str(row["family"])]["resolved"] += 1
		elif len(samples[str(row["family"])]) < 6:
			samples[str(row["family"])].append(f"{row['expected']}  <- {row['file']} ({row['owner']})")
	print("Vanilla calibration of implicit rules (same extractors, vanilla root only)")
	for family in sorted(tally):
		counts = tally[family]
		print(f"{family:24s} checked {counts['checked']:6d}  resolved {counts['resolved']:6d}  unresolved {counts['checked'] - counts['resolved']:6d}")
		for sample in samples.get(family, []):
			print(f"    e.g. {sample}")
	calibrate_model_rules()
	return 0


def audit_implicit(findings: Findings, sprites: Set[str]) -> None:
	"""Check implicit engine lookups against the mod and vanilla registries."""
	roots = (REPO_ROOT, VANILLA_ROOT)
	for row in collect_expectations(REPO_ROOT):
		family = str(row["family"])
		findings.implicit_checked[family] += 1
		if expectation_resolves(row, sprites, roots):
			if row["kind"] == "sprite":
				findings.implicit_ok_names.add(str(row["expected"]))
			continue
		findings.implicit_missing.append({key: str(value) for key, value in row.items()})
	for row in expect_bare_event_pictures(REPO_ROOT):
		findings.implicit_unverified.append(row)


# ---------------------------------------------------------------------------
# 3D model registration (question 6). A model reaches the game through four
# links: a `.mesh` file, a `pdxmesh` block that names it, an `entity` block that
# names the `pdxmesh`, and a sub-unit `sprite` whose `<sprite>_entity` is that
# entity. Every link is read from source, and the mesh objects are read from the
# PDX binary, so a break shows before anyone launches the game.
# ---------------------------------------------------------------------------

MODEL_TEXTURE_KEYS = ("texture_diffuse", "texture_normal", "texture_specular")
MODEL_SOURCE_SUFFIXES = (".asset", ".gfx")
MODEL_SOURCE_FOLDERS = ("gfx", "interface")
PDX_BINARY_MAGIC = b"@@b@"
PDX_TEXT_MAGIC = b"@@t@"


# These are NamedTuples, not dataclasses: `gfx/gfx.py` imports this file without registering it in
# `sys.modules`, and a dataclass defined under `from __future__ import annotations` fails there.
class MeshSettings(NamedTuple):
	"""A `meshsettings` block: the mesh object it configures and the textures it names."""
	name: str
	line: int
	textures: List[Tuple[str, str, int]]  # (key, file name, line)


class PdxMesh(NamedTuple):
	"""A `pdxmesh` block: the `.mesh` file, its animation ids and its `meshsettings`."""
	name: str
	file: str
	path: str
	line: int
	file_line: int
	animations: List[Tuple[str, str, int]]  # (id, animation name, line)
	settings: List[MeshSettings]


class ModelAnimation(NamedTuple):
	"""An `animation` block of an `.asset` file: a name for one `.anim` file."""
	name: str
	file: str
	path: str
	line: int
	file_line: int


class ModelEntity(NamedTuple):
	"""An `entity` block: the `pdxmesh` it shows, its states and the entities it attaches."""
	name: str
	pdxmesh: Optional[str]
	path: str
	line: int
	pdxmesh_line: int
	states: List[Tuple[str, str, int]]  # (state, animation id, line)
	attaches: List[Tuple[str, str, int]]  # (slot, entity, line)


class ModelRegistry:
	"""The model definitions of some roots, by name; the first definition of a name wins."""

	def __init__(self) -> None:
		self.pdxmeshes: Dict[str, PdxMesh] = {}
		self.animations: Dict[str, ModelAnimation] = {}
		self.entities: Dict[str, ModelEntity] = {}


def pdx_object_names(data: bytes) -> Optional[List[str]]:
	"""Return the names of the mesh objects in the bytes of a PDX binary `.mesh` file.

	The file is the `@@b@` header followed by nested objects and typed properties. `[`
	repeated `depth` times starts an object whose name ends at a NUL byte. `!` starts a
	property: one length byte, the name, a type letter and a counted array (`i` int32,
	`f` float32, or `s` strings that each carry a length). The mesh objects are the
	children of the top-level `object`. This reads names only. A text mesh (`@@t@`)
	returns None, and anything malformed raises ValueError, IndexError or struct.error.
	"""
	if data[:4] == PDX_TEXT_MAGIC:
		return None
	if data[:4] != PDX_BINARY_MAGIC:
		raise ValueError("missing the PDX '@@b@' header")
	names: List[str] = []
	top = ""
	position = 4
	while position < len(data):
		marker = data[position]
		if marker == 0x5B:
			depth = 0
			while position < len(data) and data[position] == 0x5B:
				depth += 1
				position += 1
			end = data.find(b"\0", position)
			if end < 0:
				raise ValueError("an object name has no end")
			name = data[position:end].decode("utf-8", errors="replace")
			if depth == 1:
				top = name
			elif depth == 2 and top == "object":
				names.append(name)
			position = end + 1
		elif marker == 0x21:
			position = _skip_pdx_property(data, position)
		else:
			raise ValueError(f"unexpected byte {marker:#04x} at offset {position}")
	return names


def _skip_pdx_property(data: bytes, position: int) -> int:
	"""Return the offset after the property that starts at `position` (its `!`)."""
	position += 2 + data[position + 1]
	kind = data[position:position + 1]
	if kind not in (b"i", b"f", b"s"):
		raise ValueError(f"unknown property type {kind!r} at offset {position}")
	(count,) = struct.unpack_from("<I", data, position + 1)
	position += 5
	if kind == b"s":
		for _ in range(count):
			(length,) = struct.unpack_from("<I", data, position)
			position += 4 + length
	else:
		position += 4 * count
	if position > len(data):
		raise ValueError("a property runs past the end of the file")
	return position


def _scalar_node(nodes: list, key: str) -> Optional[Tuple[str, int]]:
	"""Return the unquoted value of the first `key = value` in `nodes` and its line."""
	for name, _operator, value, line in nodes:
		if name == key and isinstance(value, str):
			return unquote(value), line
	return None


def _read_meshsettings(block: list, line: int) -> Optional[MeshSettings]:
	name = _scalar_node(block, "name")
	if name is None:
		return None
	textures = []
	for key in MODEL_TEXTURE_KEYS:
		texture = _scalar_node(block, key)
		if texture is not None:
			textures.append((key, texture[0], texture[1]))
	return MeshSettings(name[0], line, textures)


def _read_pdxmesh(block: list, path: str, line: int) -> Optional[PdxMesh]:
	name, file = _scalar_node(block, "name"), _scalar_node(block, "file")
	if name is None or file is None:
		return None
	animations: List[Tuple[str, str, int]] = []
	settings: List[MeshSettings] = []
	for key, _operator, value, child_line in block:
		if not isinstance(value, list):
			continue
		if key == "animation":
			identifier, kind = _scalar_node(value, "id"), _scalar_node(value, "type")
			if identifier is not None and kind is not None:
				animations.append((identifier[0], kind[0], child_line))
		elif key == "meshsettings":
			block_settings = _read_meshsettings(value, child_line)
			if block_settings is not None:
				settings.append(block_settings)
	return PdxMesh(name[0], file[0], path, line, file[1], animations, settings)


def _read_entity(block: list, path: str, line: int) -> Optional[ModelEntity]:
	name = _scalar_node(block, "name")
	if name is None:
		return None
	pdxmesh = _scalar_node(block, "pdxmesh")
	states: List[Tuple[str, str, int]] = []
	attaches: List[Tuple[str, str, int]] = []
	for key, _operator, value, _child_line in block:
		if not isinstance(value, list):
			continue
		if key == "state":
			state, animation = _scalar_node(value, "name"), _scalar_node(value, "animation")
			if state is not None and animation is not None:
				states.append((state[0], animation[0], animation[1]))
		elif key == "attach":
			slot = _scalar_node(value, "name")
			for target_key, _op, target, target_line in value:
				if target_key not in (None, "name") and isinstance(target, str):
					attaches.append((slot[0] if slot else "", unquote(target), target_line))
	return ModelEntity(name[0], pdxmesh[0] if pdxmesh else None, path, line, pdxmesh[1] if pdxmesh else line, states, attaches)


def _read_animation(block: list, path: str, line: int) -> Optional[ModelAnimation]:
	name, file = _scalar_node(block, "name"), _scalar_node(block, "file")
	if name is None or file is None:
		return None
	return ModelAnimation(name[0], file[0], path, line, file[1])


def _collect_model_definitions(nodes: list, registry: ModelRegistry, path: str, is_asset: bool) -> None:
	"""Add the `pdxmesh`, `entity` and (in `.asset` files) `animation` blocks of `nodes` to the registry.

	The first definition of a name wins. `animation` blocks of a `.gfx` file are 2D sprite
	animations, so only an `.asset` file defines a model animation.
	"""
	for key, _operator, value, line in nodes:
		if not isinstance(value, list):
			continue
		if key == "pdxmesh":
			mesh = _read_pdxmesh(value, path, line)
			if mesh is not None:
				registry.pdxmeshes.setdefault(mesh.name, mesh)
		elif key == "entity":
			entity = _read_entity(value, path, line)
			if entity is not None:
				registry.entities.setdefault(entity.name, entity)
		elif key == "animation":
			animation = _read_animation(value, path, line) if is_asset else None
			if animation is not None:
				registry.animations.setdefault(animation.name, animation)
		else:
			_collect_model_definitions(value, registry, path, is_asset)


def _parse_source(path: Path) -> list:
	"""Parse a script file into `lib.clausewitz` nodes with their lines; an unreadable file is empty."""
	try:
		return parse(path.read_bytes().decode("utf-8-sig", errors="replace"))
	except OSError:
		return []


def plain_models(registry: ModelRegistry) -> Tuple[Dict, Dict, Dict]:
	"""The definitions of a registry as plain values, which is all a store holds."""
	return ({name: tuple(mesh._replace(settings=[tuple(row) for row in mesh.settings])) for name, mesh in registry.pdxmeshes.items()},
		{name: tuple(row) for name, row in registry.animations.items()},
		{name: tuple(row) for name, row in registry.entities.items()})


def add_models(registry: ModelRegistry, plain: Tuple[Dict, Dict, Dict]) -> ModelRegistry:
	"""Add the definitions of `plain_models`; a name the registry knows keeps its first definition."""
	meshes, animations, entities = plain
	for name, row in meshes.items():
		registry.pdxmeshes.setdefault(name, PdxMesh(*row[:-1], [MeshSettings(*settings) for settings in row[-1]]))
	for name, row in animations.items():
		registry.animations.setdefault(name, ModelAnimation(*row))
	for name, row in entities.items():
		registry.entities.setdefault(name, ModelEntity(*row))
	return registry


def file_models(root: Path, path: Path) -> Tuple[Dict, Dict, Dict]:
	part = ModelRegistry()
	_collect_model_definitions(_parse_source(path), part, _rel(root, path), path.suffix.lower() == ".asset")
	return plain_models(part)


def scan_model_registry(roots: Sequence[Path]) -> ModelRegistry:
	"""Read every `.gfx` and `.asset` file below `gfx/` and `interface/` of each root; the game keeps its models in `gfx/`."""
	registry = ModelRegistry()
	for root in roots:
		store = mod_store(root)
		for folder in MODEL_SOURCE_FOLDERS:
			for path in files(store, root, folder):
				if path.suffix.lower() not in MODEL_SOURCE_SUFFIXES or (store is None and not path.is_file()):
					continue
				add_models(registry, reading(store, "models", path, lambda p, root=root: file_models(root, p)))
	return registry


def game_model_roots() -> List[Path]:
	"""Return the installed game's root and the root of each DLC package; each is laid out like a mod."""
	roots = [VANILLA_ROOT]
	for folder in ("dlc", "integrated_dlc"):
		base = VANILLA_ROOT / folder
		if base.is_dir():
			roots.extend(sorted(path for path in base.iterdir() if path.is_dir()))
	return roots


class ModelLookup:
	"""Resolve model names and files against the audited roots first and then the installed game."""

	def __init__(self, mod_roots: Sequence[Path], game_roots: Sequence[Path]) -> None:
		self.roots = [*mod_roots, *game_roots]
		self.mod = scan_model_registry(mod_roots)
		if list(mod_roots) == list(game_roots):
			self.game = self.mod
		else:
			self.game = add_models(ModelRegistry(), kept(STORE, "game_models", "", lambda: plain_models(scan_model_registry(game_roots))))
		self._objects: Dict[Path, Tuple[Optional[List[str]], str]] = {}

	def pdxmesh(self, name: str) -> Optional[PdxMesh]:
		return self.mod.pdxmeshes.get(name) or self.game.pdxmeshes.get(name)

	def has_animation(self, name: str) -> bool:
		return name in self.mod.animations or name in self.game.animations

	def has_entity(self, name: str) -> bool:
		return name in self.mod.entities or name in self.game.entities

	def find_file(self, relative_path: str) -> Optional[Path]:
		"""Return the file at `relative_path` below the first root that has it, or None."""
		relative_path = relative_path.replace("\\", "/").lstrip("/")
		for root in self.roots:
			candidate = root / relative_path
			if candidate.is_file():
				return candidate
		return None

	def mesh_objects(self, path: Path) -> Tuple[Optional[List[str]], str]:
		"""Return (object names, "") for a readable mesh, (None, "") for a text mesh and (None, reason) for an unreadable one."""
		if path not in self._objects:
			try:
				self._objects[path] = (reading(STORE, "mesh_objects", path, lambda p: pdx_object_names(p.read_bytes())), "")
			except (OSError, ValueError, IndexError, struct.error) as error:
				self._objects[path] = (None, str(error) or type(error).__name__)
		return self._objects[path]


def _missing_file_row(source: str, line: int, declared: str, missing_rule: str, kind: str) -> Row:
	"""A declared file that is absent: an error, or a warning when the file name exists elsewhere."""
	if resolve_asset(posixpath.basename(declared.replace("\\", "/"))):
		return ("GFX-3D-FILE-PATH", source, line, f"{kind} {declared} is not at that path, but a file of that name exists elsewhere, so the declared path is wrong")
	return (missing_rule, source, line, f"{kind} {declared} does not exist in the mod or the installed game")


def _meshsettings_rows(mesh: PdxMesh, mesh_path: Path, lookup: ModelLookup) -> List[Row]:
	"""Compare the `meshsettings` names of `mesh` with the object names stored in its `.mesh` file."""
	objects, problem = lookup.mesh_objects(mesh_path)
	if problem:
		return [("GFX-3D-MESH-UNREADABLE", mesh.path, mesh.file_line, f"{mesh.file} cannot be read as a PDX binary mesh: {problem}")]
	if objects is None:
		return []
	lowered = {name.lower() for name in objects}
	listing = ", ".join(objects[:6]) + (", ..." if len(objects) > 6 else "")
	rows: List[Row] = []
	for settings in mesh.settings:
		if settings.name in objects:
			continue
		if settings.name.lower() in lowered:
			rows.append(("GFX-3D-MESHSETTINGS-CASE", mesh.path, settings.line, f"meshsettings {settings.name} of {mesh.name} differs only in case from an object of {mesh.file} ({listing})"))
		else:
			rows.append(("GFX-3D-MESHSETTINGS", mesh.path, settings.line, f"meshsettings {settings.name} of {mesh.name} is not an object of {mesh.file} (objects: {listing})"))
	return rows


def check_pdxmesh(mesh: PdxMesh, lookup: ModelLookup) -> List[Row]:
	"""Check the mesh file, animation types, textures and `meshsettings` names of one `pdxmesh` block."""
	rows: List[Row] = []
	mesh_path = lookup.find_file(mesh.file)
	if mesh_path is None:
		rows.append(_missing_file_row(mesh.path, mesh.file_line, mesh.file, "GFX-3D-MESH-MISSING", "mesh"))
	for identifier, animation, line in mesh.animations:
		if not lookup.has_animation(animation):
			rows.append(("GFX-3D-ANIM-UNDEFINED", mesh.path, line, f"animation {identifier} of {mesh.name} uses {animation}, which no animation block defines in the mod or the installed game"))
	for settings in mesh.settings:
		for key, texture, line in settings.textures:
			if not resolve_asset(texture):
				rows.append(("GFX-3D-TEXTURE-MISSING", mesh.path, line, f"{key} {texture} of {mesh.name} does not exist in the mod or the installed game"))
	if mesh_path is not None and mesh.settings:
		rows.extend(_meshsettings_rows(mesh, mesh_path, lookup))
	return rows


def check_animation(animation: ModelAnimation, lookup: ModelLookup) -> List[Row]:
	"""An animation `file` is a name next to its `.asset` file; a path from the root also works."""
	declared = animation.file.replace("\\", "/")
	if lookup.find_file(posixpath.join(posixpath.dirname(animation.path), declared)) or lookup.find_file(declared):
		return []
	return [_missing_file_row(animation.path, animation.file_line, animation.file, "GFX-3D-ANIM-MISSING", "animation file")]


def check_entity(entity: ModelEntity, lookup: ModelLookup) -> List[Row]:
	"""Check that the `pdxmesh` of an entity exists, defines its states' animations, and that attach targets exist."""
	rows: List[Row] = []
	if entity.pdxmesh is not None:
		mesh = lookup.pdxmesh(entity.pdxmesh)
		if mesh is None:
			rows.append(("GFX-3D-ENTITY-PDXMESH", entity.path, entity.pdxmesh_line, f"entity {entity.name} uses pdxmesh {entity.pdxmesh}, which neither the mod nor the installed game defines"))
		else:
			known = {identifier for identifier, _animation, _line in mesh.animations}
			for state, animation, line in entity.states:
				if animation not in known:
					rows.append(("GFX-3D-STATE-ANIMATION", entity.path, line, f"state {state} of {entity.name} plays animation {animation}, which pdxmesh {mesh.name} does not define"))
	for slot, target, line in entity.attaches:
		if not lookup.has_entity(target):
			rows.append(("GFX-3D-ATTACH-ENTITY", entity.path, line, f"attach {slot} of {entity.name} names entity {target}, which neither the mod nor the installed game defines"))
	return rows


def check_unit_sprites(mod_roots: Sequence[Path], lookup: ModelLookup) -> List[Row]:
	"""Every sub-unit `sprite = x` needs an entity named `x_entity`; all 42 sprites of vanilla follow this."""
	rows: List[Row] = []
	def unit_sprites(path: Path) -> List[Tuple[str, Tuple[str, int]]]:
		found = []
		for key, _operator, value, _line in _parse_source(path):
			if key != "sub_units" or not isinstance(value, list):
				continue
			for unit, _unit_operator, block, _unit_line in value:
				sprite = _scalar_node(block, "sprite") if isinstance(block, list) else None
				if sprite is not None:
					found.append((unit, sprite))
		return found

	for root in mod_roots:
		for path in _files(root, "common/units"):
			for unit, sprite in reading(mod_store(root), "unit_sprites", path, unit_sprites):
				if not lookup.has_entity(f"{sprite[0]}_entity"):
					rows.append(("GFX-3D-UNIT-ENTITY", _rel(root, path), sprite[1], f"sprite {sprite[0]} of {unit} has no entity named {sprite[0]}_entity in the mod or the installed game"))
	return rows


def audit_model_registration(findings: Findings, mod_roots: Sequence[Path], game_roots: Sequence[Path]) -> None:
	"""Run every 3D registration rule over the definitions of `mod_roots`, resolving names against `game_roots` too."""
	lookup = ModelLookup(mod_roots, game_roots)
	for mesh in lookup.mod.pdxmeshes.values():
		findings.registration.extend(check_pdxmesh(mesh, lookup))
	for animation in lookup.mod.animations.values():
		findings.registration.extend(check_animation(animation, lookup))
	for entity in lookup.mod.entities.values():
		findings.registration.extend(check_entity(entity, lookup))
	findings.registration.extend(check_unit_sprites(mod_roots, lookup))


def calibrate_model_rules() -> None:
	"""Run the 3D rules on the installed game and every DLC against itself and print what each reports."""
	roots = game_model_roots()
	findings = Findings()
	audit_model_registration(findings, roots, roots)
	lookup = ModelLookup(roots, roots)
	print()
	print("3D registration rules on the installed game (its definitions and every DLC package, resolved against themselves)")
	print(f"  {len(lookup.mod.pdxmeshes)} pdxmesh, {len(lookup.mod.entities)} entity, {len(lookup.mod.animations)} animation definitions")
	counts = Counter(row[0] for row in findings.registration)
	for rule in sorted(MODEL_RULES):
		print(f"{rule:28s} {MODEL_RULES[rule]:8s} reported {counts[rule]:6d}")
		for _rule, source, line, message in [row for row in findings.registration if row[0] == rule][:3]:
			print(f"    e.g. {source}:{line}: {message}")


CHECK = "asset-wiring"
MODEL_RULES = {
	"GFX-3D-MESH-MISSING": "error",
	"GFX-3D-ANIM-MISSING": "error",
	"GFX-3D-ANIM-UNDEFINED": "error",
	"GFX-3D-ENTITY-PDXMESH": "error",
	"GFX-3D-UNIT-ENTITY": "error",
	"GFX-3D-MESHSETTINGS": "error",
	"GFX-3D-TEXTURE-MISSING": "error",
	"GFX-3D-FILE-PATH": "warning",
	"GFX-3D-MESH-UNREADABLE": "warning",
	"GFX-3D-MESHSETTINGS-CASE": "warning",
	"GFX-3D-STATE-ANIMATION": "warning",
	"GFX-3D-ATTACH-ENTITY": "warning",
}
LEVELS = {
	"GFX-UNRESOLVED": "error",
	"GFX-MISSING-FILE": "error",
	"GFX-MISSING-VANILLA-FILE": "error",
	"GFX-IMPLICIT": "error",
	"GFX-EVENT-PICTURE-UNVERIFIED": "warning",
	"GFX-DEAD-REGISTRATION": "review",
	"GFX-DYNAMIC-PREFIX": "review",
	"GFX-DOCUMENTATION-NAME": "review",
	**MODEL_RULES,
}


def normalised_findings(findings: Findings) -> List[Finding]:
	"""Map every finding category onto the shared `lib.report` contract."""
	rows: List[Finding] = []

	def add(rule: str, path: object, message: str) -> None:
		rows.append(Finding(CHECK, rule, LEVELS[rule], relative(path), 0, message))

	for row in findings.unresolved_refs:
		for source in row["sources"]:
			add("GFX-UNRESOLVED", source, f"{row['name']} is registered in neither the mod nor vanilla")
	for row in findings.missing_files:
		add("GFX-MISSING-FILE", row["file"], f"{row['reference']} does not exist on disk")
	for row in findings.missing_vanilla_files:
		add("GFX-MISSING-VANILLA-FILE", "vanilla/" + relative(row["file"]), f"{row['name']} points at missing {row['reference']}")
	for row in findings.implicit_missing:
		add("GFX-IMPLICIT", row["file"], f"[{row['family']}] {row['expected']} for {row['owner']} is missing in the mod and vanilla")
	for row in findings.implicit_unverified:
		add("GFX-EVENT-PICTURE-UNVERIFIED", row["file"], f"bare event picture {row['name']} has no confirmed lookup rule")
	for row in findings.dead_definitions:
		add("GFX-DEAD-REGISTRATION", row["definitions"][0] if row["definitions"] else "", f"{row['name']} is referenced nowhere")
	for row in findings.dynamic_refs:
		add("GFX-DYNAMIC-PREFIX", row["sources"][0] if row["sources"] else "", f"{row['name']} is a runtime-built prefix")
	for row in findings.documentation_refs:
		add("GFX-DOCUMENTATION-NAME", row["sources"][0] if row["sources"] else "", f"{row['name']} appears only in documentation")
	rows.extend(Finding(CHECK, rule, LEVELS[rule], relative(path), line, message) for rule, path, line, message in findings.registration)
	return rows


def prepare() -> Optional[int]:
	"""The exit status when the game is missing, else None after opening the store of this run."""
	global STORE
	missing_game = require_game_dir()
	if missing_game is None:
		STORE = open_store(REPO_ROOT, "asset-wiring", [__file__], VANILLA_ROOT)
	return missing_game


def report_asset_index() -> None:
	print("indexing asset filenames ...", file=sys.stderr)
	index = build_asset_index()
	print(f"  {len(index)} distinct asset filenames", file=sys.stderr)


def main() -> int:
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--json", type=Path, help="also write the findings as JSON")
	parser.add_argument(
		"--calibrate-vanilla",
		action="store_true",
		help="measure each implicit lookup rule and each 3D registration rule against the vanilla install and exit",
	)
	parser.add_argument("--root", type=Path, help="audit this mod folder instead of the repository that holds the tool")
	add_arguments(parser)
	arguments = parser.parse_args()
	if arguments.root:
		global REPO_ROOT
		REPO_ROOT = arguments.root.resolve()
	missing_game = prepare()
	if missing_game is not None:
		return missing_game
	if arguments.calibrate_vanilla:
		return run_calibration()

	findings = Findings()

	print("indexing mod gfx registrations ...", file=sys.stderr)
	mod_registered = collect_registered(REPO_ROOT, EXCLUDED_TOP_LEVEL)
	findings.registered_count = len(mod_registered)
	print(f"  {len(mod_registered)} GFX names registered here", file=sys.stderr)

	print("indexing vanilla gfx registrations ...", file=sys.stderr)
	vanilla_registered = collect_registered(VANILLA_ROOT, set())
	findings.vanilla_registered = len(vanilla_registered)
	print(f"  {len(vanilla_registered)} GFX names registered in vanilla", file=sys.stderr)

	print("indexing references ...", file=sys.stderr)
	references, defined_in = collect_references()
	print(f"  {len(references)} distinct GFX names referenced", file=sys.stderr)

	# Literal names that end in `_` are prefixes that a script builds at runtime
	# (for example `GFX_decision_<x>_`), so they are dynamic rather than missing.
	# A name seen only in Markdown is a documentation placeholder.
	for name, sources in sorted(references.items()):
		if name in mod_registered or name in vanilla_registered:
			continue
		row = {"name": name, "sources": sorted(sources)[:4], "count": len(sources)}
		if all(source.endswith(".md") for source in sources):
			findings.documentation_refs.append(row)
		elif name.endswith("_"):
			findings.dynamic_refs.append(row)
		else:
			findings.unresolved_refs.append(row)

	dynamic_prefixes = [row["name"] for row in findings.dynamic_refs]
	print("checking implicit engine lookups ...", file=sys.stderr)
	audit_implicit(findings, set(mod_registered) | set(vanilla_registered))
	print(f"  {sum(findings.implicit_checked.values())} implicit lookups checked", file=sys.stderr)

	suppressed_by_implicit = 0
	dynamic_dead: List[Dict[str, object]] = []
	for name, definitions in sorted(mod_registered.items()):
		# Discount the file that defines the sprite: its own `name = "GFX_..."`
		# line is not a use of the sprite.
		external = references.get(name, set()) - set(definitions)
		if external:
			continue
		if name in findings.implicit_ok_names:
			suppressed_by_implicit += 1
			continue
		row = {"name": name, "definitions": definitions[:3], "count": len(definitions)}
		if any(name.startswith(prefix) for prefix in dynamic_prefixes):
			dynamic_dead.append(row)
			continue
		findings.dead_definitions.append(row)

	report_asset_index()

	audit_definitions(findings)
	audit_entities(findings)
	# A vanilla sprite that the mod re-registers is overridden by the mod's own
	# definition, so its broken vanilla texture no longer reaches the game.
	audit_referenced_vanilla_definitions(findings, set(references) - set(mod_registered))

	paths = requested_paths(arguments)
	selected = select(normalised_findings(findings), paths)
	if paths:
		print_findings(CHECK, selected)
		if arguments.json:
			merge_json(arguments.json, selected, LEVELS)
		return exit_code(selected, arguments.fail_on)

	print()
	print("=" * 78)
	print("Static asset wiring audit")
	print("=" * 78)
	print(f"GFX registered here      : {findings.registered_count}")
	print(f"GFX referenced           : {len(references)}")
	print(f"unresolved references    : {len(findings.unresolved_refs)}")
	print(f"dead registrations       : {len(findings.dead_definitions)}")
	print(f"missing files on disk    : {len(findings.missing_files)}")
	print(f"missing vanilla files    : {len(findings.missing_vanilla_files)}")
	print(f"implicit lookups missing : {len(findings.implicit_missing)}")
	print(f"dynamic name prefixes    : {len(findings.dynamic_refs)} (not counted)")
	print(f"documentation-only names : {len(findings.documentation_refs)} (not counted)")
	print(f"dead after implicit use  : suppressed {suppressed_by_implicit}, dynamic-prefix candidates {len(dynamic_dead)}")

	print()
	print("implicit lookups by family (checked / missing):")
	families = sorted(set(findings.implicit_checked) | {str(r["family"]) for r in findings.implicit_missing})
	missing_by_family = Counter(str(r["family"]) for r in findings.implicit_missing)
	for family in families:
		print(f"  {family:24s} {findings.implicit_checked[family]:6d} / {missing_by_family[family]:5d}")

	def section(title: str, rows: List[str], limit: int = 40) -> None:
		print()
		print(f"--- {title} ({len(rows)}) ---")
		for row in rows[:limit]:
			print(f"  {row}")
		if len(rows) > limit:
			print(f"  ... {len(rows) - limit} more")

	section(
		"implicit engine lookups missing in mod and vanilla",
		[f"[{r['family']}] {r['expected']}  <- {r['file']} ({r['owner']})" for r in findings.implicit_missing],
		limit=400,
	)
	section(
		"unverified bare event pictures (not counted)",
		[f"{r['name']}  <- {r['file']}" for r in findings.implicit_unverified],
		limit=20,
	)
	section(
		"dynamic name prefixes (not counted)",
		[f"{r['name']}  ({r['count']} sites)  {', '.join(r['sources'][:2])}" for r in findings.dynamic_refs],
	)
	section(
		"documentation-only names (not counted)",
		[f"{r['name']}  ({r['count']} sites)  {', '.join(r['sources'][:2])}" for r in findings.documentation_refs],
	)
	section(
		"unresolved GFX references",
		[f"{r['name']}  ({r['count']} sites)  {', '.join(r['sources'][:2])}" for r in findings.unresolved_refs],
	)
	section(
		"missing files on disk",
		[f"{m['reference']}  <- {m['file']}" for m in findings.missing_files],
	)
	section(
		"missing files in referenced vanilla GFX",
		[
			f"{m['reference']}  <- {m['file']} ({m['name']})"
			for m in findings.missing_vanilla_files
		],
	)
	section(
		"dead registrations",
		[f"{d['name']}  <- {', '.join(d['definitions'][:1])}" for d in findings.dead_definitions],
		limit=60,
	)

	if arguments.json:
		payload = {
			"registered_count": findings.registered_count,
			"vanilla_registered": findings.vanilla_registered,
			"referenced_count": len(references),
			"unresolved_refs": findings.unresolved_refs,
			"dead_definitions": findings.dead_definitions,
			"missing_files": findings.missing_files,
			"missing_vanilla_files": findings.missing_vanilla_files,
			"implicit_checked": dict(findings.implicit_checked),
			"implicit_missing": findings.implicit_missing,
			"implicit_unverified": findings.implicit_unverified,
			"dynamic_refs": findings.dynamic_refs,
			"documentation_refs": findings.documentation_refs,
			"dead_suppressed_by_implicit": suppressed_by_implicit,
		}
		arguments.json.write_text(
			json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
		)
		merge_json(arguments.json, selected, LEVELS)
		print(f"\nwrote {arguments.json}")
	print()
	print_findings(CHECK, selected, show_levels=("error",))
	return exit_code(selected, arguments.fail_on)


if __name__ == "__main__":
	raise SystemExit(main())
