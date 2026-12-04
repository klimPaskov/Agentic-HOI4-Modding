"""`check.py quick` outside a Git repository says what to do instead of printing a traceback.

Run from the repository root: `python -B -m unittest discover -s .tools/tests -p "test_check_quick.py"`.
"""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

import check


class QuickWithoutGit(unittest.TestCase):
	def test_a_plain_folder_gets_a_next_step(self):
		with tempfile.TemporaryDirectory() as folder, patch.object(check, "REPO_ROOT", Path(folder)):
			errors = io.StringIO()
			with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit) as stopped:
				check.changed_paths()
			self.assertEqual(stopped.exception.code, 2)
			self.assertIn("--paths", errors.getvalue())


if __name__ == "__main__":
	unittest.main()
