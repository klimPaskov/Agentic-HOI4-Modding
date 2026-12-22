"""Start a pinned tool server the way a coding client does. Exit 1 unless it reports the pinned version and lists its tools.

    python scripts/probe_pinned_tools.py agent-tools|live-tools      # after its install script ran
    python scripts/probe_pinned_tools.py imagegen                    # downloads, checks and unpacks the pinned archive first

Used by `.github/workflows/pinned-tools-install.yml`. It starts no game and signs in nowhere.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import platform
import hashlib
import subprocess
import sys
import tarfile
import tempfile
import threading
import types
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TIMEOUT_SECONDS = 120
WINDOWS = sys.platform == "win32"


def load(path: str) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(Path(path).stem, ROOT / path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def agent_tools(_folder: Path) -> tuple[str, Path]:
    script = load(".tools/mcp/bootstrap_hoi4_agent_tools.py")
    prefix = subprocess.run(["npm.cmd" if WINDOWS else "npm", "prefix", "--global"], capture_output=True, text=True, check=True).stdout.strip()
    folders = [Path(os.environ.get("APPDATA", "")) / "npm", Path(prefix)] if WINDOWS else [Path(prefix) / "bin", Path.home() / ".local/bin", Path.home() / ".npm-global/bin"]
    name = "hoi4-agent-tools.cmd" if WINDOWS else "hoi4-agent-tools"
    return script.PACKAGE_VERSION, next(folder / name for folder in folders if (folder / name).is_file())


def live_tools(_folder: Path) -> tuple[str, Path]:
    script = load(".tools/mcp/bootstrap_hoi4_live_tools.py")
    return script.RELEASE_VERSION, script.installed_prefix() / "app" / ("hoi4-live-tools.cmd" if WINDOWS else "hoi4-live-tools")


def imagegen(folder: Path) -> tuple[str, Path]:
    catalog = json.loads((ROOT / ".tools/image_generation/runtime/provider_catalog.json").read_text(encoding="utf-8"))
    release = next(item for item in catalog["providers"] if item["id"] == "hoi4_imagegen")["route"]["release_binary"]
    machine = "aarch64" if platform.machine().lower() in ("arm64", "aarch64") else "x86_64"
    system = {"win32": "pc-windows-msvc", "darwin": "apple-darwin"}.get(sys.platform, "unknown-linux-gnu")
    target = release["targets"][f"{machine}-{system}"]
    with urllib.request.urlopen(urllib.request.Request(target["url"], headers={"User-Agent": "hoi4-kit-probe"}), timeout=120) as answer:
        data = answer.read()
    if len(data) != target["size"] or hashlib.sha256(data).hexdigest() != target["sha256"]:
        raise SystemExit("the archive does not match the pinned size and SHA-256")
    archive = folder / Path(target["url"]).name
    archive.write_bytes(data)
    if target["archive"] == "zip":
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(folder)
    else:
        with tarfile.open(archive) as bundle:
            bundle.extractall(folder, filter="data")
    return release["version"], folder / target["entries"]["mcp"]


def ask(command: Path, folder: Path) -> tuple[str, int]:
    """The version the server reports and how many tools it lists."""
    server = subprocess.Popen([str(command)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8", cwd=folder)
    assert server.stdin and server.stdout
    timer = threading.Timer(TIMEOUT_SECONDS, server.kill)
    timer.start()
    version = ""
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
            result = answer.get("result") or {}
            if answer.get("id") == 1:
                version = str((result.get("serverInfo") or {}).get("version", ""))
            if answer.get("id") == 2:
                return version, len(result.get("tools") or [])
        return version, 0
    finally:
        timer.cancel()
        server.kill()
        server.wait()


def main() -> int:
    tools = {"agent-tools": agent_tools, "live-tools": live_tools, "imagegen": imagegen}
    if len(sys.argv) != 2 or sys.argv[1] not in tools:
        print(__doc__)
        return 2
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        folder = Path(name)
        pinned, command = tools[sys.argv[1]](folder)
        version, count = ask(command, folder)
    print(f"{sys.argv[1]}: pinned {pinned}, the server reports {version or 'nothing'} and lists {count} tools")
    return 0 if version == pinned and count else 1


if __name__ == "__main__":
    raise SystemExit(main())
