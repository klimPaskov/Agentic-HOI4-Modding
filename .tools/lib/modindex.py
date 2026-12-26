"""The shared file index of the repository checks: one walk per run, and per-file readings kept on disk.

Two costs made a check of a large mod take minutes: every check walked the folders again, and every
run opened and parsed every file again (on Windows each open also wakes the virus scanner).

- `tree(root)` walks a folder once and keeps size and modification time of every file. `check.py`
  saves that snapshot and hands it to the checks it starts (`HOI4_CHECK_SNAPSHOT`), so none of them
  walks again.
- `Store` keeps what a check read out of one file, under `.hoi4-agent/check-cache/`, and reuses it
  while the file's size and time are unchanged. A change of the check's own code drops its store. It is
  written during the run too, so a check that is stopped for running too long goes on where it was.

A store holds plain values only (`load_plain`), and only what one file says by itself. Everything that compares files is computed again in
every run, so the findings are the same with and without the store. `HOI4_CHECK_CACHE=0` turns the
stores off.

Standard library only; runs on Python 3.9 or newer.
"""

from __future__ import annotations

import atexit
import contextlib
import hashlib
import os
import pickle
import re
import sys
import time
from fnmatch import fnmatchcase
from pathlib import Path
from typing import IO, Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

SNAPSHOT_VARIABLE = "HOI4_CHECK_SNAPSHOT"
CACHE_VARIABLE = "HOI4_CHECK_CACHE"
CACHE_FOLDER = Path(".hoi4-agent") / "check-cache"
LEFTOVER = re.compile(r"\.([1-9]\d{0,8})\.tmp$")  # `<store>.<process>.tmp`
# Never part of a mod's content, and large.
SKIPPED_FOLDERS = {".git", "__pycache__", "node_modules", ".venv", "check-cache"}
FOLD = os.name == "nt"  # Windows names match without regard to case
SAVE_SECONDS = 30.0  # a store is also written this often during a run, so a run that is cut off keeps its readings

Signature = Tuple[int, int]  # size, modification time in nanoseconds


class _PlainValues(pickle.Unpickler):
	"""The kept files lie inside the mod, so a mod from someone else can bring one along: nothing in it may name code."""

	def find_class(self, module: str, name: str) -> Any:
		raise pickle.UnpicklingError(f"a kept file may hold plain values only, not {module}.{name}")


def load_plain(handle: IO[bytes]) -> Any:
	"""`pickle.load` for str, numbers, bool, None, bytes, tuple, list, dict and sets; anything else is refused."""
	return _PlainValues(handle).load()


def _running(pid: int) -> bool:
	if sys.platform == "win32":  # `os.kill` would end the process here, whatever the signal
		import ctypes
		kernel = ctypes.WinDLL("kernel32", use_last_error=True)
		kernel.OpenProcess.restype = ctypes.c_void_p
		handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
		if not handle:
			return ctypes.get_last_error() == 5  # access denied: it is there
		code = ctypes.c_ulong()
		answered = kernel.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
		kernel.CloseHandle(ctypes.c_void_p(handle))
		return not answered or code.value == 259  # STILL_ACTIVE
	try:
		os.kill(pid, 0)
	except ProcessLookupError:
		return False
	except OSError:
		pass
	return True


def remove_leftovers(folder: Path) -> None:
	"""Remove the half-written files of processes that are gone."""
	for path in folder.glob("*.tmp"):
		match = LEFTOVER.search(path.name)
		if match and not _running(int(match.group(1))):
			try:
				path.unlink()
			except OSError:
				pass


def _fold(text: str) -> str:
	return text.lower() if FOLD else text


def _is_link(entry: "os.DirEntry[str]") -> bool:
	"""A symbolic link, or on Windows a junction (a reparse point; `is_junction` needs Python 3.12)."""
	return entry.is_symlink() or bool(getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x400)


def walk(root: Path) -> Dict[str, Signature]:
	"""Every file below `root` as `{relative POSIX path: (size, mtime_ns)}`."""
	files: Dict[str, Signature] = {}
	# Each folder to read, with the real paths of itself and the folders above it: a link back to one of them
	# would never end. Other links to one folder are all listed, as each of their paths can be the mod's own.
	pending: List[Tuple[str, str, Tuple[str, ...]]] = [("", str(root), (_fold(os.path.realpath(root)),))]
	while pending:
		prefix, folder, above = pending.pop()
		try:
			entries = os.scandir(folder)
		except OSError:
			continue
		with entries:
			for entry in entries:
				name = prefix + entry.name
				try:
					if entry.is_dir():
						if entry.name not in SKIPPED_FOLDERS and name != ".claude/worktrees":
							real = _fold(os.path.realpath(entry.path) if _is_link(entry) else os.path.join(above[-1], entry.name))
							if real not in above:
								pending.append((name + "/", entry.path, above + (real,)))
						continue
					status = entry.stat()
				except OSError:
					continue
				files[name] = (status.st_size, status.st_mtime_ns)
	return files


