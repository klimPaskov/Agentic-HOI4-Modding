"""Every MCP server in the mod's `.mcp.json` must point at files that exist.

A mod kept an `.mcp.json` entry whose script lay in a runtime folder that an update had deleted. The doctor checked only
that node was there and printed "ok", and HOI4 Agent Tools failed to connect in every session. This check reads each
server's `command` and `args` and fails a value that names a file path (a separator in it, or a script or program
extension) when that file does not exist. A bare program name such as `node` or `hoi4-agent-tools.cmd` is looked up on
PATH by the client and is not checked here. `~`, `$VAR` and `%VAR%` are expanded first; a value whose variable is not set
is skipped, because it is set on another machine.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

RULE = "MCP-SERVER-PATH"
FILE_LIKE = re.compile(r"[\\/]|\.(js|mjs|cjs|py|exe|cmd|bat|sh|ps1)$", re.I)
UNSET = re.compile(r"\$\{?\w+\}?|%\w+%")


def server_paths(server: Dict[str, Any]) -> List[str]:
	values = [server.get("command")] + list(server.get("args") or [])
	return [value for value in values if isinstance(value, str) and value and not value.startswith("-")]


def missing(value: str, root: Path) -> Optional[str]:
	"""The resolved path when `value` names a file that does not exist, else None."""
	if "://" in value or "=" in value or not FILE_LIKE.search(value):
		return None
	expanded = os.path.expanduser(os.path.expandvars(value))
	if UNSET.search(expanded):
		return None
	if not re.search(r"[\\/]", expanded):
		return None  # a bare program name, found on PATH by the client
	path = Path(expanded)
	path = path if path.is_absolute() else root / path
	return None if path.exists() else str(path)


def check_findings(root: Path, paths: Optional[Sequence[str]] = None) -> List[Tuple[str, str, str, str]]:
	config = root / ".mcp.json"
	if paths and ".mcp.json" not in paths:
		return []
	if not config.is_file():
		return []
	try:
		servers = json.loads(config.read_text(encoding="utf-8-sig")).get("mcpServers") or {}
	except (OSError, ValueError, AttributeError) as error:
		return [(RULE, "error", ".mcp.json", f".mcp.json cannot be read as JSON ({error}), so no MCP server can start")]
	findings = []
	for name, server in sorted(servers.items()) if isinstance(servers, dict) else []:
		for value in server_paths(server) if isinstance(server, dict) else []:
			gone = missing(value, root)
			if gone:
				findings.append((RULE, "error", ".mcp.json", f"MCP server `{name}` points at {gone}, which does not exist, so it "
					"cannot start. Rerun HOI4 Agentic Setup's repair, or point the entry at the installed runtime."))
	return findings
