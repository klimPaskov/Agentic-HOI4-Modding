"""Load rules for a mod that adds a country or ships a descriptor: what game 1.20.1 logged on a benchmark proof mod while the
other checks passed it. Called by `audit_load_rules.py`, so the findings run under the `load-rules` check and in the gate.

Found by loading a benchmark proof mod in the game (Operation Postern 1.20.1, 10 Dec): four faults, each with an `error.log`
line or a missing screen, none of them seen by any kit check.

- `LOAD-DESCRIPTOR-VERSION` (error): `supported_version` in `descriptor.mod` is a bare major such as `1.*`. The game logged
  `Invalid supported_version in file: mod/<name>.mod` and treats the mod as unversioned. Write the minor too (`1.20.*`, from
  `rawVersion` in the game's `launcher-settings.json`). `*` and a full version are valid. A descriptor with no
  `supported_version` is a warning (`LOAD-DESCRIPTOR-VERSION-MISSING`). A valid version for another minor than the
  installed game's, such as `1.19.*` on game 1.20.3, is a warning too (`LOAD-DESCRIPTOR-VERSION-OLD`): the launcher marks the
  mod out of date (a mod shipped so with every other check green).
- `LOAD-IDEA-HIDDEN-KEY` (error): an idea sets `hidden = yes`. No idea has that key (`hidden` is a key of an idea category in
  `common/idea_tags/`); the game logged `Unexpected token: hidden` and skipped the idea. Put the idea in the `hidden_ideas`
  block, or write `ledger = hidden` for the intelligence ledger only.
- `LOAD-COUNTRY-NAMES` (error): a country the mod adds (a tag in its `common/country_tags/` with a `history/countries/` file)
  has no block in `common/names/` with male names and surnames (surnames at the block's top or inside `male`). The game logged `Failed to generate a name for a character of
  origins <country>` each time it made an officer or a leader for it (three times in one month of play).
- `LOAD-STATE-BUILDING-CAP` (error): a mod state file sets a state building above its `state_max` (`level_cap` in
  `common/buildings/`, the mod's own file first, then the base game's), such as `infrastructure = 6` where the cap is 5.
  The game logged `Trying to set invalid state building "infrastructure" to state #<id>` for a proof mod's capital.
- `LOAD-AI-ROLE-TOKEN` (error): an `ai_strategy` of type `unit_ratio` names a role that the base game uses only with
  `role_ratio`, such as `naval_screen`. The game logged `Malformed token: naval_screen` for a proof mod and dropped the
  strategy. `unit_ratio` takes a unit or equipment type (`screen_ship`, `capital_ship`, `fighter`).
- `LOAD-COUNTRY-INDUSTRY` (error): a new country whose states at game start (`owner = TAG` in the `history` block of a mod
  `history/states/` file, outside dated blocks) hold no `industrial_complex` (civilian factories) or no `arms_factory`
  (military factories). The country cannot produce anything and its AI cannot act. Give the starting states factories in
  proportion to the country's size (the base game's small countries have about 2 to 5 civilian factories and 1 to 3 military).
- `LOAD-COUNTRY-NO-STATES` (warning): such a country owns no state at game start. A releasable that has no start needs none.
- `LOAD-COUNTRY-RESOURCES` (warning): the states it owns hold no `resources` block at all. Resources are optional.
- `LOAD-COUNTRY-MANPOWER` (warning): the states it owns hold fewer than 200,000 people together. Only a small share of them can be
  recruited, so the country shows 0 manpower and cannot train a division (seen in the game with 19,000 people on a new island).
  Luxembourg, one of the base game's smallest countries, has 294,748.

Without the base game's tag files a tag of the base game cannot be told from a new one, so the two country findings are
reported as `review` candidates only.

Countries that the base game already defines, dynamic tags (a tag file whose name holds `dynamic`) and tags without a history
file are not new playable countries and are skipped. Files named `hoi4ms_*` are Setup components and are skipped.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # .tools, for the shared lib package
from lib import clausewitz
from lib.report import Finding, PathFilter

CHECK = "load-rules"
LEVELS = {
	"LOAD-DESCRIPTOR-VERSION": "error",
	"LOAD-DESCRIPTOR-VERSION-MISSING": "warning",
	"LOAD-DESCRIPTOR-VERSION-OLD": "warning",
	"LOAD-IDEA-HIDDEN-KEY": "error",
	"LOAD-COUNTRY-NAMES": "error",
	"LOAD-STATE-BUILDING-CAP": "error",
	"LOAD-AI-ROLE-TOKEN": "error",
	"LOAD-COUNTRY-INDUSTRY": "error",
	"LOAD-COUNTRY-NO-STATES": "warning",
	"LOAD-COUNTRY-RESOURCES": "warning",
	"LOAD-COUNTRY-MANPOWER": "warning",
}
FEWEST_PEOPLE = 200_000
COMPONENT_PREFIX = "hoi4ms_"
TAG = re.compile(r"^[A-Z][A-Z0-9]{2}$")
DATED = re.compile(r"^\d+\.\d+\.\d+")
VERSION_LINE = re.compile(r'^\s*supported_version\s*=\s*"?([^"\r\n#]*)"?', re.MULTILINE)
# `*`, `1.20.*`, `1.20.1.*` and a full `1.20.1` are read by the game; `1.*` is not.
VERSION_OK = re.compile(r"^(\*|\d+\.\d+(\.\d+)*(\.\*)?)$")


def read(path: Path) -> str:
	return path.read_text(encoding="utf-8-sig", errors="replace")


def folder_files(root: Path, folder: str) -> List[Path]:
	base = root / folder
	if not base.is_dir():
		return []
	return sorted(p for p in base.rglob("*.txt") if p.is_file() and not p.name.startswith(COMPONENT_PREFIX))


def shown(root: Path, path: Path) -> str:
	try:
		return path.relative_to(root).as_posix()  # without `resolve()`, which opens every file on Windows
	except ValueError:
		return path.resolve().relative_to(root.resolve()).as_posix()


def game_version(game: Optional[Path]) -> str:
	"""The `1.NN.*` form of the installed game's `rawVersion`, or an empty string."""
	if not game:
		return ""
	try:
		import json
		raw = json.loads((game / "launcher-settings.json").read_text(encoding="utf-8")).get("rawVersion", "")
	except (OSError, ValueError, AttributeError):
		return ""
	parts = str(raw).split(".")
	return f"{parts[0]}.{parts[1]}.*" if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit() else ""


