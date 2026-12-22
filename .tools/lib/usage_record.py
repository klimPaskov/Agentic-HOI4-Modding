"""Shared client library of the improvement loop (usage-record/1). Vendor this one file. It needs only the standard library.

Contract: docs/02-architecture/improvement-loop-contract.md in hoi4-factory. Schema: improvement/schema/usage-record-1.json.

	from usage_record import make_record, emit, send
	record = make_record("kit", "2.4.0", task_category="focus_tree", request_shape="broad_idea",
		autonomy="interactive", outcome="worked", note="The user wanted ...", workspace=Path("."))
	emit(record)      # appends to the outbox only when the user said yes (share_usage_data is true)
	send()            # posts the outbox, moves what was accepted to sent.jsonl

Command line: python usage_record.py status | on | off | reset | send | show
"""
from __future__ import annotations

import json
import os
import platform
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

SCHEMA = "usage-record/1"
VERSION = "1.0.0"
# Where reports go, only after the user said yes. When HOI4_USAGE_ENDPOINT is set to nothing, nothing is sent from here.
ENDPOINT = os.environ.get("HOI4_USAGE_ENDPOINT", "https://records.hoi4factory.app/v1/records")
SETTING = "share_usage_data"
MAX_BYTES = 4096
NOTE_MAX = 160
OUTBOX_MAX_RECORDS = 1000
OUTBOX_MAX_DAYS = 30
BATCH = 50

CONSENT_PARAGRAPH = (
	"Help improve these tools. When this is on, the tools send short anonymous reports: the kind of task, whether it worked, "
	"which tool step failed with its error code, counts such as retries, your system and agent type, a random id you can reset, "
	"and sometimes one generic sentence about a feature you missed, shown to you first. They never send your prompts or "
	"conversations, your mod's files or names, file paths, account names or keys. Reports are kept for 180 days. You can turn "
	"this off at any time, and ~/.hoi4-agent/usage-data/sent.jsonl lists every report sent.")

CLIENTS = ("setup", "kit", "agent_tools", "imagegen", "live_tools", "chaosx")
OS_VALUES = ("windows", "macos", "linux")
AGENT_CLIENTS = ("claude_code", "codex", "other", "none")
MODEL_FAMILIES = ("haiku", "sonnet", "opus", "fable", "gpt", "other", "none")
TASK_CATEGORIES = ("country_setup", "focus_tree", "events", "decisions", "ideas", "technology", "characters", "map",
	"localisation", "interface", "graphics", "portraits", "units_3d", "ai", "balance", "compatibility", "crash_debug",
	"live_testing", "install_setup", "release", "explain", "other")
REQUEST_SHAPES = ("broad_idea", "detailed_spec", "fix", "question", "continue", "review")
AUTONOMY = ("interactive", "balanced", "autonomous")
OUTCOMES = ("worked", "worked_after_retry", "refused", "failed", "abandoned")
CORRECTIONS = ("ignored_instruction", "wrong_target", "too_many_questions", "stopped_early", "broke_mod", "other")
COUNTS = ("tool_calls", "retries", "turns", "duration_s")

ENUMS = {"client": CLIENTS, "os": OS_VALUES, "agent_client": AGENT_CLIENTS, "model_family": MODEL_FAMILIES,
	"task_category": TASK_CATEGORIES, "request_shape": REQUEST_SHAPES, "autonomy": AUTONOMY, "outcome": OUTCOMES}
REQUIRED = ("schema", "record_id", "install_id", "client", "client_version", "os", "agent_client", "model_family",
	"task_category", "request_shape", "autonomy", "outcome")
OPTIONAL = ("tools_used", "faults", "failed_checks", "corrections", "counts", "missing_capability", "note", "enhancement")

# The repository of each client: where its faults and enhancement requests are filed.
REPOSITORIES = {
	"kit": "hoops-mccann-dev/Agentic-HOI4-Modding",
	"agent_tools": "hoops-mccann-dev/hoi4-agent-tools",
	"imagegen": "hoops-mccann-dev/hoi4-imagegen-mcp",
	"live_tools": "hoops-mccann-dev/HOI4-Live-Tools",
	"setup": "hoops-mccann-dev/HOI4-Mod-Setup",
	"chaosx": "hoops-mccann-dev/chaosx-discord-bot",
}

