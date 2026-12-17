"""Environment report for `.tools/check.py doctor`: what the checks need and how to fix each gap.

Each item is `required` (a check cannot run without it) or `optional` (its check is skipped with a
notice). The report reads the machine and writes nothing, except `--save-game-dir`, which records the
game folder in the machine-local `.tools/local_settings.json`.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import List, NamedTuple, Optional, Sequence

from lib import game

PYTHON_MODULES = (
	("PIL", "Pillow", "gfx and asset tools"),
	("numpy", "numpy", "gfx checks"),
	("scipy", "scipy", "gfx checks"),
	("openpyxl", "openpyxl", "spreadsheet tools and exports"),
)
INSTALL_REQUIREMENTS = "python -m pip install -r .tools/requirements.txt"
IGNORED_PATHS = (".tmp/", ".tools/local_settings.json")


class Item(NamedTuple):
	name: str
	ok: bool
	required: bool
	detail: str
	fix: str


def python_items() -> List[Item]:
	version = sys.version_info
	items = [Item("python", version >= (3, 9), True, f"{version.major}.{version.minor}.{version.micro} at {sys.executable}",
		"install Python 3.9 or newer")]
	for module, package, used_by in PYTHON_MODULES:
		present = importlib.util.find_spec(module) is not None
		items.append(Item(package, present, True, f"needed by the {used_by}", INSTALL_REQUIREMENTS))
	return items


def game_item() -> Item:
	root = game.game_dir()
	if game.is_game_dir(root):
		return Item("game folder", True, True, root.as_posix(), "")
	return Item("game folder", False, True, f"not found at {root.as_posix()}",
		f"set {game.ENVIRONMENT_VARIABLE}, or run `python -B .tools/check.py doctor --save-game-dir <folder>`")


def executable_item(name: str, required: bool, purpose: str, fix: str) -> Item:
	found = shutil.which(name)
	return Item(name, found is not None, required, found or f"not on PATH ({purpose})", fix)


AGENT_TOOLS_PACKAGE = "hoi4-agent-tools"
AGENT_TOOLS_FIX = "python -I .tools/mcp/bootstrap_hoi4_agent_tools.py"


def agent_tools_pin(repo_root: Path) -> Optional[str]:
	"""The Agent Tools version this kit pins (`PACKAGE_VERSION` in the bootstrap), or None."""
	try:
		text = (repo_root / ".tools/mcp/bootstrap_hoi4_agent_tools.py").read_text(encoding="utf-8")
	except OSError:
		return None
	match = re.search(r'^PACKAGE_VERSION = "([0-9][^"]*)"', text, re.M)
	return match.group(1) if match else None


def agent_tools_command(repo_root: Path) -> Optional[str]:
	"""The command `.mcp.json` starts for `hoi4_agent_tools`, or None."""
	try:
		servers = json.loads((repo_root / ".mcp.json").read_text(encoding="utf-8")).get("mcpServers", {})
		return str(servers["hoi4_agent_tools"]["command"])
	except (OSError, ValueError, KeyError, TypeError, AttributeError):
		return None


def installed_package_version(found: str) -> Optional[str]:
	"""Offline and fast: the version of the npm package a resolved command starts (the Windows shim folder's
	node_modules, or the package that a symlinked command points into)."""
	shim = Path(found)
	candidates = [shim.parent / "node_modules" / AGENT_TOOLS_PACKAGE, shim.resolve().parent]
	for start in candidates:
		for folder in (start, *start.parents):
			manifest = folder / "package.json"
			if not manifest.is_file():
				continue
			try:
				data = json.loads(manifest.read_text(encoding="utf-8"))
			except (OSError, ValueError):
				continue
			if data.get("name") == AGENT_TOOLS_PACKAGE:
				return str(data.get("version") or "") or None
	return None


def served_version(found: str, repo_root: Path, timeout: float = 90) -> Optional[str]:
	"""Start the server the way a client does, send `initialize` and return the version it answers itself."""
	hello = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18",
		"capabilities": {}, "clientInfo": {"name": "check-doctor", "version": "1"}}}) + "\n"
	environment = {**os.environ, "HOI4_AGENT_TOOLS_PROFILES": "all"}
	try:
		process = subprocess.Popen([found], cwd=repo_root, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
			stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
	except OSError:
		return None
	try:
		assert process.stdin is not None and process.stdout is not None
		process.stdin.write(hello)
		process.stdin.flush()
		answer: List[str] = []
		reader = threading.Thread(target=lambda: answer.append(process.stdout.readline()), daemon=True)
		reader.start()
		reader.join(timeout)
		for line in answer:
			try:
				info = (json.loads(line).get("result") or {}).get("serverInfo") or {}
			except (ValueError, AttributeError):
				continue
			if info.get("version"):
				return str(info["version"])
		return None
	finally:
		process.kill()


def version_older(found: str, wanted: str) -> bool:
	numbers = lambda text: [int(part) for part in re.findall(r"\d+", text)[:3]]
	return numbers(found) < numbers(wanted)


def mcp_item(repo_root: Path, start_server: bool = True) -> Item:
	"""Check the HOI4 Agent Tools that `.mcp.json` really starts: the command resolves on PATH, and the version it
	answers itself (or, without `start_server`, the installed package's version) is the kit's pin. An older copy first
	on PATH is the usual cause of a difference."""
	command = agent_tools_command(repo_root)
	if command is None:
		return Item("HOI4 Agent Tools", False, False, "no hoi4_agent_tools server in .mcp.json (changed-file script validation)",
			f"install it with HOI4 Agentic Setup or `{AGENT_TOOLS_FIX}`")
	found = shutil.which(command) or (command if Path(command).is_file() else None)
	if found is None:
		return Item("HOI4 Agent Tools", False, False, f"`{command}` not found (changed-file script validation)",
			f"install it with HOI4 Agentic Setup or `{AGENT_TOOLS_FIX}`")
	pin = agent_tools_pin(repo_root)
	version = (served_version(found, repo_root) if start_server else None) or installed_package_version(found)
	if pin and version and version != pin:
		return Item("HOI4 Agent Tools", False, False, f"{found} answers {version}, this kit pins {pin}" + (
			" (an older copy comes first on PATH, or the install is old)" if version_older(version, pin) else ""),
			f"`{AGENT_TOOLS_FIX}`, then make sure its folder comes first on PATH (`where {command}` on Windows, "
			f"`command -v {command}` elsewhere, lists every copy) and start a new session")
	return Item("HOI4 Agent Tools", True, False, f"{found} ({version or 'version unknown'})", "")


def session_line(repo_root: Path) -> Optional[str]:
	"""One line for the session-start hook when the tools are outdated, else None. Offline and without a delay: it
	reads the installed package and the Python modules, and starts nothing."""
	notes = []
	command = agent_tools_command(repo_root)
	found = command and (shutil.which(command) or (command if Path(command).is_file() else None))
	pin = agent_tools_pin(repo_root)
	if found and pin:
		version = installed_package_version(found)
		if version and version != pin:
			notes.append(f"HOI4 Agent Tools at {found} is {version}, this kit pins {pin} (fix: `{AGENT_TOOLS_FIX}`, "
				f"then put its folder first on PATH and start a new session)")
	missing = [package for module, package, _ in PYTHON_MODULES if importlib.util.find_spec(module) is None]
	if missing:
		notes.append(f"the Python the hooks start ({sys.executable}) lacks {', '.join(missing)} (fix: `{INSTALL_REQUIREMENTS}` "
			"with that Python, or `python -B .tools/check.py setup`)")
	if not notes:
		return None
	return ("Outdated tools: " + "; ".join(notes) + ". Tell the user once, name the version and the fix, and work on "
		"with what runs: never fake what a missing tool would do and never ask again.")


def server_config_path(repo_root: Path) -> Path:
	"""Return the configuration file the HOI4 Agent Tools server reads (its documented lookup order)."""
	try:
		entry = json.loads((repo_root / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["hoi4_agent_tools"]
		configured = str(entry.get("env", {}).get("HOI4_AGENT_CONFIG", ""))
	except (OSError, ValueError, KeyError, AttributeError):
		configured = ""
	configured = configured or os.environ.get("HOI4_AGENT_CONFIG", "")
	if configured:
		return Path(configured)
	if os.environ.get("APPDATA"):
		return Path(os.environ["APPDATA"]) / "hoi4-agent-tools" / "config.json"
	base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
	return Path(base) / "hoi4-agent-tools" / "config.json"


def same_path(left: Path, right: Path) -> bool:
	return os.path.normcase(str(left.resolve())) == os.path.normcase(str(right.resolve()))


def workspace_item(repo_root: Path) -> Item:
	"""Check that the server can select this mod: no configuration, or a modRoots entry or workspace that covers it."""
	config = server_config_path(repo_root)
	fix = f"add {repo_root.parent.as_posix()} to `modRoots` (or this mod to `workspaces`) in {config.as_posix()}"
	if not config.is_file():
		return Item("HOI4 Agent Tools workspace", True, False, "no server configuration; the server selects this mod from its folder", "")
	try:
		settings = json.loads(config.read_text(encoding="utf-8"))
		roots = [Path(str(root)) for root in settings.get("modRoots", [])]
		workspaces = [Path(str(entry.get("root", ""))) for entry in settings.get("workspaces", []) if entry.get("kind", "mod") == "mod"]
	except (OSError, ValueError, AttributeError):
		return Item("HOI4 Agent Tools workspace", False, False, f"cannot read {config.as_posix()}", fix)
	covered = any(same_path(repo_root.parent, root) for root in roots) or any(same_path(repo_root, root) for root in workspaces)
	return Item("HOI4 Agent Tools workspace", covered, False,
		f"registered in {config.as_posix()}" if covered else f"this mod is not a workspace in {config.as_posix()} (changed-file script validation)",
		"" if covered else fix)

def ignore_item(repo_root: Path) -> Item:
	try:
		completed = subprocess.run(["git", "check-ignore", "--no-index", *IGNORED_PATHS], cwd=repo_root,
			capture_output=True, text=True, timeout=30)
	except (OSError, subprocess.SubprocessError):
		return Item("git ignores", False, False, "git is not available", "install Git")
	ignored = set(completed.stdout.split())
	missing = [path for path in IGNORED_PATHS if path not in ignored]
	return Item("git ignores", not missing, False, "ok" if not missing else "not ignored: " + ", ".join(missing),
		"add " + " and ".join(missing) + " to .gitignore" if missing else "")


def run(repo_root: Path, extra: Sequence[Item] = (), save_game_dir: Optional[Path] = None) -> int:
	"""Print the report; return 0 when every required item is present, else 1 (2 for a bad --save-game-dir)."""
	if save_game_dir is not None:
		if not game.is_game_dir(save_game_dir):
			print(f"{save_game_dir} is not a Hearts of Iron IV folder (it needs common/ and localisation/)", file=sys.stderr)
			return 2
		game.save_local_setting(save_game_dir)
		print(f"recorded {save_game_dir.resolve().as_posix()} in {game.LOCAL_SETTINGS.as_posix()}")
	items = [*python_items(), game_item(),
		executable_item("git", True, "changed-file detection", "install Git"),
		executable_item("uvx", False, "ruff and mypy for the quality check", "install uv: https://docs.astral.sh/uv/"),
		mcp_item(repo_root), workspace_item(repo_root), ignore_item(repo_root), *extra]
	for item in items:
		state = "ok" if item.ok else ("MISSING" if item.required else "optional")
		line = f"{state:8s} {item.name}: {item.detail}"
		if not item.ok and item.fix:
			line += f"\n         fix: {item.fix}"
		print(line)
	missing = [item.name for item in items if item.required and not item.ok]
	print("doctor: ready for `check.py full`" if not missing else f"doctor: {len(missing)} required item(s) missing: {', '.join(missing)}")
	return 1 if missing else 0
