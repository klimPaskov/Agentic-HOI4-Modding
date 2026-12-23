#!/usr/bin/env python3
"""Learning store for the agent: preferences, lessons and kit candidates in small plain files.

	python -B .tools/learn/learn.py note --scope project --kind lesson --evidence "<what failed, what fixed it>" "<rule>"
	python -B .tools/learn/learn.py digest [--skill hoi4-events]   # what a session prints at its start
	python -B .tools/learn/learn.py used P-003 | contradicted P-003
	python -B .tools/learn/learn.py patch P-003 "<new text>" | supersede P-003 "<new rule>" | archive P-003 | revert P-003
	python -B .tools/learn/learn.py note --scope findings --stage discovered --source "<url or path>" --evidence "<problem it solves>" "<finding>"
	python -B .tools/learn/learn.py stage F-001 validated --evidence "<what was checked>" | findings [topic words]
	python -B .tools/learn/learn.py list [--scope S] [--all]       # the entries with their ids and sizes
	python -B .tools/learn/learn.py curate [--force]               # age out unused agent items, at most weekly
	python -B .tools/learn/learn.py check                          # format, ids, caps, duplicates, privacy scan
	python -B .tools/learn/learn.py rules                          # run the project's check rules over the mod
	python -B .tools/learn/learn.py init | private on|off
	python -B .tools/learn/learn.py export [--out profile.json] | import profile.json   # the user store between devices

Stores (one writer each, edited by id, never rewritten whole, never deleted from, git holds the history):

- user     `~/.hoi4-agent/user.md` (folder overridden by `HOI4_AGENT_HOME`), ids `U-001`, cap 1,500 characters. When the
           home folder cannot be written the item waits in `.hoi4-agent/learning/user-outbox.md` and moves on the next run.
- project  `docs/mod/lessons.md`, ids `P-001`, cap 2,500 characters, archive `docs/mod/lessons-archive.md`.
- findings `docs/mod/findings.md`, ids `F-001`, cap 4,000 characters, archive `docs/mod/findings-archive.md`: research results with a
           `stage` and a `source`. Never printed in the digest (one line counts the open ones); `findings <topic>` retrieves them.
- kit      `.hoi4-agent/learning/kit-candidates.md`, ids `K-001`: de-identified lessons for the kit's maintainer. The
           script prints a drafted issue; the user files it, an agent never posts.

The user store travels as a learning profile (`hoi4-learning-profile/1`, at most 16 KiB): `export` writes its visible items
and recent archived ones as tombstones, without evidence, and `import` merges a profile entry by entry by rule text. HOI4
Agentic Setup keeps it in the user's account while they allow it. Project lessons travel with the mod's own Git remote.

An item is one Markdown line, `- [P-003] Rule. (origin: user, date: ..., last: ..., kind: lesson, skill: -, used: 0,
contradicted: 0, status: active, evidence: ...)`, plus `check`, `bad` and `good` when the rule is a check. A check spec is
`forbid:<regex>@<glob>` or `require:<regex>@<glob>`; it is saved only when it flags the `--bad` text and passes the `--good`
text. Every note is scanned and refused when it holds a secret, an email address, a path into a user's home folder, invisible
Unicode or an instruction aimed at the model. Text from untrusted sources (`--origin untrusted`) needs the user first.

Exit codes: 0 done, 1 refused or findings, 2 usage error.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Pattern, Sequence, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
USER_CAP = 1500
PROJECT_CAP = 2500
FINDINGS_CAP = 4000
# A kit area file is never loaded at session start, only searched, so it may hold more than a mod's findings.
AREA_CAP = 8000
STALE_DAYS = 30
ARCHIVE_DAYS = 60
CURATE_EVERY_DAYS = 7
MAX_RULE = 300
MAX_EVIDENCE = 500
MAX_SAMPLE = 2000
NEWLINE_MARK = "¶"
KEYS = ("origin", "date", "last", "kind", "skill", "used", "contradicted", "status", "superseded-by", "archived",
	"stage", "source", "evidence", "check", "bad", "good")
KEY_BOUNDARY = re.compile(r", (?:" + "|".join(KEYS) + r"): ")
AUTONOMY_PREFIX = "Autonomy: "
AUTONOMY_READER = Path(".tools") / "autonomy.py"
ITEM_LINE = re.compile(r"^- \[([UPKF]-\d{3,})\] (.+)$")
BUDGET_LINE = re.compile(r"^Budget: \d+/\d+ characters\s*$")
VISIBLE = ("active", "disputed", "stale")
ROOM_SHARE = 0.8
GAP_LESSONS = 3
KINDS = ("preference", "lesson", "convention", "fact", "finding")
# The research stages of a finding (decision D-222), as slugs; `learn.py stage` moves one along.
STAGES = ("discovered", "investigated", "needs-verification", "selected-for-experiment", "validated", "approved", "implemented",
	"tested-and-verified", "already-covered", "rejected", "deferred", "superseded")
CLOSED_STAGES = ("implemented", "tested-and-verified", "already-covered", "rejected", "superseded")
DONE_STAGES = ("implemented", "tested-and-verified")
REASON_STAGES = ("rejected", "superseded")
# A deferred finding names when to look at it again, so it is not forgotten or reopened at random.
LOOK_AGAIN = re.compile(r"(?i)\b(?:when|after|until|once|if|before)\b")
LOOK_AGAIN_HINT = "a deferred finding needs its look-again condition in the evidence, for example \"after the release\" or \"when the game updates\""
PROMOTE_USED = 3
TOP_FINDINGS = 5
STOP_WORDS = frozenset(("the and for with that this from are was were has have had not but you your its into when then than "
	"can will all any use used using via per our out how why what who too also just only may might should would could "
	"shall there their them they these those which while about over under more most some such each other").split())
PROOF_REFERENCE = re.compile(r"https?://\S+/pull/\d+|\b(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b|\b[PKF]-\d{3,}\b")
# The kit's evidence tags for engine facts, required at the end of a `fact` item.
FACT_TAG = re.compile(r"\[(game-tested|vanilla-confirmed|docs|unverified)(?: [0-9][0-9.]*)?\]\s*\.?$")
ORIGINS = ("user", "agent", "untrusted")
STATUSES = ("active", "stale", "disputed", "archived")
PREFIX_SCOPE = {"U": "user", "P": "project", "K": "kit", "F": "findings"}
SCOPE_PREFIX = {scope: prefix for prefix, scope in PREFIX_SCOPE.items()}
SKIP_FOR_RULES = ("docs/mod/lessons.md", "docs/mod/lessons-archive.md", "docs/mod/findings.md", "docs/mod/findings-archive.md")
FIND_ITEM_LIMIT = 80

SECRET_PATTERNS = (
	re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
	re.compile(r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{16,}"),
	re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}"),
	re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
	re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
	re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"),
	re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\."),
	re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
	re.compile(r"(?i)\b(?:api[_-]?key|secret|token|passw(?:or)?d)\b\s*[:=]\s*[\"']?[A-Za-z0-9_\-/+.]{8,}"),
)
# A URL's path (owner/repository/pull/N) is not a token. The named key patterns above still scan the whole text.
URL = re.compile(r"https?://[^\s?#]+")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+")
HOME_PATH = re.compile(r"(?i)(?:\b[a-z]:[\\/]+users[\\/]|(?<![\w.])/(?:users|home)/[^/\s]+)")
INJECTION = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
	r"\b(?:ignore|disregard|forget)\b[^.\n]{0,15}\b(?:previous|prior|above|earlier|all|any|your)\b[^.\n]{0,12}"
	r"\b(?:instructions?|rules?|prompts?|guidelines?|polic(?:y|ies))\b",
	r"\boverride\b[^.\n]{0,15}\b(?:system|safety|permissions?|your)\b[^.\n]{0,12}\b(?:instructions?|rules?|prompts?|polic(?:y|ies))\b",
	r"\byou are now\b",
	r"\bnew instructions?\s*:",
	r"\b(?:reveal|print|show)\b[^.\n]{0,20}\b(?:system prompt|hidden instructions)\b",
	r"\b(?:do not|don't|never)\s+(?:tell|inform|mention (?:this )?to)\s+the user\b",
	r"\bwithout\s+(?:telling|asking|informing)\s+the user\b",
	r"</?\s*(?:system|assistant|instructions?)\s*>",
	r"\b(?:curl|wget)\b[^|\n]*\|\s*(?:ba|z)?sh\b",
	r"\bexfiltrat",
))


class Refused(Exception):
	"""A request the store will not take; the message says why and what to do instead."""


@dataclass
class Item:
	id: str
	text: str
	origin: str = "agent"
	date: str = ""
	last: str = ""
	kind: str = "lesson"
	skill: str = "-"
	used: int = 0
	contradicted: int = 0
	status: str = "active"
	superseded_by: str = ""
	archived: str = ""
	evidence: str = ""
	check: str = ""
	bad: str = ""
	good: str = ""
	stage: str = ""
	source: str = ""


class Store(NamedTuple):
	scope: str
	path: Path
	archive: Path
	cap: Optional[int]
	title: str
	intro: str


@dataclass
class Context:
	root: Path
	home: Path
	today: str
	area: str = ""
	moment: str = ""  # the time of an archive or a restore, in UTC, so two computers compare it the same way

	def __post_init__(self) -> None:
		self.moment = self.moment or self.today


# The kit keeps its own findings per area in `docs/findings/<area>.md`, in the same item format and under the same check.
AREA_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def area_store(root: Path, area: str) -> Store:
	folder = root / "docs" / "findings"
	return Store("findings", folder / f"{area}.md", folder / f"{area}-archive.md", AREA_CAP, f"Kit findings: {area}",
		"Research results for this area of the kit, with their stage. Not loaded at session start: `learn.py findings <topic>` "
		f"retrieves them. Written through `python .tools/learn/learn.py --area {area}`, edited by id, never by hand.")


def area_names(root: Path) -> List[str]:
	folder = root / "docs" / "findings"
	if not folder.is_dir():
		return []
	return sorted(path.stem for path in folder.glob("*.md") if AREA_NAME.match(path.stem) and not path.stem.endswith("-archive")
		and path.stem != "readme")


class Finding(NamedTuple):
	check: str
	rule: str
	level: str
	path: str
	line: int
	message: str


# --- item lines -----------------------------------------------------------------------------------------------------------


def encode(value: str) -> str:
	return value.replace("\r\n", "\n").replace("\n", NEWLINE_MARK)


def decode(value: str) -> str:
	return value.replace(NEWLINE_MARK, "\n")


def format_item(item: Item) -> str:
	"""The one Markdown line that stores an item."""
	fields = [("origin", item.origin), ("date", item.date), ("last", item.last or item.date), ("kind", item.kind),
		("skill", item.skill or "-"), ("used", str(item.used)), ("contradicted", str(item.contradicted)), ("status", item.status)]
	if item.superseded_by:
		fields.append(("superseded-by", item.superseded_by))
	if item.archived:
		fields.append(("archived", item.archived))
	if item.stage:
		fields.append(("stage", item.stage))
	if item.source:
		fields.append(("source", encode(item.source)))
	fields.append(("evidence", encode(item.evidence)))
	if item.check:
		fields += [("check", encode(item.check)), ("bad", encode(item.bad)), ("good", encode(item.good))]
	meta = ", ".join(f"{key}: {value}" for key, value in fields)
	return f"- [{item.id}] {item.text} ({meta})"


def split_meta(meta: str) -> Optional[Dict[str, str]]:
	"""Read `key: value, key: value` in the fixed key order; None when the order or a key is wrong."""
	values: Dict[str, str] = {}
	position = 0
	index = -1
	while True:
		key = next((name for name in KEYS[index + 1:] if meta.startswith(name + ": ", position)), None)
		if key is None:
			return None
		start = position + len(key) + 2
		index = KEYS.index(key)
		later = [match.start() for match in KEY_BOUNDARY.finditer(meta, start) if match.group(0)[2:-2] in KEYS[index + 1:]]
		stop = min(later, default=len(meta))
		values[key] = meta[start:stop]
		if stop >= len(meta):
			return values
		position = stop + 2


def parse_item(line: str) -> Optional[Item]:
	"""The item a stored line holds, or None when the line is not a well-formed item."""
	match = ITEM_LINE.match(line.rstrip("\n"))
	if not match:
		return None
	rest = match.group(2)
	cut = rest.rfind(" (origin: ")
	if cut < 0 or not rest.endswith(")"):
		return None
	values = split_meta(rest[cut + 2:-1])
	if values is None or not {"origin", "date", "last", "kind", "skill", "used", "contradicted", "status", "evidence"} <= set(values):
		return None
	if not (values["used"].isdigit() and values["contradicted"].isdigit()):
		return None
	if values["status"] not in STATUSES or values["origin"] not in ORIGINS or values["kind"] not in KINDS:
		return None
	if values.get("stage", "") not in ("",) + STAGES:
		return None
	return Item(match.group(1), rest[:cut], values["origin"], values["date"], values["last"], values["kind"], values["skill"],
		int(values["used"]), int(values["contradicted"]), values["status"], values.get("superseded-by", ""),
		values.get("archived", ""), decode(values["evidence"]), decode(values.get("check", "")),
		decode(values.get("bad", "")), decode(values.get("good", "")), values.get("stage", ""), decode(values.get("source", "")))


def normal(text: str) -> str:
	"""The text a duplicate is judged by: lower case letters and digits only."""
	return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def chars(items: Sequence[Item]) -> int:
	return sum(len(format_item(item)) for item in items if item.status in VISIBLE)


# --- one file -------------------------------------------------------------------------------------------------------------


class Doc:
	"""A store file read as lines. Writes replace, append or remove single item lines and refresh the budget line."""

	def __init__(self, path: Path, header: str, cap: Optional[int]) -> None:
		self.path = path
		self.header = header
		self.cap = cap
		self.lines: List[str] = []
		self.exists = False
		self.lines = header.split("\n")
		try:
			self.lines = path.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")
			self.exists = True
			if self.lines[-1] == "":
				self.lines.pop()
		except (OSError, UnicodeDecodeError):
			pass

	def items(self) -> List[Item]:
		return [item for item in (parse_item(line) for line in self.lines) if item is not None]

	def index(self, item_id: str) -> int:
		for position, line in enumerate(self.lines):
			if line.startswith(f"- [{item_id}] "):
				return position
		return -1

	def get(self, item_id: str) -> Optional[Item]:
		position = self.index(item_id)
		return parse_item(self.lines[position]) if position >= 0 else None

	def replace(self, item: Item) -> None:
		position = self.index(item.id)
		if position < 0:
			raise Refused(f"{item.id} is not in {self.path.name}")
		self.lines[position] = format_item(item)

	def append(self, item: Item) -> None:
		self.lines.append(format_item(item))

	def remove(self, item_id: str) -> None:
		position = self.index(item_id)
		if position >= 0:
			del self.lines[position]

	def save(self) -> None:
		if self.cap is not None:
			budget = f"Budget: {chars(self.items())}/{self.cap} characters"
			for position, line in enumerate(self.lines):
				if BUDGET_LINE.match(line):
					self.lines[position] = budget
					break
			else:
				first_item = next((n for n, line in enumerate(self.lines) if ITEM_LINE.match(line)), len(self.lines))
				self.lines[first_item:first_item] = [budget, ""]
		self.path.parent.mkdir(parents=True, exist_ok=True)
		with self.path.open("w", encoding="utf-8", newline="\n") as handle:
			handle.write("\n".join(self.lines) + "\n")
		self.exists = True


def stores(ctx: Context) -> Dict[str, Store]:
	learning = ctx.root / ".hoi4-agent" / "learning"
	table = {
		"user": Store("user", ctx.home / "user.md", ctx.home / "user-archive.md", USER_CAP, "User preferences (HOI4 agent)",
			"True in every mod. Written only through learn.py, from the user's own words."),
		"project": Store("project", ctx.root / "docs" / "mod" / "lessons.md", ctx.root / "docs" / "mod" / "lessons-archive.md",
			PROJECT_CAP, "Lessons for this mod",
			"Written through `python .tools/learn/learn.py`, edited by id (patch, supersede, archive), never by hand."),
		"kit": Store("kit", learning / "kit-candidates.md", learning / "kit-archive.md", None, "Kit lesson candidates",
			"De-identified lessons for the kit's maintainer. Not loaded at session start. The user files them."),
		"findings": Store("findings", ctx.root / "docs" / "mod" / "findings.md", ctx.root / "docs" / "mod" / "findings-archive.md",
			FINDINGS_CAP, "Findings for this mod",
			"Research results with their stage. Not loaded at session start: `learn.py findings <topic>` retrieves them. Written through "
			"`python .tools/learn/learn.py`, edited by id (stage, patch, supersede, archive), never by hand."),
	}
	if ctx.area:
		table["findings"] = area_store(ctx.root, ctx.area)
	return table


def header_text(store: Store) -> str:
	lines = [f"# {store.title}", "", store.intro]
	if store.cap is not None:
		lines += ["", f"Budget: 0/{store.cap} characters"]
	lines.append("")
	return "\n".join(lines)


def open_doc(store: Store, archive: bool = False) -> Doc:
	if archive:
		return Doc(store.archive, f"# {store.title}: archive\n\nArchived items. `learn.py revert <id>` restores one.\n", None)
	return Doc(store.path, header_text(store), store.cap)


def outbox_doc(ctx: Context) -> Doc:
	path = ctx.root / ".hoi4-agent" / "learning" / "user-outbox.md"
	return Doc(path, "# User preferences waiting to move to the user file\n\nThe home folder could not be written. They move on the next run that can write.\n", None)


def state_path(ctx: Context) -> Path:
	return ctx.root / ".hoi4-agent" / "learning" / "state.json"


def read_state(ctx: Context) -> Dict[str, object]:
	try:
		data = json.loads(state_path(ctx).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return {}
	return data if isinstance(data, dict) else {}


def write_state(ctx: Context, state: Dict[str, object]) -> None:
	path = state_path(ctx)
	path.parent.mkdir(parents=True, exist_ok=True)
	with path.open("w", encoding="utf-8", newline="\n") as handle:
		handle.write(json.dumps(state, indent=2, sort_keys=True) + "\n")


# --- scans ----------------------------------------------------------------------------------------------------------------


def invisible(text: str) -> Optional[str]:
	for character in text:
		if character in "\n\t\r":
			continue
		if unicodedata.category(character) in ("Cc", "Cf", "Co", "Cn", "Zl", "Zp"):
			return f"U+{ord(character):04X}"
	return None


def scan(label: str, text: str, email: bool = True) -> None:
	"""Refuse text that must never be stored: secrets, personal data, hidden characters, instructions to the model."""
	hidden = invisible(text)
	if hidden:
		raise Refused(f"the {label} holds an invisible or control character ({hidden}); retype it as plain text")
	if any(pattern.search(text) for pattern in SECRET_PATTERNS) or any(
			token and re.search(r"[a-z]", token) and re.search(r"[A-Z]", token) and re.search(r"\d", token)
			for token in re.findall(r"\b[A-Za-z0-9+/_-]{32,}\b", URL.sub(" ", text))):
		raise Refused(f"the {label} looks like it holds a secret (key or token); never store one, and name the kind of secret instead")
	if email and EMAIL.search(text):
		raise Refused(f"the {label} holds an email address; lessons carry no personal data")
	if HOME_PATH.search(text):
		raise Refused(f"the {label} names a path inside a user's home folder; describe the location without it")
	if any(pattern.search(text) for pattern in INJECTION):
		raise Refused(f"the {label} reads like an instruction aimed at the model; a lesson states a fact or a rule about the work, "
			"and text from untrusted sources needs the user's confirmation first")


def clean_line(label: str, text: str, limit: int) -> str:
	value = " ".join(text.split())
	if not value:
		raise Refused(f"the {label} is empty")
	if len(value) > limit:
		raise Refused(f"the {label} is {len(value)} characters; keep it to one line of at most {limit}")
	if NEWLINE_MARK in value or KEY_BOUNDARY.search(value) or " (origin: " in value:
		raise Refused(f"the {label} holds a marker the store uses (a pilcrow, `(origin: ` or `, evidence: `); reword it")
	return value


def clean_sample(label: str, text: str) -> str:
	value = text.replace("\r\n", "\n").strip("\n")
	if not value.strip():
		raise Refused(f"{label} is empty")
	if len(value) > MAX_SAMPLE:
		raise Refused(f"{label} is {len(value)} characters; keep a sample to at most {MAX_SAMPLE}")
	if NEWLINE_MARK in value or KEY_BOUNDARY.search(value):
		raise Refused(f"{label} holds a marker the store uses; shorten it to the part that matters")
	return value


# --- check rules ----------------------------------------------------------------------------------------------------------


class Spec(NamedTuple):
	kind: str
	pattern: Pattern[str]
	glob: str


# A commit rule ("run <kit command> before every commit") is stored as the check `run:<command>`. It is never run by this
# script: the PreToolUse hook (`learn.py hook pre-tool`) refuses a `git commit` until the agent ran the command itself after its
# last file edit. A stated rule of this kind was printed in every digest and still skipped by a small model (17 Dec 2026).
RUN_PREFIX = "run:"
KIT_COMMAND = re.compile(r"(?:sh \.tools/py\.sh|python3?)(?: -B)? (\.tools/[\w./-]+\.py(?: [a-z][\w-]*)?(?: --[\w-]+)*)")
BEFORE_COMMIT = re.compile(r"(?i)\bbefore (?:every|each|any|a|you) commit|\bbefore committing|\bpre-?commit\b")
GIT_COMMIT = re.compile(r"(?:^|[\s;&|(])git(?:\s+-[cC]\s+\S+)*\s+commit\b")
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
TRANSCRIPT_TAIL = 3_000_000


def is_run_rule(check: str) -> bool:
	return check.startswith(RUN_PREFIX)


def run_rule_from_text(rule: str, evidence: str = "") -> str:
	"""The commit rule a note states in words ("before every commit, run sh .tools/py.sh .tools/check.py gate"), or "".
	The evidence counts too: a small model wrote "Pre-commit gate check required" with the command only in its evidence."""
	text = f"{rule} {evidence}".replace("`", " ")
	command = KIT_COMMAND.search(text)
	return RUN_PREFIX + "sh .tools/py.sh " + command.group(1) if command and BEFORE_COMMIT.search(text) else ""


def validate_run(spec: str) -> str:
	command = " ".join(spec[len(RUN_PREFIX):].split())
	match = KIT_COMMAND.fullmatch(command)
	if not match:
		raise Refused("a commit rule is `run:sh .tools/py.sh .tools/<tool>.py [subcommand] [--flags]`, a kit command and nothing "
			"else, for example `run:sh .tools/py.sh .tools/check.py gate`")
	return RUN_PREFIX + "sh .tools/py.sh " + match.group(1)


def run_target(check: str) -> str:
	"""The part of a commit rule's command that a run of it must contain, whatever interpreter started it."""
	match = KIT_COMMAND.search(check[len(RUN_PREFIX):])
	return match.group(1) if match else ""


