"""Tests for the reminder of a live build that the user waits (audits/silence.py)."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS / "audits"))
sys.path.insert(0, str(TOOLS))

from audits import model_ceiling, silence

START = datetime.now(timezone.utc).timestamp() - 20 * 60


def entry(kind: str, minute: float, content: object, **more: object) -> str:
	when = datetime.fromtimestamp(START + minute * 60, timezone.utc).isoformat().replace("+00:00", "Z")
	return json.dumps({"type": kind, "timestamp": when, "message": {"content": content}, **more})


class SilenceTest(unittest.TestCase):
	def setUp(self) -> None:
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		self.transcript = self.root / "chat.jsonl"
		self.transcript.write_text("\n".join((entry("user", 0, "build it"), entry("assistant", 1, [{"type": "text", "text": "I start."}]),
			entry("assistant", 6, [{"type": "tool_use", "name": "Bash"}]), entry("user", 7, [{"type": "tool_result", "content": "ok"}]),
			entry("assistant", 7, [{"type": "text", "text": "helper"}], isSidechain=True))) + "\n", encoding="utf-8")
		self.payload = {"transcript_path": str(self.transcript), "session_id": "s", "tool_name": "Bash", "tool_input": {"command": "ls"}}

	def ask(self, minute: float, **more: object) -> str:
		return silence.reminder(self.root, {**self.payload, **more}, START + minute * 60)

	def test_it_counts_from_the_last_message_and_does_not_nag(self) -> None:
		self.assertEqual(self.ask(5), "")
		self.assertIn("for 7 minutes", self.ask(8))
		self.assertEqual(self.ask(9), "", "one reminder in three minutes")
		self.assertIn("for 11 minutes", self.ask(12))
		self.assertEqual(self.ask(30, agent_id="a"), "", "a helper does not talk to the user")

	def test_the_hook_says_it_in_a_live_build_only(self) -> None:
		for depth, told in (("thorough", False), ("live", True)):
			ledger = self.root / "docs/mod/ledger.json"
			ledger.parent.mkdir(parents=True, exist_ok=True)
			ledger.write_text(json.dumps({"planning": {"depth": {"choice": depth}}}), encoding="utf-8")
			out = io.StringIO()
			with contextlib.redirect_stdout(out):
				model_ceiling.hook_pre_tool(self.root, self.payload)
			self.assertEqual("additionalContext" in out.getvalue(), told, depth)
			self.assertNotIn("deny", out.getvalue())


if __name__ == "__main__":
	unittest.main()
