"""`.tools/audits/new_country.py` on a temporary mod: what it writes passes `load-rules`.

Run from the mod root: `python -B .tools/tests/test_new_country.py`.
"""

import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS / "audits"))
sys.path.insert(0, str(TOOLS))

import audit_load_rules as rules
import new_country

TEXTS = ["--male", "Brannoc,Torvin Two", "--female", "Ilsa", "--surnames", "Brandt",
	"--title", "The Secession", "--desc", "Kessmark declares itself.", "--country-desc", "Up from the hills: éveil."]


class NewCountryTest(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory()
		self.root = Path(self.folder.name) / "mod"
		self.game = Path(self.folder.name) / "game"
		(self.game / "common/country_tags").mkdir(parents=True)
		(self.game / "common/country_tags/00_countries.txt").write_text('POR = "countries/Portugal.txt"\n', encoding="utf-8")
		self.write("common/country_tags/KSM_tags.txt", 'KSM = "countries/Kessmark.txt"\n')
		self.write("history/countries/KSM - Kessmark.txt", "set_politics = {\n\truling_party = democratic\n}\n")

	def tearDown(self):
		self.folder.cleanup()

	def write(self, relative, content):
		path = self.root / relative
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(content, encoding="utf-8", newline="\n")

	def run_for(self, tag="KSM", *extra, game=None):
		return new_country.main([tag, *TEXTS, *extra, "--root", str(self.root), "--game", str(game or self.game)])

	def test_the_written_files_pass_load_rules(self):
		self.write("history/states/697-Kessmark.txt", "state = {\n\tid = 697\n\tresources = { steel = 4 }\n\thistory = {\n\t\towner = KSM\n"
			"\t\tbuildings = { industrial_complex = 3 arms_factory = 2 }\n\t}\n}\n")
		self.assertEqual(len(rules.scan(self.root, (), self.game)), 1)
		self.assertEqual(self.run_for(), 0)
		self.assertEqual(rules.scan(self.root, (), self.game), [])
		self.assertFalse((self.root / "common/bookmarks").exists(), "the country stands in the normal 1936 start")
		self.assertEqual(self.run_for("KSM", "--scenario"), 0)
		bookmark = (self.root / "common/bookmarks/KSM_bookmark.txt").read_bytes()
		self.assertIn(b"ideology = democratic", bookmark)
		self.assertIn(b'"---" = {', bookmark)
		self.assertNotIn(b"minor = yes", bookmark)
		self.assertFalse(bookmark.startswith(b"\xef\xbb\xbf"))
		loc = (self.root / "localisation/english/KSM_bookmark_l_english.yml").read_bytes()
		self.assertTrue(loc.startswith(b"\xef\xbb\xbfl_english:\n"))

	def test_a_second_run_keeps_what_is_there(self):
		self.run_for()
		self.write("common/names/KSM_names.txt", "KSM = { male = { names = { Hale } } surnames = { Halloran } }\n")
		self.assertEqual(self.run_for(), 0)
		self.assertIn("Hale", (self.root / "common/names/KSM_names.txt").read_text(encoding="utf-8"))

	def test_minor_and_a_missing_game(self):
		self.assertEqual(self.run_for(game=self.root / "no-game"), 2)
		self.assertFalse((self.root / "common/names").exists())
		self.assertEqual(self.run_for("KSM", "--scenario", "--minor"), 0)
		self.assertIn("minor = yes", (self.root / "common/bookmarks/KSM_bookmark.txt").read_text(encoding="utf-8"))

	def test_nothing_is_written_for_an_unknown_tag_or_over_a_file(self):
		self.assertEqual(self.run_for("XYZ"), 2)
		self.write("common/bookmarks/KSM_bookmark.txt", "bookmarks = { }\n")
		self.assertEqual(self.run_for("KSM", "--scenario"), 2)
		self.assertFalse((self.root / "common/names").exists())


if __name__ == "__main__":
	unittest.main()
