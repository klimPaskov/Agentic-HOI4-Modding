"""Tests for the planning round and the autonomy level (`audits/mod_plan.py`) and their place in the gate (D-201)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "audits"))

import mod_gate
import mod_plan

RESEARCH = """# Research

## Sources
- [vanilla] The focus tree of a minor island nation shows the branch pattern (where: common/national_focus/generic.txt)
- [myth] The Kessmark chronicle describes a league of valley towns bound by an oath (where: chronicle 12-14)
- [history] The Swiss Confederation's early cantons are the usual real-world model (where: an encyclopedia entry)
- [docs] The map documentation says how a new landmass needs provinces, states and strategic regions (where: map docs)
- [mod] A reference mod adds a fictional island country with its own states (where: an approved reference mod)
- [art] Art deco travel posters give a 1930s maritime palette (where: museum collections)
"""

DIRECTION = """## Direction {letter}: {name}
- Gameplay: {gameplay}
- Look: sea green and bronze posters
- Lore: {lore}
- Mechanics: a reputation meter with decisions
- Build: map work for one island, one tree, twenty events
"""


def directions_text(count=3):
	rows = [DIRECTION.format(letter=chr(65 + i), name=f"Way {i}", gameplay=f"core loop number {i} of the player",
		lore=f"a story told in way {i}") for i in range(count)]
	return "# Creative directions\n\n" + "\n".join(rows) + "\n## Recommendation\nWay 0, because it fits the tools and the request best.\n\n## Chosen\n"


VISION = """# Vision

## Pillars
- [V-1] The player feels the island is ancient and hidden.
- [V-2] Every choice trades secrecy against power.
- [V-3] Rivals react to Kessmark being founded.

