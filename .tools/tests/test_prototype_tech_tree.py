"""Tests of the research tree prototype kind."""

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
import prototype

NAME = "kessmark-research"


def sample() -> dict:
	return json.loads((prototype.SAMPLES / f"{NAME}.json").read_text(encoding="utf-8"))


def tech(design: dict, tid: str) -> dict:
	return next(t for t in design["tech_tree"]["techs"] if t["id"] == tid)


class TechTreeSample(unittest.TestCase):
	def test_the_sample_has_no_fault(self) -> None:
		self.assertEqual(prototype.check(sample()), [])

	def test_the_sample_has_the_designed_features(self) -> None:
		design = sample()
		techs = design["tech_tree"]["techs"]
		self.assertGreaterEqual(len(design["tech_tree"]["folders"]), 2)
		self.assertGreaterEqual(len(techs), 12)
		self.assertTrue(any(t.get("xor") for t in techs))
		self.assertTrue(any(e.get("add_slot") for t in techs for e in t.get("effects", [])))
		by_source = {n["id"]: n["source"] for n in design["numbers"]}
		self.assertEqual(by_source["base_days"], "vanilla")
		self.assertEqual(by_source["ahead_penalty"], "vanilla")

	def test_the_built_page_contains_the_kind(self) -> None:
		with tempfile.TemporaryDirectory() as folder:
			path = prototype.SAMPLES / f"{NAME}.json"
			page = prototype.build(path, Path(folder), sample()).read_text(encoding="utf-8")
		self.assertIn('PROTO.register("tech_tree"', page)
		self.assertIn("tech-window", page)
		self.assertIn("Highland sciences", page)

	@unittest.skipUnless(shutil.which("node"), "node is not installed")
	def test_the_page_script_parses(self) -> None:
		with tempfile.TemporaryDirectory() as folder:
			path = prototype.SAMPLES / f"{NAME}.json"
			page = prototype.build(path, Path(folder), sample()).read_text(encoding="utf-8")
			script = Path(folder) / "page.js"
			script.write_text(re.findall(r"<script>(.*?)</script>", page, re.S)[-1], encoding="utf-8")
			result = subprocess.run(["node", "--check", str(script)], capture_output=True, text=True)
			self.assertEqual(result.returncode, 0, result.stderr)


