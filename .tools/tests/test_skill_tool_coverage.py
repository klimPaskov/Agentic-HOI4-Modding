"""Every HOI4 Agent Tools route a fresh install lists by default is named by at least one skill file.

A tool that no skill names is a tool an agent never calls. The core profile (`REQUIRED_TOOLS` of
`scripts/refresh_mcp_package_pin.py`) is the list Setup requires, so a tool added there needs a line in the skill
where an agent meets it. Run from the repository root:
`python -B -m unittest discover -s .tools/tests -p "test_skill_tool_coverage.py"`.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if not (ROOT / "scripts" / "refresh_mcp_package_pin.py").is_file():
	raise unittest.SkipTest("an installed mod without the kit's release scripts")
sys.path.insert(0, str(ROOT / "scripts"))

import refresh_mcp_package_pin as pin

# Routes that exist for the host or for one skill family and are covered by a skill under another spelling.
SKILL_TEXT_SUFFIXES = {".md"}


def skill_text() -> str:
	parts = []
	for path in sorted((ROOT / ".claude" / "skills").rglob("*")):
		if path.is_file() and path.suffix in SKILL_TEXT_SUFFIXES:
			parts.append(path.read_text(encoding="utf-8", errors="replace"))
	return "\n".join(parts)


class SkillToolCoverageTest(unittest.TestCase):
	def test_every_core_tool_is_named_by_a_skill(self):
		text = skill_text()
		unnamed = [tool for tool in pin.REQUIRED_TOOLS if tool not in text]
		self.assertEqual(unnamed, [], "core Agent Tools named by no skill; add one line where an agent meets each, "
			"for example in .claude/skills/hoi4-project-rules/references/mcp-usage.md (Route notes)")

	def test_the_checks_that_find_real_faults_are_named(self):
		text = skill_text()
		for tool in ("hoi4.script_guard", "hoi4.mod_health", "hoi4.package_check", "hoi4.mechanic_test",
				"hoi4.scenario_test", "hoi4.unit_inspect", "hoi4.compat_check"):
			self.assertIn(tool, text, tool)

	def test_a_tool_named_by_no_skill_is_found(self):
		self.assertNotIn("hoi4.no_such_tool_for_this_test", skill_text())


if __name__ == "__main__":
	unittest.main()
