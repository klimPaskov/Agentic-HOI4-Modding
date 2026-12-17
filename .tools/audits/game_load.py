"""The game-load record: did the game load this mod, and which error.log lines name it?

    python -B .tools/check.py game-load record --log <file> [--source live-tools|manual] [--baseline]
    python -B .tools/check.py game-load show

`record` reads a copy of error.log (or the text saved from the HOI4 Live Tools `hoi4_logs` call), keeps the lines that
name a file of this mod, the mod's folder name or descriptor name, one of its country tags or one of its event
namespaces, and writes `docs/mod/evidence/game-load.json`: the time, the game version line if the log has one, the hash
of the mod's game files, the kept lines and their count, how many other new lines there were, and the source. With
`--baseline` the log is a run of the game without the mod: its lines are saved to `game-load-baseline.json` and are not
counted as the mod's own.

The completion gate (`mod_gate.py`, row `live_testing`) calls `record_problem`: the record must match the current files
and hold zero mod lines. Run the loop in `hoi4-live-playtest/references/load-loop.md`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set

REPO_ROOT = Path(__file__).resolve().parents[2]
RECORD = Path("docs/mod/evidence/game-load.json")
BASELINE = Path("docs/mod/evidence/game-load-baseline.json")
MOD_TEXT_DIRS = ("common", "events", "history", "localisation", "interface", "map")
MOD_TEXT_SUFFIXES = (".txt", ".yml", ".gui", ".gfx", ".asset")
PATH_DIRS = ("common", "events", "history", "localisation", "localization", "interface", "map", "gfx", "music", "sound", "portraits", "docs")
PATH_TOKEN = re.compile(r"((?:" + "|".join(PATH_DIRS) + r")[/\\][^\s\"'<>|:*?]+)", re.IGNORECASE)
STAMP = re.compile(r"^\s*(?:\[[^\]]*\]:?\s*)+")
VERSION_LINE = re.compile(r"(?i)(?:version|hearts of iron iv).{0,60}?\d+\.\d+(?:\.\d+)?")
MAX_KEPT = 200
MAX_LINE = 300
SOURCES = ("live-tools", "manual")


def now() -> str:
	return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def files_hash(root: Path) -> str:
	"""Hash of the mod's game text files and its descriptor: the content a game start reads."""
	digest = hashlib.sha256()
	paths: List[Path] = []
	for folder in MOD_TEXT_DIRS:
		base = root / folder
		if base.is_dir():
			paths += [path for path in sorted(base.rglob("*")) if path.is_file() and path.suffix.lower() in MOD_TEXT_SUFFIXES]
	for name in ("descriptor.mod",):
		if (root / name).is_file():
			paths.append(root / name)
	for path in paths:
		digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\x00" + path.read_bytes() + b"\x00")
	return digest.hexdigest()


