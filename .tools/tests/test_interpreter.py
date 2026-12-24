"""A kit command started with a Python that lacks the packages goes on with one that has them."""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib import interpreter


class Interpreter(unittest.TestCase):
	def lacking(self):
		return mock.patch.object(interpreter.importlib.util, "find_spec", side_effect=lambda name: None if name == "numpy" else object())

	def test_an_equipped_python_goes_on_itself(self):
		with mock.patch.object(interpreter.importlib.util, "find_spec", return_value=object()), mock.patch.object(interpreter, "equipped") as search:
			self.assertIsNone(interpreter.hand_over("check.py", ["quick"]))
		search.assert_not_called()

	def test_a_bare_python_hands_the_same_command_over_once(self):
		with self.lacking(), mock.patch.object(interpreter, "equipped", return_value=["py", "-3.13"]), \
				mock.patch.object(interpreter.subprocess, "call", return_value=1) as call, mock.patch.dict(os.environ):
			os.environ.pop(interpreter.STARTED, None)
			self.assertEqual(interpreter.hand_over("check.py", ["quick", "--paths", "a b.txt"]), 1, "the exit code comes back")
			self.assertEqual(call.call_args.args[0], ["py", "-3.13", "-B", "check.py", "quick", "--paths", "a b.txt"])
			os.environ.update(call.call_args.kwargs["env"])
			self.assertIsNone(interpreter.hand_over("check.py", ["quick"]), "never in a circle")

	def test_without_a_better_python_the_command_runs_as_it_is(self):
		with self.lacking(), mock.patch.object(interpreter, "equipped", return_value=None), mock.patch.dict(os.environ):
			os.environ.pop(interpreter.STARTED, None)
			self.assertIsNone(interpreter.hand_over("check.py", ["setup"]))

	def test_a_tool_started_directly_works_without_the_packages(self):
		"""As on Ubuntu 24.04: `python3` has no Pillow, the mod's own environment has it."""
		tools = Path(__file__).resolve().parents[1]
		environment = {name: value for name, value in os.environ.items() if name != interpreter.STARTED}
		for tool in ("gfx/gfx.py", "preview/preview.py", "preview/imagegen_page.py"):
			with self.subTest(tool):
				bare = subprocess.run([sys.executable, "-S", "-B", str(tools / tool), "--help"], capture_output=True, text=True,
					encoding="utf-8", errors="replace", env=environment, check=False)
				self.assertEqual(bare.returncode, 0, bare.stderr)

	def test_the_search_skips_a_python_that_fails_the_probe(self):
		with mock.patch.object(interpreter, "candidates", return_value=[["old"], ["good"]]), mock.patch.object(interpreter.shutil, "which", return_value="x"), \
				mock.patch.object(interpreter.subprocess, "run", side_effect=lambda command, **_: subprocess.CompletedProcess(command, command[0] == "old")):
			self.assertEqual(interpreter.equipped(), ["good"])


if __name__ == "__main__":
	unittest.main()
