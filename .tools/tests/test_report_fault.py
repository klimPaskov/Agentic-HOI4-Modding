"""Tests for `.tools/report_fault.py`. No test calls GitHub: `gh` is a recorded fake and `shutil.which` is patched."""

from __future__ import annotations

import contextlib
import io
import json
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
			return 0, "https://github.com/hoops-mccann-dev/hoi4-agent-tools/issues/900\n"
		if arguments[1:3] == ["issue", "comment"]:
			return 0, "https://github.com/hoops-mccann-dev/hoi4-agent-tools/issues/7#issuecomment-1\n"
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
		(self.root / "common" / "country_tags").mkdir(parents=True)
		(self.root / "common" / "country_tags" / "zz_tags.txt").write_text('QRV = "countries/Qarvia.txt"\n', encoding="utf-8")
		(self.root / "events").mkdir()
		(self.root / "events" / "qarvia.txt").write_text("add_namespace = qarvia_story\n", encoding="utf-8")

	def setting(self, value):
		(self.root / ".hoi4-agent").mkdir(exist_ok=True)
		(self.root / ".hoi4-agent" / "settings.json").write_text(json.dumps({report_fault.SETTING: value}), encoding="utf-8")

	def filed(self, gh):
		return [call for call in gh.calls if call[1:3] in (["issue", "create"], ["issue", "comment"])]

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
		self.assertIn("run again with --file", out)
		searches = [call for call in gh.calls if call[1:3] == ["issue", "list"]]
		self.assertTrue(searches and '"FOCUS_GAMEPLAY_REFERENCE_MISSING"' in searches[0])
		self.assertFalse([call for call in gh.calls if call[1:3] in (["issue", "create"], ["issue", "comment"])])

	def test_the_body_carries_the_improvement_loop_signature(self):
		status, out, _ = self.report()
		self.assertEqual(status, 0)
		self.assertIn("loop-signature: fault|hoi4.focus_rewrite|FOCUS_GAMEPLAY_REFERENCE_MISSING", out)
		self.assertEqual(report_fault.loop_key(report_fault.IMAGEGEN, "mcp__hoi4_imagegen__generate", "it hung, no code", ""), "")
		self.assertEqual(report_fault.loop_key(report_fault.IMAGEGEN, "mcp__x__generate_image", "IMAGE_TIMEOUT after 60 s", ""),
			"fault|generate_image|IMAGE_TIMEOUT")

	def test_a_project_set_up_under_an_earlier_repository_owner_keeps_its_version(self):
		(self.root / ".hoi4-mod-setup").mkdir()
		(self.root / ".hoi4-mod-setup" / "state.json").write_text(json.dumps({"source": {
			"repository": "earlier-owner/Agentic-HOI4-Modding", "resolved_revision": "0123456789abcdef0123456789abcdef01234567"}}), encoding="utf-8")
		status, out, _ = self.report()
		self.assertEqual(status, 0)
		self.assertIn("kit 0123456789ab", out)
		self.assertNotIn("earlier-owner", out)

	def test_the_body_has_expected_and_a_fixed_value_environment(self):
		(self.root / ".hoi4-mod-setup").mkdir()
		(self.root / ".hoi4-mod-setup" / "state.json").write_text(json.dumps({"source": {
			"repository": "hoops-mccann-dev/Agentic-HOI4-Modding", "resolved_revision": "0123456789abcdef0123456789abcdef01234567"}}), encoding="utf-8")
		with patch.dict(report_fault.os.environ, {"CLAUDECODE": "1"}):
			status, out, _ = self.report("--expected", "The focus is written with its reward.")
		self.assertEqual(status, 0)
		self.assertIn("## Expected\n\nThe focus is written with its reward.", out)
		self.assertRegex(out, r"## Environment\n\nOS (windows|macos|linux|other), agent client claude_code, kit 0123456789ab\n")
		if report_fault.platform.node():
			self.assertNotIn(report_fault.platform.node(), out.split("## Environment")[1].split("##")[0])
		status, out, _ = self.report("--agent-client", "codex")
		self.assertIn("The tool does what was asked", out)
		self.assertIn("agent client codex", out)

	def test_a_duplicate_is_named_and_gets_the_comment(self):
		issue = {"number": 7, "title": "focus_rewrite refuses a reward idea", "url": "https://github.com/hoops-mccann-dev/hoi4-agent-tools/issues/7"}
		gh = FakeGh(issues=[issue])
		status, out, _ = self.report(gh=gh)
		self.assertEqual(status, 0)
		self.assertIn("already reports this: #7", out)
		self.assertNotIn("Title:", out)
		status, out, gh = self.report("--file", "--user-said", "yes, file it", gh=FakeGh(issues=[issue]))
		self.assertEqual(status, 0)
		self.assertTrue([call for call in gh.calls if call[1:4] == ["issue", "comment", "7"]])
		self.assertFalse([call for call in gh.calls if call[1:3] == ["issue", "create"]])

	def test_the_setting_is_on_by_default_and_filing_reports_the_link(self):
		status, out, gh = self.report("--file")
		self.assertEqual(status, 0)
		create = [call for call in gh.calls if call[1:3] == ["issue", "create"]]
		self.assertTrue(create and report_fault.AGENT_TOOLS in create[0])
		self.assertIn("FILED the issue", out)
		self.assertIn("tell the user now", out)
		self.assertIn("https://github.com/hoops-mccann-dev/hoi4-agent-tools/issues/900", out)
		self.assertIn(f"set {report_fault.SETTING} to false", out, "the first filing says how to turn it off")
		rows = report_fault.ledger_rows(self.root)
		self.assertEqual(len(rows), 1)
		self.assertTrue(rows[0]["url"].endswith("/issues/900"))
		status, out, _ = self.report("--file", happened="hoi4_focus_rewrite answered status blocked with code FOCUS_LAYOUT_OVERLAP")
		self.assertEqual(status, 0)
		self.assertIn("FILED", out)
		self.assertNotIn(f"set {report_fault.SETTING} to false", out, "the way to turn it off is said once")

	def test_with_the_setting_off_filing_needs_the_users_yes(self):
		self.setting(False)
		status, out, gh = self.report("--file")
		self.assertEqual(status, 1)
		self.assertIn("NOT FILED", out)
		self.assertIn("## What happened", out, "the draft is shown for the user")
		self.assertEqual(self.filed(gh), [])
		status, out, gh = self.report("--file", "--user-said", "yes, report it")
		self.assertEqual(status, 0)
		self.assertTrue(self.filed(gh))

	def test_one_issue_per_fault_signature(self):
		self.assertEqual(self.report("--file")[0], 0)
		status, out, gh = self.report("--file", "--user-said", "yes")
		self.assertEqual(status, 1)
		self.assertIn("already filed from this workspace", out)
		self.assertIn("issues/900", out)
		self.assertEqual(self.filed(gh), [])

	def test_a_daily_cap_per_workspace(self):
		for number in range(report_fault.DAILY_CAP):
			status, _, _ = self.report("--file", happened=f"answered status blocked with code EXAMPLE_FAULT_{number}A")
			self.assertEqual(status, 0)
		status, out, gh = self.report("--file", "--user-said", "yes", happened="answered status blocked with code EXAMPLE_FAULT_ZZ")
		self.assertEqual(status, 1)
		self.assertIn("already filed from this workspace today", out)
		self.assertIn("/issues/new?", out, "the user still gets a link")
		self.assertEqual(self.filed(gh), [])

	def test_private_text_is_refused(self):
		for happened, expected in (
			("failed on C:\\Users\\someone\\mods\\x\\events\\a.txt", "absolute path"),
			("failed on /home/someone/mods/x/events/a.txt", "absolute path"),
			("the key ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4 was rejected", "token-shaped"),
			("failed in the Crimson Tide Reborn idea file", "this mod's name"),
			("failed in CrimsonTideReborn", "this mod's name"),
			("failed for QRV when the focus fires", "own content `QRV`"),
			("failed for event qarvia_story.4", "own content `qarvia_story`"),
		):
			status, out, gh = self.report("--file", "--user-said", "yes, file everything", happened=happened)
			self.assertEqual(status, 1, happened)
			self.assertIn("REFUSED", out)
			self.assertIn(expected, out)
			self.assertEqual(gh.calls, [], "nothing is searched or filed before the text is clean")
			self.assertEqual(report_fault.ledger_rows(self.root), [])

	def test_no_flag_or_setting_bypasses_the_private_text_check(self):
		self.setting(True)
		status, out, gh = self.report("--file", "--user-said", "yes", "--repo", report_fault.AGENT_TOOLS, happened="crash in /Users/someone/mod")
		self.assertEqual(status, 1)
		self.assertEqual(gh.calls, [])
		source = Path(report_fault.__file__).read_text(encoding="utf-8")
		self.assertNotRegex(source, r"add_argument\(\"--(force|skip|allow|no-check|override)", "no flag may switch the check off")

	def test_the_folder_name_counts_as_the_mod_name(self):
		status, out, _ = self.report(asked="Add a focus to the workspace mod")
		self.assertEqual(status, 1)
		self.assertIn("`workspace`", out)

	def test_without_gh_the_link_is_prefilled(self):
		status, out, gh = self.report("--file", have_gh=False)
		self.assertEqual(status, 0)
		self.assertIn("none was searched", out)
		link = next(line for line in out.splitlines() if line.startswith("https://github.com/"))
		self.assertTrue(link.startswith(f"https://github.com/{report_fault.AGENT_TOOLS}/issues/new?"))
		query = urllib.parse.parse_qs(urllib.parse.urlparse(link).query)
		self.assertIn("FOCUS_GAMEPLAY_REFERENCE_MISSING", query["body"][0])
		self.assertEqual(gh.calls, [])

	def test_gh_signed_out_gives_the_link(self):
		status, out, gh = self.report("--file", gh=FakeGh(signed_in=False))
		self.assertEqual(status, 0)
		self.assertIn("not signed in", out)
		self.assertFalse([call for call in gh.calls if call[1:3] == ["issue", "create"]])


if __name__ == "__main__":
	unittest.main()
