"""Tests of the prototype pages: design checks, the built page and the kit samples."""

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


def sample(name: str) -> dict:
	return json.loads((prototype.SAMPLES / f"{name}.json").read_text(encoding="utf-8"))


def page_script(page: str) -> str:
	return re.findall(r"<script>(.*?)</script>", page, re.S)[-1]


class SamplesBuild(unittest.TestCase):
	def test_every_sample_has_no_fault_and_builds(self) -> None:
		names = sorted(p.stem for p in prototype.SAMPLES.glob("*.json"))
		self.assertIn("kessmark-focus-tree", names)
		with tempfile.TemporaryDirectory() as folder:
			root = Path(folder)
			for name in names:
				design = sample(name)
				self.assertEqual(prototype.check(design), [], name)
				target = prototype.build(prototype.SAMPLES / f"{name}.json", root, design)
				page = target.read_text(encoding="utf-8")
				self.assertIn("const DESIGN = ", page)
				self.assertIn(f"PROTO.register(\"{design['kind']}\"", page)
				self.assertNotIn("</script><", page_script(page) + "<")
			index = (root / prototype.STORE / "prototypes.html").read_text(encoding="utf-8")
			for name in names:
				self.assertIn(f"prototypes/{sample(name)['slug']}.html", index)

	@unittest.skipUnless(shutil.which("node"), "node is not installed")
	def test_every_sample_page_script_parses(self) -> None:
		with tempfile.TemporaryDirectory() as folder:
			root = Path(folder)
			for path in sorted(prototype.SAMPLES.glob("*.json")):
				design = json.loads(path.read_text(encoding="utf-8"))
				page = prototype.build(path, root, design).read_text(encoding="utf-8")
				script = root / f"{design['slug']}.js"
				script.write_text(page_script(page), encoding="utf-8")
				result = subprocess.run(["node", "--check", str(script)], capture_output=True, text=True)
				self.assertEqual(result.returncode, 0, f"{path.name}: {result.stderr}")


