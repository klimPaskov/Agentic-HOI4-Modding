#!/usr/bin/env python3
"""Static checks for avoidable fragility: script that breaks when the mod runs beside another mod or on a total conversion.

A mod is compatible by design when it asks the running game instead of assuming vanilla content (D-206, `hoi4-mod-compatibility`
skill). These rules find the assumptions that most often break it, and stay quiet where the design needs a fixed reference.
They are static findings about risk: none of them proves that two mods work or fail together.

Rules, under the `.tools/lib/report.py` contract:

- `COMPAT-WHOLE-FILE-OVERRIDE` (warning): a script file at the same path as a base-game file (`common/`, `events/`, `history/`,
  `interface/`, `map/`). The game keeps only the last-loaded file of a path, so the mod also replaces that file in every mod
  loaded before it: Chaos Redux's copy of `common/ideologies/00_ideologies.txt`, which adds two sub-ideologies, removes all of
  Kaiserreich's ideologies when it loads after Kaiserreich. Put new definitions in a new file. Where the base game reads the
  file by name, or the change must replace a definition, keep it and write `# compat: intended override (<reason>)` in its
  first five lines.
- `COMPAT-NAMED-FILE-OVERRIDE` (review): the same, for a file the game reads by its name (a file in `map/` or
  `history/`, `common/countries/colors.txt` and `cosmetic.txt`, a vanilla `interface/*.gui` window). Changing it means
  replacing it, so this is no mistake, but every other mod that changes the file conflicts: list it in the compatibility report.
- `COMPAT-HARDCODED-TAG` (warning): a country tag the mod does not define, used as a scope or target in content that is not
  tied to that country, with no existence check for it in the same definition. In another mod the country can be missing,
  renamed or a different place. Choose the country by what the mechanic needs (`random_country`, `every_neighbor_country`, a
  saved event target, a variable) or guard it with `country_exists = TAG`. Comparisons (`tag = X`, `original_tag = X`) are
  quiet, and so are files tied to one country: history, focus trees, characters, AI strategy, and files named after the
  country, by tag (`GER_events.txt`) or by the name `common/country_tags` gives it (`ireland_decisions.txt`).
- `COMPAT-HARDCODED-STATE` (warning): a numeric state ID used as a scope or target outside history, map and country-bound
  files. State IDs mean other places, or nothing, on another map. Select the state by its role (`capital_scope`,
  `random_owned_controlled_state` with a `limit`, `every_neighbor_state`, a saved target).
- `COMPAT-EXTERNAL-IDEOLOGY` (review): a vanilla ideology named outside the mod's adapter files. Total conversions replace the
  ideologies (Kaiserreich has ten others), so `has_government = fascism` stops matching or fails to load. Name ideologies in
  one adapter file of scripted triggers (`common/scripted_triggers/<prefix>_compat_triggers.txt`), so a patch for another mod
  replaces one file.
- `COMPAT-FIXED-GRANT` (review): a literal amount of manpower, equipment, factories or building levels given by generic
  content. A fixed grant that fits a vanilla major can be worthless to a large country or decisive for a small one in another
  mod. Scale it from the target (`num_of_factories`, `manpower`, a variable) with a minimum and a maximum, or keep it in a
  named script constant when the design wants a fixed value.

A finding is quiet when its line, or the first line of its top-level definition, holds `# compat: needed (<reason>)`.
Adapter files are scripted trigger, effect or localisation files whose name contains `compat`, `adapter` or `registry`:
naming outside content there is the recommended pattern, because a patch replaces one file. A definition that checks which
country runs it (`tag = X`, `original_tag = X`, also in a decision category's `allowed`) is about that country, so its state
IDs are design. State IDs and tags the mod defines itself (`history/states`, `common/country_tags`) are its own. Files named `hoi4ms_*` are
Setup components and are skipped.

Usage:
	python -B .tools/audits/audit_compat_rules.py
	python -B .tools/audits/audit_compat_rules.py --paths events/my_events.txt
	python -B .tools/audits/audit_compat_rules.py --root <another mod> --json .tmp/compat.json

The base game is found as the other checks find it (`.tools/lib/game.py`). Without it the override rule is skipped and
tags and ideologies are recognised from the mod's own definitions and the built-in vanilla lists. Exit status: 0 no errors
(every rule here is a warning or review), 2 when the arguments are invalid.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # .tools, for the shared lib package
from lib import clausewitz
from lib.modindex import Store, game_version, kept
from lib.report import Finding, PathFilter, add_arguments, exit_code, merge_json, print_findings, requested_paths

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK = "compat-rules"
LEVELS = {
	"COMPAT-WHOLE-FILE-OVERRIDE": "warning",
	"COMPAT-NAMED-FILE-OVERRIDE": "review",
	"COMPAT-HARDCODED-TAG": "warning",
	"COMPAT-HARDCODED-STATE": "warning",
	"COMPAT-EXTERNAL-IDEOLOGY": "review",
	"COMPAT-FIXED-GRANT": "review",
}
COMPONENT_PREFIX = "hoi4ms_"
OVERRIDE_FOLDERS = ("common/", "events/", "history/", "interface/", "map/")
SCRIPT_FOLDERS = ("common", "events")
# Content that belongs to one country by design: naming that country's tag or states there is the design, not fragility.
COUNTRY_BOUND = ("history/", "map/", "common/national_focus/", "common/characters/", "common/country_leader/",
	"common/ai_strategy/", "common/ai_strategy_plans/", "common/ai_focuses/", "common/countries/", "common/country_tags/",
	"common/bookmarks/", "common/units/", "common/names/", "common/unit_leader/", "common/autonomous_states/",
	"common/ai_areas/", "common/ai_templates/", "common/country_tag_aliases/")
# Files the game reads by their name, so changing what they define means replacing them: a map, history, the country colours,
# a vanilla window. Overriding them is not avoidable, but it is a real overlap with any other mod that changes the same file.
NAMED_FILES = re.compile(r"^(map/|history/|common/countries/(colors|cosmetic)\.txt$|interface/[^/]+\.gui$)")
# Centralised files: one place that names outside content on purpose, which a patch can replace whole.
ADAPTER_NAME = re.compile(r"compat|adapter|registry", re.IGNORECASE)
NEEDED = re.compile(r"#\s*compat:\s*(needed|intended override)", re.IGNORECASE)
TAG_TOKEN = re.compile(r"^[A-Z][A-Z0-9]{2}$")
STATE_TOKEN = re.compile(r"^[1-9][0-9]{0,4}$")
# Words that look like tags but are script keywords or scope names.
NOT_TAGS = {"AND", "NOT", "NOR", "ALL", "ANY", "ROOT", "THIS", "FROM", "PREV", "XOR", "USA_", "NAN"}
# Keys whose value is a country, as an effect target or a scope switch.
TAG_TARGET_KEYS = {"target", "declare_war_on", "add_to_faction", "puppet", "release", "release_puppet", "annex_country",
	"give_guarantee", "give_military_access", "transfer_state_to", "change_tag_from", "change_tag_to", "inherit_technology",
	"set_autonomy", "diplomatic_relation", "country", "white_peace", "end_puppet", "create_wargoal", "add_relation_modifier",
	"country_event", "add_opinion_modifier", "reverse_add_opinion_modifier", "is_subject_of", "is_in_faction_with",
	"has_war_with", "is_neighbor_of", "is_puppet_of", "has_guaranteed", "has_non_aggression_pact_with"}
# Comparisons are tests, never fragile on their own: in another mod they are false or need the same patch as the content.
TAG_TEST_KEYS = {"tag", "original_tag", "country_exists", "exists", "has_cosmetic_tag"}
STATE_KEYS = {"state", "owns_state", "controls_state", "has_full_control_of_state", "add_state_core", "remove_state_core",
	"add_state_claim", "remove_state_claim", "transfer_state", "set_capital", "add_core_of", "is_owned_and_controlled_by",
	"state_event", "set_state_owner", "set_state_controller", "capital"}
# Blocks whose numeric keys are weights or ids, not states.
NUMBER_KEY_PARENTS = {"random_list", "random_events", "random", "weights", "ai_chance", "colors", "color", "ranges"}
IDEOLOGY_KEYS = {"has_government", "ruling_party", "ideology", "has_country_leader_ideology", "set_ruling_party"}
VANILLA_IDEOLOGIES = {"democratic", "communism", "fascism", "neutrality"}
GRANTS = {
	"add_manpower": None,
	"add_equipment_to_stockpile": "amount",
	"add_offsite_building": "level",
	"add_building_construction": "level",
	"add_extra_state_shared_building_slots": None,
	"add_resource": "amount",
}
GRANT_FLOOR = {"add_manpower": 5000, "add_equipment_to_stockpile": 500, "add_offsite_building": 3, "add_building_construction": 3,
	"add_extra_state_shared_building_slots": 3, "add_resource": 8}
# Folders and keys whose top-level block holds many definitions; findings are grouped per inner definition.
CONTAINER_FOLDERS = ("common/decisions/", "common/ideas/", "common/technologies/", "common/on_actions/", "common/national_focus/")
CONTAINER_KEYS = {"ideas", "technologies", "on_actions", "focus_tree", "shared_focus", "spriteTypes", "guiTypes"}
Node = clausewitz.Node


def shown(root: Path, path: Path) -> str:
	try:
		return path.relative_to(root).as_posix()  # without `resolve()`, which opens every file on Windows
	except ValueError:
		return path.resolve().relative_to(root.resolve()).as_posix()


def read(path: Path) -> str:
	return path.read_bytes().decode("utf-8-sig", errors="replace")


def files(root: Path, folders: Sequence[str], suffixes: Sequence[str] = (".txt",)) -> List[Path]:
	found: List[Path] = []
	for folder in folders:
		base = root / folder
		if base.is_dir():
			found += [p for p in base.rglob("*") if p.is_file() and p.suffix.lower() in suffixes]
	return sorted(found)


def game_root(explicit: Optional[Path]) -> Optional[Path]:
	if explicit:
		return explicit
	try:
		from lib import game
		return game.game_dir()
	except Exception:  # noqa: BLE001 - no game means the game-reading rule is skipped, as the docstring says
		return None


def country_names(root: Path) -> Dict[str, str]:
	"""Tag to the country's file name as `common/country_tags` links it (`IRE = "countries/Ireland.txt"` gives `ireland`)."""
	names: Dict[str, str] = {}
	for path in files(root, ("common/country_tags",)):
		for key, _, value, _ in clausewitz.parse(read(path)):
			if key and TAG_TOKEN.match(key):
				stem = clausewitz.unquote(value).rsplit("/", 1)[-1].rsplit(".", 1)[0] if isinstance(value, str) else ""
				names[key] = re.sub(r"[^a-z0-9]+", "_", stem.lower()).strip("_")
	return names


