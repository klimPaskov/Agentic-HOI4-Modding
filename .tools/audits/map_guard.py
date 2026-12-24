"""Map write guard: a hoi4_map_rewrite write carries the baseline of a full map inspect.

	python -B .tools/check.py map-guard --hook pre-tool   # Claude Code hook adapter (stdin: the hook's JSON)
	python -B .tools/check.py map-guard                   # check that the hook is registered, exit 1 on a problem

A new mod starts on the vanilla map, which already has many map errors. HOI4 Agent Tools refuses a map write on such
a map (REWRITE_STRUCTURE_LIMIT) unless the call hands back the `baselineFingerprint` of a full `hoi4_map_inspect` of the
untouched map. Without it the agent sees a refusal it cannot read and falls back to hand-edited map files. The hook
refuses the call before it is sent and names the one step that makes it pass. A preview and a whole new world
(`create_world` only) need no baseline.

In a live build the user sits beside the main chat, and new land takes the tool minutes in which that chat can neither build nor speak.
So the hook hands such a call of the main chat to a helper.
"""

from __future__ import annotations

import argparse
import json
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
MATCHER = "mcp__.*__hoi4_map_rewrite"
NO_BASELINE_KINDS = {"create_world"}

REASON = ("Map write refused before sending: pass `baselineFingerprint`. First call `hoi4_map_inspect` with no "
	"`lookupOnly` (a full inspect of the map before your change), then repeat this `hoi4_map_rewrite` call with "
	"`\"baselineFingerprint\": \"<the fingerprint it returned>\"`. Pre-existing vanilla map errors then stop blocking "
	"the write. If the tool still refuses, read the remedy its refusal names and follow it. Never hand-edit files "
	"under `map/` instead.")


LONG_KINDS = {"add_landmass", "create_world"}
HAND_OVER = ("The user waits beside this live build, and this call takes minutes in which you can neither build nor answer. Give it to a "
	"`hoi4-feature-builder` in the background, with the geometry file and these arguments. It checks the land afterwards and reports. Meanwhile "
	"order the flag and the leader picture and build the leader, the spirits, the mechanic, the events and the focus tree. Leave `map/`, "
	"`history/states/`, `localisation/`, `common/bookmarks/`, `common/terrain/`, `common/buildings/` and `descriptor.mod` alone until its report.")


def blocks_a_live_build(payload: Dict[str, Any], arguments: Dict[str, Any], root: Path) -> bool:
	"""True when the main chat of a live build makes new land itself. A helper's call carries an `agent_id`."""
	operations = arguments.get("operations")
	return not payload.get("agent_id") and isinstance(operations, list) and any(
		isinstance(item, dict) and item.get("kind") in LONG_KINDS for item in operations) and mod_plan.depth_of(mod_plan.load_json(root / mod_plan.LEDGER)) == "live"


def read_payload() -> Dict[str, Any]:
	try:
		payload = json.loads(sys.stdin.read() or "{}")
	except ValueError:
		return {}
	return payload if isinstance(payload, dict) else {}


def needs_baseline(arguments: Dict[str, Any]) -> bool:
	"""True when this call writes to an existing map without a baseline."""
	if arguments.get("preview") is True or arguments.get("baselineFingerprint"):
		return False
	operations = arguments.get("operations")
	if isinstance(operations, list) and operations and all(
			isinstance(item, dict) and item.get("kind") in NO_BASELINE_KINDS for item in operations):
		return False
	return True


def hook_pre_tool(payload: Dict[str, Any], root: Path = REPO_ROOT) -> int:
	if not str(payload.get("tool_name") or "").endswith("hoi4_map_rewrite"):
		return 0
	arguments = payload.get("tool_input")
	if not isinstance(arguments, dict):
		return 0
	reason = HAND_OVER if blocks_a_live_build(payload, arguments, root) else REASON if needs_baseline(arguments) else ""
	if not reason:
		return 0
	print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
		"permissionDecisionReason": reason}}))
	return 0


def check(root: Path) -> List[str]:
	try:
		hooks = json.loads((root / SETTINGS).read_text(encoding="utf-8")).get("hooks", {})
	except (OSError, ValueError):
		return [f"{SETTINGS.as_posix()} is missing or unreadable"]
	for group in hooks.get("PreToolUse", []):
		if group.get("matcher") == MATCHER and any(
				"map-guard --hook pre-tool" in hook.get("command", "") for hook in group.get("hooks", [])):
			return []
	return [f"{SETTINGS.as_posix()}: no PreToolUse hook with matcher `{MATCHER}` runs `check.py map-guard --hook pre-tool`"]


def main(argv: Optional[Sequence[str]] = None, root: Path = REPO_ROOT) -> int:
	parser = argparse.ArgumentParser(prog="check.py map-guard", description=(__doc__ or "").split("\n\n")[0])
	parser.add_argument("--hook", choices=("pre-tool",), help="Claude Code hook adapter (reads the hook JSON)")
	arguments = parser.parse_args(argv)
	if arguments.hook == "pre-tool":
		return hook_pre_tool(read_payload(), root)
	problems = check(root)
	for problem in problems:
		print(f"map-guard: {problem}")
	if not problems:
		print("map-guard: the map write hook is registered")
	return 1 if problems else 0


if __name__ == "__main__":
	raise SystemExit(main())