class DesignChecks(unittest.TestCase):
	def setUp(self) -> None:
		self.design = sample("kessmark-focus-tree")

	def faults(self) -> str:
		return "\n".join(prototype.check(self.design))

	def test_a_number_without_its_source_is_a_fault(self) -> None:
		del self.design["numbers"][0]["source"]
		self.assertIn("source must be one of", self.faults())
		self.design = sample("kessmark-focus-tree")
		self.design["numbers"][0]["ref"] = ""
		self.assertIn("ref must say where the number comes from", self.faults())

	def test_a_value_outside_its_slider_is_a_fault(self) -> None:
		self.design["numbers"][0]["value"] = 99
		self.assertIn("outside", self.faults())

	def test_an_unknown_number_or_resource_is_a_fault(self) -> None:
		self.design["focus_tree"]["focuses"][0]["days"] = "= $no_such * 7"
		self.design["focus_tree"]["focuses"][1]["effects"] = [{"add": {"gold": 5}}]
		text = self.faults()
		self.assertIn("$no_such is not a number", text)
		self.assertIn("'gold', which is not a resource", text)

	def test_a_bad_expression_is_a_fault(self) -> None:
		self.design["focus_tree"]["focuses"][0]["days"] = "= ($focus_weeks * 7"
		self.assertIn("unbalanced brackets", self.faults())
		self.design["focus_tree"]["focuses"][0]["days"] = "= $focus_weeks ^ 2"
		self.assertIn("unknown part", self.faults())

	def test_the_loop_must_be_one_real_paragraph(self) -> None:
		self.design["loop"] = "Short."
		self.assertIn("core loop", self.faults())
		self.design["loop"] = "x" * 50 + "\n\n" + "y" * 50
		self.assertIn("one paragraph", self.faults())

	def test_focus_tree_structure_faults(self) -> None:
		focuses = self.design["focus_tree"]["focuses"]
		focuses[2]["prerequisites"] = [["nowhere"]]
		nodes = {n["id"]: n for n in self.design["focus_tree"]["agent_tools"]["layout"]["nodes"]}
		nodes[focuses[3]["id"]].update(x=nodes[focuses[4]["id"]]["x"], y=nodes[focuses[4]["id"]]["y"])
		focuses[15]["mutually_exclusive"] = ["trade_with_the_lowlands"]
		focuses[1]["prerequisites"] = [["fortified_passes"]]
		text = self.faults()
		self.assertIn("prerequisite 'nowhere' is not a focus", text)
		self.assertIn("on the same place as", text)
		self.assertIn("must list 'open_the_passes' as mutually exclusive too", text)
		self.assertIn("must sit above it", text)
		self.assertIn("prerequisites differ from the Agent Tools plan", text)

	def test_places_come_only_from_agent_tools(self) -> None:
		focuses = self.design["focus_tree"]["focuses"]
		focuses[0]["x"] = 3
		self.assertIn("Positions come only from focus_tree.agent_tools.layout", self.faults())
		del focuses[0]["x"]
		self.design["focus_tree"]["agent_tools"]["layout"]["nodes"].pop()
		self.assertIn("is not in focus_tree.agent_tools.layout", self.faults())
		del self.design["focus_tree"]["agent_tools"]
		self.assertIn("focus_tree.agent_tools is missing: lay the draft out with HOI4 Agent Tools", self.faults())

	def test_the_plan_agrees_with_the_design_on_cost_icon_and_continuous_focuses(self) -> None:
		plan = self.design["focus_tree"]["agent_tools"]["plan"]
		self.assertEqual(self.faults(), "")
		self.assertEqual(plan["continuousFocusIds"], [])
		final = next(f for f in plan["focuses"] if f["id"] == "the_league_complete")
		self.assertEqual(final["cost"], 14)  # $final_focus_weeks, 98 days
		plan["focuses"][0]["cost"] = 10
		self.assertIn("focus 'the_gathering': the Agent Tools plan has cost 10, the design takes 49 days, so its cost is 7", self.faults())
		plan["focuses"][0]["cost"] = 7
		plan["focuses"][1]["icons"][0]["sprite"] = "GFX_goal_generic_political_pressure"
		self.assertIn("focus 'the_alpine_corps': the Agent Tools plan has icon", self.faults())
		plan["focuses"][1]["icons"][0]["sprite"] = self.design["focus_tree"]["focuses"][1]["icon"]
		plan["continuousFocusIds"] = ["DEN_undermine_overlord_continuous_focus"]
		self.assertIn("continuousFocusIds lists 1 continuous focuses", self.faults())

	def test_the_export_hands_the_plan_over_as_it_is(self) -> None:
		script = (PREVIEW / "prototype_assets" / "focus_tree.js").read_text(encoding="utf-8")
		self.assertIn("JSON.parse(JSON.stringify(tools.plan))", script)
		self.assertNotIn("cost =", script.split("applyLayout")[1].split("exportNote")[0])

	def test_unknown_kind_and_schema(self) -> None:
		bad = copy.deepcopy(self.design)
		bad["schema"] = "x"
		bad["kind"] = "map"
		text = "\n".join(prototype.check(bad))
		self.assertIn("schema must be", text)
		self.assertIn("kind must be one of", text)


class FocusTreeLayout(unittest.TestCase):
	def setUp(self) -> None:
		self.design = sample("kessmark-focus-tree")
		self.focuses = {f["id"]: f for f in self.design["focus_tree"]["focuses"]}
		self.places = {n["id"]: n for n in self.design["focus_tree"]["agent_tools"]["layout"]["nodes"]}

	def test_exclusive_pairs_sit_side_by_side(self) -> None:
		for focus in self.focuses.values():
			for other in focus.get("mutually_exclusive", []):
				mine, theirs = self.places[focus["id"]], self.places[other]
				self.assertEqual(mine["y"], theirs["y"])
				self.assertEqual(abs(mine["x"] - theirs["x"]), 2, "no focus may sit between an exclusive pair")

	def test_political_power_is_capped_at_the_game_limit(self) -> None:
		resource = next(r for r in self.design["resources"] if r["id"] == "political_power")
		self.assertEqual(resource.get("max"), 2000)

	def test_the_sample_was_laid_out_by_agent_tools(self) -> None:
		tools = self.design["focus_tree"]["agent_tools"]
		self.assertIn("hoi4.focus_rewrite", tools["tool"])
		self.assertEqual(set(self.places), set(self.focuses))
		self.assertEqual({f["id"] for f in tools["plan"]["focuses"]}, set(self.focuses))
		self.assertTrue(all("x" not in f and "y" not in f for f in self.focuses.values()))

	def test_the_page_pans_by_dragging_and_a_drag_never_starts_a_focus(self) -> None:
		script = (PREVIEW / "prototype_assets" / "focus_tree.js").read_text(encoding="utf-8")
		self.assertIn("R.treeView(", script)
		self.assertIn('nodeSelector: ".focus"', script)  # a drag on a focus moves it, elsewhere it pans
		view = (PREVIEW / "prototype_assets" / "treeview.js").read_text(encoding="utf-8")
		self.assertIn("stopPropagation", view)  # the click that ends a drag is swallowed
		self.assertIn("closest(opts.nodeSelector)", view)
		css = (PREVIEW / "prototype_assets" / "focus_tree.css").read_text(encoding="utf-8")
		self.assertIn("::-webkit-scrollbar-thumb", css)

	def test_a_refused_click_answers_with_its_reason(self) -> None:
		script = (PREVIEW / "prototype_assets" / "focus_tree.js").read_text(encoding="utf-8")
		self.assertIn("R.refuse(", script)


