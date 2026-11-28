#!/usr/bin/env python3
"""Static checks for mistakes that make the game reject a mod's script at load, which the other script checks pass.

Found by loading two benchmark mods (Atlantis and Ottoman Empire, built by an agent from one line each) in the game
(1.20.1, Linux): 150 to 500 errors each, all from the two mistakes below. The hoi4-scripted-triggers-effects skill already
said "pass no arguments"; this check makes it a rule an agent cannot skip.

Rules, under the `.tools/lib/report.py` contract:

- `LOAD-SCRIPT-BOM` (error): a `.txt` file under `common/` starts with a UTF-8 byte order mark, except in the three
  folders where the base game's own files carry one (`characters`, `national_focus`, `units`; 1,267 of the base game's
  5,633 script files start with a mark, mostly in `history/`, `events/` and those folders, and none in any other `common/`
  folder). In the other folders the mark becomes part of the file's first key, so the first definition (a country tag, a
  scripted effect or trigger, an idea) is unusable: a tag file made `Unknown countrytag` for the mod's own country, and a
  scripted trigger was logged as a key with three extended characters. Write these files as UTF-8 without a mark (Python
  `encoding="utf-8"`, not `utf-8-sig`; PowerShell 5.1 `Out-File` and `Set-Content -Encoding UTF8` add one). Localisation
  `.yml` files need the mark.
- `LOAD-SCRIPT-ARGUMENTS` (error): a scripted effect or trigger takes arguments. Either its definition holds a `$NAME$`
  placeholder outside a comment, or a mod-defined effect or trigger is called with a block (`my_effect = { AMOUNT = 5 }`
  instead of `my_effect = yes`). The game logs `Invalid effect 'AMOUNT'`, drops the whole decision, focus, event or effect
  that holds the call, and so every file that uses the effect. Set the input in a variable before the call and read the
  variable in the body (`hoi4-scripted-triggers-effects`, checklist 4 and 5).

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
from typing import Dict, Iterable, List, Sequence, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # .tools, for the shared lib package
from lib.report import Finding, PathFilter, add_arguments, exit_code, merge_json, print_findings, requested_paths

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK = "load-rules"
LEVELS = {"LOAD-SCRIPT-BOM": "error", "LOAD-SCRIPT-ARGUMENTS": "error"}
BOM = b"\xef\xbb\xbf"
SCRIPT_SUFFIXES = (".txt", ".gui", ".gfx", ".asset", ".mod")
SCRIPT_FOLDERS = ("common", "events", "history")
BOM_FINE = ("common/characters/", "common/national_focus/", "common/units/")
DEFINITION_FOLDERS = ("common/scripted_effects", "common/scripted_triggers")
PLACEHOLDER = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*\$")
# Files HOI4 Mod Setup installs as components (for example the super-event helper) are not the agent's to edit.
COMPONENT_PREFIX = "hoi4ms_"
DEFINITION = re.compile(r"^([A-Za-z_][A-Za-z0-9_.]*)\s*=\s*\{")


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
	return path.resolve().relative_to(root.resolve()).as_posix()


def script_files(root: Path, folders: Sequence[str]) -> List[Path]:
	found: List[Path] = []
	for folder in folders:
		base = root / folder
		if base.is_dir():
			found += [path for path in base.rglob("*") if path.is_file() and path.suffix.lower() in SCRIPT_SUFFIXES]
	return sorted(found)


def definitions(root: Path) -> Tuple[Dict[str, str], List[Finding]]:
	"""Mod-defined scripted effect and trigger names (top-level keys), and the `$NAME$` placeholders in their files."""
	names: Dict[str, str] = {}
	findings: List[Finding] = []
	for path in script_files(root, DEFINITION_FOLDERS):
		if path.name.startswith(COMPONENT_PREFIX):
			continue
		text = path.read_bytes().decode("utf-8-sig", errors="replace")
		for number, line in enumerate(text.splitlines(), start=1):
			code = strip_comment(line)
			match = DEFINITION.match(code)
			if match:
				names.setdefault(match.group(1), shown(root, path))
			for placeholder in PLACEHOLDER.findall(code):
				findings.append(Finding(CHECK, "LOAD-SCRIPT-ARGUMENTS", "error", shown(root, path), number,
					f"`{placeholder}` is an argument placeholder, which the game rejects. Read a variable set before the call instead."))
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


def scan(root: Path, paths: Iterable[str] = ()) -> List[Finding]:
	selector = PathFilter(list(paths))
	names, findings = definitions(root)
	findings = [item for item in findings if selector.matches(item.path)]
	for path in script_files(root, SCRIPT_FOLDERS):
		name = shown(root, path)
		if not selector.matches(name) or path.name.startswith(COMPONENT_PREFIX):
			continue
		raw = path.read_bytes()
		if raw.startswith(BOM) and path.suffix.lower() == ".txt" and name.startswith("common/") and not name.startswith(BOM_FINE):
			findings.append(Finding(CHECK, "LOAD-SCRIPT-BOM", "error", name, 1,
				"script file starts with a UTF-8 byte order mark, which the game reads as part of the first key. "
				"Save it as UTF-8 without a mark (only localisation .yml files carry one)."))
		if path.suffix.lower() == ".txt":
			findings += scan_calls(root, path, raw.decode("utf-8-sig", errors="replace"), names)
	return sorted(findings, key=lambda f: (f.path, f.line, f.rule, f.message))


def main() -> int:
	parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
	parser.add_argument("--json", type=Path, help="also write the findings as JSON")
	parser.add_argument("--root", type=Path, default=REPO_ROOT, help=argparse.SUPPRESS)
	add_arguments(parser)
	arguments = parser.parse_args()
	findings = scan(arguments.root, requested_paths(arguments) or ())
	print_findings(CHECK, findings)
	if arguments.json:
		merge_json(arguments.json, findings, LEVELS)
	return exit_code(findings, arguments.fail_on)


if __name__ == "__main__":
	raise SystemExit(main())
