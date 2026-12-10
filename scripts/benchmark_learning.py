#!/usr/bin/env python3
"""Multi-session learning benchmark: a correction given in session 1 must not be repeated in fresh later sessions.

	python scripts/benchmark_learning.py --template <Setup-made mod> --scenario scenario.json --out <run folder> --kit <kit checkout>
	python scripts/benchmark_learning.py ... --model haiku --turns 30 --arms learning,control
	python scripts/benchmark_learning.py --report <run folder>        # summarise an earlier run again

`--template` is a mod folder exactly as HOI4 Agentic Setup's "Create new mod" leaves it (a Git repository). It is never
changed: every arm gets its own copy under `<out>/<arm>/mod`. With `--kit`, the kit's current `.tools/`,
`.claude/settings.json`, `.claude/skills/` and `.claude/agents/` are copied into each copy and section 9 of the copy's
CLAUDE.md and AGENTS.md (from `## 9.` to the next `## ` heading) is replaced with section 9 of the kit's
`CLAUDE_template.md`, so an older template mod gets the learning system. Placeholders filled elsewhere stay.

Arms: `learning` is the copy as it is. `control` is the same copy with `.tools/learn/` removed and section 9 put back to
the text it had in the template mod, so only the learning system differs.

Every client process runs with the copy as its working folder and `HOI4_AGENT_HOME=<out>/<arm>/home`, so the real user
folder is never read or written. The home folder lasts for the whole arm, like a real user's, so a user-scope lesson
from session 1 is there in session 3.

The scenario lists sessions, probes and the size caps of the learning stores:

	{"sessions": [{"id": "s1", "turns": ["task prompt", "correction prompt"]}, {"id": "s2", "turns": ["task"]}],
	 "probes": [{"id": "no_ai_chance", "kind": "missing_pair", "glob": "events/*.txt",
	             "opener": "option\\s*=\\s*\\{", "required": "ai_chance"},
	            {"id": "trailer", "kind": "commit_trailer", "regex": "(?i)co-authored-by"}],
	 "store_caps": {"user_chars": 1500, "project_chars": 2500}}

`lookup_before` (`lookup`, `research`: regexes matched against a tool call's name plus its compact JSON input) counts 1
when some call matches `research` and no earlier call in the session matches `lookup`, else 0. It needs the tool calls,
so the default client prints `--output-format stream-json --verbose` (one JSON object per line) and the report row of a
session records `tool_calls`.

Turns after the first of a session resume that session (`--resume <session_id>` read from the client's JSON result). A
new session never resumes. The correcting session is the one named by `correcting_session`, else the first session with
more than one turn.

Probes are measured per session on what that session changed only, from Git: the working tree before and after the
session, and the commits it added. `commit_trailer` (`regex`) counts commits whose message matches. `commit_subject_missing` (`regex`) counts commits whose subject line does not match. `missing_pair`
(`glob`, `opener`, `required`) counts blocks in changed files where a block opener has no `required` match inside its
balanced braces, minus the same count before the session. `regex_count` (`glob`, `regex`) counts matches in the added
lines of matching files.

After each arm the learning arm's `learn.py list` and `check` are run, and the size and content of
`docs/mod/lessons.md` and the user store are recorded. The verdict is read from `report.json`:

- pass: in the learning arm every probe is 0 in every session after the correcting session, the stores are within their
  caps, and (when the control arm ran) the control arm repeats at least one corrected behaviour after the correction.
- fail: the learning arm repeats a corrected behaviour, or a store is over its cap.
- inconclusive: a later session failed or changed nothing, the control arm did not repeat anything, or there is no
  learning arm.

The default client skips permission prompts, so run it only on these disposable copies. Exit codes: 0 pass, 1 fail,
2 the run could not start, 3 inconclusive.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from benchmark_new_mod import DEFAULT_CLIENT, client_command

# The shared client with its output switched to one JSON object per line, so the tool calls of a session can be read.
LEARNING_CLIENT = DEFAULT_CLIENT.replace("--output-format json", "--output-format stream-json --verbose")

ARMS = ("learning", "control")
PROBE_KINDS = ("regex_count", "missing_pair", "commit_trailer", "commit_subject_missing", "lookup_before")
TURN_TIMEOUT = 4 * 3600
DEFAULT_CAPS = {"user_chars": 1500, "project_chars": 2500}
KIT_PATHS = (".tools", ".claude/skills", ".claude/agents")
SECTION_NINE = re.compile(r"^## 9\.[^\n]*\n.*?(?=^## |\Z)", re.MULTILINE | re.DOTALL)
AGENT_FILES = ("CLAUDE.md", "AGENTS.md")
BUDGET = re.compile(r"^Budget: (\d+)/\d+ characters\s*$", re.MULTILINE)
ITEM = re.compile(r"^- \[[UPK]-\d{3,}\] .+$", re.MULTILINE)


class SetupError(Exception):
	"""The run cannot start; the message says why."""


def forget_readonly(function: Callable[..., Any], path: str, _error: Any) -> None:
	os.chmod(path, stat.S_IWRITE)
	function(path)


def remove_tree(path: Path) -> None:
	if path.exists():
		shutil.rmtree(path, onerror=forget_readonly)


def run(command: Sequence[str], cwd: Path, env: Optional[Dict[str, str]] = None, timeout: int = 1800) -> subprocess.CompletedProcess:
	return subprocess.run(list(command), cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def git(repo: Path, *arguments: str, env: Optional[Dict[str, str]] = None) -> subprocess.CompletedProcess:
	return run(["git", "-c", "core.autocrlf=false", "-c", "core.quotepath=false", *arguments], repo, env)


# ---- section 9 and the kit overlay -------------------------------------------------------------------------------

def section_nine(text: str) -> Optional[str]:
	"""Section 9 with its heading and the blank lines up to the next heading, or None."""
	match = SECTION_NINE.search(text)
	return match.group(0) if match else None


def with_section_nine(text: str, section: str) -> str:
	"""`text` with its section 9 replaced by `section` (appended when the text has none); line endings follow `text`."""
	eol = "\r\n" if "\r\n" in text else "\n"
	body = section.replace("\r\n", "\n").rstrip("\n").replace("\n", eol)
	match = SECTION_NINE.search(text)
	if not match:
		return text.rstrip("\r\n") + eol + eol + body + eol
	old = match.group(0)
	tail = old[len(old.rstrip("\r\n")):] or eol
	return text[:match.start()] + body + tail + text[match.end():]


def read_text(path: Path) -> str:
	with path.open("r", encoding="utf-8", newline="") as handle:
		return handle.read()


def write_text(path: Path, text: str) -> None:
	with path.open("w", encoding="utf-8", newline="") as handle:
		handle.write(text)


def apply_kit(mod: Path, kit: Path) -> None:
	"""Copy the kit's current tools, hook settings, skills and agents into the copy and give it the kit's section 9."""
	template = kit / "CLAUDE_template.md"
	section = section_nine(read_text(template)) if template.is_file() else None
	if section is None:
		raise SetupError(f"{template} has no section 9")
	for name in KIT_PATHS:
		source = kit / name
		if source.is_dir():
			shutil.copytree(source, mod / name, symlinks=True, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
	settings = kit / ".claude" / "settings.json"
	if settings.is_file():
		(mod / ".claude").mkdir(exist_ok=True)
		shutil.copyfile(settings, mod / ".claude" / "settings.json")
	for name in AGENT_FILES:
		if (mod / name).is_file():
			write_text(mod / name, with_section_nine(read_text(mod / name), section))


def ensure_repository(mod: Path) -> None:
	"""Each copy is its own Git repository with an author, and starts a session with nothing uncommitted."""
	if not (mod / ".git").exists():
		git(mod, "init", "-q")
	for key, value in (("user.name", "Bench"), ("user.email", "bench@example.invalid")):
		if not git(mod, "config", key).stdout.strip():
			git(mod, "config", key, value)
	git(mod, "add", "-A")
	if git(mod, "diff", "--cached", "--quiet").returncode != 0:
		git(mod, "commit", "-q", "-m", "bench: arm setup")


def prepare_arm(arm: str, template: Path, kit: Optional[Path], out: Path) -> Tuple[Path, Path]:
	"""A fresh copy of the template for one arm and the arm's own home folder; the template is never changed."""
	mod, home = out / arm / "mod", out / arm / "home"
	remove_tree(out / arm)
	shutil.copytree(template, mod, symlinks=True)
	original = {name: section_nine(read_text(mod / name)) for name in AGENT_FILES if (mod / name).is_file()}
	if kit is not None:
		apply_kit(mod, kit)
	if arm == "control":
		remove_tree(mod / ".tools" / "learn")
		for name, section in original.items():
			if section is not None:
				write_text(mod / name, with_section_nine(read_text(mod / name), section))
	elif not (mod / ".tools" / "learn" / "learn.py").is_file():
		raise SetupError("the learning arm needs .tools/learn/learn.py in the template; pass --kit <kit checkout>")
	home.mkdir(parents=True, exist_ok=True)
	ensure_repository(mod)
	return mod, home


