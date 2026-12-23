"""Tests for the search from what the game starts to every effect, event and flag of a mod (audits/wiring_rules.py)."""

import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TOOLS), str(TOOLS / "audits")]

import mod_plan
import wiring_rules
from lib.report import PathFilter

STARTED = "on_actions = { on_startup = { effect = { KSM = { ksm_start = yes } } } }"
SKIPPED = "on_actions = { on_startup = { effect = { if = { limit = { tag = KSM } ksm_start = yes } } } }"


class WiringRulesTest(unittest.TestCase):
	def setUp(self) -> None:
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		self.write("common/country_tags/k.txt", 'KSM = "countries/Kessmark.txt"')
		self.write("history/countries/KSM - Kessmark.txt", "capital = 1")
		self.write("common/scripted_effects/e.txt", "ksm_start = { ksm_mark = yes country_event = { id = ksm.1 days = 3 } }\nksm_mark = { set_country_flag = KSM_open }")
		self.write("events/e.txt", "add_namespace = ksm\ncountry_event = { id = ksm.1 is_triggered_only = yes option = { name = a } }\n"
			"country_event = { id = ksm.2 trigger = { has_country_flag = KSM_open } option = { name = a } }")

	def write(self, name: str, text: str) -> None:
		path = self.root / name
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(text, encoding="utf-8")

	def found(self) -> list:
		return [(item.rule, item.message.split("`")[1]) for item in wiring_rules.scan(self.root, None, PathFilter([]))]

	def test_a_mechanic_behind_a_skipped_block_is_named_once(self) -> None:
		self.write("common/on_actions/a.txt", STARTED)
		self.assertEqual(self.found(), [])
		self.write("common/on_actions/a.txt", SKIPPED)
		self.assertEqual(self.found(), [("LOAD-NEVER-STARTED", "ksm_start"), ("LOAD-FLAG-NEVER-SET", "KSM_open")])

	def test_effects_that_only_call_each_other_are_not_started(self) -> None:
		self.write("common/on_actions/a.txt", STARTED)
		self.write("common/scripted_effects/f.txt", "ksm_a = { ksm_b = yes }\nksm_b = { ksm_a = yes }")
		self.assertEqual(self.found(), [("LOAD-NEVER-STARTED", "ksm_a")])

	def test_a_name_put_together_in_the_game_counts_as_started(self) -> None:
		self.write("common/on_actions/a.txt", STARTED)
		self.write("common/scripted_effects/f.txt", "ksm_reward_1 = { add_stability = 0.1 }\nksm_other = { add_stability = 0.1 }")
		self.write("common/decisions/d.txt", 'c = { d = { complete_effect = { meta_effect = { text = { ksm_reward_[LEVEL] = yes } LEVEL = "[?KSM.level]" } } } }')
		self.assertEqual(self.found(), [("LOAD-NEVER-STARTED", "ksm_other")])

	def test_names_with_a_built_beginning_and_built_flags(self) -> None:
		self.write("common/on_actions/a.txt", STARTED)
		self.write("common/scripted_effects/f.txt", "KSM_gift = { add_stability = 0.1 }\nKS_4 = { add_stability = 0.1 }\nother = { add_stability = 0.1 }")
		self.write("common/decisions/d.txt", 'c = { d = { visible = { has_country_flag = KSM_stage_2 } available = { has_country_flag = ksm_closed } complete_effect = {'
			' meta_effect = { text = { [WHO]_gift = yes KS_[N] = yes set_country_flag = KSM_stage_[N] } N = "[?n]" WHO = "[ROOT.GetTag]" } } } }')
		self.assertEqual(self.found(), [("LOAD-NEVER-STARTED", "other"), ("LOAD-FLAG-NEVER-SET", "ksm_closed")])

	def test_the_first_version_waits_for_the_start_and_the_release_for_the_flags_too(self) -> None:
		self.write("common/on_actions/a.txt", STARTED)
		self.write("common/decisions/d.txt", "c = { d = { available = { has_country_flag = KSM_later } } }")
		new = {"planning": {"depth": {"choice": "live"}}}
		self.assertEqual(mod_plan.start_problems(self.root, new, "playable"), [])
		self.assertEqual(len(mod_plan.start_problems(self.root, new, "release")), 1)
		self.write("common/on_actions/a.txt", SKIPPED)
		self.assertTrue(any("LOAD-STARTUP-SCOPE" in line for line in mod_plan.start_problems(self.root, new, "playable")))
		self.assertEqual(mod_plan.start_problems(self.root, {}, "playable"), [], "an older mod is not held up by its leftovers")


if __name__ == "__main__":
	unittest.main()