class ReviewFixes(unittest.TestCase):
	def test_political_power_comes_first_in_the_top_bar_of_every_sample(self) -> None:
		for path in sorted(prototype.SAMPLES.glob("*.json")):
			ids = [r["id"] for r in json.loads(path.read_text(encoding="utf-8")).get("resources") or []]
			if "political_power" in ids:
				self.assertEqual(ids[0], "political_power", path.stem)

	def test_no_page_writes_a_count_of_days_without_the_plural_helper(self) -> None:
		for path in sorted((PREVIEW / "prototype_assets").glob("*.js")):
			if path.name == "selftest.js":
				continue
			self.assertNotRegex(path.read_text(encoding="utf-8"), r"\$\{[^}]*\} days", path.name)

	def test_the_gallery_says_the_render_of_the_real_files_is_the_check_that_counts(self) -> None:
		with tempfile.TemporaryDirectory() as folder:
			self.assertEqual(prototype.main(["--root", folder, "build", "--sample", "kessmark-focus-tree"]), 0)
			index = (Path(folder) / prototype.STORE / "prototypes.html").read_text(encoding="utf-8")
			self.assertIn("Each is a draft, never the game.", index)
			self.assertIn("The render of the real files with HOI4 Agent Tools is the check that counts", index)

	def test_space_belongs_to_the_clock_and_enter_starts_things(self) -> None:
		for name in ("focus_tree", "tech_tree", "decisions"):
			script = (PREVIEW / "prototype_assets" / f"{name}.js").read_text(encoding="utf-8")
			self.assertNotIn('ev.key === " "', script, name)
		runtime = (PREVIEW / "prototype_assets" / "runtime.js").read_text(encoding="utf-8")
		self.assertIn('"keyup"', runtime)  # the release is swallowed too, so a focused button is not clicked

	def test_a_reset_puts_the_speed_back(self) -> None:
		runtime = (PREVIEW / "prototype_assets" / "runtime.js").read_text(encoding="utf-8")
		self.assertRegex(runtime, r"lastSpeed = 3;\s*S = fresh\(\);")


class Command(unittest.TestCase):
	def test_build_refuses_a_design_with_faults(self) -> None:
		with tempfile.TemporaryDirectory() as folder:
			design = sample("kessmark-focus-tree")
			design["numbers"][0]["source"] = "guess"
			path = Path(folder) / "d.json"
			path.write_text(json.dumps(design), encoding="utf-8")
			self.assertEqual(prototype.main(["--root", folder, "build", str(path)]), 1)
			self.assertFalse((Path(folder) / prototype.STORE / "prototypes").exists())

	def test_build_adds_the_prototypes_tab_to_the_gallery_frame(self) -> None:
		with tempfile.TemporaryDirectory() as folder:
			self.assertEqual(prototype.main(["--root", folder, "build", "--sample", "kessmark-focus-tree"]), 0)
			store = Path(folder) / prototype.STORE
			(store / "index.html").write_text("x", encoding="utf-8")
			prototype.main(["--root", folder, "build", "--sample", "kessmark-focus-tree"])
			page = (store / "prototypes" / "kessmark-focus-tree.html").read_text(encoding="utf-8")
			self.assertIn("href='../index.html'", page)
			self.assertIn("href='../prototypes.html' class='on'", page)
			self.assertTrue((store / ".gitignore").is_file())


if __name__ == "__main__":
	unittest.main()
