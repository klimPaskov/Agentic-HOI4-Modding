#!/usr/bin/env python3
"""Record one anonymous usage record per finished task, when the user agreed (the improvement loop, usage-record/1).

	python -B .tools/usage.py record --category focus_tree --shape broad_idea --autonomy balanced --outcome worked \
		--tool hoi4_focus_rewrite --failed-check focus-gameplay-reference --correction too_many_questions --retries 1
	python -B .tools/usage.py consent yes|no      # after asking the user once with the paragraph `record` prints
	python -B .tools/usage.py status              # the setting, the pending count and the file of sent records
	python -B .tools/usage.py send                # post the queued records now (record does it at most once a day)
	python -B .tools/usage.py off                 # stop sharing and empty the outbox
	python -B .tools/usage.py reset               # ask the store to delete this id's records, then make a new id

Nothing is written until the user said yes: the key `share_usage_data` in `~/.hoi4-agent/settings.json` is missing
(then `record` prints the one paragraph to ask with and writes nothing), false (nothing is written) or true. The record
holds fixed values, counts, tool names from the published tool lists and rule ids. A free `--note` is one generic
sentence, filtered against the mod's own names, paths, file names, links and token shapes. A note the filter drops is
reported and the record is still written. The kept note is shown to the user in one line. The library is
`lib/usage_record.py`, a byte-identical copy of the one in the HOI4 Factory repository.

Exit codes: 0 done or nothing to do, 2 bad input.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import sys
from pathlib import Path
from typing import List, Optional, Sequence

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
semver_or_zero = _identity.semver_or_zero

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOL_NAME = re.compile(r"^hoi4[._][a-z_]+$")
CHECK_NAME = "check.py"
COUNT_FLAGS = (("retries", "retries"), ("turns", "turns"), ("tool_calls", "tool_calls"), ("duration_s", "duration_s"))


def default_agent_client() -> str:
	"""The client's own environment variable, else `other`."""
	if os.environ.get("CLAUDECODE"):
		return "claude_code"
	if any(name.startswith("CODEX_") for name in os.environ):
		return "codex"
	return "other"


def tool_names(given: Sequence[str]) -> List[str]:
	"""Bare tool names: an MCP prefix (`mcp__server__name`) is cut off."""
	return [name.strip().split("__")[-1] for name in given if name.strip()]


def build_parser() -> argparse.ArgumentParser:
	parser = argparse.ArgumentParser(prog="usage.py", description=(__doc__ or "").split("\n\n")[0])
	sub = parser.add_subparsers(dest="command", required=True)
	record = sub.add_parser("record", help="write one usage record when the user agreed")
	record.add_argument("--category", required=True, choices=usage_record.TASK_CATEGORIES)
	record.add_argument("--shape", required=True, choices=usage_record.REQUEST_SHAPES)
	record.add_argument("--autonomy", required=True, choices=usage_record.AUTONOMY)
	record.add_argument("--outcome", required=True, choices=usage_record.OUTCOMES)
	record.add_argument("--failed-check", action="append", default=[], metavar="RULE", help="a kit check rule id that failed (repeatable)")
	record.add_argument("--correction", action="append", default=[], choices=usage_record.CORRECTIONS, metavar="KIND",
		help="one user correction of this kind (repeatable, counted): " + ", ".join(usage_record.CORRECTIONS))
	record.add_argument("--tool", action="append", default=[], metavar="NAME", help="a tool used (repeatable)")
	record.add_argument("--retries", type=int)
	record.add_argument("--turns", type=int)
	record.add_argument("--tool-calls", type=int, dest="tool_calls")
	record.add_argument("--duration-s", type=int, dest="duration_s")
	record.add_argument("--missing-capability", action="store_true", help="the user wanted something no tool or skill does")
	record.add_argument("--note", default="", help="one generic sentence, no names, paths or mod content")
	record.add_argument("--note-shown", action="store_true", help="the user has seen the note")
	record.add_argument("--agent-client", choices=usage_record.AGENT_CLIENTS, default=None)
	record.add_argument("--model-family", choices=usage_record.MODEL_FAMILIES, default="other")
	consent = sub.add_parser("consent", help="store the user's answer")
	consent.add_argument("answer", choices=("yes", "no"))
	sub.add_parser("status", help="show the setting and the pending records")
	sub.add_parser("send", help="post the queued records now")
	sub.add_parser("off", help="stop sharing and empty the outbox")
	sub.add_parser("reset", help="ask the store to delete this id's records, then make a new id")
	return parser


SEND_TIMEOUT = 3
SEND_HTTP = None  # tests put a fake poster here


