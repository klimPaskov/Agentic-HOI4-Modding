"""The checkpoint write guard refuses every file write while a checkpoint reply is unrecorded, and nothing else.

Run from the mod root: `python -B .tools/tests/test_checkpoint_guard.py`.
"""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from audits import checkpoint_guard, mod_plan

ROOT = Path(__file__).resolve().parents[2]


class CheckpointGuard(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory()
		self.root = Path(self.folder.name)
		self.write_ledger(level="checkpoints", stop=True, reply=False)

	def tearDown(self):
		self.folder.cleanup()

	def write_ledger(self, level, stop, reply):
		entry = {}
		if stop:
			entry["stop"] = {"shown": "Three directions and the vision", "at": "2026-12-17T10:00:00"}
		if reply:
			entry["reply"] = {"user_said": "Direction B", "at": "2026-12-17T10:05:00"}
		ledger = {"state": "planning", "planning": {"autonomy": {"level": level, "user_said": "x", "at": "2026-12-17T09:00:00"},
			"checkpoints": {"concept": entry}}}
		path = self.root / mod_plan.LEDGER
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(json.dumps(ledger), encoding="utf-8")

	def write_prompt(self, text, at):
		path = self.root / mod_plan.STATE
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(json.dumps({"prompts": [{"at": at, "text": text}]}), encoding="utf-8")

	def decide(self, tool="Write"):
		out = io.StringIO()
		with redirect_stdout(out):
			checkpoint_guard.hook_pre_tool({"tool_name": tool, "tool_input": {}}, self.root)
		text = out.getvalue().strip()
		return json.loads(text)["hookSpecificOutput"]["permissionDecisionReason"] if text else ""

	def test_before_the_reply_the_turn_must_end(self):
		self.assertIn("End the turn now", self.decide())

	def test_after_the_reply_the_reply_is_recorded_first(self):
		self.write_prompt("Direction B, the vision is fine.", "2026-12-17T10:03:00")
		reason = self.decide("mcp__hoi4_agent_tools__hoi4_focus_rewrite")
		self.assertIn("plan --checkpoint concept --user-said", reason)
		self.assertIn("Direction B, the vision is fine.", reason)

	def test_an_older_message_is_not_the_reply(self):
		self.write_prompt("Make me a mod.", "2026-12-17T09:30:00")
		self.assertIn("End the turn now", self.decide())

	def test_a_recorded_reply_opens_writes(self):
		self.write_ledger(level="checkpoints", stop=True, reply=True)
		self.assertEqual(self.decide(), "")

	def test_other_levels_and_tools_are_never_refused(self):
		self.assertEqual(self.decide("Bash"), "")
		self.assertEqual(self.decide("Read"), "")
		self.assertEqual(self.decide("mcp__hoi4_agent_tools__hoi4_focus_inspect"), "")
		self.write_ledger(level="autonomous", stop=True, reply=False)
		self.assertEqual(self.decide(), "")

	def test_no_ledger_no_refusal(self):
		(self.root / mod_plan.LEDGER).unlink()
		self.assertEqual(self.decide(), "")

	def test_the_hook_is_registered(self):
		self.assertEqual(checkpoint_guard.check(ROOT), [])


if __name__ == "__main__":
	unittest.main()