## Not this mod
- No sci-fi technology.
"""


class PlanTest(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory()
		self.root = Path(self.folder.name)
		self.home = tempfile.TemporaryDirectory()
		self.env = unittest.mock.patch.dict(os.environ, {"HOI4_AGENT_HOME": self.home.name, "HOI4_MOD_GATE": ""})
		self.env.start()

	def tearDown(self):
		self.env.stop()
		self.folder.cleanup()
		self.home.cleanup()

	def write(self, relative, text):
		path = self.root / relative
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(text, encoding="utf-8")

	def plan(self, *argv):
		out = io.StringIO()
		with contextlib.redirect_stdout(out):
			code = mod_plan.main(list(argv), root=self.root)
		return code, out.getvalue()

	def say(self, text):
		out = io.StringIO()
		old = sys.stdin
		sys.stdin = io.StringIO(json.dumps({"prompt": text}))
		try:
			with contextlib.redirect_stdout(out):
				mod_gate.main(["--hook", "prompt"], root=self.root)
		finally:
			sys.stdin = old
		return out.getvalue()

	def ledger(self):
		return json.loads((self.root / "docs/mod/ledger.json").read_text(encoding="utf-8"))

	def gate_problems(self):
		return mod_gate.evaluate(self.root, {}, run_static=False).problems

	def test_start_writes_planning_files_and_a_planning_ledger(self):
		self.say("Make me a highland league mod.")
		code, out = self.plan("--start", "mod", "--name", "Kessmark")
		self.assertEqual(code, 0, out)
		self.assertIn("full round", out)
		self.assertIn("Autonomy: interactive (the default)", out)
		ledger = self.ledger()
		self.assertEqual((ledger["state"], ledger["planning"]["tier"], ledger["scope"]["kind"]), ("planning", "full", "mod"))
		self.assertIn("Make me a highland league mod.", (self.root / "docs/mod/research.md").read_text(encoding="utf-8"))
		self.assertTrue((self.root / "docs/mod/directions.md").is_file())
		self.assertTrue((self.root / "docs/mod/vision.md").is_file())

	def test_planning_steps_come_in_order_and_block_the_stop(self):
		self.say("Make me a highland league mod.")
		self.plan("--start", "mod", "--name", "Kessmark")
		problems = self.gate_problems()
		self.assertTrue(problems and all("research.md" in item for item in problems), problems)
		self.write("docs/mod/research.md", RESEARCH)
		problems = self.gate_problems()
		self.assertTrue(problems and "directions.md" in problems[0], problems)
		self.write("docs/mod/directions.md", directions_text(2))
		self.assertIn("2 complete direction(s), the full round needs 3", "\n".join(self.gate_problems()))
		self.write("docs/mod/directions.md", directions_text(3))
		self.assertIn("no direction chosen; show the user", "\n".join(self.gate_problems()))
		# the Stop hook blocks while the agent has not asked, and lets the stop through while it waits
		out = io.StringIO()
		old = sys.stdin
		sys.stdin = io.StringIO(json.dumps({"session_id": "s"}))
		try:
			with contextlib.redirect_stdout(out):
				mod_gate.main(["--hook", "stop"], root=self.root)
		finally:
			sys.stdin = old
		self.assertEqual(json.loads(out.getvalue())["decision"], "block")
		mod_gate.main(["--wait", "Which direction?"], root=self.root)
		with contextlib.redirect_stdout(io.StringIO()) as quiet:
			sys.stdin = io.StringIO(json.dumps({"session_id": "s"}))
			try:
				mod_gate.main(["--hook", "stop"], root=self.root)
			finally:
				sys.stdin = old
		self.assertEqual(quiet.getvalue().strip(), "")

	def test_interactive_choice_needs_the_users_own_words(self):
		self.say("Make me a highland league mod.")
		self.plan("--start", "mod", "--name", "Kessmark")
		self.write("docs/mod/research.md", RESEARCH)
		self.write("docs/mod/directions.md", directions_text())
		code, out = self.plan("--choose", "Way 0", "--user-said", "Take way zero")
		self.assertEqual(code, 1, out)
		code, _ = self.plan("--choose", "Way 0", "--reason", "it fits")
		self.assertEqual(code, 0)
		self.assertIn("the user picks the direction", "\n".join(self.gate_problems()))
		self.say("Take way 0, but darker.")
		code, out = self.plan("--choose", "Way 0, darker", "--user-said", "Take way 0, but darker")
		self.assertEqual(code, 0, out)
		self.assertIn("Way 0, darker (the user said", (self.root / "docs/mod/directions.md").read_text(encoding="utf-8"))
		self.assertEqual(len(self.ledger()["planning"]["choices"]), 1)
		problems = self.gate_problems()
		self.assertTrue(problems and "vision.md" in problems[0], problems)
		self.write("docs/mod/vision.md", VISION)
		self.assertIn("write the feature ledger", self.gate_problems()[0])

	def test_autonomous_level_lets_the_agent_choose(self):
		text = "Make me a highland league mod. Work autonomously, don't ask me anything."
		self.assertIn("autonomy level (autonomous)", self.say(text))
		code, _ = self.plan("--autonomy", "autonomous", "--user-said", "Work autonomously, don't ask me anything.")
		self.assertEqual(code, 0)
		self.plan("--start", "mod", "--name", "Kessmark")
		self.assertEqual(self.ledger()["planning"]["autonomy"]["level"], "autonomous")
		self.write("docs/mod/research.md", RESEARCH)
		self.write("docs/mod/directions.md", directions_text())
		self.plan("--choose", "Way 0", "--reason", "it fits the tools")
		self.write("docs/mod/vision.md", VISION)
		self.assertEqual(len(self.gate_problems()), 1)

	def test_addition_gets_the_light_round_and_balanced_lets_the_agent_choose_it(self):
		self.say("Add a Hanseatic nation. Only ask me about big decisions.")
		self.plan("--autonomy", "balanced", "--user-said", "Only ask me about big decisions")
		self.plan("--start", "addition", "--name", "Mod", "--request", "hansa")
		self.write("docs/mod/research.md", "\n".join(RESEARCH.splitlines()[:5]) + "\n")
		self.write("docs/mod/directions.md", directions_text(2))
		self.plan("--choose", "Way 1", "--reason", "matches the mod's canon")
		self.write("docs/mod/vision.md", "## Pillars\n- [V-1] The League trades its way to power.\n")
		self.assertEqual(len(self.gate_problems()), 1, self.gate_problems())

	def test_user_standing_preference_and_mod_words_take_precedence(self):
		self.assertEqual(mod_plan.resolve_level(None)[0], "interactive")
		Path(self.home.name, "user.md").write_text("# User\n- [U-001] Autonomy: balanced. (origin: user, status: active)\n", encoding="utf-8")
		self.assertEqual(mod_plan.resolve_level(None), ("balanced", "the user's standing preference"))
		ledger = {"planning": {"autonomy": {"level": "autonomous"}}}
		self.assertEqual(mod_plan.resolve_level(ledger)[0], "autonomous")
		Path(self.home.name, "user.md").write_text("- [U-001] Autonomy: balanced. (origin: user, status: archived)\n", encoding="utf-8")
		self.assertEqual(mod_plan.resolve_level(None)[0], "interactive")

	def test_everywhere_stores_the_level_through_the_learning_system(self):
		learn = Path(__file__).resolve().parents[1] / "learn" / "learn.py"
		if not learn.is_file():
			self.skipTest("the learning system is not installed")
		(self.root / ".tools" / "learn").mkdir(parents=True)
		(self.root / ".tools" / "learn" / "learn.py").write_bytes(learn.read_bytes())
		self.say("From now on work autonomously in every mod.")
		code, out = self.plan("--autonomy", "autonomous", "--user-said", "work autonomously in every mod", "--everywhere")
		self.assertEqual(code, 0, out)
		self.assertIn("Autonomy: autonomous.", Path(self.home.name, "user.md").read_text(encoding="utf-8"))
		self.assertEqual(mod_plan.user_level(), "autonomous")

	def test_detection_of_stated_levels(self):
		self.assertEqual(mod_plan.detect_level("just build it, no questions"), "autonomous")
		self.assertEqual(mod_plan.detect_level("let me choose the details"), "interactive")
		self.assertEqual(mod_plan.detect_level("only ask about big things"), "balanced")
		self.assertIsNone(mod_plan.detect_level("Make me a highland league mod."))
		self.assertIsNone(mod_plan.detect_level("Fix the focus icon of KSM_navy."))

	def building(self, features, level="interactive"):
		self.write("docs/mod/research.md", RESEARCH)
		self.write("docs/mod/directions.md", directions_text())
		self.write("docs/mod/vision.md", VISION)
		self.say("Way 0 please")
		data = {"schema": mod_gate.SCHEMA, "mod": "Kessmark", "state": "building", "features": features,
			"scope": {"kind": "mod", "phases": [{"id": "core"}, {"id": "rivals"}, {"id": "late"}], "surfaces": ["country"]},
			"planning": {"tier": "full", "autonomy": {"level": level}, "choice": {"text": "Way 0", "origin": "user", "user_said": "Way 0 please"}}}
		self.write("docs/mod/ledger.json", json.dumps(data))

	def test_building_checks_vision_coverage(self):
		self.building([{"id": "a", "phase": "core", "surfaces": ["country"], "vision": ["V-1", "V-9"]}, {"id": "b", "phase": "core", "surfaces": ["country"]}])
		problems = "\n".join(mod_plan.plan_problems(self.root, self.ledger(), building=True))
		self.assertIn("`vision` names `V-9`, which is not a pillar", problems)
		self.assertIn("b: `vision` must name the pillars", problems)
		self.assertIn("pillar V-2 has no feature", problems)

	def test_phase_reviews_follow_the_level(self):
		rows = [{"id": "a", "phase": "core", "vision": ["V-1", "V-2", "V-3"], "passes": True},
			{"id": "b", "phase": "rivals", "vision": ["V-1"], "passes": True}, {"id": "c", "phase": "late", "vision": ["V-1"], "passes": True}]
		self.building(rows)
		problems = mod_plan.plan_problems(self.root, self.ledger(), building=True)
		self.assertEqual(len([p for p in problems if "has not seen" in p]), 2, problems)
		self.say("Looks good, go on")
		self.assertEqual(self.plan("--review", "core", "--user-said", "Looks good, go on")[0], 0)
		problems = mod_plan.plan_problems(self.root, self.ledger(), building=True)
		self.assertIn("phase `late`", [p for p in problems if "has not seen" in p][0])
		self.building(rows, level="balanced")
		self.assertEqual(len([p for p in mod_plan.plan_problems(self.root, self.ledger(), building=True) if "has not seen" in p]), 1)
		self.building(rows, level="autonomous")
		self.assertEqual([p for p in mod_plan.plan_problems(self.root, self.ledger(), building=True) if "has not seen" in p], [])

	def test_building_ledger_without_planning_is_a_problem(self):
		self.write("docs/mod/ledger.json", json.dumps({"schema": mod_gate.SCHEMA, "mod": "x", "state": "building",
			"scope": {"phases": [{"id": "core"}], "surfaces": ["country"]}, "live_testing": {"run": "no"},
			"features": [{"id": "a", "phase": "core", "surfaces": ["country"], "acceptance": ["x"], "evidence": [], "passes": False}]}))
		self.assertIn("no `planning` record", "\n".join(self.gate_problems()))

	def test_missing_image_route_is_put_to_the_user_and_recorded(self):
		self.write(".hoi4-mod-setup/state.json", json.dumps({"image_generation": {"primary_provider": "none"}, "live_testing": {"provider": "none"}}))
		self.say("Make me a highland league mod.")
		_, out = self.plan("--start", "mod", "--name", "Kessmark")
		self.assertIn("no image-generation route is installed", out)
		self.assertIn("no in-game testing route is installed", out)
		self.building([{"id": "a", "phase": "core", "vision": ["V-1", "V-2", "V-3"]}])
		self.assertIn("row named `Art route`", "\n".join(mod_plan.plan_problems(self.root, self.ledger(), building=True)))
		self.write("docs/mod/decisions.md", "| ID | Item | Decision |\n| --- | --- | --- |\n| M-09 | Art route | Vanilla art now, own pictures later |\n")
		self.assertNotIn("Art route", "\n".join(mod_plan.plan_problems(self.root, self.ledger(), building=True)))
		self.write(".hoi4-mod-setup/state.json", json.dumps({"image_generation": {"primary_provider": "hoi4_imagegen"}, "live_testing": {"provider": "hoi4_live"}}))
		self.assertEqual(mod_plan.facts_lines(self.root), [])

	def test_passed_features_need_the_specialist_audit(self):
		rows = [{"id": "tree", "phase": "core", "surfaces": ["focus_tree", "ai"], "vision": ["V-1", "V-2", "V-3"], "passes": True},
			{"id": "map", "phase": "core", "surfaces": ["map"], "vision": ["V-1"], "passes": True}]
		self.building(rows)
		problems = [p for p in mod_plan.plan_problems(self.root, self.ledger(), building=True) if "audit" in p]
		self.assertEqual(len(problems), 1, problems)
		self.assertIn("hoi4-ai-probability-auditor, hoi4-focus-tree-auditor", problems[0])
		self.write("docs/mod/audits/tree.md", "Auditor: hoi4-focus-tree-auditor\nAuditor: hoi4-ai-probability-auditor\n2 findings fixed\n")
		self.assertIn("no `Verdict: pass`", "\n".join(mod_plan.plan_problems(self.root, self.ledger(), building=True)))
		self.write("docs/mod/audits/tree.md", "Auditor: hoi4-focus-tree-auditor\nAuditor: hoi4-ai-probability-auditor\nVerdict: pass\n")
		self.assertEqual([p for p in mod_plan.plan_problems(self.root, self.ledger(), building=True) if "audit" in p], [])

	def test_session_start_prints_the_level(self):
		self.building([{"id": "a", "phase": "core", "vision": ["V-1"]}])
		out = io.StringIO()
		with contextlib.redirect_stdout(out):
			mod_gate.main(["--hook", "session-start"], root=self.root)
		self.assertIn("Autonomy: interactive (the user's words in this mod)", out.getvalue())


if __name__ == "__main__":
	unittest.main()
