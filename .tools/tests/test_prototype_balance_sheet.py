"""Tests of the balance sheet prototype kind: its sample, its faults and the built page."""

from __future__ import annotations

import copy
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

NAME = "atlantis-tide-budget"


def sample() -> dict:
	return json.loads((prototype.SAMPLES / f"{NAME}.json").read_text(encoding="utf-8"))


class BalanceSheetChecks(unittest.TestCase):
	def setUp(self) -> None:
		self.design = sample()
		self.sheet = self.design["balance_sheet"]

	def faults(self) -> str:
		return "\n".join(prototype.check(self.design))

	def row(self, row_id: str) -> dict:
		return next(r for s in self.sheet["sections"] for r in s["rows"] if r["id"] == row_id)

	def test_the_sample_is_valid(self) -> None:
		self.assertEqual(prototype.check(self.design), [])

	def test_the_sample_numbers_name_their_files(self) -> None:
		mod = [n for n in self.design["numbers"] if n["source"] == "mod"]
		self.assertGreaterEqual(len(mod), 12)
		for number in mod:
			self.assertRegex(number["ref"], r"\.txt")

	def test_an_unknown_row_in_a_formula_is_a_fault(self) -> None:
		self.sheet["totals"][2]["value"] = "#tide_in - #no_such_row"
		self.assertIn("#no_such_row is not a row or a total", self.faults())

	def test_a_formula_with_an_unknown_number_or_resource_is_a_fault(self) -> None:
		self.row("tide_rite")["value"] = "$no_number * #period"
		self.row("tide_surge")["value"] = "@no_resource * 2"
		text = self.faults()
		self.assertIn("$no_number is not a number", text)
		self.assertIn("@no_resource is not a resource", text)

	def test_a_bad_formula_is_a_fault(self) -> None:
		self.row("tide_rite")["value"] = "($rite_gain * 2"
		self.row("tide_surge")["value"] = "$surge_tide ^ 2"
		text = self.faults()
		self.assertIn("unbalanced brackets", text)
		self.assertIn("unknown part", text)

	def test_a_row_cycle_is_a_fault(self) -> None:
		self.row("tide_rite")["value"] = "#tide_fog + 1"
		self.row("tide_fog")["value"] = "#tide_rite + 1"
		text = self.faults()
		self.assertIn("rows form a cycle", text)
		self.assertIn("tide_fog -> tide_rite -> tide_fog", text)

	def test_a_row_that_names_itself_is_a_cycle(self) -> None:
		self.sheet["totals"][0]["value"] = "#tide_in + 1"
		self.assertIn("rows form a cycle (tide_in -> tide_in)", self.faults())

	def test_a_total_that_depends_on_a_total_is_fine(self) -> None:
		self.assertEqual(prototype.check(self.design), [])
		self.assertIn("#tide_in", self.sheet["totals"][2]["value"])

	def test_an_unknown_projection_resource_is_a_fault(self) -> None:
		self.sheet["projection"]["resource"] = "gold"
		self.assertIn("resource 'gold' is not a resource", self.faults())

	def test_a_bad_projection_length_is_a_fault(self) -> None:
		self.sheet["projection"]["weeks"] = 0
		self.assertIn("weeks must be a whole number", self.faults())

	def test_a_row_resource_must_be_a_resource_and_a_stat_feeds_none(self) -> None:
		self.row("tide_rite")["resource"] = "gold"
		self.row("tide_store")["resource"] = "deep_tide"
		text = self.faults()
		self.assertIn("resource 'gold' is not a resource of the design", text)
		self.assertIn("a stat row does not feed a resource", text)

	def test_bad_warning_conditions_are_faults(self) -> None:
		self.sheet["warnings"] = [
			{"when": {"row": "no_such_row", "op": ">", "value": 1}, "text": "x"},
			{"when": {"total": "tide_net", "op": "~", "value": 1}, "text": "x"},
			{"when": {"row": "tide_rite", "op": ">", "value": "high"}, "text": "x"},
			{"when": {"bogus": 1}, "text": "x"},
			{"when": {"all": [{"total": "pp_net", "value": "oops"}]}, "text": "x", "level": "loud"},
			{"text": "no condition"},
		]
		text = self.faults()
		self.assertIn("row 'no_such_row' does not exist in the design", text)
		self.assertIn("op must be one of", text)
		self.assertIn("needs a numeric value", text)
		self.assertIn("unknown condition", text)
		self.assertIn("level must be one of", text)
		self.assertIn("needs a when condition", text)

	def test_structure_faults(self) -> None:
		self.sheet["period"] = "year"
		self.sheet["sections"][0]["rows"][0]["kind"] = "gift"
		self.sheet["sections"][0]["rows"][1]["id"] = self.sheet["sections"][0]["rows"][0]["id"]
		self.sheet["sections"][1]["rows"][0]["label"] = ""
		del self.sheet["totals"][0]["label"]
		text = self.faults()
		self.assertIn("period must be one of", text)
		self.assertIn("kind must be one of income, expense, stat", text)
		self.assertIn("is used twice", text)
		self.assertIn("needs a label", text)

	def test_period_is_reserved_as_an_id(self) -> None:
		self.sheet["totals"][0]["id"] = "period"
		self.assertIn("'period' is reserved", self.faults())

	def test_the_sample_follows_the_shared_atlantis_rules(self) -> None:
		d = self.design
		numbers = {n["id"]: n for n in d["numbers"]}
		power = next(r for r in d["resources"] if r["id"] == "political_power")
		self.assertEqual(power["max"], 2000)
		self.assertEqual((numbers["archives_tide"]["value"], numbers["archives_pp"]["value"], numbers["archives_cooldown"]["value"]), (30, 30, 120))
		self.assertEqual(numbers["rite_cooldown"]["value"], 60)
		self.assertEqual(numbers["rite_pp"]["value"], 25)
		self.assertTrue(numbers["temple_taken"].get("toggle"))
		self.assertIn("use_archives", numbers)
		decision = {x["id"]: x for x in self.sheet["decisions"]}
		self.assertIn("archives", decision)
		self.assertEqual(decision["rite"]["while"]["value"], "$rite_max_tide")

	def test_a_decision_needs_known_resources_and_rows_name_real_decisions(self) -> None:
		self.sheet["decisions"][0]["pays"] = {"gold": 5}
		self.sheet["decisions"][1]["cooldown"] = "$no_number"
		self.row("tide_surge")["decision"] = "no_such_decision"
		text = self.faults()
		self.assertIn("resource 'gold' is not a resource", text)
		self.assertIn("$no_number is not a number", text)
		self.assertIn("decision 'no_such_decision' is not a decision", text)

	def test_a_decision_row_matches_its_decision(self) -> None:
		for row_id, decision in (("tide_archives", "archives"), ("pp_archives", "archives"), ("tide_rite", "rite")):
			self.assertEqual(self.row(row_id)["decision"], decision)

	def test_the_sheet_needs_sections(self) -> None:
		self.sheet["sections"] = []
		self.assertIn("sections must list", self.faults())