# An enhancement request is grouped by its ask: one to six lower-case words joined by underscores, letters only, so it
# cannot carry a path, a number, a link or a token. ask_key makes it from a sentence the same way on every client and in
# the loop, so the same wish written twice lands in the same group.
ASK = re.compile(r"^[a-z]{2,24}(?:_[a-z]{2,24}){0,5}$")
ASK_MAX = 64
ASK_WORDS = 6
ASK_STOP_WORDS = frozenset((
	"a", "an", "the", "user", "users", "wanted", "wants", "want", "would", "like", "needs", "need", "needed", "to", "be",
	"able", "from", "of", "for", "with", "and", "or", "in", "on", "at", "by", "that", "this", "these", "those", "it", "its",
	"their", "there", "is", "are", "was", "were", "can", "could", "should", "will", "may", "might", "some", "any", "more",
	"way", "his", "her", "them", "they", "we", "you", "me", "my", "our", "your", "so", "as", "into", "also", "please",
	"feature", "features", "support", "supports", "add", "adds", "adding", "added", "option", "options", "ability",
	"allow", "allows", "let", "lets", "new", "tool", "tools", "skill", "skills", "agent", "agents", "mod", "mods", "hoi",
	"thing", "things", "something", "get", "gets", "make", "makes", "making", "made", "have", "has", "had", "do", "does",
	"did", "asked", "asks", "ask", "request", "requested", "wish", "wished", "one", "own", "which", "what", "when"))

NAME = re.compile(r"^[A-Za-z0-9_:.-]{1,64}$")
UUID4 = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
SEMVER = re.compile(r"^(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})(-[0-9A-Za-z.-]{1,32})?$")

# The pattern part of the note filter. The Worker repeats it. The workspace part below runs only on the user's machine.
NOTE_PATTERNS: Tuple[Tuple[str, "re.Pattern[str]"], ...] = (
	("a path", re.compile(r"[A-Za-z]:[\\/]|\\\\|(?:^|\s)~?/[\w.-]+|\w[\\/]\w")),
	("a file name", re.compile(r"\b[\w-]+\.[A-Za-z]{2,5}\b(?!\.)")),
	("a link", re.compile(r"https?://|\bwww\.|\b[\w-]+\.(?:com|org|net|io|dev|gg|app)\b", re.IGNORECASE)),
	("an email address", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
	("a handle or mention", re.compile(r"(?<![\w])@\w|<@!?\d+>")),
	("a long number", re.compile(r"\d{7,}")),
	("a token-shaped string", re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{8,}|\bgh[pousr]_[A-Za-z0-9]{10,}|github_pat_|"
		r"\bxox[abprs]-|\bAKIA[0-9A-Z]{12,}|\beyJ[A-Za-z0-9_-]{8,}")),
)
COMMON_NAME_WORDS = frozenset(("kingdom", "empire", "republic", "union", "states", "state", "world", "wars", "mods",
	"reborn", "redux", "rework", "reworked", "expanded", "expansion", "overhaul", "historical", "history", "alternate",
	"great", "total", "conversion", "events", "event", "focus", "tree", "trees", "national", "country", "countries",
	"court", "crown", "flag", "flags", "ideas", "decisions", "patch", "submod", "with", "from", "into", "core"))
SECRET_RUN = re.compile(r"[A-Za-z0-9_+/=-]{20,}")


def _now() -> datetime:
	return datetime.now(timezone.utc)


def home_dir(home: Optional[Path] = None) -> Path:
	"""The folder that holds settings.json and usage-data/: ~/.hoi4-agent, or HOI4_AGENT_HOME for tests."""
	if home is not None:
		return Path(home)
	override = os.environ.get("HOI4_AGENT_HOME")
	return Path(override) if override else Path.home() / ".hoi4-agent"


def _settings_path(home: Optional[Path]) -> Path:
	return home_dir(home) / "settings.json"


def _data(home: Optional[Path]) -> Path:
	return home_dir(home) / "usage-data"


def read_settings(home: Optional[Path] = None) -> dict:
	path = _settings_path(home)
	try:
		value = json.loads(path.read_text(encoding="utf-8-sig"))
		return value if isinstance(value, dict) else {}
	except (OSError, ValueError):
		return {}


