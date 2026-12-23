"""Picture guard: in a live build a helper makes the pictures, so the chat the user watches never stands still.

	python -B .tools/check.py picture-guard --hook pre-tool   # Claude Code hook adapter (stdin: the hook's JSON)
	python -B .tools/check.py picture-guard                   # check that the hook is registered, exit 1 on a problem

One generated picture takes one to two minutes. Made in the main chat, the pictures of a first
version add up to six minutes in which nothing else moves. The hook refuses the first try of each picture in the main chat of a live build and names
the helper to start. A helper's own call passes, and so does a repeated call, for a client that does not mark its helpers.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

if __package__ in (None, ""):
	sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
	from audits import map_guard, mod_plan
else:
	from . import map_guard, mod_plan

REPO_ROOT = Path(__file__).resolve().parents[2]
SETTINGS = Path(".claude/settings.json")
STATE = Path(".tmp/picture-guard.json")
MATCHER = "mcp__.*__hoi4_image_(icon|picture|portrait|flag|unit|interface|generate|edit)"
REASON = ("A picture takes one to two minutes and the user is watching. Start `hoi4-icon-artist` (portraits: `hoi4-portrait-creator`) in "
	"the background with this brief and the look sheet of docs/mod/identity.md, all pictures you need now in one order, and go on with "
	"the files. A picture of the game stands in until it is there. If you are that helper, repeat the call.")


def paid(value: Any) -> bool:
	return value is True or str(value).lower() == "true"


def hook_pre_tool(payload: Dict[str, Any], root: Path = REPO_ROOT) -> int:
	arguments = payload.get("tool_input")
	if payload.get("agent_id") or not isinstance(arguments, dict) or not paid(arguments.get("approve")):
		return 0
	ledger = mod_plan.load_json(root / mod_plan.LEDGER)
	if ledger is None or mod_plan.depth_of(ledger) != "live":
		return 0
	key = f"{payload.get('session_id')}:{payload.get('tool_name')}:{arguments.get('asset')}"
	seen = (mod_plan.load_json(root / STATE) or {}).get("seen") or []
	if key in seen:
		return 0
	(root / STATE).parent.mkdir(parents=True, exist_ok=True)
	mod_plan.save_json(root / STATE, {"seen": [*seen[-200:], key]})
	print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": REASON}}))
	return 0


def check(root: Path) -> List[str]:
	try:
		hooks = json.loads((root / SETTINGS).read_text(encoding="utf-8")).get("hooks", {})
	except (OSError, ValueError):
		return [f"{SETTINGS.as_posix()} is missing or unreadable"]
	for group in hooks.get("PreToolUse", []):
		if group.get("matcher") == MATCHER and any("picture-guard --hook pre-tool" in hook.get("command", "") for hook in group.get("hooks", [])):
			return []
	return [f"{SETTINGS.as_posix()}: no PreToolUse hook with matcher `{MATCHER}` runs `check.py picture-guard --hook pre-tool`"]


def main(argv: Optional[Sequence[str]] = None, root: Path = REPO_ROOT) -> int:
	parser = argparse.ArgumentParser(prog="check.py picture-guard", description=(__doc__ or "").split("\n\n")[0])
	parser.add_argument("--hook", choices=("pre-tool",), help="Claude Code hook adapter (reads the hook JSON)")
	if parser.parse_args(argv).hook:
		return hook_pre_tool(map_guard.read_payload(), root)
	problems = check(root)
	print("\n".join(f"picture-guard: {problem}" for problem in problems) or "picture-guard: the picture hook is registered")
	return 1 if problems else 0


if __name__ == "__main__":
	raise SystemExit(main())
