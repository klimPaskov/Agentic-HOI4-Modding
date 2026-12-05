"""Tests for the map write guard (audits/map_guard.py)."""

from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from audits import map_guard

TOOL = "mcp__hoi4_agent_tools__hoi4_map_rewrite"
FINGERPRINT = "a" * 64


def decision(tool_input, tool_name=TOOL):
	out = io.StringIO()
	with redirect_stdout(out):
		map_guard.hook_pre_tool({"tool_name": tool_name, "tool_input": tool_input})
	text = out.getvalue().strip()
	return json.loads(text)["hookSpecificOutput"] if text else None


class MapGuardTest(unittest.TestCase):
	def test_a_write_without_a_baseline_is_refused_with_the_remedy(self):
		result = decision({"operations": [{"kind": "add_landmass"}]})
		self.assertEqual(result["permissionDecision"], "deny")
		self.assertIn("hoi4_map_inspect", result["permissionDecisionReason"])
		self.assertIn("baselineFingerprint", result["permissionDecisionReason"])
		self.assertIn("Never hand-edit", result["permissionDecisionReason"])

	def test_a_write_with_a_baseline_passes(self):
		self.assertIsNone(decision({"operations": [{"kind": "add_landmass"}], "baselineFingerprint": FINGERPRINT}))

	def test_a_preview_and_a_new_world_need_no_baseline(self):
		self.assertIsNone(decision({"preview": True, "operations": [{"kind": "add_landmass"}]}))
		self.assertIsNone(decision({"operations": [{"kind": "create_world", "reference": {"imagePath": "w.png"}}]}))
		self.assertEqual(decision({"operations": [{"kind": "create_world"}, {"kind": "split_state"}]})["permissionDecision"], "deny")

	def test_other_tools_are_left_alone(self):
		self.assertIsNone(decision({"operations": []}, tool_name="mcp__hoi4_agent_tools__hoi4_map_inspect"))

	def test_the_shipped_settings_register_the_hook(self):
		self.assertEqual(map_guard.check(map_guard.REPO_ROOT), [])


if __name__ == "__main__":
	unittest.main()