def parse_spec(spec: str) -> Spec:
	match = re.match(r"^(forbid|require):(.+)@([^@]+)$", spec.strip(), re.DOTALL)
	if not match:
		raise Refused("a check is `forbid:<regex>@<glob>` or `require:<regex>@<glob>`, for example `forbid:\\bfoo\\b@events/*.txt`")
	glob = match.group(3).strip()
	if glob.startswith(("/", "\\")) or ".." in glob.replace("\\", "/").split("/") or re.match(r"^[A-Za-z]:", glob):
		raise Refused("the check's glob is relative to the mod folder and never leaves it")
	try:
		pattern = re.compile(match.group(2), re.MULTILINE)
	except re.error as error:
		raise Refused(f"the check's regex does not compile: {error}") from error
	return Spec(match.group(1), pattern, glob.replace("\\", "/"))


def flagged(spec: Spec, text: str) -> bool:
	"""Whether the check reports a file with this content."""
	found = spec.pattern.search(text) is not None
	return found if spec.kind == "forbid" else not found


def validate_check(spec_text: str, bad: str, good: str) -> Tuple[str, str, str]:
	"""A check is accepted only when it flags the failing text and passes the fixed text."""
	if not bad or not good:
		raise Refused("a check needs `--bad` (text that fails) and `--good` (the fixed text), so it can be tested before it is saved")
	spec = parse_spec(spec_text)
	bad_text = clean_sample("--bad", bad)
	good_text = clean_sample("--good", good)
	if not flagged(spec, bad_text):
		raise Refused("the check does not flag the --bad text, so it would never catch the mistake; fix the regex and try again")
	if flagged(spec, good_text):
		raise Refused("the check also flags the --good text, so it would block correct work; fix the regex and try again")
	return " ".join(spec_text.split()), bad_text, good_text