def scan_descriptor(root: Path, game: Optional[Path], selector: PathFilter) -> List[Finding]:
	path = root / "descriptor.mod"
	if not path.is_file() or not selector.matches("descriptor.mod"):
		return []
	match = VERSION_LINE.search(read(path))
	line = 1 if not match else read(path)[: match.start()].count("\n") + 1
	if not match:
		return [Finding(CHECK, "LOAD-DESCRIPTOR-VERSION-MISSING", "warning", "descriptor.mod", 1,
			"descriptor.mod sets no `supported_version`. Add one with the minor version, for example "
			f"`supported_version=\"{game_version(game) or '1.20.*'}\"`.")]
	value = match.group(1).strip()
	if VERSION_OK.match(value):
		installed = game_version(game)
		if installed and value != "*" and not value.startswith(installed[:-1]) and not installed.startswith(value.rstrip("*")):
			return [Finding(CHECK, "LOAD-DESCRIPTOR-VERSION-OLD", "warning", "descriptor.mod", line,
				f"`supported_version=\"{value}\"` names another version than the installed game ({installed}), so the launcher "
				f"marks the mod out of date. Write `supported_version=\"{installed}\"` once the mod is checked on this version.")]
		return []
	return [Finding(CHECK, "LOAD-DESCRIPTOR-VERSION", "error", "descriptor.mod", line,
		f"`supported_version=\"{value}\"` is rejected by the game (`Invalid supported_version in file: mod/<name>.mod`). "
		f"Write the minor version too: `supported_version=\"{game_version(game) or '1.20.*'}\"` "
		"(`rawVersion` of the game's launcher-settings.json, last part replaced by `*`).")]


