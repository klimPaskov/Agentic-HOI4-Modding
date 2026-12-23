"""Fixture tests for `.tools/audits/country_rules.py` (run through `audit_load_rules.scan`).

The wrong shapes are copied from a benchmark proof mod, which game 1.20.1 rejected four ways.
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

NAMES = "KSM = {\n\tmale = {\n\t\tnames = { Brannoc Hale \"Torvin Two\" }\n\t}\n\tsurnames = { Karrowick }\n\tcallsigns = { }\n}\n"
BOOKMARK = "bookmarks = {\n\tbookmark = {\n\t\tname = \"KSM_B\"\n\t\tdate = 1936.1.1.12\n\t\t\"KSM\"={\n\t\t\thistory = \"KSM_D\"\n\t\t}\n\t}\n}\n"
IDEAS = ("ideas = {\n\tcountry = {\n\t\tKSM_children_of_the_hills = {\n\t\t\tpicture = generic_navy_bonus\n\t\t}\n"
	"\t\tKSM_hill_blood = {\n\t\t\tpicture = generic_navy_bonus\n\t\t\thidden = yes\n\t\t\tremoval_cost = -1\n\t\t}\n\t}\n}\n")


def state(owner="KSM", civilian=3, military=2, resources=True, extra="", dated=""):
	buildings = ""
	if civilian is not None:
		buildings = f"buildings = {{ industrial_complex = {civilian} arms_factory = {military} 697 = {{ naval_base = 1 }} }}"
	return ("state = {\n\tid = 697\n\tname = \"STATE_697\"\n" + ("\tresources = { steel = 4 }\n" if resources else "") +
		f"\thistory = {{\n\t\towner = {owner}\n\t\t{buildings}\n{extra}{dated}\t}}\n}}\n")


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

	def country(self, names=True, bookmark=True, states=True):
		self.write("common/country_tags/KSM_tags.txt", 'KSM = "countries/Kessmark.txt"\n')
		self.write("history/countries/KSM - Kessmark.txt", "capital = 697\n")
		if names:
			self.write("common/names/KSM_names.txt", NAMES)
		if bookmark:
			self.write("common/bookmarks/KSM_bookmark.txt", BOOKMARK)
		if states:
			self.write("history/states/697-Kessmark.txt", state())

	def found(self, paths=()):
		return [(item.rule, item.path, item.line) for item in rules.scan(self.root, paths, self.game)]

	def test_a_bare_major_version_is_an_error_and_a_minor_version_is_not(self):
		self.write("descriptor.mod", 'name="Kessmark"\nversion="1.0"\nsupported_version="1.*"\n')
		self.assertEqual(self.found(), [("LOAD-DESCRIPTOR-VERSION", "descriptor.mod", 3)])
		for good in ("1.20.*", "*", "1.20.1", "1.20.1.*"):
			self.write("descriptor.mod", f'name="A"\nsupported_version="{good}"\n')
			self.assertEqual(self.found(), [], good)

	def test_the_message_names_the_installed_games_version(self):
		(self.game / "launcher-settings.json").write_text('{"rawVersion": "1.20.1.0"}', encoding="utf-8")
		self.write("descriptor.mod", 'name="A"\nsupported_version="1.*"\n')
		message = rules.scan(self.root, (), self.game)[0].message
		self.assertIn('supported_version="1.20.*"', message)

	def test_a_version_for_another_minor_than_the_installed_game_is_a_warning(self):
		(self.game / "launcher-settings.json").write_text('{"rawVersion": "1.20.3.0"}', encoding="utf-8")
		self.write("descriptor.mod", 'name="A"\nsupported_version="1.19.*"\n')
		self.assertEqual(self.found(), [("LOAD-DESCRIPTOR-VERSION-OLD", "descriptor.mod", 2)])
		for good in ("1.20.*", "*", "1.20.3", "1.20.3.*"):
			self.write("descriptor.mod", f'name="A"\nsupported_version="{good}"\n')
			self.assertEqual(self.found(), [], good)

	def test_a_state_building_above_the_games_cap_is_an_error_and_a_mod_cap_overrides_it(self):
		(self.game / "common/buildings").mkdir(parents=True)
		(self.game / "common/buildings/00_buildings.txt").write_text(
			"buildings = {\n\tinfrastructure = {\n\t\tlevel_cap = {\n\t\t\tstate_max = 5\n\t\t}\n\t}\n}\n", encoding="utf-8")
		self.write("history/states/697-Kessmark.txt", state(extra="\t\tbuildings = { infrastructure = 6 }\n"))
		self.assertIn(("LOAD-STATE-BUILDING-CAP", "history/states/697-Kessmark.txt", 8), self.found())
		self.write("history/states/697-Kessmark.txt", state(extra="\t\tbuildings = { infrastructure = 5 }\n"))
		self.assertNotIn("LOAD-STATE-BUILDING-CAP", [rule for rule, _path, _line in self.found()])
		self.write("common/buildings/KSM_buildings.txt", "buildings = {\n\tinfrastructure = {\n\t\tlevel_cap = { state_max = 8 }\n\t}\n}\n")
		self.write("history/states/697-Kessmark.txt", state(extra="\t\tbuildings = { infrastructure = 6 }\n"))
		self.assertNotIn("LOAD-STATE-BUILDING-CAP", [rule for rule, _path, _line in self.found()])

	def test_a_role_in_a_unit_ratio_is_an_error(self):
		def strategy(kind, name):
			return f"s = {{\n\tai_strategy = {{\n\t\ttype = {kind}\n\t\tid = {name}\n\t\tvalue = 50\n\t}}\n}}\n"
		(self.game / "common/ai_strategy").mkdir(parents=True)
		(self.game / "common/ai_strategy/naval.txt").write_text(
			strategy("role_ratio", "naval_screen") + strategy("unit_ratio", "screen_ship") + strategy("role_ratio", "marines") + strategy("unit_ratio", "marines"), encoding="utf-8")
		self.write("common/ai_strategy/KSM.txt", strategy("unit_ratio", "naval_screen"))
		self.assertIn(("LOAD-AI-ROLE-TOKEN", "common/ai_strategy/KSM.txt", 4), self.found())
		for kind, name in (("role_ratio", "naval_screen"), ("unit_ratio", "screen_ship"), ("unit_ratio", "marines"), ("unit_ratio", "KSM_own_unit")):
			self.write("common/ai_strategy/KSM.txt", strategy(kind, name))
			self.assertNotIn("LOAD-AI-ROLE-TOKEN", [rule for rule, _path, _line in self.found()], name)

	def test_a_missing_supported_version_is_a_warning(self):
		self.write("descriptor.mod", 'name="A"\nversion="1.0"\n')
		self.assertEqual(self.found(), [("LOAD-DESCRIPTOR-VERSION-MISSING", "descriptor.mod", 1)])

	def test_hidden_inside_an_idea_is_an_error_at_its_line(self):
		self.write("common/ideas/KSM_ideas.txt", IDEAS)
		self.assertEqual(self.found(), [("LOAD-IDEA-HIDDEN-KEY", "common/ideas/KSM_ideas.txt", 8)])

	def test_the_hidden_ideas_block_and_a_hidden_ledger_are_fine(self):
		self.write("common/ideas/a.txt", "ideas = {\n\thidden_ideas = {\n\t\tKSM_x = {\n\t\t\tledger = hidden\n\t\t\tremoval_cost = -1\n\t\t}\n\t}\n}\n")
		self.assertEqual(self.found(), [])

	def test_a_new_country_needs_names_and_no_scenario_of_its_own(self):
		self.country(names=False, bookmark=False)
		self.assertEqual(self.found(), [
			("LOAD-COUNTRY-NAMES", "common/country_tags/KSM_tags.txt", 1),
		])

	def test_a_name_block_without_surnames_is_still_an_error(self):
		self.country(bookmark=True)
		self.write("common/names/KSM_names.txt", "KSM = {\n\tmale = { names = { Brannoc } }\n}\n")
		self.assertEqual(self.found(), [("LOAD-COUNTRY-NAMES", "common/country_tags/KSM_tags.txt", 1)])

	def test_a_complete_country_package_is_clean(self):
		self.country()
		self.assertEqual(self.found(), [])

	def test_a_tag_without_a_history_file_a_dynamic_tag_and_a_vanilla_tag_are_skipped(self):
		self.write("common/country_tags/KSM_tags.txt", 'KSM = "countries/Kessmark.txt"\n')
		self.write("common/country_tags/dynamic_countries.txt", 'D01 = "countries/D01.txt"\n')
		self.write("history/countries/D01 - Dyn.txt", "capital = 1\n")
		self.assertEqual(self.found(), [])
		self.write("common/country_tags/POR_tags.txt", 'POR = "countries/Portugal.txt"\n')
		self.write("history/countries/POR - Portugal.txt", "capital = 1\n")
		self.assertEqual(self.found(), [])

	def test_surnames_inside_male_are_a_name_list(self):
		self.country()
		self.write("common/names/KSM_names.txt", "KSM = { male = { names = { Hale } surnames = { Halloran } } }\n")
		self.assertEqual(self.found(), [])

	def test_without_the_games_tags_country_findings_are_only_review_candidates(self):
		self.country(names=False, bookmark=False)
		for game in (None, self.root / "no-game"):
			self.assertEqual([item.level for item in rules.scan(self.root, (), game)], ["review"])

	def test_a_run_scoped_to_the_names_or_bookmark_file_keeps_the_country_findings(self):
		self.country(names=False)
		for path in ("common/names/KSM_names.txt", "common/bookmarks/KSM_bookmark.txt"):
			self.assertEqual([rule for rule, _p, _l in self.found([path])], ["LOAD-COUNTRY-NAMES"], path)
		self.assertEqual(self.found(["events/x.txt"]), [])

	def industry(self):
		return [(rule, path) for rule, path, _l in self.found() if rule.startswith("LOAD-COUNTRY-") and rule != "LOAD-COUNTRY-NAMES"]

	def test_a_new_country_without_factories_is_an_error(self):
		self.country(states=False)
		self.write("history/states/697-Kessmark.txt", state(civilian=None))
		self.assertEqual(self.industry(), [("LOAD-COUNTRY-INDUSTRY", "common/country_tags/KSM_tags.txt")])
		message = next(i.message for i in rules.scan(self.root, (), self.game) if i.rule == "LOAD-COUNTRY-INDUSTRY")
		self.assertIn("no civilian factories (`industrial_complex`) and no military factories (`arms_factory`)", message)
		self.assertIn("2 to 5 civilian factories", message)

	def test_only_one_kind_missing_is_still_an_error(self):
		self.country(states=False)
		self.write("history/states/697-Kessmark.txt", state(civilian=3, military=0))
		message = next(i.message for i in rules.scan(self.root, (), self.game) if i.rule == "LOAD-COUNTRY-INDUSTRY")
		self.assertIn("no military factories", message)
		self.assertNotIn("no civilian", message)

	def test_a_country_with_both_kinds_of_factory_passes_and_sums_over_its_states(self):
		self.country()
		self.assertEqual(self.industry(), [])
		self.country(states=False)
		self.write("history/states/1-A.txt", state(civilian=2, military=0))
		self.write("history/states/2-B.txt", state(civilian=0, military=1))
		self.assertEqual(self.industry(), [])

	def test_a_base_game_tag_the_mod_does_not_touch_is_never_reported(self):
		self.write("common/country_tags/POR_tags.txt", 'POR = "countries/Portugal.txt"\n')
		self.write("history/countries/POR - Portugal.txt", "capital = 1\n")
		self.write("history/states/9-Port.txt", state(owner="POR", civilian=None, resources=False))
		self.assertEqual(self.found(), [])

	def test_dated_blocks_are_not_the_start_owner_or_start_factories(self):
		self.country(states=False)
		self.write("history/states/697-Kessmark.txt", state(owner="POR", civilian=0, military=0,
			dated="\t\t1938.1.1 = {\n\t\t\towner = KSM\n\t\t\tbuildings = { industrial_complex = 5 arms_factory = 5 }\n\t\t}\n"))
		self.assertEqual(self.industry(), [("LOAD-COUNTRY-NO-STATES", "common/country_tags/KSM_tags.txt")])
		self.write("history/states/697-Kessmark.txt", state(civilian=0, military=0,
			dated="\t\t1938.1.1 = {\n\t\t\tbuildings = { industrial_complex = 5 arms_factory = 5 }\n\t\t}\n"))
		self.assertEqual([r for r, _p in self.industry()], ["LOAD-COUNTRY-INDUSTRY"])

	def test_a_mod_copy_of_a_base_game_state_that_gives_it_to_the_new_tag_counts(self):
		self.country(states=False)
		self.write("history/states/16-Reassigned.txt", state(civilian=4, military=2))
		self.assertEqual(self.industry(), [])

	def test_a_country_that_owns_no_state_is_a_warning(self):
		self.country(states=False)
		self.assertEqual(self.industry(), [("LOAD-COUNTRY-NO-STATES", "common/country_tags/KSM_tags.txt")])
		self.assertEqual([i.level for i in rules.scan(self.root, (), self.game)], ["warning"])

	def test_a_country_with_too_few_people_to_train_a_division_is_a_warning(self):
		for people, wanted in ((5023, [("LOAD-COUNTRY-MANPOWER", "common/country_tags/KSM_tags.txt")]), (900000, [])):
			self.country(states=False)
			self.write("history/states/697-Kessmark.txt", state().replace("\tid = 697\n", f"\tid = 697\n\tmanpower = {people}\n"))
			self.assertEqual(self.industry(), wanted)

	def test_owned_states_without_any_resources_block_are_a_warning(self):
		self.country(states=False)
		self.write("history/states/697-Kessmark.txt", state(resources=False))
		self.assertEqual(self.industry(), [("LOAD-COUNTRY-RESOURCES", "common/country_tags/KSM_tags.txt")])
		self.assertEqual([i.level for i in rules.scan(self.root, (), self.game)], ["warning"])

	def test_a_run_scoped_to_a_state_file_keeps_the_industry_finding(self):
		self.country(states=False)
		self.write("history/states/697-Kessmark.txt", state(civilian=None))
		self.assertEqual([r for r, _p, _l in self.found(["history/states/697-Kessmark.txt"])], ["LOAD-COUNTRY-INDUSTRY"])

	def test_a_quick_run_of_a_descriptor_edit_selects_load_rules(self):
		self.assertIn("load-rules", [item.name for item in check.selected_checks("quick", ["descriptor.mod"], None)])


if __name__ == "__main__":
	unittest.main()
