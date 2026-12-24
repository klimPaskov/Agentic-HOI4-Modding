"""Tests for the planning round and the autonomy level (`audits/mod_plan.py`) and their place in the gate (D-201)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "audits"))

import checkpoint_guard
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
""" + "".join(f"- [{kind}] Another named fact of the league and its use (where: a book)\n" for kind in ("art", "myth", "history", "vanilla", "game") for _ in range(2))
IDENTITY = "\n".join(f"## {part}\n" + "\n".join(f"- {name}: a line that is filled in" for name in names) for part, names in mod_plan.IDENTITY_LINES.items())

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
		self.env = unittest.mock.patch.dict(os.environ, {"HOI4_AGENT_HOME": self.home.name, "HOI4_MOD_GATE": "", "CLAUDE_CODE_SESSION_ID": ""})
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
		self.assertIn("Autonomy: checkpoints (the default)", out)
		ledger = self.ledger()
		self.assertEqual((ledger["state"], ledger["planning"]["tier"], ledger["scope"]["kind"]), ("planning", "full", "mod"))
		self.assertIn("Make me a highland league mod.", (self.root / "docs/mod/research.md").read_text(encoding="utf-8"))
		self.assertTrue((self.root / "docs/mod/directions.md").is_file())
		self.assertTrue((self.root / "docs/mod/vision.md").is_file())

	def answer_depth(self, choice, words="As I said."):
		self.assertEqual(self.plan("--depth", "ask")[0], 0)
		self.say(words)
		code, out = self.plan("--depth", choice, "--user-said", words)
		self.assertEqual(code, 0, out)

	def test_the_first_question_is_how_thorough(self):
		self.say("Make me a highland league mod.")
		code, out = self.plan("--start", "mod", "--name", "Kessmark")
		self.assertIn("how thorough", out)
		self.assertEqual(self.plan("--depth", "thorough")[0], 1, "never chosen without the user")
		code, out = self.plan("--depth", "ask")
		self.assertIn("1. Quick try", out)
		self.assertIn("depth:", self.ledger()["awaiting_user"]["question"])
		ledger = self.ledger()
		ledger["planning"]["depth"]["asked"] = "2999-01-01T00:00:00"
		self.write("docs/mod/ledger.json", json.dumps(ledger))
		self.assertEqual(self.plan("--depth", "thorough", "--user-said", "Make me a highland league mod.")[0], 1, "an older message is no answer")
		self.plan("--depth", "ask")
		self.say("Very thorough please.")
		self.assertEqual(self.plan("--depth", "thorough", "--user-said", "Very thorough please.")[0], 0)
		self.assertIn("research.md", self.gate_problems()[0])

	def test_a_request_that_says_it_needs_no_question_and_a_quick_try_plans_lightly(self):
		self.say("Make me a quick try of a highland league.")
		self.plan("--start", "mod", "--name", "Kessmark")
		self.assertEqual(self.plan("--depth", "quick", "--user-said", "a quick try of a highland league")[0], 0)
		self.assertEqual(mod_plan.tier_of(self.ledger()), "light")

	def test_a_mod_needs_facts_an_own_mechanic_and_a_passed_swap_test(self):
		self.say("Make me a highland league mod.")
		self.assertIn("four research helpers", self.plan("--start", "mod", "--name", "Kessmark")[1])
		self.assertEqual(mod_plan.identity_research_problems(self.root, self.ledger()), [], "the first question comes before the facts")
		self.answer_depth("live", "Together please, I stay here.")
		ledger = self.ledger()
		self.assertIn("four helpers", mod_plan.identity_research_problems(self.root, ledger)[0])
		self.write("docs/mod/research.md", "\n".join(f"- [{kind}] a named fact and its use (source: a book)" for kind in ("myth", "history", "art", "vanilla") for _ in range(4)))
		self.assertEqual(mod_plan.identity_research_problems(self.root, ledger), [])
		self.assertIn("Signature mechanic: Win big", mod_plan.identity_problems(self.root, ledger)[0])
		self.assertIn("identity.md", self.plan("--checkpoint", "ledger", "--shown", "the plan")[1])
		self.write("docs/mod/identity.md", IDENTITY)
		self.assertEqual(mod_plan.identity_problems(self.root, ledger), [])
		ledger["scope"]["phases"] = [{"id": "first"}, {"id": "later"}]
		ledger["features"] = [{"id": "a", "phase": "first"}, {"id": "m", "phase": "later", "covers": ["mechanic"]}]
		self.assertIn("first phase", mod_plan.identity_problems(self.root, ledger)[0])
		self.assertEqual(self.plan("--checkpoint", "playable", "--shown", "it")[0], 1)
		self.write("docs/mod/audits/identity.md", "- flag: own, a sign of the source\n- leader: generic, any man in a coat\n- mechanic: own\n- event: own\nJudge: x\nVerdict: pass\n")
		self.assertIn("for leader", mod_plan.swap_problems(self.root, ledger)[0])
		page = "- flag: own\n- leader: accepted \"%s\"\n- mechanic: own\n- event: own\nJudge: x\nVerdict: pass\n"
		self.write("docs/mod/audits/identity.md", page % "I like the leader as he is")
		self.assertIn("for leader", mod_plan.swap_problems(self.root, ledger)[0], "nobody said that")
		self.say("I like the leader as he is, go on.")
		self.assertEqual(mod_plan.swap_problems(self.root, ledger), [], "the user keeps the picture, so no third round")
		self.write("docs/mod/audits/identity.md", "- flag: own\n- leader: own\n- mechanic: own\n- event: own\nJudge: x\nVerdict: pass\n")
		self.assertEqual(self.plan("--checkpoint", "playable", "--shown", "it")[0], 0)

	def test_a_user_who_takes_part_gets_the_live_level_also_with_very_thorough(self):
		self.say("Make me a highland league mod.")
		self.plan("--start", "mod", "--name", "Kessmark")
		self.plan("--depth", "ask")
		words = "Let us build it live together and very thorough."
		self.say(words)
		self.assertEqual(self.plan("--depth", "thorough", "--user-said", words)[0], 1)
		self.assertEqual(self.plan("--depth", "live", "--user-said", words)[0], 0)

	def test_a_quick_try_and_an_older_mod_need_no_identity_page(self):
		for planning in ({"identity": True, "depth": {"choice": "quick"}}, {"depth": {"choice": "live"}}):
			ledger = {"planning": planning}
			self.assertEqual(mod_plan.identity_research_problems(self.root, ledger) + mod_plan.identity_problems(self.root, ledger) + mod_plan.swap_problems(self.root, ledger), [])

	def test_a_live_build_is_audited_once_at_the_end(self):
		tree = {"id": "tree", "passes": True, "surfaces": ["focus_tree"]}
		for depth, features, wanted in (("live", [tree, {"id": "window"}], 0), ("live", [tree], 1), ("solid", [tree, {"id": "window"}], 1)):
			ledger = {"planning": {"depth": {"choice": depth}}, "features": features}
			self.assertEqual(len(mod_plan.audit_problems(self.root, ledger)), wanted, (depth, features))

	def test_a_live_build_plans_lightly_and_shows_the_plan_as_pictures(self):
		self.say("Make me a highland league mod.")
		self.plan("--start", "mod", "--name", "Kessmark")
		self.answer_depth("live", "Together please, I stay here.")
		ledger = self.ledger()
		self.assertEqual(mod_plan.tier_of(ledger), "light")
		ledger["scope"]["surfaces"] = ["country", "map", "focus_tree"]
		self.assertEqual(mod_plan.package_problems(self.root, ledger), [])
		self.assertEqual(len(mod_plan.picture_problems(self.root, ledger)), 3)

	def test_a_very_thorough_country_covers_the_whole_package(self):
		self.say("Make me a highland league mod.")
		self.plan("--start", "mod", "--name", "Kessmark")
		self.answer_depth("thorough", "Very thorough please.")
		ledger = self.ledger()
		ledger["scope"]["surfaces"] = ["country", "map", "focus_tree"]
		ledger["features"] = [{"id": "all", "covers": [row for row in mod_plan.PACKAGE if row not in ("equipment", "units-3d")]}]
		self.write("docs/mod/ledger.json", json.dumps(ledger))
		code, out = self.plan("--checkpoint", "ledger", "--shown", "the plan")
		self.assertEqual(code, 1)
		for text in ("equipment, units-3d", "docs/mod/plan/land.png", "docs/mod/plan/tree.png"):
			self.assertIn(text, out)
		self.assertEqual(self.plan("--without", "units-3d", "--user-said", "no models")[0], 1, "only in the user's words")
		self.say("I want no 3D models.")
		self.assertEqual(self.plan("--without", "units-3d", "--user-said", "I want no 3D models.")[0], 0)
		problems = mod_plan.package_problems(self.root, self.ledger())
		self.assertTrue(len(problems) == 1 and "covers equipment;" in problems[0], problems)
		ledger = self.ledger()
		ledger["features"].append({"id": "arms", "covers": ["equipment"]})
		self.write("docs/mod/ledger.json", json.dumps(ledger))
		for name in ("land", "tree"):
			self.write(f"docs/mod/plan/{name}.png", "x")
		self.write("docs/mod/identity.md", IDENTITY)
		self.assertIn("not as boxes", self.plan("--checkpoint", "ledger", "--shown", "the plan")[1])
		self.write("common/national_focus/kes.txt", "focus_tree = { id = kes }")
		self.assertEqual(self.plan("--checkpoint", "ledger", "--shown", "the plan")[0], 0)

	def test_the_guide_describes_every_row_of_the_package(self):
		guide = (Path(mod_plan.__file__).resolve().parents[2] / ".claude/skills/hoi4-new-mod/references/how-thorough.md").read_text(encoding="utf-8")
		for row in mod_plan.PACKAGE:
			self.assertIn(f"| `{row}` |", guide)

	def test_an_older_ledger_goes_on_without_the_question(self):
		self.assertEqual(mod_plan.depth_problems({"planning": {"tier": "full"}}), [])

	def test_planning_steps_come_in_order_and_block_the_stop(self):
		self.say("Make me a highland league mod.")
		self.plan("--start", "mod", "--name", "Kessmark")
		problems = self.gate_problems()
		self.assertTrue(len(problems) == 1 and "how thorough" in problems[0], problems)
		self.answer_depth("solid")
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
		self.plan("--checkpoint", "concept", "--shown", "Which direction?")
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
		self.answer_depth("solid")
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

	def test_addition_gets_the_light_round_and_autonomous_lets_the_agent_choose_it(self):
		self.say("Add a Hanseatic nation. Just build it.")
		self.plan("--autonomy", "autonomous", "--user-said", "Just build it")
		self.plan("--start", "addition", "--name", "Mod", "--request", "hansa")
		self.write("docs/mod/research.md", "\n".join(RESEARCH.splitlines()[:5]) + "\n")
		self.write("docs/mod/directions.md", directions_text(2))
		self.plan("--choose", "Way 1", "--reason", "matches the mod's canon")
		self.write("docs/mod/vision.md", "## Pillars\n- [V-1] The League trades its way to power.\n")
		self.assertEqual(len(self.gate_problems()), 1, self.gate_problems())

	def test_user_standing_preference_and_mod_words_take_precedence(self):
		self.assertEqual(mod_plan.resolve_level(None)[0], "checkpoints")
		Path(self.home.name, "user.md").write_text("# User\n- [U-001] Autonomy: balanced. (origin: user, status: active)\n", encoding="utf-8")
		self.assertEqual(mod_plan.resolve_level(None), ("checkpoints", "the user's standing preference"))
		ledger = {"planning": {"autonomy": {"level": "autonomous"}}}
		self.assertEqual(mod_plan.resolve_level(ledger)[0], "autonomous")
		Path(self.home.name, "user.md").write_text("- [U-001] Autonomy: balanced. (origin: user, status: archived)\n", encoding="utf-8")
		self.assertEqual(mod_plan.resolve_level(None)[0], "checkpoints")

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
		self.assertEqual(mod_plan.detect_level("only ask about big things"), "checkpoints")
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
		self.building(rows, level="checkpoints")
		problems = mod_plan.plan_problems(self.root, self.ledger(), building=True)
		self.assertEqual([p for p in problems if "has not seen" in p], [])
		self.assertEqual(len([p for p in problems if "checkpoint `playable`" in p]), 1, problems)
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

	def clock(self):
		"""A clock that moves one second per call, so a prompt before a stop is provably earlier than the stop."""
		ticks = iter(range(1, 10000))

		def fake():
			minute, second = divmod(next(ticks), 60)
			return f"2026-12-10T10:{minute:02d}:{second:02d}+00:00"

		for module in {id(m): m for m in (mod_plan, mod_gate, mod_gate.mod_plan, checkpoint_guard.mod_plan)}.values():
			patcher = unittest.mock.patch.object(module, "now", fake)
			patcher.start()
			self.addCleanup(patcher.stop)

	def open_checkpoints(self):
		return [p for p in mod_plan.plan_problems(self.root, self.ledger(), building=True) if p.startswith("checkpoint `")]

	def test_a_checkpoint_passes_only_with_a_recorded_stop_and_a_reply_after_it(self):
		self.clock()
		self.building([{"id": "a", "phase": "core", "vision": ["V-1", "V-2", "V-3"]}], level="checkpoints")
		self.assertEqual([p.split("`")[1] for p in self.open_checkpoints()], ["concept", "ledger"])
		self.say("Looks fine to me")
		code, out = self.plan("--checkpoint", "concept", "--user-said", "Looks fine to me")
		self.assertEqual(code, 1, out)
		self.assertIn("no recorded stop", out)
		self.assertEqual(self.plan("--checkpoint", "concept", "--shown", "Direction A, vision with three pillars")[0], 0)
		self.assertIn("awaiting_user", self.ledger())
		# The words were said before the stop, so they do not count.
		self.assertEqual(self.plan("--checkpoint", "concept", "--user-said", "Looks fine to me")[0], 1)
		self.say("Concept approved, go on")
		self.assertEqual(self.plan("--checkpoint", "concept", "--user-said", "Concept approved, go on")[0], 0)
		self.assertEqual([p.split("`")[1] for p in self.open_checkpoints()], ["ledger"])
		self.plan("--checkpoint", "ledger", "--shown", "The ledger with two phases")
		self.say("Ledger agreed")
		self.assertEqual(self.plan("--checkpoint", "ledger", "--user-said", "Ledger agreed")[0], 0)
		self.assertEqual(self.open_checkpoints(), [])

	def gate(self, *argv):
		out = io.StringIO()
		with contextlib.redirect_stdout(out):
			code = mod_gate.main(list(argv), root=self.root)
		return code, out.getvalue()

	def test_gate_wait_is_refused_at_the_checkpoints_level_until_the_stop_is_recorded(self):
		self.clock()
		self.building([{"id": "a", "phase": "core", "vision": ["V-1", "V-2", "V-3"]}], level="checkpoints")
		before = self.ledger()
		code, out = self.gate("--wait", "Choose the direction")
		self.assertEqual(code, 1, out)
		self.assertIn("plan --checkpoint concept --shown", out)
		self.assertEqual(self.ledger(), before, "a refused wait changes nothing")
		self.plan("--checkpoint", "concept", "--shown", "Direction A")
		self.say("Concept approved")
		self.plan("--checkpoint", "concept", "--user-said", "Concept approved")
		code, out = self.gate("--wait", "Anything")
		self.assertEqual(code, 1, "the ledger checkpoint is next")
		self.assertIn("--checkpoint ledger --shown", out)
		self.plan("--checkpoint", "ledger", "--shown", "The ledger")
		self.assertEqual(self.gate("--wait", "A question")[0], 0)

	def hook(self, name, chat, prompt=""):
		out, old = io.StringIO(), sys.stdin
		sys.stdin = io.StringIO(json.dumps({"session_id": chat, "prompt": prompt}))
		try:
			with contextlib.redirect_stdout(out):
				mod_gate.main(["--hook", name], root=self.root)
		finally:
			sys.stdin = old
		return out.getvalue().strip()

	def in_chat(self, chat):
		return unittest.mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": chat})

	def two_chats(self):
		"""Chat A builds and waits at the concept checkpoint."""
		self.clock()
		self.building([{"id": "a", "phase": "core", "vision": ["V-1", "V-2", "V-3"]}], level="checkpoints")
		mod_plan.set_builder(self.root, "A")
		with self.in_chat("A"):
			self.assertEqual(self.plan("--checkpoint", "concept", "--shown", "Direction A")[0], 0)

	def test_a_second_chat_neither_clears_nor_answers_the_first_chats_question(self):
		self.two_chats()
		line = self.hook("prompt", "B", "What is the capital of this mod?")
		self.assertIn("Another chat is building this mod", line)
		self.assertIn("concept", line)
		self.assertIn("awaiting_user", self.ledger())
		with self.in_chat("B"):
			self.assertEqual(self.plan("--checkpoint", "concept", "--user-said", "What is the capital of this mod?")[0], 1)
			self.assertEqual(self.gate("--wait", "Another question?")[0], 1)
		with self.in_chat("A"):
			self.assertEqual(self.plan("--checkpoint", "concept", "--user-said", "What is the capital of this mod?")[0], 1)
			self.hook("prompt", "A", "Concept approved")
			self.assertNotIn("awaiting_user", self.ledger())
			self.assertEqual(self.plan("--checkpoint", "concept", "--user-said", "Concept approved")[0], 0)
		self.assertIn("block", self.hook("stop", "A"), "the building chat is still held")
		self.assertEqual(self.hook("stop", "B"), "", "a helper is not told to build")
		self.assertIn("Another chat is building", self.hook("session-start", "B"))

	def test_a_new_chat_takes_over_and_its_message_answers_the_question(self):
		self.two_chats()
		self.hook("prompt", "B", "Concept approved, go on")
		with self.in_chat("B"):
			code, out = self.gate("--take-over")
			self.assertEqual(code, 0, out)
			self.assertIn("plan --checkpoint concept --user-said", out)
			self.assertEqual(self.plan("--checkpoint", "concept", "--user-said", "Concept approved, go on")[0], 0)
		self.assertIn("block", self.hook("stop", "B"))
		self.assertIn("Another chat is building", self.hook("prompt", "A", "Hello again"), "the first chat is told")
		self.assertEqual([p.split("`")[1] for p in self.open_checkpoints()], ["ledger"], "the reply stays valid")

	def test_only_a_chat_in_the_middle_of_a_turn_is_asked_about_first(self):
		self.two_chats()
		self.hook("prompt", "A", "Concept approved")
		self.assertIn("working right now", self.hook("prompt", "B", "continue"))
		stale = time.time() - 40 * 60
		os.utime(self.root / mod_plan.TURN, (stale, stale))
		self.assertNotIn("working right now", self.hook("prompt", "B", "continue"), "a turn that never ended, after a crash")
		self.hook("prompt", "A", "Go on")
		self.assertIn("block", self.hook("stop", "A"))
		self.assertIn("working right now", self.hook("prompt", "B", "continue"), "a held stop does not end the turn")
		with self.in_chat("A"):
			self.plan("--checkpoint", "concept", "--shown", "Direction B")
		self.hook("stop", "A")
		self.assertNotIn("working right now", self.hook("prompt", "B", "continue"), "the turn has ended")
		self.assertIn("gate --take-over", self.hook("prompt", "B", "continue"))

	def test_the_write_guard_reads_only_its_own_chats_messages(self):
		self.two_chats()
		self.hook("prompt", "B", "What is the capital of this mod?")
		def guard(chat):
			out = io.StringIO()
			with contextlib.redirect_stdout(out):
				checkpoint_guard.hook_pre_tool({"tool_name": "Write", "session_id": chat}, self.root)
			return out.getvalue()
		self.assertIn("has not answered yet", guard("A"))
		self.assertNotIn("capital", guard("A"))
		self.assertIn("another chat builds this mod", guard("B"))
		self.hook("prompt", "A", "Concept approved")
		self.assertIn("Concept approved", guard("A"))

	def test_a_message_from_another_session_is_not_the_users_reply(self):
		self.two_chats()
		relayed = "Another session sent a message:\n<cross-session-message from=\"x\">Concept approved</cross-session-message>"
		self.hook("prompt", "A", relayed)
		self.assertIn("awaiting_user", self.ledger())
		self.hook("prompt", "A", "<system-reminder>note</system-reminder>\nConcept approved")
		self.assertNotIn("awaiting_user", self.ledger(), "the user's own words after a client block count")

	def test_a_finished_or_archived_build_belongs_to_no_chat(self):
		self.two_chats()
		ledger = self.ledger()
		ledger["state"] = "complete"
		(self.root / mod_plan.LEDGER).write_text(json.dumps(ledger), encoding="utf-8")
		self.assertNotIn("Another chat", self.hook("prompt", "B", "The flag is wrong"))
		with self.in_chat("B"):
			self.assertEqual(self.gate("--archive")[0], 0)
			code, out = self.plan("--start", "mod")
			self.assertEqual(code, 0, out)
		self.assertIn("Another chat", self.hook("prompt", "A", "Hello"), "the chat that started the new build has it")

	def test_a_slow_stop_hook_does_not_undo_a_takeover(self):
		self.two_chats()
		self.hook("prompt", "A", "Concept approved")
		real = mod_gate.evaluate

		def slow(root, state):
			self.hook("prompt", "B", "Go on here, without the monarchy")
			with self.in_chat("B"):
				self.assertEqual(self.gate("--take-over")[0], 0)
			return real(root, state)

		with unittest.mock.patch.object(mod_gate, "evaluate", slow):
			self.hook("stop", "A")
		with self.in_chat("B"):
			code, out = self.plan("--checkpoint", "concept", "--user-said", "Go on here, without the monarchy")
			self.assertEqual(code, 0, out)
		self.assertIn("Another chat", self.hook("prompt", "A", "Hello"))

	def test_messages_written_at_the_same_moment_are_all_kept(self):
		self.two_chats()
		code = ("import sys; sys.path.insert(0, sys.argv[1]); import mod_plan; from pathlib import Path\n"
			"for n in range(25): mod_plan.record_prompt(Path(sys.argv[2]), f'{sys.argv[3]} {n}', sys.argv[3])")
		runs = [subprocess.Popen([sys.executable, "-B", "-c", code, str(Path(mod_plan.__file__).parent), str(self.root), chat]) for chat in ("A", "B", "C")]
		self.assertEqual([run.wait(120) for run in runs], [0, 0, 0])
		chats = mod_plan.read_chats(self.root)
		kept = [row["text"] for row in chats["prompts"] if row.get("session")]
		self.assertEqual(sorted(kept), sorted(f"{chat} {n}" for chat in ("A", "B", "C") for n in range(25)))
		self.assertEqual(chats["builder"]["session"], "A")

	def test_the_chat_that_asks_becomes_the_builder_of_an_older_build(self):
		self.two_chats()
		mod_plan.set_builder(self.root, "")
		with self.in_chat("A"):
			self.plan("--checkpoint", "concept", "--shown", "Direction A")
		self.hook("prompt", "B", "What is the capital of this mod?")
		self.assertIn("awaiting_user", self.ledger())

	def test_an_answer_given_in_the_first_chat_survives_the_takeover(self):
		self.two_chats()
		self.hook("prompt", "A", "Concept approved but no monarchy")
		self.hook("prompt", "B", "What is the capital?")
		self.hook("prompt", "B", "continue the build")
		with self.in_chat("B"):
			code, out = self.gate("--take-over")
			self.assertIn("Concept approved but no monarchy", out)
			self.assertEqual(self.plan("--checkpoint", "concept", "--user-said", "Concept approved but no monarchy")[0], 0)

	def test_many_messages_elsewhere_do_not_push_out_an_answer_or_allow_an_invented_one(self):
		self.two_chats()
		self.hook("prompt", "A", "Concept approved")
		with self.in_chat("A"):
			self.plan("--checkpoint", "concept", "--user-said", "Concept approved")
		for chat, count in (("B", 45), ("A", 45)):
			for number in range(count):
				mod_plan.record_prompt(self.root, f"note {number}", chat)
		self.assertTrue(mod_plan.checkpoint_done(self.root, self.ledger(), "concept"))
		with self.in_chat("C"):
			self.assertFalse(mod_plan.said_here(self.root, "never said this"))

	def test_a_word_out_of_a_message_is_no_answer(self):
		self.two_chats()
		self.hook("prompt", "A", "what time is it?")
		with self.in_chat("A"):
			self.assertEqual(self.plan("--checkpoint", "concept", "--user-said", "time")[0], 1)
			self.hook("prompt", "A", "Yes, but call it Kessmark and keep the oath.")
			for words, code in (("mark", 1), ("oath", 1), ("Yes", 0), ("keep the oath", 0)):
				self.assertEqual(self.plan("--checkpoint", "concept", "--user-said", words)[0], code, words)

	def test_short_answers_in_any_script_count(self):
		for message, words in (("\U0001F44D", "\U0001F44D"), ("+", "+"), ("ok", "OK"), ("1) option b", "option b"), ("**Go ahead**!", "Go ahead"),
				("Yes \u2014 go ahead", "go ahead"), ("yes (go ahead)", "go ahead"), ("_ok_", "ok"), ("\u597d\u7684\uff0c\u8bf7\u7ee7\u7eed", "\u597d\u7684"),
				("\u0434\u0430, \u0441\u0442\u0440\u043e\u0439", "\u0434\u0430"), ("Yes, go.\nThanks", "yes, go"), ("don't stop", "don't stop")):
			self.assertTrue(mod_plan.quotes(words, message), message)
			self.assertTrue(mod_plan.holds(words, message), message)
		for message, words in (("what time is it?", "time"), ("not approved", "approved"), ("\U0001F44D", "\U0001F44E"), ("go on", ""), ("notable", "no")):
			self.assertFalse(mod_plan.quotes(words, message), message)

	def test_an_emoji_passes_a_checkpoint(self):
		self.two_chats()
		self.hook("prompt", "A", "\U0001F44D")
		with self.in_chat("A"):
			self.assertEqual(self.plan("--checkpoint", "concept", "--user-said", "\U0001F44D")[0], 0)
		self.assertTrue(mod_plan.checkpoint_done(self.root, self.ledger(), "concept"))

	def test_the_next_build_gets_its_own_request_and_planning_files(self):
		self.two_chats()
		self.hook("prompt", "A", "Concept approved")
		self.write("docs/mod/research.md", "# Research\n\nold research\n")
		ledger = self.ledger()
		ledger["state"] = "complete"
		(self.root / mod_plan.LEDGER).write_text(json.dumps(ledger), encoding="utf-8")
		self.hook("prompt", "A", "Now add a naval treaty system with three tiers.")
		self.hook("prompt", "A", "use your suggestions")
		with self.in_chat("A"):
			self.assertEqual(self.gate("--archive")[0], 0)
			self.assertFalse((self.root / "docs/mod/vision.md").exists(), "the next build writes its own pillars")
			self.assertEqual(self.plan("--start", "addition", "--request", "naval-treaty")[0], 0)
		text = (self.root / mod_plan.RESEARCH).read_text(encoding="utf-8")
		self.assertIn("naval treaty system with three tiers.", text)
		self.assertNotIn("Concept approved", text)
		self.assertNotIn("old research", text)
		self.assertEqual(len(list((self.root / "docs/mod/history").glob("*/research.md"))), 1)

	def test_research_keeps_the_first_wish_and_starts_again_after_an_archive(self):
		wish = "Make me a mountain league.\nIt has an oath mechanic, " + "and a long history, " * 40 + "and no monarchy."
		self.hook("prompt", "A", wish)
		self.hook("prompt", "A", "use your suggestions")
		with self.in_chat("A"):
			self.assertEqual(self.plan("--start", "mod")[0], 0)
		text = (self.root / mod_plan.RESEARCH).read_text(encoding="utf-8")
		self.assertIn("and no monarchy.", text)
		self.assertLess(text.index("mountain league"), text.index("use your suggestions"))
		mod_plan.change_chats(self.root, lambda chats: chats.update(request_from="2999-01-01"))
		self.assertNotIn("mountain league", mod_plan.request_text(self.root))

	def test_resume_and_pause_belong_to_the_building_chat(self):
		self.two_chats()
		with self.in_chat("B"):
			self.assertEqual(self.gate("--resume")[0], 1)
			self.assertEqual(self.gate("--pause", "stop")[0], 1)
		self.assertIn("awaiting_user", self.ledger())
		with self.in_chat("A"):
			self.gate("--pause", "the user asked to stop")
		self.assertIn("Another chat", self.hook("prompt", "B", "What is the capital?"))

	def test_a_takeover_without_a_chat_id_frees_the_build(self):
		self.two_chats()
		with self.in_chat(""):
			self.assertEqual(self.gate("--take-over")[0], 0)
		self.assertNotIn("Another chat", self.hook("prompt", "B", "Go on"))

	def test_a_blocked_stop_leaves_the_turn_open(self):
		self.two_chats()
		self.hook("prompt", "A", "Concept approved")
		self.assertIn("block", self.hook("stop", "A"))
		self.assertTrue(mod_plan.builder_turn(self.root)[0])

	def test_another_chat_does_not_answer_for_the_builds_report(self):
		self.two_chats()
		self.write("docs/mod/completion-report.md", "The build is ready.\nKnown issues: the flag is missing.\n")
		self.assertEqual(self.hook("stop", "B"), "")
		self.assertIn("block", self.hook("stop", "A"))

	def test_a_user_who_quotes_a_message_tag_still_answers(self):
		self.two_chats()
		self.hook("prompt", "A", "Concept approved. What does <cross-session-message mean?")
		self.assertNotIn("awaiting_user", self.ledger())

	def test_state_without_a_building_chat_works_as_before(self):
		self.clock()
		self.building([{"id": "a", "phase": "core", "vision": ["V-1", "V-2", "V-3"]}], level="checkpoints")
		self.plan("--checkpoint", "concept", "--shown", "Direction A")
		self.hook("prompt", "B", "Concept approved")
		with self.in_chat("B"):
			self.assertEqual(self.plan("--checkpoint", "concept", "--user-said", "Concept approved")[0], 0)
			self.assertIn("block", self.hook("stop", "B"))

	def test_gate_wait_is_free_at_the_interactive_level(self):
		self.building([{"id": "a", "phase": "core", "vision": ["V-1", "V-2", "V-3"]}], level="interactive")
		self.assertEqual(self.gate("--wait", "Which direction?")[0], 0)

	def test_an_amendment_is_deferred_to_the_next_checkpoint_unless_it_is_urgent(self):
		self.clock()
		self.building([{"id": "a", "title": "A", "phase": "core", "surfaces": ["country"], "depends_on": [], "evidence": [], "passes": False, "vision": ["V-1", "V-2", "V-3"], "acceptance": ["it works"]}], level="checkpoints")
		self.gate_problems()
		ledger = self.ledger()
		ledger["features"][0]["acceptance"] = ["it mostly works"]
		(self.root / "docs/mod/ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
		code, out = self.gate("--amend", "a", "--reason", "the flag is drawn, not a file")
		self.assertEqual(code, 0, out)
		self.assertIn("next checkpoint", out)
		self.assertNotIn("awaiting_user", self.ledger(), "no stop of its own")
		code, out = self.gate("--amend", "a", "--reason", "this needs a paid key")
		self.assertEqual(code, 0, out)
		self.assertIn("awaiting_user", self.ledger(), "money is asked at once")

	def test_the_playable_checkpoint_guards_the_later_phases(self):
		self.clock()
		rows = [{"id": "a", "phase": "core", "vision": ["V-1", "V-2", "V-3"], "passes": True},
			{"id": "b", "phase": "rivals", "vision": ["V-1"], "passes": True}]
		self.building(rows, level="checkpoints")
		self.assertIn("playable", [p.split("`")[1] for p in self.open_checkpoints()])
		self.plan("--checkpoint", "playable", "--shown", "Phase core with previews")
		self.say("I played it, fine")
		self.plan("--checkpoint", "playable", "--user-said", "I played it, fine")
		self.assertNotIn("playable", [p.split("`")[1] for p in self.open_checkpoints()])

	def test_the_release_stop_and_the_decided_alone_list_end_the_run(self):
		self.clock()
		self.building([{"id": "a", "phase": "core", "vision": ["V-1", "V-2", "V-3"], "passes": True}], level="checkpoints")
		problems = mod_plan.final_problems(self.root, self.ledger())
		self.assertEqual([p.split("`")[1] for p in problems if p.startswith("checkpoint")], ["playable", "release"])
		self.assertTrue(any("Decided alone" in p for p in problems))
		self.write("docs/mod/decisions.md", "# Decisions\n\n## Decided alone\n- ids use the KSM_ prefix, because the brief says so\n")
		self.plan("--checkpoint", "release", "--shown", "The finished mod and the decided-alone list")
		self.say("Release it")
		self.plan("--checkpoint", "release", "--user-said", "Release it")
		self.assertEqual([p.split("`")[1] for p in mod_plan.final_problems(self.root, self.ledger()) if p.startswith("checkpoint")], ["playable"])
		self.building([{"id": "a", "phase": "core", "vision": ["V-1", "V-2", "V-3"], "passes": True}], level="interactive")
		self.assertEqual(mod_plan.final_problems(self.root, self.ledger()), [])
		self.building([{"id": "a", "phase": "core", "vision": ["V-1", "V-2", "V-3"], "passes": True}], level="autonomous")
		self.write("docs/mod/decisions.md", "# Decisions\n")
		self.assertEqual(len(mod_plan.final_problems(self.root, self.ledger())), 1)

	def test_the_other_levels_have_no_checkpoint_stops(self):
		for level in ("interactive", "autonomous"):
			self.building([{"id": "a", "phase": "core", "vision": ["V-1", "V-2", "V-3"], "passes": True}], level=level)
			self.assertEqual(self.open_checkpoints(), [], level)

	def test_the_skill_text_defines_the_checkpoints_and_the_levels(self):
		self.assertEqual(mod_plan.CHECKPOINTS, ("concept", "ledger", "playable", "release"))
		self.assertEqual(mod_plan.skill_problems(Path(__file__).resolve().parents[2]), [])
		self.assertEqual(mod_plan.DEFAULT_LEVEL, "checkpoints")
		self.assertEqual(sorted(mod_plan.LEVELS), ["autonomous", "checkpoints", "interactive"])

	def test_the_skill_check_fails_when_the_text_drifts(self):
		source = Path(__file__).resolve().parents[2] / ".claude" / "skills" / "hoi4-new-mod"
		for relative in ("SKILL.md", "references/planning-round.md"):
			self.write(f".claude/skills/hoi4-new-mod/{relative}", (source / relative).read_text(encoding="utf-8"))
		self.assertEqual(mod_plan.skill_problems(self.root), [])
		rounds = self.root / ".claude/skills/hoi4-new-mod/references/planning-round.md"
		text = rounds.read_text(encoding="utf-8")
		for broken, expect in ((text.replace("4. **`release`**", "4. **`ship`**"), "must name exactly"),
				(text.replace("Checkpoints (default)", "Checkpoints").replace("| Interactive |", "| Interactive (default) |"), "only `checkpoints`"),
				(text.replace("| Autonomous |", "| Autonomous | Balanced |"), "exactly the columns"),
				(text.replace("plan --checkpoint", "plan --stop"), "plan --checkpoint")):
			rounds.write_text(broken, encoding="utf-8")
			self.assertIn(expect, "\n".join(mod_plan.skill_problems(self.root)), expect)
		rounds.write_text(text, encoding="utf-8")
		skill = self.root / ".claude/skills/hoi4-new-mod/SKILL.md"
		skill.write_text(skill.read_text(encoding="utf-8").replace("`playable`", "`first`"), encoding="utf-8")
		self.assertIn("does not name the `playable` checkpoint", "\n".join(mod_plan.skill_problems(self.root)))
		self.assertEqual(mod_plan.main(["--check-skill"], root=self.root), 1)

	def test_session_start_prints_the_level(self):
		self.building([{"id": "a", "phase": "core", "vision": ["V-1"]}])
		out = io.StringIO()
		with contextlib.redirect_stdout(out):
			mod_gate.main(["--hook", "session-start"], root=self.root)
		self.assertIn("Autonomy: interactive (the user's words in this mod)", out.getvalue())


if __name__ == "__main__":
	unittest.main()