class BalanceSheetPage(unittest.TestCase):
	def build(self, folder: str) -> str:
		path = prototype.SAMPLES / f"{NAME}.json"
		design = json.loads(path.read_text(encoding="utf-8"))
		return prototype.build(path, Path(folder), design).read_text(encoding="utf-8")

	def test_the_built_page_holds_the_kind(self) -> None:
		with tempfile.TemporaryDirectory() as folder:
			page = self.build(folder)
		self.assertIn('PROTO.register("balance_sheet"', page)
		self.assertIn('"kind": "balance_sheet"', page)
		self.assertIn(".sheet-chart svg", page)
		self.assertIn("tide_net", page)
		self.assertNotIn("</script><", re.findall(r"<script>(.*?)</script>", page, re.S)[-1] + "<")

	@unittest.skipUnless(shutil.which("node"), "node is not installed")
	def test_the_page_script_parses(self) -> None:
		with tempfile.TemporaryDirectory() as folder:
			page = self.build(folder)
			script = Path(folder) / "page.js"
			script.write_text(re.findall(r"<script>(.*?)</script>", page, re.S)[-1], encoding="utf-8")
			result = subprocess.run(["node", "--check", str(script)], capture_output=True, text=True)
			self.assertEqual(result.returncode, 0, result.stderr)

	def test_build_refuses_a_cycle(self) -> None:
		with tempfile.TemporaryDirectory() as folder:
			design = sample()
			design["balance_sheet"]["sections"][0]["rows"][1]["value"] = "#tide_rite"
			path = Path(folder) / "d.json"
			path.write_text(json.dumps(design), encoding="utf-8")
			self.assertEqual(prototype.main(["--root", folder, "build", str(path)]), 1)
			self.assertFalse((Path(folder) / prototype.STORE / "prototypes").exists())

	def test_the_sample_numbers_do_not_run_the_tide_dry_by_accident(self) -> None:
		# A hand check of the sample's arithmetic: on cooldown the tide earns less than it spends, as the sheet's warning says.
		d = {n["id"]: n["value"] for n in sample()["numbers"]}
		earned = d["tide_daily"] + d["rite_gain"] / d["rite_cooldown"] + d["temple_tide"] / d["temple_spread"]
		spent = d["surge_tide"] / d["surge_cooldown"] + d["fog_tide"] / d["fog_cooldown"] + d["dock_tide"] / d["dock_cooldown"]
		self.assertLess(earned, spent)
		self.assertGreater(25 / (spent - earned), 7)


if __name__ == "__main__":
	unittest.main()