def quick_http(method: str, url: str, body: bytes) -> tuple:
	"""The library's poster with a short timeout, for the automatic send after a record."""
	import json
	import urllib.error
	import urllib.request
	request = urllib.request.Request(url, data=body or None, method=method,
		headers={"content-type": "application/json", "user-agent": f"hoi4-usage-record/{usage_record.VERSION}"})
	try:
		with urllib.request.urlopen(request, timeout=SEND_TIMEOUT) as response:
			return response.status, json.loads(response.read() or b"{}")
	except urllib.error.HTTPError as error:
		return error.code, {}
	except (OSError, ValueError):
		return 0, {}


def last_send_file(home: Optional[Path]) -> Path:
	return usage_record.home_dir(home) / "usage-data" / "kit-last-send.txt"


def send_once_a_day(home: Optional[Path], http=None) -> None:
	"""Post the outbox at most once a UTC day. A failure keeps the outbox and says nothing."""
	marker = last_send_file(home)
	today = usage_record._now().strftime("%Y-%m-%d")
	try:
		if marker.is_file() and marker.read_text(encoding="utf-8").strip() == today:
			return
		marker.parent.mkdir(parents=True, exist_ok=True)
		marker.write_text(today, encoding="utf-8")
		usage_record.send(home, http=http or SEND_HTTP or quick_http)
	except Exception:  # noqa: BLE001 (sending is best effort and never fails a task)
		return


def record_command(arguments: argparse.Namespace, root: Path, home: Optional[Path]) -> int:
	state = usage_record.consent(home)
	if state is None:
		print("usage: the user has not been asked yet, so nothing was written. Ask the user once, with exactly this paragraph:\n")
		print(usage_record.CONSENT_PARAGRAPH)
		print("\nusage: after their answer, run `python -B .tools/usage.py consent yes` or `consent no`, then record the task again.")
		return 0
	if state is False:
		print("usage: sharing is off, nothing was written.")
		return 0
	names = tool_names(arguments.tool)
	known = [name for name in names if TOOL_NAME.match(name)] + [CHECK_NAME]
	fields: dict = {}
	if names:
		fields["tools_used"] = names
	checks = [rule for rule in arguments.failed_check if usage_record.NAME.match(rule)][:10]
	if checks:
		fields["failed_checks"] = checks
	if arguments.correction:
		fields["corrections"] = {kind: arguments.correction.count(kind) for kind in dict.fromkeys(arguments.correction)}
	counts = {key: getattr(arguments, attribute) for key, attribute in COUNT_FLAGS if getattr(arguments, attribute) is not None}
	if counts:
		fields["counts"] = counts
	if arguments.missing_capability:
		fields["missing_capability"] = True
	note = arguments.note.strip()
	if note:
		kept, reasons = usage_record.filter_note(note, root)
		if not kept:
			print(f"usage: note dropped: {', '.join(reasons)}")
			note = ""
		elif not arguments.note_shown:
			# The consent text promises that a note is shown to the user first.
			print(f"usage: nothing was written yet. Show the user this sentence first: \"{note}\". Then run the same command again with "
				"--note-shown, or without --note when they do not want to share it.")
			return 0
	record = usage_record.make_record("kit", semver_or_zero(kit_version(root)), task_category=arguments.category,
		request_shape=arguments.shape, autonomy=arguments.autonomy, outcome=arguments.outcome,
		agent_client=arguments.agent_client or default_agent_client(), model_family=arguments.model_family,
		note=note or None, workspace=root, home=home, known_tools=known, **fields)
	problems = usage_record.validate(record)
	if problems:
		print("usage: nothing was written, the record is not valid: " + "; ".join(problems))
		return 2
	if not usage_record.emit(record, home):
		print("usage: nothing was written.")
		return 0
	print("usage: one anonymous record was queued.")
	send_once_a_day(home)
	if "note" in record:
		print("usage: the note the user has seen is part of it.")
	return 0


def main(argv: Optional[Sequence[str]] = None, root: Path = REPO_ROOT, home: Optional[Path] = None) -> int:
	arguments = build_parser().parse_args(argv)
	if arguments.command == "consent":
		usage_record.set_consent(arguments.answer == "yes", home)
		print("usage: sharing is on." if arguments.answer == "yes" else "usage: sharing is off and the outbox is empty.")
		return 0
	if arguments.command == "status":
		return usage_record.main(["status"])
	if arguments.command == "send":
		result = usage_record.send(home, http=SEND_HTTP or usage_record._http)
		if result["status"] == "no address":
			print(f"usage: nothing was sent, sending is switched off here. {result['kept']} record(s) stay on this computer.")
			return 0
		print(f"usage: sent {result['sent']}, refused {result['refused']}")
		return 0
	if arguments.command == "off":
		usage_record.set_consent(False, home)
		print("usage: sharing is off and the outbox is empty.")
		return 0
	if arguments.command == "reset":
		result = usage_record.reset(home, http=SEND_HTTP or usage_record._http)
		print(f"usage: new id made, old records deleted: {result.get('old_deleted')}")
		return 0
	return record_command(arguments, root, home)


if __name__ == "__main__":
	os.environ.setdefault("PYTHONUTF8", "1")
	sys.exit(main())
