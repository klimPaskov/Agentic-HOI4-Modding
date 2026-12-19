"""Tests for the game-load record (`.tools/audits/game_load.py`) and its row in the completion gate."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "audits"))

import game_load
import mod_gate

KIT = Path(__file__).resolve().parents[2]
LOG = """[10:00:01][logger.cpp:1] Hearts of Iron IV v1.99.9 (abcd)
[10:00:02][game.cpp:2] Unrelated engine line about a vanilla file common/ideas/00_ideas.txt
[10:00:03][script.cpp:3] events/zorbia_events.txt:12: unknown trigger `foo`
[10:00:04][script.cpp:4] Failed to load common\\national_focus\\zorbia.txt line 4
[10:00:05][script.cpp:5] Bad country ZRB in a list
[10:00:06][script.cpp:6] Event zorb.7 has no title
[10:00:07][x.cpp:7] Something about events/not_in_the_mod.txt
"""


def feature(identifier, **extra):
	row = {"id": identifier, "title": identifier, "phase": "core", "surfaces": ["country"], "depends_on": [], "acceptance": ["it works"], "evidence": ["docs/evidence.md"], "passes": True}
	row.update(extra)
	return row


class ModCase(unittest.TestCase):
	def setUp(self):
		self.folder = tempfile.TemporaryDirectory()
		self.root = Path(self.folder.name) / "zorbia_mod"
		self.root.mkdir()
		self.write("descriptor.mod", 'name="Zorbian Dawn"\nversion="1"\n')
		self.write("events/zorbia_events.txt", "add_namespace = zorb\ncountry_event = { id = zorb.1 }\n")
		self.write("common/national_focus/zorbia.txt", "focus_tree = { id = zorbia }\n")
		self.write("common/country_tags/zorbia_tags.txt", 'ZRB = "countries/Zorbia.txt"\n')
		self.write("docs/evidence.md", "ok")
		(self.root / ".tools").mkdir()
		(self.root / ".tools" / "check.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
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

	def record(self, text=LOG, *extra):
		self.write(".tmp/error.log", text)
		with contextlib.redirect_stdout(io.StringIO()):
			return game_load.main(["record", "--log", str(self.root / ".tmp" / "error.log"), *extra], root=self.root)


class RecordTest(ModCase):
	def test_record_keeps_only_mod_lines(self):
		self.assertEqual(self.record(), 1)
		data = json.loads((self.root / game_load.RECORD).read_text(encoding="utf-8"))
		self.assertEqual(data["mod_line_count"], 4)
		text = "\n".join(data["mod_lines"])
		for kept in ("zorbia_events.txt", "national_focus", "ZRB", "zorb.7"):
			self.assertIn(kept, text)
		self.assertNotIn("00_ideas", text)
		self.assertNotIn("not_in_the_mod", text)
		self.assertEqual(data["other_new_lines"], 3)
		self.assertIn("1.99.9", data["game_version"])
		self.assertEqual(data["files_hash"], game_load.files_hash(self.root))
		self.assertEqual(data["source"], "manual")

	def test_baseline_lines_are_not_counted_as_other(self):
		self.write(".tmp/base.log", "[09:00:00][x] Unrelated engine line about a vanilla file common/ideas/00_ideas.txt\n")
		with contextlib.redirect_stdout(io.StringIO()):
			game_load.main(["record", "--baseline", "--log", str(self.root / ".tmp" / "base.log")], root=self.root)
		self.record(LOG, "--source", "live-tools")
		data = json.loads((self.root / game_load.RECORD).read_text(encoding="utf-8"))
		self.assertEqual(data["other_new_lines"], 2)
		self.assertEqual(data["source"], "live-tools")

	def test_show_prints_the_record(self):
		self.record("[10:00:00][x] all quiet\n")
		out = io.StringIO()
		with contextlib.redirect_stdout(out):
			self.assertEqual(game_load.main(["show"], root=self.root), 0)
		self.assertIn("mod_line_count", out.getvalue())


class GateRowTest(ModCase):
	def ledger(self, live, **extra):
		data = {"schema": mod_gate.SCHEMA, "mod": "Test", "state": "building", "scope": {"phases": [{"id": "core"}], "surfaces": ["country"]},
			"features": [feature("country")], "live_testing": live, "planning": {"tier": "legacy"}}
		data.update(extra)
		self.write("docs/mod/ledger.json", json.dumps(data))

	def install_live_tools(self):
		self.write(".hoi4-mod-setup/state.json", json.dumps({"live_testing": {"provider": "hoi4_live"}}))

	def smoke(self):
		self.write("docs/mod/evidence/smoke.md", "ran")
		return {"passes": True, "evidence": ["docs/mod/evidence/smoke.md", game_load.RECORD.as_posix()], "covers": ["country"], "played": ["ZRB"]}

	def problems(self):
		return mod_gate.evaluate(self.root, {}, run_static=False).problems

	def test_stale_record_fails_after_a_file_change(self):
		self.install_live_tools()
		self.ledger({"run": "yes", "smoke": self.smoke()})
		self.assertTrue(any("no game-load record" in item for item in self.problems()))
		self.record("[10:00:00][x] all quiet\n")
		self.assertEqual(self.problems(), [])
		self.write("events/zorbia_events.txt", "add_namespace = zorb\ncountry_event = { id = zorb.2 }\n")
		found = [item for item in self.problems() if "in-game load" in item]
		self.assertTrue(found and "files changed since the last game-load record" in found[0])
		self.assertIn("check.py game-load record --log <file>", found[0])

	def test_the_smoke_run_must_play_a_mod_country(self):
		self.install_live_tools()
		self.record("[10:00:00][x] all quiet\n")
		for played in (None, [], ["GER"]):
			smoke = self.smoke()
			if played is None:
				del smoke["played"]
			else:
				smoke["played"] = played
			self.ledger({"run": "yes", "smoke": smoke})
			found = [item for item in self.problems() if "player's country" in item]
			self.assertTrue(found and "`live_testing.smoke.played`" in found[0] and "ZRB" in found[0], played)
		smoke = self.smoke()
		smoke["played"] = ["zrb"]
		self.ledger({"run": "yes", "smoke": smoke})
		self.assertEqual(self.problems(), [])

	def test_mod_lines_fail_the_row(self):
		self.install_live_tools()
		self.ledger({"run": "yes", "smoke": self.smoke()})
		self.record()
		self.assertTrue(any("4 error.log line(s) that name the mod" in item for item in self.problems()))

	def test_record_must_be_in_the_smoke_evidence(self):
		self.install_live_tools()
		smoke = self.smoke()
		smoke["evidence"] = ["docs/mod/evidence/smoke.md"]
		self.ledger({"run": "yes", "smoke": smoke})
		self.record("[10:00:00][x] all quiet\n")
		self.assertTrue(any("add `docs/mod/evidence/game-load.json`" in item for item in self.problems()))

	def test_without_live_tools_the_row_only_notes(self):
		smoke = self.smoke()
		smoke["evidence"] = ["docs/mod/evidence/smoke.md"]
		self.ledger({"run": "manual", "smoke": smoke})
		gate = mod_gate.evaluate(self.root, {}, run_static=False)
		self.assertEqual(gate.problems, [])
		self.assertTrue(any("NOT LOADED IN GAME" in note and "manual check" in note for note in gate.notes))
		self.record("[10:00:00][x] all quiet\n")
		gate = mod_gate.evaluate(self.root, {}, run_static=False)
		self.assertFalse(any("NOT LOADED" in note for note in gate.notes))

	def test_mcp_json_counts_as_installed(self):
		self.write(".mcp.json", json.dumps({"mcpServers": {"hoi4_live": {"command": "x"}}}))
		self.assertTrue(game_load.live_tools_installed(self.root))

	def test_run_no_needs_the_users_words_when_installed(self):
		self.ledger({"run": "no"})
		gate = mod_gate.evaluate(self.root, {}, run_static=False)
		self.assertEqual(gate.problems, [])
		self.assertTrue(any("NOT LOADED IN GAME" in note for note in gate.notes))
		self.install_live_tools()
		self.assertTrue(any("live_testing.said" in item for item in self.problems()))
		self.ledger({"run": "no", "said": "skip the game, I will check myself"})
		self.assertEqual(self.problems(), [])


class SkillNamesTheCommandTest(unittest.TestCase):
	def test_skills_name_the_loop_and_the_command(self):
		new_mod = (KIT / ".claude/skills/hoi4-new-mod/SKILL.md").read_text(encoding="utf-8")
		loop = (KIT / ".claude/skills/hoi4-live-playtest/references/load-loop.md").read_text(encoding="utf-8")
		playtest = (KIT / ".claude/skills/hoi4-live-playtest/SKILL.md").read_text(encoding="utf-8")
		self.assertIn("check.py game-load record", new_mod)
		self.assertIn("references/load-loop.md", new_mod)
		self.assertIn("references/load-loop.md", playtest)
		for text in ("check.py game-load record", "hoi4_launch", "since\": \"session", "user_dir_mismatch", "existing_process",
				"game_failed_during_launch", "main_menu_unrecognised", "MAP_ERROR", "timeout"):
			self.assertIn(text, loop)
		self.assertNotIn(";", loop.replace("`", ""))


if __name__ == "__main__":
	unittest.main()