def country_tags(root: Path) -> Set[str]:
	return set(country_names(root))


def file_countries(name: str, names: Dict[str, str]) -> Set[str]:
	"""Tags a file is named after, by tag (`GER_events.txt`) or by country name (`ireland_decisions.txt`)."""
	stem = re.sub(r"[^a-z0-9]+", "_", name.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower())
	words = f"_{stem}_"
	return {tag for tag, country in names.items()
		if f"_{tag.lower()}_" in words or (len(country) > 3 and f"_{country}_" in words)}


def ideologies(root: Path) -> Set[str]:
	names: Set[str] = set()
	for path in files(root, ("common/ideologies",)):
		for key, _, value, _ in clausewitz.parse(read(path)):
			if key == "ideologies" and isinstance(value, list):
				for name, _, body, _ in value:
					if name and isinstance(body, list):
						names.add(name)
						for sub_key, _, sub_value, _ in body:
							if sub_key == "types" and isinstance(sub_value, list):
								names.update(t for t, _, _, _ in sub_value if t)
	return names


def own_states(root: Path) -> Set[str]:
	"""State IDs the mod's own `history/states` files define (a new map's states are the mod's own)."""
	found: Set[str] = set()
	for path in files(root, ("history/states",)):
		for key, _, value, _ in clausewitz.parse(read(path)):
			if key == "state" and isinstance(value, list):
				found.update(v for k, _, v, _ in value if k == "id" and isinstance(v, str))
	return found


