"""Every skill or agent that the kit's Markdown names in backticks (`hoi4-...`) exists, so a renamed or removed skill
cannot leave a pointer an agent follows into nothing."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Names in the same shape that are not skills or agents: MCP server names and a bundled binary.
OTHER_NAMES = {"hoi4-live", "hoi4-agent-tools", "hoi4-engine"}
SOURCES = ("CLAUDE_template.md", "docs", ".claude/skills", ".claude/agents", "hoi4_wiki")


class SkillReferences(unittest.TestCase):
	def test_every_named_skill_or_agent_exists(self) -> None:
		known = {path.name for path in (ROOT / ".claude" / "skills").iterdir() if path.is_dir()}
		known |= {path.stem for path in (ROOT / ".claude" / "agents").glob("*.md")}
		files = []
		for source in SOURCES:
			path = ROOT / source
			files += [path] if path.is_file() else sorted(path.rglob("*.md"))
		missing = []
		for path in files:
			for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
				for name in re.findall(r"`(hoi4-[a-z0-9-]+)`", line):
					if name not in known and name not in OTHER_NAMES:
						missing.append(f"{path.relative_to(ROOT).as_posix()}:{number} names {name}")
		self.assertFalse(missing, "no skill or agent has these names:\n" + "\n".join(missing))


if __name__ == "__main__":
	unittest.main()
