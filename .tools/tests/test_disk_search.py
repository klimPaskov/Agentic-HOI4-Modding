"""Tests for `.tools/audits/disk_search.py`. Run from the mod root: `python -B .tools/tests/test_disk_search.py`."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS / "audits"))
sys.path.insert(0, str(TOOLS))

import disk_search
import model_ceiling


class DiskSearchTest(unittest.TestCase):
	def test_only_a_search_of_a_whole_disk_is_refused(self):
		for command in ("find / -name a.json", "cd x && find /c -name a.png 2>/dev/null | head", 'find "C:/" -name a', "find C:\\ -name a",
				"find /mnt/c -iname a", "sudo find / -type f", "Get-ChildItem C:\\ -Recurse -Filter a.json", "gci -Recurse -Path C:\\"):
			self.assertTrue(disk_search.refusal(command), command)
		for command in ("find . -name a.png", "find /c/mods/mine -name a", "find / -maxdepth 2 -name a", "ls /", "find ~/mods -name a",
				"Get-ChildItem C:\\mods\\mine -Recurse", "echo find / me", 'grep -rn "find / " docs'):
			self.assertEqual(disk_search.refusal(command), "", command)

	def test_a_loop_that_only_waits_is_refused_unless_it_runs_in_the_background(self):
		for command in ("until check.py status | grep -q pass; do sleep 5; done; tail log", "cd x && while ! test -f done.txt; do\n  sleep 2\ndone",
				"while (-not (Test-Path a)) { Start-Sleep -Seconds 5 }", "for i in $(seq 1 55); do [ -f a ] && break; sleep 6; done; ls",
				"for i in {1..50}; do sleep 6; done"):
			self.assertEqual(disk_search.refusal(command), disk_search.WAIT, command)
			self.assertEqual(disk_search.refusal(command, True), "", command)
		for command in ("sleep 2; ls", "while read f; do cat $f; done < list; sleep 1", 'git commit -m "wait while the tide sleeps"', "for i in 1 2; do sleep 1; done", "for i in $(seq 1 5); do echo $i; done; sleep 1"):
			self.assertEqual(disk_search.refusal(command), "", command)

	def test_the_hook_refuses_it_with_the_reason(self):
		out = io.StringIO()
		with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(out):
			model_ceiling.hook_pre_tool(Path(folder), {"session_id": "s", "tool_name": "Bash", "tool_input": {"command": "find / -name a.json"}})
		answer = json.loads(out.getvalue())["hookSpecificOutput"]
		self.assertEqual((answer["permissionDecision"], answer["permissionDecisionReason"]), ("deny", disk_search.REASON))

	def test_an_undo_takes_only_the_own_files(self):
		for command in ("rm -rf map history localisation/english/map_landmass_l_english.yml && git status --short", "rm -r ./common/", "cd C:/mods/isle && rm -rf history/countries",
				"Remove-Item -Recurse -Force events", "git clean -fd", "git reset --hard HEAD~1", "git checkout -- .", "rm -rf ."):
			self.assertEqual(disk_search.refusal(command), disk_search.UNDO, command)
		for command in ("rm -rf .tmp/map", "cd .tmp/trial && rm -rf map history", "rm history/countries/ISL.txt", "rm -rf gfx/interface/isle_window", "git checkout -- common/ideas/isle.txt",
				"git reset -q", "git stash list", "rm -f map/isle.bmp && ls history", "grep -r map history"):
			self.assertEqual(disk_search.refusal(command), "", command)


if __name__ == "__main__":
	unittest.main()
