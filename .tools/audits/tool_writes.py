"""Write-tool default: a mod file of a covered type is written by a HOI4 Agent Tools write tool or listed as a hand edit.

	python -B .tools/check.py tool-writes                                     # the check on its own (also part of quick and full)
	python -B .tools/check.py tool-writes --hook post-tool                    # Claude Code PostToolUse adapter (stdin: the hook's JSON)
	python -B .tools/check.py tool-writes --record <path>... --tool <name>    # the same record by hand, for clients without hooks

An agent that has the write tools listed still tends to write events, ideas, localisation and the focus tree with its own
throwaway scripts and shell heredocs, and the tool's own checks never run on them. This makes the tool the default and the
bypass visible. A mod file of a covered type (see `COVERED`) that is new or changed must be either

- recorded as written by an Agent Tools write tool: the PostToolUse hook appends one JSON line `{tool, paths, time}` to
  `.hoi4-agent/tool-writes.jsonl` for every write call that answered `ok` and was not a preview, or
- listed in `docs/mod/hand-edits.md` as a line `- <relative path>: <reason>` (a folder ending in `/` covers its files).

Otherwise the check reports `WRITE-BYPASS` (error) naming the write tool and the line to add.

New or changed means: a tracked file that differs from the commit that first added `.tools/check.py` (the kit's install;
the repository's first commit when that commit is not found), plus untracked files. A file that exists in that commit is
therefore never flagged until it changes. A folder that is not a Git repository is not checked, because nothing says what is
new. A file that was written by a tool and edited by hand afterwards counts as written by the tool, so say so in
`hand-edits.md` when the later edit is large. A mod without a `hoi4_agent_tools` server in `.mcp.json` is not checked, and
neither is the kit's own source package (it has `CLAUDE_template.md`), whose example files are not a mod's.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
RECORD = Path(".hoi4-agent/tool-writes.jsonl")
HAND_EDITS = Path("docs/mod/hand-edits.md")
SERVER = "hoi4_agent_tools"
RULE = "WRITE-BYPASS"

# (folder prefix, suffix, write tool). The first prefix that matches a path decides its tool.
COVERED: Tuple[Tuple[str, str, str], ...] = (
	("common/national_focus/", ".txt", "hoi4_focus_rewrite"),
	("events/", ".txt", "hoi4_event_write"),
	("common/ideas/", ".txt", "hoi4_idea_write"),
	("common/characters/", ".txt", "hoi4_character_write"),
	("common/decisions/", ".txt", "hoi4_decision_write"),
	("common/technologies/", ".txt", "hoi4_tech_write"),
	("localisation/", ".yml", "hoi4_localisation_write"),
	("history/countries/", ".txt", "hoi4_country_write"),
)
HAND_LINE = re.compile(r"^\s*[-*]\s+`?([^`:\s][^`:]*?)`?\s*:\s+(\S.*?)\s*$")
TOKEN = re.compile(r"[^\s\"'<>|,;()\[\]{}]+")


def tool_for(path: str) -> Optional[str]:
	"""The write tool that owns a mod-relative path, or None when its type is not covered."""
	for prefix, suffix, tool in COVERED:
		if path.startswith(prefix) and path.lower().endswith(suffix):
			return tool
	return None


def normalise(raw: str, root: Path) -> Optional[str]:
	"""A mod-relative path with forward slashes from a relative, absolute or `hoi4-agent://workspace/` path, else None."""
	text = raw.strip().replace("\\", "/")
	text = re.sub(r"^hoi4-agent://workspace/", "", text)
	text = re.sub(r"^file:///?", "", text) if text.startswith("file:") else text
	text = re.sub(r"(?<=.)/{2,}", "/", text)
	if re.match(r"^(?:[A-Za-z]:)?/", text):
		base = str(root).replace("\\", "/").rstrip("/").lower()
		if not text.lower().startswith(base + "/"):
			return None
		text = text[len(base) + 1:]
	text = re.sub(r"^\./+", "", text)
	return text if tool_for(text) and ".." not in text.split("/") else None


def paths_in(value: Any, root: Path) -> Set[str]:
	"""Every covered mod-relative path named anywhere in a JSON value's strings."""
	found: Set[str] = set()
	strings: List[str] = []

	def walk(item: Any) -> None:
		if isinstance(item, str):
			strings.append(item)
		elif isinstance(item, dict):
			for entry in item.values():
				walk(entry)
		elif isinstance(item, (list, tuple)):
			for entry in item:
				walk(entry)

	walk(value)
	for text in strings:
		for token in TOKEN.findall(text):
			path = normalise(token.rstrip(".:"), root)
			if path:
				found.add(path)
	return found