class TechTreeFaults(unittest.TestCase):
	def setUp(self) -> None:
		self.design = sample()

	def faults(self) -> str:
		return "\n".join(prototype.check(self.design))

	def test_an_unknown_folder(self) -> None:
		tech(self.design, "ridge_signals")["folder"] = "space"
		self.assertIn("folder 'space' is not a folder", self.faults())

	def test_an_unknown_prerequisite(self) -> None:
		tech(self.design, "ridge_signals")["prerequisites"] = ["nowhere"]
		self.assertIn("prerequisite 'nowhere' is not a technology", self.faults())

	def test_a_one_sided_xor(self) -> None:
		tech(self.design, "fortress_doctrine")["xor"] = []
		self.assertIn("'fortress_doctrine' must list 'skirmisher_doctrine' in xor too", self.faults())

	def test_two_techs_on_one_place_in_one_folder(self) -> None:
		a, b = tech(self.design, "ridge_signals"), tech(self.design, "high_altitude_gear")
		b["year"], b["y"] = a["year"], a["y"]
		self.assertIn("sits on the same place as ridge_signals in folder 'alpine'", self.faults())

	def test_the_same_place_in_another_folder_is_fine(self) -> None:
		a, b = tech(self.design, "survey_charts"), tech(self.design, "tunnel_blasting")
		self.assertEqual((a["year"], a["y"]), (b["year"], b["y"]))
		self.assertEqual(self.faults(), "")

	def test_a_prerequisite_in_a_later_year(self) -> None:
		tech(self.design, "frost_tempered_kit")["year"] = 1938
		self.assertIn("is from 1938, later than 1936", self.faults())

	def test_a_loop_of_prerequisites(self) -> None:
		a, b = tech(self.design, "turbine_halls"), tech(self.design, "glacier_concrete")
		a["year"] = b["year"] = 1938
		tech(self.design, "tunnel_blasting")["prerequisites"] = ["glacier_concrete"]
		a["prerequisites"] = ["glacier_concrete"]
		b["prerequisites"] = ["turbine_halls"]
		self.assertIn("prerequisites loop", self.faults())

	def test_a_tech_that_requires_its_xor_partner(self) -> None:
		tech(self.design, "fortress_doctrine")["prerequisites"] = ["ridge_signals", "skirmisher_doctrine"]
		self.assertIn("which excludes it", self.faults())

	def test_a_raw_template_or_id_in_player_text(self) -> None:
		tech(self.design, "ridge_signals")["effects"] = [{"modifier": {"name": "Signals", "text": "Pass Tolls +$cable_tolls a day"}}]
		self.assertIn("raw $, @ or brace", self.faults())
		tech(self.design, "ridge_signals")["effects"] = [{"text": "Gain @pass_tolls now"}]
		self.assertIn("raw $, @ or brace", self.faults())
		tech(self.design, "ridge_signals")["effects"] = [{"text": "Costs cable_tolls each day"}]
		self.assertIn("shows the id 'cable_tolls'", self.faults())
		tech(self.design, "ridge_signals")["description"] = "Needs {$nowhere} a day"
		self.assertIn("{$nowhere} is not a number", self.faults())

	def test_a_live_value_template_is_allowed(self) -> None:
		tech(self.design, "ridge_signals")["effects"] = [{"modifier": {"name": "Signals", "text": "Pass Tolls +{$cable_tolls} a day"}}]
		self.assertEqual(self.faults(), "")

	def test_the_sample_text_shows_no_raw_value(self) -> None:
		from prototype_kinds import tech_tree
		design = sample()
		numbers = {n["id"] for n in design["numbers"]}
		for t in design["tech_tree"]["techs"]:
			for effect in t.get("effects", []):
				text = (effect.get("modifier") or effect).get("text", "")
				self.assertNotRegex(tech_tree.TEMPLATE.sub("", text), r"[$@{}]")
				self.assertTrue(set(tech_tree.TEMPLATE.findall(text)) <= numbers)

	def test_columns_follow_the_year(self) -> None:
		from prototype_kinds import tech_tree
		techs = sample()["tech_tree"]["techs"]
		cols = tech_tree.layout(techs)
		by_id = {t["id"]: t for t in techs}
		for t in techs:
			for pid in t.get("prerequisites", []):
				if by_id[pid]["folder"] == t["folder"]:
					self.assertLess(cols[pid], cols[t["id"]])
		years = sorted({t["year"] for t in techs})
		for a, b in zip(years, years[1:]):
			self.assertLess(max(cols[t["id"]] for t in techs if t["year"] == a), min(cols[t["id"]] for t in techs if t["year"] == b))

	def test_political_power_has_the_game_cap(self) -> None:
		pp = next(r for r in sample()["resources"] if r["id"] == "political_power")
		self.assertEqual(pp["max"], 2000)

	def test_numeric_fields_and_effects(self) -> None:
		self.design["tech_tree"]["slots"] = "two"
		tech(self.design, "ridge_signals")["cost"] = "cheap"
		tech(self.design, "ridge_signals")["effects"] = [{"add_slot": "many"}, {"add": {"gold": 1}}]
		text = self.faults()
		self.assertIn("tech_tree.slots must be numeric", text)
		self.assertIn("cost must be numeric", text)
		self.assertIn("add_slot must be numeric", text)
		self.assertIn("'gold', which is not a resource", text)

	def test_the_tech_condition_names_a_technology(self) -> None:
		tech(self.design, "ridge_signals")["available"] = {"tech": "frost_tempered_kit"}
		self.assertEqual(self.faults(), "")
		tech(self.design, "ridge_signals")["available"] = {"tech": "nowhere"}
		self.assertIn("tech 'nowhere' does not exist", self.faults())

	def test_missing_sections(self) -> None:
		design = copy.deepcopy(self.design)
		design["tech_tree"]["techs"] = []
		self.assertIn("tech_tree.techs must list", "\n".join(prototype.check(design)))
		design = copy.deepcopy(self.design)
		design["tech_tree"]["folders"] = []
		self.assertIn("tech_tree.folders must list", "\n".join(prototype.check(design)))


if __name__ == "__main__":
	unittest.main()
