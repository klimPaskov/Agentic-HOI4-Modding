"""The skills point at good places in the installed base game. Each file and id has to exist in the installed version.

A pointer is a table row that starts with a game file and an id, both in backticks, under a heading that names the installed game.
Without the game on this computer the test is skipped, so run it once on a computer with the game after each game update.
"""

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".tools"))
from lib import game

ROW = re.compile(r"^\| `((?:common|events|interface|history|localisation|map|gfx)/[^`]+)` \| `([^`]+)` \|", re.MULTILINE)


def pointers():
	for path in sorted((ROOT / ".claude/skills").glob("*/references/*.md")):
		text = path.read_text(encoding="utf-8")
		for part in re.split(r"^## ", text, flags=re.MULTILINE):
			if "installed game" in part.split("\n", 1)[0]:
				for file, name in ROW.findall(part):
					yield path.relative_to(ROOT).as_posix(), file, name


class ExamplePointers(unittest.TestCase):
	def test_there_are_pointers(self):
		self.assertTrue(list(pointers()))

	def test_every_pointer_exists_in_the_installed_game(self):
		folder = game.game_dir()
		# other tests bring a stand-in folder with a few files, the real game has far more than fifty focus files
		if folder is None or len(list((folder / "common/national_focus").glob("*.txt"))) < 50:
			self.skipTest("Hearts of Iron IV is not installed here")
		for skill, file, name in pointers():
			with self.subTest(pointer=f"{skill}: {file} {name}"):
				self.assertTrue((folder / file).is_file(), "the file is gone")
				self.assertRegex((folder / file).read_text(encoding="utf-8-sig", errors="replace"), rf"(?<![\w.]){re.escape(name)}(?![\w.])")


if __name__ == "__main__":
	unittest.main()
