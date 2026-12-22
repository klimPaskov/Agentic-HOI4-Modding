"""Start the installed HOI4 Live Tools server the way a coding client does, and list its tools. Exit 1 when it does not answer.

Used by `.github/workflows/live-tools-install.yml` after a real install of the pinned release. It starts no game.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("bootstrap_hoi4_live_tools", ROOT / ".tools/mcp/bootstrap_hoi4_live_tools.py")
assert SPEC and SPEC.loader
bootstrap = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bootstrap)
TIMEOUT_SECONDS = 120


def main() -> int:
    prefix = bootstrap.installed_prefix()
    version = bootstrap.installed_version(prefix)
    print(f"installed version: {version}, pinned: {bootstrap.RELEASE_VERSION}")
    if version != bootstrap.RELEASE_VERSION:
        return 1
    command = prefix / "app" / ("hoi4-live-tools.cmd" if sys.platform == "win32" else "hoi4-live-tools")
    server = subprocess.Popen([str(command)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    assert server.stdin and server.stdout
    timer = threading.Timer(TIMEOUT_SECONDS, server.kill)
    timer.start()
    try:
        client = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "kit-probe", "version": "1"}}
        for message in ({"id": 1, "method": "initialize", "params": client}, {"method": "notifications/initialized"}, {"id": 2, "method": "tools/list", "params": {}}):
            server.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
            server.stdin.flush()
        for line in server.stdout:
            try:
                answer = json.loads(line)
            except ValueError:
                continue
            if answer.get("id") == 2:
                tools = answer.get("result", {}).get("tools", [])
                print(f"the server lists {len(tools)} tools")
                return 0 if tools else 1
        print("the server ended without an answer")
        return 1
    finally:
        timer.cancel()
        server.kill()


if __name__ == "__main__":
    raise SystemExit(main())
