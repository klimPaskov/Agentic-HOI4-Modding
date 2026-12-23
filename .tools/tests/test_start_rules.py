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


if __name__ == "__main__":
	unittest.main()