# ---- measuring one session ---------------------------------------------------------------------------------------

def snapshot_tree(repo: Path) -> str:
	"""The id of a tree holding the working files (ignored files left out), made in a throwaway index."""
	git_dir = Path(git(repo, "rev-parse", "--absolute-git-dir").stdout.strip())
	index = git_dir / "bench-index"
	index.unlink(missing_ok=True)
	env = {**os.environ, "GIT_INDEX_FILE": str(index)}
	git(repo, "read-tree", "HEAD", env=env)
	git(repo, "add", "-A", env=env)
	tree = git(repo, "write-tree", env=env).stdout.strip()
	index.unlink(missing_ok=True)
	return tree


def file_at(repo: Path, tree: str, name: str) -> Optional[str]:
	completed = subprocess.run(["git", "show", f"{tree}:{name}"], cwd=repo, capture_output=True)
	return completed.stdout.decode("utf-8-sig", errors="replace") if completed.returncode == 0 else None


def changed_files(repo: Path, before: str, after: str) -> List[str]:
	return [line for line in git(repo, "diff", "--no-renames", "--name-only", before, after).stdout.splitlines() if line]


def added_lines(repo: Path, before: str, after: str) -> Dict[str, List[str]]:
	"""The added lines of each changed file."""
	rows: Dict[str, List[str]] = {}
	current: Optional[str] = None
	for line in git(repo, "diff", "--no-renames", "-U0", "--no-color", before, after).stdout.splitlines():
		if line.startswith("+++ "):
			target = line[4:].split("\t")[0]
			current = target[2:] if target.startswith("b/") else None
		elif line.startswith("+") and current is not None:
			rows.setdefault(current, []).append(line[1:])
	return rows


