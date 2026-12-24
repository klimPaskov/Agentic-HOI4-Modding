#!/usr/bin/env python3
"""Mod ledger and completion gate: decide from files, not from the agent's word, whether a mod build may stop.

	python -B .tools/check.py gate                    # report; exit 0 may stop, 1 work is open, 2 the ledger is unreadable
	python -B .tools/check.py gate --next             # the session-start routine: progress, the next feature, the baseline check
	python -B .tools/check.py gate --wait "question"  # the agent asked the user something; the next stop is allowed
	python -B .tools/check.py gate --pause "reason"   # the user said stop; the gate stays open until --resume
	python -B .tools/check.py gate --resume
	python -B .tools/check.py gate --amend <feature|scope> --reason "why"   # ask the user to change what they agreed; then --approve --user-said "their words"
	python -B .tools/check.py gate --archive          # a finished ledger and its progress log move to docs/mod/history/ before the next big request
	python -B .tools/check.py gate --hook stop|session-start|prompt   # Claude Code hook adapters (stdin: the hook's JSON)

The ledger is `docs/mod/ledger.json` (schema `hoi4-mod-ledger/1`, documented in the `hoi4-new-mod` skill). It covers a
whole mod (`scope.kind` `mod`, the default) or one big request on an existing mod (`scope.kind` `addition`, with a
`scope.request` slug), the same gate scaled to the request (D-171). Without a ledger every command exits 0 and the hooks
print nothing but one routing line per message (the prompt hook, below), so a small edit stays light.
While the ledger's `state` is `building`, the gate fails when:

- the ledger breaks its schema: a bad or duplicate id, a dependency that does not exist or forms a cycle;
- a surface the build plan names (`scope.surfaces`) has no feature whose `surfaces` include it;
- a feature names no phase of `scope.phases`, or passes while a feature of an earlier phase is still open;
- the plan the user agreed was weakened: the first evaluation while `building` records every feature's acceptance lines
  and machine checks, the surfaces and the phases in `docs/mod/ledger.lock.json`, and after that a removed feature, an
  acceptance line or check that is no longer there word for word, or a removed surface or phase fails until the agreed
  text is restored or the user agrees (`--amend`). Adding features, lines and checks is always allowed;
- a feature is open: `passes` is false and it has no recorded `blocker`;
- a feature passes without evidence: no `evidence` path, a path that does not exist, a dependency that has not passed,
  or one of its machine `checks` (`exists`, `contains`, `count`) failing;
- a feature passes on a plan alone: every `evidence` path is a spec, pilot, plan or request brief and none is a file of the
  built mod, a render, a capture or saved check output (a game-content row passes only on what landed in the mod);
- the user's feedback is not mapped: every `feedback` entry names a feature row, or a recorded `reason` why it is not built;
- no readiness stamp: when nothing else fails, the gate still requires `gate --ready` to have exited 0 on the current ledger
  and mod files (the stamp is kept in `.tmp/mod-gate/state.json` and goes stale on any change to either). The Stop hook also
  blocks once an answer that calls the build ready (play, test, review) while the stamp is missing or stale;
- a known fault is open: a `faults` entry (found by an audit, a review or a check) is not `fixed`. `gate --ready` prints
  the same list and is the check to run before telling the user a build is ready to play or review;
- a mod text file still carries a placeholder marker (TODO, FIXME, TBD or PLACEHOLDER in a script comment or a
  localisation value, lorem ipsum, or a localisation value that only repeats its key), outside the paths the ledger
  lists under `placeholders_allowed` with a reason;
- `check.py quick` finds an error in the changed files;
- every feature has passed but `check.py full --only localisation asset-wiring script-rules load-rules gui-rules` finds an error,
  or the offline load check (HOI4 Agent Tools script validation of every file under `common/`, `events/` and `history/`,
  `audits/validate_scripts_mcp.py`) finds one; when that check cannot run, the gate says the mod is not load-checked;
- the in-game testing answer is not recorded in `live_testing` (`run`: `yes`, `manual` or `no`), or it is not `no` and
  `live_testing.smoke` has not passed with existing evidence covering every passed feature once all have passed, or,
  with `when: phases`, every feature of the earlier phases once a later phase has a passed feature
  (`hoi4-live-playtest`, Smoke test), unless `live_testing.blocker` records a true blocker. A mod that defines country tags
  also needs `smoke.played` to name one of them, the country the run started as. When HOI4 Live Tools is installed
  for the mod, the smoke evidence must also list the game-load record (`check.py game-load record`, `audits/game_load.py`),
  whose file hash matches the current mod files and whose mod line count is zero, and `run: no` needs the user's words in
  `live_testing.said`. Without Live Tools the gate does not block on the load but prints that the mod was not loaded in the
  game, and the completion report says so and gives the manual check (a record with mod lines still fails it).

A check that cannot run on this machine (exit 2, for example no game folder) limits what was verified and is reported,
but never fails the gate by itself. The Stop hook is capped: after `gate.max_idle_blocks` blocks in a row with no change
to the ledger or the working tree (default 3), or `gate.max_blocks` blocks in one session (default 30), it lets the stop
through and says why. `HOI4_MOD_GATE=off` in the environment turns the hooks off.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
LEDGER = Path("docs/mod/ledger.json")
PROGRESS = Path("docs/mod/progress.md")
LOCK = Path("docs/mod/ledger.lock.json")
LOCK_SCHEMA = "hoi4-mod-lock/1"
# Evidence that only plans: a spec, a pilot copy, a plan or a request brief proves a design, never the built feature.
PLAN_EVIDENCE = re.compile(r"^docs/(specs|mod/requests)/|^docs/mod/(brief|canon|decisions|progress|vision|plan)[^/]*$|(^|[/_.\-])(pilot|plan|spec)s?([/_.\-]|$)", re.IGNORECASE)
NON_GAME_SURFACES = {"docs", "research", "planning"}
STATE = Path(".tmp/mod-gate/state.json")
SCHEMA = "hoi4-mod-ledger/1"
STATES = ("planning", "building", "paused", "complete")
SCOPE_KINDS = ("mod", "addition")
HISTORY = Path("docs/mod/history")
# One line, once per message while no build is active: the size rule that decides whether the new-mod flow applies.
ROUTING_HINT = ("Kit routing: a request that adds something new across two or more surfaces (a nation, a focus tree, an event chain, "
	"a mechanic with its decisions and screens, a map region) or that needs more than about five features is big: follow the "
	"hoi4-new-mod skill (brief, feature list, completion gate), scaled to the request, and start it with "
	"`python -B .tools/check.py plan --start mod|addition --name \"<name>\"` (research, creative directions, the user's choice, "
	"the vision). A fix, a tweak or one self-contained edit is small: do it directly.")
BLOCKER_NEEDS = ("user", "credential", "money", "access", "in_game", "tool")
CHECK_KINDS = ("exists", "contains", "count")
LIVE_RUNS = ("yes", "manual", "no")
DEFAULT_MAX_BLOCKS = 30
DEFAULT_MAX_IDLE = 3
QUICK_TIMEOUT = 900
LEARN_TIMEOUT = 30
LEARN_SCRIPT = Path(".tools") / "learn" / "learn.py"
# A user message that corrects the agent or states a standing rule. The benchmark showed a model answer "I'll remember"
# without running `learn.py note`, so the hook says so the moment such a message arrives.
CORRECTION = re.compile(r"(?i)\b(always|never|from now on|do not|don't|stop doing|i said|i told you|correction|corrections|"
	r"in (?:any|every) (?:project|mod)|must have|that'?s wrong|you forgot)\b")
FEEDBACK_HINT = ("If this message is feedback on the mod or asks for a change, however small, write one `feedback` entry per point in "
	"docs/mod/ledger.json (`{\"id\": ..., \"said\": <their words>, \"feature\": <row id>}` or `{..., \"reason\": <why it is not built>}`), add a "
	"feature row for each point you will build, and show the user the mapping (point, row or reason) in your reply. "
	"A small request needs a row too. Do not tell them a build is ready until `python -B .tools/check.py gate --ready` exits 0.")
CORRECTION_HINT = ("If this message corrects you or states a standing rule or preference, run `python -B .tools/learn/learn.py "
	"note` for it now (`--scope user --origin user` for the person's own preference, `--scope project` for this mod) and say "
	"so in one line. Saying you will remember is not enough: only a note reaches the next session.")
FULL_TIMEOUT = 1800
# The offline load check over the whole mod: HOI4 Agent Tools script validation of every script file.
LOAD_CHECK = "audits/validate_scripts_mcp.py"
SCRIPT_FOLDERS = ("common", "events", "history")
FINAL_CHECKS = ("localisation", "asset-wiring", "script-rules", "load-rules", "gui-rules")
SCRIPT_MARKER = re.compile(r"#.*\b(TODO|FIXME|TBD|PLACEHOLDER)\b")
LOC_LINE = re.compile(r'^\s*([A-Za-z0-9_.\-]+):\d*\s*"(.*)"\s*(#.*)?$')
LOC_MARKER = re.compile(r"\b(TODO|FIXME|TBD|PLACEHOLDER)\b|lorem ipsum", re.IGNORECASE)
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
GLOB_CHARS = "*?["

Ledger = Dict[str, Any]

try:  # the planning round and the autonomy level (D-201); a sibling module, imported both as a package and from the folder
	from audits import game_load, mod_plan
except ImportError:  # pragma: no cover - the tests put this folder on sys.path
	import game_load  # type: ignore[no-redef]
	import mod_plan  # type: ignore[no-redef]

MOD_TEXT_DIRS = game_load.MOD_TEXT_DIRS
MOD_TEXT_SUFFIXES = game_load.MOD_TEXT_SUFFIXES


class Gate(NamedTuple):
	"""One evaluation: `problems` fail the gate, `notes` limit or explain it."""

	active: bool
	problems: List[str]
	notes: List[str]
	ledger: Optional[Ledger]


def now() -> str:
	return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def load_ledger(root: Path) -> Tuple[Optional[Ledger], Optional[str]]:
	"""Return the ledger, or None when there is none; the second value is a read or parse error."""
	path = root / LEDGER
	if not path.is_file():
		return None, None
	try:
		data = json.loads(path.read_text(encoding="utf-8-sig"))
	except (OSError, ValueError) as error:
		return None, f"{LEDGER.as_posix()} cannot be read: {error}"
	if not isinstance(data, dict):
		return None, f"{LEDGER.as_posix()} must hold one JSON object"
	return data, None


def save_ledger(root: Path, ledger: Ledger) -> None:
	mod_plan.save_json(root / LEDGER, ledger)


def features_of(ledger: Ledger) -> List[Dict[str, Any]]:
	rows = ledger.get("features")
	return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def dependencies(row: Dict[str, Any]) -> List[str]:
	value = row.get("depends_on", [])
	return [str(item) for item in value] if isinstance(value, list) else []


def inside(root: Path, value: Any) -> Optional[Path]:
	"""A repository-relative path inside the mod, or None for an absolute or escaping one."""
	if not isinstance(value, str) or not value.strip() or value.startswith(("/", "\\")) or Path(value).is_absolute():
		return None
	resolved = (root / value).resolve()
	try:
		resolved.relative_to(root.resolve())
	except ValueError:
		return None
	return resolved


def schema_problems(ledger: Ledger) -> List[str]:
	"""Structural rules: schema id, state, unique ids, known dependencies and no dependency cycle."""
	problems: List[str] = []
	if ledger.get("schema") != SCHEMA:
		problems.append(f"ledger: `schema` must be \"{SCHEMA}\"")
	if ledger.get("state") not in STATES:
		problems.append(f"ledger: `state` must be one of {', '.join(STATES)}")
	problems += kind_problems(ledger)
	rows = ledger.get("features")
	if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
		return problems + ["ledger: `features` must be a list of objects"]
	ids = [str(row.get("id", "")) for row in rows]
	problems += [f"ledger: feature id `{i}` must be lower-case letters, digits, `-` or `_`" for i in ids if not ID_PATTERN.match(i)]
	problems += [f"ledger: feature id `{i}` is used more than once" for i in sorted({i for i in ids if ids.count(i) > 1})]
	for row in rows:
		if not isinstance(row.get("depends_on", []), list):
			problems.append(f"{row.get('id')}: `depends_on` must be a list of feature ids")
		problems += [f"{row.get('id')}: depends on `{d}`, which is not a feature" for d in dependencies(row) if d not in ids]
	return problems + cycle_problems(rows) + coverage_problems(ledger, rows) + phase_problems(ledger, rows)


def kind_problems(ledger: Ledger) -> List[str]:
	"""`scope.kind` is `mod` (default) or `addition`; an addition names its request with a slug."""
	scope = ledger.get("scope")
	if not isinstance(scope, dict) or "kind" not in scope:
		return []
	if scope["kind"] not in SCOPE_KINDS:
		return [f"ledger: `scope.kind` must be one of {', '.join(SCOPE_KINDS)}"]
	if scope["kind"] == "addition" and not ID_PATTERN.match(str(scope.get("request", ""))):
		return ["ledger: an addition needs `scope.request`, a short slug of lower-case letters, digits, `-` or `_`"]
	return []


def phase_ids(ledger: Ledger) -> List[str]:
	scope = ledger.get("scope")
	phases = scope.get("phases") if isinstance(scope, dict) else None
	return [str(row.get("id")) for row in phases if isinstance(row, dict)] if isinstance(phases, list) else []


def phase_problems(ledger: Ledger, rows: Sequence[Dict[str, Any]]) -> List[str]:
	"""Every feature names a declared phase; the core phase comes first, as the build plan's order."""
	phases = phase_ids(ledger)
	if not phases:
		return ["ledger: `scope.phases` must list the build plan's phases in order, the playable core first"]
	return [f"{row.get('id')}: `phase` must be one of {', '.join(phases)}" for row in rows if row.get("phase") not in phases]


