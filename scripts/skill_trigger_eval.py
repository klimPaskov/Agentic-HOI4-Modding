#!/usr/bin/env python3
"""Check which skill a model loads first for prompts a modder types.

Usage: python scripts/skill_trigger_eval.py [--set scripts/skill_triggers.json] [--only tune|holdout] [--model haiku]
                                            [--out results.json]

Each prompt runs in a fresh scratch mod folder that holds the kit's instruction template as CLAUDE.md and the kit's
skills, with no hooks and only the Skill tool allowed, for one model turn of the Claude Code CLI on the user's own
sign-in. The first Skill call in its event stream is the choice. A prompt passes when that skill is in `accept` and no
`reject` skill is called. With an empty `accept`, any first skill outside `reject` passes, and so does none.

Rerun it with --record after every change to a skill's name or description: the record keeps a hash of every
description, and an offline test fails while a description differs from the one the last recorded run saw. Including prompts that must not load a skill catches a
skill that loads too eagerly. One run costs about $0.02 per prompt on Haiku. It needs `claude` on PATH.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "scripts" / "skill_triggers.lock.json"


def description_hashes(root: Path = ROOT) -> Dict[str, str]:
	"""The SHA-256 of each skill's description line, by skill folder name."""
	hashes = {}
	for path in sorted((root / ".claude" / "skills").glob("*/SKILL.md")):
		line = next((line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("description:")), "")
		hashes[path.parent.name] = hashlib.sha256(line.strip().encode("utf-8")).hexdigest()
	return hashes


def record(results: Sequence[Dict[str, object]], model: str, lock: Path = LOCK) -> None:
	passed = sum(1 for result in results if result["pass"])
	data = {"model": model, "date": datetime.date.today().isoformat(), "passed": passed, "total": len(results),
		"failed": sorted(str(result["id"]) for result in results if not result["pass"]), "descriptions": description_hashes()}
	lock.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")


def skills_called(events: Sequence[Dict[str, object]]) -> List[str]:
	"""Skill names in the order the model called the Skill tool."""
	called = []
	for event in events:
		if event.get("type") != "assistant":
			continue
		message = event.get("message")
		content = message.get("content") if isinstance(message, dict) else None
		for part in content if isinstance(content, list) else []:
			if isinstance(part, dict) and part.get("type") == "tool_use" and part.get("name") == "Skill":
				arguments = part.get("input")
				name = arguments.get("skill") if isinstance(arguments, dict) else None
				if isinstance(name, str):
					called.append(name)
	return called


def verdict(case: Dict[str, object], called: Sequence[str]) -> bool:
	accept = [str(name) for name in case.get("accept") or []]
	reject = {str(name) for name in case.get("reject") or []}
	if reject & set(called):
		return False
	if not accept:
		return True
	return bool(called) and called[0] in accept


def parse_stream(text: str) -> List[Dict[str, object]]:
	events = []
	for line in text.splitlines():
		try:
			event = json.loads(line)
		except ValueError:
			continue
		if isinstance(event, dict):
			events.append(event)
	return events


def scratch_mod(folder: Path) -> Path:
	mod = folder / "mod"
	(mod / ".claude").mkdir(parents=True)
	shutil.copytree(ROOT / ".claude" / "skills", mod / ".claude" / "skills")
	shutil.copyfile(ROOT / "CLAUDE_template.md", mod / "CLAUDE.md")
	return mod


def run_case(claude: str, mod: Path, prompt: str, model: str) -> Dict[str, object]:
	env = dict(os.environ)
	env.pop("ANTHROPIC_API_KEY", None)
	done = subprocess.run([claude, "-p", "--model", model, "--max-turns", "1", "--output-format", "stream-json", "--verbose",
		"--tools", "Skill", "--strict-mcp-config", "--no-session-persistence"], input=prompt, cwd=mod, env=env,
		capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
	events = parse_stream(done.stdout)
	cost = next((event.get("total_cost_usd") for event in events if event.get("type") == "result"), None)
	return {"called": skills_called(events), "cost": cost}


def main(argv: Optional[Sequence[str]] = None) -> int:
	parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
	parser.add_argument("--set", type=Path, default=ROOT / "scripts" / "skill_triggers.json")
	parser.add_argument("--only", choices=("tune", "holdout"))
	parser.add_argument("--model", default="haiku")
	parser.add_argument("--out", type=Path)
	parser.add_argument("--record", action="store_true", help="after a full run, save its counts and the description hashes")
	arguments = parser.parse_args(argv)
	claude = shutil.which("claude")
	if not claude:
		print("skill_trigger_eval: the claude command is not on PATH", file=sys.stderr)
		return 2
	cases = [case for case in json.loads(arguments.set.read_text(encoding="utf-8"))["prompts"]
		if not arguments.only or case.get("set") == arguments.only]
	results = []
	with tempfile.TemporaryDirectory() as folder:
		mod = scratch_mod(Path(folder))
		for case in cases:
			outcome = run_case(claude, mod, str(case["prompt"]), arguments.model)
			outcome.update({"id": case["id"], "set": case.get("set"), "pass": verdict(case, outcome["called"])})
			results.append(outcome)
			first = outcome["called"][0] if outcome["called"] else "none"
			print(f"{case['id']} {'pass' if outcome['pass'] else 'FAIL'} first={first} accept={case.get('accept')}", flush=True)
	passed = sum(1 for result in results if result["pass"])
	print(f"skill triggers: {passed} of {len(results)} pass")
	if arguments.out:
		arguments.out.write_text(json.dumps(results, indent=1), encoding="utf-8")
	if arguments.record and not arguments.only:
		record(results, arguments.model)
	return 0 if passed == len(results) else 1


if __name__ == "__main__":
	sys.exit(main())
