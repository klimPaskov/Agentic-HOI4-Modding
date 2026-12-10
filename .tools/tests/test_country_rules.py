"""Fixture tests for `.tools/audits/country_rules.py` (run through `audit_load_rules.scan`).

The wrong shapes are copied from the Atlantis proof mod, which game 1.20.1 rejected four ways.
Run from the mod root: `python -B .tools/tests/test_country_rules.py`.
"""

import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS / "audits"))
sys.path.insert(0, str(TOOLS))

import audit_load_rules as rules
import check

NAMES = "ATL = {\n\tmale = {\n\t\tnames = { Kleitos Atlas \"Evenor Two\" }\n\t}\n\tsurnames = { Poseidonis }\n\tcallsigns = { }\n}\n"
BOOKMARK = "bookmarks = {\n\tbookmark = {\n\t\tname = \"ATL_B\"\n\t\tdate = 1936.1.1.12\n\t\t\"ATL\"={\n\t\t\thistory = \"ATL_D\"\n\t\t}\n\t}\n}\n"
IDEAS = ("ideas = {\n\tcountry = {\n\t\tATL_children_of_the_sea = {\n\t\t\tpicture = generic_navy_bonus\n\t\t}\n"
	"\t\tATL_sea_blood = {\n\t\t\tpicture = generic_navy_bonus\n\t\t\thidden = yes\n\t\t\tremoval_cost = -1\n\t\t}\n\t}\n}\n")


class CountryRulesTest(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory()
		self.root = Path(self.folder.name) / "mod"
		self.root.mkdir()
		self.game = Path(self.folder.name) / "game"
		(self.game / "common/country_tags").mkdir(parents=True)
		(self.game / "common/country_tags/00_countries.txt").write_text('POR = "countries/Portugal.txt"\n', encoding="utf-8")

	def tearDown(self):
		self.folder.cleanup()

	def write(self, relative, text):
		path = self.root / relative
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(text, encoding="utf-8", newline="\n")

	def country(self, names=True, bookmark=True):
		self.write("common/country_tags/ATL_tags.txt", 'ATL = "countries/Atlantis.txt"\n')
		self.write("history/countries/ATL - Atlantis.txt", "capital = 697\n")
		if names:
			self.write("common/names/ATL_names.txt", NAMES)
		if bookmark:
			self.write("common/bookmarks/ATL_bookmark.txt", BOOKMARK)

	def found(self, paths=()):
		return [(item.rule, item.path, item.line) for item in rules.scan(self.root, paths, self.game)]

	def test_a_bare_major_version_is_an_error_and_a_minor_version_is_not(self):
		self.write("descriptor.mod", 'name="Atlantis"\nversion="1.0"\nsupported_version="1.*"\n')
		self.assertEqual(self.found(), [("LOAD-DESCRIPTOR-VERSION", "descriptor.mod", 3)])
		for good in ("1.20.*", "*", "1.20.1", "1.20.1.*"):
			self.write("descriptor.mod", f'name="A"\nsupported_version="{good}"\n')
			self.assertEqual(self.found(), [], good)

	def test_the_message_names_the_installed_games_version(self):
		(self.game / "launcher-settings.json").write_text('{"rawVersion": "1.20.1.0"}', encoding="utf-8")
		self.write("descriptor.mod", 'name="A"\nsupported_version="1.*"\n')
		message = rules.scan(self.root, (), self.game)[0].message
		self.assertIn('supported_version="1.20.*"', message)

	def test_a_missing_supported_version_is_a_warning(self):
		self.write("descriptor.mod", 'name="A"\nversion="1.0"\n')
		self.assertEqual(self.found(), [("LOAD-DESCRIPTOR-VERSION-MISSING", "descriptor.mod", 1)])

	def test_hidden_inside_an_idea_is_an_error_at_its_line(self):
		self.write("common/ideas/ATL_ideas.txt", IDEAS)
		self.assertEqual(self.found(), [("LOAD-IDEA-HIDDEN-KEY", "common/ideas/ATL_ideas.txt", 8)])

	def test_the_hidden_ideas_block_and_a_hidden_ledger_are_fine(self):
		self.write("common/ideas/a.txt", "ideas = {\n\thidden_ideas = {\n\t\tATL_x = {\n\t\t\tledger = hidden\n\t\t\tremoval_cost = -1\n\t\t}\n\t}\n}\n")
		self.assertEqual(self.found(), [])

	def test_a_new_country_without_names_or_a_bookmark_is_two_errors(self):
		self.country(names=False, bookmark=False)
		self.assertEqual(self.found(), [
			("LOAD-COUNTRY-BOOKMARK", "common/country_tags/ATL_tags.txt", 1),
			("LOAD-COUNTRY-NAMES", "common/country_tags/ATL_tags.txt", 1),
		])

	def test_a_name_block_without_surnames_is_still_an_error(self):
		self.country(bookmark=True)
		self.write("common/names/ATL_names.txt", "ATL = {\n\tmale = { names = { Kleitos } }\n}\n")
		self.assertEqual(self.found(), [("LOAD-COUNTRY-NAMES", "common/country_tags/ATL_tags.txt", 1)])

	def test_a_complete_country_package_is_clean(self):
		self.country()
		self.assertEqual(self.found(), [])

	def test_a_tag_without_a_history_file_a_dynamic_tag_and_a_vanilla_tag_are_skipped(self):
		self.write("common/country_tags/ATL_tags.txt", 'ATL = "countries/Atlantis.txt"\n')
		self.write("common/country_tags/dynamic_countries.txt", 'D01 = "countries/D01.txt"\n')
		self.write("history/countries/D01 - Dyn.txt", "capital = 1\n")
		self.assertEqual(self.found(), [])
		self.write("common/country_tags/POR_tags.txt", 'POR = "countries/Portugal.txt"\n')
		self.write("history/countries/POR - Portugal.txt", "capital = 1\n")
		self.assertEqual(self.found(), [])

	def test_surnames_inside_male_are_a_name_list(self):
		self.country()
		self.write("common/names/ATL_names.txt", "ATL = { male = { names = { Atlas } surnames = { Eumelid } } }\n")
		self.assertEqual(self.found(), [])

	def test_without_the_games_tags_country_findings_are_only_review_candidates(self):
		self.country(names=False, bookmark=False)
		for game in (None, self.root / "no-game"):
			self.assertEqual([item.level for item in rules.scan(self.root, (), game)], ["review", "review"])

	def test_a_missing_bookmark_entry_is_a_warning(self):
		self.country(bookmark=False)
		self.assertEqual([item.level for item in rules.scan(self.root, (), self.game)], ["warning"])

	def test_a_run_scoped_to_the_names_or_bookmark_file_keeps_the_country_findings(self):
		self.country(names=False)
		for path in ("common/names/ATL_names.txt", "common/bookmarks/ATL_bookmark.txt"):
			self.assertEqual([rule for rule, _p, _l in self.found([path])], ["LOAD-COUNTRY-NAMES"], path)
		self.assertEqual(self.found(["events/x.txt"]), [])

	def test_a_quick_run_of_a_descriptor_edit_selects_load_rules(self):
		self.assertIn("load-rules", [item.name for item in check.selected_checks("quick", ["descriptor.mod"], None)])


if __name__ == "__main__":
	unittest.main()
