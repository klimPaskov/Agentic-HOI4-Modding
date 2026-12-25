"""`check.py` reads a mod once and keeps what it read: the answers must stay those of a run that keeps nothing.

The fixture mod of `test_audits.py` gets three planted faults: a text key and a picture taken away and a closing
bracket deleted. No check of this package reports the bracket by itself (only `script-validate` with Agent Tools does), so
for it the test holds no more than that both runs read the broken file the same way. `changed`, with the
readings of the run before, must report what a run with `HOI4_CHECK_CACHE=0` reports, including the finding that lies
in another file than the one that changed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List

TOOLS = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "audits"
CHECKS = ("localisation", "asset-wiring", "script-rules", "load-rules")


def git(root: Path, *arguments: str) -> None:
	subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false", *arguments],
		cwd=root, check=True, capture_output=True)


class FastCheck(unittest.TestCase):
	def setUp(self) -> None:
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name) / "mod"
		shutil.copytree(FIXTURES / "mod", self.root)
		for name in ("check.py", "lib", "audits", "gfx/gfx.py", "gfx/settings.json", "gfx/profiles.json"):
			source, target = TOOLS / name, self.root / ".tools" / name
			target.parent.mkdir(parents=True, exist_ok=True)
			if source.is_dir():
				shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"))
			else:
				shutil.copy(source, target)
		(self.root / ".gitignore").write_text(".tools/\n.hoi4-agent/\n", encoding="utf-8")
		git(self.root, "init", "-q")
		git(self.root, "add", "-A")
		git(self.root, "commit", "-qm", "base")

	def check(self, mode: str, cache: str = "1") -> List[str]:
		"""The errors and warnings one run of `check.py` prints."""
		environment: Dict[str, str] = dict(os.environ, HOI4_GAME_DIR=str(FIXTURES / "game"), HOI4_CHECK_CACHE=cache)
		environment.pop("HOI4_CHECK_LOCKED", None)
		completed = subprocess.run([sys.executable, "-B", ".tools/check.py", mode, "--verbose", "--only", *CHECKS], cwd=self.root,
			env=environment, capture_output=True, text=True, encoding="utf-8", errors="replace")
		self.assertIn(completed.returncode, (0, 1), completed.stdout + completed.stderr)
		return sorted(line for line in completed.stdout.splitlines() if ": error " in line or ": warning " in line)

	def test_changed_finds_what_a_run_without_readings_finds(self) -> None:
		self.assertEqual([line for line in self.check("full") if ": error " in line], [])
		for name in ("results", "localisation", "asset-wiring"):
			self.assertTrue((self.root / ".hoi4-agent" / "check-cache" / f"{name}.pickle").is_file(), name)
		localisation = self.root / "localisation" / "english" / "fixture_l_english.yml"
		localisation.write_bytes(localisation.read_bytes().replace(b" fixture_decision: \"Fixture decision\"", b""))
		(self.root / "gfx" / "interface" / "decisions" / "fixture_icon.dds").unlink()
		events = self.root / "events" / "fixture_events.txt"
		text = events.read_bytes().rstrip()
		self.assertTrue(text.endswith(b"}"))
		events.write_bytes(text[:-1])
		expected = self.check("full", cache="0")
		self.assertTrue(any("fixture_decision " in line for line in expected), expected)
		self.assertTrue(any("fixture_icon.dds" in line for line in expected), expected)
		self.assertEqual(self.check("changed"), expected)
		self.assertEqual(self.check("full"), expected)


if __name__ == "__main__":
	unittest.main()
