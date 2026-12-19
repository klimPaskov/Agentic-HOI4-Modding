"""Tests for `.tools/audits/mcp_paths.py`: an MCP server entry that points at a deleted runtime fails."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from audits import mcp_paths


class McpPathsTest(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory()
		self.root = Path(self.folder.name)

	def tearDown(self):
		self.folder.cleanup()

	def config(self, servers):
		(self.root / ".mcp.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
		return mcp_paths.check_findings(self.root)

	def test_a_script_in_a_deleted_runtime_folder_fails(self):
		gone = str(self.root / "runtime-v470" / "dist" / "bin" / "stdio.js")
		findings = self.config({"hoi4_agent_tools": {"command": "node", "args": [gone]}})
		self.assertEqual([(rule, path) for rule, _level, path, _message in findings], [("MCP-SERVER-PATH", ".mcp.json")])
		self.assertIn("runtime-v470", findings[0][3])

	def test_existing_files_bare_programs_flags_and_unset_variables_pass(self):
		script = self.root / "runtime-v4223" / "stdio.js"
		script.parent.mkdir()
		script.write_text("", encoding="utf-8")
		servers = {
			"tools": {"command": "node", "args": [str(script), "--stdio"]},
			"relative": {"command": "node", "args": ["runtime-v4223/stdio.js"]},
			"wrapper": {"command": "hoi4-agent-tools.cmd", "args": []},
			"elsewhere": {"command": "node", "args": ["$HOI4_FACTORY_UNSET_TEST_VAR/stdio.js"]},
			"url": {"command": "npx", "args": ["mcp-remote", "https://example.invalid/mcp"]},
		}
		self.assertEqual(self.config(servers), [])

	def test_no_config_and_an_unrelated_path_scope_pass(self):
		self.assertEqual(mcp_paths.check_findings(self.root), [])
		self.config({"x": {"command": "node", "args": [str(self.root / "gone.js")]}})
		self.assertEqual(mcp_paths.check_findings(self.root, ["common/ideas/a.txt"]), [])


if __name__ == "__main__":
	unittest.main()
