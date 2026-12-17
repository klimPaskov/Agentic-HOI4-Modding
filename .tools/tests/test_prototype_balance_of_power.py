"""Tests of the balance of power prototype kind: the check of its design and the built page."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PREVIEW = Path(__file__).resolve().parents[1] / "preview"
sys.path.insert(0, str(PREVIEW))
import prototype

NAME = "kessmark-valley-and-peak"


def sample() -> dict:
	return json.loads((prototype.SAMPLES / f"{NAME}.json").read_text(encoding="utf-8"))


class Design(unittest.TestCase):
	def setUp(self) -> None:
		self.design = sample()
		self.section = self.design["balance_of_power"]

	def faults(self) -> str:
		return "\n".join(prototype.check(self.design))

	def test_the_sample_is_valid_and_has_the_required_parts(self) -> None:
		self.assertEqual(prototype.check(self.design), [])
		self.assertEqual(len(self.section["ranges"]), 5)
		self.assertGreaterEqual(len(self.section["sources"]), 2)
		self.assertEqual(len(self.section["actions"]), 3)
		self.assertTrue(all(s.get("active") for s in self.section["sources"]))
		sources = {n["source"] for n in self.design["numbers"]}
		self.assertTrue({"mod", "design"} <= sources)

	def test_every_range_has_an_effect_and_no_mix_of_pulls_cancels(self) -> None:
		for r in self.section["ranges"]:
			self.assertTrue(r.get("modifier") and r.get("effects_text"), r["id"])
		numbers = {n["id"]: n["value"] for n in self.design["numbers"]}
		def value(expr: str) -> float:
			for key, v in numbers.items():
				expr = expr.replace("$" + key, str(v))
			return eval(expr.lstrip("= "), {"__builtins__": {}})  # the design's own arithmetic: numbers, + - * /
		sources = self.section["sources"]
		pulls = [value(s["per_day"]) for s in sources]
		exclusive = [{"tolls_full", "tolls_dry"}, {"assembly_backlash", "warden_backlash"}]  # never active together
		# Any other mix of sources may be active at once, and drift always acts: none may add up to a stall.
		for mask in range(1 << len(sources)):
			on = {s["id"] for i, s in enumerate(sources) if mask >> i & 1}
			if any(pair <= on for pair in exclusive):
				continue
			total = value(self.section["drift_per_day"]) + sum(p for i, p in enumerate(pulls) if mask >> i & 1)
			self.assertGreater(abs(total), 1e-9, f"{sorted(on)} cancel the drift")

	def test_the_tolls_source_agrees_with_its_text(self) -> None:
		source = next(s for s in self.section["sources"] if s["id"] == "tolls_full")
		self.assertEqual(source["active"]["op"], ">")  # "above half", so exactly half does not count
		self.assertIn("Pass Tolls above half", self.design["loop"])

	def test_the_shared_kessmark_rules(self) -> None:
		self.assertEqual(next(r for r in self.design["resources"] if r["id"] == "political_power")["max"], 2000)
		houses = next(a for a in self.section["actions"] if a["id"] == "toll_houses")
		self.assertEqual(houses["available"], {"resource": "pass_tolls", "op": "<", "value": 85})
		self.assertEqual(houses["effects"], [{"add": {"pass_tolls": "$houses_tolls"}}])

	def test_a_gap_between_ranges_is_a_fault(self) -> None:
		self.section["ranges"][1]["max"] = -0.3
		self.assertIn("gap between 'assemblies_leaning'", self.faults())

	def test_an_overlap_between_ranges_is_a_fault(self) -> None:
		self.section["ranges"][2]["max"] = 0.3
		self.assertIn("'even_keel' and 'wardens_leaning' overlap", self.faults())

	def test_ranges_must_cover_the_whole_bar(self) -> None:
		self.section["ranges"][0]["min"] = -0.9
		self.assertIn("not at -1", self.faults())
		self.design = sample()
		self.section = self.design["balance_of_power"]
		self.section["ranges"][-1]["max"] = 0.9
		self.assertIn("not at 1", self.faults())

	def test_a_start_outside_the_bar_is_a_fault(self) -> None:
		self.section["start"] = 1.5
		self.assertIn("start 1.5 is outside -1..1", self.faults())

	def test_a_bad_action_cost_is_a_fault(self) -> None:
		actions = self.section["actions"]
		actions[0]["cost"] = {"gold": 10}
		actions[1]["cost"] = {"political_power": -5}
		actions[2]["cost"] = {"pass_tolls": "lots"}
		actions.append({"id": "x", "name": "X", "description": "x", "delta": 0.1, "cost": [1]})
		text = self.faults()
		self.assertIn("cost names 'gold', which is not a resource", text)
		self.assertIn("cost for 'political_power' is negative", text)
		self.assertIn("cost for 'pass_tolls' must be numeric", text)
		self.assertIn("cost must map resources to amounts", text)

	def test_an_unknown_range_in_a_condition_is_a_fault(self) -> None:
		self.section["actions"][2]["available"] = {"range": "no_such_range"}
		self.section["sources"][0]["active"] = {"all": [{"range": "also_missing"}]}
		text = self.faults()
		self.assertIn("range 'no_such_range' does not exist", text)
		self.assertIn("range 'also_missing' does not exist", text)

	def test_the_bop_condition_is_checked(self) -> None:
		self.section["actions"][1]["available"] = {"bop": "~", "value": 0.2}
		self.section["actions"][0]["available"] = {"bop": ">=", "value": 5}
		self.section["sources"][0]["active"] = {"bop": ">=", "value": "high"}
		text = self.faults()
		self.assertIn("bop takes an operator", text)
		self.assertIn("bop value 5 is outside -1..1", text)
		self.assertIn("bop needs a numeric value", text)

	def test_other_structure_faults(self) -> None:
		self.section["left"]["color"] = "blue"
		self.section["right"]["id"] = self.section["left"]["id"]
		self.section["ranges"][0]["side"] = "up"
		self.section["ranges"][3]["modifier"]["per_day"] = {"gold": 1}
		self.section["ranges"][4]["side"] = "left"
		self.section["drift_per_day"] = "slow"
		text = self.faults()
		self.assertIn("color must be a hex colour", text)
		self.assertIn("need different ids", text)
		self.assertIn("side must be one of", text)
		self.assertIn("per_day names 'gold'", text)
		self.assertIn("a left range must end at 0 or below", text)
		self.assertIn("drift_per_day must be numeric", text)


class Page(unittest.TestCase):
	def build(self, root: Path) -> str:
		path = prototype.SAMPLES / f"{NAME}.json"
		return prototype.build(path, root, sample()).read_text(encoding="utf-8")

	def test_the_built_page_contains_the_kind(self) -> None:
		with tempfile.TemporaryDirectory() as folder:
			page = self.build(Path(folder))
		self.assertIn('PROTO.register("balance_of_power"', page)
		self.assertIn("const DESIGN = ", page)
		self.assertIn(".bop-window", page)
		self.assertIn("Assemblies Ascendant", page)
		self.assertIn("hoi4-prototype/1", page)

	def test_a_refused_click_and_the_whole_numbers_use_the_shared_helpers(self) -> None:
		script = (prototype.ASSETS / "balance_of_power.js").read_text(encoding="utf-8")
		self.assertIn("R.refuse(btn", script)
		self.assertIn("R.whole(", script)
		self.assertNotIn("<span>${R.esc(r.name)}</span></div>", script)  # range names are not printed in the bar

	def test_the_command_builds_the_sample(self) -> None:
		with tempfile.TemporaryDirectory() as folder:
			self.assertEqual(prototype.main(["--root", folder, "build", "--sample", NAME]), 0)
			self.assertTrue((Path(folder) / prototype.STORE / "prototypes" / f"{NAME}.html").is_file())

	@unittest.skipUnless(shutil.which("node"), "node is not installed")
	def test_the_kind_script_parses_and_runs_a_simulation(self) -> None:
		"""Load the real runtime and kind script into a stub page, step the clock and use an action."""
		harness = r"""
