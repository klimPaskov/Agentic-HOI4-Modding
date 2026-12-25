"""Load rules for the first hour of a new game: what starts at all, and whether the country has men left.

All were found by loading an agent-built island country in the game, where every other check passed.

- `LOAD-STARTUP-SCOPE` (error): `on_startup` in `common/on_actions/` uses a country trigger or effect without a country around it.
  `on_startup` runs on no country, so `limit = { tag = KSM }` is never true and everything behind it is skipped: the mechanic of the mod
  never starts. The game logs `tag: Invalid Scope ... provided: None`. Write `KSM = { ... }` around the block instead.
- `LOAD-START-ARMY-MANPOWER` (warning): the divisions of a new country's start order of battle need more men than its conscription law gives.
  The game starts with 0 manpower, so the player cannot train a division for years. It logs nothing.
- `LOAD-EQUIPMENT-ORDER` (error): an equipment file names an `archetype` or `parent` that stands in a file read later. The game reads
  `common/units/equipment/` in ASCII order of the file names, capital letters before small ones, so `KSM_guns.txt` comes before the game's
  `infantry.txt`. It logs `Malformed token: infantry_equipment` and crashes before the main menu. The same file named `zz_KSM_guns.txt` loads.
- `LOAD-CONSTANT-FIELD` (error): a `constant:` value in a field the game reads as a plain number only. It logs `Malformed token: constant:...`
  and drops the effect. `NUMBER_ONLY` lists the fields seen in the game's log.
- `LOAD-CONSTANT-BASE` (error): `base = constant:...` in `ai_will_do` or in `common/mtth/`. The game reads it as a random number and logs nothing:
  in a test all 89 countries took a decision whose constant was 0. `factor` and `add` inside a `modifier` and `ai_chance` read constants correctly.
- `LOAD-CONSTANT-KEY` (error): an `@NAME` on the left of a block, as the weight of a `random_list` row. The game reads it as a second definition of
  the constant, logs `unexpected token` and `Variable name ... is already taken`, and the list never does anything.
- `LOAD-OOB-IN-IF` (error): `oob = "..."` inside an `if` or `else` of a country's history file. It is a line of the file itself, not an
  effect. The game logs `Invalid effect 'oob'` and the country starts without an army. The effect is `set_oob`.
- `LOAD-NAME-LIST` (error): a division name group with an `unordered` list. The base game's file header still describes it, but the game logs
  `unexpected token` at its first name. No file of the base game uses it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Sequence

import country_rules
from lib import clausewitz
from lib.report import Finding, PathFilter

CHECK = "load-rules"
LEVELS = {"LOAD-STARTUP-SCOPE": "error", "LOAD-START-ARMY-MANPOWER": "warning", "LOAD-EQUIPMENT-ORDER": "error", "LOAD-CONSTANT-FIELD": "error",
	"LOAD-OOB-IN-IF": "error", "LOAD-NAME-LIST": "error", "LOAD-CONSTANT-KEY": "error", "LOAD-CONSTANT-BASE": "error"}
NUMBER_ONLY = {"damage_building": "damage", "add_doctrine_cost_reduction": "cost_reduction"}
# Blocks that keep the scope of the block around them.
SAME_SCOPE = {"if", "else_if", "else", "limit", "and", "or", "not", "hidden_effect", "effect", "hidden_trigger", "trigger", "count_triggers"}
COUNTRY_ONLY = {"tag", "original_tag", "is_ai", "has_government", "has_country_flag", "set_country_flag", "clr_country_flag", "has_idea",
	"has_completed_focus", "add_ideas", "remove_ideas", "swap_ideas", "add_timed_idea", "country_event", "news_event", "add_political_power",
	"add_stability", "add_war_support", "add_manpower", "set_politics", "set_popularities", "add_popularity", "add_state_core", "set_capital",
	"load_focus_tree", "complete_national_focus", "activate_decision", "activate_mission", "load_oob", "set_technology", "create_faction"}
LAWS = {"disarmed_nation": 0.01, "volunteer_only": 0.015, "limited_conscription": 0.025, "extensive_conscription": 0.05,
	"service_by_requirement": 0.1, "all_adults_serve": 0.2, "scraping_the_barrel": 0.25}
REGIMENT, SUPPORT = 1000, 300  # men in a battalion and in a support company of the base game, rounded


def outside_a_country(nodes: Sequence[clausewitz.Node]) -> List[clausewitz.Node]:
	found: List[clausewitz.Node] = []
	for node in nodes:
		key, _op, value, _line = node
		if key.lower() in COUNTRY_ONLY:
			found.append(node)
		elif isinstance(value, list) and key.lower() in SAME_SCOPE:
			found += outside_a_country(value)
	return found


def scan_startup(root: Path, selector: PathFilter) -> List[Finding]:
	findings: List[Finding] = []
	for path in country_rules.folder_files(root, "common/on_actions"):
		where = country_rules.shown(root, path)
		if not selector.matches(where):
			continue
		for key, _op, hooks, _line in clausewitz.parse(country_rules.read(path)):
			for name, _o, body, _l in hooks if key == "on_actions" and isinstance(hooks, list) else []:
				for wrong, _o2, value, line in outside_a_country(body) if name == "on_startup" and isinstance(body, list) else []:
					tag = clausewitz.unquote(str(value)) if wrong in ("tag", "original_tag") else "TAG"
					findings.append(Finding(CHECK, "LOAD-STARTUP-SCOPE", "error", where, line,
						f"`{wrong}` stands in `on_startup` without a country. `on_startup` runs on no country, so the game skips this block and "
						f"what it starts never begins. Put `{tag} = {{ ... }}` around the effects instead of a `limit` with `tag`."))
	return findings


def values(nodes: Sequence[clausewitz.Node], wanted: str) -> List[object]:
	return [value for key, _op, value, _line in nodes if key == wanted]


def start_army(root: Path, history: Sequence[clausewitz.Node]) -> int:
	"""The men in the divisions of every `oob` or `set_oob` line that names a file of this mod."""
	total = 0.0
	for name in {clausewitz.unquote(str(v)) for key in ("oob", "set_oob") for v in values(history, key) if not isinstance(v, list)}:
		path = root / "history/units" / f"{name}.txt"
		if not path.is_file():
			continue
		nodes = clausewitz.parse(country_rules.read(path))
		men: Dict[str, int] = {}
		for template in values(nodes, "division_template"):
			if isinstance(template, list):
				title = next((clausewitz.unquote(str(v)) for v in values(template, "name")), "")
				men[title] = sum(len(part) * each for word, each in (("regiments", REGIMENT), ("support", SUPPORT)) for part in values(template, word) if isinstance(part, list))
		for units in values(nodes, "units"):
			for division in values(units, "division") if isinstance(units, list) else []:
				if isinstance(division, list):
					title = next((clausewitz.unquote(str(v)) for v in values(division, "division_template")), "")
					share = next((float(str(v)) for v in values(division, "start_manpower_factor") if str(v).replace(".", "", 1).isdigit()), 1.0)
					total += men.get(title, 0) * share
	return round(total)


def more_men(root: Path, history: Sequence[clausewitz.Node], ideas: Sequence[str]) -> float:
	"""Men the history file adds, or infinity when a start spirit of the mod changes how many people can be recruited."""
	for path in country_rules.folder_files(root, "common/ideas"):
		text = country_rules.read(path)
		if "recruitable_population" in text or "conscription" in text:
			for _kind, _op, groups, _line in clausewitz.parse(text):
				for _group, _o, spirits, _l in groups if isinstance(groups, list) else []:
					for name, _o2, body, _l2 in spirits if isinstance(spirits, list) else []:
						words = {key for part in values(body, "modifier") if isinstance(part, list) for key, _o3, _v, _l3 in part} if isinstance(body, list) else set()
						if name in ideas and any("recruitable_population" in word or "conscription" in word for word in words):
							return float("inf")
	numbers = [str(v) for v in values(history, "add_manpower") if not isinstance(v, list)]
	return sum(float(v) for v in numbers if v.lstrip("-").replace(".", "", 1).isdigit())


def scan_start_army(root: Path, selector: PathFilter, game: object) -> List[Finding]:
	findings: List[Finding] = []
	states = country_rules.start_states(root)
	tags = country_rules.own_tags(root, game)
	for path in country_rules.folder_files(root, "history/countries"):
		tag, where = path.name[:3], country_rules.shown(root, path)
		people = [item["people"] for item in states.get(tag, [])]
		if tag not in tags or not people or None in people or not (selector.matches(where) or any(p.startswith("history/") for p in selector.paths)):
			continue
		history = clausewitz.parse(country_rules.read(path))
		ideas = [str(v) for v in values(history, "add_ideas") if not isinstance(v, list)] + [key for v in values(history, "add_ideas") if isinstance(v, list) for key, _op, word, _line in v for key in (key, str(word))]
		law = next((idea for idea in ideas if idea in LAWS), "volunteer_only")
		army, free = start_army(root, history), round(sum(people) * LAWS[law])
		if army > free + more_men(root, history, ideas):
			findings.append(Finding(CHECK, "LOAD-START-ARMY-MANPOWER", "warning", where, 1,
				f"the start divisions of {tag} need about {army:,} men, but {sum(people):,} people give about {free:,} with `{law}`. The country "
				"starts with 0 manpower and cannot train a division. Use fewer or smaller start divisions, more people in the states, or a higher "
				"law (`add_ideas = limited_conscription`), and leave at least a third free."))
	return findings


def scan_constants(root: Path, selector: PathFilter) -> List[Finding]:
	findings: List[Finding] = []

	def walk(nodes: Sequence[clausewitz.Node], where: str) -> None:
		for key, _op, body, _line in nodes:
			if not isinstance(body, list):
				continue
			for field, _o, value, line in body:
				if field == NUMBER_ONLY.get(key) and str(value).startswith("constant:"):
					findings.append(Finding(CHECK, "LOAD-CONSTANT-FIELD", "error", where, line,
						f"`{field}` of `{key}` takes a plain number only. The game cannot read `{value}` and drops the effect. Write the number."))
				if field == "base" and str(value).startswith("constant:") and (key == "ai_will_do" or where.startswith("common/mtth/")):
					findings.append(Finding(CHECK, "LOAD-CONSTANT-BASE", "error", where, line,
						f"the game reads `base = {value}` here as a random number and logs nothing. Write the number, or an `@NAME` constant of this file."))
				if str(field).startswith("@") and isinstance(value, list):
					findings.append(Finding(CHECK, "LOAD-CONSTANT-KEY", "error", where, line,
						f"`{field}` cannot stand on the left of a block, so the game drops this row of `{key}`. Write the number, or set the chance with "
						"`modifier = { factor = ... }` in the row."))
			walk(body, where)

	for folder in ("common", "events", "history"):
		for path in country_rules.folder_files(root, folder):
			where = country_rules.shown(root, path)
			text = country_rules.read(path) if selector.matches(where) else ""
			if "@" in text or ("constant:" in text and any(key in text for key in (*NUMBER_ONLY, "base"))):
				walk(clausewitz.parse(text), where)
	return findings


def equipment_in(path: Path) -> List[clausewitz.Node]:
	return [node for key, _op, body, _line in clausewitz.parse(country_rules.read(path)) if key == "equipments" and isinstance(body, list) for node in body]


def scan_equipment_order(root: Path, selector: PathFilter, game: object) -> List[Finding]:
	folder = "common/units/equipment"
	own = {path.name: path for path in country_rules.folder_files(root, folder) if path.parent == root / folder}
	base = Path(str(game)) / folder if game else None
	if not own or base is None or not base.is_dir():
		return []
	files = {**{path.name: path for path in base.glob("*.txt")}, **own}  # a mod file of the same name replaces the game's
	home: Dict[str, str] = {}
	for name in sorted(files):
		for key, _op, _body, _line in equipment_in(files[name]):
			home.setdefault(key, name)
	findings: List[Finding] = []
	for name, path in own.items():
		if (base / name).is_file() or not selector.matches(country_rules.shown(root, path)):
			continue
		for key, _op, body, line in equipment_in(path):
			for word in ("archetype", "parent") if isinstance(body, list) else ():
				later = [home[str(v)] for v in values(body, word) if home.get(str(v), "") > name]
				if later:
					findings.append(Finding(CHECK, "LOAD-EQUIPMENT-ORDER", "error", country_rules.shown(root, path), line,
						f"`{key}` builds on a {word} of `{later[0]}`, which the game reads after `{name}`. The game reads these files in ASCII order, "
						f"capital letters first, and crashes before the main menu. Rename the file to `zz_{name}`."))
	return findings


def scan_history_and_names(root: Path, selector: PathFilter) -> List[Finding]:
	findings: List[Finding] = []

	def inside(nodes: Sequence[clausewitz.Node], where: str, conditional: bool) -> None:
		for key, _op, value, line in nodes:
			if isinstance(value, list):
				inside(value, where, str(key).lower() in ("if", "else_if", "else"))
			elif key == "oob" and conditional:
				findings.append(Finding(CHECK, "LOAD-OOB-IN-IF", "error", where, line,
					f"`oob` is no effect, so the country starts without an army. Inside an `if` write `set_oob = {value}`."))

	for path in country_rules.folder_files(root, "history/countries"):
		where = country_rules.shown(root, path)
		if selector.matches(where):
			inside(clausewitz.parse(country_rules.read(path)), where, False)
	for path in country_rules.folder_files(root, "common/units/names_divisions"):
		where = country_rules.shown(root, path)
		for _key, _op, group, _line in clausewitz.parse(country_rules.read(path)) if selector.matches(where) else []:
			findings += [Finding(CHECK, "LOAD-NAME-LIST", "error", where, line,
				"the game cannot read an `unordered` list and stops at its first name. Give these names numbers in `ordered`.")
				for key, _o, _names, line in (group if isinstance(group, list) else []) if key == "unordered"]
	return findings


def scan(root: Path, game: object, selector: PathFilter) -> List[Finding]:
	return scan_startup(root, selector) + scan_start_army(root, selector, game) + scan_equipment_order(root, selector, game) + scan_constants(root, selector) \
		+ scan_history_and_names(root, selector)