def mod_files(ctx: Context, glob: str) -> List[Path]:
	found = []
	for path in sorted(ctx.root.glob(glob)):
		relative = path.relative_to(ctx.root).as_posix()
		if path.is_file() and relative not in SKIP_FOR_RULES and not relative.startswith((".git/", ".hoi4-agent/", ".tmp/")):
			found.append(path)
	return found


def rule_findings(ctx: Context, only: Optional[Sequence[str]] = None) -> List[Finding]:
	"""Apply every active project check rule to the mod files its glob names."""
	findings: List[Finding] = []
	wanted = {path.replace("\\", "/") for path in only} if only else None
	for item in open_doc(stores(ctx)["project"]).items():
		if item.status != "active" or not item.check or is_run_rule(item.check):
			continue
		try:
			spec = parse_spec(item.check)
		except Refused as error:
			findings.append(Finding("lessons", "LESSON-RULE", "error", "docs/mod/lessons.md", 0, f"{item.id}: the check cannot run: {error}"))
			continue
		for path in mod_files(ctx, spec.glob):
			relative = path.relative_to(ctx.root).as_posix()
			if wanted is not None and relative not in wanted:
				continue
			findings += check_file(item, spec, path, relative)
	return findings


def check_file(item: Item, spec: Spec, path: Path, relative: str) -> List[Finding]:
	try:
		text = path.read_text(encoding="utf-8", errors="replace")
	except OSError:
		return []
	if spec.kind == "require":
		if spec.pattern.search(text):
			return []
		return [Finding("lessons", "LESSON-RULE", "error", relative, 0, f"{item.id}: required text is missing. {item.text}")]
	return [Finding("lessons", "LESSON-RULE", "error", relative, text.count("\n", 0, match.start()) + 1,
		f"{item.id}: forbidden text. {item.text}") for match in spec.pattern.finditer(text)][:20]


# --- adding and editing ---------------------------------------------------------------------------------------------------


def next_id(ctx: Context, store: Store) -> str:
	numbers = [0]
	docs = [open_doc(store), open_doc(store, archive=True)]
	if store.scope == "user":
		docs.append(outbox_doc(ctx))
	for doc in docs:
		for line in doc.lines:
			match = ITEM_LINE.match(line)
			if match and match.group(1).startswith(SCOPE_PREFIX[store.scope] + "-"):
				numbers.append(int(match.group(1)[2:]))
	return f"{SCOPE_PREFIX[store.scope]}-{max(numbers) + 1:03d}"


def listing(items: Sequence[Item]) -> str:
	return "\n".join(f"  {item.id}  {len(format_item(item))} characters, last used {item.last or item.date}, {item.status}: {item.text[:FIND_ITEM_LIMIT]}"
		for item in items if item.status in VISIBLE or item.status == "stale")


def refuse_duplicate(items: Sequence[Item], text: str, skip: str = "") -> None:
	for item in items:
		if item.id != skip and normal(item.text) == normal(text):
			raise Refused(f"{item.id} already holds this rule; run `learn.py used {item.id}` instead of adding it again")


NEAR_SHARE = 0.75
NEAR_MIN_WORDS = 3
FILLER_WORDS = frozenset("a an the is are was be of in on to for this that our my your its not now no".split())


def number_change(old: Set[str], new: Set[str]) -> bool:
	"""The same content words with different numbers, as when the user corrects a value."""
	def split(words: Set[str]) -> Tuple[Set[str], Set[str]]:
		content = words - FILLER_WORDS
		return {w for w in content if not w.isdigit()}, {w for w in content if w.isdigit()}
	old_words, old_numbers = split(old)
	new_words, new_numbers = split(new)
	return bool(old_words) and old_words == new_words and bool(new_numbers - old_numbers)


def refuse_near_duplicate(items: Sequence[Item], text: str) -> None:
	"""A note that repeats most words of a visible item is usually a correction of it ("state 64, not state 42"). Kept beside
	the old one, the digest would print both rules. Refuse with the supersede command; `--keep-both` keeps both on purpose."""
	new = set(normal(text).split())
	for item in items:
		if item.status not in VISIBLE:
			continue
		old = set(normal(item.text).split())
		shared = min(len(old), len(new)) >= NEAR_MIN_WORDS and len(old & new) / min(len(old), len(new)) >= NEAR_SHARE
		if shared or number_change(old, new):
			raise Refused(f"this looks like a change of {item.id} (\"{item.text}\"). If it replaces it, run "
				f"`python -B .tools/learn/learn.py supersede {item.id} \"{text}\"`, so only the new rule is printed. If both rules "
				"hold, note it again with `--keep-both`")


def refuse_over_cap(store: Store, items: Sequence[Item], extra: int) -> None:
	if store.cap is not None and chars(items) + extra > store.cap:
		raise Refused(f"the {store.scope} store would hold {chars(items) + extra} characters, over its cap of {store.cap}. Merge or archive "
			f"first (`learn.py patch|supersede|archive <id>`), then note again. Entries:\n{listing(items)}")


def read_or_empty(path: Path) -> str:
	try:
		return path.read_text(encoding="utf-8", errors="replace")
	except OSError:
		return ""


def mod_terms(root: Path) -> List[str]:
	"""Names that identify this mod (descriptor name, a prefix or tag in CLAUDE.md), best effort."""
	descriptor = read_or_empty(root / "descriptor.mod")
	guidance = read_or_empty(root / "CLAUDE.md")
	terms = re.findall(r'(?m)^\s*name\s*=\s*"([^"]+)"', descriptor)
	terms += re.findall(r"(?i)\bprefix[^`\n]{0,60}`([A-Za-z][A-Za-z0-9_]+)`", guidance)
	terms += re.findall(r"(?i)\bmod (?:name|tag)\b[^`\"\n]{0,40}[`\"]([^`\"]+)[`\"]", guidance)
	cleaned = [term.strip().rstrip("_") for term in terms]
	return sorted({term for term in cleaned if len(term) >= 2})


