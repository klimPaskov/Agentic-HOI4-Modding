"""Tests for the write-tool default (audits/tool_writes.py)."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from audits import tool_writes

GIT = ["git", "-c", "core.autocrlf=false", "-c", "user.name=t", "-c", "user.email=t@example.com"]
EVENT_TOOL = "mcp__hoi4_agent_tools__hoi4_event_write"


def run_git(root: Path, *arguments: str) -> None:
	subprocess.run([*GIT, *arguments], cwd=root, check=True, capture_output=True)


def put(root: Path, relative: str, text: str = "x\n") -> None:
	path = root / relative
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8", newline="\n")


def make_mod(with_tools: bool = True) -> Path:
	"""A temporary mod whose first commit is the kit's install and holds one old event file."""
	root = Path(tempfile.mkdtemp(prefix="twr_"))
	run_git(root, "init", "-q")
	put(root, ".tools/check.py")
	put(root, "events/old.txt")
	if with_tools:
		put(root, ".mcp.json", json.dumps({"mcpServers": {"hoi4_agent_tools": {"command": "x"}}}))
	run_git(root, "add", "-A")
	run_git(root, "commit", "-q", "-m", "install")
	return root


def findings(root: Path):
	return tool_writes.check_findings(root)


class ToolWritesTest(unittest.TestCase):
	def setUp(self):
		self.root = make_mod()
		self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))

	def test_a_bypassed_event_file_is_an_error_naming_the_write_tool(self):
		put(self.root, "events/new.txt")
		rows, note = findings(self.root)
		self.assertIsNone(note)
		self.assertEqual([(row[0], row[1], row[2]) for row in rows], [("WRITE-BYPASS", "error", "events/new.txt")])
		self.assertIn("hoi4_event_write", rows[0][3])
		self.assertIn("- events/new.txt: <why a hand edit is needed>", rows[0][3])
		self.assertIn("docs/mod/hand-edits.md", rows[0][3])

	def test_every_covered_type_names_its_tool(self):
		expected = {
			"common/national_focus/a.txt": "hoi4_focus_rewrite", "common/ideas/a.txt": "hoi4_idea_write",
			"common/characters/a.txt": "hoi4_character_write", "common/decisions/a.txt": "hoi4_decision_write",
			"common/decisions/categories/a.txt": "hoi4_decision_write", "common/technologies/a.txt": "hoi4_tech_write",
			"localisation/english/a_l_english.yml": "hoi4_localisation_write", "history/countries/ABC - Name.txt": "hoi4_country_write",
		}
		for path, tool in expected.items():
			self.assertEqual(tool_writes.tool_for(path), tool, path)
		self.assertIsNone(tool_writes.tool_for("common/scripted_effects/a.txt"))
		self.assertIsNone(tool_writes.tool_for("events/readme.md"))

	def test_an_uncovered_type_and_an_unchanged_file_pass(self):
		put(self.root, "common/scripted_effects/a.txt")
		self.assertEqual(findings(self.root), ([], None))

	def test_a_changed_old_file_is_flagged(self):
		put(self.root, "events/old.txt", "changed\n")
		self.assertEqual([row[2] for row in findings(self.root)[0]], ["events/old.txt"])

	def test_a_recorded_tool_write_passes(self):
		put(self.root, "events/new.txt")
		self.assertEqual(len(findings(self.root)[0]), 1)
		tool_writes.append_record(self.root, "hoi4_event_write", ["events/new.txt"])
		self.assertEqual(findings(self.root)[0], [])

	def test_a_hand_edits_line_passes(self):
		put(self.root, "events/new.txt")
		put(self.root, "localisation/english/a_l_english.yml")
		put(self.root, "docs/mod/hand-edits.md", "# Hand edits\n\n- events/new.txt: the tool refuses a hidden-event namespace\n"
			"- localisation/english/: one bulk import\n- events/other.txt:\n")
		self.assertEqual(findings(self.root)[0], [])
		put(self.root, "events/other.txt")
		self.assertEqual([row[2] for row in findings(self.root)[0]], ["events/other.txt"], "a line without a reason does not count")

	def test_the_check_runs_only_on_the_given_paths_in_quick(self):
		put(self.root, "events/new.txt")
		put(self.root, "events/new2.txt")
		rows, _ = tool_writes.check_findings(self.root, ["events/new2.txt"])
		self.assertEqual([row[2] for row in rows], ["events/new2.txt"])

	def test_a_mod_without_agent_tools_gets_no_finding(self):
		root = make_mod(with_tools=False)
		self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
		put(root, "events/new.txt")
		rows, note = findings(root)
		self.assertEqual(rows, [])
		self.assertIn("hoi4_agent_tools", note)

	def test_the_kit_source_package_is_not_checked(self):
		put(self.root, "CLAUDE_template.md")
		put(self.root, "events/new.txt")
		self.assertEqual(findings(self.root)[0], [])


