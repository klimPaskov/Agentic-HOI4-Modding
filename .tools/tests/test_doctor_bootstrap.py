"""`doctor` says where the bootstrap installed HOI4 Agent Tools when `.mcp.json` does not run it."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from lib import doctor  # noqa: E402


class McpItem(unittest.TestCase):
	def setUp(self) -> None:
		self.temporary = tempfile.TemporaryDirectory()
		self.addCleanup(self.temporary.cleanup)
		self.mod = Path(self.temporary.name)
		config = {"mcpServers": {"hoi4_agent_tools": {"command": "hoi4-agent-tools-not-on-path"}}}
		(self.mod / ".mcp.json").write_text(json.dumps(config), encoding="utf-8")

	def test_an_installed_wrapper_is_named(self) -> None:
		wrapper = self.mod / "prefix" / "hoi4-agent-tools"
		with patch.object(doctor, "bootstrap_wrapper", lambda root: wrapper):
			item = doctor.mcp_item(self.mod)
		self.assertFalse(item.ok)
		self.assertIn(wrapper.as_posix(), item.fix)

	def test_without_an_install_it_says_to_install(self) -> None:
		with patch.object(doctor, "bootstrap_wrapper", lambda root: None):
			item = doctor.mcp_item(self.mod)
		self.assertIn("bootstrap_hoi4_agent_tools.py", item.fix)

	def test_the_bootstrap_names_its_own_folder(self) -> None:
		# The real module loads from the kit; an empty user folder holds no wrapper, a filled one does.
		home = self.mod / "home"
		environment = {"APPDATA": str(home), "XDG_DATA_HOME": str(home), "HOME": str(home), "USERPROFILE": str(home)}
		with patch.dict("os.environ", environment):
			self.assertIsNone(doctor.bootstrap_wrapper(TOOLS.parent))
			for relative in ("npm/hoi4-agent-tools.cmd", "hoi4-mod-setup/npm/bin/hoi4-agent-tools",
					"Library/Application Support/hoi4-mod-setup/npm/bin/hoi4-agent-tools"):
				path = home / relative
				path.parent.mkdir(parents=True, exist_ok=True)
				path.write_text("", encoding="utf-8")
			self.assertIsNotNone(doctor.bootstrap_wrapper(TOOLS.parent))


if __name__ == "__main__":
	unittest.main()
