"""Tests for `.tools/report_fault.py`. No test calls GitHub: `gh` is a recorded fake and `shutil.which` is patched."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import report_fault

HAPPENED = 'hoi4_focus_rewrite answered status "blocked", code FOCUS_GAMEPLAY_REFERENCE_MISSING, for a focus whose reward names an existing idea'
ASKED = "Add focus `ABC_example_focus` with reward `add_ideas = ABC_example_idea` to `common/national_focus/abc.txt`"


class FakeGh:
	"""Stands in for `gh`: answers `auth status` and `issue list`, and records every call."""

	def __init__(self, issues=(), signed_in=True):
		self.issues = list(issues)
		self.signed_in = signed_in
		self.calls = []

	def __call__(self, arguments):
		self.calls.append(list(arguments))
		if arguments[1:3] == ["auth", "status"]:
			return (0, "Logged in") if self.signed_in else (1, "not logged in")
		if arguments[1:3] == ["issue", "list"]:
			return 0, json.dumps(self.issues)
		if arguments[1:3] == ["issue", "create"]:
			return 0, "https://github.com/klimPaskov/hoi4-agent-tools/issues/900\n"
		if arguments[1:3] == ["issue", "comment"]:
			return 0, "https://github.com/klimPaskov/hoi4-agent-tools/issues/7#issuecomment-1\n"
		return 1, "unexpected"


class ReportFaultTest(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory(prefix="rf_")
		self.addCleanup(self.folder.cleanup)
		self.root = Path(self.folder.name) / "workspace"
		self.root.mkdir()
		(self.root / "descriptor.mod").write_text('name="Crimson Tide Reborn"\nversion="1.0"\n', encoding="utf-8")
		self.repro = self.root / "repro.txt"
		self.repro.write_text("hoi4_focus_rewrite { relativePath: common/national_focus/abc.txt, focus: ABC_example_focus }\n", encoding="utf-8")
		home = Path(self.folder.name) / "home"
		home.mkdir()
		self.home = home
		environment = patch.dict(os.environ, {"HOI4_AGENT_HOME": str(home)})
		environment.start()
		self.addCleanup(environment.stop)

	def report(self, *extra, gh=None, have_gh=True, happened=HAPPENED, asked=ASKED, tool="mcp__hoi4_agent_tools__hoi4_focus_rewrite"):
		gh = gh or FakeGh()
		arguments = ["--tool", tool, "--version", "4.23.0", "--asked", asked, "--happened", happened, "--repro", str(self.repro), *extra]
		out = io.StringIO()
		with patch.object(report_fault.shutil, "which", return_value="gh" if have_gh else None), contextlib.redirect_stdout(out):
			status = report_fault.main(arguments, root=self.root, run=gh)
		return status, out.getvalue(), gh

	def test_tools_map_to_their_repositories(self):
		cases = {
			"mcp__hoi4_agent_tools__hoi4_focus_rewrite": report_fault.AGENT_TOOLS,
			"hoi4_event_write": report_fault.AGENT_TOOLS,
			"hoi4.script_validate": report_fault.AGENT_TOOLS,
			"hoi4.image_review": report_fault.IMAGEGEN,
			"mcp__hoi4-imagegen__hoi4_image_icon": report_fault.IMAGEGEN,
			"hoi4_launch": report_fault.LIVE_TOOLS,
			"mcp__hoi4-live__hoi4_explain_error": report_fault.LIVE_TOOLS,
			"hoi4_explain_error": report_fault.AGENT_TOOLS,
			"HOI4 Agentic Setup": report_fault.SETUP,
			".tools/check.py": report_fault.KIT,
			"learn.py": report_fault.KIT,
			"hoi4-focus-trees": report_fault.KIT,
		}
		for tool, repo in cases.items():
			self.assertEqual(report_fault.repository_for(tool), repo, tool)
		self.assertIsNone(report_fault.repository_for("some_other_tool"))

	def test_an_unknown_tool_needs_repo(self):
		status, out, _ = self.report(tool="mystery")
		self.assertEqual(status, 2)
		self.assertIn("--repo", out)

	def test_no_duplicate_prints_a_draft_and_files_nothing(self):
		status, out, gh = self.report()
		self.assertEqual(status, 0)
		self.assertIn(f"repository {report_fault.AGENT_TOOLS}", out)
		self.assertIn("no open duplicate found", out)
		self.assertIn("Title: hoi4_focus_rewrite 4.23.0:", out)
		self.assertIn("## Minimal reproduction", out)
		self.assertIn("show this draft to the user", out)
		searches = [call for call in gh.calls if call[1:3] == ["issue", "list"]]
		self.assertTrue(searches and '"FOCUS_GAMEPLAY_REFERENCE_MISSING"' in searches[0])
		self.assertFalse([call for call in gh.calls if call[1:3] in (["issue", "create"], ["issue", "comment"])])

	def test_a_duplicate_is_named_and_gets_the_comment(self):
		issue = {"number": 7, "title": "focus_rewrite refuses a reward idea", "url": "https://github.com/klimPaskov/hoi4-agent-tools/issues/7"}
		gh = FakeGh(issues=[issue])
		status, out, _ = self.report(gh=gh)
		self.assertEqual(status, 0)
		self.assertIn("already reports this: #7", out)
		self.assertNotIn("Title:", out)
		status, out, gh = self.report("--file", "--user-said", "yes, file it", gh=FakeGh(issues=[issue]))
		self.assertEqual(status, 0)
		self.assertTrue([call for call in gh.calls if call[1:4] == ["issue", "comment", "7"]])
		self.assertFalse([call for call in gh.calls if call[1:3] == ["issue", "create"]])

	def test_filing_needs_the_users_yes_or_the_setting(self):
		status, out, gh = self.report("--file")
		self.assertEqual(status, 1)
		self.assertIn("REFUSED to file", out)
		self.assertFalse([call for call in gh.calls if call[1:3] == ["issue", "create"]])
		(self.home / "settings.json").write_text(json.dumps({"fault_reports_without_asking": True}), encoding="utf-8")
		status, out, gh = self.report("--file")
		self.assertEqual(status, 0)
		create = [call for call in gh.calls if call[1:3] == ["issue", "create"]]
		self.assertTrue(create and report_fault.AGENT_TOOLS in create[0])
		self.assertIn("filed https://github.com/klimPaskov/hoi4-agent-tools/issues/900", out)

	def test_private_text_is_refused(self):
		for happened, expected in (
			("failed on C:\\Users\\someone\\mods\\x\\events\\a.txt", "absolute path"),
			("failed on /home/someone/mods/x/events/a.txt", "absolute path"),
			("the key ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4 was rejected", "token-shaped"),
			("failed in the Crimson Tide Reborn idea file", "this mod's name"),
			("failed in CrimsonTideReborn", "this mod's name"),
		):
			status, out, gh = self.report(happened=happened)
			self.assertEqual(status, 1, happened)
			self.assertIn("REFUSED", out)
			self.assertIn(expected, out)
			self.assertEqual(gh.calls, [], "nothing is searched or filed before the text is clean")

	def test_the_folder_name_counts_as_the_mod_name(self):
		status, out, _ = self.report(asked="Add a focus to the workspace mod")
		self.assertEqual(status, 1)
		self.assertIn("`workspace`", out)

	def test_without_gh_the_link_is_prefilled(self):
		status, out, gh = self.report("--file", "--user-said", "yes", have_gh=False)
		self.assertEqual(status, 0)
		self.assertIn("none was searched", out)
		link = next(line for line in out.splitlines() if line.startswith("https://github.com/"))
		self.assertTrue(link.startswith(f"https://github.com/{report_fault.AGENT_TOOLS}/issues/new?"))
		query = urllib.parse.parse_qs(urllib.parse.urlparse(link).query)
		self.assertIn("FOCUS_GAMEPLAY_REFERENCE_MISSING", query["body"][0])
		self.assertEqual(gh.calls, [])

	def test_gh_signed_out_gives_the_link(self):
		status, out, gh = self.report("--file", "--user-said", "yes", gh=FakeGh(signed_in=False))
		self.assertEqual(status, 0)
		self.assertIn("not signed in", out)
		self.assertFalse([call for call in gh.calls if call[1:3] == ["issue", "create"]])


if __name__ == "__main__":
	unittest.main()