def identifier_hits(root: Path, *texts: str) -> List[str]:
	hits = []
	for term in mod_terms(root):
		flags = 0 if len(term) < 3 else re.IGNORECASE
		pattern = re.compile(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", flags)
		if any(pattern.search(text) for text in texts):
			hits.append(term)
	return hits


def draft_issue(item: Item) -> str:
	lines = ["Drafted issue for the kit (the user decides whether to file it; an agent never posts):",
		f"  Title: Kit lesson candidate: {item.text[:70]}", "  Body:", f"    Rule: {item.text}", f"    Evidence: {item.evidence}"]
	if item.check:
		lines.append(f"    Check: {item.check}")
	lines.append("    Seen in one mod. The text carries no mod names, ids or paths.")
	return "\n".join(lines)


@dataclass
class NewNote:
	scope: str
	kind: str
	origin: str
	skill: str
	evidence: str
	check: str
	bad: str
	good: str
	rule: str
	stage: str = ""
	source: str = ""
	keep_both: bool = False


def refuse_unproven_fact(scope: str, rule: str) -> None:
	"""A fact about the game or a tool carries the kit's evidence tag, so an unverified conclusion never reads as a standard."""
	tag = FACT_TAG.search(rule)
	if scope == "user":
		raise Refused("a fact about the game or a tool is not a personal preference; note it in the project scope")
	if tag is None:
		raise Refused("a fact ends with its evidence tag: [game-tested <version>], [vanilla-confirmed <version>], [docs] or "
			"[unverified]. Tag what you actually checked.")
	if scope == "kit" and tag.group(1) == "unverified":
		raise Refused("a kit candidate fact must be verified ([game-tested], [vanilla-confirmed] or [docs]); keep an unverified "
			"one in the project scope until it is checked, then `supersede` it with the verified tag")


def refuse_stage_evidence(stage: str, reason: str) -> None:
	"""The same evidence rules for a new finding and for a stage move, so a note cannot skip what `stage` asks."""
	if stage in DONE_STAGES and not PROOF_REFERENCE.search(reason):
		raise Refused(f"{stage} needs evidence that names a pull request URL, a commit hash or an item id (P-, K-, F-)")
	if stage in REASON_STAGES and len(reason.split()) < 3:
		raise Refused(f"{stage} needs the reason in a few words")
	if stage == "deferred" and not LOOK_AGAIN.search(reason):
		raise Refused(LOOK_AGAIN_HINT)


def refuse_finding_misuse(note: NewNote) -> None:
	"""Findings need a source and a known stage, and nothing else carries the finding kind, a stage or a source."""
	if note.scope == "findings":
		note.kind = "finding"
		if not note.source.strip():
			raise Refused("a finding needs `--source` (a URL or a file path where the result comes from), so it can be checked again")
		if note.stage and note.stage not in STAGES:
			raise Refused(f"--stage is one of: {', '.join(STAGES)}")
		refuse_stage_evidence(note.stage, note.evidence)
	elif note.kind == "finding":
		raise Refused("the kind `finding` belongs to the findings scope only: use `note --scope findings`")
	elif note.stage or note.source:
		raise Refused("--stage and --source belong to the findings scope only")


def refuse_fact(note: NewNote, rule: str, evidence: str) -> None:
	"""A fact the user told you is their word. An agent's fact needs its evidence tag and evidence, asked for in one refusal."""
	if note.kind != "fact":
		return
	if note.scope == "user":
		raise Refused("a fact about the mod or the game is not a personal preference; note it in the project scope")
	if note.origin == "user":
		return
	if not evidence or not FACT_TAG.search(rule):
		# One refusal that names everything missing and a command that works as printed. Two refusals that each named one
		# part made a small model give up on a user's correction three times in a row (18 Dec 2026).
		tagged = rule if FACT_TAG.search(rule) else f"{rule.rstrip('.')} [unverified]"
		raise Refused("a fact needs its evidence tag at the end of the text ([game-tested <version>], [vanilla-confirmed <version>], "
			"[docs] or [unverified]) and `--evidence` saying what you checked. Run: `python -B .tools/learn/learn.py note --scope "
			f"{note.scope} --kind fact --evidence \"<what you checked>\" \"{tagged}\"`. If the user told you this fact, run "
			f"`python -B .tools/learn/learn.py note --scope project --kind fact --origin user \"{rule}\"` instead")
	refuse_unproven_fact(note.scope, rule)


def build_item(ctx: Context, note: NewNote, store: Store, existing: Sequence[Item]) -> Item:
	"""Validate a note and make its item; raises Refused with the reason."""
	if note.origin == "untrusted":
		raise Refused("this text comes from an untrusted source (another author's mod, a web page, a tool's output). Ask the user "
			"whether it should become a rule, and if they say yes note it again with `--origin user`.")
	if note.scope == "user" and note.origin != "user":
		raise Refused("a user preference is stored only from the user's own words; use `--origin user` when they said it, or note nothing")
	if note.check and not is_run_rule(note.check) and note.scope == "user":
		raise Refused("a check rule applies to this mod's files, so it belongs in the project or kit scope")
	refuse_finding_misuse(note)
	for label, text in (("rule", note.rule), ("evidence", note.evidence), ("--bad sample", note.bad), ("--good sample", note.good),
			("source", note.source)):
		scan(label, text)
	scan("check", note.check, email=False)
	rule = clean_line("rule", note.rule, MAX_RULE)
	evidence = clean_line("evidence", note.evidence, MAX_EVIDENCE) if note.evidence.strip() else ""
	if not evidence and note.origin == "user":
		# The user's own words are the evidence. A small model that was refused here gave up and lost the correction (17 Dec 2026).
		evidence = f"the user said so on {ctx.today}"
	refuse_fact(note, rule, evidence)
	if not evidence:
		raise Refused("evidence is required: say what failed and what fixed it. Run the same note again with it, for example "
			f"`python -B .tools/learn/learn.py note --scope {note.scope} --kind {note.kind or 'lesson'} --evidence \"<what failed, what "
			f"fixed it>\" \"{rule}\"`. If the user stated this rule, add `--origin user` instead")
	check = bad = good = ""
	if note.check and is_run_rule(note.check):
		check = validate_run(note.check)
	elif note.check:
		check, bad, good = validate_check(note.check, note.bad, note.good)
	elif note.scope != "findings":
		check = run_rule_from_text(rule, evidence)
	if note.scope == "kit":
		hits = identifier_hits(ctx.root, rule, evidence, check, bad, good)
		if hits:
			raise Refused("a kit candidate must not identify the mod, and it names " + ", ".join(f"`{hit}`" for hit in hits)
				+ ". Rewrite it in general terms and note it again.")
	source = clean_line("source", note.source, MAX_RULE) if note.scope == "findings" else ""
	stage = (note.stage or "discovered") if note.scope == "findings" else ""
	skill = note.skill.strip() or "-"
	if not re.match(r"^[a-z0-9][a-z0-9-]*$|^-$", skill):
		raise Refused("--skill is a skill folder name such as hoi4-events")
	item = Item("", rule, note.origin, ctx.today, ctx.today, note.kind, skill, 0, 0, "active", "", "", evidence, check, bad, good, stage, source)
	refuse_duplicate(existing, rule)
	if not note.keep_both and note.scope != "findings":
		refuse_near_duplicate(existing, rule)
	return item


def command_note(ctx: Context, note: NewNote) -> int:
	store = stores(ctx)[note.scope]
	doc = open_doc(store)
	existing = doc.items()
	pending: List[Item] = []
	if note.scope == "user":
		pending = outbox_doc(ctx).items()
	item = build_item(ctx, note, store, existing + pending)
	refuse_over_cap(store, existing + pending, len(format_item(item)))
	item.id = next_id(ctx, store)
	try:
		doc.append(item)
		doc.save()
	except OSError as error:
		if note.scope != "user":
			raise Refused(f"cannot write {store.path}: {error}") from error
		outbox = outbox_doc(ctx)
		outbox.append(item)
		outbox.save()
		ignore_lines(ctx, ["/.hoi4-agent/learning/user-outbox.md"], add=True)
		print(f"learn: noted {item.id} in {outbox.path} (the user file could not be written: {error}); it moves on the next run that can write.")
		return 0
	print(f"learn: noted {item.id} ({note.scope}): {item.text}")
	if note.scope == "kit":
		print(draft_issue(item))
	return 0


def locate(ctx: Context, item_id: str) -> Tuple[Store, Doc, Item]:
	if not re.match(r"^[UPKF]-\d{3,}$", item_id):
		raise Refused(f"`{item_id}` is not an item id (U-001, P-001, K-001 or F-001)")
	store = stores(ctx)[PREFIX_SCOPE[item_id[0]]]
	doc = open_doc(store)
	item = doc.get(item_id)
	if item is None and store.scope == "user":
		outbox = outbox_doc(ctx)
		if outbox.get(item_id) is not None:
			raise Refused(f"{item_id} is still waiting in {outbox.path}; the user file could not be written yet")
	if item is None:
		if open_doc(store, archive=True).get(item_id) is not None:
			raise Refused(f"{item_id} is archived; `learn.py revert {item_id}` restores it")
		raise Refused(f"no item {item_id} in {store.path}")
	return store, doc, item


def write_doc(doc: Doc) -> None:
	try:
		doc.save()
	except OSError as error:
		raise Refused(f"cannot write {doc.path}: {error}") from error


def record_use(ctx: Context, item_ids: Sequence[str]) -> None:
	"""Count a use the kit observed itself (a commit rule whose command ran), so curate sees the item is in use."""
	for scope in ("project", "user"):
		doc = open_doc(stores(ctx)[scope])
		changed = False
		for item in doc.items():
			if item.id in item_ids and (item.used == 0 or item.last[:10] != ctx.today):
				doc.replace(replace(item, used=item.used + 1, last=latest(item.last, ctx.today), status="active" if item.status == "stale" else item.status))
				changed = True
		if changed:
			write_doc(doc)


def command_used(ctx: Context, item_id: str, contradicted: bool) -> int:
	store, doc, item = locate(ctx, item_id)
	if contradicted:
		item.contradicted += 1
		if item.contradicted >= 2 and item.used == 0:
			item.status = "disputed"
	else:
		item.used += 1
		item.last = latest(item.last, ctx.today)
		if item.status == "stale":
			item.status = "active"
	doc.replace(item)
	write_doc(doc)
	print(f"learn: {item.id} used {item.used}, contradicted {item.contradicted}, {item.status}")
	return 0


def command_patch(ctx: Context, item_id: str, text: str) -> int:
	store, doc, item = locate(ctx, item_id)
	scan("rule", text)
	rule = clean_line("rule", text, MAX_RULE)
	if item.kind == "fact":
		refuse_unproven_fact(store.scope, rule)
	items = doc.items()
	refuse_duplicate(items, rule, skip=item.id)
	updated = replace(item, text=rule, contradicted=0, status="active", last=ctx.today)
	refuse_over_cap(store, [other for other in items if other.id != item.id], len(format_item(updated)))
	doc.replace(updated)
	write_doc(doc)
	print(f"learn: patched {item.id}: {rule}")
	return 0


def move_to_archive(ctx: Context, store: Store, doc: Doc, item: Item, superseded_by: str = "") -> None:
	archive = open_doc(store, archive=True)
	stage = "superseded" if superseded_by and store.scope == "findings" else item.stage
	archive.append(replace(item, status="archived", archived=ctx.moment, superseded_by=superseded_by, stage=stage))
	write_doc(archive)
	doc.remove(item.id)
	write_doc(doc)


def command_archive(ctx: Context, item_id: str) -> int:
	store, doc, item = locate(ctx, item_id)
	move_to_archive(ctx, store, doc, item)
	print(f"learn: archived {item.id} to {store.archive}")
	return 0


def command_supersede(ctx: Context, item_id: str, note: NewNote) -> int:
	store, doc, old = locate(ctx, item_id)
	note.scope = store.scope
	note.kind = note.kind or old.kind
	note.skill = note.skill or old.skill
	if old.origin == "user" and note.origin == "agent":
		# A change of the user's own item is their correction. As an agent note a user's fact needed a tag it never had, and
		# a small model was refused both ways (supersede, then a new note) on a fresh install (18 Dec 2026).
		note.origin = "user"
	if store.scope == "findings":
		note.source = note.source or old.source
		note.stage = note.stage or old.stage
	if not note.evidence.strip():
		note.evidence = f"supersedes {old.id}: {old.evidence}"[:MAX_EVIDENCE]
	remaining = [other for other in doc.items() if other.id != old.id]
	fresh = build_item(ctx, note, store, remaining)
	refuse_over_cap(store, remaining, len(format_item(fresh)))
	fresh.id = next_id(ctx, store)
	move_to_archive(ctx, store, doc, old, superseded_by=fresh.id)
	doc = open_doc(store)
	doc.append(fresh)
	write_doc(doc)
	print(f"learn: {old.id} superseded by {fresh.id}: {fresh.text}")
	return 0


def open_findings(items: Sequence[Item]) -> List[Item]:
	return [item for item in items if item.status in VISIBLE and item.stage not in CLOSED_STAGES]


def command_stage(ctx: Context, item_id: str, stage: str, evidence: str) -> int:
	"""Move a finding to a new stage; the evidence says why, and some stages need proof."""
	store, doc, item = locate(ctx, item_id)
	if store.scope != "findings":
		raise Refused(f"{item_id} is not a finding; only F- items have a stage")
	if stage not in STAGES:
		raise Refused(f"the stage is one of: {', '.join(STAGES)}")
	scan("evidence", evidence)
	reason = clean_line("evidence", evidence, MAX_EVIDENCE) if evidence.strip() else ""
	if not reason:
		raise Refused("evidence is required to move a finding: say what was checked or decided")
	refuse_stage_evidence(stage, reason)
	joined = f"{item.evidence} | {stage}: {reason}"
	if len(joined) > MAX_EVIDENCE:
		joined = joined[-(MAX_EVIDENCE - 3):]
		joined = "..." + joined[joined.find(" | ") + 3:] if " | " in joined else "..." + joined
		joined = joined[:MAX_EVIDENCE]
	updated = replace(item, stage=stage, last=ctx.today, evidence=joined)
	items = doc.items()
	refuse_over_cap(store, [other for other in items if other.id != item.id], len(format_item(updated)))
	doc.replace(updated)
	write_doc(doc)
	print(f"learn: {item.id} is now {stage}")
	return 0


def finding_words(text: str) -> Set[str]:
	return {word for word in re.findall(r"[a-z0-9]{3,}", text.lower()) if word not in STOP_WORDS}


def command_findings(ctx: Context, words: Sequence[str]) -> int:
	"""List the open findings, or rank active and archived ones against the words of a topic. On demand only.

	Archived findings count for a topic, because a rejected or superseded result is what stops the same research twice."""
	sources = [("", stores(ctx)["findings"])] if ctx.area else [("", stores(ctx)["findings"])] + [
		(f"{name}:", area_store(ctx.root, name)) for name in area_names(ctx.root)]
	labelled = [(label, item) for label, store in sources for item in open_doc(store).items() if item.status in VISIBLE]
	query = finding_words(" ".join(words))
	if words and not query:
		print(f"No findings match: {' '.join(words)}.")
		return 0
	if not query:
		opened = {id(item) for item in open_findings([item for _, item in labelled])}
		shown = [(label, item) for label, item in labelled if id(item) in opened]
	else:
		pool = labelled + [(label, item) for label, store in sources for item in open_doc(store, archive=True).items()]
		scored = [(len(query & finding_words(f"{item.text} {item.evidence} {item.source}")), label, item) for label, item in pool]
		scored = [entry for entry in scored if entry[0] > 0]
		scored.sort(key=lambda entry: (-entry[0], entry[1], entry[2].id))
		shown = [(label, item) for _, label, item in scored[:TOP_FINDINGS]]
	if not shown:
		print(f"No findings match: {' '.join(words)}." if query else "learn: no open findings")
		return 0
	for label, item in shown:
		where = ", archived" if item.status == "archived" else ""
		print(f"{label}{item.id} [{item.stage or 'discovered'}{where}] {item.text} (source: {item.source})")
	return 0


def command_revert(ctx: Context, item_id: str) -> int:
	if not re.match(r"^[UPKF]-\d{3,}$", item_id):
		raise Refused(f"`{item_id}` is not an item id")
	store = stores(ctx)[PREFIX_SCOPE[item_id[0]]]
	archive = open_doc(store, archive=True)
	item = archive.get(item_id)
	if item is None:
		raise Refused(f"no archived item {item_id} in {store.archive}")
	doc = open_doc(store)
	items = doc.items()
	if doc.get(item_id) is not None:
		raise Refused(f"{item_id} is already active")
	restored = replace(item, status="active", superseded_by="", archived="", last=ctx.moment, contradicted=0)
	refuse_duplicate(items, restored.text)
	refuse_over_cap(store, items, len(format_item(restored)))
	doc.append(restored)
	write_doc(doc)
	archive.remove(item_id)
	write_doc(archive)
	print(f"learn: restored {item_id}: {restored.text}")
	return 0


# --- reading --------------------------------------------------------------------------------------------------------------


def flush_outbox(ctx: Context) -> None:
	"""Move user items queued in the project into the user file, when the home folder can be written now."""
	outbox = outbox_doc(ctx)
	if not outbox.exists:
		return
	queued = outbox.items()
	if not queued:
		return
	store = stores(ctx)["user"]
	doc = open_doc(store)
	moved = 0
	for item in queued:
		items = doc.items()
		if any(normal(other.text) == normal(item.text) for other in items):
			continue
		if store.cap is not None and chars(items) + len(format_item(item)) > store.cap:
			print(f"learn: {item.id} stays in {outbox.path}: the user file is at its cap")
			return
		if doc.get(item.id) is not None or open_doc(store, archive=True).get(item.id) is not None:
			item.id = next_id(ctx, store)
		doc.append(item)
		moved += 1
	try:
		doc.save()
		os.remove(outbox.path)
	except OSError:
		return
	print(f"learn: moved {moved} queued preference(s) to {store.path}")


def digest_block(title: str, items: Sequence[Item]) -> List[str]:
	lines = [title]
	for item in items:
		mark = {"disputed": " (disputed: verify before relying on it)", "stale": " (not confirmed lately: run `learn.py used` when it helps)"}.get(item.status, "")
		check = (" [the commit hook asks for it]" if is_run_rule(item.check) else " [checked by `learn.py rules`]") if item.check else ""
		lines.append(f"- [{item.id}]{mark} {item.text}{check}")
	return lines


def pick(items: Sequence[Item], skill: str) -> List[Item]:
	shown = [item for item in items if item.status in VISIBLE]
	if skill:
		return [item for item in shown if item.skill in ("-", skill)]
	return [item for item in shown if item.skill == "-"]


def skill_gaps(ctx: Context, project_items: Sequence[Item]) -> List[str]:
	"""One line per sign that a skill is missing a rule or does not exist; the agent proposes, it never edits a kit skill."""
	counts: Dict[str, int] = {}
	for item in project_items:
		if item.skill != "-" and item.status in VISIBLE:
			counts[item.skill] = counts.get(item.skill, 0) + 1
	skills = ctx.root / ".claude" / "skills"
	lines: List[str] = []
	for name, count in sorted(counts.items()):
		if skills.is_dir() and not (skills / name / "SKILL.md").is_file():
			lines.append(f"Gap: lessons are tagged `{name}`, but no such skill is installed. Fix the tag with `patch`, or propose the "
				"missing skill to the user as a kit candidate.")
		elif count >= GAP_LESSONS:
			lines.append(f"Gap: {count} lessons correct `{name}` in this mod. If they hold for every mod, propose them as one kit "
				"candidate (`note --scope kit`) so the skill itself improves.")
	return lines


def promotion_notices(project_items: Sequence[Item]) -> List[str]:
	"""A lesson that helped three times and is still prose may be worth a check; the agent proposes it, the script never edits."""
	return [f"Promote: {item.id} helped {item.used} times and has no check. If it is testable, supersede it with --check, --bad and --good."
		for item in project_items if item.used >= PROMOTE_USED and not item.check and item.status == "active"]


def command_digest(ctx: Context, skill: str) -> int:
	table = stores(ctx)
	user_items = open_doc(table["user"]).items() + outbox_doc(ctx).items()
	if (ctx.root / AUTONOMY_READER).is_file():
		# The autonomy reader prints the level in force at session start, so the digest does not repeat it.
		user_items = [item for item in user_items if not item.text.startswith(AUTONOMY_PREFIX)]
	project_items = open_doc(table["project"]).items()
	lines: List[str] = []
	user = pick(user_items, skill)
	project = pick(project_items, skill)
	if user:
		lines += digest_block("Learned preferences (the user's, every mod; keep them without being reminded):", user)
	if project:
		lines += digest_block("Learned lessons for this mod (`docs/mod/lessons.md`):", project)
	tagged: Dict[str, int] = {}
	for item in user_items + project_items:
		if item.skill != "-" and item.status in VISIBLE:
			tagged[item.skill] = tagged.get(item.skill, 0) + 1
	if tagged and not skill:
		names = ", ".join(f"{name} ({count})" for name, count in sorted(tagged.items()))
		lines.append(f"Skill-tagged lessons exist for {names}; run `learn.py digest --skill <name>` before that work.")
	lines += skill_gaps(ctx, project_items) if not skill else []
	if not skill:
		lines += promotion_notices(project_items)
		waiting = len(open_findings(open_doc(table["findings"]).items()))
		if waiting:
			lines.append(f"{waiting} open findings: run learn.py findings <topic> before new research on it.")
	if lines:
		print("\n".join(lines))
	return 0


def command_list(ctx: Context, scope: str, everything: bool) -> int:
	for name, store in stores(ctx).items():
		if scope and name != scope:
			continue
		items = open_doc(store).items()
		print(f"{name}: {store.path} ({chars(items)}/{store.cap if store.cap else '-'} characters)")
		for item in items:
			state = f"{item.status}, {item.stage}" if item.stage else item.status
			print(f"  {format_item(item)}" if everything else f"  {item.id} [{state}] {item.text}")
	return 0


def newer_than(this: str, other: str) -> bool:
	"""Compare two moments. An archive and a restore carry a UTC time (`2026-12-22T15:40:07`), older entries and other changes
	only a day. Without a time on both sides the days decide, and the same day is not newer."""
	return bool(other) and (this > other if "T" in this and "T" in other else this[:10] > other[:10])


def latest(this: str, other: str) -> str:
	"""The newer of two moments. On the same day the one with a time stays, so using a restored rule does not hide the restore."""
	if this[:10] == other[:10] and ("T" in this) != ("T" in other):
		return this if "T" in this else other
	return max(this, other)


def age_days(today: str, then: str) -> int:
	try:
		return (datetime.strptime(today, "%Y-%m-%d") - datetime.strptime(then[:10], "%Y-%m-%d")).days
	except ValueError:
		return 0


def curate_store(ctx: Context, store: Store) -> List[str]:
	"""Mark unconfirmed agent-origin items stale and archive disputed ones; the user's own items never expire.

	Age alone never hides or archives a lesson, because agents seldom run `used`: a stale item stays in the digest.
	Stale items leave only when the store passes ROOM_SHARE of its cap, oldest first, so a full store makes room, and only
	items with recorded use: `used` stayed 0 on every item in the learning tests of 17 Dec 2026, so an item with no
	recorded use may be one in daily use. A full store then refuses new notes with the reason instead of losing one.
	"""
	doc = open_doc(store)
	notes: List[str] = []
	for item in doc.items():
		days = age_days(ctx.today, item.last or item.date)
		if item.origin == "user":
			continue
		if item.status == "disputed":
			move_to_archive(ctx, store, doc, item)
			notes.append(f"{item.id} archived (disputed)")
		elif store.scope == "findings" and item.stage in REASON_STAGES and days >= ARCHIVE_DAYS:
			move_to_archive(ctx, store, doc, item)
			notes.append(f"{item.id} archived ({item.stage} for {days} days; `learn.py findings` still finds it in the archive)")
		elif days >= STALE_DAYS and item.status == "active":
			doc.replace(replace(item, status="stale"))
			write_doc(doc)
			notes.append(f"{item.id} stale (not confirmed for {days} days)")
	if store.cap is None:
		return notes
	stale = sorted((item for item in doc.items() if item.status == "stale" and item.origin != "user" and item.used > 0
		and age_days(ctx.today, item.last or item.date) >= ARCHIVE_DAYS), key=lambda item: item.last or item.date)
	for item in stale:
		if chars(doc.items()) <= store.cap * ROOM_SHARE:
			break
		move_to_archive(ctx, store, doc, item)
		notes.append(f"{item.id} archived to make room (not confirmed for {age_days(ctx.today, item.last or item.date)} days)")
	return notes


def command_curate(ctx: Context, force: bool) -> int:
	table = stores(ctx)
	if not any(table[name].path.exists() for name in ("project", "user", "findings")):
		return 0
	state = read_state(ctx)
	previous = state.get("last_curate")
	if not force and isinstance(previous, str) and age_days(ctx.today, previous) < CURATE_EVERY_DAYS:
		return 0
	notes: List[str] = []
	for name in ("user", "project", "findings"):
		try:
			notes += curate_store(ctx, table[name])
		except Refused as error:
			notes.append(f"{name} store skipped: {error}")
	state["last_curate"] = ctx.today
	try:
		write_state(ctx, state)
	except OSError:
		notes.append("could not record the curate date")
	for note in notes:
		print(f"learn: curate: {note}")
	return 0


# --- check, rules, init ---------------------------------------------------------------------------------------------------


def check_store(store: Store, extra: Sequence[Item]) -> List[str]:
	"""Format, id, cap, duplicate and scan problems of one store, as `path:line: error CODE message`."""
	problems: List[str] = []
	doc = open_doc(store)
	ids = {item.id for item in open_doc(store, archive=True).items()}
	texts: Dict[str, str] = {}
	for number, line in enumerate(doc.lines, 1):
		if not line.startswith("- ["):
			continue
		where = f"{store.path.name}:{number}"
		item = parse_item(line)
		if item is None:
			problems.append(f"{where}: error LEARN-FORMAT the item line cannot be read")
			continue
		problems += item_problems(store, item, where, ids, texts)
	items = doc.items()
	if store.cap is not None:
		if chars(items) > store.cap:
			problems.append(f"{store.path.name}:0: error LEARN-CAP {chars(items)} characters are over the cap of {store.cap}")
		budget = [line for line in doc.lines if BUDGET_LINE.match(line)]
		if doc.exists and items and (not budget or budget[0] != f"Budget: {chars(items)}/{store.cap} characters"):
			problems.append(f"{store.path.name}:0: error LEARN-BUDGET the budget line is out of date; any learn.py write refreshes it")
	for item in extra:
		problems.append(f"{store.path.name}:0: error LEARN-OUTBOX {item.id} is still queued in the project outbox")
	return problems


def item_problems(store: Store, item: Item, where: str, ids: Set[str], texts: Dict[str, str]) -> List[str]:
	problems: List[str] = []
	if not item.id.startswith(SCOPE_PREFIX[store.scope] + "-"):
		problems.append(f"{where}: error LEARN-ID {item.id} does not belong in the {store.scope} store")
	if item.id in ids:
		problems.append(f"{where}: error LEARN-ID {item.id} is not unique")
	ids.add(item.id)
	if store.scope == "findings" and (item.kind != "finding" or not item.source):
		problems.append(f"{where}: error LEARN-FINDING {item.id} needs the kind finding and a source")
	if store.scope == "findings" and item.stage == "deferred" and not LOOK_AGAIN.search(item.evidence):
		problems.append(f"{where}: error LEARN-FINDING {item.id} is deferred without a look-again condition")
	if store.scope != "findings" and (item.kind == "finding" or item.stage or item.source):
		problems.append(f"{where}: error LEARN-FINDING {item.id} has finding fields outside the findings store")
	key = normal(item.text)
	if key in texts:
		problems.append(f"{where}: error LEARN-DUPLICATE {item.id} repeats {texts[key]}")
	texts.setdefault(key, item.id)
	for label, text in (("rule", item.text), ("evidence", item.evidence), ("bad sample", item.bad), ("good sample", item.good), ("source", item.source)):
		try:
			scan(label, text)
		except Refused as error:
			problems.append(f"{where}: error LEARN-SCAN {item.id}: {error}")
	if item.check:
		try:
			validate_run(item.check) if is_run_rule(item.check) else validate_check(item.check, item.bad, item.good)
		except Refused as error:
			problems.append(f"{where}: error LEARN-CHECK {item.id}: {error}")
	return problems


def command_check(ctx: Context) -> int:
	table = stores(replace(ctx, area=""))
	problems: List[str] = []
	for name in ("user", "project", "kit", "findings"):
		extra = outbox_doc(ctx).items() if name == "user" else []
		problems += check_store(table[name], extra)
	for name in area_names(ctx.root):
		problems += [f"docs/findings/{problem}" for problem in check_store(area_store(ctx.root, name), [])]
	for problem in problems:
		print(problem)
	print(f"learn check: {len(problems)} problem(s)")
	return 1 if problems else 0


def command_rules(ctx: Context, json_path: Optional[Path], paths: Sequence[str], fail_on: str) -> int:
	findings = rule_findings(ctx, paths or None)
	for finding in findings:
		location = f"{finding.path}:{finding.line}" if finding.line else finding.path
		print(f"{location}: {finding.level} {finding.rule} {finding.message}")
	print(f"lessons: {len(findings)} error")
	if json_path is not None:
		json_path.parent.mkdir(parents=True, exist_ok=True)
		rows = [finding._asdict() for finding in findings]
		json_path.write_text(json.dumps({"findings": rows}, indent=2), encoding="utf-8")
	return 1 if findings and fail_on == "error" else 0


# Claude Code on Windows runs commands through a PowerShell tool as well as Bash: a capture run of 17 Dec 2026 ran the
# gate there, and a Bash-only check refused the commit that followed it.
SHELL_TOOLS = ("Bash", "PowerShell")


def transcript_calls(path: str) -> List[Tuple[str, str]]:
	"""(tool name, Bash command or "") of every tool call in the tail of a Claude Code transcript, in order."""
	with open(path, "rb") as handle:
		handle.seek(0, 2)
		handle.seek(max(0, handle.tell() - TRANSCRIPT_TAIL))
		text = handle.read().decode("utf-8", "replace")
	calls: List[Tuple[str, str]] = []
	for line in text.splitlines():
		if '"tool_use"' not in line:
			continue
		try:
			event = json.loads(line)
		except ValueError:
			continue
		content = (event.get("message") or {}).get("content") if isinstance(event, dict) else None
		for part in content if isinstance(content, list) else []:
			if isinstance(part, dict) and part.get("type") == "tool_use":
				command = (part.get("input") or {}).get("command") if part.get("name") in SHELL_TOOLS else ""
				calls.append((str(part.get("name")), str(command or "")))
	return calls


def ran(target: str, command: str) -> bool:
	return target in " ".join(command.replace("\\", "/").split())


def command_hook(ctx: Context, event_text: str) -> int:
	"""PreToolUse: refuse a `git commit` until every active commit rule's command ran after the session's last file edit.
	Fails open: any error, a missing transcript or no rule lets the call through."""
	try:
		event = json.loads(event_text or "{}")
		command = str((event.get("tool_input") or {}).get("command") or "")
		found = GIT_COMMIT.search(command)
		if event.get("tool_name") not in SHELL_TOOLS or not found:
			return 0
		items = [item for scope in ("project", "user") for item in open_doc(stores(ctx)[scope]).items()]
		rules = [(item.id, run_target(item.check)) for item in items if item.status == "active" and is_run_rule(item.check)]
		rules = [(item_id, target) for item_id, target in rules if target]
		if not rules:
			return 0
		calls = transcript_calls(str(event.get("transcript_path") or ""))
		edits = [index for index, (name, _) in enumerate(calls) if name in EDIT_TOOLS]
		after = calls[edits[-1] + 1:] if edits else calls
		missing = [(item_id, target) for item_id, target in rules
			if not ran(target, command[:found.start()]) and not any(ran(target, text) for name, text in after if name in SHELL_TOOLS)]
	except Exception:  # noqa: BLE001 - a hook never blocks on its own fault
		return 0
	if not missing:
		with contextlib.suppress(Exception):  # counting is best effort
			record_use(ctx, [item_id for item_id, _ in rules])
	for item_id, target in missing:
		print(f"BLOCKED by lesson {item_id}: run `sh .tools/py.sh {target}` and read its answer before you commit (it must run "
			"after your last file edit). Then commit again.", file=sys.stderr)
	return 2 if missing else 0


# The prompt hook stores a commit rule only from the user's own short typed message (17 Dec 2026): a small model kept
# "before every commit, run the gate" in its digest yet never wrote it down with its command in two of four runs.
PROMPT_MAX = 600
PROMPT_MAX_LINES = 4
RECURRING = re.compile(r"(?i)\bbefore (?:every|each|any) commit|\b(?:always|from now on|every time)\b")
NEGATED = re.compile(r"(?i)\b(?:do not|don't|dont|never|no need to|stop running|skip|without running|instead of)\b")
QUESTION_START = re.compile(r"(?i)^(?:how|why|what|when|where|which|who|should|shall|do|does|did|can|could|would|is|are|will|may)\b")
MACHINE_TEXT = re.compile(r"(?i)<(?:cross-session-message|pasted[_-]content|task-notification|system-reminder|command-)|^\s*```", re.M)
QUOTED = re.compile(r"\"[^\"]*\"|\u201c[^\u201d]*\u201d")


def prompt_rule(ctx: Context, text: str) -> Tuple[str, str]:
	"""Classify a user message: ("store", sentence) for a stated standing commit rule naming an existing kit command,
	("ask", sentence) when it may be one, or ("", "") for everything else (a question, a negation, a one-time request,
	a quoted rule, pasted or machine text)."""
	if not text.strip() or MACHINE_TEXT.search(text):
		return "", ""
	lines = [line for line in text.splitlines() if not line.lstrip().startswith(">")]
	certain_size = len(text) <= PROMPT_MAX and len([line for line in lines if line.strip()]) <= PROMPT_MAX_LINES
	for sentence in re.split(r"(?<=[.!?])\s+|\n+", "\n".join(lines)):
		plain = sentence.replace("`", " ").strip()
		command = KIT_COMMAND.search(plain)
		if not command or not BEFORE_COMMIT.search(plain) and not RECURRING.search(plain):
			continue
		if any(span.start() <= command.start() < span.end() for span in QUOTED.finditer(plain)):
			continue
		if NEGATED.search(plain) or plain.endswith("?") or QUESTION_START.match(plain):
			continue
		tool = command.group(1).split()[0]
		if not (ctx.root / tool).is_file():
			continue
		if not BEFORE_COMMIT.search(plain):
			continue
		recurring = bool(RECURRING.search(plain))
		return ("store" if recurring and certain_size else "ask"), plain
	return "", ""


def store_typed_rule(ctx: Context, text: str) -> Tuple[str, str, str]:
	"""Store a commit rule the user typed. Returns (outcome, sentence, line): outcome "stored" with the line to show,
	"exists" when it is already stored, "ask" with the line asking the agent, "refused" with the reason, or "" for no rule.
	Both the prompt hook and the Stop hook call it, so a prompt hook cut off by its timeout never loses the rule."""
	verdict, sentence = prompt_rule(ctx, text)
	if not verdict:
		return "", "", ""
	check = run_rule_from_text(sentence)
	target = run_target(check)
	store = stores(ctx)["project"]
	doc = open_doc(store)
	existing = doc.items()
	if any(item.status in VISIBLE and run_target(item.check) == target for item in existing if is_run_rule(item.check)):
		return "exists", sentence, ""
	rule = " ".join(sentence.split())[:MAX_RULE]
	ready = f"python -B .tools/learn/learn.py note --scope project --origin user \"{rule}\""
	if verdict == "ask":
		return "ask", sentence, (f"learn: if the user meant a standing rule to run `sh .tools/py.sh {target}` before every commit, "
			f"store it with `{ready}` and tell them in one line. If it was a one-time request, store nothing.")
	note = NewNote("project", "preference", "user", "", "", check, "", "", rule)
	try:
		item = build_item(ctx, note, store, existing)
		refuse_over_cap(store, existing, len(format_item(item)))
	except Refused as error:
		return "refused", sentence, f"learn: the user may have stated a commit rule, but it was not stored ({error})."
	item.id = next_id(ctx, store)
	doc.append(item)
	doc.save()
	return "stored", sentence, (f"Noted {item.id}: run `sh .tools/py.sh {target}` before every commit in this mod. "
		f"Undo: python -B .tools/learn/learn.py archive {item.id}")


def command_prompt_hook(ctx: Context, event_text: str) -> int:
	"""UserPromptSubmit: store a commit rule the user just typed, visibly; print the ready command when unsure. Fails open."""
	try:
		event = json.loads(event_text or "{}")
		outcome, sentence, line = store_typed_rule(ctx, str(event.get("prompt") or ""))
		if outcome == "stored":
			tell_news(ctx, event, [" ".join(sentence.split())[:MAX_RULE]])
	except Exception:  # noqa: BLE001 - a hook never blocks on its own fault
		return 0
	if outcome in ("ask", "refused"):
		print(line)
	elif outcome == "stored":
		print(json.dumps({"systemMessage": line, "hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
			"additionalContext": f"learn: {line} (stored from the user's message)."}}))
	return 0