def response_texts(response: Any) -> List[str]:
	"""The text pieces of a tool response, which may be a string, a dict or a list of content blocks."""
	if isinstance(response, str):
		return [response]
	if isinstance(response, dict):
		blocks = response.get("content")
		texts = [str(block.get("text", "")) for block in blocks if isinstance(block, dict)] if isinstance(blocks, list) else []
		if "structuredContent" in response:
			texts.append(json.dumps(response["structuredContent"]))
		return texts or [json.dumps(response)]
	if isinstance(response, list):
		return [text for item in response for text in response_texts(item)]
	return []


def refused(response: Any) -> bool:
	"""True when the response says the write did not happen: an error flag or a status other than ok."""
	if isinstance(response, dict) and response.get("is_error") is True:
		return True
	for text in response_texts(response):
		try:
			data = json.loads(text)
		except ValueError:
			continue
		if isinstance(data, dict) and isinstance(data.get("status"), str) and data["status"] != "ok":
			return True
	return False


def refusal_note(tool: str, response: Any) -> str:
	"""The line a refused write puts in front of the agent: the file did not change, fix the input, never write it by hand."""
	status, code = "error", ""
	for text in response_texts(response):
		try:
			data = json.loads(text)
		except ValueError:
			continue
		if isinstance(data, dict):  # read only status and codes: message and details echo the caller's input
			status = str(data.get("status") or status)
			codes = [data[key] for key in ("code", "reasonCode", "errorCode") if isinstance(data.get(key), str)]
			blockers = data.get("blockers")
			if isinstance(blockers, list):
				codes += [item["code"] for item in blockers if isinstance(item, dict) and isinstance(item.get("code"), str)]
			if codes:
				code = ", ".join(dict.fromkeys(codes))
	name = tool.split("__")[-1]
	return (f"{name} refused the write (status {status}" + (f", code {code}" if code else "") + "). The file is unchanged, so write nothing that depends on it (its localisation, references to it)."
		" Fix what the response names and call the tool again. Writing the same file by hand is a bypass, not a fix:"
		" if the tool cannot express it, list the path in docs/mod/hand-edits.md with the refusal code as the reason."
		" If your input was right and the tool should have accepted it, report the fault with"
		" `python -B .tools/report_fault.py ... --file` and tell the user what it filed, with the link.")


