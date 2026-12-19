"""Replay tests for `.tools/py.sh`: it runs the first Python that has the kit's packages, not the first one found.

Seen on 17 Dec 2026: a new Python 3.15 without Pillow became the Windows default (`py -3`), and every hook ran the
checks on it. Each case builds stand-in interpreters (shell scripts) on a PATH that holds nothing else, copies py.sh
into a fresh `.tools/` folder, and reads which stand-in ran.
Run from the repository root: `python -B -m unittest discover -s .tools/tests -p "test_py_sh.py"`.
"""

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

PY_SH = Path(__file__).resolve().parents[1] / "py.sh"
SH = shutil.which("sh")
# The stand-in answers py.sh's two probes (version, packages) and otherwise reports that it ran.
STAND_IN = """#!/bin/sh
case "$*" in
  *find_spec*) printf '%s\\n' "$MISSING"; [ -z "$MISSING" ] ;;
  *version_info*) [ "$NEW_ENOUGH" = yes ] ;;
  *) echo "RAN $NAME $*" ;;
esac
"""


@unittest.skipIf(SH is None, "needs a POSIX sh (Git Bash on Windows)")
class PyShChoosesAPythonWithThePackages(unittest.TestCase):
	def setUp(self):
		self.root = Path(tempfile.mkdtemp())
		self.bin = self.root / "bin"
		self.bin.mkdir()
		(self.root / ".tools").mkdir()
		shutil.copy(PY_SH, self.root / ".tools" / "py.sh")
		self.windows = False

	def tearDown(self):
		shutil.rmtree(self.root, ignore_errors=True)

	def stand_in(self, path: Path, name: str, missing: str = "", new_enough: bool = True):
		"""A fake interpreter: `missing` names the packages it lacks (empty: it has them all)."""
		body = STAND_IN.replace("$MISSING", missing).replace("$NEW_ENOUGH", "yes" if new_enough else "no").replace("$NAME", name)
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(body, encoding="utf-8", newline="\n")
		path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

	def py_launcher(self, versions):
		"""A fake Windows `py`: `versions` maps a flag such as `-3.13` or `-3` to the packages that Python lacks."""
		cases = "".join(f'  "{flag}") MISSING="{missing}" ;;\n' for flag, missing in versions.items())
		script = f"""#!/bin/sh
flag=$1
shift
case "$flag" in
{cases}  *) exit 103 ;;
esac
case "$*" in
  *find_spec*) printf '%s\\n' "$MISSING"; [ -z "$MISSING" ] ;;
  *version_info*) exit 0 ;;
  *) echo "RAN py $flag $*" ;;
esac
"""
		path = self.bin / "py"
		path.write_text(script, encoding="utf-8", newline="\n")
		path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
		self.windows = True

	def run_py_sh(self):
		# PATH holds only the stand-ins (py.sh needs no other program), so no real Python can be found.
		environment = {"PATH": str(self.bin), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
		if self.windows:
			environment["OS"] = "Windows_NT"
		script = (self.root / ".tools" / "py.sh").as_posix()
		return subprocess.run([SH, script, "-B", "check.py", "quick"], env=environment, capture_output=True, text=True,
			timeout=60)

	def test_the_windows_default_without_packages_is_passed_over(self):
		self.py_launcher({"-3": "PIL numpy scipy openpyxl", "-3.13": ""})
		result = self.run_py_sh()
		self.assertIn("RAN py -3.13 -B check.py quick", result.stdout)
		self.assertEqual(result.stderr, "")

	def test_an_empty_newer_python_first_on_path_is_passed_over(self):
		self.stand_in(self.bin / "python3", "python3", missing="PIL numpy")
		self.stand_in(self.bin / "python3.12", "python3.12")
		result = self.run_py_sh()
		self.assertIn("RAN python3.12", result.stdout)

	def test_the_mods_own_venv_comes_first(self):
		venv = self.root / ".tools" / ".venv" / "bin" / "python"
		self.stand_in(venv, "venv")
		self.stand_in(self.bin / "python3.13", "python3.13")
		result = self.run_py_sh()
		self.assertIn("RAN venv", result.stdout)

	def test_without_packages_it_still_runs_and_says_what_to_do(self):
		self.stand_in(self.bin / "python3", "python3", missing="PIL scipy")
		result = self.run_py_sh()
		self.assertIn("RAN python3", result.stdout)
		self.assertIn("missing: PIL scipy", result.stderr)
		self.assertIn("check.py setup", result.stderr)

	def test_only_a_too_old_python_is_refused(self):
		self.stand_in(self.bin / "python3", "python3", new_enough=False)
		result = self.run_py_sh()
		self.assertEqual(result.returncode, 127)
		self.assertIn("No Python 3.9 or newer", result.stderr)


if __name__ == "__main__":
	unittest.main()