class Tree:
	"""The files of one folder, answering what `rglob`, `glob` and `is_file` answered."""

	def __init__(self, root: Path, files: Dict[str, Signature]) -> None:
		self.root = root
		self.files = files
		self._ordered: Optional[List[Tuple[str, str]]] = None
		self._folded: Optional[Dict[str, str]] = None

	def ordered(self) -> List[Tuple[str, str]]:
		"""(folded path, path), in the order `sorted()` gives `Path` objects."""
		if self._ordered is None:
			self._ordered = sorted(((_fold(name), name) for name in self.files), key=lambda row: row[0].split("/"))
		return self._ordered

	def under(self, folder: str = "", pattern: str = "*", recursive: bool = True) -> List[Path]:
		"""The files below `folder` whose name matches `pattern`, sorted."""
		prefix = _fold(folder.strip("/") + "/") if folder.strip("/") else ""
		wanted = _fold(pattern)
		suffix = wanted[1:] if wanted.startswith("*") and not any(c in wanted[1:] for c in "*?[") else None
		found = []
		for folded, name in self.ordered():
			if not folded.startswith(prefix):
				continue
			if not recursive and "/" in folded[len(prefix):]:
				continue
			base = folded.rsplit("/", 1)[-1]
			if base.endswith(suffix) if suffix is not None else fnmatchcase(base, wanted):
				found.append(self.root / name)
		return found

	def lookup(self, relative_path: str) -> Optional[str]:
		"""The stored spelling of a file, or None when there is no such file."""
		if relative_path in self.files:
			return relative_path
		if not FOLD:
			return None
		if self._folded is None:
			self._folded = {name.lower(): name for name in self.files}
		return self._folded.get(relative_path.lower())

	def has(self, relative_path: str) -> bool:
		return self.lookup(relative_path) is not None

	def signature(self, path: Path) -> Optional[Signature]:
		try:
			name = path.relative_to(self.root).as_posix()
		except ValueError:
			return None
		stored = self.lookup(name)
		return self.files[stored] if stored is not None else None


_TREES: Dict[str, Tree] = {}


def tree(root: Path) -> Tree:
	"""The tree of `root`: from the snapshot of the calling `check.py`, else walked once in this process."""
	key = _fold(str(root))
	if key not in _TREES:
		files = None
		snapshot = os.environ.get(SNAPSHOT_VARIABLE, "")
		if snapshot:
			with contextlib.suppress(Exception):  # without a usable snapshot the folder is walked
				with open(snapshot, "rb") as handle:
					stored_root, stored = load_plain(handle)
				if _fold(stored_root) == key:
					files = stored
		_TREES[key] = Tree(root, walk(root) if files is None else files)
	return _TREES[key]


def save_snapshot(root: Path, destination: Path) -> Tree:
	"""Walk `root` now and write the snapshot the checks of this run read."""
	current = Tree(root, walk(root))
	_TREES[_fold(str(root))] = current
	with open(destination, "wb") as handle:
		pickle.dump((str(root), current.files), handle, protocol=pickle.HIGHEST_PROTOCOL)
	return current


# Written by the tools themselves or never read as mod content: a change here does not make a result old.
UNTRACKED = (".tmp/", ".hoi4-agent/check-cache/")


def fingerprint(current: Tree) -> str:
	"""One digest of every file's name, size and time: equal digests mean the mod did not change."""
	digest = hashlib.sha256()
	for name in sorted(current.files):
		if not name.startswith(UNTRACKED):
			digest.update(f"{name}\0{current.files[name]}\n".encode("utf-8", "surrogatepass"))
	return digest.hexdigest()


def code_version(sources: Sequence[object]) -> str:
	"""A digest of the code that reads the files, so a changed rule never meets an old reading."""
	digest = hashlib.sha256(f"{sys.version_info[:2]}".encode())
	for source in (__file__, *sources):
		try:
			digest.update(Path(str(source)).read_bytes())
		except OSError:
			digest.update(b"-")
	return digest.hexdigest()


