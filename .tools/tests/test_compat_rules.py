"""Fixture tests for `.tools/audits/audit_compat_rules.py`.

Run from the mod root: `python -B .tools/tests/test_compat_rules.py`.
"""

import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS / "audits"))
sys.path.insert(0, str(TOOLS))

import audit_compat_rules as rules

GAME_TAGS = 'GER = "countries/Germany.txt"\nPOL = "countries/Poland.txt"\nSCO = "countries/Scotland.txt"\n'
GAME_IDEOLOGIES = "ideologies = {\n\tfascism = {\n\t\ttypes = { nazism = {} }\n\t}\n\tdemocratic = {\n\t\ttypes = { liberalism = {} }\n\t}\n}\n"


class CompatRulesTest(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory()
		self.root = Path(self.folder.name) / "mod"
		self.game = Path(self.folder.name) / "game"
		self.put(self.game, "common/country_tags/00_countries.txt", GAME_TAGS)
		self.put(self.game, "common/ideologies/00_ideologies.txt", GAME_IDEOLOGIES)
		self.put(self.game, "events/Generic.txt", "add_namespace = generic\n")
		self.put(self.game, "common/countries/colors.txt", "GER = { color = rgb { 1 1 1 } }\n")

	def tearDown(self):
		self.folder.cleanup()

	@staticmethod
	def put(base, relative, text):
		path = base / relative
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_bytes(text.encode("utf-8"))

	def write(self, relative, text):
		self.put(self.root, relative, text)

	def found(self, *paths):
		return [(item.rule, item.path, item.line) for item in rules.scan(self.root, paths, self.game)]

	def test_dynamic_content_has_no_findings(self):
		self.write("events/x_events.txt", "\n".join([
			"country_event = {",
			"\tid = x.1",
			"\toption = {",
			"\t\trandom_country = { limit = { is_major = yes } add_political_power = 10 }",
			"\t\tcapital_scope = { add_extra_state_shared_building_slots = 1 }",
			"\t\trandom_list = { 50 = { add_stability = 0.1 } 50 = { add_war_support = 0.1 } }",
			"\t\tif = { limit = { tag = GER } add_political_power = 5 }",
			"\t\tx_is_authoritarian = yes",
			"\t}",
			"}",
		]) + "\n")
		self.write("common/scripted_triggers/x_compat_triggers.txt", "x_is_authoritarian = {\n\thas_government = fascism\n}\n")
		self.assertEqual(self.found(), [])

	def test_a_tag_scope_without_a_check_is_flagged_and_a_guard_silences_it(self):
		self.write("events/x_events.txt", "\n".join([
			"country_event = {",
			"\tid = x.1",
			"\toption = {",
			"\t\tGER = { add_political_power = 10 }",
			"\t\tdeclare_war_on = { target = POL type = annex_everything }",
			"\t}",
			"}",
			"country_event = {",
			"\tid = x.2",
			"\ttrigger = { country_exists = SCO }",
			"\toption = { SCO = { add_political_power = 10 } }",
			"}",
		]) + "\n")
		findings = rules.scan(self.root, (), self.game)
		self.assertEqual([(item.rule, item.path, item.line) for item in findings], [("COMPAT-HARDCODED-TAG", "events/x_events.txt", 4)])
		self.assertIn("the tag 2 time(s): GER, POL", findings[0].message)

	def test_country_bound_files_and_own_tags_stay_quiet(self):
		self.write("common/country_tags/x_tags.txt", 'XAT = "countries/Atlantis.txt"\n')
		self.write("common/national_focus/germany.txt", "focus_tree = {\n\tfocus = {\n\t\tcompletion_reward = { POL = { add_political_power = 1 } 64 = { add_core_of = GER } }\n\t}\n}\n")
		self.write("history/countries/XAT - Atlantis.txt", "capital = 64\n")
		self.write("events/GER_events.txt", "country_event = {\n\tid = ger.1\n\toption = { GER = { add_political_power = 1 } }\n}\n")
		self.write("events/x_events.txt", "country_event = {\n\tid = x.1\n\toption = { XAT = { add_political_power = 1 } }\n}\n")
		# named after the country by the name common/country_tags gives it: its own tag and its places are design
		self.write("common/decisions/germany_decisions.txt", "x_category = {\n\tx_d = { complete_effect = { GER = { add_political_power = 1 } 64 = { add_core_of = ROOT } } }\n}\n")
		self.assertEqual(self.found(), [])

	def test_state_ids_are_flagged_outside_country_bound_files(self):
		self.write("common/decisions/x_decisions.txt", "\n".join([
			"x_category = {",
			"\tx_decision = {",
			"\t\tavailable = { owns_state = 64 }",
			"\t\tcomplete_effect = {",
			"\t\t\t64 = { add_extra_state_shared_building_slots = 1 }",
			"\t\t\trandom_list = { 10 = { add_stability = 0.1 } }",
			"\t\t}",
			"\t}",
			"}",
		]) + "\n")
		findings = rules.scan(self.root, (), self.game)
		self.assertEqual([(item.rule, item.line) for item in findings], [("COMPAT-HARDCODED-STATE", 3)])
		self.assertIn("state 2 time(s): 64", findings[0].message)

	def test_a_needed_marker_silences_a_line_or_a_definition(self):
		self.write("events/x_events.txt", "\n".join([
			"country_event = { # compat: needed (the Danzig crisis is about Poland)",
			"\tid = x.1",
			"\toption = { POL = { add_political_power = 1 } }",
			"}",
			"country_event = {",
			"\tid = x.2",
			"\toption = { POL = { add_political_power = 1 } } # compat: needed (Polish only)",
			"}",
		]) + "\n")
		self.assertEqual(self.found(), [])

	def test_whole_file_overrides_are_flagged_unless_marked(self):
		self.write("events/Generic.txt", "add_namespace = generic\n")
		self.write("common/countries/colors.txt", "# compat: intended override (the game reads colours from this name only)\n")
		self.write("events/x_events.txt", "add_namespace = x\n")
		self.assertEqual(self.found(), [("COMPAT-WHOLE-FILE-OVERRIDE", "events/Generic.txt", 1)])

	def test_vanilla_ideologies_outside_adapters_and_fixed_grants_are_review_candidates(self):
		self.write("events/x_events.txt", "\n".join([
			"country_event = {",
			"\tid = x.1",
			"\ttrigger = { has_government = fascism }",
			"\toption = {",
			"\t\tadd_manpower = 50000",
			"\t\tadd_manpower = 1000",
			"\t\tadd_equipment_to_stockpile = { type = infantry_equipment amount = var:x_amount }",
			"\t\tadd_equipment_to_stockpile = { type = infantry_equipment amount = 2000 }",
			"\t}",
			"}",
		]) + "\n")
		found = [(item.rule, item.line, item.level) for item in rules.scan(self.root, (), self.game)]
		self.assertEqual(found, [
			("COMPAT-EXTERNAL-IDEOLOGY", 3, "review"),
			("COMPAT-FIXED-GRANT", 5, "review"),
		])

	def test_an_ideology_the_mod_adds_is_its_own(self):
		self.write("common/ideologies/x_ideologies.txt", "ideologies = {\n\tx_technocracy = {\n\t\ttypes = { x_council = {} }\n\t}\n}\n")
		self.write("events/x_events.txt", "country_event = {\n\tid = x.1\n\ttrigger = { has_government = x_technocracy }\n}\n")
		self.assertEqual(self.found(), [])

	def test_own_states_registries_and_country_specific_definitions_stay_quiet(self):
		self.put(self.game, "history/states/64-Berlin.txt", "state = {\n\tid = 64\n}\n")
		self.write("history/states/1088-Atlantis.txt", "state = {\n\tid = 1088\n}\n")
		self.write("common/scripted_triggers/x_state_registry_triggers.txt", "x_in_core_region = {\n\tOR = { state = 64 state = 65 }\n}\n")
		self.write("common/decisions/x_decisions.txt", "\n".join([
			"x_irish_category = {",
			"	allowed = { original_tag = GER }",
			"	x_take_berlin = { complete_effect = { 64 = { add_extra_state_shared_building_slots = 1 } } }",
			"}",
			"x_open_category = {",
			"	x_build = { complete_effect = { 1088 = { add_extra_state_shared_building_slots = 1 } } }",
			"	x_build_berlin = { complete_effect = { if = { limit = { tag = GER } 64 = { add_extra_state_shared_building_slots = 1 } } } }",
			"}",
		]) + "\n")
		self.assertEqual(self.found(), [])

	def test_an_existence_guard_does_not_make_a_definition_country_specific(self):
		# found on Chaos Redux event 048: a country_exists guard silenced 35 hardcoded Balkan states
		self.write("events/x_events.txt", "\n".join([
			"country_event = {",
			"\tid = x.1",
			"\ttrigger = { country_exists = POL }",
			"\toption = { POL = { add_political_power = 1 } every_state = { limit = { state = 64 } add_core_of = POL } }",
			"}",
		]) + "\n")
		self.assertEqual(self.found(), [("COMPAT-HARDCODED-STATE", "events/x_events.txt", 4)])

	def test_files_read_by_name_are_review_candidates(self):
		self.put(self.game, "map/definition.csv", "0;0;0;0;land;false;unknown;0\n")
		self.put(self.game, "history/countries/GER - Germany.txt", "capital = 64\n")
		self.write("map/definition.csv", "0;0;0;0;land;false;unknown;0\n")
		self.write("history/countries/GER - Germany.txt", "capital = 64\n")
		found = [(item.rule, item.path, item.level) for item in rules.scan(self.root, (), self.game)]
		self.assertEqual(found, [
			("COMPAT-NAMED-FILE-OVERRIDE", "history/countries/GER - Germany.txt", "review"),
			("COMPAT-NAMED-FILE-OVERRIDE", "map/definition.csv", "review"),
		])

	def test_paths_limit_the_scan(self):
		self.write("events/a.txt", "country_event = {\n\tid = a.1\n\toption = { GER = { add_political_power = 1 } }\n}\n")
		self.write("events/b.txt", "country_event = {\n\tid = b.1\n\toption = { GER = { add_political_power = 1 } }\n}\n")
		self.assertEqual(self.found("events/b.txt"), [("COMPAT-HARDCODED-TAG", "events/b.txt", 3)])


if __name__ == "__main__":
	unittest.main()
