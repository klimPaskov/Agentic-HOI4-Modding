#!/usr/bin/env python3
"""Report a tool fault upstream: find the tool's repository and an open duplicate, then file the report or show the draft.

	python -B .tools/report_fault.py --tool <name> --version <v> --asked "<what was asked>" --happened "<what happened>" \
		--expected "<what a working tool would have done>" --repro <file>
	python -B .tools/report_fault.py ... --file                          # file it (the default setting allows this)
	python -B .tools/report_fault.py ... --file --user-said "<their yes>"   # file it when the setting is off and the user agreed

Use it when a tool (HOI4 Agent Tools, hoi4-imagegen, HOI4 Live Tools, HOI4 Agentic Setup or this kit) refuses or fails
something that should work, after you checked that your own input was right. It maps the tool to its repository, searches
the open issues through `gh` for the same fault (error code first, then key words), and prints either that issue with a
comment to add or a new issue draft. With `--file` it posts the comment or the issue through the user's own `gh` sign-in,
or prints a prefilled `issues/new` link when `gh` is missing or signed out.

The setting `report_tool_faults_automatically` in `.hoi4-agent/settings.json` is on unless the file sets it to `false`
(HOI4 Agentic Setup shows it as a ticked box). On, `--file` files without asking. Off, `--file` needs `--user-said` with
the user's own yes, and otherwise prints the draft for the user. After every filing, tell the user what was filed and give
the link. The first filing in a workspace also prints how to turn the setting off: say that once.

Keep `--happened` the same each time the same fault comes back: its status and error code, with no counts,
dates or run names. The one-filing-per-fault guard compares the error codes, or without one the words of `--happened`.

Guards no flag can bypass:
- Private text: a report that holds an absolute path, a token-shaped string, this mod's name (`descriptor.mod` `name`, the
  folder name) or its content (its own country tags and event namespaces) is refused and never filed, only shown with the
  reason. Replace mod content with invented names of the same shape: a tag `ABC`, an event `example.1`.
- Flood cap: `.hoi4-agent/fault-reports.jsonl` records every filing. A fault signature (repository, tool, error codes or
  key words) is filed once per workspace, and at most `DAILY_CAP` filings go out per UTC day. Past either, the report is
  shown with a link for the user instead.

Callers that load this file by path (importlib) need nothing else: it puts its own folder on `sys.path` for `lib`.
The stable entry points are `main(argv, root, run)` and `privacy_problems(text, root)`.

Exit codes: 0 printed or filed, 1 refused (private text, the cap, or the setting is off and the user has not said yes),
2 bad input or `gh` failed.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

def _kit_helper(name: str):
	"""Load `lib/<name>.py` beside this file under a name no host project uses.

	A host that embeds this tool can already hold its own module called `lib`
	(a Windows virtual environment has a `Lib` folder too), so a plain
	`from lib import ...` could pick up the wrong code.
	"""
	unique = f"hoi4kit_{name}"
	if unique not in sys.modules:
		spec = importlib.util.spec_from_file_location(unique, Path(__file__).resolve().parent / "lib" / f"{name}.py")
		if spec is None or spec.loader is None:
			raise ImportError(f"kit helper lib/{name}.py not found")
		module = importlib.util.module_from_spec(spec)
		sys.modules[unique] = module
		spec.loader.exec_module(module)
	return sys.modules[unique]


usage_record = _kit_helper("usage_record")
_identity = _kit_helper("kit_identity")
kit_version = _identity.kit_version

REPO_ROOT = Path(__file__).resolve().parents[1]
SETTINGS = Path(".hoi4-agent/settings.json")
SETTING = "report_tool_faults_automatically"
LEDGER = Path(".hoi4-agent/fault-reports.jsonl")
DAILY_CAP = 3

KIT = "hoops-mccann-dev/Agentic-HOI4-Modding"
AGENT_TOOLS = "hoops-mccann-dev/hoi4-agent-tools"
IMAGEGEN = "hoops-mccann-dev/hoi4-imagegen-mcp"
LIVE_TOOLS = "hoops-mccann-dev/HOI4-Live-Tools"
SETUP = "hoops-mccann-dev/HOI4-Mod-Setup"
REPOSITORIES = (KIT, AGENT_TOOLS, IMAGEGEN, LIVE_TOOLS, SETUP)

# MCP server names as the clients register them (the part between `mcp__` and the tool name)
SERVERS = {"hoi4_agent_tools": AGENT_TOOLS, "hoi4-agent-tools": AGENT_TOOLS, "hoi4_imagegen": IMAGEGEN,
	"hoi4-imagegen": IMAGEGEN, "hoi4_live": LIVE_TOOLS, "hoi4-live": LIVE_TOOLS, "hoi4live": LIVE_TOOLS}
# HOI4 Live Tools names that Agent Tools does not also have; a shared name needs the server prefix or --repo
LIVE_ONLY = {"hoi4_advance", "hoi4_army", "hoi4_briefing", "hoi4_console", "hoi4_construction", "hoi4_decisions",
	"hoi4_diplomacy", "hoi4_eval_effect", "hoi4_fire_event", "hoi4_focus", "hoi4_hover", "hoi4_journal", "hoi4_launch",
	"hoi4_live_desktop", "hoi4_load", "hoi4_lock", "hoi4_logs", "hoi4_navy_air", "hoi4_new_game", "hoi4_ocr",
	"hoi4_orders", "hoi4_politics", "hoi4_popups", "hoi4_production", "hoi4_research", "hoi4_save", "hoi4_save_query",
	"hoi4_scenario", "hoi4_screen", "hoi4_screenshot", "hoi4_shutdown", "hoi4_smoke_namespace", "hoi4_state",
	"hoi4_status", "hoi4_sweep_loc", "hoi4_telemetry", "hoi4_time"}
SETUP_NAMES = {"setup", "hoi4-mod-setup", "hoi4 mod setup", "hoi4 agentic setup", "agentic setup"}

ERROR_CODE = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+){1,}\b")
STOP_WORDS = {"the", "and", "that", "this", "with", "from", "when", "into", "what", "which", "would", "should", "could",
	"there", "their", "were", "have", "been", "does", "only", "then", "than", "also", "still", "after", "before", "file",
	"tool", "call", "said", "says", "answer", "answered", "returned", "result", "error"}

Runner = Callable[[Sequence[str]], Tuple[int, str]]


def run_command(arguments: Sequence[str]) -> Tuple[int, str]:
	"""Run a command and return its exit code and output. Tests replace this to stand in for `gh`."""
	try:
		done = subprocess.run(list(arguments), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
	except (OSError, subprocess.TimeoutExpired) as problem:
		return 127, str(problem)
	return done.returncode, (done.stdout or "") + (done.stderr or "")


def gh_available() -> bool:
	return shutil.which("gh") is not None


def repository_for(tool: str) -> Optional[str]:
	"""The repository a tool belongs to, from its MCP server prefix or its name, or None when the name says nothing."""
	name = tool.strip()
	lowered = name.lower()
	match = re.match(r"^mcp__([^_].*?)__(.+)$", name)
	if match:
		server = match.group(1).lower()
		if server in SERVERS:
			return SERVERS[server]
		lowered = match.group(2).lower()
	if lowered in SETUP_NAMES or "mod-setup" in lowered or "agentic setup" in lowered:
		return SETUP
	if re.match(r"^hoi4[._]image_", lowered) or "imagegen" in lowered:
		return IMAGEGEN
	if lowered.replace(".", "_") in LIVE_ONLY or "live-tools" in lowered or "live tools" in lowered:
		return LIVE_TOOLS
	if re.match(r"^hoi4[._][a-z_]+$", lowered) or "agent-tools" in lowered or "agent tools" in lowered:
		return AGENT_TOOLS
	if lowered.startswith((".tools/", "check.py", "learn.py", "kit", "hoi4-")) or lowered.endswith(".py"):
		return KIT
	return None


def private_words(root: Path) -> List[str]:
	"""This workspace's mod name: the descriptor's `name` and the folder name, which a public issue never carries."""
	words: List[str] = []
	descriptor = root / "descriptor.mod"
	if descriptor.is_file():
		found = re.search(r'^\s*name\s*=\s*"([^"]+)"', descriptor.read_text(encoding="utf-8-sig", errors="replace"), re.MULTILINE)
		if found:
			words.append(found.group(1).strip())
	folder = root.name
	if folder and len(folder) >= 4 and folder.lower() not in {"mod", "mods", "repo", "work", "project"}:
		words.append(folder)
	return [word for word in dict.fromkeys(words) if len(word) >= 4]


def mod_identifiers(root: Path) -> List[str]:
	"""The mod's own content names a report never carries: tags it adds (country_tags files other than the base game's
	`00_countries.txt`) and its event namespaces."""
	found: List[str] = []
	tags = root / "common" / "country_tags"
	if tags.is_dir():
		for path in sorted(tags.glob("*.txt")):
			if path.name == "00_countries.txt":
				continue
			found += re.findall(r'^\s*([A-Z][A-Z0-9]{2})\s*=', path.read_text(encoding="utf-8-sig", errors="replace"), re.MULTILINE)
	events = root / "events"
	if events.is_dir():
		for path in sorted(events.glob("*.txt")):
			found += re.findall(r'^\s*add_namespace\s*=\s*([A-Za-z0-9_]+)', path.read_text(encoding="utf-8-sig", errors="replace"), re.MULTILINE)
	return list(dict.fromkeys(found))


def privacy_problems(text: str, root: Path) -> List[str]:
	"""Why a report may not go public, as readable lines. The one privacy filter is the improvement loop library's
	`filter_report`. This adds the advice: which name was found and what to write instead."""
	allowed, reasons = usage_record.filter_report(text, root)
	if allowed:
		return []
	problems: List[str] = []
	own = set(mod_identifiers(root))
	for reason in reasons:
		if reason == "an absolute path":
			problems.append("an absolute path: give a path relative to the mod, such as `events/example.txt`")
		elif reason == "a token-shaped string":
			problems.append("a token-shaped string: remove it")
		elif reason == "a name from the workspace":
			for word in usage_record.workspace_words(root):
				found, why = usage_record.filter_report(text, None, extra_words=[word])
				if found or reason not in why:
					continue
				if word in own:
					problems.append(f"this mod's own content `{word}` (a country tag or event namespace it defines): use an invented "
						"name of the same shape instead, such as `ABC` or `example`")
				else:
					problems.append(f"this mod's name `{word}`: replace mod content with invented names of the same shape "
						"(a tag `ABC`, an event `example.1`, an idea `example_idea`)")
		else:
			problems.append(f"{reason}: remove it")
	return problems


def search_terms(happened: str, asked: str) -> List[str]:
	"""Error codes first, then the few longest distinctive words of what happened."""
	codes = list(dict.fromkeys(ERROR_CODE.findall(happened + " " + asked)))
	words = [word for word in re.findall(r"[A-Za-z][A-Za-z0-9_]{3,}", happened) if word.lower() not in STOP_WORDS and word not in codes]
	ranked = sorted(dict.fromkeys(words), key=lambda word: (-len(word), word))[:4]
	return codes[:2] + ranked


def find_duplicate(repo: str, tool: str, terms: Sequence[str], run: Runner) -> Optional[dict]:
	"""An open issue that reports the same fault: one that names the error code, else one that names the tool and a key word."""
	if not terms:
		return None
	code_terms = [term for term in terms if ERROR_CODE.fullmatch(term)]
	queries = [f'"{code}"' for code in code_terms] or [" ".join([tool.split("__")[-1], *terms[:2]])]
	for query in queries:
		status, output = run(["gh", "issue", "list", "--repo", repo, "--state", "open", "--search", query,
			"--json", "number,title,url", "--limit", "5"])
		if status != 0:
			return None
		try:
			rows = json.loads(output or "[]")
		except ValueError:
			return None
		if isinstance(rows, list) and rows and isinstance(rows[0], dict):
			return rows[0]
	return None


def os_name() -> str:
	return {"Windows": "windows", "Darwin": "macos", "Linux": "linux"}.get(platform.system(), "other")


def agent_client(given: str) -> str:
	"""A fixed value: the client's own environment variable, else what the caller passed, else `other`."""
	if given != "auto":
		return given
	if os.environ.get("CLAUDECODE"):
		return "claude_code"
	if any(name.startswith("CODEX_") for name in os.environ):
		return "codex"
	return "other"