def phase_order_problems(ledger: Ledger) -> List[str]:
	"""A later phase's feature may not pass while an earlier phase still has open, unblocked work."""
	order = {name: index for index, name in enumerate(phase_ids(ledger))}
	rows = features_of(ledger)
	open_rows = [row for row in rows if row.get("passes") is not True and not row.get("blocker")]
	problems: List[str] = []
	for row in rows:
		if row.get("passes") is not True:
			continue
		earlier = [str(other.get("id")) for other in open_rows if order.get(str(other.get("phase")), 0) < order.get(str(row.get("phase")), 0)]
		if earlier:
			problems.append(f"{row.get('id')}: passes in phase `{row.get('phase')}` while an earlier phase is open ({', '.join(earlier[:5])})")
	return problems


def coverage_problems(ledger: Ledger, rows: Sequence[Dict[str, Any]]) -> List[str]:
	"""Every surface of the scope contract belongs to at least one feature, so no promised part is left out of the plan."""
	scope = ledger.get("scope")
	wanted = scope.get("surfaces") if isinstance(scope, dict) else None
	if not isinstance(wanted, list) or not wanted:
		return ["ledger: `scope.surfaces` must list the surfaces the scope contract names (for example map, country, "
			"focus_tree, events, decisions, characters, ai, art, localisation)"]
	covered = {str(item) for row in rows if isinstance(row.get("surfaces"), list) for item in row["surfaces"]}
	return [f"ledger: scope surface `{item}` has no feature; add one whose `surfaces` include it" for item in wanted if str(item) not in covered]


def cycle_problems(rows: Sequence[Dict[str, Any]]) -> List[str]:
	graph: Dict[str, List[str]] = {}
	for row in rows:
		graph.setdefault(str(row.get("id")), []).extend(dependencies(row))
	done: Set[str] = set()
	found: List[str] = []

	def visit(node: str, trail: List[str]) -> None:
		if node in trail:
			found.append("ledger: dependency cycle " + " -> ".join(trail[trail.index(node):] + [node]))
			return
		if node in done or node not in graph:
			return
		for child in graph[node]:
			visit(child, trail + [node])
		done.add(node)

	for node in sorted(graph):
		visit(node, [])
	return found[:1]


def check_files(root: Path, pattern: str) -> List[Path]:
	if any(char in pattern for char in GLOB_CHARS):
		return sorted(path for path in root.glob(pattern) if path.is_file())
	return [root / pattern] if (root / pattern).is_file() else []


def run_machine_check(root: Path, check: Any) -> Optional[str]:
	"""Evaluate one machine check; return why it fails, or None when it holds."""
	if not isinstance(check, dict) or check.get("kind") not in CHECK_KINDS:
		return f"check {check!r} needs a `kind` of {', '.join(CHECK_KINDS)}"
	kind, pattern, need = str(check["kind"]), check.get("path"), check.get("min", 1)
	if not isinstance(pattern, str) or inside(root, pattern.split("*", 1)[0].rstrip("/") or ".") is None:
		return f"{kind} check needs a repository-relative `path`"
	if not isinstance(need, int) or need < 1:
		return f"{kind} check on `{pattern}`: `min` must be a whole number of at least 1"
	files = check_files(root, pattern)
	if kind == "exists":
		return None if len(files) >= need else f"`{pattern}` matches {len(files)} file(s), needs {need}"
	regex = check.get("regex") if isinstance(check.get("regex"), str) else re.escape(str(check.get("text", "")))
	if not regex:
		return f"{kind} check on `{pattern}` needs `text` or `regex`"
	try:
		compiled = re.compile(regex, re.MULTILINE)
	except re.error as error:
		return f"{kind} check on `{pattern}`: bad regex: {error}"
	count = sum(len(compiled.findall(path.read_text(encoding="utf-8-sig", errors="replace"))) for path in files)
	if count >= need:
		return None
	return f"`{check.get('text') or check.get('regex')}` occurs {count} time(s) in `{pattern}`, needs {need}"


def landed_problem(row: Dict[str, Any]) -> Optional[str]:
	"""A game-content row passes only on what landed: a mod file, a render, a capture or saved check output, not a plan."""
	surfaces = row.get("surfaces")
	if isinstance(surfaces, list) and surfaces and {str(item) for item in surfaces} <= NON_GAME_SURFACES:
		return None
	evidence = row.get("evidence")
	if not isinstance(evidence, list) or not evidence:
		return None
	paths = [str(item).replace("\\", "/").lstrip("./") for item in evidence]
	if all(PLAN_EVIDENCE.search(path) for path in paths):
		return ("every `evidence` path is a spec, pilot, plan or request brief; add a file of the built mod, a render, a capture "
			"or saved check output (`docs/mod/evidence/`), or set `passes` back to false")
	return None


def feedback_problems(ledger: Ledger) -> List[str]:
	"""Every point of the user's feedback is a feature row or has a recorded reason."""
	entries = ledger.get("feedback")
	if entries is None:
		return []
	if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
		return ["ledger: `feedback` must be a list of objects"]
	ids = {str(row.get("id")) for row in features_of(ledger)}
	problems: List[str] = []
	for index, entry in enumerate(entries, 1):
		name = f"feedback {entry.get('id') or index}"
		if not str(entry.get("said", "")).strip():
			problems.append(f"{name}: `said` must hold the user's words for this point")
		feature_id, reason = entry.get("feature"), str(entry.get("reason", "")).strip()
		if feature_id is not None and str(feature_id) not in ids:
			problems.append(f"{name}: `feature` `{feature_id}` is not a feature row")
		elif feature_id is None and not reason:
			problems.append(f"{name}: not mapped; give a `feature` row or a `reason` it is not built")
	return problems


def fault_problems(ledger: Ledger) -> List[str]:
	"""A known fault (from an audit, a review or a check) is fixed before the build is called ready."""
	entries = ledger.get("faults")
	if entries is None:
		return []
	if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
		return ["ledger: `faults` must be a list of objects"]
	return [f"fault {entry.get('id') or index} is open: {str(entry.get('text', '')).strip()[:160] or 'no text'}; fix it, then set `fixed` to true "
		"with the evidence path in `evidence`" for index, entry in enumerate(entries, 1)
		if entry.get("fixed") is not True or not entry.get("evidence")]


def pass_problems(root: Path, row: Dict[str, Any], passed: Set[str]) -> List[str]:
	"""Why a feature marked as passed has not earned it."""
	issues: List[str] = []
	evidence = row.get("evidence")
	if not isinstance(evidence, list) or not evidence:
		issues.append("passes with no `evidence` paths; record the files that prove it, or set `passes` back to false")
	else:
		for item in evidence:
			path = inside(root, item)
			if path is None or not path.exists():
				issues.append(f"evidence `{item}` does not exist in the mod")
	landed = landed_problem(row)
	if landed:
		issues.append(landed)
	issues += [f"passes before its dependency `{d}`" for d in dependencies(row) if d not in passed]
	checks = row.get("checks", [])
	for check in checks if isinstance(checks, list) else [checks]:
		failure = run_machine_check(root, check)
		if failure:
			issues.append(f"passes but its check fails: {failure}")
	return issues


def blocker_problem(blocker: Any) -> Optional[str]:
	if not isinstance(blocker, dict) or not str(blocker.get("reason", "")).strip():
		return "`blocker` needs a `reason`"
	if blocker.get("needs") not in BLOCKER_NEEDS:
		return f"`blocker.needs` must be one of {', '.join(BLOCKER_NEEDS)}"
	return None


def feature_problems(root: Path, ledger: Ledger) -> Tuple[List[str], List[str]]:
	"""Open features and passes without evidence; the second list names the recorded blockers."""
	problems: List[str] = []
	notes: List[str] = []
	rows = features_of(ledger)
	passed = {str(row.get("id")) for row in rows if row.get("passes") is True}
	for row in rows:
		name, blocker = str(row.get("id")), row.get("blocker")
		if row.get("passes") is True:
			problems += [f"{name}: {issue}" for issue in pass_problems(root, row, passed)]
		elif row.get("passes") is not False:
			problems.append(f"{name}: `passes` must be true or false")
		elif blocker:
			issue = blocker_problem(blocker)
			if issue:
				problems.append(f"{name}: {issue}")
			else:
				notes.append(f"{name}: blocked ({blocker['needs']}): {blocker['reason']}")
		else:
			problems.append(f"{name}: open ({row.get('title', 'no title')})")
	return problems, notes


def norm_text(value: Any) -> str:
	return " ".join(str(value).lower().split())


def canonical(value: Any) -> str:
	return json.dumps(value, sort_keys=True, ensure_ascii=False)


def text_list(value: Any) -> List[str]:
	return [str(item) for item in value] if isinstance(value, list) else []


def check_list(value: Any) -> List[str]:
	return [canonical(item) for item in value] if isinstance(value, list) else []


def check_kept(agreed: str, current: List[str]) -> bool:
	"""A machine check is kept when it is still there word for word, or a `count` check on the same files and pattern
	now asks for at least as many matches."""
	if agreed in current:
		return True
	try:
		before = json.loads(agreed)
		for text in current:
			after = json.loads(text)
			if before.get("kind") == "count" and after.get("kind") == "count" and isinstance(before.get("min"), int) 					and isinstance(after.get("min"), int) and after["min"] >= before["min"] 					and {k: v for k, v in after.items() if k != "min"} == {k: v for k, v in before.items() if k != "min"}:
				return True
	except (ValueError, AttributeError):
		return False
	return False


def lock_snapshot(ledger: Ledger) -> Dict[str, Any]:
	"""What the user agreed: every feature's acceptance lines and machine checks, the surfaces and the phases."""
	raw_scope = ledger.get("scope")
	scope: Dict[str, Any] = raw_scope if isinstance(raw_scope, dict) else {}
	surfaces = scope.get("surfaces")
	return {
		"features": {str(row.get("id")): {"title": row.get("title"), "acceptance": text_list(row.get("acceptance")),
			"checks": check_list(row.get("checks"))} for row in features_of(ledger)},
		"surfaces": [str(item) for item in surfaces] if isinstance(surfaces, list) else [],
		"phases": phase_ids(ledger),
	}


def load_lock(root: Path) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
	path = root / LOCK
	if not path.is_file():
		return None, None
	try:
		data = json.loads(path.read_text(encoding="utf-8-sig"))
	except (OSError, ValueError) as error:
		return None, f"{LOCK.as_posix()} cannot be read: {error}"
	if isinstance(data, dict) and isinstance(data.get("features"), dict):
		return data, None
	return None, f"{LOCK.as_posix()} is not a lock file"


