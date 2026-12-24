"""Run a kit command with the Python on this machine that has the kit's packages.

`python` on PATH is often an older Python without them, while another one on the same machine has everything. The command then
reported missing packages and the agent spent minutes installing them again. The order is the one of `.tools/py.sh`.
"""

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

PACKAGES = ("PIL", "numpy", "scipy", "openpyxl")
PROBE = ("import importlib.util, sys; sys.exit(sys.version_info < (3, 9) or "
	f"any(importlib.util.find_spec(name) is None for name in {PACKAGES!r}))")
STARTED = "HOI4_KIT_INTERPRETER"
TOOLS = Path(__file__).resolve().parents[1]


def candidates() -> List[List[str]]:
	named = [[f"python3.{minor}"] for minor in (13, 12, 11, 10)] + [["python3"], ["python"]]
	if os.name != "nt":
		return [[str(TOOLS / ".venv" / "bin" / "python")], *named]
	return [[str(TOOLS / ".venv" / "Scripts" / "python.exe")], *(["py", f"-3.{minor}"] for minor in (13, 12, 11, 10)), *named]


def equipped() -> Optional[List[str]]:
	"""The first Python here that has the packages, or None."""
	for command in candidates():
		if shutil.which(command[0]) is None:
			continue
		try:
			if subprocess.run([*command, "-c", PROBE], stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=False).returncode == 0:
				return command
		except (OSError, subprocess.TimeoutExpired):
			continue
	return None


def hand_over(script: str, arguments: List[str]) -> Optional[int]:
	"""The exit code of the same command under a better Python, or None when this one is right or there is no better one."""
	if os.environ.get(STARTED) or all(importlib.util.find_spec(name) for name in PACKAGES):
		return None
	command = equipped()
	if command is None:
		return None
	sys.stdout.flush()
	return subprocess.call([*command, "-B", script, *arguments], env={**os.environ, STARTED: "1"})


def restart(script: str) -> None:
	"""For a tool that is started directly: leave with the exit code of the better Python, or go on when there is none."""
	code = hand_over(script, sys.argv[1:])
	if code is not None:
		sys.exit(code)
