"""No benchmark story in installed files: a live demo builds the benchmark mod from one prompt and must not copy kit content.

Run from the mod root: `python -B .tools/tests/test_no_benchmark_leak.py`.
"""

import os
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INSTALLED = (".claude", ".codex", ".tools", "docs", "hoi4_wiki", "AGENTS_template.md", "CLAUDE_template.md",
	"interface", "common", "events", "localisation", "gfx")
PATTERN = re.compile("|".join(["at" + "lant", "pos" + "eidon", "surf" + "acing", r"\b" + "AT" + "L" + r"\b"]), re.IGNORECASE)


def tracked_files():
	try:
		out = subprocess.run(["git", "ls-files", "-z", "--", *INSTALLED], cwd=ROOT, capture_output=True, check=True).stdout
		names = [n for n in out.decode("utf-8").split("\0") if n]
		if names:
			return [ROOT / n for n in names]
	except (OSError, subprocess.CalledProcessError):
		pass
	found = []
	for entry in INSTALLED:
		path = ROOT / entry
		if path.is_file():
			found.append(path)
		for base, _, files in os.walk(path):
			found.extend(Path(base) / f for f in files)
	return found


class NoBenchmarkLeak(unittest.TestCase):
	def test_installed_files_hold_no_benchmark_content(self):
		hits = []
		for path in tracked_files():
			if not path.is_file():
				continue
			data = path.read_bytes()
			if b"\0" in data:
				continue
			for number, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
				if PATTERN.search(line):
					hits.append(f"{path.relative_to(ROOT).as_posix()}:{number}: {line.strip()[:120]}")
		self.assertEqual(hits, [], "benchmark content in installed files:\n" + "\n".join(hits))


if __name__ == "__main__":
	unittest.main()
