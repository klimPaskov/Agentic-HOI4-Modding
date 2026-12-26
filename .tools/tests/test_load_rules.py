"""Fixture tests for `.tools/audits/audit_load_rules.py`.

Run from the mod root: `python -B .tools/tests/test_load_rules.py`.
"""

import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS / "audits"))
sys.path.insert(0, str(TOOLS))

import audit_load_rules as rules

BOM = b"\xef\xbb\xbf"


class LoadRulesTest(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory()
		self.root = Path(self.folder.name)

	def tearDown(self):
		self.folder.cleanup()

	def write(self, relative, text, bom=False):
		path = self.root / relative
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_bytes((BOM if bom else b"") + text.encode("utf-8"))

	def found(self, *paths):
		# The examples here are single files that nothing starts. test_wiring_rules.py has the tests for that.
		return [(item.rule, item.path, item.line) for item in rules.scan(self.root, paths) if item.rule not in rules.wiring_rules.LEVELS]

	def test_a_clean_mod_has_no_findings(self):
		self.write("common/scripted_effects/a.txt", "# Adds $AMOUNT$ in prose only.\nok_effect = {\n\tset_variable = { a = 1 }\n}\n")
		self.write("common/decisions/d.txt", "x = {\n\tcomplete_effect = {\n\t\tok_effect = yes\n\t}\n}\n")
		self.write("localisation/english/a_l_english.yml", "l_english:\n a: \"b\"\n", bom=True)
		self.assertEqual(self.found(), [])

	def test_a_small_ship_as_pride_and_a_wing_without_an_air_base_are_errors(self):
		self.write("history/units/A_1936_naval.txt", "units = {\n\tship = { pride_of_the_fleet = yes definition = destroyer }\n"
			"\tship = {\n\t\tpride_of_the_fleet = yes\n\t\tdefinition = heavy_cruiser\n\t}\n\tship = { definition = submarine }\n}\n")
		self.write("history/units/A_1936_air.txt", "air_wings = {\n\t1001 = {\n\t\tx = { amount = 8 }\n\t}\n\t1002 = {\n\t}\n\t9 = {\n\t}\n}\n")
		self.write("history/states/1001-North.txt", "state = {\n\tbuildings = {\n\t\t# air_base = 1\n\t}\n}\n")
		self.write("history/states/1002-South.txt", "state = {\n\tbuildings = { air_base = 2 }\n}\n")
		self.assertEqual(self.found(), [("LOAD-AIR-BASE", "history/units/A_1936_air.txt", 2), ("LOAD-FLEET-PRIDE", "history/units/A_1936_naval.txt", 2)])

	def test_an_id_line_is_an_error_in_a_commander_role_but_not_in_a_country_leader(self):
		self.write("common/characters/c.txt", "\n".join([
			"characters = {",
			"\tA_x = {",
			"\t\tcountry_leader = {",
			"\t\t\tideology = x",
			"\t\t\tid = -1",
			"\t\t}",
			"\t\tnavy_leader = {",
			"\t\t\tskill = 3",
			"\t\t\tid = -1",
			"\t\t}",
			"\t}",
			"\tA_y = {",
			"\t\tfield_marshal = {",
			"\t\t\tskill = 2",
			"\t\t\ttraits = { id_like = yes }",
			"\t\t}",
			"\t}",
			"}",
			""]))
		self.assertEqual(self.found(), [("LOAD-LEADER-ID", "common/characters/c.txt", 9)])

	def test_a_byte_order_mark_is_an_error_only_where_the_base_game_has_none(self):
		self.write("common/country_tags/t.txt", 'OTT = "countries/ott.txt"\n', bom=True)
		self.write("common/scripted_triggers/t.txt", "kb_t = { has_war = yes }\n", bom=True)
		self.write("interface/w.gui", "guiTypes = {}\n", bom=True)
		self.write("interface/notes.txt", "x\n", bom=True)
		# the base game's own files start with a mark in these places, so they are fine
		self.write("events/e.txt", "add_namespace = x\n", bom=True)
		self.write("history/countries/GER - Germany.txt", "capital = 64\n", bom=True)
		self.write("common/national_focus/f.txt", "focus_tree = {}\n", bom=True)
		self.write("common/units/u.txt", "sub_units = {}\n", bom=True)
		self.write("interface/i.gfx", "spriteTypes = {}\n", bom=True)
		self.write("localisation/english/a_l_english.yml", "l_english:\n a: \"b\"\n", bom=True)
		self.assertEqual(self.found(), [
			("LOAD-SCRIPT-BOM", "common/country_tags/t.txt", 1),
			("LOAD-SCRIPT-BOM", "common/scripted_triggers/t.txt", 1),
			("LOAD-SCRIPT-BOM", "interface/i.gfx", 1),
			("LOAD-SCRIPT-BOM", "interface/w.gui", 1),
		])

	def test_an_argument_placeholder_and_a_call_with_a_block_are_errors(self):
		self.write("common/scripted_effects/a.txt", "kb_add = {\n\tadd_to_variable = { kb_var = $AMOUNT$ } # $X$ in a comment\n}\nok_effect = {\n\tset_variable = { a = 1 }\n}\n")
		self.write("common/decisions/d.txt", "x = {\n\tcomplete_effect = {\n\t\tkb_add = { AMOUNT = 12 }\n\t\tok_effect = yes\n\t}\n}\n")
		self.write("events/e.txt", "country_event = { id = a.1 }\nxkb_add = { A = 1 }\n")
		self.assertEqual(self.found(), [
			("LOAD-SCRIPT-ARGUMENTS", "common/decisions/d.txt", 3),
			("LOAD-SCRIPT-ARGUMENTS", "common/scripted_effects/a.txt", 2),
		])
		message = [item.message for item in rules.scan(self.root) if item.path == "common/decisions/d.txt"][0]
		self.assertIn("kb_add = yes", message)

	def test_a_call_inside_another_scripted_effect_and_a_trigger_call_are_errors(self):
		self.write("common/scripted_triggers/t.txt", "kb_trigger = {\n\thas_war = yes\n}\n")
		self.write("common/scripted_effects/a.txt", "kb_outer = {\n\tif = {\n\t\tlimit = { kb_trigger = { PP = 1 } }\n\t}\n}\n")
		self.assertEqual(self.found(), [("LOAD-SCRIPT-ARGUMENTS", "common/scripted_effects/a.txt", 3)])

	def test_setup_component_files_are_skipped(self):
		self.write("common/scripted_effects/hoi4ms_super_events.txt", "x_show = {\n\tset_global_flag = { flag = f value = $SUPER_EVENT_ID$ }\n}\nx_example = {\n\tx_show = { SUPER_EVENT_ID = 1 }\n}\n")
		self.write("events/e.txt", "country_event = { id = a.1 }\n")
		self.assertEqual(self.found(), [])

	def test_paths_limit_the_files_reported_but_not_the_definitions_read(self):
		self.write("common/scripted_effects/a.txt", "kb_add = {\n\tadd_to_variable = { kb_var = 1 }\n}\n")
		self.write("common/decisions/d.txt", "x = {\n\tcomplete_effect = { kb_add = { AMOUNT = 1 } }\n}\n")
		self.write("common/decisions/e.txt", "y = {\n\tcomplete_effect = { kb_add = { AMOUNT = 1 } }\n}\n")
		self.assertEqual(self.found("common/decisions/d.txt"), [("LOAD-SCRIPT-ARGUMENTS", "common/decisions/d.txt", 2)])

	def test_a_timed_flag_needs_a_value(self):
		text = ("a = { # set_country_flag = { flag = x days = 1 }\n"
			"\tset_country_flag = { flag = a days = 30 }\n"
			"\tset_state_flag = {\n\t\tflag = b_@PREV\n\t\tdays = @WAIT # a } here\n\t}\n"
			"\tset_global_flag = { flag = c days = 30 value = 1 }\n"
			"\tset_country_flag = { flag = d value = 2 }\n\tset_country_flag = e\n}\n")
		self.write("events/x.txt", text)
		self.assertEqual(self.found("events/x.txt"), [("LOAD-TIMED-FLAG-VALUE", "events/x.txt", 2), ("LOAD-TIMED-FLAG-VALUE", "events/x.txt", 3)])
		rules.fix_timed_flags(self.root)
		fixed = (self.root / "events/x.txt").read_text(encoding="utf-8")
		self.assertIn("{ flag = a days = 30 value = 1 }", fixed)
		self.assertIn("days = @WAIT value = 1 # a } here", fixed)
		self.assertEqual(self.found("events/x.txt"), [])

	def test_a_timed_spirit_takes_no_value(self):
		self.write("events/x.txt", "a = {\n\tadd_timed_idea = { idea = wax value = 1 days = var:wax_days }\n\tadd_timed_idea = { idea = wax days = 30 }\n}\n")
		self.assertEqual(self.found("events/x.txt"), [("LOAD-TIMED-IDEA-VALUE", "events/x.txt", 2)])
		rules.fix_timed_flags(self.root)
		self.assertIn("{ idea = wax days = var:wax_days }", (self.root / "events/x.txt").read_text(encoding="utf-8"))

	def test_the_super_event_component_loads_as_installed(self):
		# the audit skips `hoi4ms_` names, so the component is checked the way an install leaves it: under the mod's prefix
		kit = TOOLS.parent
		sources = [path for folder in ("common", "events") for path in (kit / folder).rglob("hoi4ms_*.txt")]
		if not sources:
			self.skipTest("the super-event component is not under its kit names here (an installed mod)")
		for source in sources:
			text = source.read_text(encoding="utf-8-sig").replace("[MOD_PREFIX]", "demo")
			self.write(source.relative_to(kit).as_posix().replace("hoi4ms_", "demo_"), text)
		self.assertEqual(self.found(), [])


if __name__ == "__main__":
	unittest.main()
