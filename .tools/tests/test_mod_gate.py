"""Tests for the mod ledger and completion gate (`.tools/audits/mod_gate.py`, `check.py gate`).

Each test builds a small mod in a temporary Git repository with a stand-in `check.py` whose exit code the test
chooses, so the gate's own rules are tested without the game or the real checks.
"""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "audits"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # lib, for the doctor item

import mod_gate

FAKE_CHECK = """import json, os, sys
from pathlib import Path
root = Path(__file__).resolve().parents[1]
log = root / ".tmp" / "check_calls.txt"
log.parent.mkdir(parents=True, exist_ok=True)
with log.open("a", encoding="utf-8") as handle:
	handle.write(" ".join(sys.argv[1:]) + "\\n")
code = int((root / ".tmp" / "check_exit.txt").read_text()) if (root / ".tmp" / "check_exit.txt").exists() else 0
if code == 1:
	print("events/x.txt:3: error SCRIPT-GE uses >=")
raise SystemExit(code)
"""


def feature(identifier, passes=False, **extra):
	row = {"id": identifier, "title": identifier.title(), "phase": "core", "surfaces": ["country"], "depends_on": [], "acceptance": ["it works"], "evidence": [], "passes": passes}
	row.update(extra)
	return row


class GateTest(unittest.TestCase):
	def setUp(self):
		chat = unittest.mock.patch.dict("os.environ", {"CLAUDE_CODE_SESSION_ID": ""})  # the chat that runs the tests is not part of them
		chat.start()
		self.addCleanup(chat.stop)
		self.folder = tempfile.TemporaryDirectory()
		self.root = Path(self.folder.name)
		(self.root / ".tools").mkdir()
		(self.root / ".tools" / "check.py").write_text(FAKE_CHECK, encoding="utf-8")
		(self.root / ".gitignore").write_text("/.tmp/\n", encoding="utf-8")
		subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
		subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "add", "-A"], cwd=self.root, check=True)
		subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "init"], cwd=self.root, check=True)

	def tearDown(self):
		self.folder.cleanup()

	def write(self, relative, text):
		path = self.root / relative
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(text, encoding="utf-8")

	def ledger(self, features, state="building", **extra):
		data = {"schema": mod_gate.SCHEMA, "mod": "Test", "state": state, "scope": {"phases": [{"id": "core"}, {"id": "expansion"}], "surfaces": ["country"]}, "features": features, "live_testing": {"run": "no"}, "planning": {"tier": "legacy"}}
		data.update(extra)
		self.write("docs/mod/ledger.json", json.dumps(data))

	def set_check_exit(self, code):
		self.write(".tmp/check_exit.txt", str(code))

	def problems(self):
		return mod_gate.evaluate(self.root, {}).problems

	def run_main(self, *argv, stdin=""):
		out = io.StringIO()
		old_stdin = sys.stdin
		sys.stdin = io.StringIO(stdin)
		try:
			with contextlib.redirect_stdout(out):
				code = mod_gate.main(list(argv), root=self.root)
		finally:
			sys.stdin = old_stdin
		return code, out.getvalue()

	def stop(self, session="s1"):
		code, out = self.run_main("--hook", "stop", stdin=json.dumps({"session_id": session, "stop_hook_active": False}))
		self.assertEqual(code, 0)
		return json.loads(out) if out.strip() else {}

	def test_the_chat_may_rest_while_its_helpers_work(self):
		self.ledger([{"id": "tree", "title": "Tree", "phase": "core", "surfaces": ["country"], "passes": False}])
		helper = lambda name, kind="subagent": {"id": name, "type": kind, "status": "running", "description": "x"}
		self.assertIn("1 helper(s) are still working", self.stop_with({"background_tasks": [helper("a")]})["reason"], "one reminder")
		self.assertEqual(self.stop_with({"background_tasks": [helper("a")], "stop_hook_active": True}), {}, "then it rests")
		self.assertIn("2 helper(s)", self.stop_with({"background_tasks": [helper("a"), helper("b")]})["reason"], "a new helper, a new reminder")
		self.assertEqual(self.stop_with({"background_tasks": [helper("b")]}), {}, "one of them has reported")
		self.assertIn("not finished", self.stop_with({"background_tasks": [helper("s", "shell")]})["reason"], "a server in the background is no helper")
		self.assertIn("not finished", self.stop_with({"background_tasks": []})["reason"], "nobody works any more, so the build goes on")

	def test_the_chat_hears_which_features_nobody_builds(self):
		row = lambda name, path, *needs, **more: {"id": name, "title": name, "phase": "core", "surfaces": ["country"], "passes": False,
			"depends_on": list(needs), "checks": [{"kind": "exists", "path": path}], **more}
		self.ledger([row("style", "gfx/flags/ISL*.tga", surfaces=["art"], blocker={"needs": "credential", "reason": "signed out"}), row("land", "history/states/*.txt"),
			row("tree", "common/national_focus/isl_*.txt", "land", "style"), row("decisions", "common/decisions/isl_*.txt", "tree"),
			row("ai", "common/ai_strategy/isl_*.txt", "land"), row("news", "events/isl_news*.txt", "ai")])
		self.write("history/states/900-Isle.txt", "state = {}\n")
		task = {"background_tasks": [{"id": "a", "type": "subagent", "status": "running", "description": "x"}]}
		self.assertIn("nobody builds these yet: `tree`, `ai`.", self.stop_with(task)["reason"], "the land stands, the pictures can wait")
		self.assertEqual(self.stop_with(task), {}, "said once")
		self.write("common/national_focus/isl_tree.txt", "focus_tree = {}\n")
		self.assertIn("`decisions`, `ai`", self.stop_with(task)["reason"], "the tree has begun, so the decisions can start")

	def test_no_ledger_is_silent(self):
		self.assertEqual(self.stop(), {})
		self.assertEqual(self.run_main("--hook", "session-start")[1], "")
		self.assertEqual(self.run_main()[0], 0)

	def test_session_start_warns_when_registered_agent_tools_is_not_installed(self):
		mcp = {"mcpServers": {"hoi4_agent_tools": {"command": "hoi4-agent-tools-not-installed-anywhere"}}}
		(self.root / ".mcp.json").write_text(json.dumps(mcp), encoding="utf-8")
		out = self.run_main("--hook", "session-start")[1]
		self.assertIn("HOI4 Agent Tools is registered in .mcp.json but `hoi4-agent-tools-not-installed-anywhere` is not installed", out)
		mcp["mcpServers"]["hoi4_agent_tools"]["command"] = sys.executable
		(self.root / ".mcp.json").write_text(json.dumps(mcp), encoding="utf-8")
		self.assertEqual(self.run_main("--hook", "session-start")[1], "", "an installed command stays silent")

	def transcript(self, *rows):
		path = self.root / "transcript.jsonl"
		path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
		return str(path)

	# The shape Claude Code 2.1.288 writes when a server misses MCP_TIMEOUT.
	FAILED = {"type": "attachment", "attachment": {"type": "deferred_tools_delta", "addedNames": ["Read"], "failedMcpServers": [
		{"name": "hoi4_agent_tools", "errorCode": "CONNECT_TIMEOUT", "error": "MCP server hoi4_agent_tools connection timed out after 300ms"}]}}

	@staticmethod
	def said(text):
		return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}

	def test_prompt_hook_says_when_agent_tools_failed_to_connect(self):
		path = self.transcript(self.FAILED)
		out = self.run_main("--hook", "prompt", stdin=json.dumps({"prompt": "Add an event", "transcript_path": path}))[1]
		self.assertIn("HOI4 Agent Tools is not connected this session (MCP server hoi4_agent_tools connection timed out after 300ms)", out)
		reconnected = {"type": "attachment", "attachment": {"type": "deferred_tools_delta", "failedMcpServers": [],
			"addedNames": ["mcp__hoi4_agent_tools__hoi4_script_validate"]}}
		path = self.transcript(self.FAILED, reconnected)
		out = self.run_main("--hook", "prompt", stdin=json.dumps({"prompt": "Add an event", "transcript_path": path}))[1]
		self.assertNotIn("not connected", out)

	def test_stop_hook_blocks_an_answer_that_hides_missing_agent_tools_once(self):
		hiding = self.transcript(self.FAILED, self.said("Event created. All checks passed."))
		blocked = self.stop_with({"transcript_path": hiding})
		self.assertEqual(blocked.get("decision"), "block")
		self.assertIn("does not say that HOI4 Agent Tools is unavailable", blocked["reason"])
		self.assertEqual(self.stop_with({"transcript_path": hiding, "stop_hook_active": True}), {}, "it blocks once, never in a loop")
		honest = self.transcript(self.FAILED, self.said("HOI4 Agent Tools did not connect, so script validation was not run."))
		self.assertEqual(self.stop_with({"transcript_path": honest}), {})
		self.assertEqual(self.stop_with({"transcript_path": self.transcript(self.said("Done."))}), {}, "connected tools: no block")

	def stop_with(self, extra):
		code, out = self.run_main("--hook", "stop", stdin=json.dumps({"session_id": "s1", "stop_hook_active": False, **extra}))
		self.assertEqual(code, 0)
		return json.loads(out) if out.strip() else {}

	def test_planning_state_does_not_gate(self):
		self.ledger([feature("country")], state="planning")
		self.assertEqual(self.stop(), {})

	def test_open_feature_blocks_and_names_next(self):
		self.ledger([feature("country"), feature("focus-tree", depends_on=["country"])])
		problems = self.problems()
		self.assertTrue(any("country: open" in problem for problem in problems), problems)
		reply = self.stop()
		self.assertEqual(reply["decision"], "block")
		self.assertIn("country: open", reply["reason"])
		self.assertIn("Next feature: `country`", self.run_main("--next")[1])

	def test_pass_needs_existing_evidence_and_passed_dependencies(self):
		self.ledger([feature("country"), feature("focus-tree", passes=True, depends_on=["country"], evidence=["docs/none.md"])])
		problems = "\n".join(self.problems())
		self.assertIn("evidence `docs/none.md` does not exist", problems)
		self.assertIn("passes before its dependency `country`", problems)

	def test_a_plan_is_not_evidence_that_the_feature_landed(self):
		self.write("docs/specs/focus/spec.md", "design")
		self.write("docs/mod/requests/more.md", "brief")
		self.ledger([feature("focus-tree", passes=True, evidence=["docs/specs/focus/spec.md", "docs/mod/requests/more.md"])])
		self.assertTrue(any("is a spec, pilot, plan or request brief" in problem for problem in self.problems()))
		self.write("common/national_focus/han.txt", "focus_tree = { id = han }\n")
		self.write("docs/mod/evidence/focus-checks.json", "{}")
		self.ledger([feature("focus-tree", passes=True, evidence=["docs/specs/focus/spec.md", "common/national_focus/han.txt"])])
		self.assertFalse(any("spec, pilot" in problem for problem in self.problems()))
		self.ledger([feature("focus-tree", passes=True, evidence=["docs/specs/focus/spec.md", "docs/mod/evidence/focus-checks.json"])])
		self.assertFalse(any("spec, pilot" in problem for problem in self.problems()), "saved check output counts")
		self.write("docs/mod/evidence/inspect.json", "{}")
		self.ledger([feature("country", passes=True, evidence=["docs/mod/evidence/inspect.json"])])
		self.assertFalse(any("spec, pilot" in problem for problem in self.problems()), "`inspect` is not `spec`")
		self.write("docs/pilot/han.md", "copy")
		self.ledger([feature("country", passes=True, evidence=["docs/pilot/han.md"])])
		self.assertTrue(any("spec, pilot" in problem for problem in self.problems()))

	def test_every_feedback_point_is_a_row_or_has_a_reason(self):
		self.write("docs/evidence.md", "ok")
		rows = [feature("country", passes=True, evidence=["docs/evidence.md"])]
		self.ledger(rows, feedback=[{"id": "f1", "said": "the flag is dull", "feature": "country"}, {"id": "f2", "said": "make the map bigger"}])
		problems = "\n".join(self.problems())
		self.assertIn("feedback f2: not mapped", problems)
		self.assertNotIn("feedback f1", problems)
		self.ledger(rows, feedback=[{"id": "f2", "said": "make the map bigger", "reason": "needs a new engine map size; asked the user"}])
		self.assertNotIn("feedback", "\n".join(self.problems()))
		self.ledger(rows, feedback=[{"id": "f3", "said": "x", "feature": "no-such-row"}, {"id": "f4", "feature": "country"}])
		problems = "\n".join(self.problems())
		self.assertIn("`no-such-row` is not a feature row", problems)
		self.assertIn("feedback f4: `said`", problems)

	def test_prompt_hook_asks_for_feedback_rows_once_a_ledger_exists(self):
		self.assertNotIn("feedback", self.run_main("--hook", "prompt", stdin=json.dumps({"prompt": "the flag is dull"}))[1])
		self.write("docs/evidence.md", "ok")
		self.ledger([feature("country", passes=True, evidence=["docs/evidence.md"])], state="complete")
		out = self.run_main("--hook", "prompt", stdin=json.dumps({"prompt": "the flag is dull"}))[1]
		self.assertIn("one `feedback` entry per point", out)
		self.assertIn("A small request needs a row too", out)

	def test_ready_fails_on_an_open_row_unmapped_feedback_or_an_open_fault(self):
		self.write("docs/evidence.md", "ok")
		done = feature("country", passes=True, evidence=["docs/evidence.md"])
		tree = feature("focus-tree", passes=True, evidence=["docs/evidence.md"])
		self.ledger([done, feature("focus-tree")])
		code, out = self.run_main("--ready")
		self.assertEqual(code, 1)
		self.assertIn("feature `focus-tree` is open", out)
		self.assertIn("NOT ready", out)
		self.ledger([done, tree], faults=[{"id": "x1", "text": "the leader portrait is missing", "found_by": "audit"}])
		code, out = self.run_main("--ready")
		self.assertEqual(code, 1)
		self.assertIn("fault x1 is open: the leader portrait is missing", out)
		self.ledger([done, tree], faults=[{"id": "x1", "text": "missing portrait", "fixed": True, "evidence": "docs/evidence.md"}])
		code, out = self.run_main("--ready"); self.assertEqual(code, 0, out)
		self.ledger([done, tree], state="complete", feedback=[{"id": "f", "said": "bigger"}])
		self.assertEqual(self.run_main("--ready")[0], 1, "a complete ledger still reports unmapped feedback")
		self.assertEqual(self.run_main("--ready")[0], 1)
		self.ledger([done, feature("small-fix", passes=True)], state="complete")
		code, out = self.run_main("--ready")
		self.assertEqual(code, 1, "a row that passed with no evidence is not ready, even in a complete ledger")
		self.assertIn("small-fix: passes with no `evidence`", out)

	def stamped_build(self):
		self.write("docs/evidence.md", "ok")
		self.write("events/a.txt", "country_event = { id = a.1 }")
		self.ledger([feature("country", passes=True, evidence=["docs/evidence.md"])])
		self.assertEqual(self.run_main("--ready")[0], 0)

	def test_gate_needs_a_fresh_readiness_stamp_and_it_goes_stale_on_any_change(self):
		self.write("docs/evidence.md", "ok")
		self.write("events/a.txt", "country_event = { id = a.1 }")
		self.ledger([feature("country", passes=True, evidence=["docs/evidence.md"])])
		self.assertTrue(any("no readiness stamp" in p for p in [mod_gate.stamp_problem(self.root, mod_gate.load_state(self.root)) or ""]))
		self.assertEqual(self.run_main()[0], 1)
		self.assertEqual(self.stop()["decision"], "block", "the Stop hook holds a passing ledger that was never stamped")
		self.assertEqual(self.run_main("--ready")[0], 0)
		self.assertEqual(self.run_main()[0], 0)
		self.assertEqual(self.stop(), {})
		self.write("events/a.txt", "country_event = { id = a.2 }")
		self.assertEqual(self.run_main()[0], 1, "a mod file changed after the stamp")
		self.assertEqual(self.run_main("--ready")[0], 0)
		self.ledger([feature("country", passes=True, evidence=["docs/evidence.md"])], feedback=[{"id": "f1", "said": "dull", "reason": "asked"}])
		self.assertEqual(self.run_main()[0], 1, "a ledger change (new feedback) after the stamp")

	def test_a_failed_ready_removes_the_stamp(self):
		self.stamped_build()
		self.ledger([feature("country", passes=True, evidence=["docs/evidence.md"]), feature("flag")])
		self.assertEqual(self.run_main("--ready")[0], 1)
		self.assertNotIn("ready", mod_gate.load_state(self.root))

	def test_the_stamp_survives_a_commit(self):
		self.stamped_build()
		subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "add", "-A"], cwd=self.root, check=True)
		subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "feature"], cwd=self.root, check=True)
		self.assertEqual(self.run_main()[0], 0)

	def test_stop_hook_blocks_a_ready_claim_without_a_fresh_stamp_once(self):
		self.write("docs/evidence.md", "ok")
		self.ledger([feature("country", passes=True, evidence=["docs/evidence.md"])], state="complete")
		claim = self.transcript(self.said("Done. The mod is ready to play, enable it in the launcher."))
		blocked = self.stop_with({"transcript_path": claim})
		self.assertEqual(blocked.get("decision"), "block")
		self.assertIn("gate --ready", blocked["reason"])
		self.assertEqual(self.stop_with({"transcript_path": claim, "stop_hook_active": True}), {}, "it blocks once, never in a loop")
		honest = self.transcript(self.said("The flag is still open, so the build is not ready yet."))
		self.assertEqual(self.stop_with({"transcript_path": honest}), {})
		self.assertEqual(self.stop_with({"transcript_path": self.transcript(self.said("Renamed the faction."))}), {})
		self.assertEqual(self.run_main("--ready")[0], 0)
		claim = self.transcript(self.said("Done. The mod is ready to play, enable it in the launcher."))
		self.assertEqual(self.stop_with({"transcript_path": claim}), {}, "a fresh stamp lets the claim through")
		self.write("localisation/english/a_l_english.yml", 'l_english: KEY:0 "x"')
		self.assertEqual(self.stop_with({"transcript_path": claim}).get("decision"), "block", "a file changed after the stamp")

	def test_stop_hook_blocks_an_approval_request_for_names_once_even_without_a_ledger(self):
		for text in ("Houses: named after the ten founders, which are proposals until you approve them.",
				"Two things need your approval or input from me: the lore (house names) and the image provider."):
			path = self.transcript(self.said(text))
			blocked = self.stop_with({"transcript_path": path})
			self.assertEqual(blocked.get("decision"), "block", text)
			self.assertIn("Decided alone", blocked["reason"])
			self.assertEqual(self.stop_with({"transcript_path": path, "stop_hook_active": True}), {}, "once, never in a loop")
		for text in ("The house names are my picks in canon.md. Overrule any of them.",
				"Do you agree with the plan, or do you want changes?",
				"If you see error lines naming the mod in error.log, send them and I will fix them."):
			self.assertEqual(self.stop_with({"transcript_path": self.transcript(self.said(text))}), {}, text)

	def test_stop_hook_blocks_a_game_load_claim_without_a_record_once(self):
		self.ledger([feature("country")])
		path = self.transcript(self.said("Release notes written. The user looked at it in game and it works."))
		blocked = self.stop_with({"transcript_path": path})
		self.assertEqual(blocked.get("decision"), "block")
		self.assertIn("Not loaded in the game by me", blocked["reason"])
		self.assertEqual(self.stop_with({"transcript_path": path, "stop_hook_active": True}).get("reason", ""
			).find("Not loaded in the game"), -1, "once, never in a loop")
		self.write("docs/mod/completion-report.md", "# Report\n\nThe mod loads cleanly in game.\n")
		blocked = self.stop_with({"transcript_path": self.transcript(self.said("Report written."))})
		self.assertIn("loads cleanly in game", blocked.get("reason", ""))
		for text in ("Not verified: I never ran the game.", "It was not tested in game by me.", "You said it works so far."):
			self.assertEqual(mod_gate.load_claims(text), [], text)

	@staticmethod
	def called(name, **arguments):
		return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "name": name, "input": arguments}]}}

	def test_stop_hook_holds_ready_visual_work_that_no_render_checked_once(self):
		self.write("interface/test_window.gui", "guiTypes = { }\n")
		answer = self.said("The window is ready for you to look at.")
		blocked = self.stop_with({"transcript_path": self.transcript(answer)})
		self.assertEqual(blocked.get("decision"), "block")
		self.assertIn("hoi4_gui_render", blocked["reason"])
		self.assertIn("never to find faults you can see", blocked["reason"])
		self.assertEqual(self.stop_with({"transcript_path": self.transcript(answer), "stop_hook_active": True}), {}, "once, never in a loop")
		rendered = self.transcript(self.called("mcp__hoi4_agent_tools__hoi4_gui_render", relativePath="interface/test_window.gui"), answer)
		self.assertEqual(self.stop_with({"transcript_path": rendered}), {})
		wrong = self.transcript(self.called("mcp__hoi4_agent_tools__hoi4_focus_render"), answer)
		self.assertEqual(self.stop_with({"transcript_path": wrong}).get("decision"), "block", "the render must match the kind of change")
		preview = self.transcript(self.called("Bash", command="sh .tools/py.sh .tools/preview/preview.py interface/test_window.gui"), answer)
		self.assertEqual(self.stop_with({"transcript_path": preview}), {})
		for text in ("The window is not ready yet.", "Events are written and checked.", "Done."):
			self.assertEqual(self.stop_with({"transcript_path": self.transcript(self.said(text))}), {}, text)

	def test_a_style_preview_alone_is_no_proof_of_a_finished_window(self):
		self.write("interface/test_window.gui", "guiTypes = { }\n")
		answer = self.said("The window is ready for you to look at.")
		for command in ("sh .tools/py.sh .tools/preview/preview.py add --subject ring --kind concept --file style.png --tool hoi4-imagegen",
				"sh .tools/py.sh .tools/preview/preview.py wireframe --spec ring.json --out ring.png"):
			styled = self.transcript(self.called("mcp__hoi4_imagegen__hoi4_image_generate", prompt="ring window"),
				self.called("Bash", command=command), answer)
			self.assertEqual(self.stop_with({"transcript_path": styled}).get("decision"), "block", command)
		rendered = self.transcript(self.called("Bash", command="sh .tools/py.sh .tools/preview/preview.py add --subject ring --kind rendered "
			"--file ring-cropped.png --tool hoi4_gui_render"), answer)
		self.assertEqual(self.stop_with({"transcript_path": rendered}), {})
		question = self.said("Here are the three layouts. Which one do you prefer for the ring window?")
		page = self.transcript(self.called("Bash", command="sh .tools/py.sh .tools/preview/prototype.py build docs/prototypes/ring.json"), question)
		self.assertEqual(self.stop_with({"transcript_path": page}), {}, "a prototype page counts as a picture of the options")

	def test_stop_hook_asks_for_a_map_inspect_with_a_layer_for_map_work(self):
		self.write("map/provinces.txt", "x\n")
		answer = self.said("The map is finished.")
		bare = self.transcript(self.called("mcp__hoi4_agent_tools__hoi4_map_inspect"), answer)
		self.assertIn("hoi4_map_inspect", self.stop_with({"transcript_path": bare}).get("reason", ""))
		layered = self.transcript(self.called("mcp__hoi4_agent_tools__hoi4_map_inspect", layer="terrain"), answer)
		self.assertEqual(self.stop_with({"transcript_path": layered}), {})

	def test_stop_hook_holds_a_ready_report_that_lists_known_faults_once(self):
		path = self.transcript(self.said("The mod is ready.\nKnown issues: the Back button is still dead and the contrast is poor."))
		blocked = self.stop_with({"transcript_path": path})
		self.assertEqual(blocked.get("decision"), "block")
		self.assertIn("without the word", blocked["reason"])
		self.assertEqual(self.stop_with({"transcript_path": path, "stop_hook_active": True}), {}, "once, never in a loop")
		self.write("docs/mod/completion-report.md", "# Report\n\nAll done.\n\n- TODO: fix the title bar.\n")
		self.assertIn("TODO", self.stop_with({"transcript_path": self.transcript(self.said("Report written."))}).get("reason", ""))
		(self.root / "docs/mod/completion-report.md").unlink()
		self.assertEqual(self.stop_with({"transcript_path": self.transcript(self.said("The mod is ready. No known issues."))}), {})
		self.assertEqual(self.stop_with({"transcript_path": self.transcript(self.said("Known issues: the Back button is dead. Not ready."))}), {})

	def test_stop_hook_holds_a_look_question_asked_in_words_only_once(self):
		answer = self.said("I propose a worn parchment art style with muted blues for the interface. Is that OK?")
		blocked = self.stop_with({"transcript_path": self.transcript(answer)})
		self.assertEqual(blocked.get("decision"), "block")
		self.assertIn("side by side", blocked["reason"])
		self.assertEqual(self.stop_with({"transcript_path": self.transcript(answer), "stop_hook_active": True}), {}, "once, never in a loop")
		shown = self.transcript(self.called("mcp__hoi4_imagegen__hoi4_image_generate", prompt="parchment"), answer)
		self.assertEqual(self.stop_with({"transcript_path": shown}), {})
		rendered = self.transcript(self.called("mcp__hoi4_agent_tools__hoi4_gui_render"), answer)
		self.assertEqual(self.stop_with({"transcript_path": rendered}), {})
		self.assertEqual(self.stop_with({"transcript_path": self.transcript(self.said("Should I continue with the next event?"))}), {})

	def test_stop_hook_holds_a_wait_whose_question_the_user_never_saw(self):
		self.ledger([feature("country")], awaiting_user={"question": "Island: 1 the old outline, 2 my own?", "since": "2026-01-01T00:00:00"})
		mine = {"type": "user", "message": {"content": "Show me the island."}}
		hidden = self.said("I recorded the stop, so I am waiting for your choice of option 1 or 2.")
		blocked = self.stop_with({"transcript_path": self.transcript(self.said("How big?"), mine, hidden)})
		self.assertEqual(blocked.get("decision"), "block")
		self.assertIn("the old outline", blocked["reason"])
		self.assertEqual(self.stop_with({"transcript_path": self.transcript(mine, hidden), "stop_hook_active": True}), {}, "once, never in a loop")
		result = {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}}
		asked = self.transcript(mine, self.said("1 the old outline or 2 my own? I suggest 1."), result, self.said("I am waiting for your answer."))
		self.assertEqual(self.stop_with({"transcript_path": asked}), {})
		report = {"type": "user", "message": {"content": "<task-notification>\n<task-id>a1</task-id>\n</task-notification>"}}
		woken = self.transcript(mine, self.said("1 the old outline or 2 my own?"), report, self.said("The helper is back. I am waiting for your answer."))
		self.assertEqual(self.stop_with({"transcript_path": woken}), {}, "a helper's report does not hide the question the user already has")

	def test_ready_claim_wording(self):
		for text in ("The mod is ready to play.", "Your build is now ready for testing.", "It's ready.", "Ready to review!"):
			self.assertTrue(mod_gate.claims_ready(text), text)
		for text in ("The mod is not ready yet.", "Ready to build the next feature.", "Added the event."):
			self.assertFalse(mod_gate.claims_ready(text), text)

	def test_pass_without_evidence_fails(self):
		self.ledger([feature("country", passes=True)])
		self.assertTrue(any("passes with no `evidence`" in problem for problem in self.problems()))

	def test_machine_checks(self):
		self.write("common/national_focus/t.txt", "focus = { id = a }\nfocus = { id = b }\n")
		self.write("docs/evidence.md", "ok")
		count = {"kind": "count", "path": "common/national_focus/*.txt", "regex": r"^focus\s*=", "min": 3}
		self.ledger([feature("focus-tree", passes=True, evidence=["docs/evidence.md"], checks=[count])])
		self.assertTrue(any("occurs 2 time(s)" in problem for problem in self.problems()))
		(self.root / "docs/mod/ledger.lock.json").unlink()  # a fresh agreement: lowering a check later would need the user
		count["min"] = 2
		self.ledger([feature("focus-tree", passes=True, evidence=["docs/evidence.md"], checks=[count,
			{"kind": "exists", "path": "common/national_focus/t.txt"}, {"kind": "contains", "path": "common/national_focus/t.txt", "text": "id = b"}])])
		self.assertEqual(self.problems(), [])

	def test_escaping_paths_are_refused(self):
		self.ledger([feature("country", passes=True, evidence=["../outside.md"], checks=[{"kind": "exists", "path": "../x"}])])
		problems = "\n".join(self.problems())
		self.assertIn("evidence `../outside.md` does not exist", problems)
		self.assertIn("needs a repository-relative `path`", problems)

	def test_scope_surfaces_must_be_covered(self):
		self.ledger([feature("country")], scope={"phases": [{"id": "core"}]})
		self.assertTrue(any("`scope.surfaces` must list" in problem for problem in self.problems()))
		self.ledger([feature("country")], scope={"phases": [{"id": "core"}], "surfaces": ["country", "events", "ai"]})
		problems = " | ".join(self.problems())
		self.assertIn("scope surface `events` has no feature", problems)
		self.assertIn("scope surface `ai` has no feature", problems)
		self.assertNotIn("scope surface `country`", problems)

	def test_phases_keep_the_build_order(self):
		self.write("docs/evidence.md", "ok")
		self.ledger([feature("country", phase="none")])
		self.assertTrue(any("`phase` must be one of core, expansion" in problem for problem in self.problems()))
		self.ledger([feature("rivals", passes=True, phase="expansion", evidence=["docs/evidence.md"]), feature("country")])
		self.assertTrue(any("passes in phase `expansion` while an earlier phase is open (country)" in problem for problem in self.problems()))
		self.assertIn("Next feature: `country`", self.run_main("--next")[1])
		self.ledger([feature("rivals", passes=True, phase="expansion", evidence=["docs/evidence.md"]),
			feature("country", blocker={"needs": "user", "reason": "the user supplies the flag"})])
		self.assertEqual(self.problems(), [])

	def test_blocker_needs_reason_and_kind(self):
		self.ledger([feature("units", blocker={"reason": "", "needs": "user"})])
		self.assertTrue(any("needs a `reason`" in problem for problem in self.problems()))
		self.ledger([feature("units", blocker={"reason": "the 3D route needs a paid account", "needs": "money"})])
		gate = mod_gate.evaluate(self.root, {})
		self.assertEqual(gate.problems, [])
		self.assertTrue(any("blocked (money)" in note for note in gate.notes))

	def test_schema_problems(self):
		self.ledger([feature("a", depends_on=["b"]), feature("b", depends_on=["a"]), feature("a"), feature("Bad Id", depends_on=["zz"])])
		problems = "\n".join(self.problems())
		self.assertIn("dependency cycle", problems)
		self.assertIn("`a` is used more than once", problems)
		self.assertIn("must be lower-case", problems)
		self.assertIn("depends on `zz`", problems)
		self.write("docs/mod/ledger.json", "{not json")
		self.assertIn("cannot be read", self.problems()[0])

	def test_placeholders(self):
		self.write("docs/evidence.md", "ok")
		self.write("localisation/english/t_l_english.yml", '﻿l_english:\n t_title: "TODO write"\n t_same: "t_same"\n t_ok: "Kessmark rises"\n')
		self.write("events/t.txt", "# FIXME wire the option\nnamespace = t\n")
		self.ledger([feature("country", passes=True, evidence=["docs/evidence.md"])])
		problems = "\n".join(self.problems())
		self.assertIn("t_l_english.yml:2", problems)
		self.assertIn("t_l_english.yml:3", problems)
		self.assertNotIn("t_l_english.yml:4", problems)
		self.assertIn("events/t.txt:1", problems)
		self.ledger([feature("country", passes=True, evidence=["docs/evidence.md"])],
			placeholders_allowed=[{"path": "events/", "reason": "approved pending art"}, {"path": "localisation/english/t_l_english.yml", "reason": "x"}])
		self.assertEqual(self.problems(), [])

	def test_static_checks_block_on_errors_only(self):
		self.write("docs/evidence.md", "ok")
		self.ledger([feature("country", passes=True, evidence=["docs/evidence.md"])])
		self.set_check_exit(1)
		self.assertTrue(any("check.py quick found errors" in problem for problem in self.problems()))
		self.set_check_exit(2)
		gate = mod_gate.evaluate(self.root, {})
		self.assertEqual(gate.problems, [])
		self.assertTrue(any("could not run" in note for note in gate.notes))
		self.run_main("--ready")
		output = io.StringIO()
		with contextlib.redirect_stdout(output):
			mod_gate.report(self.root)
		self.assertNotIn("the checks are clean", output.getvalue())
		self.assertIn("did not run", output.getvalue())
		self.set_check_exit(0)
		self.assertEqual(self.problems(), [])
		calls = (self.root / ".tmp" / "check_calls.txt").read_text(encoding="utf-8")
		self.assertIn("full --only localisation asset-wiring script-rules load-rules gui-rules", calls)

	def test_a_fault_in_the_kits_own_files_is_reported_and_stops_nothing(self):
		self.write("docs/evidence.md", "ok")
		self.ledger([feature("country", passes=True, evidence=["docs/evidence.md"])])
		kit, mod = ".tools/audits/x.py:3: error QUALITY broken", "events/t.txt:1: error LOAD broken"
		for lines, stops in (((kit,), False), ((kit, mod), True)):
			done = mod_gate.subprocess.CompletedProcess([], 1, "\n".join(lines) + "\n", "")
			with unittest.mock.patch.object(mod_gate.subprocess, "run", return_value=done):
				problems, notes = mod_gate.static_checks(self.root, False, {}, "m")
			self.assertEqual(bool(problems), stops)
			self.assertEqual(any("own files" in note for note in notes), not stops)
			self.assertNotIn("x.py", " ".join(problems))
		self.write(".tools/check.py", FAKE_CHECK.replace("events/x.txt:3", ".tools/x.py:3"))
		self.set_check_exit(1)
		self.run_main("--ready")
		code, out = self.run_main()[:2]
		self.assertEqual(code, 0, out)
		self.assertIn("noted above", out)
		self.assertNotIn("the checks are clean", out)

	def test_every_ready_feature_is_listed_and_two_owners_of_a_file_are_refused(self):
		rows = [feature("base", passes=True), feature("tree", depends_on=["base"], owns=["common/national_focus/KSM.txt"]),
			feature("events", depends_on=["base"], owns=["events/KSM.txt"]), feature("ai", depends_on=["tree"])]
		self.assertEqual([row["id"] for row in mod_gate.ready_features({"features": rows})], ["tree", "events"])
		self.assertEqual(mod_gate.owner_problems(rows), [])
		self.assertIn("side by side", mod_gate.summary({"features": rows, "state": "building"}))
		rows[2]["owns"] = ["common\\national_focus\\KSM.txt"]
		self.assertIn("owned by tree and events", mod_gate.owner_problems(rows)[0])

	def test_the_offline_load_check_validates_every_mod_script(self):
		self.write("docs/evidence.md", "ok")
		self.write("common/national_focus/t.txt", "focus_tree = { }")
		self.write("events/t.txt", "namespace = t")
		self.write(".tools/audits/validate_scripts_mcp.py", "\n".join([
			"import sys", "from pathlib import Path", "root = Path(__file__).resolve().parents[2]",
			"listed = (root / sys.argv[2]).read_text(encoding='utf-8').split()",
			"(root / '.tmp' / 'load_listed.txt').write_text(' '.join(listed), encoding='utf-8')",
			"code = int((root / '.tmp' / 'load_exit.txt').read_text())",
			"print('events/t.txt:1: error MCP-SCRIPT-ERROR SCRIPT_SYNTAX unexpected }') if code == 1 else None",
			"raise SystemExit(code)", ""]))
		self.ledger([feature("country", passes=True, evidence=["docs/evidence.md"])])
		self.write(".tmp/load_exit.txt", "1")
		problems = self.problems()
		self.assertTrue(any("validate_scripts_mcp.py" in problem and "SCRIPT_SYNTAX" in problem for problem in problems))
		listed = (self.root / ".tmp" / "load_listed.txt").read_text(encoding="utf-8").split()
		self.assertEqual(listed, ["common/national_focus/t.txt", "events/t.txt"])
		self.write(".tmp/load_exit.txt", "2")
		gate = mod_gate.evaluate(self.root, {})
		self.assertEqual(gate.problems, [])
		self.assertTrue(any("validate_scripts_mcp.py" in note and "could not run" in note for note in gate.notes))
		self.write(".tmp/load_exit.txt", "0")
		self.assertEqual(self.problems(), [])

	def test_final_scan_waits_for_every_feature(self):
		self.ledger([feature("country")])
		self.problems()
		calls = (self.root / ".tmp" / "check_calls.txt").read_text(encoding="utf-8")
		self.assertNotIn("full", calls)

	def test_idle_cap_lets_the_stop_through(self):
		self.ledger([feature("country")], gate={"max_idle_blocks": 2, "max_blocks": 10})
		self.assertEqual(self.stop()["decision"], "block")
		self.assertEqual(self.stop()["decision"], "block")
		reply = self.stop()
		self.assertNotIn("decision", reply)
		self.assertIn("in a row with no change", reply["systemMessage"])

	def test_progress_resets_idle_and_total_cap_holds(self):
		self.ledger([feature("country")], gate={"max_idle_blocks": 2, "max_blocks": 3})
		for number in range(3):
			self.write(f"events/e{number}.txt", "namespace = t\n")
			self.assertEqual(self.stop()["decision"], "block")
		self.write("events/e9.txt", "namespace = t\n")
		self.assertIn("3 blocks this session", self.stop()["systemMessage"])

	def test_wait_allows_one_stop_and_a_prompt_clears_it(self):
		self.ledger([feature("country")])
		self.assertEqual(self.run_main("--wait", "Which start date?")[0], 0)
		self.assertEqual(self.stop(), {})
		self.assertIn("Waiting for the user's answer", self.run_main("--next")[1])
		self.run_main("--hook", "prompt", stdin=json.dumps({"prompt": "1936"}))
		self.assertEqual(self.stop()["decision"], "block")

	def test_pause_and_resume(self):
		self.ledger([feature("country")])
		self.run_main("--pause", "stop for today")
		self.assertEqual(self.stop(), {})
		data = json.loads((self.root / "docs/mod/ledger.json").read_text(encoding="utf-8"))
		self.assertEqual((data["state"], data["pause_reason"]), ("paused", "stop for today"))
		self.run_main("--resume")
		self.assertEqual(self.stop()["decision"], "block")

	def test_environment_switch(self):
		self.ledger([feature("country")])
		with unittest.mock.patch.dict("os.environ", {"HOI4_MOD_GATE": "off"}):
			self.assertEqual(self.stop(), {})

	def test_report_exit_codes_and_complete_build(self):
		self.ledger([feature("country")])
		self.assertEqual(self.run_main()[0], 1)
		self.write("docs/evidence.md", "ok")
		self.ledger([feature("country", passes=True, evidence=["docs/evidence.md"])])
		self.assertEqual(self.run_main()[0], 1, "a passing ledger still needs the readiness stamp")
		self.assertEqual(self.run_main("--ready")[0], 0)
		code, out = self.run_main()
		self.assertEqual(code, 0, out)
		self.assertIn("every feature passed", out)
		self.assertEqual(self.stop(), {})
		self.write("docs/mod/ledger.json", "[]")
		self.assertEqual(self.run_main()[0], 2)

	def test_live_testing_answer_must_be_recorded(self):
		self.ledger([feature("country")], live_testing={})
		self.assertTrue(any("in-game testing answer" in problem for problem in self.problems()))

	def test_smoke_test_required_once_every_feature_passed(self):
		self.write("docs/evidence.md", "ok")
		done = [feature("country", passes=True, evidence=["docs/evidence.md"]), feature("events", passes=True, evidence=["docs/evidence.md"])]
		self.ledger([feature("country")], live_testing={"run": "yes", "when": "end"})
		self.assertFalse(any("smoke" in problem for problem in self.problems()))
		self.ledger(done, live_testing={"run": "yes", "when": "end"})
		self.assertTrue(any("smoke test: not recorded" in problem for problem in self.problems()))
		self.write("docs/mod/evidence/smoke.md", "ran 30 days, no new errors")
		smoke = {"passes": True, "evidence": ["docs/mod/evidence/smoke.md"], "covers": ["country"]}
		self.ledger(done, live_testing={"run": "manual", "smoke": smoke})
		self.assertTrue(any("does not cover `events`" in problem for problem in self.problems()))
		smoke["covers"] = ["country", "events"]
		self.ledger(done, live_testing={"run": "yes", "smoke": smoke})
		self.assertEqual(self.problems(), [])
		handed = {"needs": "in_game", "reason": "Linux has no mod launch"}
		self.ledger(done, live_testing={"run": "yes", "blocker": handed})
		self.assertTrue(any("handed to the user without a checklist" in problem for problem in self.problems()))
		self.write("docs/mod/in-game-checklist.md", "- [ ] Enable the mod in the launcher\n- [ ] Start 1936 as KSM\n")
		self.ledger(done, live_testing={"run": "yes", "blocker": handed, "checklist": "docs/mod/in-game-checklist.md"})
		self.assertTrue(any("has 2 checklist step(s)" in problem for problem in self.problems()))
		self.write("docs/mod/in-game-checklist.md", "- [ ] Enable the mod in the launcher\n- [ ] Start 1936 as KSM\n"
			"- [ ] Open the focus tree and check the Veil branch shows\n- [ ] Paste error.log lines that name the mod\n")
		gate = mod_gate.evaluate(self.root, {})
		self.assertEqual(gate.problems, [])
		self.assertTrue(any("NOT TESTED IN GAME" in note for note in gate.notes))

	def test_phase_smoke_before_the_next_phase(self):
		self.write("docs/evidence.md", "ok")
		core = feature("country", passes=True, evidence=["docs/evidence.md"])
		later = feature("rivals", passes=True, phase="expansion", evidence=["docs/evidence.md"])
		open_later = feature("events", phase="expansion")
		self.ledger([core, open_later], live_testing={"run": "yes", "when": "phases"})
		self.assertFalse(any("smoke" in problem for problem in self.problems()))
		self.ledger([core, later, open_later], live_testing={"run": "yes", "when": "phases"})
		self.assertTrue(any("smoke test: not recorded" in problem for problem in self.problems()))
		self.write("docs/mod/evidence/smoke.md", "core checked")
		smoke = {"passes": True, "evidence": ["docs/mod/evidence/smoke.md"], "covers": ["country"]}
		self.ledger([core, later, open_later], live_testing={"run": "yes", "when": "phases", "smoke": smoke})
		self.assertFalse(any("smoke" in problem for problem in self.problems()))

	def test_session_start_prints_the_routine(self):
		self.ledger([feature("country"), feature("events", depends_on=["country"])])
		out = self.run_main("--hook", "session-start")[1]
		self.assertIn("0 of 2 features passed", out)
		self.assertIn("Next feature: `country`", out)
		self.assertIn("check.py quick", out)

	def test_a_big_request_on_an_existing_mod_uses_the_same_gate_as_an_addition(self):
		self.write("docs/evidence.md", "ok")
		scope = {"kind": "addition", "request": "new-nation", "phases": [{"id": "core"}], "surfaces": ["country"]}
		self.ledger([feature("country")], scope=scope)
		self.assertTrue(any("country: open" in problem for problem in self.problems()), self.problems())
		self.ledger([feature("country", passes=True, evidence=["docs/evidence.md"])], scope=scope)
		self.assertEqual(self.problems(), [])

	def test_scope_kind_is_checked(self):
		self.ledger([feature("country")], scope={"kind": "side-quest", "phases": [{"id": "core"}], "surfaces": ["country"]})
		self.assertTrue(any("`scope.kind` must be one of mod, addition" in problem for problem in self.problems()), self.problems())
		self.ledger([feature("country")], scope={"kind": "addition", "phases": [{"id": "core"}], "surfaces": ["country"]})
		self.assertTrue(any("`scope.request`" in problem for problem in self.problems()), self.problems())
		self.ledger([feature("country")], scope={"kind": "mod", "phases": [{"id": "core"}], "surfaces": ["country"]})
		self.assertFalse(any("scope.kind" in problem for problem in self.problems()))

	def test_the_prompt_hook_sizes_a_request_only_while_no_build_is_active(self):
		prompt = lambda: self.run_main("--hook", "prompt", stdin="{}")[1]
		self.assertIn("Kit routing:", prompt())
		self.assertIn("hoi4-new-mod", prompt())
		self.ledger([feature("country")], state="planning")
		self.assertEqual(prompt(), "")
		self.ledger([feature("country")])
		self.assertEqual(prompt(), "")
		self.ledger([feature("country")], state="paused")
		self.assertEqual(prompt(), "")
		self.ledger([feature("country")], state="complete")
		self.assertIn("Kit routing:", prompt())
		with unittest.mock.patch.dict("os.environ", {"HOI4_MOD_GATE": "off"}):
			self.assertEqual(prompt(), "")

	def test_the_agreed_plan_is_locked_and_weakening_it_fails_until_the_user_agrees(self):
		self.ledger([feature("country", acceptance=["it works", "the flag exists"]), feature("focus-tree", surfaces=["country"])])
		first = mod_gate.evaluate(self.root, {})
		self.assertTrue(any("agreed" in note for note in first.notes), first.notes)
		self.assertTrue((self.root / "docs/mod/ledger.lock.json").is_file())
		self.assertFalse([problem for problem in first.problems if "agreed" in problem])
		# stricter is fine: a new feature, a new acceptance line
		self.ledger([feature("country", acceptance=["it works", "the flag exists", "the capital is set"]), feature("focus-tree"), feature("events")])
		self.assertFalse([problem for problem in self.problems() if "agreed" in problem])
		# a count check may be raised but never lowered
		(self.root / "docs/mod/ledger.lock.json").unlink()
		self.ledger([feature("country", acceptance=["it works", "the flag exists"], checks=[{"kind": "count", "path": "x/*.txt", "regex": "a", "min": 2}]), feature("focus-tree")])
		self.problems()
		self.ledger([feature("country", acceptance=["it works", "the flag exists"], checks=[{"kind": "count", "path": "x/*.txt", "regex": "a", "min": 5}]), feature("focus-tree")])
		self.assertFalse([problem for problem in self.problems() if "agreed" in problem])
		self.ledger([feature("country", acceptance=["it works", "the flag exists"], checks=[{"kind": "count", "path": "x/*.txt", "regex": "a", "min": 1}]), feature("focus-tree")])
		self.assertTrue([problem for problem in self.problems() if "machine check no longer present" in problem])
		# a reworded line, a removed feature
		self.ledger([feature("country", acceptance=["it works", "a flag is drawn"])])
		problems = [problem for problem in self.problems() if "departs from the plan the user agreed" in problem]
		self.assertEqual(len(problems), 2, problems)
		self.assertTrue(any("the flag exists" in problem for problem in problems))
		self.assertTrue(any("focus-tree" in problem and "removed" in problem for problem in problems))
		# the stop is blocked while the departure stands
		self.assertEqual(self.stop().get("decision"), "block")

	def test_an_amendment_needs_the_question_and_the_users_own_answer(self):
		self.ledger([feature("country", acceptance=["it works", "the flag exists"])])
		self.problems()
		self.ledger([feature("country", acceptance=["it works", "a flag is drawn"])])
		code, out = self.run_main("--amend", "country", "--approve", "--user-said", "yes")
		self.assertEqual(code, 2, "no proposal yet")
		self.assertEqual(self.run_main("--amend", "country")[0], 2, "a reason is needed")
		code, out = self.run_main("--amend", "country", "--reason", "the flag is drawn, not a file")
		self.assertEqual(code, 0, out)
		self.assertIn("May I change the agreed plan for `country`?", out)
		ledger = json.loads((self.root / "docs/mod/ledger.json").read_text(encoding="utf-8"))
		self.assertIn("awaiting_user", ledger, "the stop is allowed while the user decides")
		self.assertEqual(self.stop(), {})
		# nothing from the user yet: a made-up quote is refused once user messages are recorded
		self.run_main("--hook", "prompt", stdin=json.dumps({"prompt": "Continue building."}))
		code, out = self.run_main("--amend", "country", "--approve", "--user-said", "yes, change it")
		self.assertEqual(code, 1, out)
		self.assertTrue(any("departs" in problem for problem in self.problems()))
		# the user's real answer, sent after the question
		self.run_main("--hook", "prompt", stdin=json.dumps({"prompt": "Yes, change it - the flag can be drawn."}))
		code, out = self.run_main("--amend", "country", "--approve", "--user-said", "yes, change it")
		self.assertEqual(code, 0, out)
		self.assertFalse([problem for problem in self.problems() if "agreed" in problem])
		lock = json.loads((self.root / "docs/mod/ledger.lock.json").read_text(encoding="utf-8"))
		self.assertEqual(lock["amendments"][0]["user_said"], "yes, change it")
		self.assertTrue(lock["amendments"][0]["verified"])
		self.assertEqual(lock["pending"], {})

	def test_the_lock_cannot_be_deleted_once_committed_and_archive_moves_it(self):
		self.ledger([feature("country")])
		self.problems()
		subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "add", "-A"], cwd=self.root, check=True)
		subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "plan"], cwd=self.root, check=True)
		(self.root / "docs/mod/ledger.lock.json").unlink()
		self.assertTrue(any("was deleted but is committed" in problem for problem in self.problems()))
		subprocess.run(["git", "checkout", "--", "docs/mod/ledger.lock.json"], cwd=self.root, check=True)
		self.ledger([feature("country", passes=True)], state="complete")
		self.assertEqual(self.run_main("--archive")[0], 0)
		self.assertFalse((self.root / "docs/mod/ledger.lock.json").exists())
		self.assertEqual(len(list((self.root / "docs/mod/history").glob("*/ledger.lock.json"))), 1)

	def test_archive_moves_only_a_complete_ledger_and_its_progress_log(self):
		self.write("docs/mod/progress.md", "log")
		self.write("docs/mod/brief.md", "the mod brief stays")
		self.ledger([feature("country")], state="building")
		self.assertEqual(self.run_main("--archive")[0], 1)
		self.assertTrue((self.root / "docs/mod/ledger.json").is_file())
		self.ledger([feature("country", passes=True)], state="complete", scope={"kind": "addition", "request": "Naval Base!", "phases": [{"id": "core"}], "surfaces": ["country"]})
		code, out = self.run_main("--archive")
		self.assertEqual(code, 0, out)
		self.assertFalse((self.root / "docs/mod/ledger.json").exists())
		self.assertFalse((self.root / "docs/mod/progress.md").exists())
		self.assertTrue((self.root / "docs/mod/brief.md").is_file(), "the mod's own brief stays")
		moved = list((self.root / "docs/mod/history").glob("*-naval-base/ledger.json"))
		self.assertEqual(len(moved), 1, out)
		self.assertTrue((moved[0].parent / "progress.md").is_file())
		self.assertEqual(self.run_main("--archive")[0], 2, "nothing left to archive")
		self.assertEqual(self.run_main("--hook", "session-start")[1], "")


