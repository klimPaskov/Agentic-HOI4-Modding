"""The quality check's mypy step runs on every platform, so it can never read as "not run" because of how the files are named.

On Windows the step ended "mypy failed: Source file found twice under different module names" because `audits/mod_gate.py`
imports `audits/mod_plan.py` as a package and from the folder. The step now passes `--explicit-package-bases`, and the strict
files are type clean. The mypy test needs `uvx` and the network on a first run, so it is skipped without `uvx`.
"""

import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import quality


class QualityMypyTests(unittest.TestCase):
	def test_mypy_flags_name_the_package_bases(self) -> None:
		self.assertIn("--explicit-package-bases", quality.MYPY_FLAGS)

	def test_every_strict_group_target_exists(self) -> None:
		for folder, targets in quality.MYPY_GROUPS:
			for target in targets:
				self.assertTrue((quality.REPO_ROOT / folder / target).exists(), f"{folder}/{target}")

	@unittest.skipIf(shutil.which("uvx") is None, "uvx is not installed")
	def test_mypy_runs_and_finds_nothing_in_the_strict_files(self) -> None:
		try:
			findings = quality.mypy_findings(None)
		except quality.ToolUnavailable as error:
			self.fail(f"the mypy step did not run: {error}")
		self.assertEqual([], [f"{f.path}:{f.line} {f.message}" for f in findings])


if __name__ == "__main__":
	unittest.main()
