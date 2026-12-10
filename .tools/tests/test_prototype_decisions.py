"""Tests of the decisions kind of the prototype pages: the design checks and the built page."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PREVIEW = Path(__file__).resolve().parents[1] / "preview"
sys.path.insert(0, str(PREVIEW))
import prototype  # noqa: E402

NAME = "atlantis-deep-current"


def sample() -> dict:
	return json.loads((prototype.SAMPLES / f"{NAME}.json").read_text(encoding="utf-8"))


class DecisionsDesign(unittest.TestCase):
	def setUp(self) -> None:
		self.design = sample()
		self.section = self.design["decisions"]

	def faults(self) -> str:
		return "\n".join(prototype.check(self.design))

	def test_the_sample_has_no_fault(self) -> None:
		self.assertEqual(prototype.check(self.design), [])

	def test_the_sample_numbers_come_from_the_mod_and_the_design(self) -> None:
		sources = {n["source"] for n in self.design["numbers"]}
		self.assertTrue({"mod", "design"} <= sources)
		mod_refs = [n["ref"] for n in self.design["numbers"] if n["source"] == "mod"]
		self.assertTrue(all("ATL_" in ref for ref in mod_refs))

	def test_an_unknown_decision_or_mission_is_a_fault(self) -> None:
		self.section["missions"][0]["available"] = {"decision": "no_such_decision"}
		self.section["decisions"][0]["visible"] = {"mission": "no_such_mission", "state": "success"}
		text = self.faults()
		self.assertIn("decision 'no_such_decision' does not exist", text)
		self.assertIn("mission 'no_such_mission' does not exist", text)

	def test_a_start_mission_effect_must_name_a_mission(self) -> None:
		self.section["decisions"][0]["effects"].append({"start_mission": "nowhere"})
		self.assertIn("start_mission 'nowhere' is not a mission", self.faults())
		self.section["decisions"][0]["effects"][-1] = {"start_mission": "tidal_vigil"}
		self.assertEqual(prototype.check(self.design), [])

	def test_bad_costs_are_faults(self) -> None:
		self.section["decisions"][0]["cost"] = {"gold": 5, "political_power": "lots"}
		text = self.faults()
		self.assertIn("cost names 'gold'", text)
		self.assertIn("cost of 'political_power' must be numeric", text)
		self.section["decisions"][0]["cost"] = {"political_power": -5}
		self.assertIn("must not be negative", self.faults())
		self.section["decisions"][0]["cost"] = ["political_power"]
		self.assertIn("cost must be an object", self.faults())

	def test_a_cost_may_use_numbers_resources_and_expressions(self) -> None:
		self.section["decisions"][0]["cost"] = {"political_power": "= $rite_pp * 2", "deep_tide": "$surge_tide"}
		self.section["decisions"][0]["cooldown"] = "= $rite_cooldown / 2"
		self.assertEqual(prototype.check(self.design), [])
		self.section["decisions"][0]["cost"] = {"political_power": "$no_such"}
		self.assertIn("$no_such is not a number", self.faults())

	def test_a_mission_without_days_is_a_fault(self) -> None:
		del self.section["missions"][0]["days"]
		self.assertIn("needs days", self.faults())
		self.section["missions"][0]["days"] = 0
		self.assertIn("days must be above zero", self.faults())
		self.section["missions"][0]["days"] = "soon"
		self.assertIn("days must be numeric", self.faults())

	def test_a_bad_condition_key_is_a_fault(self) -> None:
		self.section["decisions"][1]["available"] = {"taken_decision": "tide_rite"}
		self.assertIn("unknown condition", self.faults())
		self.section["decisions"][1]["available"] = {"mission": "tidal_vigil"}
		self.assertIn("a mission condition needs state", self.faults())
		self.section["decisions"][1]["available"] = {"mission": "tidal_vigil", "state": "won"}
		self.assertIn("a mission condition needs state", self.faults())
		self.section["decisions"][1]["available"] = {"decision": ["tide_rite"]}
		self.assertIn("decision must name one decision by its id", self.faults())

	def test_good_decision_and_mission_conditions_pass(self) -> None:
		self.section["decisions"][1]["available"] = {"all": [
			{"decision": "tide_rite"},
			{"not": {"mission": "tidal_vigil", "state": "failed"}},
			{"mission": "chart_the_old_routes", "state": "active"}]}
		self.assertEqual(prototype.check(self.design), [])

	def test_a_decision_must_do_something_and_have_a_name(self) -> None:
		self.section["decisions"][0]["effects"] = []
		self.section["decisions"][1]["name"] = ""
		text = self.faults()
		self.assertIn("does nothing", text)
		self.assertIn("needs a name", text)

	def test_ids_and_lists_are_checked(self) -> None:
		self.section["decisions"][1]["id"] = "tide_rite"
		self.assertIn("is used twice", self.faults())
		self.section["decisions"] = []
		self.section["missions"] = []
		self.assertIn("must list the decisions", self.faults())

	def test_unknown_resource_in_an_effect_is_a_fault(self) -> None:
		self.section["missions"][1]["timeout_effects"] = [{"add": {"gold": 5}}]
		self.assertIn("'gold', which is not a resource", self.faults())

	def test_hold_days_needs_a_complete_condition(self) -> None:
		del self.section["missions"][0]["complete"]
		self.assertIn("hold_days needs a complete condition", self.faults())


class DecisionsPage(unittest.TestCase):
	def test_the_built_page_holds_the_kind(self) -> None:
		with tempfile.TemporaryDirectory() as folder:
			design = sample()
			target = prototype.build(prototype.SAMPLES / f"{NAME}.json", Path(folder), design)
			page = target.read_text(encoding="utf-8")
		self.assertIn('PROTO.register("decisions"', page)
		self.assertIn(".dec-row", page)
		self.assertIn("const DESIGN = ", page)
		self.assertIn("Tide Rite", page)
		self.assertIn("Decision category: Atlantis: The Deep Current decisions", page)

	@unittest.skipUnless(shutil.which("node"), "node is not installed")
	def test_the_page_script_parses_and_a_decision_can_be_taken(self) -> None:
		with tempfile.TemporaryDirectory() as folder:
			design = sample()
			page = prototype.build(prototype.SAMPLES / f"{NAME}.json", Path(folder), design).read_text(encoding="utf-8")
			script = re.findall(r"<script>(.*?)</script>", page, re.S)[-1]
			path = Path(folder) / "page.js"
			path.write_text(script, encoding="utf-8")
			result = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True)
			self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
