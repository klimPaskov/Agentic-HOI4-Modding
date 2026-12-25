"""Is everything the mod built switched on? A search from what the game starts by itself to every effect, event and flag of the mod.

An agent-built country loaded without a crash, its window opened, every other check passed, and its main mechanic never moved: the one effect
that starts it stood in a block the game skips. A mechanic that looks finished and does nothing is worse than a missing one, and the game
logs nothing for most of these.

The game starts by itself: hooks in `common/on_actions/`, history files, focuses, decisions, ideas, scripted GUI clicks and every other
script file, and events without `is_triggered_only`. From there the search follows each named effect and event.

- `LOAD-NEVER-STARTED` (warning): nothing that runs calls a scripted effect, or fires a triggered event, of the mod.
- `LOAD-FLAG-NEVER-SET` (warning): the mod asks for one of its own flags, and nothing that runs sets it. A window or a button behind it stays closed.

For a whole new mod, `check.py plan` refuses the `playable` stop while the first is open and the `release` stop while either is. Everywhere
else they are only warnings.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, FrozenSet, List, Optional, Sequence, Set, Tuple

import country_rules
import start_rules
from lib import clausewitz
from lib.modindex import Store, files, reading
from lib.report import Finding, PathFilter

CHECK = "load-rules"
LEVELS = {"LOAD-NEVER-STARTED": "warning", "LOAD-FLAG-NEVER-SET": "warning"}
WORD = re.compile(r"[A-Za-z_][\w.]*")
BUILT = re.compile(r"[\w.]*(?:\[[^\]\s]*\][\w.]*)+")  # `meta_effect` puts names together: `ksm_reward_[LEVEL]` starts every `ksm_reward_...`
FLAG = re.compile(r"\b(has|set|modify)_(?:country|state|global|character|unit_leader)_flag\s*=\s*(?:\{[^{}]*?\bflag\s*=\s*)?\"?([\w.@\[\]$?^:]+)")
Said = Tuple[FrozenSet[str], FrozenSet[str], FrozenSet[str]]  # its words, its built names, the flags it sets
Piece = Tuple[Said, str, int]  # what it says, its file, its line


def built_names(tokens: Set[str]) -> "re.Pattern[str]":
	"""One pattern for every name these tokens can become in the game. A token with fewer than two fixed letters says nothing."""
	parts = [[re.escape(part) for part in re.split(r"\[[^\]]*\]", token)] for token in tokens if len(re.sub(r"\[[^\]]*\]", "", token)) > 1]
	return re.compile("|".join(r"[\w.]*".join(part) for part in parts) or r"(?!)")


def written(nodes: Sequence[clausewitz.Node]) -> str:
	"""Script text of parsed nodes, without the blocks that the game skips because they ask for a country where none is."""
	return " ".join(f"{key} = {{ {written(value)} }}" if isinstance(value, list) else f"{key} = {value}" for key, _op, value, _line in nodes)


def without_skipped(nodes: Sequence[clausewitz.Node]) -> List[clausewitz.Node]:
	kept: List[clausewitz.Node] = []
	for key, op, value, line in nodes:
		if isinstance(value, list) and key.lower() in start_rules.SAME_SCOPE:
			if any(k.lower() == "limit" and isinstance(v, list) and start_rules.outside_a_country(v) for k, _o, v, _l in value):
				continue
			value = without_skipped(value)
		kept.append((key, op, value, line))
	return kept


def said(texts: Sequence[str]) -> Said:
	"""What script text says that the search needs: the words, the names `meta_effect` puts together and the flags it sets."""
	text = " ".join(texts)
	return (frozenset(WORD.findall(text)), frozenset(BUILT.findall(text)),
		frozenset(name for word, name in FLAG.findall(text) if word != "has"))


def file_pieces(root: Path, folder: str, path: Path) -> Tuple[Said, Dict[str, Piece]]:
	"""What one file adds: script that runs by itself, and effects and triggered events that wait for a caller."""
	roots: List[str] = []
	named: Dict[str, Piece] = {}
	where = country_rules.shown(root, path)
	nodes = clausewitz.parse(country_rules.read(path))
	for key, op, value, line in nodes:
		if where.startswith("common/scripted_effects/") and isinstance(value, list):
			named[key] = (said([written(value)]), where, line)
		elif folder == "events" and isinstance(value, list) and key.endswith("_event"):
			name = next((clausewitz.unquote(str(v)) for v in start_rules.values(value, "id")), "")
			triggered = "yes" in [str(v) for v in start_rules.values(value, "is_triggered_only")]
			if triggered and name:
				named[name] = (said([written([node for node in value if node[0] != "id"])]), where, line)
			else:
				roots.append(written(value))
		elif where.startswith("common/on_actions/") and isinstance(value, list):
			roots.append(written([(k, o, without_skipped(v) if k == "on_startup" and isinstance(v, list) else v, n) for k, o, v, n in value]))
		else:
			roots.append(written([(key, op, value, line)]))
	return said(roots), named


def pieces(root: Path, store: Optional[Store] = None) -> Tuple[List[Said], Dict[str, Piece]]:
	"""What runs by itself, and every effect and triggered event that something else has to start."""
	roots: List[Said] = []
	named: Dict[str, Piece] = {}
	for folder in ("common", "events", "history"):
		for path in files(store, root, folder, "*.txt"):
			where = country_rules.shown(root, path)
			if path.name.startswith("hoi4ms_") or where.startswith(("common/scripted_triggers/", "common/script_constants/")):
				continue
			found_roots, found_named = reading(store, "pieces", path, lambda p, folder=folder: file_pieces(root, folder, p))
			roots.append(found_roots)
			named.update(found_named)
	return roots, named


def file_flags(path: Path) -> List[Tuple[str, str, int]]:
	"""(has, set or modify; flag name; line) for every flag one file names outside comments."""
	text = clausewitz.strip_comments(country_rules.read(path))
	return [(match.group(1), match.group(2), text.count("\n", 0, match.start()) + 1) for match in FLAG.finditer(text)]


def scan(root: Path, game: object, selector: PathFilter, store: Optional[Store] = None) -> List[Finding]:
	roots, named = pieces(root, store)
	running, waiting = set(), list(roots)
	known: Set[str] = set()
	is_set: Set[str] = set()
	while waiting:
		words, built, flags = waiting.pop()
		is_set |= flags
		fresh = built - known
		known |= fresh
		if fresh:
			pattern = built_names(fresh)
			words = words | {name for name in named if pattern.fullmatch(name)}
		for word in (words & named.keys()) - running:
			running.add(word)
			waiting.append(named[word][0])
	findings: List[Finding] = []
	asleep = named.keys() - running
	dead = {name: set(named[name][0][0]) & asleep - {name} for name in asleep}
	called_by_dead = set().union(*dead.values())
	explained: Set[str] = set()
	for name in sorted(dead, key=lambda name: (name in called_by_dead, name)):
		if name in explained:
			continue  # its caller is named instead, one line for one broken chain
		chain = [name]
		while chain:
			for called in dead[chain.pop()] - explained:
				explained.add(called)
				chain.append(called)
		_said, where, line = named[name]
		findings.append(Finding(CHECK, "LOAD-NEVER-STARTED", "warning", where, line,
			f"nothing that runs in the game starts `{name}`. Call it from a hook in common/on_actions (`KSM = {{ {name} = yes }}` inside "
			"`on_startup`, or `on_monthly_KSM`), a focus, a decision, an event or a button, or delete it."))
	set_later = built_names({name for name in is_set if "[" in name})
	own = tuple(f"{tag}_" for tag in country_rules.own_tags(root, game))
	triggers = [(country_rules.shown(root, p), p) for folder in ("common", "events") for p in files(store, root, folder, "*.txt")]
	told: Set[str] = set()
	for where, path in triggers if own else []:
		for word, name, line in reading(store, "flags", path, file_flags):
			if word != "has" or name in is_set or name in told or not name.upper().startswith(own) or set_later.fullmatch(name) or re.search(r"[@\[\]$]", name):
				continue
			told.add(name)
			findings.append(Finding(CHECK, "LOAD-FLAG-NEVER-SET", "warning", where, line,
				f"the mod asks for the flag `{name}`, but nothing that runs sets it, so what waits for it never happens. Set it where it begins, or delete the question."))
	return [item for item in findings if selector.matches(item.path)]