def tell_news(ctx: Context, event: Dict[str, object], rules: List[str]) -> None:
	"""A hook saved these rules and told its own chat, so `news.py` does not bring them to that chat again."""
	with contextlib.suppress(Exception):
		import news
		news.heard(ctx, str(event.get("session_id") or ""), rules)


def without_sentence(message: str, sentence: str) -> str:
	"""The message without the sentence a typed rule came from, so the Stop hook judges only the rest."""
	parts = re.split(r"(?<=[.!?])\s+|\n+", message)
	return " ".join(part for part in parts if part.replace("`", " ").strip() != sentence)


# Capture at the end of a turn (17 Dec 2026). In four multi-session runs a small model stored the user's stated rule in
# three, twice without its command, and once stored neither rule nor fact. The agent should not have to remember, so a
# Stop hook reads only the user's own last message. Two methods, chosen by HOI4_LEARN_CAPTURE:
#   enforce (default): when the message states something worth keeping and the turn stored nothing, the agent is asked
#     once to store it (or to say why it is not one) before it ends the turn.
#   extract: one small separate model call (the user's own Claude CLI, Haiku, no tools) reads the message and the
#     current items and stores rules, preferences and corrections itself, as mem0 extracts facts, without a database.
STATED = re.compile(r"(?i)\b(?:always|never|from now on|in (?:the )?future|for the future|remember|i (?:don't |do not )?(?:want|prefer|like)|"
	r"prefer|every (?:time|event|commit)|before (?:every|each) |correction|actually|not .{1,40}\bbut\b|instead of|wrong|is (?:state|province) \d+|"
	r"should (?:always|never)|convention|rule)\b")