def scan_idea_hidden(root: Path, selector: PathFilter) -> List[Finding]:
	findings: List[Finding] = []
	for path in folder_files(root, "common/ideas"):
		name = shown(root, path)
		if not selector.matches(name):
			continue
		for key, _op, top, _line in clausewitz.parse(read(path)):
			if key != "ideas" or not isinstance(top, list):
				continue
			for _category, _o, ideas, _l in top:
				if not isinstance(ideas, list):
					continue
				for idea, _o2, body, _l2 in ideas:
					if not isinstance(body, list):
						continue
					for field, _o3, value, field_line in body:
						if field == "hidden" and not isinstance(value, list):
							findings.append(Finding(CHECK, "LOAD-IDEA-HIDDEN-KEY", "error", name, field_line,
								f"idea `{idea}` sets `hidden`, which no idea has: the game logs `Unexpected token: hidden` and skips "
								"the idea. Move it into the `hidden_ideas` block, or use `ledger = hidden`."))
	return findings


def vanilla_tags(game: Optional[Path]) -> Set[str]:
	"""The base game's tags, empty when its tag files cannot be read."""
	found: Set[str] = set()
	if game:
		for path in (game / "common" / "country_tags").glob("*.txt"):
			found |= {m.group(1) for m in re.finditer(r"^\s*([A-Z][A-Z0-9]{2})\s*=", read(path), re.MULTILINE)}
	return found


def own_tags(root: Path, game: Optional[Path]) -> Dict[str, Path]:
	"""Tags the mod adds that have a history file: tag -> its country_tags file."""
	vanilla = vanilla_tags(game)
	history = {p.name.split(" ")[0].split("-")[0].strip() for p in folder_files(root, "history/countries")}
	found: Dict[str, Path] = {}
	for path in folder_files(root, "common/country_tags"):
		if "dynamic" in path.name.lower():
			continue
		for match in re.finditer(r"^\s*([A-Z][A-Z0-9]{2})\s*=", read(path), re.MULTILINE):
			tag = match.group(1)
			if tag in history and tag not in vanilla and TAG.match(tag):
				found[tag] = path
	return found


def name_blocks(root: Path) -> Dict[str, List[clausewitz.Node]]:
	blocks: Dict[str, List[clausewitz.Node]] = {}
	for path in folder_files(root, "common/names"):
		for key, _op, value, _line in clausewitz.parse(read(path)):
			if key and isinstance(value, list):
				blocks[clausewitz.unquote(key)] = value
	return blocks


def listed_count(nodes: List[clausewitz.Node], *route: str) -> int:
	"""How many words the block at `route` lists."""
	for step in route:
		nodes = next((v for k, _o, v, _l in nodes if k == step and isinstance(v, list)), [])
	return sum(1 for k, _o, v, _l in nodes if k is None and not isinstance(v, list))


def has_names(block: List[clausewitz.Node]) -> bool:
	"""Male names, and surnames at the top of the block or inside `male` (the base game writes both shapes)."""
	return listed_count(block, "male", "names") > 0 and (
		listed_count(block, "surnames") > 0 or listed_count(block, "male", "surnames") > 0)


def bookmark_tags(root: Path) -> Set[str]:
	found: Set[str] = set()
	for path in folder_files(root, "common/bookmarks"):
		for key, _op, top, _line in clausewitz.parse(read(path)):
			if key != "bookmarks" or not isinstance(top, list):
				continue
			for bkey, _o, body, _l in top:
				if bkey == "bookmark" and isinstance(body, list):
					found |= {clausewitz.unquote(k) for k, _o2, v, _l2 in body if k and isinstance(v, list) and TAG.match(clausewitz.unquote(k))}
	return found


def start_states(root: Path) -> Dict[str, List[dict]]:
	"""Owner at game start -> one entry per mod state file: its civilian and military factories and whether it has resources.

	Only the state's own `history` keys count: `owner` and `buildings` inside a dated block (`1939.1.1 = { }`) are not the start.
	Factories are the numbers written at the state level of `buildings`; the province blocks inside hold other buildings.
	"""
	owned: Dict[str, List[dict]] = {}
	for path in folder_files(root, "history/states"):
		for key, _op, state, _line in clausewitz.parse(read(path)):
			if key != "state" or not isinstance(state, list):
				continue
			history = next((v for k, _o, v, _l in state if k == "history" and isinstance(v, list)), [])
			owner = next((clausewitz.unquote(str(v)) for k, _o, v, _l in history if k == "owner" and not isinstance(v, list)), None)
			if not owner:
				continue
			people = next((str(v) for k, _o, v, _l in state if k == "manpower" and not isinstance(v, list)), "")
			entry = {"civilian": 0, "military": 0, "people": int(people) if people.isdigit() else None, "resources": any(k == "resources" and isinstance(v, list) and v for k, _o, v, _l in state)}
			for k, _o, v, _l in history:
				if k == "buildings" and isinstance(v, list):
					for bkey, _o2, count, _l2 in v:
						if isinstance(count, list) or bkey not in ("industrial_complex", "arms_factory"):
							continue
						try:
							number = int(float(str(count)))
						except ValueError:
							continue
						entry["civilian" if bkey == "industrial_complex" else "military"] += number
			owned.setdefault(owner, []).append(entry)
	return owned