def loop_key(repo: str, tool: str, happened: str, asked: str) -> str:
	"""The improvement loop's signature, `fault|<tool>|<code>`, or "" when the fault names no error code.

	The weekly loop job and the fixer find an issue by this line and label it, so a filed report joins the same loop as
	the counted usage records. Agent Tools names its tools `hoi4.<name>`, which a client shows as `hoi4_<name>`.
	"""
	codes = ERROR_CODE.findall(happened + " " + asked)
	if not codes:
		return ""
	short = tool.split("__")[-1]
	if repo == AGENT_TOOLS and short.startswith("hoi4_"):
		short = "hoi4." + short[len("hoi4_"):]
	return f"fault|{short}|{codes[0]}"


def draft(tool: str, version: str, asked: str, happened: str, repro: str, expected: str = "", environment: str = "", key: str = "") -> Tuple[str, str]:
	short = re.sub(r"\s+", " ", happened).strip()
	short = short if len(short) <= 70 else short[:67].rstrip() + "..."
	title = f"{tool.split('__')[-1]} {version}: {short}"
	body = "\n".join([
		"## Tool and version", "", f"`{tool.split('__')[-1]}` {version}", "",
		"## Environment", "", environment or f"OS {os_name()}", "",
		"## What was asked", "", asked.strip(), "",
		"## What happened", "", happened.strip(), "",
		"## Expected", "", expected.strip() or "The tool does what was asked, as its documentation describes.", "",
		"## Minimal reproduction", "", "```", repro.strip(), "```", "",
		"The reproduction uses invented names. Reported through the kit's `.tools/report_fault.py`.",
	])
	if key:
		body += f"\n\n<!-- loop-signature: {key} -->\nloop-signature: {key}"
	return title, body