class HookTest(unittest.TestCase):
	def setUp(self):
		self.root = Path(tempfile.mkdtemp(prefix="twh_"))
		self.addCleanup(lambda: __import__("shutil").rmtree(self.root, ignore_errors=True))

	def hook(self, payload, raw=None):
		stdin = io.StringIO(raw if raw is not None else json.dumps(payload))
		with patch.object(sys, "stdin", stdin), redirect_stdout(io.StringIO()) as out:
			status = tool_writes.main(["--hook", "post-tool"], root=self.root)
		self.assertEqual(status, 0)
		self.output = out.getvalue()
		return tool_writes.recorded(self.root)

	def test_paths_come_from_the_input_and_the_response(self):
		here = str(self.root).replace("\\", "/")
		recorded = self.hook({
			"tool_name": EVENT_TOOL,
			"tool_input": {"relativePath": "events/a.txt", "apply": True, "note": "see common/scripted_effects/x.txt"},
			"tool_response": {"content": [{"type": "text", "text": json.dumps({"status": "ok", "files": [
				f"{here}/localisation/english/a_l_english.yml", "hoi4-agent://workspace/events/b.txt",
				"C:/Games/Hearts of Iron IV/events/vanilla.txt", "common\\ideas\\c.txt"]})}]},
		})
		self.assertEqual(recorded, {"events/a.txt", "localisation/english/a_l_english.yml", "events/b.txt", "common/ideas/c.txt"})
		row = json.loads((self.root / tool_writes.RECORD).read_text(encoding="utf-8").splitlines()[0])
		self.assertEqual(row["tool"], "hoi4_event_write")
		self.assertIn("time", row)

	def test_a_blocked_or_error_result_records_nothing(self):
		for response in ({"content": [{"type": "text", "text": json.dumps({"status": "blocked"})}]},
				json.dumps({"status": "error"}), {"is_error": True, "content": []}):
			self.assertEqual(self.hook({"tool_name": EVENT_TOOL, "tool_input": {"relativePath": "events/a.txt"},
				"tool_response": response}), set())
			note = json.loads(self.output)["hookSpecificOutput"]
			self.assertEqual(note["hookEventName"], "PostToolUse")
			self.assertIn("The file is unchanged", note["additionalContext"])
			self.assertIn("hand-edits.md", note["additionalContext"])
			self.assertIn(".tools/report_fault.py", note["additionalContext"])

	def test_a_refusal_names_its_status_and_code(self):
		self.hook({"tool_name": EVENT_TOOL, "tool_input": {"relativePath": "common/national_focus/a.txt"},
			"tool_response": {"content": [{"type": "text", "text": json.dumps(
				{"status": "blocked", "code": "FOCUS_GAMEPLAY_REFERENCE_MISSING"})}]}})
		self.assertIn("status blocked, code FOCUS_GAMEPLAY_REFERENCE_MISSING", self.output)

	def test_a_refusal_names_blocker_codes_and_never_the_echoed_message(self):
		self.hook({"tool_name": EVENT_TOOL, "tool_input": {"relativePath": "events/a.txt"},
			"tool_response": {"content": [], "structuredContent": {"status": "blocked", "code": "WRITE_BLOCKED",
				"message": "the caller asked for SECRET_ECHO", "blockers": [{"code": "EVENT_ID_TAKEN"}, {"code": "WRITE_BLOCKED"}]}}})
		self.assertIn("code WRITE_BLOCKED, EVENT_ID_TAKEN", self.output)
		self.assertNotIn("SECRET_ECHO", self.output)

	def test_an_ok_write_says_nothing(self):
		self.hook({"tool_name": EVENT_TOOL, "tool_input": {"relativePath": "events/a.txt"},
			"tool_response": json.dumps({"status": "ok"})})
		self.assertEqual(self.output, "")

	def test_a_preview_records_nothing(self):
		self.assertEqual(self.hook({"tool_name": EVENT_TOOL, "tool_input": {"relativePath": "events/a.txt", "apply": False},
			"tool_response": {"status": "ok"}}), set())

	def test_garbage_input_exits_zero(self):
		for raw in ("", "not json", "[1, 2]", json.dumps({"tool_name": EVENT_TOOL, "tool_input": 5, "tool_response": None})):
			self.assertEqual(self.hook(None, raw=raw), set())

	def test_other_tools_are_ignored(self):
		self.assertEqual(self.hook({"tool_name": "mcp__hoi4_agent_tools__hoi4_event_inspect",
			"tool_input": {"relativePath": "events/a.txt"}, "tool_response": "ok"}), set())

	def test_record_by_hand(self):
		with redirect_stdout(io.StringIO()):
			tool_writes.main(["--record", "events/a.txt", "readme.md", "--tool", "hoi4_event_write"], root=self.root)
		self.assertEqual(tool_writes.recorded(self.root), {"events/a.txt"})

	def test_the_shipped_settings_register_the_hook(self):
		settings = json.loads((tool_writes.REPO_ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
		groups = [group for group in settings["hooks"]["PostToolUse"] if group["matcher"] == "mcp__.*__hoi4_.*_(write|rewrite)"]
		self.assertTrue(groups and any("tool-writes --hook post-tool" in hook["command"] for hook in groups[0]["hooks"]))


if __name__ == "__main__":
	unittest.main()