def industry_findings(tag: str, where: str, states: List[dict], level: str, note: str) -> List[Finding]:
	if not states:
		return [Finding(CHECK, "LOAD-COUNTRY-NO-STATES", "warning" if level == "error" else "review", where, 1, note +
			f"{tag} owns no state at game start (no `owner = {tag}` in the `history` block of a `history/states/` file of the mod). "
			"A playable country needs states. A releasable with no start needs none.")]
	findings: List[Finding] = []
	civilian = sum(item["civilian"] for item in states)
	military = sum(item["military"] for item in states)
	missing = [name for name, count in (("civilian factories (`industrial_complex`)", civilian), ("military factories (`arms_factory`)", military)) if count == 0]
	if missing:
		findings.append(Finding(CHECK, "LOAD-COUNTRY-INDUSTRY", level, where, 1, note +
			f"{tag} owns {len(states)} state(s) at game start with no {' and no '.join(missing)}: it cannot produce anything and its AI "
			f"cannot act. Give the country civilian and military factories in its starting states, in proportion to its size "
			"(the base game's minor countries have about 2 to 5 civilian factories and 1 to 3 military factories), in the "
			"`buildings = { industrial_complex = N arms_factory = N }` block of each state's `history`."))
	if not any(item["resources"] for item in states):
		findings.append(Finding(CHECK, "LOAD-COUNTRY-RESOURCES", "warning" if level == "error" else "review", where, 1, note +
			f"the states {tag} owns at game start hold no `resources` block. Resources are optional, but a country with none "
			"has nothing to trade or build with."))
	people = [item["people"] for item in states]
	if None not in people and sum(people) < FEWEST_PEOPLE:
		findings.append(Finding(CHECK, "LOAD-COUNTRY-MANPOWER", "warning" if level == "error" else "review", where, 1, note +
			f"the states {tag} owns at game start hold {sum(people):,} people (`manpower` in the state files). Only a small share can be "
			f"recruited, so the country cannot train a division. Give a country that fights at least a million people in all."))
	return findings


def building_caps(root: Path, game: Optional[Path]) -> Dict[str, int]:
	"""Building -> its `level_cap` `state_max`: the base game's, then the mod's own `common/buildings/` over it."""
	caps: Dict[str, int] = {}
	folders = ([game / "common/buildings"] if game else []) + [root / "common/buildings"]
	for folder in folders:
		for path in sorted(folder.glob("*.txt")) if folder.is_dir() else []:
			for key, _op, top, _line in clausewitz.parse(read(path)):
				if key != "buildings" or not isinstance(top, list):
					continue
				for building, _o, body, _l in top:
					cap = next((v for k, _o2, v, _l2 in body if k == "level_cap" and isinstance(v, list)), None) if isinstance(body, list) else None
					value = next((v for k, _o3, v, _l3 in cap if k == "state_max" and not isinstance(v, list)), None) if cap else None
					if building and value is not None and str(value).isdigit():
						caps[building] = int(str(value))
	return caps