def quiet_lines(text: str) -> Set[int]:
	return {number for number, line in enumerate(text.splitlines(), start=1) if NEEDED.search(line)}


def walk(nodes: List[Node], parent: Optional[str], visit: Callable[[Node, Optional[str]], None]) -> None:
	for node in nodes:
		visit(node, parent)
		key, _, value, _ = node
		if isinstance(value, list):
			walk(value, key, visit)


def guards(nodes: List[Node], identity: bool = False) -> Set[str]:
	"""Tags a definition checks before use: `country_exists = X`, `X = { exists = yes }`, `tag = X`, `original_tag = X`.

	With `identity`, only the checks of which country runs it (`tag`, `original_tag`)."""
	found: Set[str] = set()
	keys = ("tag", "original_tag") if identity else ("country_exists", "tag", "original_tag")

	def visit(node: Node, parent: Optional[str]) -> None:
		key, _, value, _ = node
		if key in keys and isinstance(value, str):
			found.add(value.strip('"'))
		if not identity and key and TAG_TOKEN.match(key) and isinstance(value, list):
			if any(k == "exists" and v == "yes" for k, _, v, _ in value):
				found.add(key)

	walk(nodes, None, visit)
	return found


MESSAGES = {
	"COMPAT-HARDCODED-TAG": "names {what} with no `country_exists` check for it. In another mod a country can be missing or "
		"elsewhere: pick it by what the mechanic needs, or guard it.",
	"COMPAT-HARDCODED-STATE": "names {what} by ID. On another map a state ID is another place or none: select states by their "
		"role, or mark a geography the design needs.",
	"COMPAT-EXTERNAL-IDEOLOGY": "names {what} outside an adapter file. Total conversions replace the ideologies: test them "
		"through adapter scripted triggers.",
	"COMPAT-FIXED-GRANT": "gives {what}. Scale it from the target with a minimum and a maximum, or name it as a script "
		"constant when the design wants a fixed value.",
}