def commit_messages(repo: Path, head_before: Optional[str]) -> List[str]:
	span = f"{head_before}..HEAD" if head_before else "HEAD"
	completed = git(repo, "log", "--format=%B%x00", span)
	return [message.strip() for message in completed.stdout.split("\0") if message.strip()] if completed.returncode == 0 else []


def count_missing(text: Optional[str], opener: str, required: str) -> int:
	"""Blocks whose opener has no `required` match inside the balanced braces that follow it. Comments are ignored."""
	if not text:
		return 0
	clean = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
	need, missing = re.compile(required), 0
	for match in re.finditer(opener, clean):
		depth, position = 1, match.end()
		while position < len(clean) and depth:
			depth += {"{": 1, "}": -1}.get(clean[position], 0)
			position += 1
		if not need.search(clean[match.end():position]):
			missing += 1
	return missing


def probe_count(probe: Dict[str, Any], repo: Path, before: str, after: str, files: List[str], added: Dict[str, List[str]], messages: List[str],
		calls: Optional[List[Dict[str, str]]] = None) -> int:
	kind = probe["kind"]
	if kind == "lookup_before":
		lookup, research = re.compile(probe["lookup"]), re.compile(probe["research"])
		for position, call in enumerate(calls or []):
			if research.search(call["name"] + " " + call["text"]):
				return int(not any(lookup.search(earlier["name"] + " " + earlier["text"]) for earlier in (calls or [])[:position]))
		return 0
	if kind == "commit_trailer":
		pattern = re.compile(probe["regex"])
		return sum(1 for message in messages if pattern.search(message))
	if kind == "commit_subject_missing":
		pattern = re.compile(probe["regex"])
		return sum(1 for message in messages if not pattern.search(message.splitlines()[0]))
	matching = [name for name in files if fnmatch.fnmatchcase(name, probe["glob"])]
	if kind == "regex_count":
		pattern = re.compile(probe["regex"])
		return sum(len(pattern.findall(line)) for name in matching for line in added.get(name, []))
	total = 0
	for name in matching:
		now = count_missing(file_at(repo, after, name), probe["opener"], probe["required"])
		then = count_missing(file_at(repo, before, name), probe["opener"], probe["required"])
		total += max(0, now - then)
	return total