def save_lock(root: Path, lock: Dict[str, Any]) -> None:
	lock["schema"] = LOCK_SCHEMA
	(root / LOCK).write_text(json.dumps(lock, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def lock_differences(lock: Dict[str, Any], ledger: Ledger) -> Dict[str, List[str]]:
	"""Per target (a feature id or `scope`), how the ledger now departs from the locked plan; empty when it holds.

	Adding features, acceptance lines, checks, surfaces or phases only makes the plan stricter and is allowed. Removing or
	rewording what was agreed is not."""
	now_rows = {str(row.get("id")): row for row in features_of(ledger)}
	found: Dict[str, List[str]] = {}
	for name, agreed in lock["features"].items():
		row = now_rows.get(name)
		if row is None:
			found[name] = ["the feature was removed"]
			continue
		lines = [f"acceptance line no longer present word for word: {line}"
			for line in text_list(agreed.get("acceptance")) if line not in text_list(row.get("acceptance"))]
		lines += [f"machine check no longer present: {check}"
			for check in text_list(agreed.get("checks")) if not check_kept(check, check_list(row.get("checks")))]
		if lines:
			found[name] = lines
	current = lock_snapshot(ledger)
	scope_lines = [f"surface removed: {item}" for item in lock.get("surfaces", []) if item not in current["surfaces"]]
	scope_lines += [f"phase removed: {item}" for item in lock.get("phases", []) if item not in current["phases"]]
	if scope_lines:
		found["scope"] = scope_lines
	return found


def lock_problems(root: Path, ledger: Ledger) -> Tuple[List[str], List[str]]:
	"""The agreed plan stays fixed: the first evaluation while building records it, later changes need the user's recorded OK."""
	lock, error = load_lock(root)
	if error:
		return [error], []
	if lock is None:
		if git_lines(root, "ls-tree", "--name-only", "HEAD", LOCK.as_posix()):
			return [f"{LOCK.as_posix()} was deleted but is committed: restore it with `git checkout -- {LOCK.as_posix()}`; "
				"the agreed plan cannot be reset without the user"], []
		save_lock(root, {**lock_snapshot(ledger), "locked_at": now(), "amendments": [], "pending": {}})
		return [], [f"the plan the user agreed is recorded in {LOCK.as_posix()}; a feature's acceptance and checks cannot be "
			"weakened from now on without the user's OK"]
	problems: List[str] = []
	raw_pending = lock.get("pending")
	pending: Dict[str, Any] = raw_pending if isinstance(raw_pending, dict) else {}
	for target, lines in lock_differences(lock, ledger).items():
		label = "the scope" if target == "scope" else f"feature `{target}`"
		note = " (waiting for the user's answer)" if target in pending else ""
		problems.append(f"{label} departs from the plan the user agreed{note}:\n  " + "\n  ".join(lines)
			+ f"\n  Restore the agreed text, or ask the user with `python -B .tools/check.py gate --amend {target} --reason \"<why>\"`.")
	return problems, []


def recorded_prompts(root: Path) -> List[Dict[str, Any]]:
	return mod_plan.rows_of(mod_plan.read_chats(root))


URGENT_AMEND = re.compile(r"\b(money|pay|paid|cost|credential|password|key|token|delet\w*|remov\w*|reduc\w*|drop\w*|cut|scope)\b", re.IGNORECASE)


def amend_waits_for_checkpoint(root: Path, ledger: Ledger, target: str, reason: str) -> bool:
	"""At the checkpoints level an amendment that is not about money, credentials, deleting work or reducing scope waits for the next checkpoint."""
	if mod_plan.planning_of(ledger).get("tier") == "legacy" or target == "scope" or URGENT_AMEND.search(reason):
		return False
	return mod_plan.resolve_level(ledger, load_state(root))[0] == "checkpoints"


def amend(root: Path, target: str, reason: str, approve: bool, said: str) -> int:
	"""`--amend`: first propose a change to the agreed plan (asks the user), then record it once the user answered."""
	ledger, error = load_ledger(root)
	lock, lock_error = load_lock(root)
	if error or ledger is None or lock is None:
		print(error or lock_error or f"{LOCK.as_posix()} does not exist yet: the plan is not locked, so edit the ledger freely")
		return 2
	differences = lock_differences(lock, ledger).get(target)
	pending = lock.setdefault("pending", {})
	if not approve:
		mod_plan.claim_build(root)
		if not differences:
			print(f"gate: `{target}` still matches the agreed plan; nothing to amend")
			return 1
		if not reason.strip():
			print("gate: --reason is required: say why the agreed text has to change")
			return 2
		pending[target] = {"at": now(), "reason": reason.strip(), "differences": differences}
		save_lock(root, lock)
		question = f"May I change the agreed plan for `{target}`? {reason.strip()} Change: " + " | ".join(differences)
		if amend_waits_for_checkpoint(root, ledger, target, reason):
			save_ledger(root, ledger)
			print("gate: at the checkpoints level this change is not asked as its own stop. Keep working on the agreed text, and put this "
				"question into your next checkpoint message (`playable` or `release`):\n  " + question
				+ f"\n  After a yes: `python -B .tools/check.py gate --amend {target} --approve --user-said \"<their words>\"`."
				+ "\n  Money, credentials, deleting the user's work or reducing the scope are asked at once: say so in --reason.")
			return 0
		ledger["awaiting_user"] = {"question": question, "since": now()}
		save_ledger(root, ledger)
		print("gate: ask the user this, in your reply, and stop until they answer (the gate lets the stop through):\n  " + question
			+ f"\n  After a yes: `python -B .tools/check.py gate --amend {target} --approve --user-said \"<their words>\"`."
			+ f"\n  After a no: restore the agreed text of `{target}`.")
		return 0
	proposal = pending.get(target)
	if not isinstance(proposal, dict):
		print(f"gate: no proposed change for `{target}`; run `--amend {target} --reason \"<why>\"` first and ask the user")
		return 2
	if not said.strip():
		print("gate: --user-said is required: the user's own words that agree to the change")
		return 2
	prompts = recorded_prompts(root)
	verified = False
	if prompts:
		later = [item for item in mod_plan.own_prompts(prompts) if str(item.get("at", "")) >= str(proposal.get("at", ""))]
		if not any(mod_plan.quotes(said, str(item.get("text", ""))) for item in later):
			print("gate: the quoted words are not in any user message sent after the question; quote a whole sentence of the user's actual answer, "
				"and ask the question first if they have not answered it")
			return 1
		verified = True
	lock.setdefault("amendments", []).append({"at": now(), "target": target, "reason": proposal.get("reason"),
		"user_said": said.strip(), "verified": verified, "departures": proposal.get("differences")})
	current = lock_snapshot(ledger)
	if target == "scope":
		lock["surfaces"], lock["phases"] = current["surfaces"], current["phases"]
	elif target in current["features"]:
		lock["features"][target] = current["features"][target]
	else:
		lock["features"].pop(target, None)
	del pending[target]
	save_lock(root, lock)
	how = "quote found in their message" if verified else "quote not checkable: no user messages recorded"
	print(f"gate: amended `{target}` with the user's agreement ({how}); logged in {LOCK.as_posix()}")
	return 0


NOT_LOADED = "NOT LOADED IN GAME: the agent did not load this mod in the game, so game load errors are unchecked"
MANUAL_STEP = ("The completion report must say so and give the user the manual check of `hoi4-live-playtest` (Manual recipe): "
	"enable the mod, start the game and say when it is done, then the agent reads error.log")


def load_row(root: Path, installed: bool) -> Tuple[List[str], List[str]]:
	"""The game-load part of the row: the record must be fresh and clean when Live Tools is installed, otherwise a note."""
	issue = game_load.record_problem(root)
	if installed:
		return ([issue] if issue else []), []
	if game_load.record_state(root) == "dirty" and issue:
		return [issue], []
	if issue:
		return [], [NOT_LOADED + " (HOI4 Live Tools is not installed for this mod). " + MANUAL_STEP]
	return [], []


def smoke_evidence_problems(root: Path, smoke: Dict[str, Any], installed: bool) -> List[str]:
	problems: List[str] = []
	raw_evidence = smoke.get("evidence")
	evidence: List[Any] = raw_evidence if isinstance(raw_evidence, list) else []
	if not evidence:
		problems.append("in-game smoke test: passes with no `evidence` paths")
	for item in evidence:
		path = inside(root, item)
		if path is None or not path.exists():
			problems.append(f"in-game smoke test: evidence `{item}` does not exist in the mod")
	if installed and game_load.RECORD.as_posix() not in [str(item).replace("\\", "/") for item in evidence]:
		problems.append(f"in-game smoke test: add `{game_load.RECORD.as_posix()}` to the smoke `evidence` list")
	return problems


def live_problems(root: Path, ledger: Ledger, final: bool) -> Tuple[List[str], List[str]]:
	"""The recorded in-game testing answer, and the smoke test it requires once every feature has passed."""
	live = ledger.get("live_testing")
	if not isinstance(live, dict) or live.get("run") not in LIVE_RUNS:
		return ["ledger: record the user's in-game testing answer in `live_testing` (`run`: yes, manual or no, with `how` "
			"and `when`); ask it once if it was never asked (hoi4-live-playtest)"], []
	installed = game_load.live_tools_installed(root)
	if live["run"] == "no":
		if installed and not str(live.get("said", "")).strip():
			return ["live_testing: `run` is `no` but HOI4 Live Tools is installed for this mod, so the game load is not optional "
				"for the agent: ask the user whether to skip it and record their own words in `live_testing.said`, or run "
				"the load loop (`hoi4-live-playtest`, references/load-loop.md)"], []
		return [], [NOT_LOADED + ": the user chose no in-game testing. " + MANUAL_STEP]
	if live.get("blocker"):
		issue = blocker_problem(live["blocker"])
		if issue:
			return [f"live_testing: {issue}"], []
		handed = checklist_problems(root, live)
		if handed:
			return handed, []
		return [], [NOT_LOADED + ". " + MANUAL_STEP, f"in-game smoke test blocked ({live['blocker']['needs']}): {live['blocker']['reason']}. NOT TESTED IN GAME: "
			f"lead the completion report with that and with the checklist `{live.get('checklist')}` for the user"]
	required = smoke_required(ledger, final, live.get("when") == "phases")
	if not required:
		return [], []
	load_problems, notes = load_row(root, installed)
	if load_problems:
		return load_problems, []
	smoke = live.get("smoke")
	if not isinstance(smoke, dict) or smoke.get("passes") is not True:
		return ["in-game smoke test: not recorded as passed; run it as `hoi4-live-playtest` (Smoke test) says and record it in "
			"`live_testing.smoke` before the next phase or the end"], []
	problems = smoke_evidence_problems(root, smoke, installed)
	raw = smoke.get("covers")
	covers = {str(item) for item in raw} if isinstance(raw, list) else set()
	missing = [name for name in required if name not in covers]
	if missing:
		problems.append("in-game smoke test: run it again, since it does not cover " + ", ".join(f"`{name}`" for name in missing))
	problems.extend(played_problems(root, smoke))
	return problems, notes


def played_problems(root: Path, smoke: Dict[str, Any]) -> List[str]:
	"""A mod that defines country tags is smoke-tested with one of them as the player's country: some faults (a bad idea
	or a focus reward of that country) crash only when it is the player's, and a run as another country or as observer passes."""
	tags = game_load.mod_tags(root)
	if not tags:
		return []
	raw = smoke.get("played")
	played = {str(item).strip().upper() for item in raw} if isinstance(raw, list) else set()
	if played & tags:
		return []
	example = sorted(tags)[0]
	return [f"in-game smoke test: start the run with one of the mod's own countries as the player's country and record it "
		f"as `live_testing.smoke.played` (for example `[\"{example}\"]`); a run as another country or as observer can miss a "
		"crash that happens only when the mod's country is played"]


CHECK_STEP = re.compile(r"^\s*-\s*\[ \]\s+\S.{8,}$")
MIN_CHECK_STEPS = 4


def checklist_problems(root: Path, live: Dict[str, Any]) -> List[str]:
	"""An in-game test handed to the user comes with the exact steps to try, so the user is never left to guess."""
	blocker = live.get("blocker")
	if not isinstance(blocker, dict) or blocker.get("needs") not in ("in_game", "user"):
		return []
	path = inside(root, live.get("checklist"))
	fix = ("write the manual recipe of `hoi4-live-playtest` as a checklist file (for example `docs/mod/in-game-checklist.md`, "
		f"at least {MIN_CHECK_STEPS} `- [ ] <step and what to look for>` lines: enable the mod, start as each playable nation, "
		"what each feature should show, where error.log is) and name it in `live_testing.checklist`")
	if path is None or not path.is_file():
		return [f"live_testing: the in-game test is handed to the user without a checklist; {fix}"]
	steps = [line for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines() if CHECK_STEP.match(line)]
	if len(steps) < MIN_CHECK_STEPS:
		return [f"live_testing: `{live.get('checklist')}` has {len(steps)} checklist step(s); {fix}"]
	return []


def smoke_required(ledger: Ledger, final: bool, per_phase: bool) -> List[str]:
	"""Feature ids the smoke test must cover: every passed one at the end, and with `when: phases` every feature of a
	finished phase once a later phase has a passed feature, so each phase is checked in game before the next one builds on it."""
	rows = features_of(ledger)
	if final:
		return [str(row.get("id")) for row in rows if row.get("passes") is True]
	if not per_phase:
		return []
	order = {name: index for index, name in enumerate(phase_ids(ledger))}
	latest = max((order.get(str(row.get("phase")), 0) for row in rows if row.get("passes") is True), default=-1)
	return [str(row.get("id")) for row in rows if row.get("passes") is True and order.get(str(row.get("phase")), 0) < latest]


def mod_text_files(root: Path) -> Iterable[Path]:
	for folder in MOD_TEXT_DIRS:
		base = root / folder
		if base.is_dir():
			yield from (path for path in sorted(base.rglob("*")) if path.is_file() and path.suffix.lower() in MOD_TEXT_SUFFIXES)


def loc_placeholder(line: str) -> bool:
	match = LOC_LINE.match(line)
	if not match:
		return False
	key, value = match.group(1), match.group(2).strip()
	return LOC_MARKER.search(value) is not None or value == key


def allowed_placeholders(ledger: Ledger) -> List[str]:
	rows = ledger.get("placeholders_allowed", [])
	return [str(row.get("path", "")) for row in rows if isinstance(row, dict) and str(row.get("reason", "")).strip()] \
		if isinstance(rows, list) else []


def placeholder_problems(root: Path, ledger: Ledger) -> List[str]:
	"""Placeholder markers left in mod text, outside the paths the ledger allows with a reason."""
	allowed = [entry for entry in allowed_placeholders(ledger) if entry]
	found: List[str] = []
	for path in mod_text_files(root):
		relative = path.relative_to(root).as_posix()
		if any(relative == entry or (entry.endswith("/") and relative.startswith(entry)) for entry in allowed):
			continue
		is_loc = path.suffix.lower() == ".yml"
		for number, line in enumerate(path.read_text(encoding="utf-8-sig", errors="replace").splitlines(), 1):
			if loc_placeholder(line) if is_loc else SCRIPT_MARKER.search(line) is not None:
				found.append(f"{relative}:{number}: placeholder left in mod text: {line.strip()[:90]}")
				if len(found) >= 25:
					return found + ["(more placeholders are not listed)"]
	return found


def git_lines(root: Path, *arguments: str) -> List[str]:
	try:
		completed = subprocess.run(["git", *arguments], cwd=root, capture_output=True, text=True, encoding="utf-8",
			errors="replace", timeout=60)
	except (OSError, subprocess.TimeoutExpired):
		return []
	return completed.stdout.splitlines() if completed.returncode == 0 else []


def fingerprint(root: Path) -> str:
	"""Changes with the ledger, the commit and the working tree, but not with the gate's own state under `.tmp/`."""
	digest = hashlib.sha256()
	ledger = root / LEDGER
	digest.update(ledger.read_bytes() if ledger.is_file() else b"")
	outside_tmp = ("--", ".", ":(exclude).tmp")
	for line in git_lines(root, "rev-parse", "HEAD") + git_lines(root, "status", "--porcelain", "--untracked-files=all", *outside_tmp) \
			+ git_lines(root, "diff", "--stat", *outside_tmp):
		digest.update(line.encode("utf-8"))
	return digest.hexdigest()


def content_mark(root: Path) -> str:
	"""Changes with the ledger or any mod text file, and not with a commit or the gate's own state. A readiness stamp keeps this."""
	digest = hashlib.sha256()
	ledger = root / LEDGER
	digest.update(ledger.read_bytes() if ledger.is_file() else b"")
	for path in mod_text_files(root):
		digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\x00" + path.read_bytes() + b"\x00")
	return digest.hexdigest()


def stamp_fresh(root: Path, state: Dict[str, Any]) -> bool:
	stamp = state.get("ready")
	return isinstance(stamp, dict) and stamp.get("mark") == content_mark(root)


def stamp_problem(root: Path, state: Dict[str, Any]) -> Optional[str]:
	if stamp_fresh(root, state):
		return None
	return ("no readiness stamp for the current ledger and files: run `python -B .tools/check.py gate --ready` and fix what it "
		"lists; the stamp goes stale on any change to the ledger or a mod file, so run it again after the last edit")


# An answer that tells the user the build can be played, tested or reviewed.
READY_CLAIM = re.compile(r"(?i)\b(?:(?:is|are|now|it'?s|build|mod)\s+ready\b(?!\s+(?:to\s+(?:build|start|begin)))|ready\s+(?:to|for)\s+(?:play|playing|test|testing|review|try|load|use)\b|ready\s+for\s+you)")
NOT_READY = re.compile(r"(?i)\b(?:not|isn'?t|never|n'?t)\s+(?:yet\s+)?ready\b")


def claims_ready(text: str) -> bool:
	return bool(READY_CLAIM.search(text)) and not NOT_READY.search(text)


def mod_script_list(root: Path) -> Optional[Path]:
	"""Write every script file of the mod (common/, events/, history/) to a list for the offline load check."""
	files = sorted(path.relative_to(root).as_posix() for folder in SCRIPT_FOLDERS if (root / folder).is_dir()
		for path in (root / folder).rglob("*.txt") if path.is_file())
	if not files:
		return None
	target = root / STATE.parent / "mod-scripts.txt"
	target.parent.mkdir(parents=True, exist_ok=True)
	target.write_bytes(("\n".join(files) + "\n").encode("utf-8"))  # bytes: LF on every platform (write_text's newline= needs Python 3.10)
	return target


# The kit's own folders (`.tools`, `.claude`, the other clients' folders, the wiki snapshot). A fault there is reported and never
# stops a mod, because the mod's agent did not make it and must not patch the kit to get past the gate.
KIT_FILE = re.compile(r"^(?:\./|\.\\)?(?:\.[A-Za-z][\w-]*|hoi4_wiki)[/\\]")
KIT_FAULT = 1000  # no program ends with this code


def run_check_py(root: Path, arguments: Sequence[str], timeout: int, tool: str = "check.py") -> Tuple[int, List[str]]:
	"""Run `check.py` (or another `.tools` script) and return its exit code and its last error lines (2 also when it times out)."""
	command = [sys.executable, "-B", str(root / ".tools" / tool), *arguments]
	try:
		completed = subprocess.run(command, cwd=root, capture_output=True, text=True, encoding="utf-8",
			errors="replace", timeout=timeout)
	except subprocess.TimeoutExpired:
		return 2, [f"timed out after {timeout} s"]
	lines = [line for line in (completed.stdout + completed.stderr).splitlines() if line.strip()]
	if completed.returncode == 1:
		errors = [line for line in lines if ": error " in line]
		if errors and all(KIT_FILE.match(line) for line in errors):
			return KIT_FAULT, errors[-20:]
		lines = [line for line in errors if not KIT_FILE.match(line)] or lines
	return completed.returncode, lines[-20:]


def static_checks(root: Path, final: bool, state: Dict[str, Any], mark: str) -> Tuple[List[str], List[str]]:
	"""`check.py quick` on the changed files and, once every feature passed, the final full scan; cached per fingerprint."""
	problems: List[str] = []
	notes: List[str] = []
	runs: List[Tuple[str, str, List[str], int]] = [("quick", "check.py", ["quick"], QUICK_TIMEOUT)]
	if final:
		runs.append(("final", "check.py", ["full", "--only", *FINAL_CHECKS], FULL_TIMEOUT))
		scripts = mod_script_list(root)
		if scripts is not None:
			# The offline load check: every script file of the mod, not only the changed ones, through HOI4 Agent Tools.
			runs.append(("scripts", LOAD_CHECK, ["--paths-from", scripts.relative_to(root).as_posix()], FULL_TIMEOUT))
	cache = state.setdefault("checks", {})
	for name, tool, arguments, timeout in runs:
		cached = cache.get(name)
		if isinstance(cached, dict) and cached.get("mark") == mark:
			code, lines = int(cached.get("code", 2)), [str(line) for line in cached.get("lines", [])]
		else:
			code, lines = run_check_py(root, arguments, timeout, tool)
			cache[name] = {"mark": mark, "code": code, "lines": lines}
		label = ("check.py " if tool == "check.py" else f".tools/{tool} ") + " ".join(arguments)
		if code == 1:
			problems.append(f"{label} found errors:\n  " + "\n  ".join(lines))
		elif code == KIT_FAULT:
			notes.append(f"{label} found errors only in the kit's own files. They do not stop this mod; tell the user, or report them with "
				"`.tools/report_fault.py`:\n  " + "\n  ".join(lines))
		elif code != 0:
			notes.append(f"{label} could not run here, which limits what was verified: {' | '.join(lines[-3:])}")
	return problems, notes


def evaluate(root: Path, state: Optional[Dict[str, Any]] = None, run_static: bool = True) -> Gate:
	"""Evaluate the gate. It is active only while the ledger's state is `building`."""
	ledger, error = load_ledger(root)
	if error:
		return Gate(True, [error], [], None)
	if ledger is None:
		return Gate(False, [], [], None)
	if ledger.get("state") == "planning" and isinstance(ledger.get("planning"), dict):
		return Gate(True, mod_plan.plan_problems(root, ledger, building=False), [], ledger)
	if ledger.get("state") != "building":
		note = f"ledger state is `{ledger.get('state')}`"
		if ledger.get("state") == "paused":
			note += f" ({ledger.get('pause_reason') or 'no reason given'}); resume with `check.py gate --resume`"
		return Gate(False, [], [note], ledger)
	problems = schema_problems(ledger)
	if problems:
		return Gate(True, problems, [], ledger)
	if not features_of(ledger):
		return Gate(True, ["ledger: no features yet; write the feature ledger before building (hoi4-new-mod)"], [], ledger)
	open_problems, notes = feature_problems(root, ledger)
	open_problems += phase_order_problems(ledger) + owner_problems(features_of(ledger))
	open_problems += feedback_problems(ledger) + fault_problems(ledger)
	if isinstance(ledger.get("planning"), dict):
		open_problems += mod_plan.plan_problems(root, ledger, building=True)
		if ledger["planning"].get("tier") == "legacy":
			notes.append("planning round skipped: the ledger predates it (`planning.tier` legacy)")
	else:
		open_problems.append("ledger: no `planning` record; run `python -B .tools/check.py plan --start mod|addition` and "
			"finish the planning round (research, directions, the choice, the vision) before building")
	lock_issues, lock_notes = lock_problems(root, ledger)
	open_problems += lock_issues
	notes += lock_notes
	if not open_problems and isinstance(ledger.get("planning"), dict):
		open_problems += mod_plan.final_problems(root, ledger)
	in_game, in_game_notes = live_problems(root, ledger, not open_problems)
	problems = open_problems + in_game + placeholder_problems(root, ledger)
	notes += in_game_notes
	if run_static:
		static_problems, static_notes = static_checks(root, not open_problems, state if state is not None else {}, fingerprint(root))
		problems += static_problems
		notes += static_notes
	return Gate(True, problems, notes, ledger)


def ready_features(ledger: Ledger) -> List[Dict[str, Any]]:
	"""Every open, unblocked feature whose dependencies have all passed, in phase order: these can be built side by side."""
	rows = features_of(ledger)
	passed = {str(row.get("id")) for row in rows if row.get("passes") is True}
	order = {name: index for index, name in enumerate(phase_ids(ledger))}
	return [row for row in sorted(rows, key=lambda item: order.get(str(item.get("phase")), len(order)))
		if row.get("passes") is not True and not row.get("blocker") and all(d in passed for d in dependencies(row))]


def not_begun(root: Path, ledger: Ledger) -> List[str]:
	"""Open features without a file of their own yet, whose groundwork is there. In a live build hardly anything has passed while helpers
	still work, so `ready_features` was empty and the chat rested for half an hour with decisions, AI and world events still to build."""
	def begun(row: Dict[str, Any]) -> bool:
		paths = [str(check["path"]) for check in row.get("checks") or [] if isinstance(check, dict) and check.get("path")]
		return row.get("passes") is True or not paths or any(next(iter(root.glob(path)), None) for path in paths)
	rows = features_of(ledger)
	stands = {str(row.get("id")) for row in rows if begun(row)}
	art = {str(row.get("id")) for row in rows if row.get("surfaces") == ["art"]}
	return [str(row.get("id")) for row in rows
		if str(row.get("id")) not in stands | art and not row.get("blocker") and all(d in stands | art for d in dependencies(row))]


def next_feature(ledger: Ledger) -> Optional[Dict[str, Any]]:
	ready = ready_features(ledger)
	return ready[0] if ready else None


def owner_problems(rows: Sequence[Dict[str, Any]]) -> List[str]:
	"""Two features that own the same file cannot be built side by side."""
	owners: Dict[str, List[str]] = {}
	for row in rows:
		for path in row["owns"] if isinstance(row.get("owns"), list) else []:
			owners.setdefault(str(path).replace("\\", "/"), []).append(str(row.get("id")))
	return [f"ledger: {path} is owned by {' and '.join(ids)}; give each feature its own file, or let the main agent join the blocks"
		for path, ids in sorted(owners.items()) if len(ids) > 1]


def summary(ledger: Ledger) -> str:
	"""The session-start routine as text: where the build stands and what to do next."""
	rows = features_of(ledger)
	passed = sum(1 for row in rows if row.get("passes") is True)
	blocked = sum(1 for row in rows if row.get("passes") is not True and row.get("blocker"))
	lines = [f"Mod ledger ({LEDGER.as_posix()}): {ledger.get('mod', 'this mod')}, state `{ledger.get('state')}`, "
		f"{passed} of {len(rows)} features passed, {blocked} blocked."]
	waiting = ledger.get("awaiting_user")
	if isinstance(waiting, dict):
		lines.append(f"Waiting for the user's answer: {waiting.get('question', '')}")
	chosen = next_feature(ledger)
	ready = ready_features(ledger)
	if len(ready) > 1:
		lines.append("Can start now, side by side (`hoi4-new-mod/references/side-by-side.md`): " + ", ".join(f"`{row.get('id')}`" for row in ready))
	if chosen:
		raw = chosen.get("acceptance")
		acceptance: List[Any] = raw if isinstance(raw, list) else []
		lines.append(f"Next feature: `{chosen.get('id')}` ({chosen.get('title', '')}). Acceptance: "
			+ ("; ".join(str(item) for item in acceptance) or "see the ledger"))
	elif ledger.get("state") == "building" and passed < len(rows):
		lines.append("No feature is ready: every open feature waits for a dependency or a blocker.")
	lines.append(f"Session routine: read {PROGRESS.as_posix()} and the ledger, run `python -B .tools/check.py quick` as the "
		"baseline, build one feature, record its evidence and progress, then run `python -B .tools/check.py gate`.")
	return "\n".join(lines)


def load_state(root: Path) -> Dict[str, Any]:
	try:
		data = json.loads((root / STATE).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return {}
	return data if isinstance(data, dict) else {}


def save_state(root: Path, state: Dict[str, Any], *keys: str, session: str = "") -> None:
	"""Write back only what this run changed: the named keys, and the one session's counters. Another hook may have saved meanwhile."""
	with mod_plan.state_lock(root):
		current = load_state(root)
		for key in keys:
			if key in state:
				current[key] = state[key]
			else:
				current.pop(key, None)
		if session:
			sessions = current.get("sessions")
			current["sessions"] = {**(sessions if isinstance(sessions, dict) else {}), session: state["sessions"][session]}
		mod_plan.save_json(root / STATE, current)


def gate_limits(ledger: Optional[Ledger]) -> Tuple[int, int]:
	settings = ledger.get("gate", {}) if ledger else {}
	settings = settings if isinstance(settings, dict) else {}
	total, idle = settings.get("max_blocks", DEFAULT_MAX_BLOCKS), settings.get("max_idle_blocks", DEFAULT_MAX_IDLE)
	return (total if isinstance(total, int) and total > 0 else DEFAULT_MAX_BLOCKS,
		idle if isinstance(idle, int) and idle > 0 else DEFAULT_MAX_IDLE)


def block_reason(gate: Gate, blocks: int, total: int) -> str:
	shown = gate.problems[:12]
	lines = [f"The mod ledger is not finished (stop blocked {blocks} of at most {total} times this session). Keep building:"]
	lines += [f"- {problem}" for problem in shown]
	if len(gate.problems) > len(shown):
		lines.append(f"- and {len(gate.problems) - len(shown)} more; run `python -B .tools/check.py gate` for the full list")
	lines += [f"- note: {note}" for note in gate.notes[:5]]
	lines.append("Build or fix the next feature and record its evidence in docs/mod/ledger.json. A true blocker (the user's "
		"decision or asset, a credential, money, access, an in-game check, a missing tool) goes into that feature's `blocker`. "
		"If you need the user's answer, run `python -B .tools/check.py gate --wait \"<question>\"`, then ask and end your turn. "
		"If the user asked you to stop, run `python -B .tools/check.py gate --pause \"<their words>\"`.")
	return "\n".join(lines)


def gate_off() -> bool:
	return os.environ.get("HOI4_MOD_GATE", "").strip().lower() in ("off", "0", "false", "no")


AGENT_TOOLS = "hoi4_agent_tools"
TOOLS_NAMED = re.compile(r"agent.?tools|hoi4_agent_tools|hoi4 tools|\bMCP\b", re.I)


def transcript_rows(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
	"""The session transcript Claude Code names in a hook payload, one dict per JSON line; empty when there is none."""
	path = str(payload.get("transcript_path") or "")
	if not path:
		return []
	try:
		lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
	except OSError:
		return []
	rows = []
	for line in lines:
		try:
			row = json.loads(line)
		except ValueError:
			continue
		if isinstance(row, dict):
			rows.append(row)
	return rows


def agent_tools_failure(rows: Sequence[Dict[str, Any]]) -> Optional[str]:
	"""Claude Code's reason when HOI4 Agent Tools failed to connect this session, or None.

	Claude Code records each change of the deferred tool list as an attachment with `failedMcpServers`; the latest one wins,
	so a server that reconnected later no longer counts as failed."""
	failure: Optional[str] = None
	for row in rows:
		attachment = row.get("attachment")
		if not isinstance(attachment, dict) or "failedMcpServers" not in attachment:
			continue
		failure = None
		for server in attachment.get("failedMcpServers") or []:
			if isinstance(server, dict) and server.get("name") == AGENT_TOOLS:
				failure = str(server.get("error") or server.get("errorCode") or "failed to connect")
		added = attachment.get("addedNames") or []
		if any(str(name).startswith(f"mcp__{AGENT_TOOLS}__") for name in added):
			failure = None
	return failure


def last_assistant_text(rows: Sequence[Dict[str, Any]]) -> str:
	for row in reversed(rows):
		message = row.get("message")
		if row.get("type") != "assistant" or not isinstance(message, dict):
			continue
		parts = message.get("content")
		text = parts if isinstance(parts, str) else " ".join(
			str(part.get("text", "")) for part in parts or [] if isinstance(part, dict) and part.get("type") == "text")
		if text.strip():
			return text
	return ""


def question_sent(rows: Sequence[Dict[str, Any]]) -> bool:
	"""Whether the agent put any question to the user since their last message, in words or with the question tool."""
	for row in reversed(rows):
		message = row.get("message")
		parts = message.get("content") if isinstance(message, dict) else None
		blocks = [{"type": "text", "text": parts}] if isinstance(parts, str) else [part for part in parts or [] if isinstance(part, dict)]
		texts = [str(part.get("text", "")) for part in blocks if part.get("type") == "text"]
		if row.get("type") == "assistant":
			if any("?" in text or "\uff1f" in text for text in texts) or any(part.get("name") == "AskUserQuestion" for part in blocks):
				return True
		elif row.get("type") == "user" and texts and not row.get("isMeta") and not mod_plan.MACHINE_BLOCK.match(texts[0]):
			return False  # a helper's report wakes the agent too, but the user still has the question on their screen
	return False


def unseen_question(rows: Sequence[Dict[str, Any]], waiting: Any) -> Optional[Dict[str, Any]]:
	"""Once per stop: the question stands only in the command that recorded it, so the user cannot answer it."""
	if not rows or question_sent(rows):
		return None
	question = str(waiting.get("question", "")) if isinstance(waiting, dict) else str(waiting)
	return {"decision": "block", "reason": "You wait for the user's answer, but no message of this turn asks them anything. They do not see "
		"your commands or files. Send the whole question now: what you made, the pictures as links, every option in a sentence, your "
		f"suggestion. Recorded was: \"{question[:300]}\""}


# Questions the kit says the agent never asks (`hoi4-feature-planning/references/consultation-questions.md`, Never ask):
# approval of the names, lore or look it chose, which it records under `## Decided alone` instead. One match blocks the
# stop once. Asking for error.log lines is not on this list, because the user folder can be out of reach.
NEVER_ASK = (
	("approval of names or lore it chose", re.compile(
		r"(proposals?|placeholders?|provisional)[^.?!\n]{0,40}until you (approve|confirm|sign off)"
		r"|need[s]? your (approval|sign-?off)[^.?!\n]{0,80}\b(names?|lore|canon|house|leader|style|look|flag|portraits?|image provider)", re.I)),
)


def never_ask_hits(text: str) -> List[str]:
	return [label for label, pattern in NEVER_ASK if pattern.search(text)]


# A sentence that states the mod was loaded, run or seen in the game. A negated one ("never ran the game") is not a claim.
LOAD_CLAIM = re.compile(r"\b(loads|loaded|boots|booted|runs|ran|tested|checked|looked at it|was seen|seen|works)"
	r"( cleanly| fine| without errors| so far)? in(-| )(the )?game\b", re.I)
LOAD_NEGATED = re.compile(r"\b(not|never|no|unchecked|untested|without)\b[^.!?\n]{0,40}$", re.I)
REPORT_FILES = ("docs/mod/completion-report.md", "docs/mod/completion_report.md")


def load_claims(text: str) -> List[str]:
	"""The load claims in a text, each as the sentence part before the claim and the claim."""
	found: List[str] = []
	for match in LOAD_CLAIM.finditer(text):
		start = max(text.rfind(".", 0, match.start()), text.rfind("\n", 0, match.start())) + 1
		before = text[start:match.start()]
		if not LOAD_NEGATED.search(before):
			found.append((before + match.group(0)).strip()[-120:])
	return found


def report_texts(root: Path) -> List[str]:
	return [(root / name).read_text(encoding="utf-8", errors="replace") for name in REPORT_FILES if (root / name).is_file()]


def unbacked_load_claims(root: Path, answer: str, reports: bool = True) -> List[str]:
	"""Load claims in the answer or the completion report while this run holds no clean game-load record."""
	if game_load.record_state(root) == "clean":
		return []
	texts = [answer] + (report_texts(root) if reports else [])
	return [claim for text in texts for claim in load_claims(text)]


# Visual work the user sees. A claim that it is ready is held until this session rendered what changed (the owner found a
# dead Back button, misaligned screens and poor contrast in a mod that was handed over as ready for a first look).
VISUAL_NOUN = re.compile(r"\b(interface|ui|gui|windows?|screens?|buttons?|map|layers?|pictures?|images?|icons?|portraits?|flags?|"
	r"units?|models?|events?|focus tree|focus|tech tree)\b", re.I)
VISUAL_READY = re.compile(r"\b(ready|done|finished|complete[d]?|worth a look|take a look|have a look|look at (it|them|this))\b", re.I)
VISUAL_NEGATED = re.compile(r"\b(not|isn'?t|aren'?t|never|n'?t|no|unfinished|still)\b", re.I)
# Changed folder -> (what it is, the tools whose use this session counts as having rendered it, the tool to name).
VISUAL_KINDS = (
	("interface/", "an interface or window", ("hoi4_gui_render", "hoi4_event_render"), "hoi4_gui_render (or .tools/preview/preview.py)"),
	("map/", "the map", ("hoi4_map_inspect",), "hoi4_map_inspect with a layer, area or tile"),
	("history/states/", "the map", ("hoi4_map_inspect",), "hoi4_map_inspect with a layer, area or tile"),
	("events/", "an event window", ("hoi4_event_render", "hoi4_gui_render"), "hoi4_event_render"),
	("common/national_focus/", "a focus tree", ("hoi4_focus_render",), "hoi4_focus_render"),
	("gfx/", "a picture, icon, flag or model", ("hoi4_asset_inspect", "hoi4_gui_render", "hoi4_tech_render"), "hoi4_asset_inspect"),
)
RENDER_COMMAND = re.compile(r"preview[/\\]preview\.py|\bgfx[/\\ ]\S*render|render\S*\.py|\bcheck\.py\s+\S*\s*gfx\b", re.I)
# A style preview (a generated concept) or a wireframe shows an intended look, never the built screen, so it proves nothing finished.
STYLE_PREVIEW_COMMAND = re.compile(r"--kind[= ]+concept\b|\bpreview\.py\s+wireframe\b", re.I)
KNOWN_FAULTS = re.compile(r"known (issues?|faults?|defects?|problems?|bugs?)|still (broken|missing|wrong|misaligned|dead)|"
	r"not yet (fixed|working|done|implemented)|\bTODO\b|open (faults?|defects?)|unresolved (faults?|issues?)", re.I)
KNOWN_FAULTS_NEGATED = re.compile(r"\b(no|none|zero|without)\s+(known|open|unresolved)\b|\bno\s+(known\s+)?(issues?|faults?|todo)", re.I)


def visual_ready_claims(text: str) -> List[str]:
	"""Sentences that call visual work ready, done or worth a look. A negated or 'still' sentence is not a claim."""
	found: List[str] = []
	for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
		if VISUAL_READY.search(sentence) and VISUAL_NOUN.search(sentence) and not VISUAL_NEGATED.search(sentence):
			found.append(sentence.strip()[:140])
	return found


def changed_files(root: Path) -> List[str]:
	"""Files changed in the working tree or committed in the last 8 hours (the session's work, as far as git tells)."""
	names = [line[3:].strip().strip('"').split(" -> ")[-1] for line in git_lines(root, "status", "--porcelain", "--untracked-files=all")]
	names += git_lines(root, "log", "--since=8.hours", "--name-only", "--pretty=format:")
	return sorted({name.replace("\\", "/") for name in names if name.strip()})


def rendered_tools(rows: Sequence[Dict[str, Any]]) -> Tuple[Set[str], bool]:
	"""The Agent Tools names called this session (without the mcp prefix) and whether a render command ran in a shell."""
	names: Set[str] = set()
	command_ran = False
	for row in rows:
		message = row.get("message")
		parts = message.get("content") if isinstance(message, dict) else None
		for part in parts if isinstance(parts, list) else []:
			if not isinstance(part, dict) or part.get("type") != "tool_use":
				continue
			name = str(part.get("name") or "")
			arguments: Dict[str, Any] = part["input"] if isinstance(part.get("input"), dict) else {}
			if name.endswith("hoi4_map_inspect") and not any(arguments.get(key) for key in ("layer", "area", "tile")):
				continue
			names.add(name.rsplit("__", 1)[-1])
			command = str(arguments.get("command") or "")
			if RENDER_COMMAND.search(command) and not STYLE_PREVIEW_COMMAND.search(command):
				command_ran = True
	return names, command_ran


def unrendered_visual_work(root: Path, rows: Sequence[Dict[str, Any]], answer: str) -> Optional[str]:
	"""A held-message line when the answer or the completion report calls visual work ready and no matching render ran."""
	texts = [answer] + report_texts(root)
	if not any(visual_ready_claims(text) for text in texts):
		return None
	changed = changed_files(root)
	names, command_ran = rendered_tools(rows)
	for folder, label, tools, advice in VISUAL_KINDS:
		if any(name.startswith(folder) for name in changed) and not command_ran and not names.intersection(tools):
			return f"{label} (`{folder}`) changed and no render of it ran this session. Run {advice}"
	return None


# A design choice put to the user in words only. The owner of a mod was asked "Is that OK?" about an art style the agent had only described.
CHOICE_QUESTION = re.compile(r"(which (one|style|look|layout|option|colou?r|design|of)|is (that|this|it) (ok|okay|fine|good)|do you (prefer|like|want)|"
	r"would you (prefer|like)|pick one|what do you think|(ok|okay|good|fine) with (you|this|that))[^.!?]*\?", re.I)
DESIGN_WORD = re.compile(r"\b(style|look|layout|colou?rs?|palette|flag|map|design|art|window|interface|focus tree|portraits?|icons?|theme)\b", re.I)
IMAGE_CALL = re.compile(r"image|imagegen|render|preview[/\\]|prototype\.py|\.(png|jpe?g|dds)\b", re.I)


def design_question_in_words(rows: Sequence[Dict[str, Any]], answer: str) -> Optional[str]:
	"""The question when the answer asks the user to choose or approve a look and this session produced no image or render."""
	match = CHOICE_QUESTION.search(answer[-1500:])
	if not match or not DESIGN_WORD.search(answer[-1500:]):
		return None
	for row in rows:
		message = row.get("message")
		parts = message.get("content") if isinstance(message, dict) else None
		for part in parts if isinstance(parts, list) else []:
			if isinstance(part, dict) and part.get("type") == "tool_use":
				arguments: Dict[str, Any] = part["input"] if isinstance(part.get("input"), dict) else {}
				if IMAGE_CALL.search(str(part.get("name") or "")) or IMAGE_CALL.search(
						str(arguments.get("command") or "") + str(arguments.get("file_path") or "")):
					return None
	return match.group(0).strip()[-120:]


def ready_with_known_faults(root: Path, answer: str, reports: bool = True) -> Optional[str]:
	"""A line of the answer or the completion report that lists known unresolved faults while it also says ready or done."""
	texts = [answer] + (report_texts(root) if reports else [])
	for text in texts:
		if not (claims_ready(text) or re.search(r"\b(done|finished|complete[d]?)\b", text, re.I)):
			continue
		for line in text.splitlines():
			if KNOWN_FAULTS.search(line) and not KNOWN_FAULTS_NEGATED.search(line):
				return line.strip()[:120]
	return None


def agent_tools_down_line(failure: str) -> str:
	return (f"HOI4 Agent Tools is not connected this session ({failure}). Tell the user in your first answer, suggest restarting "
		"the session or HOI4 Agentic Setup's repair, and report every check it would run (script validation, inspect, lint) as "
		"not run. A raw file read or a local check never replaces it and is never reported as that check passing.")


def running_helpers(payload: Dict[str, Any]) -> List[str]:
	"""The ids of the subagents this chat waits for. A server or a watcher in the background is not one of them."""
	tasks = payload.get("background_tasks")
	return sorted(str(task.get("id")) for task in tasks if isinstance(task, dict) and task.get("type") in ("subagent", "workflow")
		and task.get("status") in ("running", "pending")) if isinstance(tasks, list) else []


def hook_stop(root: Path, payload: Dict[str, Any]) -> int:
	"""Claude Code `Stop` hook: block with a reason while the gate fails, within the caps."""
	answer = stop_answer(root, payload)
	blocked = answer is not None and answer.get("decision") == "block"
	mod_plan.mark_turn(root, str(payload.get("session_id") or ""), "open" if blocked or running_helpers(payload) else "ended")
	if answer is not None:
		print(json.dumps(answer))
	return 0


def stop_answer(root: Path, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
	rows = transcript_rows(payload)
	failure = agent_tools_failure(rows)
	if failure and not payload.get("stop_hook_active") and not TOOLS_NAMED.search(last_assistant_text(rows)):
		# Once per stop: the answer never said the tools were missing, so the user would read unchecked work as checked.
		return {"decision": "block", "reason": "Your answer does not say that HOI4 Agent Tools is unavailable. "
			+ agent_tools_down_line(failure) + " Correct the answer now."}
	if gate_off():
		return None
	hits = [] if payload.get("stop_hook_active") else never_ask_hits(last_assistant_text(rows))
	if hits:
		# Once per stop, also at a checkpoint: the answer asks for something the kit says the agent decides or never asks.
		return {"decision": "block", "reason": "Your answer asks the user for " + " and ".join(hits) + ", which the kit "
			"never asks (hoi4-feature-planning, consultation-questions.md, Never ask). Decide it yourself, record it under "
			"`## Decided alone` with the reason, say the user can overrule it, and rewrite the answer without asking for approval. A checkpoint agreement and the recorded in-game testing question stay."}
	answer = last_assistant_text(rows)
	ledger, _ = load_ledger(root)
	# Another chat's build: this chat answers for its own words, not for that build's report and files.
	elsewhere = builds_elsewhere(root, ledger, payload)
	unrendered = None if (payload.get("stop_hook_active") or elsewhere) else unrendered_visual_work(root, rows, answer)
	if unrendered:
		# Once per stop: visual work called ready that this session never rendered is checked by the user's eyes, not the agent's.
		return {"decision": "block", "reason": "Your answer or the completion report calls visual work ready, but " + unrendered
			+ ". Render what you changed, look at the result beside the base game or the reference, fix what is plainly wrong "
			"(misaligned, clipped or unreadable text, dead buttons, stale layers, poor contrast), then answer. Ask the user only for "
			"taste and decisions, never to find faults you can see."}
	asked = None if payload.get("stop_hook_active") else design_question_in_words(rows, answer)
	if asked:
		# Once per stop: a design question in words only makes the user imagine the options the agent could have shown.
		return {"decision": "block", "reason": f"Your answer asks the user to choose or approve a look (\"{asked}\") but this "
			"session produced no picture or render of the options. Render two to four options first (hoi4_gui_render, the map render, "
			"hoi4-imagegen samples at small size, or the prototype pages and preview gallery), show them side by side, each labelled, "
			"with your recommendation, then ask."}
	faults = None if payload.get("stop_hook_active") else ready_with_known_faults(root, answer, not elsewhere)
	if faults:
		# Once per stop: a known fault listed beside "ready" is handed to the user as finished work.
		return {"decision": "block", "reason": f"Your answer or the completion report says ready or done and also lists known "
			f"unresolved faults (\"{faults}\"). State what is finished and what is not, without the word \"ready\", and keep fixing "
			"what is yours to fix before you hand it over."}
	if not (root / LEDGER).is_file():
		return None
	claims = [] if payload.get("stop_hook_active") else unbacked_load_claims(root, answer, not elsewhere)
	if claims:
		# Once per stop: a user's "it works" or an agent's guess must never read as a load this run recorded.
		return {"decision": "block", "reason": "Your answer or the completion report says the mod was loaded or seen in "
			f"the game (\"{claims[0]}\"), but this run holds no clean game-load record (`{game_load.RECORD.as_posix()}`). Write "
			"\"Not loaded in the game by me\" instead, keep a user's report as the user's words (\"you said it works so far\"), and "
			"give the manual check of `hoi4-live-playtest`."}
	waiting = ledger.get("awaiting_user") if ledger and not elsewhere else None
	if ledger is not None and (waiting or elsewhere):
		return unseen_question(rows, waiting) if waiting and not payload.get("stop_hook_active") else None
	state = load_state(root)
	if ledger is not None and ledger.get("state") != "planning" and not payload.get("stop_hook_active") 			and claims_ready(last_assistant_text(rows)) and not stamp_fresh(root, state):
		# Once per stop: the answer calls the build ready but `gate --ready` has not passed on the current files.
		return {"decision": "block", "reason": "Your answer tells the user the build is ready, but `python -B .tools/check.py "
			"gate --ready` has not exited 0 on the current ledger and files. Run it now. If it lists problems, fix them and say what "
			"is open instead of calling the build ready."}
	sessions = state.setdefault("sessions", {})
	session = str(payload.get("session_id") or "unknown")
	record = sessions.setdefault(session, {"blocks": 0, "idle": 0, "mark": ""})
	gate = evaluate(root, state)
	if gate.active and not gate.problems and gate.ledger is not None and gate.ledger.get("state") == "building":
		missing = stamp_problem(root, state)
		if missing:
			gate = Gate(True, [missing], gate.notes, gate.ledger)
	if not gate.active or not gate.problems:
		record.update(blocks=0, idle=0)
		save_state(root, state, "checks", session=session)
		return None
	if running_helpers(payload):
		return while_helpers_work(root, state, session, running_helpers(payload), not_begun(root, gate.ledger) if gate.ledger else [])
	return keep_building(root, state, session, gate)


def while_helpers_work(root: Path, state: Dict[str, Any], session: str, helpers: List[str], waiting: Sequence[str] = ()) -> Optional[Dict[str, Any]]:
	"""One reminder for each new helper and each feature that became possible, then the chat may rest: the end of a helper wakes it by itself. An agent that was not allowed to
	rest invented loops that only slept."""
	record = state["sessions"][session]
	new = set(helpers) - set(record.get("helpers") or []) or set(waiting) - set(record.get("offered") or [])
	record["helpers"], record["offered"] = helpers, sorted(waiting)
	save_state(root, state, "checks", session=session)
	if not new:
		return None
	if waiting:
		names = ", ".join(f"`{name}`" for name in waiting[:4])
		return {"decision": "block", "reason": f"{len(helpers)} helper(s) are still working, and nobody builds these yet: {names}. Start them now, in "
			"files of their own: two or three with a helper each, one yourself. They need no accepted neighbour, only its names and ids. What "
			"waits for pictures alone gets pictures of the base game first. Then show the user what is finished. Do not poll or wait."}
	return {"decision": "block", "reason": f"{len(helpers)} helper(s) are still working. If a piece of the plan is left that touches none of "
		"their files, build it now. Leaders, spirits, the focus tree, decisions, events, the window and the code of the mechanic need no "
		"new state or province. While a map call runs, only `map/`, `history/states/`, `localisation/`, `common/bookmarks/`, `common/terrain/`, "
		"`common/buildings/` and `descriptor.mod` stay untouched: write the texts right after its report. If nothing is left, end your turn: "
		"their reports wake you by themselves. Do not poll, do not start a loop that waits, and do not write that you are waiting."}


def keep_building(root: Path, state: Dict[str, Any], session: str, gate: Gate) -> Dict[str, Any]:
	"""Block the stop with the open features, within the caps."""
	record = state["sessions"][session]
	total, idle_limit = gate_limits(gate.ledger)
	mark = fingerprint(root)
	record["idle"] = int(record.get("idle", 0)) + 1 if mark == record.get("mark") else 0
	record["mark"] = mark
	blocks = int(record.get("blocks", 0))
	if blocks >= total or record["idle"] >= idle_limit:
		why = f"{blocks} blocks this session" if blocks >= total else f"{record['idle']} blocks in a row with no change to the ledger or the files"
		save_state(root, state, "checks", session=session)
		return {"systemMessage": f"Mod completion gate: let the stop through after {why}; {len(gate.problems)} "
			"problem(s) remain. Run `python -B .tools/check.py gate` for the list and report them."}
	record["blocks"] = blocks + 1
	save_state(root, state, "checks", session=session)
	return {"decision": "block", "reason": block_reason(gate, blocks + 1, total)}


def learn_digest(root: Path) -> str:
	"""What `learn.py` carries into a session (its weekly curate, then the digest); a failure is one warning line, never an error."""
	script = root / ".tools" / "learn" / "learn.py"
	if not script.is_file():
		return ""
	lines: List[str] = []
	for command in ("curate", "digest"):
		try:
			done = subprocess.run([sys.executable, "-B", str(script), "--root", str(root), command], cwd=root, capture_output=True,
				text=True, encoding="utf-8", errors="replace", timeout=LEARN_TIMEOUT)
		except (OSError, subprocess.SubprocessError) as error:
			return f"learn: could not run, so learned preferences and lessons were not loaded ({type(error).__name__})"
		if done.returncode != 0:
			tail = [line for line in (done.stderr + done.stdout).splitlines() if line.strip()][-1:]
			return f"learn: `learn.py {command}` exited {done.returncode}, so learned preferences and lessons were not loaded {' '.join(tail)}".strip()
		lines += done.stdout.splitlines()
	return "\n".join(lines).strip()


def print_learned(root: Path) -> None:
	digest = learn_digest(root)
	if digest:
		print(digest)


# Outdated tools (17 Dec 2026): an old global Agent Tools first on PATH, and a default Python without the kit's packages,
# went unnoticed for a week. The doctor asks the running server; the session-start line reads files only.
AGENT_TOOLS_PACKAGE = "hoi4-agent-tools"
AGENT_TOOLS_FIX = "python -I .tools/mcp/bootstrap_hoi4_agent_tools.py"


def agent_tools_pin(repo_root: Path) -> Optional[str]:
	"""The Agent Tools version this kit pins (`PACKAGE_VERSION` in the bootstrap), or None."""
	try:
		text = (repo_root / ".tools/mcp/bootstrap_hoi4_agent_tools.py").read_text(encoding="utf-8")
	except OSError:
		return None
	match = re.search(r'^PACKAGE_VERSION = "([0-9][^"]*)"', text, re.M)
	return match.group(1) if match else None


def agent_tools_command(repo_root: Path) -> Optional[str]:
	"""The command `.mcp.json` starts for `hoi4_agent_tools`, or None."""
	try:
		servers = json.loads((repo_root / ".mcp.json").read_text(encoding="utf-8")).get("mcpServers", {})
		return str(servers["hoi4_agent_tools"]["command"])
	except (OSError, ValueError, KeyError, TypeError, AttributeError):
		return None


def agent_tools_args(repo_root: Path) -> List[str]:
	"""The arguments `.mcp.json` passes to the `hoi4_agent_tools` command. HOI4 Agentic Setup registers the server as
	`node <entry script>`, so the command alone is a bare `node` that waits on its input and never answers."""
	try:
		servers = json.loads((repo_root / ".mcp.json").read_text(encoding="utf-8")).get("mcpServers", {})
		args = servers["hoi4_agent_tools"].get("args") or []
	except (OSError, ValueError, KeyError, TypeError, AttributeError):
		return []
	return [str(arg) for arg in args] if isinstance(args, list) else []


def installed_package_version(found: str) -> Optional[str]:
	"""Offline and fast: the version of the npm package a resolved command starts (the Windows shim folder's
	node_modules, or the package that a symlinked command points into)."""
	shim = Path(found)
	candidates = [shim.parent / "node_modules" / AGENT_TOOLS_PACKAGE, shim.resolve().parent]
	for start in candidates:
		for folder in (start, *start.parents):
			manifest = folder / "package.json"
			if not manifest.is_file():
				continue
			try:
				data = json.loads(manifest.read_text(encoding="utf-8"))
			except (OSError, ValueError):
				continue
			if data.get("name") == AGENT_TOOLS_PACKAGE:
				return str(data.get("version") or "") or None
	return None


def served_version(found: str, repo_root: Path, timeout: float = 15, args: Sequence[str] = ()) -> Optional[str]:
	"""Start the server the way a client does (its command with its `.mcp.json` arguments), send `initialize` and return
	the version it answers itself. A server that does not answer within `timeout` seconds counts as unknown."""
	hello = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18",
		"capabilities": {}, "clientInfo": {"name": "check-doctor", "version": "1"}}}) + "\n"
	environment = {**os.environ, "HOI4_AGENT_TOOLS_PROFILES": "all"}
	try:
		process = subprocess.Popen([found, *args], cwd=repo_root, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
			stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
	except OSError:
		return None
	try:
		assert process.stdin is not None and process.stdout is not None
		process.stdin.write(hello)
		process.stdin.flush()
		answer: List[str] = []
		stdout = process.stdout

		def read_one() -> None:
			answer.append(stdout.readline())

		reader = threading.Thread(target=read_one, daemon=True)
		reader.start()
		reader.join(timeout)
		for line in answer:
			try:
				info = (json.loads(line).get("result") or {}).get("serverInfo") or {}
			except (ValueError, AttributeError):
				continue
			if info.get("version"):
				return str(info["version"])
		return None
	finally:
		process.kill()


def version_older(found: str, wanted: str) -> bool:
	def numbers(text: str) -> List[int]:
		return [int(part) for part in re.findall(r"\d+", text)[:3]]

	return numbers(found) < numbers(wanted)


def doctor_modules() -> Sequence[Tuple[str, str, str]]:
	from lib.doctor import PYTHON_MODULES
	return PYTHON_MODULES


def agent_tools_version_item(repo_root: Path, start_server: bool = True) -> Any:
	"""Check the HOI4 Agent Tools that `.mcp.json` really starts: the command resolves on PATH, and the version it
	answers itself (or, without `start_server`, the installed package's version) is the kit's pin. An older copy first
	on PATH is the usual cause of a difference."""
	from lib.doctor import Item  # lib is on the path when check.py runs this
	command = agent_tools_command(repo_root)
	if command is None:
		return Item("HOI4 Agent Tools version", False, False, "no hoi4_agent_tools server in .mcp.json (changed-file script validation)",
			f"install it with HOI4 Agentic Setup or `{AGENT_TOOLS_FIX}`")
	found = shutil.which(command) or (command if Path(command).is_file() else None)
	if found is None:
		return Item("HOI4 Agent Tools version", False, False, f"`{command}` not found (changed-file script validation)",
			f"install it with HOI4 Agentic Setup or `{AGENT_TOOLS_FIX}`")
	pin = agent_tools_pin(repo_root)
	args = agent_tools_args(repo_root)
	# With `node <entry script>`, the package is the one the script lies in, not one beside node.
	script = next((arg for arg in args if Path(arg).is_file()), None)
	version = ((served_version(found, repo_root, args=args) if start_server else None)
		or (installed_package_version(script) if script else None) or installed_package_version(found))
	if pin and version and version != pin:
		return Item("HOI4 Agent Tools version", False, False, f"{found} answers {version}, this kit pins {pin}" + (
			" (an older copy comes first on PATH, or the install is old)" if version_older(version, pin) else ""),
			f"`{AGENT_TOOLS_FIX}`, then make sure its folder comes first on PATH (`where {command}` on Windows, "
			f"`command -v {command}` elsewhere, lists every copy) and start a new session")
	return Item("HOI4 Agent Tools version", True, False, f"{found} ({version or 'version unknown'})", "")


PIP_REQUIREMENTS = "python -m pip install -r .tools/requirements.txt"
PARENT_FILES = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".mcp.json")


def parent_instruction_files(repo_root: Path) -> List[str]:
	"""Instruction and MCP files in any folder above the mod. Coding clients such as Claude Code load the CLAUDE.md
	files and merge the .mcp.json of parent folders, so a mod inside another project gets that project's rules and
	servers mixed into its sessions (seen 18 Dec 2026: a test mod inside a tool's checkout read the tool's rules)."""
	found: List[str] = []
	for folder in repo_root.resolve().parents:
		found.extend(str(folder / name) for name in PARENT_FILES if (folder / name).is_file())
	return found


def session_line(repo_root: Path) -> Optional[str]:
	"""One line for the session-start hook when the tools are outdated, else None. Offline and without a delay: it
	reads the installed package and the Python modules, and starts nothing."""
	notes = []
	command = agent_tools_command(repo_root)
	found = command and (shutil.which(command) or (command if Path(command).is_file() else None))
	pin = agent_tools_pin(repo_root)
	if found and pin:
		version = installed_package_version(found)
		if version and version != pin:
			notes.append(f"HOI4 Agent Tools at {found} is {version}, this kit pins {pin} (fix: `{AGENT_TOOLS_FIX}`, "
				f"then put its folder first on PATH and start a new session)")
	missing = [package for module, package, _ in doctor_modules() if importlib.util.find_spec(module) is None]
	if missing:
		notes.append(f"the Python the hooks start ({sys.executable}) lacks {', '.join(missing)} (fix: `{PIP_REQUIREMENTS}` "
			"with that Python, or `python -B .tools/check.py setup`)")
	parents = parent_instruction_files(repo_root)
	mixed = ("Files of another project apply to this session: " + ", ".join(parents) + ". Their rules and servers are "
		"not this mod's. Tell the user once, follow this mod's CLAUDE.md where they differ, and suggest moving the mod "
		"to a folder of its own.") if parents else ""
	if not notes:
		return mixed or None
	return (mixed + " " if mixed else "") + ("Outdated tools: " + "; ".join(notes) + ". Tell the user once, name the version and the fix, and work on "
		"with what runs: never fake what a missing tool would do and never ask again.")


def agent_tools_warning(root: Path) -> Optional[str]:
	"""One line when `.mcp.json` registers HOI4 Agent Tools but its command is not installed, else None.

	Without the server an agent loses lookups and validation and may fall back to reading raw files without saying so.
	"""
	try:
		servers = json.loads((root / ".mcp.json").read_text(encoding="utf-8")).get("mcpServers", {})
		command = str(servers["hoi4_agent_tools"]["command"])
	except (OSError, ValueError, KeyError, TypeError, AttributeError):
		return None
	if shutil.which(command) or Path(command).is_file():
		return None
	return (f"HOI4 Agent Tools is registered in .mcp.json but `{command}` is not installed, so its lookups and validation "
		"are unavailable this session. Tell the user before working without it, mark every check it would have run as "
		"unavailable, and suggest HOI4 Agentic Setup's repair or `python .tools/mcp/bootstrap_hoi4_agent_tools.py`.")


def hook_session_start(root: Path, payload: Optional[Dict[str, Any]] = None) -> int:
	"""Claude Code `SessionStart` hook: a missing Agent Tools install, the session-start routine, then the learned digest."""
	warning = agent_tools_warning(root)
	if not warning:
		try:  # outdated tools: one offline line, nothing started (lib is on the path when check.py runs the hook)
			warning = session_line(root)
		except ImportError:  # pragma: no cover - a test that loads this module alone
			warning = None
	if warning:
		print(warning)
	if gate_off():
		return 0
	ledger, error = load_ledger(root)
	if error:
		print(f"Mod ledger: {error}. Fix it before building.")
	elif ledger is not None and builds_elsewhere(root, ledger, payload):
		print(mod_plan.other_chat_line(root, ledger))
	elif ledger is not None:
		print(summary(ledger))
		level, origin = mod_plan.resolve_level(ledger, load_state(root))
		print(mod_plan.level_line(level, origin))
	print_learned(root)
	return 0


def archive(root: Path) -> int:
	"""Move a finished ledger, its progress log and its planning files to `docs/mod/history/<date>-<slug>/`, so the next big request starts clean."""
	ledger, error = load_ledger(root)
	if error or ledger is None:
		print(error or f"{LEDGER.as_posix()} does not exist; nothing to archive")
		return 2
	if ledger.get("state") != "complete":
		print(f"gate: the ledger's state is `{ledger.get('state')}`; only a `complete` ledger is archived")
		return 1
	scope = ledger.get("scope")
	slug = str(scope.get("request") if isinstance(scope, dict) and scope.get("request") else ledger.get("mod") or "mod")
	slug = re.sub(r"[^a-z0-9_-]+", "-", slug.lower()).strip("-") or "mod"
	target = root / HISTORY / f"{datetime.now(timezone.utc):%Y%m%d}-{slug}"
	count = 1
	while target.exists():
		count += 1
		target = root / HISTORY / f"{datetime.now(timezone.utc):%Y%m%d}-{slug}-{count}"
	target.mkdir(parents=True)
	mod_plan.set_builder(root, "")

	def next_request(chats: Dict[str, Any]) -> None:
		chats["request_from"] = chats.pop("finished", None) or now()

	mod_plan.change_chats(root, next_request)
	planned = (mod_plan.RESEARCH, mod_plan.DIRECTIONS, mod_plan.VISION) if isinstance(ledger.get("planning"), dict) else ()
	for source in (root / name for name in (LEDGER, PROGRESS, LOCK, *planned)):
		if source.is_file():
			source.replace(target / source.name)
	print(f"gate: archived the finished ledger to {target.relative_to(root).as_posix()}/")
	return 0


def routing_wanted(ledger: Optional[Ledger]) -> bool:
	"""The routing line applies while no build is under way: no ledger, or a finished one."""
	return ledger is None or ledger.get("state") == "complete"


def builds_elsewhere(root: Path, ledger: Optional[Ledger], payload: Optional[Dict[str, Any]]) -> bool:
	"""True when the mod is being planned or built in another chat than the one this hook runs for."""
	return ledger is not None and mod_plan.other_chat(root, str((payload or {}).get("session_id") or ""))


def take_over(root: Path) -> int:
	"""`--take-over`: this chat continues the build another chat started, with its open question."""
	ledger, error = load_ledger(root)
	if error or ledger is None:
		print(error or f"{LEDGER.as_posix()} does not exist; there is no build to continue")
		return 2
	if not mod_plan.chat_id():
		print("gate: this command got no chat id, so no chat is held back any more")
	mod_plan.set_builder(root, mod_plan.chat_id())
	print("gate: this chat builds the mod now")
	print(summary(ledger))
	waiting = ledger.pop("awaiting_user", None)
	if waiting is not None:
		save_ledger(root, ledger)  # the message that led here answers or continues, as a message in the first chat would
	level, origin = mod_plan.resolve_level(ledger, load_state(root))
	print(mod_plan.level_line(level, origin))
	found = mod_plan.unanswered_checkpoint(root, ledger)
	if found:
		if found["reply"]:
			print(f"The user's first message since the `{found['name']}` stop: \"{found['reply']}\"")
		print(f"First, if that or a later message of the user answers the open question, record it: `python -B .tools/check.py plan "
			f"--checkpoint {found['name']} --user-said \"<their exact words>\"`. If none does, ask that question again before you build.")
	return 0


def prompt_hints(root: Path, ledger: Optional[Ledger], error: Optional[str], text: str) -> None:
	"""The lines that size a message, or name the record it may need, before work on it starts."""
	if gate_off():
		return
	if routing_wanted(ledger) and not error:
		print(ROUTING_HINT)
	if text and ledger is not None and not error and ledger.get("state") in ("building", "complete", "paused"):
		print(FEEDBACK_HINT)
	if text and CORRECTION.search(text) and (root / LEARN_SCRIPT).is_file():
		print(CORRECTION_HINT)
	stated = mod_plan.detect_level(text) if text else None
	if stated:
		print(f"The user may have stated an autonomy level ({stated}). If they did, record it with `python -B .tools/check.py "
			f"plan --autonomy {stated} --user-said \"<their exact words>\"` (add `--everywhere` when they mean every mod), say "
			"so in one line, and follow it from now on.")


def hook_prompt(root: Path, payload: Optional[Dict[str, Any]] = None) -> int:
	"""Claude Code `UserPromptSubmit` hook: a user message answers a waiting question and resets the Stop hook's counters.

	While no build is active it also prints the one-line size rule, so every message is sized before work starts."""
	failure = agent_tools_failure(transcript_rows(payload or {}))
	if failure:
		print(agent_tools_down_line(failure))
	ledger, error = load_ledger(root)
	sent = str((payload or {}).get("prompt") or "").strip()
	text = mod_plan.user_text(sent)
	chat = str((payload or {}).get("session_id") or "")
	if sent and not text:
		return 0  # a message the client or another session sent is never the user's answer
	if ledger is not None and not error and builds_elsewhere(root, ledger, payload):
		if text and not gate_off():
			mod_plan.record_prompt(root, text, chat)
			print(mod_plan.other_chat_line(root, ledger))
		return 0
	mod_plan.mark_turn(root, chat, "open")
	prompt_hints(root, ledger, error, text)
	if ledger is None or ledger.get("state") == "planning":
		if text and not gate_off():
			# Decisions in the planning round quote the user, so their messages are recorded before a ledger exists.
			mod_plan.record_prompt(root, text, chat)
	if ledger is None:
		return 0
	if text and ledger.get("state") in ("building", "complete"):
		mod_plan.record_prompt(root, text, chat, finished=ledger.get("state") == "complete")  # before the question is cleared, so a failed write never loses the answer
	if ledger.pop("awaiting_user", None) is not None:
		save_ledger(root, ledger)
	state = load_state(root)
	sessions = state.get("sessions")
	if isinstance(sessions, dict) and sessions:
		for record in sessions.values():
			if isinstance(record, dict):
				record.update(blocks=0, idle=0)
		save_state(root, state, "sessions")
	return 0


def set_state(root: Path, action: str, value: Optional[str]) -> int:
	"""`--wait`, `--pause` and `--resume`: change only the ledger's control fields."""
	ledger, error = load_ledger(root)
	if error or ledger is None:
		print(error or f"{LEDGER.as_posix()} does not exist; nothing to change")
		return 2
	if action == "wait":
		if mod_plan.planning_of(ledger).get("tier") != "legacy" and mod_plan.resolve_level(ledger, load_state(root))[0] == "checkpoints":
			for name in mod_plan.CHECKPOINTS[:2]:
				if not mod_plan.checkpoint_entry(ledger, name).get("stop"):
					print(f"gate: refused, nothing changed. The `{name}` checkpoint has no recorded stop, so this wait would end the turn unrecorded. "
						f"Run `python -B .tools/check.py plan --checkpoint {name} --shown \"<what you showed>\"` instead (it records the stop and the wait), then end the turn.")
					return 1
		mod_plan.claim_build(root)
		ledger["awaiting_user"] = {"question": value or "", "since": now()}
		message = ("the stop is recorded. The user does not see this command: your last message has to hold the whole question, with every option, "
			"the pictures as links and your suggestion. Send it, then end the turn. The user's next message clears the wait")
	elif action == "pause":
		ledger.update(state="paused", pause_reason=value or "the user asked to stop", paused_at=now())
		message = "paused; the gate stays open until `python -B .tools/check.py gate --resume`"
	else:
		ledger["state"] = "building"
		for stale in ("pause_reason", "paused_at", "awaiting_user"):
			ledger.pop(stale, None)
		message = "building; the gate is active"
		mod_plan.set_builder(root, mod_plan.chat_id())
	save_ledger(root, ledger)
	print(f"{LEDGER.as_posix()}: {message}")
	return 0


def ready(root: Path) -> int:
	"""Exit 0 only when the build may be called ready to play or review: no open row, no unmapped feedback, no open fault."""
	ledger, error = load_ledger(root)
	if error or ledger is None:
		print(f"ready: {error or 'no ' + LEDGER.as_posix()}")
		return 2
	rows = features_of(ledger)
	problems = [f"feature `{row.get('id')}` is open: passes is false and no recorded blocker"
		for row in rows if row.get("passes") is not True and not row.get("blocker")]
	passed = {str(row.get("id")) for row in rows if row.get("passes") is True}
	for row in rows:
		if row.get("passes") is True:
			problems += [f"{row.get('id')}: {issue}" for issue in pass_problems(root, row, passed)]
	problems += feedback_problems(ledger) + fault_problems(ledger)
	if ledger.get("state") == "building":
		gate = evaluate(root, load_state(root))
		# The `release` checkpoint is the stop made after the build is ready, so `--ready` does not wait for its reply.
		problems += [problem for problem in gate.problems if problem not in problems and not problem.startswith("checkpoint `release`")]
	state = load_state(root)
	if problems:
		state.pop("ready", None)
	else:
		state["ready"] = {"mark": content_mark(root), "at": now()}
	save_state(root, state, "ready")
	for problem in problems:
		print(f"ready: {problem}")
	print(f"ready: NOT ready, {len(problems)} problem(s); fix them first and never list them beside an invitation to test"
		if problems else "ready: no open row, no unmapped feedback, no open fault")
	return 1 if problems else 0


def report(root: Path) -> int:
	state = load_state(root)
	gate = evaluate(root, state)
	if gate.ledger is None and not gate.problems:
		print(f"gate: no {LEDGER.as_posix()}, so there is no whole-mod build to check")
		return 0
	if gate.active and not gate.problems and gate.ledger is not None and gate.ledger.get("state") == "building":
		missing = stamp_problem(root, state)
		if missing:
			gate = Gate(True, [missing], gate.notes, gate.ledger)
	if gate.active:
		save_state(root, state, "checks")
	for problem in gate.problems:
		print(f"gate: {problem}")
	for note in gate.notes:
		print(f"gate: note: {note}")
	if gate.ledger is not None:
		print(summary(gate.ledger))
	if gate.ledger is None:
		return 2
	if not gate.active:
		return 0
	clean = "the checks are clean"
	if any("could not run" in note for note in gate.notes):
		clean = "the checks that ran found no errors; the ones noted above did not run"
	elif any("own files" in note for note in gate.notes):
		clean = "the checks found no errors in the mod; the errors in the kit's own files are noted above"
	print(f"gate: {len(gate.problems)} problem(s)" if gate.problems else f"gate: every feature passed with evidence and {clean}")
	return 1 if gate.problems else 0


def read_payload() -> Dict[str, Any]:
	try:
		payload = json.loads(sys.stdin.read() or "{}")
	except ValueError:
		return {}
	return payload if isinstance(payload, dict) else {}


def main(argv: Optional[Sequence[str]] = None, root: Path = REPO_ROOT) -> int:
	parser = argparse.ArgumentParser(prog="check.py gate", description=(__doc__ or "").split("\n\n")[0])
	group = parser.add_mutually_exclusive_group()
	group.add_argument("--next", action="store_true", help="print the session-start routine and the next feature")
	group.add_argument("--wait", metavar="QUESTION", help="record that the agent is waiting for the user's answer")
	group.add_argument("--pause", metavar="REASON", help="record the user's stop; the gate stays open until --resume")
	group.add_argument("--resume", action="store_true", help="make the gate active again after --pause")
	group.add_argument("--take-over", action="store_true", help="continue in this chat the build another chat started")
	group.add_argument("--archive", action="store_true", help="move a complete ledger and its progress log to docs/mod/history/")
	group.add_argument("--amend", metavar="TARGET", help="ask the user to change the agreed plan for a feature id or `scope`; with --approve, record their yes")
	group.add_argument("--ready", action="store_true", help="exit 0 only when the build may be called ready to play or review")
	group.add_argument("--hook", choices=("stop", "session-start", "prompt"), help="Claude Code hook adapter (reads the hook JSON)")
	parser.add_argument("--reason", default="", help="with --amend: why the agreed text has to change")
	parser.add_argument("--approve", action="store_true", help="with --amend: record that the user agreed")
	parser.add_argument("--user-said", default="", help="with --amend --approve: the user's own words that agree")
	arguments = parser.parse_args(argv)
	if arguments.hook == "stop":
		return hook_stop(root, read_payload())
	if arguments.hook == "session-start":
		return hook_session_start(root, read_payload())
	if arguments.hook == "prompt":
		return hook_prompt(root, read_payload())
	if arguments.next:
		ledger, error = load_ledger(root)
		print(error or (summary(ledger) if ledger is not None else f"gate: no {LEDGER.as_posix()}"))
		print_learned(root)
		return 2 if error else 0
	if arguments.take_over:
		return take_over(root)
	if (arguments.wait is not None or arguments.amend is not None or arguments.pause is not None or arguments.resume) and mod_plan.refuse_other_chat(root, "gate"):
		return 1
	if arguments.wait is not None:
		return set_state(root, "wait", arguments.wait)
	if arguments.pause is not None:
		return set_state(root, "pause", arguments.pause)
	if arguments.resume:
		return set_state(root, "resume", None)
	if arguments.ready:
		return ready(root)
	if arguments.archive:
		return archive(root)
	if arguments.amend is not None:
		return amend(root, arguments.amend, arguments.reason, arguments.approve, arguments.user_said)
	return report(root)


if __name__ == "__main__":
	raise SystemExit(main())
