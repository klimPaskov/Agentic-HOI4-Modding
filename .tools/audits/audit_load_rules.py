#!/usr/bin/env python3
"""Static checks for mistakes that make the game reject a mod's script at load, which the other script checks pass.

Found by loading two benchmark mods (built by an agent from one line each) in the game
(1.20.1, Linux): 150 to 500 errors each, all from the two mistakes below. The hoi4-scripted-triggers-effects skill already
said "pass no arguments"; this check makes it a rule an agent cannot skip.

Rules, under the `.tools/lib/report.py` contract:

- `LOAD-SCRIPT-BOM` (error): a `.gfx` or `.gui` file under `interface/`, or a `.txt` file under `common/`, starts with a UTF-8
  byte order mark. In `interface/` a mark made the game log `Unexpected token` at line 2 and drop the whole sprite file (every
  focus icon of a Nordic benchmark mod was then missing). In `common/` it becomes part of the file's first key, so the first
  definition (a country tag, a scripted effect or trigger, an idea) is unusable: a tag file made `Unknown countrytag` for the
  mod's own country, and a scripted trigger was logged as a key with three extended characters. Three `common/` folders are
  exempt because the base game's own files carry a mark there (`characters`, `national_focus`, `units`; 1,267 of its 5,633
  script files start with a mark, mostly in `history/`, `events/` and those folders, and none in any other `common/` folder).
  Write these files as UTF-8 without a mark (Python `encoding="utf-8"`, not `utf-8-sig`; PowerShell 5.1 `Out-File` and
  `Set-Content -Encoding UTF8` add one). Localisation `.yml` files need the mark.
- `LOAD-TIMED-FLAG-VALUE` (error): `set_country_flag = { flag = X days = 30 }` is never set in the game, the same line with
  `value = 1` is. The same for state and global flags. The game logs nothing. `--fix` adds the value.
- `LOAD-TIMED-IDEA-VALUE` (error): `add_timed_idea` takes no `value`. The line is copied from a timed flag, which needs one. The game logs
  `Invalid effect 'value'`. `--fix` removes it.
- `LOAD-SCRIPT-ARGUMENTS` (error): a scripted effect or trigger takes arguments. Either its definition holds a `$NAME$`
  placeholder outside a comment, or a mod-defined effect or trigger is called with a block (`my_effect = { AMOUNT = 5 }`
  instead of `my_effect = yes`). The game logs `Invalid effect 'AMOUNT'`, drops the whole decision, focus, event or effect
  that holds the call, and so every file that uses the effect. Set the input in a variable before the call and read the
  variable in the body (`hoi4-scripted-triggers-effects`, checklist 4 and 5).

- `LOAD-LEADER-ID` (error): a character's `navy_leader`, `field_marshal`, `corps_commander`, `advisor` or `scientist` role
  holds an `id =` line. Only `country_leader` roles may keep the old `id = -1`. In the other roles the game logs
  `Unexpected token: id` and drops the character (found by loading a benchmark proof mod, 5 Dec: an admiral and a field
  marshal copied the `id = -1` of the country leader). Delete the line (`hoi4-characters-leaders`).

- `LOAD-FLEET-PRIDE` (error): a `ship` line in `history/units/` gives `pride_of_the_fleet = yes` to a destroyer, light cruiser or
  submarine. The game logs `Setting a ship that can't become potf as potf` and the fleet has no pride. The base game uses
  battleships, battle cruisers and heavy cruisers. Leave the key out when the navy has only small ships.
- `LOAD-AIR-BASE` (error): an `air_wings` file bases a wing in a state without an `air_base`. The game logs
  `State N has no air base` and the wing is missing. Add `air_base = 1` or more to the state's buildings.
  (Both found by loading an agent-built island country in game 1.20.1.)

- `LOAD-DESCRIPTOR-VERSION`, `LOAD-IDEA-HIDDEN-KEY` and `LOAD-COUNTRY-NAMES`: see `country_rules.py`
  (found by loading a benchmark proof mod in game 1.20.1: `supported_version="1.*"`, `hidden = yes` in an idea, a new
  country without a name list and without a bookmark entry).

- `LOAD-STARTUP-SCOPE`, `LOAD-START-ARMY-MANPOWER`, `LOAD-EQUIPMENT-ORDER` and `LOAD-CONSTANT-FIELD`: see `start_rules.py`.
- `LOAD-NEVER-STARTED` and `LOAD-FLAG-NEVER-SET`: see `wiring_rules.py`.

Files named `hoi4ms_*` are Setup components and are skipped.

Usage:
	python -B .tools/audits/audit_load_rules.py
	python -B .tools/audits/audit_load_rules.py --paths common/scripted_effects/x.txt
	python -B .tools/audits/audit_load_rules.py --json .tmp/load_rules.json

With `--paths`, only those files or folders are scanned for the BOM and the call rule; definitions are always read from
the whole mod so a call is checked against them. Exit status: 0 no errors, 1 errors.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # .tools, for the shared lib package
from lib.modindex import Store, files, reading
from lib.report import Finding, PathFilter, add_arguments, exit_code, merge_json, print_findings, requested_paths
import country_rules  # descriptor, idea and new-country load rules (see its docstring)
import start_rules  # what begins at the start of a game, and the men left for the player
import wiring_rules  # is every effect, event and flag of the mod reached from what the game starts

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK = "load-rules"
LEVELS = {"LOAD-SCRIPT-BOM": "error", "LOAD-SCRIPT-ARGUMENTS": "error", "LOAD-LEADER-ID": "error",
	"LOAD-TIMED-FLAG-VALUE": "error", "LOAD-TIMED-IDEA-VALUE": "error", "LOAD-FLEET-PRIDE": "error", "LOAD-AIR-BASE": "error", **country_rules.LEVELS, **start_rules.LEVELS, **wiring_rules.LEVELS}
BOM = b"\xef\xbb\xbf"
SCRIPT_SUFFIXES = (".txt", ".gui", ".gfx", ".asset", ".mod")
SCRIPT_FOLDERS = ("common", "events", "history", "interface")
BOM_FINE = ("common/characters/", "common/national_focus/", "common/units/")
DEFINITION_FOLDERS = ("common/scripted_effects", "common/scripted_triggers")
PLACEHOLDER = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*\$")
# Files HOI4 Agentic Setup installs as components (for example the super-event helper) are not the agent's to edit.
COMPONENT_PREFIX = "hoi4ms_"
DEFINITION = re.compile(r"^([A-Za-z_][A-Za-z0-9_.]*)\s*=\s*\{")


TIMED_FLAG = re.compile(r"\bset_\w+_flag\s*=\s*\{([^{}]*)\}")
DAYS = re.compile(r"\bdays\s*=\s*[^\s{}]+")
COMMENT = re.compile(r"#[^\n]*")
TIMED_IDEA_VALUE = re.compile(r"(\badd_timed_idea\s*=\s*\{[^{}#]*?)\s\bvalue\s*=\s*[^\s{}]+")


def timed_flags(text: str) -> List[re.Match[str]]:
	"""Every timed flag without a value. Comments are blanked, so that places in the text stay the same."""
	code = COMMENT.sub(lambda m: " " * len(m.group(0)), text)
	return [m for m in TIMED_FLAG.finditer(code) if DAYS.search(m.group(1)) and not re.search(r"\bvalue\s*=", m.group(1))]


def add_flag_values(text: str) -> str:
	"""Add `value = 1` behind the days of every timed flag that has no value."""
	for match in reversed(timed_flags(text)):
		days = DAYS.search(match.group(1))
		if days:
			end = match.start(1) + days.end()
			text = text[:end] + " value = 1" + text[end:]
	return text


def scan_timed_flags(root: Path, path: Path, text: str) -> List[Finding]:
	return [Finding(CHECK, "LOAD-TIMED-FLAG-VALUE", "error", shown(root, path), text.count("\n", 0, m.start()) + 1,
		f"`{' '.join(m.group(0).split())}` is never set in the game without a value; add `value = 1`, or run this check with --fix")
		for m in timed_flags(text)] + [Finding(CHECK, "LOAD-TIMED-IDEA-VALUE", "error", shown(root, path), text.count("\n", 0, m.start()) + 1,
		"`add_timed_idea` takes no `value`, only a timed flag does; remove it, or run this check with --fix")
		for m in TIMED_IDEA_VALUE.finditer(COMMENT.sub(lambda c: " " * len(c.group(0)), text))]


def fix_timed_flags(root: Path, paths: Iterable[str] = ()) -> None:
	selector = PathFilter(list(paths))
	for path in script_files(root, ("common", "events", "history")):
		if path.suffix.lower() != ".txt" or path.name.startswith(COMPONENT_PREFIX) or not selector.matches(shown(root, path)):
			continue
		before = path.read_bytes().decode("latin-1")  # latin-1 keeps every byte as it is, whatever the file's encoding
		after = TIMED_IDEA_VALUE.sub(r"\1", add_flag_values(before))
		if after != before:
			path.write_bytes(after.encode("latin-1"))
			print(f"fixed {shown(root, path)}: {len(timed_flags(before))} timed flag(s), {len(TIMED_IDEA_VALUE.findall(before))} timed spirit(s)")


def strip_comment(line: str) -> str:
	"""The line without its `#` comment (a `#` inside quotes is kept)."""
	quoted = False
	for index, char in enumerate(line):
		if char == '"':
			quoted = not quoted
		elif char == "#" and not quoted:
			return line[:index]
	return line


def shown(root: Path, path: Path) -> str:
	try:
		return path.relative_to(root).as_posix()  # without `resolve()`, which opens every file on Windows
	except ValueError:
		return path.resolve().relative_to(root.resolve()).as_posix()


def script_files(root: Path, folders: Sequence[str], store: Optional[Store] = None) -> List[Path]:
	found: List[Path] = []
	for folder in folders:
		found += [path for path in files(store, root, folder) if path.suffix.lower() in SCRIPT_SUFFIXES and (store or path.is_file())]
	return sorted(found)


def bom_is_an_error(name: str, path: Path) -> bool:
	"""`common/` text files outside the folders where the base game has marks, and interface `.gfx` and `.gui` files."""
	suffix = path.suffix.lower()
	if name.startswith("common/"):
		return suffix == ".txt" and not name.startswith(BOM_FINE)
	return name.startswith("interface/") and suffix in (".gfx", ".gui")


def file_definitions(root: Path, path: Path) -> Tuple[List[str], List[tuple]]:
	names: List[str] = []
	findings: List[Finding] = []
	text = path.read_bytes().decode("utf-8-sig", errors="replace")
	for number, line in enumerate(text.splitlines(), start=1):
		code = strip_comment(line)
		match = DEFINITION.match(code)
		if match:
			names.append(match.group(1))
		for placeholder in PLACEHOLDER.findall(code):
			findings.append(Finding(CHECK, "LOAD-SCRIPT-ARGUMENTS", "error", shown(root, path), number,
				f"`{placeholder}` is an argument placeholder, which the game rejects. Read a variable set before the call instead."))
	return names, [tuple(item) for item in findings]  # a store holds plain values only


def definitions(root: Path, store: Optional[Store] = None) -> Tuple[Dict[str, str], List[Finding]]:
	"""Mod-defined scripted effect and trigger names (top-level keys), and the `$NAME$` placeholders in their files."""
	names: Dict[str, str] = {}
	findings: List[Finding] = []
	for path in script_files(root, DEFINITION_FOLDERS, store):
		if path.name.startswith(COMPONENT_PREFIX):
			continue
		defined, found = reading(store, "definitions", path, lambda p: file_definitions(root, p))
		for name in defined:
			names.setdefault(name, shown(root, path))
		findings += [Finding(*row) for row in found]
	return names, findings


def scan_calls(root: Path, path: Path, text: str, names: Dict[str, str]) -> List[Finding]:
	"""A mod-defined effect or trigger called with a block."""
	if not names:
		return []
	findings: List[Finding] = []
	call = re.compile(r"(?<![A-Za-z0-9_.:@$])(" + "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True)) + r")\s*=\s*\{")
	for number, line in enumerate(text.splitlines(), start=1):
		code = strip_comment(line)
		if DEFINITION.match(code):
			continue
		for match in call.finditer(code):
			findings.append(Finding(CHECK, "LOAD-SCRIPT-ARGUMENTS", "error", shown(root, path), number,
				f"`{match.group(1)}` (defined in {names[match.group(1)]}) is called with a block. Call it as `{match.group(1)} = yes` "
				"and pass inputs in variables set before the call; the game rejects arguments."))
	return findings


ROLE_OPEN = re.compile(r"^\s*(navy_leader|field_marshal|corps_commander|advisor|scientist)\s*=\s*\{")
ID_LINE = re.compile(r"^\s*id\s*=")


def scan_leader_ids(root: Path, path: Path, text: str) -> List[Finding]:
	"""An `id =` line directly inside a role block other than `country_leader` in `common/characters/`."""
	findings: List[Finding] = []
	depth = 0
	role_depth = None
	for number, line in enumerate(text.splitlines(), start=1):
		code = strip_comment(line)
		if role_depth is None and ROLE_OPEN.match(code):
			role_depth = depth
		elif role_depth is not None and depth == role_depth + 1 and ID_LINE.match(code):
			findings.append(Finding(CHECK, "LOAD-LEADER-ID", "error", shown(root, path), number,
				"`id =` inside this role block makes the game log `Unexpected token: id` and drop the character. "
				"Only `country_leader` may carry the old `id = -1`; delete the line."))
		depth += code.count("{") - code.count("}")
		if role_depth is not None and depth <= role_depth:
			role_depth = None
	return findings


SHIP_PRIDE = re.compile(r"\bpride_of_the_fleet\s*=\s*yes\b")
SMALL_SHIP = re.compile(r"\bdefinition\s*=\s*\"?(destroyer|light_cruiser|submarine)\b")
SHIP = re.compile(r"\bship\s*=\s*\{")
WING_STATE = re.compile(r"^\s*(\d+)\s*=\s*\{")
AIR_BASE = re.compile(r"\bair_base\s*=\s*[1-9]")


def without_comments(text: str) -> str:
	return "\n".join(strip_comment(line) for line in text.splitlines())


def scan_fleet_pride(root: Path, path: Path, text: str) -> List[Finding]:
	"""A ship too small to be the pride of the fleet, whether its block is on one line or on several."""
	code = without_comments(text)
	starts = [match.start() for match in SHIP.finditer(code)] + [len(code)]
	return [Finding(CHECK, "LOAD-FLEET-PRIDE", "error", shown(root, path), code.count("\n", 0, begin) + 1,
		"a destroyer, light cruiser or submarine cannot be the pride of the fleet, and the game refuses it at the start. "
		"Remove `pride_of_the_fleet = yes` or give it to a heavy cruiser or larger ship.")
		for begin, end in zip(starts, starts[1:]) if SHIP_PRIDE.search(code[begin:end]) and SMALL_SHIP.search(code[begin:end])]


def state_files(root: Path, game: Optional[Path]) -> Dict[str, Path]:
	"""State number to its file, the mod's own before the base game's."""
	found: Dict[str, Path] = {}
	for base in (root, game):
		folder = base / "history/states" if base else None
		for path in sorted(folder.glob("*.txt")) if folder and folder.is_dir() else ():
			number = re.match(r"\d+", path.name)
			if number:
				found.setdefault(number.group(), path)
	return found


def scan_air_bases(root: Path, path: Path, text: str, states: Dict[str, Path]) -> List[Finding]:
	"""A wing in `air_wings` whose state has no air base. A state whose file is not found is left alone."""
	findings: List[Finding] = []
	depth = 0
	inside = False
	for number, line in enumerate(text.splitlines(), start=1):
		code = strip_comment(line)
		inside = inside if depth else bool(re.match(r"\s*air_wings\s*=", code))
		state = WING_STATE.match(code) if inside and depth == 1 else None
		source = states.get(state.group(1)) if state else None
		if source and not AIR_BASE.search(without_comments(source.read_text(encoding="utf-8-sig", errors="replace"))):
			findings.append(Finding(CHECK, "LOAD-AIR-BASE", "error", shown(root, path), number,
				f"state {state.group(1)} has no `air_base`, so the game drops this wing. Add `air_base = 1` to the buildings in {source.name}."))
		depth += code.count("{") - code.count("}")
	return findings


def scan(root: Path, paths: Iterable[str] = (), game: Optional[Path] = None) -> List[Finding]:
	selector = PathFilter(list(paths))
	states = state_files(root, game)
	store = Store(root, "load-rules", [__file__, Path(__file__).with_name("wiring_rules.py"), Path(__file__).with_name("country_rules.py"),
		Path(__file__).with_name("start_rules.py"), Path(__file__).resolve().parents[1] / "lib" / "clausewitz.py"])
	names, findings = definitions(root, store)
	findings = [item for item in findings if selector.matches(item.path)]
	for path in script_files(root, SCRIPT_FOLDERS, store):
		name = shown(root, path)
		if not selector.matches(name) or path.name.startswith(COMPONENT_PREFIX):
			continue
		raw = path.read_bytes()
		if raw.startswith(BOM) and bom_is_an_error(name, path):
			findings.append(Finding(CHECK, "LOAD-SCRIPT-BOM", "error", name, 1,
				"script file starts with a UTF-8 byte order mark, which the game reads as part of the first key. "
				"Save it as UTF-8 without a mark (only localisation .yml files carry one)."))
		if path.suffix.lower() == ".txt":
			findings += scan_calls(root, path, raw.decode("utf-8-sig", errors="replace"), names)
			findings += scan_timed_flags(root, path, raw.decode("utf-8-sig", errors="replace"))
			if name.startswith("common/characters/"):
				findings += scan_leader_ids(root, path, raw.decode("utf-8-sig", errors="replace"))
			if name.startswith("history/units/"):
				findings += scan_fleet_pride(root, path, raw.decode("utf-8-sig", errors="replace"))
				findings += scan_air_bases(root, path, raw.decode("utf-8-sig", errors="replace"), states)
	findings += country_rules.scan(root, game, selector) + start_rules.scan(root, game, selector) + wiring_rules.scan(root, game, selector, store)
	store.save()
	return sorted(findings, key=lambda f: (f.path, f.line, f.rule, f.message))


def find_game() -> Optional[Path]:
	try:
		from lib import game
		return game.game_dir()
	except Exception:  # noqa: BLE001 - without the game the country rules still run on the mod's own files
		return None


def main() -> int:
	parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
	parser.add_argument("--json", type=Path, help="also write the findings as JSON")
	parser.add_argument("--root", type=Path, default=REPO_ROOT, help=argparse.SUPPRESS)
	parser.add_argument("--game", type=Path, help="base game folder (default: found like the other checks; it only sharpens the country rules)")
	parser.add_argument("--fix", action="store_true", help="add `value = 1` to every timed flag without a value and remove it from timed spirits")
	add_arguments(parser)
	arguments = parser.parse_args()
	if arguments.fix:
		fix_timed_flags(arguments.root, requested_paths(arguments) or ())
	findings = scan(arguments.root, requested_paths(arguments) or (), arguments.game or find_game())
	print_findings(CHECK, findings)
	if arguments.json:
		merge_json(arguments.json, findings, LEVELS)
	return exit_code(findings, arguments.fail_on)


if __name__ == "__main__":
	raise SystemExit(main())
