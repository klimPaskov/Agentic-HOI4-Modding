"""A check that did not run is never printed as passed: no counts, a reason, and a total on the last lines.

Run from the repository root: `python -B -m unittest discover -s .tools/tests -p "test_check_not_run.py"`.
"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

import check
from lib.report import Finding

NO_GAME = "Hearts of Iron IV was not found at /nowhere. Set HOI4_GAME_DIR to the game folder"


def made(name, run):
	return check.Check(name, ("events/",), True, run)


def passing(name="passes"):
	return made(name, lambda paths: ([], None))


def crashing(paths):
	raise RuntimeError("boom")


class NotRun(unittest.TestCase):
	def run_checks(self, checks, *arguments):
		output = io.StringIO()
		with patch.object(check, "CHECKS", tuple(checks)), patch.object(check, "QUICK_ONLY", set()), \
				patch.object(check.setup, "relaunch_in_project_venv", lambda *args: None), \
				patch.object(sys, "argv", ["check.py", *arguments]), contextlib.redirect_stdout(output):
			code = check.main()
		return code, output.getvalue()

	def test_a_missing_tool_is_not_run_in_full_mode(self):
		missing = made("missing", check.run_report_tool("missing", "audits/no_such_audit.py"))
		code, output = self.run_checks([passing(), missing], "full")
		self.assertEqual(code, 2)
		self.assertNotIn("missing: 0 error", output)
		self.assertIn("missing: not run: audits/no_such_audit.py exited 2", output)
		self.assertIn("passes: 0 error", output)
		self.assertIn("checks: 1 of 2 ran, 1 did not run (not a pass): missing: ", output)

	def test_a_crash_is_not_run_in_quick_mode(self):
		code, output = self.run_checks([made("crashes", crashing)], "quick", "--paths", "events/a.txt")
		self.assertEqual(code, 2)
		self.assertNotIn("0 error", output)
		self.assertIn("crashes: not run: RuntimeError: boom", output)
		self.assertIn("checks: 0 of 1 ran, 1 did not run (not a pass): crashes: RuntimeError: boom", output)

	def test_an_unavailable_optional_check_is_not_run_and_keeps_the_exit_status(self):
		optional = made("service", check.run_report_tool("service", "audits/no_such_audit.py", optional=True))
		code, output = self.run_checks([passing(), optional], "quick", "--paths", "events/a.txt")
		self.assertEqual(code, 0)
		self.assertNotIn("service: 0 error", output)
		self.assertIn("service: not run (optional): ", output)
		self.assertIn("checks: 1 of 2 ran, 1 did not run (not a pass): service: ", output)
		self.assertNotIn("check.py setup", output)

	def test_checks_with_one_cause_share_one_reason_on_the_total_line(self):
		def without_game(name):
			return made(name, lambda paths: ([], f"audits/{name}.py exited 2: {NO_GAME}"))
		code, output = self.run_checks([without_game("first"), without_game("second")], "full")
		self.assertEqual(code, 2)
		self.assertIn("checks: 0 of 2 ran, 2 did not run (not a pass): first, second: "
			"Hearts of Iron IV was not found at /nowhere\n", output)

	def test_a_partial_run_keeps_its_findings_and_says_it_is_incomplete(self):
		found = Finding("half", "X-1", "error", "events/a.txt", 1, "bad")
		code, output = self.run_checks([made("half", lambda paths: ([found], "second part exited 1"))], "full")
		self.assertEqual(code, 2)
		self.assertIn("half: 1 error, 0 warning, 0 review (incomplete: second part exited 1)", output)
		self.assertIn("checks: 0 of 1 ran, 1 did not run", output)

	def test_a_full_run_has_no_total_line(self):
		code, output = self.run_checks([passing()], "full")
		self.assertEqual(code, 0)
		self.assertEqual(output, "passes: 0 error, 0 warning, 0 review\ncheck.py full: PASSED, exit 0: 0 errors\n")

	def test_the_last_line_states_the_result_and_exit_code_so_a_tail_shows_it(self):
		# A test run piped `check.py full` through `tail -50` and read exit 0 from the pipe after 163 errors (18 Dec 2026).
		found = Finding("half", "X-1", "error", "events/a.txt", 1, "bad")
		code, output = self.run_checks([made("half", lambda paths: ([found], None)), made("crashes", crashing)], "full")
		self.assertEqual(code, 2)
		self.assertEqual(output.splitlines()[-1], "check.py full: FAILED, exit 2: 1 error, 1 check did not run")
		code, output = self.run_checks([made("half", lambda paths: ([found], None))], "full")
		self.assertEqual((code, output.splitlines()[-1]), (1, "check.py full: FAILED, exit 1: 1 error"))
		optional = made("service", check.run_report_tool("service", "audits/no_such_audit.py", optional=True))
		code, output = self.run_checks([passing(), optional], "quick", "--paths", "events/a.txt")
		self.assertEqual(code, 0)
		self.assertEqual(output.splitlines()[-1],
			"check.py quick: INCOMPLETE (a check that did not run is not a pass), exit 0: 1 check did not run")

	def test_the_json_report_lists_what_did_not_run(self):
		optional = made("service", check.run_report_tool("service", "audits/no_such_audit.py", optional=True))
		with tempfile.TemporaryDirectory() as folder:
			destination = Path(folder) / "report.json"
			self.run_checks([made("crashes", crashing), optional], "full", "--json", str(destination))
			report = json.loads(destination.read_text(encoding="utf-8"))
		self.assertEqual(sorted(report["not_run"]), ["crashes", "service"])
		self.assertEqual(report["failures"], ["crashes: could not run: RuntimeError: boom"])


if __name__ == "__main__":
	unittest.main()
