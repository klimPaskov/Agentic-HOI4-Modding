"""`quality.py --accept-complexity` records complexity limits with a reason per file and never hides another error.

Run from the repository root: `python -B -m unittest discover -s .tools/tests -p "test_quality_accept.py"`.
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

import quality
from lib.report import Finding

COMPLEX = Finding("quality", "QUALITY-COMPLEXITY", "error", ".tools/tool_a.py", 3, "C901 `big` is too complex (20 > 15); new")
UNUSED = Finding("quality", "QUALITY-RUFF", "error", ".tools/tool_a.py", 9, "F401 unused import")
MEASURED = {".tools/tool_a.py": {"C901 big": 20, "PLR0915 big": 60, "F401 x": 1}}


class AcceptComplexity(unittest.TestCase):
	def accept(self, findings):
		with tempfile.TemporaryDirectory() as folder, patch.object(quality, "BASELINE", Path(folder) / "baseline.json"), \
				contextlib.redirect_stdout(io.StringIO()):
			code = quality.accept_complexity(findings, MEASURED, {}, "split it when the file is next changed")
			written = json.loads(quality.BASELINE.read_text(encoding="utf-8")) if quality.BASELINE.is_file() else None
		return code, written

	def test_the_limit_and_the_reason_are_recorded_per_file(self):
		code, written = self.accept([COMPLEX])
		self.assertEqual(code, 0)
		entries = written["entries"][".tools/tool_a.py"]
		self.assertEqual((entries["C901 big"], entries["PLR0915 big"]), (20, 60))
		self.assertNotIn("F401 x", entries)
		self.assertIn("split it when the file is next changed (big)", written["reasons"][".tools/tool_a.py"])

	def test_another_error_blocks_it_and_writes_nothing(self):
		code, written = self.accept([COMPLEX, UNUSED])
		self.assertEqual(code, 1)
		self.assertIsNone(written)


if __name__ == "__main__":
	unittest.main()