const fs = require("fs");
const DESIGN_ = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
DESIGN_._hash = "t"; DESIGN_._assets = {};
const el = () => new Proxy(function () {}, {
	get: (t, k) => k in t ? t[k] : k === "style" ? {} : k === "classList" ? { add() {}, toggle() {}, remove() {} } : k === "dataset" ? {} : k === "querySelectorAll" ? () => [] : k === "forEach" ? undefined : el(),
	set: (t, k, v) => { t[k] = v; return true; }, apply: () => el(),
});
globalThis.document = { getElementById: () => el(), createElement: () => el(), body: el(), addEventListener() {}, querySelectorAll: () => [] };
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.innerWidth = 1000; globalThis.innerHeight = 800;
const src = "const DESIGN = " + JSON.stringify(DESIGN_) + ";\n" + fs.readFileSync(process.argv[3], "utf8") + "\n" + fs.readFileSync(process.argv[4], "utf8") + "\nPROTO.start();\nglobalThis.P = PROTO;";
(0, eval)(src);
const P = globalThis.P, out = {};
const bop = () => P.S.kind.bop;
out.start = bop().value;
out.startRange = P.test({ range: "even_keel" });
out.mods0 = P.S.modifiers.filter(m => m.source === "bop").length;
// Drift and the consul's court pull the balance left across -0.2 and 0.02 past it (a range is left only then), and the range modifier changes.
P.S.kind.bop.value = -0.19; P.S.res.pass_tolls = 0; P.S.res.political_power = 500;
P.advance(6);
out.leftValue = bop().value; out.leftRange = P.test({ range: "assemblies_leaning" });
out.leftMods = P.S.modifiers.filter(m => m.source === "bop").map(m => m.name);
out.bopCond = P.test({ bop: "<", value: -0.2 });
out.logged = P.S.log.some(l => /Assemblies Leaning/.test(l.text));
// Clamp: far too long a drift stays inside -1..1.
P.advance(2000);
out.clamped = bop().value >= -1 && bop().value <= 1;
out.floor = bop().value; out.finalMods = P.S.modifiers.filter(m => m.source === "bop").map(m => m.name);
// Left alone from the start, the balance keeps moving: no day stalls inside the bar.
P.S.kind.bop = { value: 0.1, range: "even_keel", cd: {} }; P.S.res.political_power = 50; P.S.res.pass_tolls = 25;
let stalled = 0;
for (let i = 0; i < 900; i++) { const v0 = bop().value; P.advance(1); if (Math.abs(bop().value - v0) < 1e-12 && Math.abs(bop().value) < 1) stalled++; }
out.stalled = stalled; out.pp = P.S.res.political_power;
console.log(JSON.stringify(out));
"""
		with tempfile.TemporaryDirectory() as folder:
			root = Path(folder)
			design = root / "d.json"
			design.write_text(json.dumps(sample()), encoding="utf-8")
			(root / "h.js").write_text(harness, encoding="utf-8")
			assets = prototype.ASSETS
			result = subprocess.run(["node", str(root / "h.js"), str(design), str(assets / "runtime.js"),
				str(assets / "balance_of_power.js")], capture_output=True, text=True, timeout=60)
			self.assertEqual(result.returncode, 0, result.stderr)
			out = json.loads(result.stdout.strip().splitlines()[-1])
		self.assertAlmostEqual(out["start"], 0.1)
		self.assertTrue(out["startRange"])
		self.assertEqual(out["mods0"], 1)
		self.assertTrue(out["leftRange"], out)
		self.assertEqual(out["leftMods"], ["Market Towns"])
		self.assertTrue(out["bopCond"])
		self.assertTrue(out["logged"])
		self.assertTrue(out["clamped"])
		self.assertEqual(out["floor"], -1)
		self.assertEqual(out["finalMods"], ["Open Markets"])
		self.assertEqual(out["stalled"], 0)
		self.assertLessEqual(out["pp"], 2000)


if __name__ == "__main__":
	unittest.main()