def read_json(path: Path) -> Optional[Dict[str, Any]]:
	try:
		data = json.loads(path.read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return None
	return data if isinstance(data, dict) else None


def strip_stamp(line: str) -> str:
	return STAMP.sub("", line).strip()


def mod_names(root: Path) -> Set[str]:
	"""The mod's folder name and its descriptor name, when long enough to be a safe match."""
	names = {root.name}
	descriptor = root / "descriptor.mod"
	if descriptor.is_file():
		match = re.search(r'^\s*name\s*=\s*"([^"]+)"', descriptor.read_text(encoding="utf-8-sig", errors="replace"), re.MULTILINE)
		if match:
			names.add(match.group(1))
	return {name for name in names if len(name) >= 4}


def mod_tags(root: Path) -> Set[str]:
	tags: Set[str] = set()
	folder = root / "common" / "country_tags"
	if folder.is_dir():
		for path in folder.glob("*.txt"):
			for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
				match = re.match(r'^\s*([A-Z][A-Z0-9]{2})\s*=\s*"', line)
				if match:
					tags.add(match.group(1))
	return tags


def mod_namespaces(root: Path) -> Set[str]:
	spaces: Set[str] = set()
	folder = root / "events"
	if folder.is_dir():
		for path in folder.rglob("*.txt"):
			for match in re.finditer(r"^\s*add_namespace\s*=\s*([A-Za-z0-9_]+)", path.read_text(encoding="utf-8-sig", errors="replace"), re.MULTILINE):
				spaces.add(match.group(1))
	return spaces


class Matcher:
	def __init__(self, root: Path) -> None:
		self.root = root
		self.names = [name.lower() for name in mod_names(root)]
		tags = mod_tags(root)
		spaces = mod_namespaces(root)
		self.tags = re.compile(r"(?<![A-Za-z0-9_])(?:" + "|".join(sorted(tags)) + r")(?![A-Za-z0-9_])") if tags else None
		self.spaces = re.compile(r"(?<![A-Za-z0-9_.])(?:" + "|".join(re.escape(item) for item in sorted(spaces)) + r")\.\d") if spaces else None

	def names_file(self, line: str) -> bool:
		for token in PATH_TOKEN.findall(line):
			relative = token.replace("\\", "/").rstrip(".,;)]")
			if (self.root / relative).exists():
				return True
		return False

	def keeps(self, line: str) -> bool:
		lower = line.lower()
		if any(name in lower for name in self.names):
			return True
		if self.names_file(line):
			return True
		return bool((self.tags and self.tags.search(line)) or (self.spaces and self.spaces.search(line)))


def log_lines(path: Path) -> List[str]:
	return [line.rstrip() for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines() if line.strip()]


def baseline_set(root: Path) -> Set[str]:
	data = read_json(root / BASELINE)
	return {str(item) for item in data.get("lines", [])} if data and isinstance(data.get("lines"), list) else set()


def make_record(root: Path, lines: Sequence[str], source: str) -> Dict[str, Any]:
	matcher = Matcher(root)
	kept = [line for line in lines if matcher.keeps(line)]
	known = baseline_set(root)
	others = [line for line in lines if not matcher.keeps(line) and strip_stamp(line) not in known]
	version = next((line.strip()[:MAX_LINE] for line in lines if VERSION_LINE.search(line)), "")
	return {"time": now(), "game_version": version, "files_hash": files_hash(root), "source": source,
		"mod_line_count": len(kept), "mod_lines": [line.strip()[:MAX_LINE] for line in kept[:MAX_KEPT]],
		"other_new_lines": len(others), "baseline_used": bool(known)}


def write_json(path: Path, data: Dict[str, Any]) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_bytes((json.dumps(data, indent="\t", ensure_ascii=False) + "\n").encode("utf-8"))


def live_tools_installed(root: Path) -> bool:
	"""HOI4 Live Tools is set up for this mod: HOI4 Agentic Setup's install state names a provider, or `.mcp.json` lists it."""
	state = read_json(root / ".hoi4-mod-setup" / "state.json") or {}
	live = state.get("live_testing")
	if isinstance(live, dict) and str(live.get("provider") or "none") != "none":
		return True
	servers = (read_json(root / ".mcp.json") or {}).get("mcpServers")
	return isinstance(servers, dict) and any(re.sub(r"[-_]", "", str(name).lower()) == "hoi4live" for name in servers)


NEXT_STEP = ("run the Live Tools loop of `hoi4-live-playtest` (references/load-loop.md): `hoi4_launch` with debug and restart, "
	"`hoi4_logs` for the error log since the session, save the lines to a file, then `python -B .tools/check.py game-load "
	"record --log <file>`; fix the mod lines and repeat until none names the mod")


def record_state(root: Path) -> str:
	"""`missing`, `stale` (files changed since the record), `dirty` (mod lines left) or `clean`."""
	data = read_json(root / RECORD)
	if data is None:
		return "missing"
	if data.get("files_hash") != files_hash(root):
		return "stale"
	return "clean" if data.get("mod_line_count") == 0 else "dirty"


def record_problem(root: Path) -> Optional[str]:
	state = record_state(root)
	if state == "clean":
		return None
	if state == "missing":
		why = f"no game-load record ({RECORD.as_posix()}): the game has not loaded this mod"
	elif state == "stale":
		why = "the mod's files changed since the last game-load record"
	else:
		count = (read_json(root / RECORD) or {}).get("mod_line_count")
		why = f"the last game-load record has {count} error.log line(s) that name the mod"
	return f"in-game load: {why}. Next: {NEXT_STEP}"


def record(root: Path, log: Path, source: str, baseline: bool) -> int:
	if not log.is_file():
		print(f"game-load: no such log file: {log}")
		return 2
	lines = log_lines(log)
	if baseline:
		write_json(root / BASELINE, {"time": now(), "lines": sorted({strip_stamp(line) for line in lines})})
		print(f"game-load: baseline of {len(lines)} line(s) saved to {BASELINE.as_posix()}; use a log of a start without the mod")
		return 0
	data = make_record(root, lines, source)
	write_json(root / RECORD, data)
	print(f"game-load: {data['mod_line_count']} line(s) name the mod, {data['other_new_lines']} other new line(s); saved to {RECORD.as_posix()}")
	for line in data["mod_lines"][:20]:
		print(f"  {line}")
	if data["mod_line_count"]:
		print("game-load: fix these lines in the mod, load the game again (it reads mod files only at start) and record again")
		return 1
	return 0


def show(root: Path) -> int:
	data = read_json(root / RECORD)
	if data is None:
		print(f"game-load: no record at {RECORD.as_posix()}")
		return 1
	print(json.dumps(data, indent=2, ensure_ascii=False))
	print(f"game-load: record is {record_state(root)} for the current files")
	return 0


def main(argv: Optional[Sequence[str]] = None, root: Path = REPO_ROOT) -> int:
	parser = argparse.ArgumentParser(prog="check.py game-load", description=(__doc__ or "").split("\n\n")[0])
	sub = parser.add_subparsers(dest="action", required=True)
	rec = sub.add_parser("record", help="record the mod lines of an error.log copy")
	rec.add_argument("--log", required=True, type=Path, help="a copy of error.log, or the lines saved from hoi4_logs")
	rec.add_argument("--source", choices=SOURCES, default="manual", help="live-tools when the agent ran the loop, manual otherwise")
	rec.add_argument("--baseline", action="store_true", help="the log is a start without the mod; its lines are not the mod's")
	sub.add_parser("show", help="print the last record")
	arguments = parser.parse_args(argv)
	if arguments.action == "record":
		return record(root, arguments.log, arguments.source, arguments.baseline)
	return show(root)


if __name__ == "__main__":
	raise SystemExit(main())