def _write_settings(settings: dict, home: Optional[Path]) -> None:
	path = _settings_path(home)
	path.parent.mkdir(parents=True, exist_ok=True)
	temp = path.with_suffix(".tmp")
	temp.write_text(json.dumps(settings, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
	os.replace(temp, path)


def consent(home: Optional[Path] = None) -> Optional[bool]:
	"""True or False once the user answered. None when the key is missing, which means nothing is written or sent."""
	value = read_settings(home).get(SETTING)
	return value if isinstance(value, bool) else None


def set_consent(value: bool, home: Optional[Path] = None) -> dict:
	"""Record the user's answer. Yes makes an install id when there is none. No empties the outbox."""
	settings = read_settings(home)
	settings[SETTING] = bool(value)
	if value and not UUID4.match(str(settings.get("install_id", ""))):
		settings["install_id"] = str(uuid.uuid4())
	_write_settings(settings, home)
	if not value:
		_outbox(home).unlink(missing_ok=True)
	return settings


def install_id(home: Optional[Path] = None) -> Optional[str]:
	value = read_settings(home).get("install_id")
	return value if isinstance(value, str) and UUID4.match(value) else None


def current_os() -> str:
	name = platform.system().lower()
	return "windows" if name.startswith("win") else "macos" if name == "darwin" else "linux"


def validate(record: object) -> List[str]:
	"""Every way the record breaks usage-record/1. An empty list means valid."""
	if not isinstance(record, dict):
		return ["the record is not an object"]
	problems: List[str] = []
	for key in record:
		if key not in REQUIRED and key not in OPTIONAL:
			problems.append(f"unknown field {key!r}")
	for key in REQUIRED:
		if key not in record:
			problems.append(f"missing field {key!r}")
	if "schema" in record and record["schema"] != SCHEMA:
		problems.append("schema is not usage-record/1")
	for key in ("record_id", "install_id"):
		if key in record and not (isinstance(record[key], str) and UUID4.match(record[key])):
			problems.append(f"{key} is not a random UUID")
	if "client_version" in record and not (isinstance(record["client_version"], str) and SEMVER.match(record["client_version"])):
		problems.append("client_version is not a version")
	for key, allowed in ENUMS.items():
		if key in record and record[key] not in allowed:
			problems.append(f"{key} is not one of the fixed values")
	for key, limit in (("tools_used", 30), ("failed_checks", 10)):
		if key in record:
			items = record[key]
			if not isinstance(items, list) or len(items) > limit or not all(isinstance(i, str) and NAME.match(i) for i in items):
				problems.append(f"{key} must be a list of at most {limit} names")
	if "faults" in record:
		faults = record["faults"]
		if not isinstance(faults, list) or len(faults) > 10:
			problems.append("faults must be a list of at most 10")
		else:
			for fault in faults:
				if not (isinstance(fault, dict) and set(fault) == {"tool", "code"}
						and all(isinstance(fault[k], str) and NAME.match(fault[k]) for k in ("tool", "code"))):
					problems.append("a fault must hold only a tool name and a code")
	for key, allowed in (("corrections", CORRECTIONS), ("counts", COUNTS)):
		if key in record:
			value = record[key]
			if not isinstance(value, dict):
				problems.append(f"{key} must be an object")
				continue
			for name, number in value.items():
				if name not in allowed:
					problems.append(f"{key} has an unknown kind {name!r}")
				elif isinstance(number, bool) or not isinstance(number, int) or not 0 <= number <= 1000000:
					problems.append(f"{key}.{name} must be a whole number from 0")
	if "missing_capability" in record and not isinstance(record["missing_capability"], bool):
		problems.append("missing_capability must be true or false")
	if "note" in record:
		note = record["note"]
		if not isinstance(note, str) or not 1 <= len(note) <= NOTE_MAX:
			problems.append(f"note must be text of 1 to {NOTE_MAX} characters")
		else:
			problems += [f"note holds {reason}" for reason in note_pattern_problems(note)]
	if "enhancement" in record:
		wish = record["enhancement"]
		if not (isinstance(wish, dict) and set(wish) == {"client", "ask"}):
			problems.append("enhancement must hold only a client and an ask")
		else:
			if wish["client"] not in CLIENTS:
				problems.append("enhancement.client is not one of the fixed values")
			if not (isinstance(wish["ask"], str) and len(wish["ask"]) <= ASK_MAX and ASK.match(wish["ask"])):
				problems.append("enhancement.ask must be one to six lower-case words joined by underscores")
	if len(json.dumps(record, ensure_ascii=False).encode("utf-8")) > MAX_BYTES:
		problems.append(f"the record is over {MAX_BYTES} bytes")
	return problems


def note_pattern_problems(text: str) -> List[str]:
	"""What the pattern part of the filter finds. The Worker runs the same checks."""
	found = [reason for reason, pattern in NOTE_PATTERNS if pattern.search(text)]
	for run in SECRET_RUN.findall(text):
		if re.search(r"[A-Za-z]", run) and re.search(r"\d", run):
			found.append("a token-shaped string")
			break
	return list(dict.fromkeys(found))


def workspace_words(root: Optional[Path]) -> List[str]:
	"""Names from the user's workspace that a note never carries: the mod's name and folder, the country tags it adds,
	its event namespaces and its focus tree ids. Same sources as the kit's report_fault.py."""
	if root is None:
		return []
	root = Path(root)
	words: List[str] = []

	def read(path: Path) -> str:
		try:
			return path.read_text(encoding="utf-8-sig", errors="replace")
		except OSError:
			return ""

	found = re.search(r'^\s*name\s*=\s*"([^"]+)"', read(root / "descriptor.mod"), re.MULTILINE)
	if found:
		words.append(found.group(1).strip())
	if len(root.name) >= 4 and root.name.lower() not in {"mod", "mods", "repo", "work", "project"}:
		words.append(root.name)
	tags = root / "common" / "country_tags"
	if tags.is_dir():
		for path in sorted(tags.glob("*.txt")):
			if path.name != "00_countries.txt":
				words += re.findall(r"^\s*([A-Z][A-Z0-9]{2})\s*=", read(path), re.MULTILINE)
	events = root / "events"
	if events.is_dir():
		for path in sorted(events.glob("*.txt")):
			words += re.findall(r"^\s*add_namespace\s*=\s*([A-Za-z0-9_]+)", read(path), re.MULTILINE)
	focus = root / "common" / "national_focus"
	if focus.is_dir():
		for path in sorted(focus.glob("*.txt")):
			words += re.findall(r"^\s*focus_tree\s*=\s*\{[^}]*?\bid\s*=\s*([A-Za-z0-9_]+)", read(path), re.MULTILINE | re.DOTALL)
	# Each distinctive part of a multi-word name too, so "Kingdom of Example" also stops a note that says "Example".
	parts = [p for w in words for p in re.split(r"[\s_.-]+", w) if len(p) >= 4 and p.lower() not in COMMON_NAME_WORDS]
	return [w for w in dict.fromkeys(words + parts) if len(w) >= 3]


def filter_note(text: str, workspace: Optional[Path] = None, extra_words: Sequence[str] = ()) -> Tuple[bool, List[str]]:
	"""Whether a note may be sent, and why not. Refuses paths, file names, links, emails, handles, long numbers, token
	shapes and every name from the workspace or extra_words. A refused note is dropped and the record still goes."""
	if not isinstance(text, str) or not text.strip():
		return False, ["the note is empty"]
	problems: List[str] = []
	if len(text) > NOTE_MAX:
		problems.append(f"the note is over {NOTE_MAX} characters")
	problems += note_pattern_problems(text)
	problems += _workspace_problems(text, workspace, extra_words)
	return not problems, problems


def _workspace_problems(text: str, workspace: Optional[Path], extra_words: Sequence[str]) -> List[str]:
	for word in list(workspace_words(workspace)) + [w for w in extra_words if w]:
		squeezed = word.replace(" ", "")
		if re.search(r"(?<![A-Za-z0-9])" + re.escape(word) + r"(?![A-Za-z0-9])", text, re.IGNORECASE) or (
				len(squeezed) >= 4 and squeezed.lower() in text.replace(" ", "").lower()):
			return ["a name from the workspace"]
	return []


ABSOLUTE_PATH = re.compile(r"[A-Za-z]:[\\/]|\\\\[\w.$-]|file://|(?:^|[\s\"'(`=])(?:~[\\/]|/(?:home|Users|root|mnt|tmp|var|opt|etc|private|Volumes|srv|media)\b)")


def filter_report(text: str, workspace: Optional[Path] = None, extra_words: Sequence[str] = ()) -> Tuple[bool, List[str]]:
	"""The note filter for a public fault report (the kit's report_fault.py). A report needs a reproduction, so it may
	be long and may name relative mod paths and file names such as common/ideas/abc_ideas.txt. Everything else stays
	refused: absolute paths, links, emails, handles, long numbers, token shapes and every name from the workspace."""
	if not isinstance(text, str) or not text.strip():
		return False, ["the report is empty"]
	problems: List[str] = []
	if ABSOLUTE_PATH.search(text):
		problems.append("an absolute path")
	problems += [reason for reason, pattern in NOTE_PATTERNS if reason not in ("a path", "a file name") and pattern.search(text)]
	for run in SECRET_RUN.findall(text):
		# A relative path or an identifier is not a secret: check each piece between slashes, underscores and dashes.
		# Named token prefixes (sk-, ghp_, github_pat_) are refused above whatever their length.
		for part in re.split(r"[/\\_-]", run):
			if len(part) >= 16 and re.search(r"[A-Za-z]", part) and re.search(r"\d", part):
				problems.append("a token-shaped string")
				break
	problems += _workspace_problems(text, workspace, extra_words)
	return not problems, list(dict.fromkeys(problems))


def _stem(word: str) -> str:
	if len(word) > 4 and word.endswith("ies"):
		return word[:-3] + "y"
	if len(word) > 5 and word.endswith("ing"):
		return word[:-3]
	if len(word) > 4 and word.endswith("ed") and not word.endswith("eed"):
		return word[:-2]
	if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
		return word[:-1]
	return word


def ask_key(text: Optional[str]) -> Optional[str]:
	"""The group key of an enhancement request: its first six content words, lower case, stemmed, in alphabetical
	order, joined by underscores. "The user wanted rivers drawn from a reference picture" and "Draw rivers from a
	reference picture" give the same key. None when the text holds no content word."""
	if not isinstance(text, str):
		return None
	words: List[str] = []
	for raw in re.findall(r"[A-Za-z]+", text):
		word = raw.lower()
		if word in ASK_STOP_WORDS or not 2 <= len(word) <= 24:
			continue
		word = _stem(word)
		if word not in words and word not in ASK_STOP_WORDS:
			words.append(word)
		if len(words) == ASK_WORDS:
			break
	key = "_".join(sorted(words))
	while len(key) > ASK_MAX:
		key = key.rsplit("_", 1)[0]
	return key if key and ASK.match(key) else None


def ask_words(key: str) -> str:
	return key.replace("_", " ")


def enhancement_signature(client: str, key: str) -> str:
	"""The loop-signature of an enhancement: the same line the weekly loop writes, so a user's request and the counts
	from usage records meet in one issue."""
	return f"enhancement|{client}|{key}"


def enhancement_request(client: str, ask: str, detail: str = "", workspace: Optional[Path] = None,
		extra_words: Sequence[str] = ()) -> Tuple[Optional[dict], List[str]]:
	"""A user-written enhancement request as an issue draft for the client's repository, or None and the reasons it is
	refused. The ask is one generic sentence and passes the note filter. The optional detail passes the report filter,
	so it may name relative mod paths. Neither may hold a name from the workspace. The draft carries the label
	`enhancement`, never `bug`, and the loop-signature line that the weekly loop joins its counts to."""
	problems: List[str] = []
	if client not in REPOSITORIES:
		problems.append("the client is not one of the tools with a repository")
	_, reasons = filter_note(ask, workspace, extra_words)
	problems += [f"the ask: {r}" for r in reasons]
	if detail.strip():
		_, reasons = filter_report(detail, workspace, extra_words)
		problems += [f"the detail: {r}" for r in reasons]
	key = ask_key(ask) if not problems else None
	if not problems and key is None:
		problems.append("the ask has no words that say what is wanted")
	if problems:
		return None, problems
	signature = enhancement_signature(client, key)
	sentence = " ".join(ask.split())
	title = "Enhancement: " + (sentence if len(sentence) <= 90 else sentence[:87].rstrip() + "...")
	body = "\n".join(["## What is asked", "", sentence, ""]
		+ (["## Why", "", detail.strip(), ""] if detail.strip() else [])
		+ ["This is an enhancement request, not a fault. It waits for the maintainer, and the improvement loop's fixer never",
			"starts work on it by itself. The weekly loop adds how many users asked for the same thing.", "",
			"loop-request: user", f"<!-- loop-signature: {signature} -->", f"loop-signature: {signature}"])
	return {"repo": REPOSITORIES[client], "title": title, "body": body + "\n", "labels": ["enhancement"],
		"signature": signature}, []


def also_asked_comment(signature: str) -> str:
	"""The comment a client adds to an open enhancement issue with the same signature instead of filing a second one.
	The weekly loop counts these lines."""
	return f"Another user asks for this too.\n\nloop-also-asked: {signature}\n"


def make_record(client: str, client_version: str, *, task_category: str = "other", request_shape: str = "question",
		autonomy: str = "interactive", outcome: str = "worked", agent_client: str = "none", model_family: str = "none",
		note: Optional[str] = None, workspace: Optional[Path] = None, extra_words: Sequence[str] = (),
		home: Optional[Path] = None, known_tools: Optional[Iterable[str]] = None, enhancement_for: Optional[str] = None,
		ask: Optional[str] = None, **fields) -> dict:
	"""Build a record. A note that fails filter_note is dropped. A tool name outside known_tools becomes `other`, so
	the name of a user's own tool never leaves.

	enhancement_for names the tool (one of CLIENTS) a missed feature belongs to. The record then carries
	`enhancement` with the ask key made from `ask`, or from the note when no ask is given, and `missing_capability`.
	An ask whose words fail the note filter is dropped like a note, and the record still says a capability was missed."""
	record = {"schema": SCHEMA, "record_id": str(uuid.uuid4()), "install_id": install_id(home) or str(uuid.uuid4()),
		"client": client, "client_version": client_version, "os": current_os(), "agent_client": agent_client,
		"model_family": model_family, "task_category": task_category, "request_shape": request_shape,
		"autonomy": autonomy, "outcome": outcome}
	known = set(known_tools) if known_tools is not None else None

	def tool_name(name: str) -> str:
		return name if known is None or name in known else "other"

	for key, value in fields.items():
		if key == "tools_used":
			value = list(dict.fromkeys(tool_name(t) for t in value))[:30]
		elif key == "faults":
			value = [{"tool": tool_name(f["tool"]), "code": f["code"]} for f in value][:10]
		if value is not None:
			record[key] = value
	if note:
		ok, _ = filter_note(note, workspace, extra_words)
		if ok:
			record["note"] = note
	if enhancement_for is not None:
		if enhancement_for not in CLIENTS:
			raise ValueError(f"enhancement_for must be one of {', '.join(CLIENTS)}")
		record["missing_capability"] = True
		source = ask if ask else record.get("note")
		key = ask_key(source) if source and filter_note(source, workspace, extra_words)[0] else None
		if key and filter_note(ask_words(key), workspace, extra_words)[0]:
			record["enhancement"] = {"client": enhancement_for, "ask": key}
	return record


def _outbox(home: Optional[Path]) -> Path:
	return _data(home) / "outbox.jsonl"


def _sent(home: Optional[Path]) -> Path:
	return _data(home) / "sent.jsonl"


def _read_lines(path: Path) -> List[dict]:
	rows = []
	try:
		for line in path.read_text(encoding="utf-8").splitlines():
			try:
				row = json.loads(line)
			except ValueError:
				continue
			if isinstance(row, dict):
				rows.append(row)
	except OSError:
		pass
	return rows


def _write_lines(path: Path, rows: List[dict]) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	temp = path.with_suffix(".tmp")
	temp.write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows), encoding="utf-8", newline="\n")
	os.replace(temp, path)


