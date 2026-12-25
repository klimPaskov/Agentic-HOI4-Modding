"""Tests for the rules of a new game's start (audits/start_rules.py)."""

import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TOOLS), str(TOOLS / "audits")]

import start_rules
from lib.report import PathFilter

UNITS = """division_template = {
	name = "Guard"
	regiments = { infantry = { x = 0 y = 0 } infantry = { x = 0 y = 1 } }
	support = { engineer = { x = 0 y = 0 } }
}
units = {
	division = { name = "1" location = 1 division_template = "Guard" }
	division = { name = "2" location = 1 division_template = "Guard" start_manpower_factor = 0.5 }
}
"""


class StartRulesTest(unittest.TestCase):
	def setUp(self) -> None:
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)

	def write(self, name: str, text: str) -> None:
		path = self.root / name
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(text, encoding="utf-8")

	def found(self) -> list:
		return [(item.rule, item.line) for item in start_rules.scan(self.root, None, PathFilter([]))]

	def test_a_startup_block_needs_a_country_around_country_script(self) -> None:
		self.write("common/on_actions/a.txt", "on_actions = {\n\ton_startup = {\n\t\teffect = {\n\t\t\tif = {\n\t\t\t\tlimit = { tag = KSM }\n"
			"\t\t\t\tksm_start = yes\n\t\t\t}\n\t\t}\n\t}\n}\n")
		self.assertEqual(self.found(), [("LOAD-STARTUP-SCOPE", 5)])
		self.write("common/on_actions/a.txt", "on_actions = {\n\ton_startup = { effect = { KSM = { if = { limit = { has_country_flag = a } country_event = ksm.1 } }\n"
			"\t\tevery_country = { limit = { is_ai = yes } add_ideas = b } set_global_flag = c 42 = { set_state_flag = d } } }\n"
			"\ton_monthly_KSM = { effect = { set_country_flag = e } }\n}\n")
		self.assertEqual(self.found(), [])

	def test_the_start_army_leaves_men_for_the_player(self) -> None:
		self.write("common/country_tags/k.txt", 'KSM = "countries/Kessmark.txt"\n')
		self.write("history/states/9-A.txt", "state = {\n\tid = 9\n\tmanpower = 200000\n\thistory = { owner = KSM }\n}\n")
		self.write("history/units/KSM_1936.txt", UNITS)
		self.write("history/countries/KSM - Kessmark.txt", 'capital = 9\noob = "KSM_1936"\n')
		self.assertEqual(self.found(), [("LOAD-START-ARMY-MANPOWER", 1)], "3,450 men of 3,000")
		self.write("history/countries/KSM - Kessmark.txt", 'capital = 9\noob = "KSM_1936"\nadd_ideas = { limited_conscription }\n')
		self.assertEqual(self.found(), [], "3,450 men of 5,000")
		self.write("history/countries/KSM - Kessmark.txt", 'capital = 9\noob = "KSM_1936"\nadd_manpower = 1000\n')
		self.assertEqual(self.found(), [], "1,000 more men")
		self.write("history/countries/KSM - Kessmark.txt", 'capital = 9\noob = "KSM_1936"\nadd_ideas = { KSM_levy }\n')
		self.assertEqual(self.found(), [("LOAD-START-ARMY-MANPOWER", 1)])
		self.write("common/ideas/k.txt", "ideas = {\n\tcountry = {\n\t\tKSM_levy = { modifier = { conscription_factor = 0.5 } }\n\t}\n}\n")
		self.assertEqual(self.found(), [], "a spirit changes the number, so nothing is claimed")

	def test_own_equipment_is_read_after_what_it_builds_on(self) -> None:
		game = tempfile.TemporaryDirectory()
		self.addCleanup(game.cleanup)
		base = Path(game.name) / "common/units/equipment"
		base.mkdir(parents=True)
		(base / "infantry.txt").write_text("equipments = {\n\trifle = { is_archetype = yes }\n\trifle_0 = { archetype = rifle }\n}\n", encoding="utf-8")
		own = "equipments = {\n\tKSM_rifle = {\n\t\tarchetype = rifle\n\t\tparent = rifle_0\n\t}\n}\n"
		rules = lambda: [(item.rule, item.line) for item in start_rules.scan(self.root, Path(game.name), PathFilter([]))]
		self.write("common/units/equipment/KSM_guns.txt", own)
		self.assertEqual(rules(), [("LOAD-EQUIPMENT-ORDER", 2)] * 2, "a capital letter comes before every small one")
		(self.root / "common/units/equipment/KSM_guns.txt").rename(self.root / "common/units/equipment/zz_KSM_guns.txt")
		self.assertEqual(rules(), [])
		self.write("common/units/equipment/KSM_new.txt", "equipments = {\n\tKSM_a = { is_archetype = yes }\n\tKSM_b = { archetype = KSM_a }\n}\n")
		self.assertEqual(rules(), [], "an own archetype in the same file")

	def test_a_constant_cannot_be_the_weight_of_a_row(self) -> None:
		self.write("common/scripted_effects/k.txt", "@A = 3\nksm_roll = {\n\trandom_list = {\n\t\t@A = { set_variable = { x = @A } }\n\t\t2 = { ksm_stop = yes }\n\t}\n}\n")
		self.assertEqual(self.found(), [("LOAD-CONSTANT-KEY", 4)])

	def test_the_army_and_its_names_are_written_as_the_game_reads_them(self) -> None:
		self.write("history/countries/KSM - Kessmark.txt", 'if = {\n\tlimit = { has_dlc = "Man the Guns" }\n\toob = "KSM_1936"\n}\nelse = {\n\tset_oob = "KSM_old"\n}\n'
			'1939.1.1 = {\n\toob = "KSM_1939"\n}\n')
		self.assertEqual(self.found(), [("LOAD-OOB-IN-IF", 3)], "a date block may hold it")
		self.write("history/countries/KSM - Kessmark.txt", 'oob = "KSM_1936"\n')
		self.write("common/units/names_divisions/k.txt", 'KSM_INF = {\n\tname = "Levy"\n\tunordered = { "Bresal\'s Men" }\n\tordered = { 1 = { "%dst Levy" } }\n}\n')
		self.assertEqual(self.found(), [("LOAD-NAME-LIST", 3)])

	def test_a_constant_the_game_reads_as_a_random_number(self) -> None:
		self.write("common/decisions/k.txt", "ksm = {\n\tksm_a = {\n\t\tai_will_do = {\n\t\t\tbase = constant:ksm.never\n\t\t}\n\t}\n}\n")
		self.write("common/mtth/k.txt", "ksm_mtth = {\n\tbase = constant:ksm.days\n}\n")
		self.assertEqual(sorted(self.found()), [("LOAD-CONSTANT-BASE", 2), ("LOAD-CONSTANT-BASE", 4)])
		self.write("common/decisions/k.txt", "@NEVER = 0\nksm = {\n\tksm_a = {\n\t\tai_will_do = {\n\t\t\tbase = @NEVER\n"
			"\t\t\tmodifier = { add = constant:ksm.much factor = constant:ksm.half }\n\t\t}\n\t}\n}\n")
		self.write("common/mtth/k.txt", "ksm_mtth = {\n\tbase = 30\n\tmodifier = { factor = constant:ksm.half }\n}\n")
		self.write("events/k.txt", "country_event = {\n\toption = {\n\t\tai_chance = { base = constant:ksm.much }\n\t}\n}\n")
		self.assertEqual(self.found(), [], "all of these the game reads correctly")

	def test_a_constant_in_a_field_that_takes_numbers_only(self) -> None:
		self.write("common/decisions/a.txt", "a = {\n\tb = {\n\t\ttimeout_effect = { 9 = { damage_building = {\n\t\t\ttype = infrastructure\n"
			"\t\t\tdamage = constant:ksm.harm\n\t\t} } }\n\t\tcomplete_effect = { army_experience = constant:ksm.xp }\n\t}\n}\n")
		self.assertEqual(self.found(), [("LOAD-CONSTANT-FIELD", 5)])


if __name__ == "__main__":
	unittest.main()