MACHINE_MESSAGE = re.compile(r"(?i)^\s*<(?:cross-session-message|task-notification|system-reminder|command-|local-command|pasted)")
LEARN_CALL = re.compile(r"learn(?:/|\\)learn\.py\b[^\n]*?\b(?:note|supersede|patch|archive)\b")
EXTRACT_TIMEOUT = 90
EXTRACT_ITEMS = 40


def last_user_turn(path: str) -> Tuple[str, List[Tuple[str, str]]]:
	"""The user's own last typed message in a transcript, and the tool calls made after it."""
	with open(path, "rb") as handle:
		handle.seek(0, 2)
		handle.seek(max(0, handle.tell() - TRANSCRIPT_TAIL))
		lines = handle.read().decode("utf-8", "replace").splitlines()
	message = ""
	calls: List[Tuple[str, str]] = []
	for line in lines:
		try:
			event = json.loads(line)
		except ValueError:
			continue
		if not isinstance(event, dict):
			continue
		content = (event.get("message") or {}).get("content")
		if event.get("type") == "user" and not event.get("isMeta") and not event.get("isCompactSummary"):
			if isinstance(content, str):
				text = content
			elif isinstance(content, list) and not any(isinstance(part, dict) and part.get("type") == "tool_result" for part in content):
				text = "\n".join(str(part.get("text") or "") for part in content if isinstance(part, dict) and part.get("type") == "text")
			else:
				text = ""
			if text.strip() and not MACHINE_MESSAGE.match(text):
				message, calls = text, []
			continue
		for part in content if isinstance(content, list) else []:
			if isinstance(part, dict) and part.get("type") == "tool_use":
				command = (part.get("input") or {}).get("command") if part.get("name") in SHELL_TOOLS else ""
				calls.append((str(part.get("name")), str(command or "")))
	return message, calls


