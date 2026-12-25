"""`check.py full --require-all` fails a check that cannot run, an optional one included, so CI cannot go quiet.

Run from the repository root: `python -B -m unittest discover -s .tools/tests -p "test_check_require_all.py"`.
"""

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

import check


def optional_check_that_cannot_run():
	return check.Check("optional", ("events/",), True, lambda paths: ([], check.Skipped("mypy failed: source file found twice")))


class RequireAll(unittest.TestCase):
	def run_main(self, *arguments, env=None):
		output = io.StringIO()
		with patch.object(check, "CHECKS", (optional_check_that_cannot_run(),)), patch.object(check, "QUICK_ONLY", set()), \
				patch.object(check.setup, "relaunch_in_project_venv", lambda *args: None), \
				patch.dict(check.os.environ, env or {}, clear=False), \
				patch.object(sys, "argv", ["check.py", "full", *arguments]), contextlib.redirect_stdout(output):
			code = check.main()
		return code, output.getvalue()

	def test_an_optional_check_that_cannot_run_is_still_exit_zero_locally(self):
		code, output = self.run_main(env={"HOI4_KIT_REQUIRE_ALL_CHECKS": "0"})
		self.assertEqual(code, 0)
		self.assertIn("optional: not run (optional)", output)

	def test_the_flag_makes_it_a_failure(self):
		code, _output = self.run_main("--require-all")
		self.assertEqual(code, 2)

	def test_the_environment_variable_makes_it_a_failure(self):
		code, _output = self.run_main(env={"HOI4_KIT_REQUIRE_ALL_CHECKS": "1"})
		self.assertEqual(code, 2)

	@unittest.skipUnless((TOOLS.parent / ".github").is_dir(), "an installed mod without the kit's workflows")
	def test_the_validate_workflow_requires_every_check(self):
		workflow = (TOOLS.parent / ".github" / "workflows" / "validate-hoi4-mod-setup-manifests.yml").read_text(encoding="utf-8")
		self.assertIn("check.py full --require-all --only", workflow)


if __name__ == "__main__":
	unittest.main()
