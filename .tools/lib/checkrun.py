"""How `check.py` runs: at low priority, one run at a time for a mod, and with results kept for the next caller.

Twenty helpers in one mod used to start twenty whole-mod checks. Now a second caller waits for the run
that is going, and each check whose files did not change since is answered from what that run found.

Standard library only; runs on Python 3.9 or newer.
"""

from __future__ import annotations

import errno
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Iterator, List, Optional, Sequence, Set

from lib.modindex import CACHE_FOLDER
from lib.report import Finding, relative

LOCKED_VARIABLE = "HOI4_CHECK_LOCKED"  # the mod whose lock a parent process already holds
LOCK_WAIT_SECONDS = 1800
NAME_TOKEN = re.compile(r"[A-Za-z0-9_.\-]{5,}")
HELD_ERRORS = {errno.EACCES, errno.EAGAIN, errno.EDEADLK}  # what `flock` and `msvcrt.locking` raise for a held lock


def lower_priority() -> None:
	"""Run below normal priority, with every process this one starts, so a check never stalls the person at the PC."""
	try:
		if sys.platform == "win32":
			import ctypes
			kernel = ctypes.windll.kernel32
			kernel.GetCurrentProcess.restype = ctypes.c_void_p
			kernel.SetPriorityClass(ctypes.c_void_p(kernel.GetCurrentProcess()), 0x4000)  # BELOW_NORMAL_PRIORITY_CLASS
		else:
			os.nice(5)
	except (OSError, AttributeError, ImportError):
		pass


def _try_lock(handle: IO[bytes]) -> bool:
	"""False only while another run holds the lock. A file system without locks answers True: run without one."""
	try:
		if sys.platform == "win32":
			import msvcrt
			handle.seek(0)
			msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
		else:
			import fcntl
			fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
	except OSError as error:
		return error.errno not in HELD_ERRORS
	return True


@contextmanager
def one_run(root: Path) -> Iterator[None]:
	"""Hold the mod's check lock. The system frees it when its process ends, so a killed run blocks nobody."""
	if os.environ.get(LOCKED_VARIABLE) == str(root):
		yield
		return
	try:
		path = root / CACHE_FOLDER / "run.lock"
		path.parent.mkdir(parents=True, exist_ok=True)
		ignore = path.parent / ".gitignore"
		if not ignore.exists():
			ignore.write_text("*\n", encoding="utf-8")
		handle = open(path, "a+b")
	except OSError:
		yield  # a read-only mod: nothing to share, so nothing to wait for
		return
	with handle:
		started, told = time.monotonic(), False
		while not _try_lock(handle):
			if time.monotonic() - started > LOCK_WAIT_SECONDS:
				print("check: the other run holds the mod for too long; running beside it", file=sys.stderr)
				break
			if not told:
				print("check: another check of this mod is running; waiting for it", file=sys.stderr, flush=True)
				told = True
			time.sleep(0.2)
		before = os.environ.get(LOCKED_VARIABLE)
		os.environ[LOCKED_VARIABLE] = str(root)
		try:
			yield
		finally:  # closing the file releases the lock
			if before is None:
				os.environ.pop(LOCKED_VARIABLE, None)
			else:
				os.environ[LOCKED_VARIABLE] = before


def within(root: Path, findings: Sequence[Finding], paths: Optional[Sequence[str]]) -> List[Finding]:
	"""The findings located in `paths` (files or folders of the mod); all of them without paths."""
	if not paths:
		return list(findings)
	wanted = []
	for path in paths:
		name = relative((root / path).resolve()) if (root / path).exists() else relative(path)
		wanted.append(name.rstrip("/").lower())
	return [finding for finding in findings
		if finding.path and any(finding.path.lower() == p or finding.path.lower().startswith(p + "/") for p in wanted)]


def changed_names(root: Path, paths: Sequence[str]) -> Set[str]:
	"""Names that stand in the changed lines of these files (old and new), and the files' own names.

	A finding elsewhere that names one of them refers to the change: a removed localisation key is reported
	at the script that asks for it, a removed picture at the sprite that declares it.
	"""
	names: Set[str] = set()
	for path in paths:
		names.update((Path(path).name, Path(path).stem))
	command = ["git", "-c", "core.quotepath=false", "diff", "HEAD", "-U0", "--no-color", "--no-ext-diff", "--", *paths]
	untracked = ["git", "-c", "core.quotepath=false", "ls-files", "--others", "--exclude-standard", "-z", "--", *paths]
	try:
		for start in range(0, len(paths), 100):  # the Windows command line is short
			part = paths[start:start + 100]
			diff = subprocess.run(command[:command.index("--") + 1] + list(part), cwd=root, capture_output=True, encoding="utf-8", errors="replace")
			for line in diff.stdout.splitlines():
				if line[:1] in "+-" and not line.startswith(("+++", "---")):
					names.update(NAME_TOKEN.findall(line))
			new = subprocess.run(untracked[:untracked.index("--") + 1] + list(part), cwd=root, capture_output=True, encoding="utf-8", errors="replace")
			for name in filter(None, new.stdout.split("\0")):
				if (root / name).suffix.lower() in (".txt", ".yml", ".gui", ".gfx", ".asset"):
					names.update(NAME_TOKEN.findall((root / name).read_text(encoding="utf-8", errors="replace")))
	except OSError:
		pass
	# Only words shaped like an identifier; `value` or `every` would tie a change to half the mod.
	return {name.strip(".-") for name in names if "_" in name or "." in name.strip(".-")}


def referring(findings: Sequence[Finding], names: Set[str]) -> List[Finding]:
	"""Errors and warnings whose message names one of `names`."""
	return [finding for finding in findings
		if finding.level != "review" and any(token.strip(".-") in names for token in NAME_TOKEN.findall(finding.message))]