def game_version(game: Path) -> str:
	"""Changes when the installed game is patched or gains a DLC."""
	parts = [str(game)]
	for name in ("launcher-settings.json", "checksum.txt", "common", "events", "history", "interface", "localisation",
			"localisation/english", "gfx", "sound", "music", "dlc", "integrated_dlc", "documentation"):
		try:
			status = (game / name).stat()
			parts.append(f"{name}:{status.st_size}:{status.st_mtime_ns}")
		except OSError:
			parts.append(f"{name}:-")
	return "|".join(parts)


class Store:
	"""What one check read out of single files, kept between runs."""

	def __init__(self, root: Path, name: str, sources: Sequence[object], stamp: str = "") -> None:
		self.root = root
		self.enabled = os.environ.get(CACHE_VARIABLE, "") != "0"
		self.path = root / CACHE_FOLDER / f"{name}.pickle"
		self.version = code_version(sources) + stamp  # `stamp`: what else the readings depend on (the game)
		self.rows: Dict[Tuple[str, str], Tuple[Any, Any]] = {}
		self.used: Set[Tuple[str, str]] = set()
		self.changed = False
		self.saved_at = time.monotonic()
		if not self.enabled:
			return
		try:
			with open(self.path, "rb") as handle:
				version, rows = load_plain(handle)
			if version == self.version and isinstance(rows, dict):
				self.rows = rows
		except Exception:  # noqa: BLE001 - a missing or damaged store only means reading the files again
			self.rows = {}

	def get(self, kind: str, path: Path, read: Callable[[Path], Any]) -> Any:
		"""`read(path)`, or its stored result while the file is unchanged."""
		if not self.enabled:
			return read(path)
		signature = tree(self.root).signature(path)
		if signature is None:  # outside the mod: the game, whose readings go through `whole`
			return read(path)
		return self.whole(kind, path.relative_to(self.root).as_posix(), signature, lambda: read(path))

	def whole(self, kind: str, name: str, stamp: Any, build: Callable[[], Any]) -> Any:
		"""`build()`, or its stored result while `stamp` is unchanged."""
		if not self.enabled:
			return build()
		key = (kind, name)
		self.used.add(key)
		row = self.rows.get(key)
		if row is not None and row[0] == stamp:
			return row[1]
		value = build()
		self.rows[key] = (stamp, value)
		self.changed = True
		if time.monotonic() - self.saved_at >= SAVE_SECONDS:
			self.save(prune=False)  # the readings not asked for yet are still good
		return value

	def save(self, prune: bool = True) -> None:
		"""Write the store when something changed. `prune` drops readings this run never asked for (their
		files are gone); a run that looked at a few files only keeps them."""
		if not self.enabled or not (self.changed or prune and self.used and len(self.used) != len(self.rows)):
			return
		rows = {key: row for key, row in self.rows.items() if key in self.used} if prune else self.rows
		self.saved_at = time.monotonic()
		temporary = self.path.with_suffix(f".{os.getpid()}.tmp")
		try:
			self.path.parent.mkdir(parents=True, exist_ok=True)
			ignore = self.path.parent / ".gitignore"
			if not ignore.exists():
				ignore.write_text("*\n", encoding="utf-8")
			remove_leftovers(self.path.parent)
			with open(temporary, "wb") as handle:
				pickle.dump((self.version, rows), handle, protocol=pickle.HIGHEST_PROTOCOL)
			os.replace(temporary, self.path)
			self.changed = False
		except OSError:
			try:
				temporary.unlink()
			except OSError:
				pass


def files(store: Optional[Store], root: Path, folder: str, pattern: str = "*", recursive: bool = True) -> List[Path]:
	"""The files below `root/folder`, sorted: from the shared tree for the mod a check reads as a tool (`store`
	is set for it), else from the disk, so importing a check and changing files under it stays safe."""
	if store is not None and root == store.root:
		return tree(root).under(folder, pattern, recursive)
	base = root / folder
	if not base.is_dir():
		return []
	return sorted(base.rglob(pattern) if recursive else base.glob(pattern))


def open_store(root: Path, name: str, sources: Sequence[object], game: Path) -> Store:
	"""The store of one audit's run over `root`, written when the process ends."""
	store = Store(root, name, [*sources, Path(__file__).with_name("clausewitz.py"), Path(__file__).with_name("localisation.py")],
		game_version(game))
	atexit.register(store.save)
	return store


def reading(store: Optional[Store], kind: str, path: Path, read: Callable[[Path], Any]) -> Any:
	"""`read(path)`, through the store when there is one."""
	return read(path) if store is None else store.get(kind, path, read)


def kept(store: Optional[Store], kind: str, stamp: Any, build: Callable[[], Any]) -> Any:
	"""A result about many files at once (the installed game), kept while `stamp` is unchanged."""
	return build() if store is None else store.whole(kind, "", stamp, build)