def emit(record: dict, home: Optional[Path] = None) -> bool:
	"""Append the record to the outbox when the user said yes and it is valid. Returns whether it was written."""
	if consent(home) is not True or validate(record):
		return False
	row = {"queued": _now().strftime("%Y-%m-%d"), "record": record}
	rows = _trim(_read_lines(_outbox(home)) + [row])
	_write_lines(_outbox(home), rows)
	return True


def _trim(rows: List[dict]) -> List[dict]:
	oldest = (_now() - timedelta(days=OUTBOX_MAX_DAYS)).strftime("%Y-%m-%d")
	rows = [r for r in rows if str(r.get("queued", "")) >= oldest and isinstance(r.get("record"), dict)]
	return rows[-OUTBOX_MAX_RECORDS:]


Poster = Callable[[str, str, bytes], Tuple[int, dict]]


def _http(method: str, url: str, body: bytes) -> Tuple[int, dict]:
	import urllib.error
	import urllib.request
	request = urllib.request.Request(url, data=body or None, method=method,
		headers={"content-type": "application/json", "user-agent": f"hoi4-usage-record/{VERSION}"})
	try:
		with urllib.request.urlopen(request, timeout=10) as response:
			return response.status, json.loads(response.read() or b"{}")
	except urllib.error.HTTPError as error:
		try:
			return error.code, json.loads(error.read() or b"{}")
		except ValueError:
			return error.code, {}
	except (OSError, ValueError):
		return 0, {}