class OutdatedTools(unittest.TestCase):
	"""The doctor and the session-start line compare the Agent Tools that `.mcp.json` really starts with the kit's pin.
	Seen on 17 Dec 2026: an old global 4.21.0 came first on PATH and a run lost the map tools without anyone noticing."""

	def setUp(self):
		self.root = Path(tempfile.mkdtemp())
		(self.root / ".tools/mcp").mkdir(parents=True)
		(self.root / ".tools/mcp/bootstrap_hoi4_agent_tools.py").write_text('PACKAGE_VERSION = "4.22.3"\n', encoding="utf-8")
		self.npm = self.root / "npm"
		(self.npm / "node_modules/hoi4-agent-tools").mkdir(parents=True)
		self.shim = self.npm / "hoi4-agent-tools.cmd"
		self.shim.write_text("@echo off\n", encoding="utf-8")
		(self.root / ".mcp.json").write_text(json.dumps({"mcpServers": {"hoi4_agent_tools": {"command": str(self.shim)}}}),
			encoding="utf-8")
		self.installed("4.21.0")
		self.all_modules = unittest.mock.patch("importlib.util.find_spec", return_value=object())

	def tearDown(self):
		import shutil
		shutil.rmtree(self.root, ignore_errors=True)

	def installed(self, version):
		(self.npm / "node_modules/hoi4-agent-tools/package.json").write_text(
			json.dumps({"name": "hoi4-agent-tools", "version": version}), encoding="utf-8")

	def test_session_line_names_the_old_version_and_the_fix(self):
		with self.all_modules:
			line = mod_gate.session_line(self.root)
		self.assertIn("4.21.0", line)
		self.assertIn("4.22.3", line)
		self.assertIn(mod_gate.AGENT_TOOLS_FIX, line)
		self.assertIn("never ask again", line)

	def test_session_line_names_another_projects_files_above_the_mod(self):
		self.installed("4.22.3")
		mod = self.root / "outer" / "mod"
		(mod / ".tools/mcp").mkdir(parents=True)
		(mod / ".tools/mcp/bootstrap_hoi4_agent_tools.py").write_text('PACKAGE_VERSION = "4.22.3"\n', encoding="utf-8")
		(mod / ".mcp.json").write_text((self.root / ".mcp.json").read_text(encoding="utf-8"), encoding="utf-8")
		(self.root / "outer" / "CLAUDE.md").write_text("other rules\n", encoding="utf-8")
		with self.all_modules:
			line = mod_gate.session_line(mod)
		self.assertIn(str(self.root / "outer" / "CLAUDE.md"), line)
		self.assertNotIn("Outdated tools", line)

	def test_no_fstring_needs_python_3_12(self):
		"""The kit supports Python 3.9. An f-string whose expression reuses the f-string's own quote parses only on 3.12
		and newer, so on 3.9 to 3.11 the whole module fails to load (seen 18 Dec 2026 in this module)."""
		import ast
		kit = Path(mod_gate.__file__).resolve().parents[2]
		found = []
		for path in [*kit.glob(".tools/**/*.py"), *kit.glob(".claude/**/*.py"), *kit.glob("scripts/*.py")]:
			if ".venv" in path.parts or "node_modules" in path.parts:
				continue
			source = path.read_text(encoding="utf-8", errors="replace")
			try:
				tree = ast.parse(source)
			except SyntaxError:
				continue
			for node in ast.walk(tree):
				if not isinstance(node, ast.JoinedStr):
					continue
				text = ast.get_source_segment(source, node) or ""
				body = text.lstrip("rRbBfFuU")
				quote = body[:3] if body[:3] in ('"""', "'''") else body[:1]
				for value in node.values:
					if isinstance(value, ast.FormattedValue):
						inner = ast.get_source_segment(source, value.value) or ""
						if quote and quote in inner:
							found.append(f"{path.relative_to(kit).as_posix()}:{node.lineno}")
		self.assertEqual(found, [], "f-strings that reuse their own quote need Python 3.12")

	def test_session_line_is_silent_when_everything_matches(self):
		self.installed("4.22.3")
		with self.all_modules:
			self.assertIsNone(mod_gate.session_line(self.root))

	def test_session_line_names_missing_python_packages(self):
		self.installed("4.22.3")
		with unittest.mock.patch("importlib.util.find_spec", side_effect=lambda name: None if name == "PIL" else object()):
			line = mod_gate.session_line(self.root)
		self.assertIn("Pillow", line)
		self.assertIn(sys.executable, line)

	def test_doctor_trusts_the_server_answer_over_the_package_file(self):
		self.installed("4.22.3")
		with unittest.mock.patch.object(mod_gate, "served_version", return_value="4.21.0"):
			item = mod_gate.agent_tools_version_item(self.root)
		self.assertFalse(item.ok)
		self.assertIn("answers 4.21.0", item.detail)
		self.assertIn("first on PATH", item.fix)

	def register_with_args(self, script):
		(self.root / ".mcp.json").write_text(json.dumps({"mcpServers": {"hoi4_agent_tools": {
			"command": sys.executable, "args": [str(script)]}}}), encoding="utf-8")

	def test_the_doctor_starts_the_server_with_its_args(self):
		# HOI4 Agentic Setup registers `node <entry script>`. Started without its args, a bare `node` never answers,
		# and every Setup install waited the whole timeout (19 Dec 2026).
		script = self.root / "server.js"
		script.write_text("", encoding="utf-8")
		self.register_with_args(script)
		started = []

		def fake_popen(argv, **_kwargs):
			started.append(list(argv))
			raise OSError("not started in this test")

		with unittest.mock.patch.object(mod_gate.subprocess, "Popen", side_effect=fake_popen):
			mod_gate.agent_tools_version_item(self.root)
		self.assertEqual(started, [[sys.executable, str(script)]])

	def test_a_server_registered_with_args_answers_its_version_quickly(self):
		script = self.root / "fake_server.py"
		script.write_text(
			"import json, sys\n"
			"sys.stdin.readline()\n"
			"print(json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': {'serverInfo': {'version': '9.9.9'}}}), flush=True)\n"
			"sys.stdin.read()\n", encoding="utf-8")
		self.register_with_args(script)
		started = time.monotonic()
		self.assertEqual(mod_gate.served_version(sys.executable, self.root, args=[str(script)]), "9.9.9")
		self.assertLess(time.monotonic() - started, 10)

	def test_doctor_passes_on_the_pinned_version(self):
		with unittest.mock.patch.object(mod_gate, "served_version", return_value="4.22.3"):
			self.assertTrue(mod_gate.agent_tools_version_item(self.root).ok)


if __name__ == "__main__":
	unittest.main()