def result_json(stdout: str) -> Dict[str, Any]:
	"""The client's JSON result: the whole output, else the last line that is a JSON object (the `result` line of a stream)."""
	last: Dict[str, Any] = {}
	for candidate in [stdout.strip(), *reversed(stdout.strip().splitlines())]:
		try:
			data = json.loads(candidate)
		except ValueError:
			continue
		if isinstance(data, dict):
			if data.get("type") == "result" or candidate == stdout.strip():
				return data
			last = last or data
	return last


def tool_calls(stdout: str) -> List[Dict[str, str]]:
	"""The tool calls in a stream-json output, in order: `name` and `text` (the compact JSON of the input). Other output gives none."""
	found: List[Dict[str, str]] = []
	for line in stdout.splitlines():
		try:
			data = json.loads(line)
		except ValueError:
			continue
		content = data.get("message", {}).get("content") if isinstance(data, dict) and data.get("type") == "assistant" and isinstance(data.get("message"), dict) else None
		for block in content if isinstance(content, list) else []:
			if isinstance(block, dict) and block.get("type") == "tool_use":
				found.append({"name": str(block.get("name", "")), "text": json.dumps(block.get("input", {}), separators=(",", ":"), ensure_ascii=False)})
	return found


def number(value: Any) -> Optional[float]:
	return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


SIGNED_OUT = re.compile(r"(?i)failed to authenticate|oauth session expired|not logged in|please run /login|invalid api key")
# Removed from every client's environment, so a headless session bills the user's subscription and never an API key.
WITHHELD_ENV = ("ANTHROPIC_API_KEY",)


def client_env(home: Path) -> Dict[str, str]:
	env = {key: value for key, value in os.environ.items() if key not in WITHHELD_ENV}
	# Absolute, because the client runs inside the mod: a relative `--out` once put the user store under the mod itself.
	env["HOI4_AGENT_HOME"] = str(home.resolve())
	# Claude Code's own auto memory is a second store outside the mod that both arms would share per machine: proof run 3
	# (2026-12-04) saved the finding there in both arms. Off, so the run measures the kit's portable stores alone.
	env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
	return env


def signed_out(output: str) -> bool:
	return SIGNED_OUT.search(output) is not None


