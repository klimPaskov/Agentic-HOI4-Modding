"""Tests for the game-folder lookup in `.tools/lib/game.py` and the `check.py doctor` report.

Every case uses temporary folders and patched Steam roots, so no real game installation is read.
Run from the repository root: `python -B -m unittest discover -s .tools/tests -p "test_game_dir.py"`.
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from lib import doctor, game


def make_game(folder: Path) -> Path:
	(folder / "common").mkdir(parents=True)
	(folder / "localisation").mkdir()
	return folder


class GameDir(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.root = Path(self.temp.name)
		self.settings = self.root / "local_settings.json"
		self.patches = [patch.object(game, "LOCAL_SETTINGS", self.settings), patch.dict(os.environ, {}, clear=False)]
		for active in self.patches:
			active.start()
		os.environ.pop(game.ENVIRONMENT_VARIABLE, None)

	def tearDown(self):
		for active in reversed(self.patches):
			active.stop()
		self.temp.cleanup()

	def test_steam_library_from_libraryfolders_vdf(self):
		steam = self.root / "Steam"
		library = self.root / "Library Two"
		(steam / "steamapps").mkdir(parents=True)
		escaped = str(library).replace("\\", "\\\\")
		(steam / "steamapps" / "libraryfolders.vdf").write_text(
			'"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"' + escaped + '"\n\t}\n}\n', encoding="utf-8")
		expected = make_game(library / "steamapps" / "common" / "Hearts of Iron IV")
		with patch.object(game, "steam_roots", lambda: iter([steam])):
			self.assertEqual(game.game_dir().resolve(), expected.resolve())
			self.assertIsNone(game.missing_game_dir())

	def test_local_setting_beats_discovery_and_environment_beats_both(self):
		recorded = make_game(self.root / "recorded")
		game.save_local_setting(recorded)
		self.assertEqual(json.loads(self.settings.read_text(encoding="utf-8"))["hoi4_game_dir"], recorded.resolve().as_posix())
		with patch.object(game, "steam_roots", lambda: iter([])):
			self.assertEqual(game.game_dir().resolve(), recorded.resolve())
			os.environ[game.ENVIRONMENT_VARIABLE] = str(self.root / "elsewhere")
			self.assertEqual(game.game_dir(), self.root / "elsewhere")
			self.assertIn("doctor --save-game-dir", game.missing_game_dir() or "")
			self.assertEqual(game.require_game_dir(), 2)

	def test_doctor_records_a_game_folder_and_refuses_a_wrong_one(self):
		recorded = make_game(self.root / "game")
		with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
			self.assertEqual(doctor.run(self.root, save_game_dir=self.root / "not_a_game"), 2)
			doctor.run(self.root, save_game_dir=recorded)
		self.assertEqual(game.local_setting(), Path(recorded.resolve().as_posix()))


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
		self.all_modules = patch("importlib.util.find_spec", return_value=object())

	def tearDown(self):
		import shutil
		shutil.rmtree(self.root, ignore_errors=True)

	def installed(self, version):
		(self.npm / "node_modules/hoi4-agent-tools/package.json").write_text(
			json.dumps({"name": "hoi4-agent-tools", "version": version}), encoding="utf-8")

	def test_session_line_names_the_old_version_and_the_fix(self):
		with self.all_modules:
			line = doctor.session_line(self.root)
		self.assertIn("4.21.0", line)
		self.assertIn("4.22.3", line)
		self.assertIn(doctor.AGENT_TOOLS_FIX, line)
		self.assertIn("never ask again", line)

	def test_session_line_is_silent_when_everything_matches(self):
		self.installed("4.22.3")
		with self.all_modules:
			self.assertIsNone(doctor.session_line(self.root))

	def test_session_line_names_missing_python_packages(self):
		self.installed("4.22.3")
		with patch("importlib.util.find_spec", side_effect=lambda name: None if name == "PIL" else object()):
			line = doctor.session_line(self.root)
		self.assertIn("Pillow", line)
		self.assertIn(sys.executable, line)

	def test_doctor_trusts_the_server_answer_over_the_package_file(self):
		self.installed("4.22.3")
		with patch.object(doctor, "served_version", return_value="4.21.0"):
			item = doctor.mcp_item(self.root)
		self.assertFalse(item.ok)
		self.assertIn("answers 4.21.0", item.detail)
		self.assertIn("first on PATH", item.fix)

	def test_doctor_passes_on_the_pinned_version(self):
		with patch.object(doctor, "served_version", return_value="4.22.3"):
			self.assertTrue(doctor.mcp_item(self.root).ok)


if __name__ == "__main__":
	unittest.main()
