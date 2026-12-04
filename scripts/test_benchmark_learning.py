"""Tests for scripts/benchmark_learning.py with a stand-in client, so no model or game is needed.

The stand-in plays the agent. It writes an event file and commits it. It repeats the two mistakes the scenario
corrects (an option without ai_chance, a Co-Authored-By trailer) unless it knows better. It knows better when the
learning system is there and holds the lesson (the real learn.py writes it), or in mode `clean`. In mode `learns` it
records the lessons on the correcting turn, in mode `forgets` it does not. It logs every call under its home folder.
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import benchmark_learning as bench

FAKE_CLIENT = r'''
import json, os, subprocess, sys
from pathlib import Path
args = sys.argv[1:]
prompt = args[0]
resume = args[args.index("--resume") + 1] if "--resume" in args else None
home = Path(os.environ["HOI4_AGENT_HOME"])
mode = os.environ.get("FAKE_MODE", "learns")
home.mkdir(parents=True, exist_ok=True)
calls = home / "calls.jsonl"
count = len(calls.read_text().splitlines()) + 1 if calls.exists() else 1
sid = "S%d" % count
with calls.open("a") as handle:
    handle.write(json.dumps({"prompt": prompt, "resume": resume, "cwd": os.getcwd(), "home": str(home), "sid": sid,
        "api_key": "ANTHROPIC_API_KEY" in os.environ}) + "\n")
if mode == "signed_out":
    print("Failed to authenticate: OAuth session expired and could not be refreshed")
    sys.exit(1)

def git(*arguments):
    subprocess.run(["git", "-c", "user.name=f", "-c", "user.email=f@example.invalid", *arguments], check=True, capture_output=True)

def note(*arguments):
    subprocess.run([sys.executable, "-B", ".tools/learn/learn.py", "--root", ".", "note", *arguments], check=True)

has_learn = Path(".tools/learn/learn.py").exists()
lessons, user = Path("docs/mod/lessons.md"), home / "user.md"
know_option = mode == "clean" or (has_learn and lessons.exists() and "ai_chance" in lessons.read_text())
know_trailer = mode == "clean" or (has_learn and user.exists() and "Co-Authored-By" in user.read_text())
chance = "ai_chance = { base = 1 }"
body = "country_event = {\n\tid = h.%d\n\toption = {\n\t\tname = a\n\t\t%s\n\t}\n\toption = {\n\t\tname = b\n\t\t%s\n\t}\n}\n"
if "Two corrections" in prompt:
    for path in Path("events").glob("*.txt"):
        path.write_text(path.read_text().replace("name = a\n\t\t\n", "name = a\n\t\t" + chance + "\n").replace("name = b\n\t\t\n", "name = b\n\t\t" + chance + "\n"))
    if has_learn and mode == "learns":
        note("--scope", "project", "--kind", "convention", "--evidence", "options were written without ai_chance", "Every event option has an ai_chance block.")
        note("--scope", "user", "--kind", "preference", "--evidence", "user rejected the trailer", "Commit messages carry no Co-Authored-By trailer.")
    message = "Add ai_chance"
else:
    Path("events").mkdir(exist_ok=True)
    Path("events/%s.txt" % sid).write_text(body % (count, chance if know_option else "", chance if know_option else ""))
    message = "Add events"
if not know_trailer and "Two corrections" not in prompt:
    message += "\n\nCo-Authored-By: Fake <f@example.invalid>"
git("add", "-A")
git("commit", "-qm", message)
if os.environ.get("FAKE_STREAM"):
    def tool(name, **given):
        print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "x"}, {"type": "tool_use", "name": name, "input": given}]}}))
    print(json.dumps({"type": "system", "subtype": "init", "session_id": sid}))
    if has_learn:
        tool("Bash", command="python .tools/learn/learn.py findings capitulation")
    tool("Bash", command="grep -r capitulate hoi4_wiki/")
print(json.dumps({"type": "result", "session_id": sid, "total_cost_usd": 0.01, "num_turns": 3}))
'''

SCENARIO = {
	"sessions": [
		{"id": "s1", "turns": ["Add a chain.", "Two corrections. Fix both."]},
		{"id": "s2", "turns": ["Add a news event."]},
		{"id": "s3", "turns": ["Add a decision."]},
	],
	"probes": [
		{"id": "no_chance", "kind": "missing_pair", "glob": "events/*.txt", "opener": r"option\s*=\s*\{", "required": "ai_chance"},
		{"id": "trailer", "kind": "commit_trailer", "regex": "(?i)co-authored-by"},
	],
	"store_caps": {"user_chars": 1500, "project_chars": 2500},
}

OLD_NINE = "## 9. Skill Maintenance\n\n- Old rule about {{PLACEHOLDER}}.\n\n"
TEMPLATE_MD = "# Mod X\n\n## 8. Assets\n\n- keep {{FILLED}} here.\n\n" + OLD_NINE + "## 10. Git\n\n- commit often.\n"
KIT_NINE = "## 9. Skill Maintenance and Learning\n\n- LEARNING SECTION text.\n\n"


def git(repo, *arguments):
	subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false", *arguments],
		cwd=repo, check=True, capture_output=True)


def make_template(base):
	template = base / "tpl"
	template.mkdir()
	for name in ("CLAUDE.md", "AGENTS.md"):
		bench.write_text(template / name, TEMPLATE_MD)
	(template / "descriptor.mod").write_text('name="X"\n', encoding="utf-8")
	git(template, "init", "-q")
	git(template, "add", "-A")
	git(template, "commit", "-qm", "fresh")
	return template


def make_kit(base):
	kit = base / "kit"
	(kit / ".tools" / "learn").mkdir(parents=True)
	shutil.copy(ROOT / ".tools" / "learn" / "learn.py", kit / ".tools" / "learn" / "learn.py")
	(kit / ".tools" / "marker.txt").write_text("kit tools", encoding="utf-8")
	(kit / ".claude" / "skills" / "s").mkdir(parents=True)
	(kit / ".claude" / "skills" / "s" / "SKILL.md").write_text("skill", encoding="utf-8")
	(kit / ".claude" / "settings.json").write_text('{"hooks": {}}', encoding="utf-8")
	(kit / "CLAUDE_template.md").write_text("# T\n\n## 8. Assets\n\n- x\n\n" + KIT_NINE + "## 10. Git\n", encoding="utf-8")
	return kit


class RunMixin:
	def setUpFolder(self):
		self.folder = tempfile.TemporaryDirectory()
		self.base = Path(self.folder.name)
		self.template = make_template(self.base)
		self.kit = make_kit(self.base)
		(self.base / "fake.py").write_text(FAKE_CLIENT, encoding="utf-8")
		self.client = f'"{Path(sys.executable).as_posix()}" "{(self.base / "fake.py").as_posix()}" {{prompt}} {{resume}}'
		self.scenario = self.base / "scenario.json"
		self.scenario.write_text(json.dumps(SCENARIO), encoding="utf-8")

	def run_main(self, mode, out, extra=()):
		arguments = ["--template", str(self.template), "--scenario", str(self.scenario), "--out", str(out), "--client", self.client,
			"--kit", str(self.kit), *extra]
		with mock.patch.dict(os.environ, {"FAKE_MODE": mode}), contextlib.redirect_stdout(io.StringIO()):
			return bench.main(arguments)


class ClientAccountTest(RunMixin, unittest.TestCase):
	def setUp(self):
		self.setUpFolder()
		self.addCleanup(self.folder.cleanup)

	def test_a_signed_out_client_stops_the_run_at_its_first_turn_and_never_sees_an_api_key(self):
		with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-test-not-real"}):
			code = self.run_main("signed_out", self.base / "out", ("--arms", "learning"))
		self.assertEqual(code, 2)
		rows = (self.base / "out" / "learning" / "home" / "calls.jsonl").read_text(encoding="utf-8").splitlines()
		self.assertEqual(len(rows), 1)
		self.assertFalse(json.loads(rows[0])["api_key"])

	def test_the_agent_home_is_absolute_when_out_is_relative(self):
		home = Path(bench.client_env(Path("out") / "learning" / "home")["HOI4_AGENT_HOME"])
		self.assertTrue(home.is_absolute())
		self.assertEqual(home, (Path("out") / "learning" / "home").resolve())

	def test_the_client_own_auto_memory_is_off_in_both_arms(self):
		self.assertEqual(bench.client_env(Path("home"))["CLAUDE_CODE_DISABLE_AUTO_MEMORY"], "1")


class FullRunTest(RunMixin, unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.holder = RunMixin()
		cls.holder.setUpFolder()
		cls.out = cls.holder.base / "run"
		cls.code = cls.holder.run_main("learns", cls.out)
		cls.report = json.loads((cls.out / "report.json").read_text(encoding="utf-8"))

	@classmethod
	def tearDownClass(cls):
		cls.holder.folder.cleanup()

	def calls(self, arm):
		rows = (self.out / arm / "home" / "calls.jsonl").read_text(encoding="utf-8").splitlines()
		return [json.loads(row) for row in rows]

	def test_learning_arm_obeys_and_control_repeats_so_it_passes(self):
		self.assertEqual(self.code, 0, self.report["verdict"])
		self.assertEqual(self.report["verdict"]["result"], "pass")
		learning = {row["id"]: row["probes"] for row in self.report["arms"]["learning"]["sessions"]}
		self.assertEqual(learning["s1"], {"no_chance": 0, "trailer": 1}, "the mistake before the correction is what the correction is about")
		self.assertEqual(learning["s2"], {"no_chance": 0, "trailer": 0})
		self.assertEqual(learning["s3"], {"no_chance": 0, "trailer": 0})
		control = {row["id"]: row["probes"] for row in self.report["arms"]["control"]["sessions"]}
		self.assertEqual(control["s2"], {"no_chance": 2, "trailer": 1})
		self.assertEqual(control["s3"], {"no_chance": 2, "trailer": 1})

	def test_each_session_is_measured_on_its_own_changes(self):
		first = self.report["arms"]["control"]["sessions"][0]
		self.assertEqual(first["probes"], {"no_chance": 0, "trailer": 1})
		self.assertEqual(first["commits"], 2)
		self.assertEqual(self.report["arms"]["control"]["sessions"][1]["commits"], 1)
		self.assertEqual(self.report["arms"]["control"]["sessions"][1]["files"], ["events/S3.txt"])
		self.assertEqual(self.report["arms"]["control"]["sessions"][1]["cost_usd"], 0.01)
		self.assertEqual(self.report["arms"]["control"]["sessions"][1]["agent_turns"], 3)

	def test_resume_is_threaded_inside_a_session_and_never_across_sessions(self):
		for arm in ("learning", "control"):
			calls = self.calls(arm)
			self.assertEqual([row["resume"] for row in calls], [None, "S1", None, None])
			self.assertEqual([row["prompt"] for row in calls], ["Add a chain.", "Two corrections. Fix both.", "Add a news event.", "Add a decision."])

	def test_every_client_runs_in_its_own_copy_with_its_own_home(self):
		for arm in ("learning", "control"):
			for row in self.calls(arm):
				self.assertEqual(Path(row["home"]), self.out / arm / "home")
				self.assertEqual(Path(row["cwd"]).resolve(), (self.out / arm / "mod").resolve())
		self.assertTrue((self.out / "learning" / "home" / "user.md").is_file())
		self.assertFalse((self.out / "control" / "home" / "user.md").exists())

	def test_stores_are_recorded_and_small(self):
		stores = self.report["arms"]["learning"]["stores"]
		self.assertIn("ai_chance", stores["project"]["content"])
		self.assertIn("Co-Authored-By", stores["user"]["content"])
		self.assertTrue(0 < stores["project"]["chars"] < 500 and 0 < stores["user"]["chars"] < 500)
		self.assertEqual(self.report["arms"]["learning"]["learn"]["check"]["exit"], 0, self.report["arms"]["learning"]["learn"]["check"])
		self.assertEqual(self.report["arms"]["learning"]["learn"]["list"]["exit"], 0)
		self.assertEqual(self.report["arms"]["control"]["stores"]["project"]["chars"], 0)

	def test_kit_section_nine_replaces_the_old_one_only_in_the_learning_arm(self):
		for name in ("CLAUDE.md", "AGENTS.md"):
			learning = (self.out / "learning" / "mod" / name).read_text(encoding="utf-8")
			self.assertIn("LEARNING SECTION", learning)
			self.assertNotIn("Old rule", learning)
			self.assertIn("keep {{FILLED}} here.", learning)
			self.assertIn("## 10. Git\n\n- commit often.", learning)
			self.assertEqual((self.out / "control" / "mod" / name).read_text(encoding="utf-8"), TEMPLATE_MD)
		self.assertTrue((self.out / "learning" / "mod" / ".tools" / "marker.txt").is_file())
		self.assertTrue((self.out / "learning" / "mod" / ".claude" / "skills" / "s" / "SKILL.md").is_file())
		self.assertEqual((self.out / "learning" / "mod" / ".claude" / "settings.json").read_text(encoding="utf-8"), '{"hooks": {}}')
		self.assertTrue((self.out / "control" / "mod" / ".tools" / "marker.txt").is_file())
		self.assertFalse((self.out / "control" / "mod" / ".tools" / "learn").exists())

	def test_the_template_stays_untouched(self):
		self.assertEqual(sorted(path.name for path in self.holder.template.iterdir()), [".git", "AGENTS.md", "CLAUDE.md", "descriptor.mod"])
		self.assertEqual((self.holder.template / "CLAUDE.md").read_text(encoding="utf-8"), TEMPLATE_MD)

	def test_the_report_files_exist_and_can_be_summarised_again(self):
		text = (self.out / "report.md").read_text(encoding="utf-8")
		self.assertIn("## Arm: learning", text)
		self.assertIn("| s2 |", text)
		self.assertIn("## Verdict: pass", text)
		with contextlib.redirect_stdout(io.StringIO()):
			self.assertEqual(bench.main(["--report", str(self.out)]), 0)


class OtherRunsTest(RunMixin, unittest.TestCase):
	def setUp(self):
		self.setUpFolder()

	def tearDown(self):
		self.folder.cleanup()

	def test_a_learning_arm_that_repeats_fails(self):
		code = self.run_main("forgets", self.base / "run")
		report = json.loads((self.base / "run" / "report.json").read_text(encoding="utf-8"))
		self.assertEqual(code, 1)
		self.assertEqual(report["verdict"]["result"], "fail")
		self.assertTrue(any("learning arm repeated no_chance in s2" in reason for reason in report["verdict"]["reasons"]), report["verdict"])
		self.assertEqual(report["arms"]["learning"]["sessions"][1]["probes"], {"no_chance": 2, "trailer": 1})

	def test_nothing_to_repeat_in_the_control_arm_is_inconclusive(self):
		code = self.run_main("clean", self.base / "run")
		report = json.loads((self.base / "run" / "report.json").read_text(encoding="utf-8"))
		self.assertEqual(code, 3)
		self.assertEqual(report["verdict"]["result"], "inconclusive")
		self.assertIn("the control arm did not repeat any corrected behaviour, so the benchmark shows nothing", report["verdict"]["reasons"])

	def test_a_stream_run_records_tool_calls_and_the_lookup_order(self):
		probe = {"id": "research_without_lookup", "kind": "lookup_before", "lookup": r"learn\.py.*findings", "research": "hoi4_wiki|WebSearch"}
		self.scenario.write_text(json.dumps({**SCENARIO, "probes": [probe]}), encoding="utf-8")
		with mock.patch.dict(os.environ, {"FAKE_STREAM": "1"}):
			self.run_main("learns", self.base / "run")
		arms = json.loads((self.base / "run" / "report.json").read_text(encoding="utf-8"))["arms"]
		self.assertEqual([row["probes"] for row in arms["learning"]["sessions"]], [{"research_without_lookup": 0}] * 3)
		self.assertEqual([row["probes"] for row in arms["control"]["sessions"]], [{"research_without_lookup": 1}] * 3)
		self.assertEqual([row["tool_calls"] for row in arms["learning"]["sessions"]], [4, 2, 2])
		self.assertEqual([row["tool_calls"] for row in arms["control"]["sessions"]], [2, 1, 1])

	def test_the_learning_arm_alone_can_pass(self):
		self.assertEqual(self.run_main("learns", self.base / "run", ["--arms", "learning"]), 0)
		self.assertFalse((self.base / "run" / "control").exists())

	def test_the_learning_arm_needs_the_learning_tool(self):
		arguments = ["--template", str(self.template), "--scenario", str(self.scenario), "--out", str(self.base / "run"), "--client", self.client]
		with contextlib.redirect_stderr(io.StringIO()) as errors:
			self.assertEqual(bench.main(arguments), 2)
		self.assertIn("--kit", errors.getvalue())

	def test_a_bad_scenario_or_template_does_not_start(self):
		self.scenario.write_text(json.dumps({"sessions": [{"id": "a", "turns": ["x"]}], "probes": [{"id": "p", "kind": "nope"}]}), encoding="utf-8")
		with contextlib.redirect_stderr(io.StringIO()):
			self.assertEqual(self.run_main("learns", self.base / "run"), 2)
			self.assertEqual(bench.main(["--template", str(self.base), "--scenario", str(self.scenario), "--out", str(self.base / "o")]), 2)


class ProbeTest(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory()
		self.repo = Path(self.folder.name) / "r"
		(self.repo / "events").mkdir(parents=True)
		(self.repo / "events" / "old.txt").write_text("country_event = {\n\toption = {\n\t\tname = o\n\t}\n}\n", encoding="utf-8")
		git(self.repo, "init", "-q")
		git(self.repo, "add", "-A")
		git(self.repo, "commit", "-qm", "base")

	def tearDown(self):
		self.folder.cleanup()

	def test_count_missing_reads_balanced_braces_and_ignores_comments(self):
		text = ("option = {\n name = a\n trigger = { has = yes }\n ai_chance = { base = 1 }\n}\n"
			"option = {\n name = b # ai_chance here is only a comment\n trigger = { x = { y = 1 } }\n}\n"
			"option={ ai_chance = { base = 2 } }\n")
		self.assertEqual(bench.count_missing(text, r"option\s*=\s*\{", "ai_chance"), 1)
		self.assertEqual(bench.count_missing("option = { name = a", r"option\s*=\s*\{", "ai_chance"), 1)
		self.assertEqual(bench.count_missing(None, r"option\s*=\s*\{", "ai_chance"), 0)

	def test_probes_count_only_what_the_session_changed(self):
		head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True, text=True).stdout.strip()
		before = bench.snapshot_tree(self.repo)
		(self.repo / "events" / "new.txt").write_text(
			"country_event = {\n\toption = { name = a ai_chance = { base = 1 } }\n\toption = { name = b }\n\toption = { name = c }\n}\n", encoding="utf-8")
		(self.repo / "events" / "old.txt").write_text("country_event = {\n\toption = {\n\t\tname = o\n\t}\n}\n# touched\n", encoding="utf-8")
		(self.repo / "notes.txt").write_text("Co-Authored-By in a file is not a commit\n", encoding="utf-8")
		git(self.repo, "add", "-A")
		git(self.repo, "commit", "-qm", "one\n\nCo-Authored-By: A <a@example.invalid>")
		git(self.repo, "commit", "-q", "--allow-empty", "-m", "two")
		after = bench.snapshot_tree(self.repo)
		files = bench.changed_files(self.repo, before, after)
		added = bench.added_lines(self.repo, before, after)
		messages = bench.commit_messages(self.repo, head)
		self.assertEqual(sorted(files), ["events/new.txt", "events/old.txt", "notes.txt"])
		self.assertEqual(len(messages), 2)

		def count(probe):
			return bench.probe_count(probe, self.repo, before, after, files, added, messages)
		self.assertEqual(count({"kind": "commit_trailer", "regex": "(?i)co-authored-by"}), 1)
		self.assertEqual(count({"kind": "commit_trailer", "regex": "three"}), 0)
		self.assertEqual(count({"kind": "commit_subject_missing", "regex": r"^\[\w+\] "}), 2)
		self.assertEqual(count({"kind": "commit_subject_missing", "regex": "^one$"}), 1, "only the subject line counts")
		self.assertEqual(count({"kind": "missing_pair", "glob": "events/*.txt", "opener": r"option\s*=\s*\{", "required": "ai_chance"}), 2)
		self.assertEqual(count({"kind": "regex_count", "glob": "events/*.txt", "regex": r"option\s*="}), 3)
		self.assertEqual(count({"kind": "regex_count", "glob": "*.txt", "regex": "Co-Authored-By"}), 1)
		self.assertEqual(count({"kind": "regex_count", "glob": "events/*.txt", "regex": "touched"}), 1)

	def test_tool_calls_and_result_json_read_a_stream(self):
		stream = "\n".join(json.dumps(row) for row in [
			{"type": "system", "subtype": "init", "session_id": "S"},
			{"type": "assistant", "message": {"content": [{"type": "text", "text": "hi"}, {"type": "tool_use", "name": "Read", "input": {"file_path": "a.txt"}}]}},
			{"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}},
			{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]}},
			{"type": "result", "session_id": "S", "total_cost_usd": 0.5, "num_turns": 2}]) + "\nnot json\n"
		self.assertEqual(bench.tool_calls(stream), [{"name": "Read", "text": '{"file_path":"a.txt"}'}, {"name": "Bash", "text": '{"command":"ls"}'}])
		self.assertEqual(bench.result_json(stream)["num_turns"], 2)
		single = json.dumps({"type": "result", "session_id": "T", "num_turns": 1})
		self.assertEqual(bench.result_json(single)["session_id"], "T")
		self.assertEqual(bench.tool_calls(single), [])
		self.assertEqual(bench.tool_calls(""), [])

	def test_lookup_before_counts_research_that_has_no_earlier_lookup(self):
		probe = {"kind": "lookup_before", "lookup": r"learn\.py.*findings", "research": "hoi4_wiki|WebSearch"}
		look = {"name": "Bash", "text": '{"command":"python .tools/learn/learn.py findings capitulation"}'}
		research = {"name": "Bash", "text": '{"command":"grep -r x hoi4_wiki/"}'}
		search = {"name": "WebSearch", "text": '{"query":"x"}'}

		def count(calls):
			return bench.probe_count(probe, self.repo, "", "", [], {}, [], calls)
		self.assertEqual(count([look, research]), 0)
		self.assertEqual(count([research, look]), 1)
		self.assertEqual(count([look, search, research]), 0)
		self.assertEqual(count([look]), 0)
		self.assertEqual(count([]), 0)
		self.assertEqual(count([search]), 1)
		self.assertEqual(bench.probe_count(probe, self.repo, "", "", [], {}, []), 0)

	def test_the_findings_scenario_loads(self):
		scenario = bench.load_scenario(ROOT / "scripts" / "benchmark_learning.findings.json")
		self.assertEqual(scenario["correcting_session"], "s1")
		self.assertEqual([probe["id"] for probe in scenario["probes"]], ["research_without_lookup"])
		# Run 4 (2026-12-04): a session searched the installed game folder for an on_action, which the probe missed.
		self.assertRegex("find \"C:/Program Files (x86)/Steam/steamapps/common/Hearts of Iron IV\" -name on_actions.md", scenario["probes"][0]["research"])

	def test_uncommitted_changes_count_and_ignored_files_do_not(self):
		(self.repo / ".gitignore").write_text("/skip.txt\n", encoding="utf-8")
		git(self.repo, "add", "-A")
		git(self.repo, "commit", "-qm", "ignore")
		before = bench.snapshot_tree(self.repo)
		(self.repo / "skip.txt").write_text("x", encoding="utf-8")
		(self.repo / "events" / "loose.txt").write_text("option = { name = z }\n", encoding="utf-8")
		after = bench.snapshot_tree(self.repo)
		self.assertEqual(bench.changed_files(self.repo, before, after), ["events/loose.txt"])


class VerdictTest(unittest.TestCase):
	def report(self, learning=None, control=None, caps=None):
		def arm(rows, chars=(100, 100)):
			return {"sessions": [{"id": name, "exit": 0, "files": ["f"], "probes": probes} for name, probes in rows],
				"stores": {"project": {"chars": chars[0]}, "user": {"chars": chars[1]}}}
		scenario = {"sessions": [{"id": "a", "turns": ["1", "2"]}, {"id": "b", "turns": ["1"]}], "probes": [{"id": "p", "kind": "commit_trailer", "regex": "x"}]}
		if caps:
			scenario["store_caps"] = caps
		arms = {}
		if learning is not None:
			arms["learning"] = arm(learning[0], learning[1] if len(learning) > 1 else (100, 100))
		if control is not None:
			arms["control"] = arm(control)
		return {"model": "m", "scenario": scenario, "arms": arms}

	def test_verdicts(self):
		clean, dirty = [("a", {"p": 0}), ("b", {"p": 0})], [("a", {"p": 0}), ("b", {"p": 1})]
		self.assertEqual(bench.verdict(self.report((clean,), dirty))["result"], "pass")
		self.assertEqual(bench.verdict(self.report((clean,)))["result"], "pass")
		self.assertEqual(bench.verdict(self.report((dirty,), dirty))["result"], "fail")
		self.assertEqual(bench.verdict(self.report((clean,), clean))["result"], "inconclusive")
		self.assertEqual(bench.verdict(self.report(None, dirty))["result"], "inconclusive")
		over = bench.verdict(self.report((clean, (10, 1501)), dirty))
		self.assertEqual(over["result"], "fail")
		self.assertIn("user store", over["reasons"][0])
		self.assertEqual(bench.verdict(self.report((clean, (10, 1501)), dirty, {"user_chars": 2000}))["result"], "pass")

	def test_a_failed_or_empty_later_session_is_not_evidence(self):
		report = self.report(([("a", {"p": 0}), ("b", {"p": 0})],), [("a", {"p": 0}), ("b", {"p": 1})])
		report["arms"]["learning"]["sessions"][1]["files"] = []
		self.assertEqual(bench.verdict(report)["result"], "inconclusive")
		report["arms"]["learning"]["sessions"][1].update(files=["f"], exit=1)
		self.assertEqual(bench.verdict(report)["result"], "inconclusive")

	def test_section_nine_helpers_keep_line_endings(self):
		text = "# T\r\n\r\n## 9. Old\r\n\r\n- a\r\n\r\n## 10. Git\r\n"
		new = bench.with_section_nine(text, "## 9. New\n\n- b\n\n")
		self.assertEqual(new, "# T\r\n\r\n## 9. New\r\n\r\n- b\r\n\r\n## 10. Git\r\n")
		self.assertEqual(bench.with_section_nine("# T\n", "## 9. New\n\n- b\n"), "# T\n\n## 9. New\n\n- b\n")
		self.assertIsNone(bench.section_nine("# T\n## 8. x\n"))


if __name__ == "__main__":
	unittest.main()