def sample(details: List[str]) -> str:
	distinct = sorted(set(details), key=details.index)
	shown_part = ", ".join(distinct[:5]) + (f" and {len(distinct) - 5} more" if len(distinct) > 5 else "")
	return f"{len(details)} time(s): {shown_part}" if len(details) > 1 else shown_part


def units(name: str, nodes: List[Node]) -> List[Tuple[Node, Set[str]]]:
	"""The definitions to report on, with the countries their container checks (a decision category's `allowed`).

	Top-level blocks, or their children where the top level is a container."""
	found: List[Tuple[Node, Set[str]]] = []
	for node in nodes:
		key, _, value, _ = node
		if isinstance(value, list) and (name.startswith(CONTAINER_FOLDERS) or key in CONTAINER_KEYS):
			checks = guards([child for child in value if child[0] in ("allowed", "potential", "visible", "available")], identity=True)
			found += [(child, checks) for child in value if isinstance(child[2], list)]
		elif isinstance(value, list):
			found.append((node, set()))
	return found


def scan_definition(name: str, node: Node, known_tags: Set[str], own_tags: Set[str], own_ideologies: Set[str],
		adapter: bool, quiet: Set[int], states: Set[str] = frozenset(), inherited: Set[str] = frozenset(),
		named_after: Set[str] = frozenset()) -> List[Finding]:
	"""One finding per rule per definition, at its first hit, with the count and the names it uses."""
	_, _, body, first_line = node
	if not isinstance(body, list) or first_line in quiet:
		return []
	guarded = guards(body) | set(inherited)
	bound = name.startswith(COUNTRY_BOUND)
	# A definition that checks which country it runs for (`tag = X`, `original_tag = X`) is about that country: its places are design.
	country_specific = bool((guards(body, identity=True) | set(inherited)) & known_tags)
	hits: Dict[str, List[Tuple[int, str]]] = {}

	def add(rule: str, line: int, detail: str) -> None:
		if line not in quiet:
			hits.setdefault(rule, []).append((line, detail))

	def tag_use(tag: str, line: int) -> None:
		if not (adapter or tag in own_tags or tag in guarded or bound or tag in named_after):
			add("COMPAT-HARDCODED-TAG", line, tag)

	def visit(item: Node, parent: Optional[str]) -> None:
		key, operator, value, line = item
		if key is None:
			return
		if TAG_TOKEN.match(key) and key in known_tags and key not in NOT_TAGS and isinstance(value, list):
			tag_use(key, line)
		elif key in TAG_TARGET_KEYS and isinstance(value, str) and value in known_tags:
			tag_use(value, line)
		place_ok = bound or adapter or country_specific or bool(named_after)
		if not place_ok and parent not in NUMBER_KEY_PARENTS and STATE_TOKEN.match(key) and isinstance(value, list) \
				and key not in states:
			add("COMPAT-HARDCODED-STATE", line, key)
		elif not place_ok and key in STATE_KEYS and isinstance(value, str) and STATE_TOKEN.match(value) and value not in states:
			add("COMPAT-HARDCODED-STATE", line, value)
		if not adapter and not bound and key in IDEOLOGY_KEYS and isinstance(value, str) and value in VANILLA_IDEOLOGIES 				and value not in own_ideologies:
			add("COMPAT-EXTERNAL-IDEOLOGY", line, value)
		if not bound and key in GRANTS and operator == "=":
			amount_key = GRANTS[key]
			amount = value if amount_key is None else next((v for k, _, v, _ in value if k == amount_key), None) 				if isinstance(value, list) else None
			if isinstance(amount, str) and re.fullmatch(r"[0-9]+(\.[0-9]+)?", amount) and float(amount) >= GRANT_FLOOR[key]:
				add("COMPAT-FIXED-GRANT", line, f"{key} {amount}")

	walk(body, None, visit)
	labels = {"COMPAT-HARDCODED-TAG": "the tag", "COMPAT-HARDCODED-STATE": "state", "COMPAT-EXTERNAL-IDEOLOGY": "the vanilla ideology",
		"COMPAT-FIXED-GRANT": "a fixed amount"}
	return [Finding(CHECK, rule, LEVELS[rule], name, found[0][0],
		MESSAGES[rule].format(what=f"{labels[rule]} {sample([detail for _, detail in found])}"))
		for rule, found in sorted(hits.items())]