def append_record(root: Path, tool: str, paths: Iterable[str]) -> None:
	listed = sorted(set(paths))
	if not listed:
		return
	target = root / RECORD
	target.parent.mkdir(parents=True, exist_ok=True)
	line = {"tool": tool, "paths": listed, "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
	with target.open("a", encoding="utf-8", newline="\n") as handle:
		handle.write(json.dumps(line, sort_keys=True) + "\n")


def hook_post_tool(payload: Dict[str, Any], root: Path) -> None:
	"""Record the covered paths of a write call that answered ok, or tell the agent a refused write changed nothing. Never raises."""
	tool = str(payload.get("tool_name") or "")
	if not re.search(r"hoi4_.*_(write|rewrite)$", tool):
		return
	arguments = payload.get("tool_input")
	if isinstance(arguments, dict) and (arguments.get("apply") is False or arguments.get("preview") is True):
		return  # a preview writes nothing
	response = payload.get("tool_response")
	if refused(response):
		print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": refusal_note(tool, response)}}))
		return
	cwd = payload.get("cwd")
	base = Path(cwd) if isinstance(cwd, str) and cwd else root
	found = paths_in(arguments, base) | paths_in(arguments, root) | paths_in(response_texts(response), base) | paths_in(response_texts(response), root)
	append_record(root, tool.split("__")[-1], found)


def recorded(root: Path) -> Set[str]:
	found: Set[str] = set()
	try:
		lines = (root / RECORD).read_text(encoding="utf-8", errors="replace").splitlines()
	except OSError:
		return found
	for line in lines:
		try:
			row = json.loads(line)
		except ValueError:
			continue
		if isinstance(row, dict) and isinstance(row.get("paths"), list):
			found.update(str(path).replace("\\", "/") for path in row["paths"])
	return found


def hand_edits(root: Path) -> List[str]:
	"""Paths (or folders ending in `/`) that `docs/mod/hand-edits.md` lists with a reason."""
	try:
		lines = (root / HAND_EDITS).read_text(encoding="utf-8-sig", errors="replace").splitlines()
	except OSError:
		return []
	found = []
	for line in lines:
		match = HAND_LINE.match(line)
		if match:
			found.append(match.group(1).strip().replace("\\", "/"))
	return found


def agent_tools_configured(root: Path) -> bool:
	try:
		return SERVER in json.loads((root / ".mcp.json").read_text(encoding="utf-8")).get("mcpServers", {})
	except (OSError, ValueError, AttributeError):
		return False


def git(root: Path, *arguments: str) -> Optional[List[str]]:
	try:
		done = subprocess.run(["git", "-c", "core.quotepath=off", *arguments], cwd=root, capture_output=True, text=True,
			encoding="utf-8", errors="replace", timeout=60)
	except (OSError, subprocess.TimeoutExpired):
		return None
	return done.stdout.splitlines() if done.returncode == 0 else None


def install_commit(root: Path) -> Optional[str]:
	"""The commit that first added `.tools/check.py`, else the repository's first commit, else None."""
	added = git(root, "log", "--diff-filter=A", "--format=%H", "--reverse", "--", ".tools/check.py")
	if added:
		return added[0]
	roots = git(root, "rev-list", "--max-parents=0", "HEAD")
	return roots[-1] if roots else None


def new_or_changed(root: Path) -> Optional[List[str]]:
	"""Covered mod files that are new or differ from the install commit; None when Git cannot say."""
	base = install_commit(root)
	if base is None:
		return None
	changed = git(root, "diff", "--name-only", "--no-renames", "--diff-filter=AM", base, "--")
	untracked = git(root, "ls-files", "--others", "--exclude-standard")
	if changed is None or untracked is None:
		return None
	return sorted({path for path in changed + untracked if tool_for(path)})


def line_for(path: str, tool: str) -> str:
	return (f"written without {tool}: call it (it validates the file), or add the line `- {path}: <why a hand edit is needed>` "
		f"to {HAND_EDITS.as_posix()}")


def check_findings(root: Path, paths: Optional[Sequence[str]] = None) -> Tuple[List[Tuple[str, str, str, str]], Optional[str]]:
	"""(rule, level, path, message) rows, and a note saying why nothing was checked (None when the check ran)."""
	if (root / "CLAUDE_template.md").is_file():
		return [], "the kit's own source package is not a mod"
	if not agent_tools_configured(root):
		return [], f"no {SERVER} server in .mcp.json, so no write tool to require"
	files = new_or_changed(root)
	if files is None:
		return [], "Git cannot say which mod files are new or changed"
	if paths is not None:
		wanted = {str(path).replace("\\", "/") for path in paths}
		files = [path for path in files if path in wanted]
	written, edited = recorded(root), hand_edits(root)
	rows = []
	for path in files:
		if path in written or any(path == item or (item.endswith("/") and path.startswith(item)) for item in edited):
			continue
		tool = tool_for(path) or "an Agent Tools write tool"
		rows.append((RULE, "error", path, line_for(path, tool)))
	return rows, None


def main(argv: Optional[Sequence[str]] = None, root: Path = REPO_ROOT) -> int:
	parser = argparse.ArgumentParser(prog="check.py tool-writes", description=(__doc__ or "").split("\n\n")[0])
	parser.add_argument("--hook", choices=("post-tool",), help="Claude Code hook adapter (reads the hook JSON)")
	parser.add_argument("--record", nargs="+", metavar="PATH", help="record that these files were written by a write tool")
	parser.add_argument("--tool", default="hoi4_write", help="with --record: the write tool's name")
	arguments = parser.parse_args(argv)
	if arguments.hook == "post-tool":
		with contextlib.suppress(Exception):  # a hook never fails the tool call
			payload = json.loads(sys.stdin.read() or "{}")
			if isinstance(payload, dict):
				hook_post_tool(payload, root)
		return 0
	if arguments.record:
		found = {path for path in (normalise(item, root) for item in arguments.record) if path}
		append_record(root, arguments.tool, found)
		skipped = len(arguments.record) - len(found)
		print(f"tool-writes: recorded {len(found)} path(s)" + (f", {skipped} not a covered mod path" if skipped else ""))
		return 0
	rows, note = check_findings(root)
	for rule, level, path, message in rows:
		print(f"{path}: {level} {rule} {message}")
	print(f"tool-writes: {len(rows)} error" + (f" (not checked: {note})" if note else ""))
	return 1 if rows else 0


if __name__ == "__main__":
	os.environ.setdefault("PYTHONUTF8", "1")
	raise SystemExit(main())