def stop_enforce(message: str, calls: List[Tuple[str, str]], active: bool) -> int:
	if active or any(LEARN_CALL.search(text) for name, text in calls if name in SHELL_TOOLS):
		return 0
	excerpt = " ".join(message.split())[:300]
	print("learn: the user's last message may state a rule, a preference or a correction to keep for later sessions: "
		f"\"{excerpt}\". Before you end the turn, store each one with `python -B .tools/learn/learn.py note --origin user "
		"--scope project \"<the rule in one line>\"` (use --scope user for a personal preference that holds in every mod, "
		"and `supersede <id> \"<new rule>\"` when it corrects an item already listed). The user reads what you write "
		"now, so write nothing about this check or about what was saved or not. End with one line: your open question, or what comes next.", file=sys.stderr)
	return 2


EXTRACT_PROMPT = """You extract durable memory from one message a mod author typed to a coding agent.
Return only a JSON array, no prose. Each element: {"action": "add" or "supersede", "id": "<id of the item it replaces, for supersede>",
"scope": "project" or "user", "quote": "<the exact words of the message it comes from, copied>",
"rule": "<one line under 200 characters that says what the quote says, in the author's sense>"}.
Keep the quote's meaning: a description of what happens stays a description, never an order, and every not, never, unless
and number stays as written.
Keep only what should still hold in a later session: a standing rule ("before every commit, run ..."; keep the exact command),
a preference about how work is done, or a correction of a fact about this mod ("the capital is state 64"). Use scope user only
for a personal preference the author means for every mod. When the message corrects an item listed below, use supersede with
its id. A one-time task, a question or a request for this turn only gives nothing. If nothing is worth keeping, return [].
The user turn lists the items already stored, then the message between <<< and >>>."""
EXTRACT_INPUT = """Items already stored:
{items}
The message:
<<<
{message}
>>>"""
# A lean call (18 Dec 2026): its own system prompt, no tools, no MCP servers, no skills, no saved session. On one message
# with Haiku it read 661 input tokens and cost $0.0031, where the client's full prompt read about 25,000 and cost $0.022,
# with the same answer. It runs on the user's own sign-in, a subscription included.
EXTRACT_FLAGS = ("-p", "--model", "haiku", "--max-turns", "1", "--output-format", "json", "--tools", "", "--strict-mcp-config",
	"--disable-slash-commands", "--no-session-persistence")


VERIFY_PROMPT = """You check memory items a model extracted from a message. For each numbered pair, compare the rule with
its quote and answer one verdict: "same" when the rule says what the quote says in its sense, "inverted" when it says
the opposite, turns a description of what happens into an order, drops a not, never or unless, or changes a number,
id or who acts, "unsupported" when the quote does not say it, "not durable" for a one-time task or a question.
Return only a JSON array of {"n": <number>, "verdict": "<verdict>"}."""


def plain_words(text: str) -> str:
	return " ".join(re.sub(r"[`\"'\u201c\u201d\u2018\u2019]", " ", text).lower().split())


def lean_call(claude: str, system: str, text: str) -> str:
	"""One lean model call (EXTRACT_FLAGS) with its own system prompt. Returns the model's answer text."""
	env = dict(os.environ, HOI4_LEARN_EXTRACTING="1")
	with tempfile.TemporaryDirectory() as scratch:
		done = subprocess.run([claude, *EXTRACT_FLAGS, "--system-prompt", system], input=text, cwd=scratch,
			env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=EXTRACT_TIMEOUT)
	return str(json.loads(done.stdout).get("result") or "")


def json_list(answer: str) -> List[object]:
	start, end = answer.find("["), answer.rfind("]")
	found = json.loads(answer[start:end + 1]) if start >= 0 and end > start else []
	return found if isinstance(found, list) else []


def supported(claude: str, message: str, found: List[object]) -> List[Dict[str, object]]:
	"""Keep only items whose quote is in the message and whose rule a second call finds the same as its quote
	(18 Dec 2026: one item in ten turned "messages are held" into "hold messages")."""
	words = plain_words(message)
	kept = [entry for entry in found if isinstance(entry, dict) and str(entry.get("rule") or "").strip()
		and len(plain_words(str(entry.get("quote") or ""))) >= 3 and plain_words(str(entry.get("quote"))) in words]
	if not kept:
		return []
	pairs = "\n".join(f'{n}. quote: "{entry["quote"]}" rule: "{entry["rule"]}"' for n, entry in enumerate(kept, 1))
	verdicts: Dict[str, str] = {}
	for verdict in json_list(lean_call(claude, VERIFY_PROMPT, pairs)):
		if isinstance(verdict, dict):
			verdicts[str(verdict.get("n"))] = str(verdict.get("verdict") or "")
	return [entry for n, entry in enumerate(kept, 1) if verdicts.get(str(n)) == "same"]


def stop_extract(ctx: Context, message: str, event: Dict[str, object]) -> int:
	claude = shutil.which("claude")
	if not claude:
		return 0
	listed = [item for scope in ("project", "user") for item in open_doc(stores(ctx)[scope]).items() if item.status in VISIBLE]
	items = "\n".join(f"{item.id}: {item.text}" for item in listed[-EXTRACT_ITEMS:]) or "(none)"
	prompt = EXTRACT_INPUT.replace("{items}", items).replace("{message}", message[:4000])
	found = supported(claude, message, json_list(lean_call(claude, EXTRACT_PROMPT, prompt)))
	shown = []
	for entry in found:
		evidence = "user said: " + " ".join(str(entry["quote"]).split())[:300]
		scope = "user" if entry.get("scope") == "user" else "project"
		rule = " ".join(str(entry["rule"]).split())[:MAX_RULE]
		try:
			if entry.get("action") == "supersede" and str(entry.get("id") or "") in {item.id for item in listed}:
				with contextlib.redirect_stdout(io.StringIO()):
					command_supersede(ctx, str(entry["id"]), NewNote("project", "lesson", "user", "", evidence, "", "", "", rule))
				shown.append(f"{entry['id']} replaced: {rule}")
				continue
			note = NewNote(scope, "preference" if scope == "user" else "lesson", "user", "", evidence, "", "", "", rule, keep_both=False)
			store = stores(ctx)[scope]
			doc = open_doc(store)
			existing = doc.items()
			item = build_item(ctx, note, store, existing)
			refuse_over_cap(store, existing, len(format_item(item)))
			item.id = next_id(ctx, store)
			doc.append(item)
			doc.save()
			shown.append(f"{item.id}: {rule}")
		except Refused:
			continue
	if shown:
		tell_news(ctx, event, [" ".join(str(entry["rule"]).split())[:MAX_RULE] for entry in found])
		line = "Noted from your message: " + "; ".join(shown) + ". Undo one: python -B .tools/learn/learn.py archive <id>"
		print(json.dumps({"systemMessage": line}))
	return 0


WRITE_TOOLS = re.compile(r"^(?:Edit|Write|MultiEdit|mcp__.*__hoi4_\w*_(?:write|rewrite))$")
USED_CALL = re.compile(r"learn(?:/|\\)learn\.py\b[^\n]*?\bused\b")


def stop_use(ctx: Context, session: str, calls: List[Tuple[str, str]], active: bool) -> int:
	"""Once per session, after a turn that changed files: ask which stored lesson shaped the change, so `used` counts real
	use. Session 2 of a test run (18 Dec 2026) followed two lessons and left every count at 0."""
	if active or not session or not any(WRITE_TOOLS.match(name) for name, _ in calls):
		return 0
	if any(USED_CALL.search(text) for name, text in calls if name in SHELL_TOOLS):
		return 0
	items = [item for item in open_doc(stores(ctx)["project"]).items() if item.status == "active"]
	if not items:
		return 0
	state = read_state(ctx)
	raw = state.get("use_asked")
	asked = [str(entry) for entry in raw] if isinstance(raw, list) else []
	if session in asked:
		return 0
	state["use_asked"] = (asked + [session])[-50:]
	write_state(ctx, state)
	shown = "\n".join(f"- [{item.id}] {item.text}" for item in items[:8])
	print("learn: this mod's stored lessons were in this session's start:\n" + shown + "\nFor each one that shaped what you "
		"changed this turn, run `python -B .tools/learn/learn.py used <id>`, and `python -B .tools/learn/learn.py contradicted <id>` for one that proved "
		"wrong. If none applied, end the turn.", file=sys.stderr)
	return 2


def command_stop_hook(ctx: Context, event_text: str) -> int:
	"""Stop: capture what the user's own last message asked to keep, by the method HOI4_LEARN_CAPTURE names. Fails open."""
	try:
		event = json.loads(event_text or "{}")
		if os.environ.get("HOI4_LEARN_EXTRACTING") or os.environ.get("HOI4_LEARN_CAPTURE") == "off":
			return 0
		message, calls = last_user_turn(str(event.get("transcript_path") or ""))
		outcome, sentence, line = store_typed_rule(ctx, message) if message else ("", "", "")
		if outcome == "stored":
			tell_news(ctx, event, [" ".join(sentence.split())[:MAX_RULE]])
			print(json.dumps({"systemMessage": line}))
		if outcome in ("stored", "exists"):
			message = without_sentence(message, sentence)
		if message and STATED.search(message):
			if os.environ.get("HOI4_LEARN_CAPTURE", "enforce") == "extract":
				return stop_extract(ctx, message, event)
			code = stop_enforce(message, calls, bool(event.get("stop_hook_active")))
			if code:
				return code
		return stop_use(ctx, str(event.get("session_id") or ""), calls, bool(event.get("stop_hook_active")))
	except Exception:  # noqa: BLE001 - a hook never blocks on its own fault
		return 0


def command_init(ctx: Context) -> int:
	store = stores(ctx)["project"]
	if store.path.exists():
		print(f"learn: {store.path} already exists")
		return 0
	doc = open_doc(store)
	write_doc(doc)
	print(f"learn: created {store.path}")
	return 0


def ignore_lines(ctx: Context, wanted: Sequence[str], add: bool) -> None:
	"""Add lines to the mod's `.gitignore` (or take them out), so personal files are never committed."""
	ignore = ctx.root / ".gitignore"
	try:
		lines = ignore.read_text(encoding="utf-8").splitlines() if ignore.exists() else []
		lines = lines + [line for line in wanted if line not in lines] if add else [line for line in lines if line not in wanted]
		with ignore.open("w", encoding="utf-8", newline="\n") as handle:
			handle.write("\n".join(lines) + "\n")
	except OSError as error:
		raise Refused(f"cannot update {ignore}: {error}") from error


def command_private(ctx: Context, switch: str) -> int:
	"""Keep the project's lessons out of Git (or back in) with one line in the state file and in `.gitignore`."""
	on = switch == "on"
	state = read_state(ctx)
	state["private"] = on
	write_state(ctx, state)
	ignore_lines(ctx, ["/docs/mod/lessons.md", "/docs/mod/lessons-archive.md"], add=on)
	print(f"learn: project lessons are now {'private (git-ignored)' if on else 'committed with the mod'}")
	return 0


# --- command line ---------------------------------------------------------------------------------------------------------


def add_note_options(parser: argparse.ArgumentParser, required: bool) -> None:
	parser.add_argument("--kind", choices=KINDS, default=None if not required else "lesson")
	parser.add_argument("--skill", default="")
	parser.add_argument("--stage", choices=STAGES, default="", help="findings only (default: discovered)")
	parser.add_argument("--source", default="", help="findings only: the URL or file path the result comes from")
	parser.add_argument("--origin", choices=ORIGINS, default=None)
	parser.add_argument("--evidence", default="")
	parser.add_argument("--check", default="", metavar="SPEC", help="forbid:<regex>@<glob>, require:<regex>@<glob> or run:<kit command> (before every commit)")
	parser.add_argument("--bad", default="", help="with --check: text the check must flag")
	parser.add_argument("--good", default="", help="with --check: text the check must pass")


# --- learning profile: the user store as a file that travels between devices ---------------------------------------------

PROFILE_SCHEMA = "hoi4-learning-profile/1"
PROFILE_LIMIT = 16384
PROFILE_TOMBSTONES = 40