def override_findings(root: Path, game: Path, selector: PathFilter) -> List[Finding]:
	findings: List[Finding] = []
	for folder in OVERRIDE_FOLDERS:
		base = root / folder
		if not base.is_dir():
			continue
		for path in sorted(p for p in base.rglob("*") if p.is_file() and p.suffix.lower() in (".txt", ".gui", ".gfx", ".csv")):
			name = shown(root, path)
			if not selector.matches(name) or path.name.startswith(COMPONENT_PREFIX) or not (game / name).is_file():
				continue
			head = "\n".join(read(path).splitlines()[:5])
			if NEEDED.search(head):
				continue
			if NAMED_FILES.match(name):
				findings.append(Finding(CHECK, "COMPAT-NAMED-FILE-OVERRIDE", "review", name, 1,
					"replaces a file the game reads by name. That cannot be avoided when the design changes it, but any other mod "
					"that changes the same file conflicts with this one: list it in the compatibility report."))
				continue
			findings.append(Finding(CHECK, "COMPAT-WHOLE-FILE-OVERRIDE", "warning", name, 1,
				"replaces the base game's file of the same path, and that file in every mod loaded earlier. Put new "
				"definitions in a new file, or mark a needed override with `# compat: intended override (<reason>)`."))
	return findings


Reading = Tuple[Dict[str, str], Set[str], Set[str]]  # country names, ideologies, state IDs


def definitions_of(root: Path) -> Reading:
	return country_names(root), ideologies(root), own_states(root)


def game_definitions(root: Path, game: Optional[Path]) -> Reading:
	"""The base game's side of the comparison, read once per game version: its state files alone are about a thousand."""
	if not game:
		return {}, set(), set()
	store = Store(root, "compat-rules", [__file__, Path(__file__).resolve().parents[1] / "lib" / "clausewitz.py"], game_version(game))
	found = kept(store, "game", str(game), lambda: definitions_of(game))
	store.save()
	return found


def scan(root: Path, paths: Iterable[str] = (), game: Optional[Path] = None) -> List[Finding]:
	selector = PathFilter(list(paths))
	findings: List[Finding] = []
	game_names, game_ideologies, game_states = game_definitions(root, game)
	names = {**game_names, **country_names(root)}
	own_tags = country_tags(root)
	own_ideologies = ideologies(root) - game_ideologies
	known_tags = own_tags | set(game_names)
	states = own_states(root) - game_states
	if game:
		findings += override_findings(root, game, selector)
	for path in files(root, SCRIPT_FOLDERS):
		name = shown(root, path)
		if not selector.matches(name) or path.name.startswith(COMPONENT_PREFIX):
			continue
		adapter = name.startswith(("common/scripted_triggers/", "common/scripted_effects/", "common/scripted_localisation/")) \
			and ADAPTER_NAME.search(path.name) is not None
		text = read(path)
		quiet = quiet_lines(text)
		for node, inherited in units(name, clausewitz.parse(text)):
			findings += scan_definition(name, node, known_tags, own_tags, own_ideologies, adapter, quiet, states, inherited,
				file_countries(name, names))
	return sorted(findings, key=lambda f: (f.path, f.line, f.rule, f.message))


def main() -> int:
	parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
	parser.add_argument("--json", type=Path, help="also write the findings as JSON")
	parser.add_argument("--root", type=Path, default=REPO_ROOT, help="mod folder to check (default: this repository)")
	parser.add_argument("--game", type=Path, help="base game folder (default: found like the other checks)")
	add_arguments(parser)
	arguments = parser.parse_args()
	findings = scan(arguments.root, requested_paths(arguments) or (), game_root(arguments.game))
	print_findings(CHECK, findings)
	if arguments.json:
		merge_json(arguments.json, findings, LEVELS)
	return exit_code(findings, arguments.fail_on)


if __name__ == "__main__":
	raise SystemExit(main())
