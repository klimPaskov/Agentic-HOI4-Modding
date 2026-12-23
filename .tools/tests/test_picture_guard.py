"""Tests for the picture guard of live builds (audits/picture_guard.py)."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from audits import picture_guard

TOOL = "mcp__hoi4_imagegen__hoi4_image_flag"


class PictureGuardTest(unittest.TestCase):
	def setUp(self) -> None:
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)

	def depth(self, choice: str) -> None:
		path = self.root / "docs/mod/ledger.json"
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(json.dumps({"planning": {"depth": {"choice": choice}}}), encoding="utf-8")

	def refused(self, **more: object) -> bool:
		out = io.StringIO()
		payload = {"session_id": "s", "tool_name": TOOL, "tool_input": {"asset": "KES", "approve": "true"}, **more}
		with contextlib.redirect_stdout(out):
			picture_guard.hook_pre_tool(payload, self.root)
		return "deny" in out.getvalue()

	def test_only_the_main_chat_of_a_live_build_is_stopped_and_only_once(self) -> None:
		self.assertFalse(self.refused(), "no plan yet")
		self.depth("thorough")
		self.assertFalse(self.refused())
		self.depth("live")
		self.assertFalse(self.refused(agent_id="a1"), "the helper makes it")
		self.assertFalse(self.refused(tool_input={"asset": "KES"}), "a free plan of the picture")
		self.assertTrue(self.refused())
		self.assertFalse(self.refused(), "a client that does not mark helpers is never stuck")

	def test_the_hook_is_registered(self) -> None:
		self.assertEqual(picture_guard.check(picture_guard.REPO_ROOT), [])


if __name__ == "__main__":
	unittest.main()