def send(home: Optional[Path] = None, endpoint: str = ENDPOINT, http: Poster = _http) -> dict:
	"""Post the outbox in batches. Accepted records move to sent.jsonl. Refused records are dropped, because they would
	be refused again. When the store is down, records stay for the next start. Never raises."""
	result = {"sent": 0, "refused": 0, "kept": 0, "status": "off"}
	if consent(home) is not True:
		_outbox(home).unlink(missing_ok=True)
		return result
	rows = _trim(_read_lines(_outbox(home)))
	if not endpoint:
		_write_lines(_outbox(home), rows)
		result.update(kept=len(rows), status="no address")
		return result
	result["status"] = "ok"
	kept: List[dict] = []
	sent: List[dict] = []
	for start in range(0, len(rows), BATCH):
		batch = rows[start:start + BATCH]
		if kept:
			kept += batch
			continue
		status, answer = http("POST", endpoint, json.dumps([r["record"] for r in batch]).encode("utf-8"))
		if status != 200:
			result["status"] = f"store unavailable ({status})" if status else "store unreachable"
			kept += batch
			continue
		refused = {item.get("index") for item in answer.get("refused", []) if isinstance(item, dict)}
		for index, row in enumerate(batch):
			if index in refused:
				result["refused"] += 1
			else:
				sent.append({"sent": _now().strftime("%Y-%m-%d"), "record": row["record"]})
	if sent:
		with _sent(home).open("a", encoding="utf-8", newline="\n") as handle:
			for row in sent:
				handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
	_write_lines(_outbox(home), kept)
	result["sent"], result["kept"] = len(sent), len(kept)
	return result