def scan_state_building_caps(root: Path, game: Optional[Path], selector: PathFilter) -> List[Finding]:
	caps = building_caps(root, game)
	findings: List[Finding] = []
	for path in folder_files(root, "history/states") if caps else []:
		name = shown(root, path)
		if not selector.matches(name):
			continue
		for key, _op, state, _line in clausewitz.parse(read(path)):
			if key != "state" or not isinstance(state, list):
				continue
			history = next((v for k, _o, v, _l in state if k == "history" and isinstance(v, list)), [])
			for k, _o, buildings, _l in history:
				if k != "buildings" or not isinstance(buildings, list):
					continue
				for building, _o2, level, line in buildings:
					if isinstance(level, list) or building not in caps or not str(level).isdigit() or int(str(level)) <= caps[building]:
						continue
					findings.append(Finding(CHECK, "LOAD-STATE-BUILDING-CAP", "error", name, line,
						f"`{building} = {level}` is above the game's cap of {caps[building]} for a state (`level_cap` `state_max` in "
						f"common/buildings/). The game logs `Trying to set invalid state building \"{building}\"` for this state. "
						f"Set it to {caps[building]} or lower."))
	return findings


def strategy_ids(nodes: List[clausewitz.Node], kind: str) -> List[Tuple[str, int]]:
	"""The `id` and line of every `ai_strategy` block of this type, at any depth."""
	found: List[Tuple[str, int]] = []
	for key, _op, value, _line in nodes:
		if not isinstance(value, list):
			continue
		if key == "ai_strategy" and any(k == "type" and v == kind for k, _o, v, _l in value):
			found += [(str(v), line) for k, _o, v, line in value if k == "id" and not isinstance(v, list)]
		else:
			found += strategy_ids(value, kind)
	return found


def scan_ai_role_tokens(root: Path, game: Optional[Path], selector: PathFilter) -> List[Finding]:
	folder = "common/ai_strategy"
	own = [path for path in folder_files(root, folder) if selector.matches(shown(root, path))]
	wanted = {path: strategy_ids(clausewitz.parse(read(path)), "unit_ratio") for path in own}
	if game is None or not any(wanted.values()):
		return []
	parsed = [clausewitz.parse(read(path)) for path in sorted((game / folder).glob("*.txt"))]
	units = {name for nodes in parsed for name, _line in strategy_ids(nodes, "unit_ratio")}
	roles = {name for nodes in parsed for name, _line in strategy_ids(nodes, "role_ratio")} - units
	return [Finding(CHECK, "LOAD-AI-ROLE-TOKEN", "error", shown(root, path), line,
		f"`{name}` is a role, and `unit_ratio` takes a unit or equipment type such as `screen_ship`, `capital_ship` or `fighter`. The "
		f"game logs `Malformed token: {name}` and drops the strategy. Use `type = role_ratio` for the role, or name a unit type.")
		for path, rows in wanted.items() for name, line in rows if name in roles]


def touches_country_files(selector: PathFilter) -> bool:
	"""A path-scoped run that holds a name list, bookmark or history file also reports the country findings."""
	folders = ("common/names", "common/bookmarks", "history/countries", "history/states")
	return any(path == folder or path.startswith(folder + "/") for path in selector.paths for folder in folders)


def scan_countries(root: Path, game: Optional[Path], selector: PathFilter) -> List[Finding]:
	tags = own_tags(root, game)
	if not tags:
		return []
	names = name_blocks(root)
	known = bool(vanilla_tags(game))
	note = "" if known else "(base game not found, so this may be a base-game tag: set HOI4_GAME_DIR) "
	related = touches_country_files(selector)
	states = start_states(root)
	findings: List[Finding] = []
	for tag, source in sorted(tags.items()):
		where = shown(root, source)
		if not (related or selector.matches(where)):
			continue
		findings += industry_findings(tag, where, states.get(tag, []), "error" if known else "review", note)
		block = names.get(tag)
		if block is None or not has_names(block):
			findings.append(Finding(CHECK, "LOAD-COUNTRY-NAMES", "error" if known else "review", where, 1, note +
				f"{tag} has no name list with male names and surnames in `common/names/`. The game logs `Failed to generate a name "
				f"for a character of origins {tag}` whenever it makes an officer or leader for it. Add `{tag} = {{ male = {{ names = "
				"{ ... } } female = { names = { ... } } surnames = { ... } callsigns = { } }` "
				"(`hoi4-new-mod/references/new-country-load-package.md`)."))
	return findings


def scan(root: Path, game: Optional[Path], selector: PathFilter) -> List[Finding]:
	return (scan_descriptor(root, game, selector) + scan_idea_hidden(root, selector) + scan_countries(root, game, selector)
		+ scan_state_building_caps(root, game, selector) + scan_ai_role_tokens(root, game, selector))