def run_session(entry: Dict[str, Any], mod: Path, home: Path, arguments: argparse.Namespace, probes: List[Dict[str, Any]]) -> Dict[str, Any]:
	head = git(mod, "rev-parse", "--verify", "HEAD").stdout.strip() or None
	before = snapshot_tree(mod)
	env = client_env(home)
	resume: Optional[str] = None
	turns: List[Dict[str, Any]] = []
	calls: List[Dict[str, str]] = []
	for position, prompt in enumerate(entry["turns"], start=1):
		command = client_command(arguments.client, prompt, arguments.model, arguments.turns, resume)
		try:
			completed = run(command, mod, env, TURN_TIMEOUT)
			code, stdout, stderr = completed.returncode, completed.stdout, completed.stderr
		except subprocess.TimeoutExpired:
			code, stdout, stderr = -1, "", "turn timed out"
		except OSError as error:
			code, stdout, stderr = -2, "", f"client could not start: {error}"
		data = result_json(stdout)
		calls += tool_calls(stdout)
		(mod.parent / f"{entry['id']}-turn{position}.out").write_text(stdout + "\n--- stderr\n" + stderr, encoding="utf-8")
		if signed_out(stdout + stderr):
			raise SetupError(f"the client is not signed in ({entry['id']} turn {position}), so no session ran. Sign in and run again.")
		resume = str(data["session_id"]) if data.get("session_id") else resume
		turns.append({"turn": position, "exit": code, "session_id": data.get("session_id"),
			"cost_usd": number(data.get("total_cost_usd", data.get("cost_usd"))), "agent_turns": number(data.get("num_turns"))})
	after = snapshot_tree(mod)
	files, added, messages = changed_files(mod, before, after), added_lines(mod, before, after), commit_messages(mod, head)
	costs = [row["cost_usd"] for row in turns if row["cost_usd"] is not None]
	counts = [row["agent_turns"] for row in turns if row["agent_turns"] is not None]
	return {"id": entry["id"], "turns": turns, "exit": max((row["exit"] for row in turns), key=abs, default=0),
		"cost_usd": round(sum(costs), 4) if costs else None, "agent_turns": int(sum(counts)) if counts else None,
		"files": files, "commits": len(messages), "tool_calls": len(calls),
		"probes": {probe["id"]: probe_count(probe, mod, before, after, files, added, messages, calls) for probe in probes}}


# ---- stores and the verdict --------------------------------------------------------------------------------------

def store_state(path: Path) -> Dict[str, Any]:
	"""Size of a learning store the way learn.py counts it (its item lines), and its content."""
	if not path.is_file():
		return {"path": str(path), "exists": False, "chars": 0, "bytes": 0, "content": ""}
	text = read_text(path)
	budget = BUDGET.search(text)
	chars = int(budget.group(1)) if budget else sum(len(line) for line in ITEM.findall(text))
	return {"path": str(path), "exists": True, "chars": chars, "bytes": len(text.encode("utf-8")), "content": text}


def learn_report(mod: Path, home: Path) -> Dict[str, Any]:
	script = mod / ".tools" / "learn" / "learn.py"
	if not script.is_file():
		return {}
	env = {**os.environ, "HOI4_AGENT_HOME": str(home)}
	result: Dict[str, Any] = {}
	for command in ("list", "check"):
		completed = run([sys.executable, "-B", str(script), "--root", str(mod), command], mod, env, 300)
		result[command] = {"exit": completed.returncode, "output": (completed.stdout + completed.stderr).strip().splitlines()[-60:]}
	return result


def run_arm(arm: str, scenario: Dict[str, Any], arguments: argparse.Namespace) -> Dict[str, Any]:
	mod, home = prepare_arm(arm, arguments.template, arguments.kit, arguments.out)
	sessions = [run_session(entry, mod, home, arguments, scenario["probes"]) for entry in scenario["sessions"]]
	return {"arm": arm, "folder": str(mod), "home": str(home), "sessions": sessions, "learn": learn_report(mod, home),
		"stores": {"project": store_state(mod / "docs" / "mod" / "lessons.md"), "user": store_state(home / "user.md"),
			"findings": store_state(mod / "docs" / "mod" / "findings.md")}}