def reset(home: Optional[Path] = None, endpoint: str = ENDPOINT, http: Poster = _http) -> dict:
	"""Empty the outbox, ask the store to delete the old id's records, then make a new id."""
	old = install_id(home)
	_outbox(home).unlink(missing_ok=True)
	deleted: object = None
	if old and endpoint:
		status, answer = http("DELETE", endpoint + "?install_id=" + old, b"")
		deleted = answer.get("deleted") if status == 200 else f"not confirmed ({status})"
	settings = read_settings(home)
	settings["install_id"] = str(uuid.uuid4())
	_write_settings(settings, home)
	return {"old_deleted": deleted, "install_id": settings["install_id"]}


def main(argv: Sequence[str]) -> int:
	command = argv[0] if argv else "status"
	if command == "on":
		set_consent(True)
	elif command == "off":
		set_consent(False)
	elif command == "reset":
		print(json.dumps(reset()))
		return 0
	elif command == "send":
		print(json.dumps(send()))
		return 0
	elif command == "show":
		print(_sent(None).read_text(encoding="utf-8") if _sent(None).is_file() else "Nothing was sent.")
		return 0
	elif command != "status":
		print(__doc__)
		return 2
	state = consent()
	print(json.dumps({"share_usage_data": state, "install_id": install_id(), "pending": len(_read_lines(_outbox(None))),
		"sent_file": str(_sent(None))}))
	if state is None:
		print(CONSENT_PARAGRAPH)
	return 0


if __name__ == "__main__":
	sys.exit(main(sys.argv[1:]))
