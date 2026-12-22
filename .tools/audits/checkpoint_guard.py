"""Checkpoint write guard: at the `checkpoints` level no file is written while a checkpoint reply is unrecorded.

	python -B .tools/check.py checkpoint-guard --hook pre-tool   # Claude Code hook adapter (stdin: the hook's JSON)
	python -B .tools/check.py checkpoint-guard                   # check that the hook is registered, exit 1 on a problem

A broad request runs at the `checkpoints` level and stops with the user at four points. A small model can record the
stop, get the reply and carry on building without recording it, and then ask the same question again later. Skill text
did not stop that, so the tool does. While a checkpoint has a recorded stop but no recorded reply, every file write
(Edit, Write, MultiEdit, NotebookEdit and the HOI4 Agent Tools writers) is refused before it runs, with the one command
that records the reply. Before the user has answered, the refusal says to end the turn. Bash stays open, so the agent
can still read and run `check.py plan --checkpoint <name> --user-said "<words>"`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

if __package__ in (None, ""):
	sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
	from audits import mod_plan
else:
	from . import mod_plan

REPO_ROOT = Path(__file__).resolve().parents[2]
SETTINGS = Path(".claude/settings.json")
MATCHER = "Edit|Write|MultiEdit|NotebookEdit|mcp__.*__hoi4_.*_(write|rewrite)"
WRITER = re.compile(r"^(Edit|Write|MultiEdit|NotebookEdit)$|^mcp__.*__hoi4_.*_(write|rewrite)$")


def read_payload() -> Dict[str, Any]:
	try:
		payload = json.loads(sys.stdin.read() or "{}")
	except ValueError:
		return {}
	return payload if isinstance(payload, dict) else {}


def open_checkpoint(root: Path, chat: str = "") -> Optional[Dict[str, str]]:
	"""The checkpoint whose stop is recorded and whose reply is not, with whether the user has answered since the stop."""
	ledger = mod_plan.load_json(root / mod_plan.LEDGER)
	if not isinstance(ledger, dict):
		return None
	level, _ = mod_plan.resolve_level(ledger, mod_plan.load_json(root / mod_plan.STATE))
	if level != "checkpoints":
		return None
	for name in mod_plan.CHECKPOINTS:
		entry = mod_plan.checkpoint_entry(ledger, name)
		stop, reply = entry.get("stop"), entry.get("reply")
		if isinstance(stop, dict) and not isinstance(reply, dict):
			since = str(stop.get("at", ""))
			state = mod_plan.load_json(root / mod_plan.STATE) or {}
			prompts = state.get("prompts") if isinstance(state.get("prompts"), list) else []
			answered = [p for p in prompts if isinstance(p, dict) and str(p.get("at", "")) >= since
				and (not chat or p.get("session", chat) == chat)]
			return {"name": name, "answered": "yes" if answered else "no", "reply": str(answered[0].get("text", ""))[:200] if answered else ""}
	return None


def reason(found: Dict[str, str]) -> str:
	name = found["name"]
	if found["answered"] == "no":
		return (f"Write refused: you recorded the `{name}` checkpoint stop and the user has not answered yet. End the turn now "
			"and wait. Their next message is the reply.")
	return (f"Write refused: the user answered the `{name}` checkpoint, but the reply is not recorded. First run "
		f"`python -B .tools/check.py plan --checkpoint {name} --user-said \"<their words, quoted exactly>\"` "
		f"(their message starts: \"{found['reply'][:80]}\"). If the reply is a question or a change, answer or apply it "
		f"in words first and show the `{name}` checkpoint again with `--shown`. Then go on.")


def hook_pre_tool(payload: Dict[str, Any], root: Optional[Path] = None) -> int:
	if not WRITER.search(str(payload.get("tool_name") or "")):
		return 0
	base = root or Path(os.environ.get("CLAUDE_PROJECT_DIR") or str(payload.get("cwd") or ".")).resolve()
	chat = str(payload.get("session_id") or "")
	mod_plan.mark_turn(base, chat, "open")
	found = open_checkpoint(base, chat)
	if found is None:
		return 0
	if mod_plan.other_chat(mod_plan.load_json(base / mod_plan.STATE), chat):
		print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason":
			f"Write refused: another chat builds this mod and waits for the user's reply to its `{found['name']}` checkpoint. Tell the "
			"user that this change waits for that reply. If their message is that reply, run `python -B .tools/check.py gate --take-over` first."}}))
		return 0
	print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
		"permissionDecisionReason": reason(found)}}))
	return 0


def check(root: Path) -> List[str]:
	try:
		hooks = json.loads((root / SETTINGS).read_text(encoding="utf-8")).get("hooks", {})
	except (OSError, ValueError):
		return [f"{SETTINGS.as_posix()} is missing or unreadable"]
	for group in hooks.get("PreToolUse", []):
		if group.get("matcher") == MATCHER and any(
				"checkpoint-guard --hook pre-tool" in hook.get("command", "") for hook in group.get("hooks", [])):
			return []
	return [f"{SETTINGS.as_posix()}: no PreToolUse hook with matcher `{MATCHER}` runs `check.py checkpoint-guard --hook pre-tool`"]


def main(argv: Optional[Sequence[str]] = None, root: Path = REPO_ROOT) -> int:
	parser = argparse.ArgumentParser(prog="check.py checkpoint-guard", description=(__doc__ or "").split("\n\n")[0])
	parser.add_argument("--hook", choices=("pre-tool",), help="Claude Code hook adapter (reads the hook JSON)")
	arguments = parser.parse_args(argv)
	if arguments.hook == "pre-tool":
		return hook_pre_tool(read_payload())
	problems = check(root)
	for problem in problems:
		print(f"checkpoint-guard: {problem}")
	if not problems:
		print("checkpoint-guard: the checkpoint write hook is registered")
	return 1 if problems else 0


if __name__ == "__main__":
	raise SystemExit(main())