def comment_body(version: str, happened: str, repro: str) -> str:
	return "\n".join([f"Seen again with {version}.", "", happened.strip(), "", "```", repro.strip(), "```"])


def automatic_filing(root: Path) -> bool:
	"""The project setting: on unless `.hoi4-agent/settings.json` sets it to false."""
	try:
		data = json.loads((root / SETTINGS).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return True
	return not (isinstance(data, dict) and data.get(SETTING) is False)


def signature(repo: str, tool: str, happened: str, asked: str) -> str:
	codes = sorted(set(ERROR_CODE.findall(happened + " " + asked)))
	words = codes or sorted({word.lower() for word in re.findall(r"[A-Za-z][A-Za-z_]{3,}", happened) if word.lower() not in STOP_WORDS})[:8]
	return "|".join([repo, tool.split("__")[-1].replace(".", "_").lower(), *words])


def ledger_rows(root: Path) -> List[dict]:
	try:
		lines = (root / LEDGER).read_text(encoding="utf-8").splitlines()
	except OSError:
		return []
	rows = []
	for line in lines:
		with contextlib.suppress(ValueError):
			row = json.loads(line)
			if isinstance(row, dict):
				rows.append(row)
	return rows


def cap_problem(root: Path, sig: str) -> Optional[str]:
	rows = ledger_rows(root)
	same = [row for row in rows if row.get("signature") == sig]
	if same:
		return f"this fault was already filed from this workspace: {same[-1].get('url', '')}"
	today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
	if sum(1 for row in rows if str(row.get("time", "")).startswith(today)) >= DAILY_CAP:
		return f"{DAILY_CAP} fault reports were already filed from this workspace today"
	return None


def record_filing(root: Path, sig: str, url: str, action: str) -> bool:
	"""Append the filing; True when it is the first filing of the workspace."""
	first = not ledger_rows(root)
	path = root / LEDGER
	path.parent.mkdir(parents=True, exist_ok=True)
	row = {"time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "signature": sig, "url": url, "action": action}
	with path.open("a", encoding="utf-8", newline="\n") as handle:
		handle.write(json.dumps(row, sort_keys=True) + "\n")
	return first


def new_issue_link(repo: str, title: str, body: str) -> str:
	query = urllib.parse.urlencode({"title": title, "body": body})
	return f"https://github.com/{repo}/issues/new?{query}"


def file_report(root: Path, repo: str, title: str, body: str, duplicate: Optional[dict], comment: str, run: Runner, sig: str) -> int:
	if not gh_available() or run(["gh", "auth", "status"])[0] != 0:
		target = f"{duplicate['url']} (add the comment above)" if duplicate else new_issue_link(repo, title, body)
		print("report-fault: `gh` is not installed or not signed in, so nothing was filed. Give the user this link to file it:")
		print(target)
		return 0
	scratch = root / ".tmp" / "report-fault"
	scratch.mkdir(parents=True, exist_ok=True)
	text_file = scratch / "body.md"
	text_file.write_bytes((comment if duplicate else body).encode("utf-8"))
	if duplicate:
		status, output = run(["gh", "issue", "comment", str(duplicate["number"]), "--repo", repo, "--body-file", str(text_file)])
	else:
		status, output = run(["gh", "issue", "create", "--repo", repo, "--title", title, "--body-file", str(text_file)])
	text_file.unlink(missing_ok=True)
	if status != 0:
		print(f"report-fault: gh failed (exit {status}): {output.strip()[:300]}")
		return 2
	url = output.strip().splitlines()[-1] if output.strip() else ""
	action = "comment" if duplicate else "issue"
	first = record_filing(root, sig, url, action)
	what = f"a comment on #{duplicate['number']} ({duplicate.get('title', '')})" if duplicate else f"the issue \"{title}\""
	print(f"report-fault: FILED {what} in {repo}: {url}")
	print(f"report-fault: tell the user now: \"I reported a fault of {title.split(' ')[0]} to {repo}: {url}\"")
	if first:
		print(f"report-fault: this is the first report from this workspace, so also tell the user once: \"Reports are filed "
			f"from your GitHub account. To be shown each one and asked first, set {SETTING} to false in {SETTINGS.as_posix()} "
			"(the ticked box in HOI4 Agentic Setup).\"")
	return 0


def main(argv: Optional[Sequence[str]] = None, root: Path = REPO_ROOT, run: Optional[Runner] = None) -> int:
	run = run or run_command
	parser = argparse.ArgumentParser(prog="report_fault.py", description=(__doc__ or "").split("\n\n")[0])
	parser.add_argument("--tool", required=True, help="the tool's name, with its MCP server prefix when it has one")
	parser.add_argument("--version", required=True, help="the tool's version as the tool itself reports it")
	parser.add_argument("--asked", required=True, help="what was asked of the tool, with invented names")
	parser.add_argument("--happened", required=True, help="what the tool did, with its status and error code")
	parser.add_argument("--expected", default="", help="one sentence: what a working tool would have done")
	parser.add_argument("--agent-client", default="auto", choices=("auto", "claude_code", "codex", "other"),
		help="the agent client, when its environment does not say it")
	parser.add_argument("--repro", required=True, help="a file with the minimal reproduction (the call and the smallest input)")
	parser.add_argument("--repo", choices=REPOSITORIES, help="the repository, when the tool's name does not say it")
	parser.add_argument("--file", action="store_true", help="file it: allowed by the project setting, or with --user-said when the setting is off")
	parser.add_argument("--user-said", default="", help="the user's own words agreeing to file this report")
	arguments = parser.parse_args(argv)

	repro_path = Path(arguments.repro)
	if not repro_path.is_file():
		print(f"report-fault: no reproduction file: {arguments.repro}")
		return 2
	repro = repro_path.read_text(encoding="utf-8-sig", errors="replace")
	repo = arguments.repo or repository_for(arguments.tool)
	if repo is None:
		print(f"report-fault: `{arguments.tool}` names no known tool; pass --repo, one of: {', '.join(REPOSITORIES)}")
		return 2
	text = "\n".join([arguments.tool, arguments.version, arguments.asked, arguments.happened, arguments.expected, repro])
	problems = privacy_problems(text, root)
	if problems:
		print("report-fault: REFUSED, the report holds private text. Fix it and run again:")
		for problem in problems:
			print(f"  - {problem}")
		return 1

	environment = f"OS {os_name()}, agent client {agent_client(arguments.agent_client)}, kit {kit_version(root)}"
	title, body = draft(arguments.tool, arguments.version, arguments.asked, arguments.happened, repro, arguments.expected, environment,
		loop_key(repo, arguments.tool, arguments.happened, arguments.asked))
	comment = comment_body(arguments.version, arguments.happened, repro)
	duplicate = find_duplicate(repo, arguments.tool, search_terms(arguments.happened, arguments.asked), run) if gh_available() else None
	print(f"report-fault: repository {repo}")
	if duplicate:
		print(f"report-fault: an open issue already reports this: #{duplicate.get('number')} {duplicate.get('title')} {duplicate.get('url')}")
		print("report-fault: add this comment to it instead of opening a second issue:\n")
		print(comment)
	else:
		print("report-fault: no open duplicate found" + ("" if gh_available() else " (gh is not installed, so none was searched)") + ". Draft:\n")
		print(f"Title: {title}\n")
		print(body)
	print()
	if not arguments.file:
		print("report-fault: run again with --file to file it" + ("" if automatic_filing(root) else
			", after the user said yes (pass their words with --user-said): the setting is off, so show them this draft first") + ".")
		return 0
	if not automatic_filing(root) and not arguments.user_said.strip():
		print(f"report-fault: NOT FILED: `{SETTING}` is off in {SETTINGS.as_posix()}, so show the user this draft and file it "
			"only on their yes, with their words in --user-said.")
		return 1
	sig = signature(repo, arguments.tool, arguments.happened, arguments.asked)
	capped = cap_problem(root, sig)
	if capped:
		print(f"report-fault: NOT FILED: {capped}. Show the user the draft and, if they want it filed, this link:")
		print(duplicate["url"] if duplicate else new_issue_link(repo, title, body))
		return 1
	return file_report(root, repo, title, body, duplicate, comment, run, sig)


if __name__ == "__main__":
	os.environ.setdefault("PYTHONUTF8", "1")
	sys.exit(main())