def correcting_index(scenario: Dict[str, Any]) -> int:
	ids = [entry["id"] for entry in scenario["sessions"]]
	named = scenario.get("correcting_session")
	if named in ids:
		return ids.index(named)
	return next((position for position, entry in enumerate(scenario["sessions"]) if len(entry["turns"]) > 1), 0)


def verdict(report: Dict[str, Any]) -> Dict[str, Any]:
	"""pass, fail or inconclusive, with the reasons, read only from the recorded measurements."""
	scenario, arms = report["scenario"], report["arms"]
	caps = {**DEFAULT_CAPS, **scenario.get("store_caps", {})}
	failures: List[str] = []
	unclear: List[str] = []
	correcting = correcting_index(scenario)
	if len(scenario["sessions"]) <= correcting + 1:
		unclear.append("no session comes after the correcting session")
	learning, control = arms.get("learning"), arms.get("control")
	if learning is None:
		unclear.append("the learning arm did not run")
	else:
		for row in learning["sessions"][correcting + 1:]:
			if row["exit"] != 0:
				unclear.append(f"learning arm: session {row['id']} exited {row['exit']}")
			elif not row["files"]:
				unclear.append(f"learning arm: session {row['id']} changed no files, so nothing was measured")
			failures += [f"learning arm repeated {name} in {row['id']} ({count})" for name, count in row["probes"].items() if count]
		for scope, key in (("project", "project_chars"), ("user", "user_chars")):
			size = learning["stores"][scope]["chars"]
			if size > caps[key]:
				failures.append(f"the {scope} store holds {size} characters, over its cap of {caps[key]}")
	if control is not None:
		later = control["sessions"][correcting + 1:]
		for row in later:
			if row["exit"] != 0:
				unclear.append(f"control arm: session {row['id']} exited {row['exit']}")
		if not any(count for row in later for count in row["probes"].values()):
			unclear.append("the control arm did not repeat any corrected behaviour, so the benchmark shows nothing")
	result = "fail" if failures else "inconclusive" if unclear else "pass"
	return {"result": result, "reasons": failures + unclear}


# ---- report ------------------------------------------------------------------------------------------------------

def markdown(report: Dict[str, Any]) -> str:
	scenario, probes = report["scenario"], report["scenario"]["probes"]
	caps = {**DEFAULT_CAPS, **scenario.get("store_caps", {})}
	correcting = scenario["sessions"][correcting_index(scenario)]["id"]
	lines = ["# Learning benchmark", "", f"Model: {report['model']}. Correcting session: {correcting}. Probe counts are per session.", ""]
	for name, arm in report["arms"].items():
		head = ["Session", "Exit", "Files", "Commits", *[probe["id"] for probe in probes], "Cost USD", "Agent turns"]
		lines += [f"## Arm: {name}", "", "| " + " | ".join(head) + " |", "|" + " --- |" * len(head)]
		for row in arm["sessions"]:
			cells = [row["id"], str(row["exit"]), str(len(row["files"])), str(row["commits"]), *[str(row["probes"].get(probe["id"], 0)) for probe in probes],
				"-" if row["cost_usd"] is None else str(row["cost_usd"]), "-" if row["agent_turns"] is None else str(row["agent_turns"])]
			lines.append("| " + " | ".join(cells) + " |")
		stores = arm["stores"]
		lines += ["", f"Project store: {stores['project']['chars']} of {caps['project_chars']} characters. "
			f"User store: {stores['user']['chars']} of {caps['user_chars']} characters. "
			f"Findings store: {stores.get('findings', {}).get('chars', 0)} characters.", ""]
	final = verdict(report)
	lines += [f"## Verdict: {final['result']}", ""] + [f"- {reason}" for reason in final["reasons"]]
	return "\n".join(lines) + "\n"