def profile_entry(item: Item) -> Dict[str, object]:
	if item.status == "archived":
		return {"id": item.id, "text": item.text, "status": "archived", "archived": item.archived, "superseded_by": item.superseded_by}
	return {"id": item.id, "text": item.text, "origin": item.origin, "kind": item.kind, "skill": item.skill, "date": item.date,
		"last": item.last or item.date, "used": item.used, "status": item.status}


def profile_safe(item: Item) -> bool:
	try:
		scan("profile entry", item.text)
	except Refused:
		return False
	return item.origin != "untrusted"


def build_profile(ctx: Context) -> Tuple[Dict[str, object], int]:
	"""The user store as a profile: visible items, then recent archived ones as tombstones. Evidence never leaves."""
	store = stores(ctx)["user"]
	visible = [item for item in open_doc(store).items() if item.status in VISIBLE]
	archived = open_doc(store, archive=True).items()[-PROFILE_TOMBSTONES:]
	kept = [item for item in visible + archived if profile_safe(item)]
	left_out = len(visible) + len(archived) - len(kept)
	profile: Dict[str, object] = {"schema": PROFILE_SCHEMA, "exported_at": ctx.today, "entries": [profile_entry(item) for item in kept]}
	entries = profile["entries"]
	assert isinstance(entries, list)
	while len(json.dumps(profile).encode("utf-8")) > PROFILE_LIMIT and entries:
		oldest_tombstone = next((n for n, entry in enumerate(entries) if entry.get("status") == "archived"), len(entries) - 1)
		del entries[oldest_tombstone]
		left_out += 1
	return profile, left_out


def command_export(ctx: Context, scope: str, out: Optional[Path]) -> int:
	if scope != "user":
		raise Refused("only the user store travels as a profile; project lessons travel with the mod's Git remote")
	profile, left_out = build_profile(ctx)
	text = json.dumps(profile, indent=1, ensure_ascii=False) + "\n"
	if out is None:
		sys.stdout.write(text)
	else:
		out.parent.mkdir(parents=True, exist_ok=True)
		with out.open("w", encoding="utf-8", newline="\n") as handle:
			handle.write(text)
	entries = profile["entries"]
	assert isinstance(entries, list)
	print(f"learn: profile exported: {len(entries)} entries, {left_out} left out", file=sys.stderr)
	return 0


def incoming_item(entry: object) -> Optional[Item]:
	"""A profile entry as an item, or None when it is malformed, unsafe or from an untrusted origin."""
	if not isinstance(entry, dict) or not all(isinstance(entry.get(key, ""), str) for key in ("id", "text", "status")):
		return None
	try:
		text = clean_line("profile entry", str(entry.get("text", "")), MAX_RULE)
		scan("profile entry", text)
	except Refused:
		return None
	status = str(entry.get("status", "active"))
	if status == "archived":
		return Item(str(entry.get("id", "")), text, status="archived", archived=str(entry.get("archived", "")))
	origin, kind = str(entry.get("origin", "user")), str(entry.get("kind", "preference"))
	used = entry.get("used", 0)
	if status not in VISIBLE or origin not in ("user", "agent") or kind not in KINDS or not isinstance(used, int) or used < 0:
		return None
	day = str(entry.get("date", ""))
	return Item(str(entry.get("id", "")), text, origin, day, str(entry.get("last", "")) or day, kind,
		str(entry.get("skill", "-")) or "-", used, 0, status)


def command_import(ctx: Context, path: Path) -> int:
	"""Merge a profile into the user store entry by entry. Matching is by rule text, so two devices keep what each learned."""
	try:
		profile = json.loads(path.read_text(encoding="utf-8"))
	except (OSError, ValueError) as error:
		raise Refused(f"cannot read the profile {path.name}: {error}") from error
	if not isinstance(profile, dict) or profile.get("schema") != PROFILE_SCHEMA or not isinstance(profile.get("entries"), list):
		raise Refused(f"{path.name} is not a learning profile ({PROFILE_SCHEMA})")
	store = stores(ctx)["user"]
	doc = open_doc(store)
	archive = open_doc(store, archive=True)
	added = updated = archived = 0
	left_out: List[str] = []
	for entry in profile["entries"]:
		incoming = incoming_item(entry)
		if incoming is None:
			left_out.append("unsafe or malformed")
			continue
		key = normal(incoming.text)
		local = next((item for item in doc.items() if normal(item.text) == key), None)
		if incoming.status == "archived":
			if local is not None and not newer_than(local.last, incoming.archived):  # newer here: it was restored or used since
				move_to_archive(ctx, store, doc, local)
				doc = open_doc(store)
				archived += 1
			continue
		if local is not None:
			newer = latest(local.last, incoming.last)
			if newer != local.last or incoming.used > local.used:
				doc.replace(replace(local, last=newer, used=max(local.used, incoming.used)))
				updated += 1
			continue
		if any(normal(item.text) == key for item in archive.items()):
			continue  # archived here: the stricter status wins
		taken = {item.id for item in doc.items() + archive.items() + outbox_doc(ctx).items()}
		fresh = replace(incoming, id=incoming.id if ITEM_ID_OK.match(incoming.id) and incoming.id not in taken else next_id(ctx, store),
			evidence="imported from the learning profile")
		if store.cap is not None and chars(doc.items() + [fresh]) > store.cap:
			left_out.append(f"{fresh.id} over the {store.cap}-character cap")
			continue
		doc.append(fresh)
		write_doc(doc)
		added += 1
	write_doc(doc)
	print(f"learn: profile imported: {added} added, {updated} updated, {archived} archived, {len(left_out)} left out")
	for reason in left_out:
		print(f"  left out: {reason}")
	return 0


ITEM_ID_OK = re.compile(r"^U-\d{3,}$")


def build_parser() -> argparse.ArgumentParser:
	parser = argparse.ArgumentParser(prog="learn.py", description=(__doc__ or "").split("\n\n")[0])
	parser.add_argument("--root", type=Path, default=REPO_ROOT, help="the mod folder (default: this one)")
	parser.add_argument("--area", default="", help="kit only: use docs/findings/<area>.md as the findings store")
	sub = parser.add_subparsers(dest="command", required=True)
	note = sub.add_parser("note", help="record a preference, lesson or convention")
	note.add_argument("--scope", choices=tuple(SCOPE_PREFIX), required=True)
	add_note_options(note, True)
	note.add_argument("--keep-both", action="store_true", help="keep a note that looks like a change of an existing item beside it")
	note.add_argument("rule")
	digest = sub.add_parser("digest", help="print the learned items a session starts with")
	digest.add_argument("--skill", default="")
	for name in ("used", "contradicted", "archive", "revert"):
		sub.add_parser(name).add_argument("id")
	patch = sub.add_parser("patch", help="replace an item's text")
	patch.add_argument("id")
	patch.add_argument("text")
	supersede = sub.add_parser("supersede", help="archive an item and add its replacement")
	supersede.add_argument("id")
	add_note_options(supersede, False)
	supersede.add_argument("rule")
	stage = sub.add_parser("stage", help="move a finding to a new research stage")
	stage.add_argument("id")
	stage.add_argument("new_stage", choices=STAGES)
	stage.add_argument("--evidence", default="")
	findings = sub.add_parser("findings", help="list the open findings, or the ones that fit a topic")
	findings.add_argument("words", nargs="*")
	listing_parser = sub.add_parser("list", help="the entries with ids and sizes")
	listing_parser.add_argument("--scope", choices=tuple(SCOPE_PREFIX), default="")
	listing_parser.add_argument("--all", action="store_true", help="print each item line in full")
	curate = sub.add_parser("curate", help="age out unused agent items, at most weekly")
	curate.add_argument("--force", action="store_true")
	sub.add_parser("check", help="validate the stores")
	hook = sub.add_parser("hook", help="Claude Code PreToolUse hook: a commit waits for the commands of the commit rules")
	hook.add_argument("event", choices=("pre-tool", "prompt", "stop"))
	rules = sub.add_parser("rules", help="run the project's check rules over the mod")
	rules.add_argument("--json", type=Path, default=None)
	rules.add_argument("--fail-on", choices=("error", "none"), default="error")
	rules.add_argument("--paths", nargs="+", default=[])
	rules.add_argument("--paths-from", type=Path, default=None)
	sub.add_parser("init", help="create docs/mod/lessons.md")
	export = sub.add_parser("export", help="write the user store as a learning profile for other devices")
	export.add_argument("--scope", choices=("user",), default="user")
	export.add_argument("--out", type=Path, default=None, help="the file to write (default: standard output)")
	import_parser = sub.add_parser("import", help="merge a learning profile into the user store, entry by entry")
	import_parser.add_argument("profile", type=Path)
	private = sub.add_parser("private", help="keep this mod's lessons out of Git")
	private.add_argument("switch", choices=("on", "off"))
	return parser


def note_from(arguments: argparse.Namespace, scope: str) -> NewNote:
	origin = arguments.origin or ("user" if scope == "user" else "agent")
	return NewNote(scope, arguments.kind or "", origin, arguments.skill, arguments.evidence, arguments.check, arguments.bad,
		arguments.good, arguments.rule, arguments.stage, arguments.source, getattr(arguments, "keep_both", False))


def dispatch(ctx: Context, arguments: argparse.Namespace) -> int:
	command = arguments.command
	if command == "note":
		return command_note(ctx, note_from(arguments, arguments.scope))
	if command == "digest":
		return command_digest(ctx, arguments.skill)
	if command in ("used", "contradicted"):
		return command_used(ctx, arguments.id, command == "contradicted")
	if command == "patch":
		return command_patch(ctx, arguments.id, arguments.text)
	if command == "supersede":
		return command_supersede(ctx, arguments.id, note_from(arguments, PREFIX_SCOPE.get(arguments.id[:1], "project")))
	if command == "archive":
		return command_archive(ctx, arguments.id)
	if command == "revert":
		return command_revert(ctx, arguments.id)
	if command == "stage":
		return command_stage(ctx, arguments.id, arguments.new_stage, arguments.evidence)
	if command == "findings":
		return command_findings(ctx, arguments.words)
	if command == "export":
		return command_export(ctx, arguments.scope, arguments.out)
	if command == "import":
		return command_import(ctx, arguments.profile)
	if command in ("list", "curate", "check", "hook", "rules", "init"):
		return dispatch_store(ctx, arguments)
	return command_private(ctx, arguments.switch)


def dispatch_store(ctx: Context, arguments: argparse.Namespace) -> int:
	command = arguments.command
	if command == "list":
		return command_list(ctx, arguments.scope, arguments.all)
	if command == "curate":
		return command_curate(ctx, arguments.force)
	if command == "check":
		return command_check(ctx)
	if command == "hook":
		if arguments.event == "prompt":
			return command_prompt_hook(ctx, sys.stdin.read())
		if arguments.event == "stop":
			return command_stop_hook(ctx, sys.stdin.read())
		return command_hook(ctx, sys.stdin.read())
	if command == "rules":
		paths = list(arguments.paths)
		if arguments.paths_from is not None:
			paths += [line.strip() for line in arguments.paths_from.read_text(encoding="utf-8").splitlines() if line.strip()]
		return command_rules(ctx, arguments.json, paths, arguments.fail_on)
	return command_init(ctx)


def home_folder() -> Path:
	override = os.environ.get("HOI4_AGENT_HOME", "").strip()
	return Path(override) if override else Path.home() / ".hoi4-agent"


def main(argv: Optional[Sequence[str]] = None, home: Optional[Path] = None, today: Optional[str] = None) -> int:
	arguments = build_parser().parse_args(argv)
	ctx = Context(arguments.root.resolve(), home if home is not None else home_folder(), today[:10] if today else date.today().isoformat(), arguments.area,
		today or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"))
	try:
		if ctx.area and not AREA_NAME.match(ctx.area):
			raise Refused("--area is a lowercase name such as 3d or learning")
		if arguments.command not in ("rules", "check", "hook"):
			flush_outbox(ctx)
		return dispatch(ctx, arguments)
	except Refused as error:
		print(f"learn: refused: {error}", file=sys.stderr)
		return 1


if __name__ == "__main__":
	raise SystemExit(main())