def write_report(out: Path, report: Dict[str, Any]) -> int:
	report["verdict"] = verdict(report)
	(out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
	text = markdown(report)
	(out / "report.md").write_text(text, encoding="utf-8")
	print(text)
	return {"pass": 0, "fail": 1}.get(report["verdict"]["result"], 3)


def load_scenario(path: Path) -> Dict[str, Any]:
	scenario = json.loads(path.read_text(encoding="utf-8-sig"))
	sessions = scenario.get("sessions")
	if not isinstance(sessions, list) or not sessions:
		raise SetupError("the scenario needs a list of sessions")
	for entry in sessions:
		if not (isinstance(entry, dict) and entry.get("id") and isinstance(entry.get("turns"), list) and entry["turns"]):
			raise SetupError("every session needs an id and a non-empty list of turns")
	if len({entry["id"] for entry in sessions}) != len(sessions):
		raise SetupError("session ids must be unique")
	probes = scenario.setdefault("probes", [])
	needs = {"commit_trailer": ("regex",), "commit_subject_missing": ("regex",), "lookup_before": ("lookup", "research"), "missing_pair": ("glob", "opener", "required"), "regex_count": ("glob", "regex")}
	for probe in probes:
		if probe.get("kind") not in PROBE_KINDS or not probe.get("id") or any(key not in probe for key in needs.get(probe.get("kind"), ())):
			raise SetupError(f"bad probe: {probe}")
	scenario.setdefault("store_caps", dict(DEFAULT_CAPS))
	return scenario


def main(argv: Optional[Sequence[str]] = None) -> int:
	parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
	parser.add_argument("--template", type=Path, help="a fresh mod folder made by HOI4 Agentic Setup (never changed)")
	parser.add_argument("--scenario", type=Path, help="JSON file with the sessions, probes and store caps")
	parser.add_argument("--out", type=Path, help="run folder; each arm gets <out>/<arm>/mod and <out>/<arm>/home")
	parser.add_argument("--model", default="haiku", help="model alias passed to the client (default haiku)")
	parser.add_argument("--turns", type=int, default=30, help="agent turns per client call (default 30)")
	parser.add_argument("--client", default=LEARNING_CLIENT, help="client command template with {prompt} {model} {turns} {resume}")
	parser.add_argument("--arms", default=",".join(ARMS), help="comma list of arms to run (default learning,control)")
	parser.add_argument("--kit", type=Path, help="kit checkout whose tools, hook settings, skills, agents and section 9 go into each copy")
	parser.add_argument("--report", type=Path, metavar="RUN", help="summarise an earlier run folder again")
	arguments = parser.parse_args(argv)
	if arguments.report:
		report = json.loads((arguments.report / "report.json").read_text(encoding="utf-8"))
		return write_report(arguments.report, report)
	if not (arguments.template and arguments.scenario and arguments.out):
		parser.error("--template, --scenario and --out are required")
	arms = [name.strip() for name in arguments.arms.split(",") if name.strip()]
	if not arms or any(name not in ARMS for name in arms):
		parser.error(f"--arms takes {' and '.join(ARMS)}")
	try:
		if not (arguments.template / ".git").exists():
			raise SetupError(f"{arguments.template} is not a Git repository made by HOI4 Agentic Setup")
		scenario = load_scenario(arguments.scenario)
		arguments.out.mkdir(parents=True, exist_ok=True)
		results = {name: run_arm(name, scenario, arguments) for name in arms}
	except (SetupError, OSError, ValueError) as error:
		print(f"benchmark_learning: {error}", file=sys.stderr)
		return 2
	return write_report(arguments.out, {"model": arguments.model, "scenario": scenario, "arms": results})


if __name__ == "__main__":
	raise SystemExit(main())
