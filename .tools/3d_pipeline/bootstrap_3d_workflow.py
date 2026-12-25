"""Autonomously resolve and materialize feature-gated HOI4 3D MCP routes."""

from __future__ import annotations

import argparse
import ast
import contextlib
import datetime as dt
import errno
import hashlib
import importlib.util
import io
import json
import os
import pkgutil
import re
import shutil
import socket
import stat
import subprocess
import sys
import sysconfig
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Iterator, Optional, Tuple


PIPELINE_ROOT = Path(__file__).resolve().parent
MESHY_PACKAGE = "@meshy-ai/meshy-mcp-server"
MESHY_VERSION = "0.6.9"
MESHY_INTEGRITY = "sha512-iw9gPAtvxkSx39emL0AN7q9Hqgjjq457s7fDeuFf6GTXd5lLh71LzuayvWfC9+28i18/F5zbGXCiY8qdFX6daw=="
MESHY_RUNTIME_PACKAGE_SHA256 = "a0ee85127d357b8399ee7112f532b851f5df28f1b31e28d668e347b10bb33ca9"
MESHY_RUNTIME_LOCK_SHA256 = "3b828796bf810e4bd5ca2ad424359dfd2f6edbeb385c7c453265988edd28f927"
MESHY_RUNTIME_TREE_SHA256 = "25ee1fcbe68f931c1786725a252dff4b5e06a0f464c6ac13ffb0e31bb88506cd"
MESHY_RUNTIME_FILE_COUNT = 3950
BLENDER_MCP_REPOSITORY = "https://projects.blender.org/lab/blender_mcp.git"
BLENDER_MCP_REVISION = "dbbf836ad4b1025f14a2b3b504c43903f39e0b04"
IO_PDX_RELEASE = "0.91"
IO_PDX_ASSET_NAME = "blender-io_pdx_mesh.zip"
IO_PDX_DOWNLOAD_URL = "https://github.com/ross-g/io_pdx_mesh/releases/download/0.91/blender-io_pdx_mesh.zip"
IO_PDX_SHA256 = "a683df08318cb700014c7fe9a3d15139e5fb2313c7e98715204263e48931f7c2"
IO_PDX_SIZE = 235195
BLENDER_TOOLS_ID = "hoi4_blender_tools"
BLENDER_TOOLS_MODULE = f"bl_ext.user_default.{BLENDER_TOOLS_ID}"
ADDON_ENABLED_MARK = "HOI4_ADDON_ENABLED="
# The setup's Blender starts are light, headless installs: they need no free RAM floor, and HOI4 Agentic Setup stops the whole
# setup after 30 minutes, so it waits only briefly for another Blender of the kit.
BOOTSTRAP_WAIT_MINUTES = 5.0
# Lines that are never the reason: our own answer mark, Blender's sign-off and banner, and the marks under a traceback line.
OUTPUT_NOISE = re.compile(r"HOI4_ADDON_ENABLED=\d|Blender quit|Blender \d+\.\d+.*\(hash .*|[\^~ ]+")
MESHY_BALANCE_API = "https://api.meshy.ai/openapi/v1/balance"
MAX_JSON_RESPONSE_BYTES = 1024 * 1024
MAX_MESHY_RESPONSE_BYTES = 16 * 1024
MAX_DOWNLOAD_BYTES = 256 * 1024 * 1024
# The pinned Blender and uv archives are larger than the add-on downloads. Their exact sizes and SHA-256 digests are in the lock.
MAX_RUNTIME_DOWNLOAD_BYTES = 768 * 1024 * 1024
MAX_RUNTIME_ARCHIVE_FILES = 60000
MAX_RUNTIME_EXPANDED_BYTES = 4 * 1024 * 1024 * 1024
BLENDER_DOWNLOAD_HOSTS = frozenset({"download.blender.org"})
WINDOWS = os.name == "nt"
MACOS = sys.platform == "darwin"
# Debian and Ubuntu packages the official Linux Blender build loads even in background mode (checked in a clean container).
LINUX_BLENDER_PACKAGES = ("libx11-6", "libxi6", "libxxf86vm1", "libxfixes3", "libxrender1", "libxkbcommon0", "libgl1", "libsm6", "libice6")
MAX_ARCHIVE_FILES = 4096
MAX_ARCHIVE_ENTRY_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_EXPANDED_BYTES = 512 * 1024 * 1024
MAX_ARCHIVE_COMPRESSION_RATIO = 200
GITHUB_API_HOSTS = frozenset({"api.github.com"})
GITHUB_DOWNLOAD_HOSTS = frozenset(
    {
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)
MESHY_API_HOSTS = frozenset({"api.meshy.ai"})


class SetupError(RuntimeError):
    """Raised when autonomous setup cannot safely finish."""


class UnsupportedBlenderError(SetupError):
    """Raised for a Blender build whose minor the dependency lock does not support."""


class CommandError(SetupError):
    """A program the setup ran ended with an error. `output` is everything it printed."""

    def __init__(self, message: str, output: str) -> None:
        super().__init__(message)
        self.output = output


def last_line(output: str) -> str:
    """The line of a program's output that says why it stopped: the last one that names an error, else the last one."""
    lines = [line.strip() for line in output.splitlines()]
    lines = [line for line in lines if line and not OUTPUT_NOISE.fullmatch(line)]
    errors = [line for line in lines if re.search(r"error\b|fatal:", line, re.IGNORECASE)]
    return (errors or lines or [""])[-1][:200]


def file_trouble(exc: OSError) -> Optional[str]:
    """A full disk or a held or refused file in plain words with what helps, or None for any other fault."""
    place = f" Place: {exc.filename}" if exc.filename else ""
    windows = getattr(exc, "winerror", None)
    if exc.errno == errno.ENOSPC or windows in (39, 112):
        return f"The disk is full. Free about 6 GB on that drive, then run the 3D setup again.{place}"
    if isinstance(exc, PermissionError) or windows in (5, 32, 33, 225):
        return (
            "A file is in use or access to it was refused. An antivirus program may still be checking the new files, or Blender "
            f"is open: close Blender, wait a minute and run the 3D setup again.{place}"
        )
    return None


def plain_reason(exc: Exception) -> str:
    """What the user reads after "3D workflow setup blocked:". The first line is the reason."""
    if isinstance(exc, subprocess.TimeoutExpired):
        program = exc.cmd[0] if isinstance(exc.cmd, (list, tuple)) else exc.cmd
        return (
            f"{Path(str(program)).name} did not finish within {exc.timeout / 60:.0f} minutes and was stopped. "
            "Restart the computer and run the 3D setup again."
        )
    if isinstance(exc, OSError):
        other = f"The computer refused a file step ({' '.join(str(exc).split())}). Restart it and run the 3D setup again."
        return file_trouble(exc) or other
    if isinstance(exc, subprocess.SubprocessError):
        return f"A program the setup started failed ({' '.join(str(exc).split())}). Run the 3D setup again."
    return str(exc)


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def run(command: list[str], *, cwd: Path | None = None, doing: str = "") -> str:
    child_environment = os.environ.copy()
    child_environment.pop("MESHY_API_KEY", None)
    completed = subprocess.run(
        command,
        cwd=str(cwd) if cwd else None,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
        env=child_environment,
    )
    if completed.returncode != 0:
        output = completed.stdout.strip()
        raise CommandError(
            f"Could not {doing or 'run ' + Path(command[0]).name}: {last_line(output) or 'the program ended without saying why'}\n"
            f"Command failed ({completed.returncode}): {' '.join(command)}\n{output}",
            output,
        )
    return completed.stdout


def _validate_https_url(url: str, allowed_hosts: frozenset[str]) -> None:
    parsed = urllib.parse.urlsplit(url)
    try:
        port = parsed.port
    except ValueError as exc:
        raise SetupError("Refusing an unapproved dependency URL or redirect target.") from exc
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.hostname.lower() not in allowed_hosts
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
    ):
        raise SetupError("Refusing an unapproved dependency URL or redirect target.")


class _BoundedRedirectHandler(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def __init__(self, allowed_hosts: frozenset[str]) -> None:
        super().__init__()
        self.allowed_hosts = allowed_hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        _validate_https_url(newurl, self.allowed_hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _read_bounded_response(response, max_bytes: int) -> bytes:  # type: ignore[no-untyped-def]
    declared = response.headers.get("Content-Length")
    if declared:
        try:
            if int(declared) > max_bytes:
                raise SetupError("The dependency response exceeds its reviewed byte limit.")
        except ValueError as exc:
            raise SetupError("The dependency response has an invalid Content-Length.") from exc
    data = bytearray()
    while True:
        chunk = response.read(min(1024 * 1024, max_bytes + 1 - len(data)))
        if not chunk:
            return bytes(data)
        data.extend(chunk)
        if len(data) > max_bytes:
            raise SetupError("The dependency response exceeds its reviewed byte limit.")


def _fetch_bytes(
    url: str,
    *,
    allowed_hosts: frozenset[str],
    max_bytes: int,
    timeout: int,
    headers: dict[str, str] | None = None,
) -> bytes:
    _validate_https_url(url, allowed_hosts)
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "hoi4-3d-model-pipeline", **(headers or {})},
    )
    opener = urllib.request.build_opener(_BoundedRedirectHandler(allowed_hosts))
    try:
        with opener.open(request, timeout=timeout) as response:
            _validate_https_url(response.geturl(), allowed_hosts)
            return _read_bounded_response(response, max_bytes)
    except SetupError:
        raise
    except Exception as exc:  # pragma: no cover - provider/network-specific
        raise SetupError("The reviewed dependency endpoint could not be reached safely.") from exc


def fetch_json(
    url: str,
    *,
    allowed_hosts: frozenset[str] = GITHUB_API_HOSTS,
    max_bytes: int = MAX_JSON_RESPONSE_BYTES,
    headers: dict[str, str] | None = None,
) -> dict:
    try:
        value = json.loads(
            _fetch_bytes(
                url,
                allowed_hosts=allowed_hosts,
                max_bytes=max_bytes,
                timeout=120,
                headers={"Accept": "application/json", **(headers or {})},
            ).decode("utf-8")
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SetupError("The reviewed endpoint returned malformed JSON.") from exc
    if not isinstance(value, dict):
        raise SetupError("The reviewed endpoint returned an unexpected JSON value.")
    return value


def download(
    url: str,
    destination: Path,
    allowed_hosts: frozenset = GITHUB_DOWNLOAD_HOSTS,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
    if temporary.exists():
        temporary.unlink()
    try:
        _validate_https_url(url, allowed_hosts)
        request = urllib.request.Request(url, headers={"User-Agent": "hoi4-3d-model-pipeline"})
        opener = urllib.request.build_opener(_BoundedRedirectHandler(allowed_hosts))
        with opener.open(request, timeout=300) as response, temporary.open("xb") as stream:
            _validate_https_url(response.geturl(), allowed_hosts)
            declared = response.headers.get("Content-Length")
            if declared:
                try:
                    if int(declared) > max_bytes:
                        raise SetupError("The dependency download exceeds its reviewed byte limit.")
                except ValueError as exc:
                    raise SetupError("The dependency download has an invalid Content-Length.") from exc
            total = 0
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise SetupError("The dependency download exceeds its reviewed byte limit.")
                stream.write(chunk)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(destination)
    except SetupError:
        temporary.unlink(missing_ok=True)
        raise
    except Exception as exc:
        temporary.unlink(missing_ok=True)
        if isinstance(exc, OSError) and file_trouble(exc):
            raise  # a full disk or a held file is not a network fault
        raise SetupError(
            f"The reviewed dependency could not be downloaded from {url} ({type(exc).__name__}: {exc}). Check the internet "
            "connection and any proxy or firewall, then run the 3D setup again."
        ) from exc


def require_meshy_key() -> str:
    # Remove the credential from the inherited environment immediately. Only
    # the bounded Meshy balance request below receives it; winget, pip, npm,
    # Git, uv, Blender, and downloaded setup code never inherit the secret.
    key = os.environ.pop("MESHY_API_KEY", "").strip()
    if key:
        return key
    print("MESHY_API_KEY is missing. Stop before any 3D setup begins.")
    print("Run this PowerShell command:")
    print(
        "[Environment]::SetEnvironmentVariable(\n"
        '    "MESHY_API_KEY",\n'
        '    "msy_your_actual_key_here",\n'
        '    "User"\n'
        ")"
    )
    print("Then restart the shell or Codex.")
    raise SetupError("MESHY_API_KEY is missing")


def verify_meshy_key(key: str) -> None:
    payload = fetch_json(
        MESHY_BALANCE_API,
        allowed_hosts=MESHY_API_HOSTS,
        max_bytes=MAX_MESHY_RESPONSE_BYTES,
        headers={"Authorization": f"Bearer {key}"},
    )
    balance = payload.get("balance")
    if isinstance(balance, bool) or not isinstance(balance, (int, float)):
        raise SetupError("Meshy authentication did not return a valid account balance.")


def repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def version_tuple(value: str) -> tuple[int, int, int] | None:
    numbers = re.findall(r"\d+", value)
    if not numbers:
        return None
    padded = (numbers + ["0", "0", "0"])[:3]
    return tuple(int(number) for number in padded)


def shortcut_target(shortcut: Path) -> Path | None:
    powershell = shutil.which("powershell.exe") or shutil.which("pwsh.exe")
    if not powershell:
        return None
    escaped = str(shortcut).replace("'", "''")
    expression = (
        "$shell = New-Object -ComObject WScript.Shell; "
        f"$shell.CreateShortcut('{escaped}').TargetPath"
    )
    completed = subprocess.run(
        [powershell, "-NoProfile", "-NonInteractive", "-Command", expression],
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    target = completed.stdout.strip()
    if completed.returncode != 0 or not target:
        return None
    path = Path(target)
    if path.name.lower() == "blender-launcher.exe":
        executable = path.with_name("blender.exe")
        return executable if executable.is_file() else None
    return path if path.is_file() else None


def blender_minor_of(version: str) -> str | None:
    match = re.match(r"\s*(\d+)\.(\d+)", version)
    return f"{match.group(1)}.{match.group(2)}" if match else None


def supported_blender_minors(pipeline_root: Path = PIPELINE_ROOT) -> list[str]:
    """Read the Blender minors the dependency lock supports, oldest first."""
    lock_path = pipeline_root / "config" / "dependencies.lock.json"
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SetupError(f"The dependency lock cannot be read for the supported Blender minors: {lock_path}") from exc
    compatibility = lock.get("compatibility") if isinstance(lock, dict) else None
    section = compatibility.get("blender") if isinstance(compatibility, dict) else None
    minors = section.get("supported_minors") if isinstance(section, dict) else None
    if (
        not isinstance(minors, list)
        or not minors
        or len(set(minors)) != len(minors)
        or not all(isinstance(value, str) and re.fullmatch(r"\d+\.\d+", value) for value in minors)
    ):
        raise SetupError("The dependency lock has no valid compatibility.blender.supported_minors list.")
    return sorted(minors, key=lambda value: version_tuple(value) or (0, 0, 0))


def select_supported_blender(
    found: list[tuple[str, Path, Path | None]],
    supported: list[str],
) -> tuple[Path, Path | None, str]:
    """Pick the highest supported build from (version, executable, shortcut) entries."""
    usable = [item for item in found if blender_minor_of(item[0]) in supported]
    if not usable:
        if not found:
            raise SetupError("No usable Blender executable could be discovered autonomously.")
        seen = "; ".join(f"{version} at {executable}" for version, executable, _ in sorted(found, key=lambda item: (item[0], str(item[1]))))
        raise UnsupportedBlenderError(
            f"Blender {' or '.join(supported)} is required, but only unsupported builds were found ({seen}). "
            "Install a supported Blender minor; the pinned io_pdx_mesh exporter has only been verified on those."
        )
    version, executable, shortcut = max(
        usable, key=lambda item: (version_tuple(item[0]) or (0, 0, 0), str(item[1]))
    )
    return executable, shortcut, version


def portable_blender_executables(programs: Path) -> list[Path]:
    """Portable builds unpacked by hand, such as %LOCALAPPDATA%/Programs/Blender 5.2.2/blender-5.2.2-windows-x64."""
    if not programs.exists():
        return []
    folders = [folder for folder in programs.glob("Blender*") if folder.is_dir() and folder.name != "Blender Foundation"]
    return [path for folder in folders for path in folder.glob("**/blender.exe") if len(path.relative_to(folder).parts) <= 3]


def discover_blender_installs() -> list[tuple[str, Path, Path | None]]:
    """Return every runnable Blender build found as (version, executable, shortcut)."""
    user_profile = Path(os.environ.get("USERPROFILE", str(Path.home())))
    local_appdata = Path(os.environ.get("LOCALAPPDATA", user_profile / "AppData/Local"))
    program_files = Path(os.environ.get("ProgramFiles", "C:/Program Files"))
    program_files_x86 = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))

    candidates: list[tuple[Path, Path | None]] = []
    explicit = os.environ.get("BLENDER_EXE", "").strip()
    if explicit:
        candidates.append((Path(explicit), None))

    shortcut_dirs = [
        user_profile / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Blender",
        user_profile / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs",
    ]
    shortcuts: list[Path] = []
    for directory in shortcut_dirs:
        if directory.exists():
            shortcuts.extend(directory.glob("Blender*.lnk"))
            if directory.name == "Blender":
                shortcuts.extend(directory.glob("*.lnk"))
    for shortcut in sorted(set(shortcuts)):
        target = shortcut_target(shortcut)
        if target:
            candidates.append((target, shortcut))

    install_roots = [
        program_files / "Blender Foundation",
        program_files_x86 / "Blender Foundation",
        local_appdata / "Programs/Blender Foundation",
    ]
    for root in install_roots:
        if root.exists():
            candidates.extend((path, None) for path in root.rglob("blender.exe"))
    candidates.extend((path, None) for path in portable_blender_executables(local_appdata / "Programs"))
    if not WINDOWS:
        candidates.extend((path, None) for path in posix_blender_candidates())

    found: list[tuple[str, Path, Path | None]] = []
    seen: set[Path] = set()
    for candidate, shortcut in candidates:
        if not candidate.is_file():
            continue
        try:
            executable = candidate.resolve()
        except OSError:
            continue
        if executable in seen:
            continue
        seen.add(executable)
        try:
            version_output = run([str(executable), "--version"])
        except SetupError:
            continue
        match = re.search(r"Blender (\d+\.\d+\.\d+)", version_output)
        if match and version_tuple(match.group(1)) is not None:
            found.append((match.group(1), executable, shortcut))
    return found


def find_blender(pipeline_root: Path = PIPELINE_ROOT) -> tuple[Path, Path | None, str]:
    """Select the highest Blender minor the dependency lock supports; refuse the rest."""
    supported = supported_blender_minors(pipeline_root)
    found = discover_blender_installs()
    explicit = os.environ.get("BLENDER_EXE", "").strip()
    if explicit:
        # An executable named on purpose is refused, never silently skipped.
        try:
            named = Path(explicit).resolve()
        except OSError:
            named = None
        for version, executable, _ in found:
            if executable == named and blender_minor_of(version) not in supported:
                raise UnsupportedBlenderError(
                    f"BLENDER_EXE points to Blender {version}, which is not a supported minor "
                    f"(supported: {', '.join(supported)})."
                )
    if not any(blender_minor_of(version) in supported for version, _executable, _shortcut in found) and not explicit:
        install_pinned_blender(pipeline_root)
        found = discover_blender_installs()
    return select_supported_blender(found, supported)


def platform_key() -> str:
    """The lock's name for this machine: windows-x64, windows-arm64, linux-x64, linux-arm64, macos-arm64 or macos-x64."""
    import platform

    machine = platform.machine().lower()
    arch = "arm64" if machine in {"arm64", "aarch64"} else "x64" if machine in {"amd64", "x86_64", "x64"} else machine
    system = "windows" if WINDOWS else "macos" if MACOS else "linux" if sys.platform.startswith("linux") else sys.platform
    return f"{system}-{arch}"


def user_data_root() -> Path:
    """The per-user folder for the kit's own runtimes (never inside the mod, never needing admin rights)."""
    home = Path.home()
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA", home / "AppData/Local")) / "hoi4-kit"
    if MACOS:
        return home / "Library/Application Support/hoi4-kit"
    return Path(os.environ.get("XDG_DATA_HOME", home / ".local/share")) / "hoi4-kit"


LAB_SKIPPED = {"skipped": True, "reason": "development aid, installed only with --with-blender-lab"}
ADAPTER_WRAPPER = "wrappers/run_blender_hoi4_adapter.cmd" if WINDOWS else "wrappers/run_blender_hoi4_adapter.sh"
ADAPTER_ROUTE_COMMAND = "cmd.exe" if WINDOWS else "/bin/sh"
ADAPTER_ROUTE_ARGS = (
    ["/d", "/c", "call", ".tools/3d_pipeline/wrappers/run_blender_hoi4_adapter.cmd"]
    if WINDOWS
    else [".tools/3d_pipeline/wrappers/run_blender_hoi4_adapter.sh"]
)


def adapter_command(wrapper: Path) -> list[str]:
    """The argv that starts the Blender adapter wrapper on this machine."""
    return ["cmd.exe", "/d", "/c", "call", str(wrapper)] if WINDOWS else ["/bin/sh", str(wrapper)]


def default_game_root() -> Path:
    """Steam's default Hearts of Iron IV folder on this machine (kit_game_dir looks further first)."""
    home = Path.home()
    if WINDOWS:
        return Path("C:/Program Files (x86)/Steam/steamapps/common/Hearts of Iron IV")
    if MACOS:
        return home / "Library/Application Support/Steam/steamapps/common/Hearts of Iron IV"
    return home / ".local/share/Steam/steamapps/common/Hearts of Iron IV"


def kit_game_dir(root: Path) -> Path:
    """The game folder by the kit's one rule (`.tools/lib/game.py`: HOI4_GAME_DIR, then the folder recorded by
    `check.py setup --save-game-dir`, then the Steam libraries). Read from the selected project, because HOI4 Agentic Setup
    runs a private copy of this script. HOI4_GAME_ROOT, the older name, still wins when set."""
    older = os.environ.get("HOI4_GAME_ROOT", "").strip()
    if older:
        return Path(older)
    path = root / ".tools" / "lib" / "game.py"
    if path.is_file():
        try:
            spec = importlib.util.spec_from_file_location("kit_game_folder", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return Path(module.game_dir())
        except Exception:  # noqa: BLE001, S110 - a broken helper falls back to Steam's default folder
            pass
    return default_game_root()


def blender_user_resources(minor: str) -> Path:
    """Blender's per-user folder for one minor version (where its extensions live)."""
    override = os.environ.get("BLENDER_USER_RESOURCES", "").strip()
    if override:
        return Path(override)
    home = Path.home()
    if WINDOWS:
        return Path(os.environ.get("APPDATA", home / "AppData/Roaming")) / "Blender Foundation/Blender" / minor
    if MACOS:
        return home / "Library/Application Support/Blender" / minor
    return Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")) / "blender" / minor


def posix_blender_candidates() -> list[Path]:
    """Blender builds on macOS and Linux: PATH, app bundles, the kit's own pinned copy and the usual unpack folders."""
    home = Path.home()
    candidates: list[Path] = []
    located = shutil.which("blender")
    if located:
        candidates.append(Path(located))
    if MACOS:
        for apps in (Path("/Applications"), home / "Applications"):
            if apps.is_dir():
                candidates.extend(sorted(apps.glob("Blender*.app/Contents/MacOS/Blender")))
    for root in (user_data_root(), Path("/opt"), home / ".local/opt", home / "Applications", home):
        if root.is_dir():
            candidates.extend(sorted(root.glob("blender*/blender")))
    candidates.extend(sorted(user_data_root().glob("blender-*/*/blender")))
    candidates.extend(Path(path) for path in ("/usr/bin/blender", "/usr/local/bin/blender", "/snap/bin/blender"))
    return candidates


def pinned_runtime(pipeline_root: Path, name: str) -> tuple[str, dict]:
    """The lock's pinned version and file entry of `name` ("blender" uses compatibility.blender.portable) for this machine."""
    lock = json.loads((pipeline_root / "config" / "dependencies.lock.json").read_text(encoding="utf-8"))
    section = lock.get("compatibility", {}).get(name, {})
    section = section.get("portable", {}) if name == "blender" else section
    key = platform_key()
    entry = section.get("files", {}).get(key)
    if not section.get("version") or not entry:
        supported = ", ".join(sorted(section.get("files", {}))) or "none"
        raise SetupError(
            f"The kit has no pinned {name} build for this machine ({key}). Pinned builds exist for: {supported}. "
            f"Install a supported {name} yourself and run the 3D setup again"
            + (" (set BLENDER_EXE to its executable if it is not found)." if name == "blender" else ".")
        )
    return str(section["version"]), entry


def download_verified(url: str, destination: Path, sha256: str, allowed_hosts: frozenset, size: Optional[int] = None) -> Path:
    """Download once into the cache, then check the exact size and SHA-256 from the lock. A bad file is deleted, never used."""
    if not destination.is_file() or sha256_path(destination).lower() != sha256.lower():
        destination.unlink(missing_ok=True)
        print(f"Downloading {url} ...", file=sys.stderr)
        download(url, destination, allowed_hosts, MAX_RUNTIME_DOWNLOAD_BYTES)
    if size is not None and destination.stat().st_size != size:
        destination.unlink(missing_ok=True)
        raise SetupError(f"{destination.name} has the wrong size, so it was deleted. Run the 3D setup again to download it again.")
    actual = sha256_path(destination).lower()
    if actual != sha256.lower():
        destination.unlink(missing_ok=True)
        raise SetupError(
            f"{destination.name} failed its SHA-256 check (expected {sha256.lower()}, got {actual}), so it was deleted. "
            "Run the 3D setup again. If it fails again, the download was changed on the way: tell the kit maintainers."
        )
    return destination


def _safe_member_path(destination: Path, name: str) -> Path:
    target = (destination / name).resolve()
    if target != destination.resolve() and destination.resolve() not in target.parents:
        raise SetupError(f"The archive has an entry outside its folder: {name}")
    return target


def extract_runtime_archive(archive: Path, destination: Path) -> None:
    """Unpack a pinned zip or tar archive with path, count and size limits."""
    import tarfile

    destination.mkdir(parents=True, exist_ok=True)
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as bundle:
            members = bundle.infolist()
            if len(members) > MAX_RUNTIME_ARCHIVE_FILES or sum(item.file_size for item in members) > MAX_RUNTIME_EXPANDED_BYTES:
                raise SetupError(f"{archive.name} is larger than the reviewed limit.")
            for item in members:
                _safe_member_path(destination, item.filename)
            bundle.extractall(destination)
        return
    with tarfile.open(archive) as bundle:
        members = bundle.getmembers()
        if len(members) > MAX_RUNTIME_ARCHIVE_FILES or sum(item.size for item in members) > MAX_RUNTIME_EXPANDED_BYTES:
            raise SetupError(f"{archive.name} is larger than the reviewed limit.")
        for item in members:
            _safe_member_path(destination, item.name)
            if item.issym() or item.islnk():
                _safe_member_path(destination, str(PurePosixPath(item.name).parent / item.linkname))
            elif not (item.isfile() or item.isdir()):
                raise SetupError(f"{archive.name} has an unsupported entry: {item.name}")
        if hasattr(tarfile, "data_filter"):
            bundle.extractall(destination, filter="data")
        else:  # Python 3.11 before 3.11.4: the checks above stand in for the filter
            bundle.extractall(destination)


def install_pinned_blender(pipeline_root: Path = PIPELINE_ROOT) -> Optional[Path]:
    """Install the lock's pinned Blender for this user when no supported build is present: the official archive from
    download.blender.org, checked against its exact size and SHA-256, unpacked where the discovery looks. No admin rights."""
    version, entry = pinned_runtime(pipeline_root, "blender")
    minor = ".".join(version.split(".")[:2])
    url = f"https://download.blender.org/release/Blender{minor}/{entry['name']}"
    cache = user_data_root() / "downloads" / entry["name"]
    print(f"No supported Blender was found. Installing Blender {version} for this user (about {entry['size'] // 1_000_000} MB).", file=sys.stderr)
    download_verified(url, cache, entry["sha256"], BLENDER_DOWNLOAD_HOSTS, entry.get("size"))
    if MACOS:
        target = Path.home() / "Applications" / f"Blender {version}.app"
        if not target.exists():
            mount = Path(tempfile.mkdtemp(prefix="hoi4-blender-dmg-"))
            run(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(mount), str(cache)], doing="open the Blender download")
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                run(["ditto", str(mount / "Blender.app"), str(target)], doing="copy Blender into Applications")
            finally:
                subprocess.run(["hdiutil", "detach", str(mount), "-quiet"], check=False)
        executable = target / "Contents/MacOS/Blender"
    elif WINDOWS:
        local_appdata = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        target = local_appdata / "Programs" / f"Blender {version}"
        if not target.exists():
            staging = target.with_name(f".{target.name}.{os.getpid()}")
            extract_runtime_archive(cache, staging)
            staging.replace(target)
        executable = next(iter(sorted(target.glob("*/blender.exe"))), target / "blender.exe")
    else:
        target = user_data_root() / f"blender-{version}"
        if not target.exists():
            staging = target.with_name(f".{target.name}.{os.getpid()}")
            extract_runtime_archive(cache, staging)
            staging.replace(target)
        executable = next(iter(sorted(target.glob("*/blender"))), target / "blender")
    if not executable.is_file():
        raise SetupError(f"Blender {version} was unpacked to {target}, but its executable is missing. Delete that folder and run the 3D setup again.")
    cache.unlink(missing_ok=True)  # the unpacked copy is kept; the archive is not needed again
    probe = subprocess.run([str(executable), "--version"], capture_output=True, encoding="utf-8", errors="replace", check=False, timeout=300)
    if probe.returncode != 0 or "Blender" not in probe.stdout:
        reason = (probe.stderr or probe.stdout).strip().splitlines()[-1:] or ["no output"]
        hint = (
            " On Linux, Blender needs the desktop libraries even without a screen. On Debian or Ubuntu run: "
            f"sudo apt-get install {' '.join(LINUX_BLENDER_PACKAGES)}"
            if sys.platform.startswith("linux")
            else ""
        )
        raise SetupError(f"Blender {version} was installed at {executable} but does not start: {reason[0]}.{hint}")
    os.environ.setdefault("BLENDER_EXE", str(executable))
    return executable


def ensure_npx() -> Path:
    """Find npx. winget cannot install Node.js for the current user (its OpenJS.NodeJS packages are machine-scope
    MSIs, so `--scope user` fails with 0x8A150010), so this also looks where the HOI4 Agent Tools bootstrap installs
    the official Node.js zip, whose Path entry a running process does not see yet."""
    located = shutil.which("npx.cmd") or shutil.which("npx")
    if located:
        return Path(located).resolve()
    for variable, relative in (("LOCALAPPDATA", "Programs/nodejs"), ("ProgramFiles", "nodejs")):
        value = os.environ.get(variable, "").strip()
        candidate = Path(value) / relative / "npx.cmd" if value else None
        if candidate and candidate.is_file():
            return candidate.resolve()
    raise SetupError(
        "Node.js is not installed, and the optional Meshy route needs its npx command. Install Node.js 24 LTS from "
        "https://nodejs.org/en/download, or set up HOI4 Agent Tools first, which installs it for you, then run the "
        "3D setup again."
    )


HOST_PACKAGE_MODULES = ("numpy", "PIL", "scipy")


def kit_python(pipeline_root: Path) -> Path:
    return pipeline_root / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")


def host_has_packages() -> bool:
    return all(importlib.util.find_spec(name) is not None for name in HOST_PACKAGE_MODULES)


def ensure_host_packages(pipeline_root: Path, uv_executable: Path) -> dict:
    """The tools import numpy, Pillow and scipy. When the running Python has none of them, install the hash-pinned set into the
    kit's own environment (`.tools/3d_pipeline/.venv`, made with uv, which this bootstrap already downloaded), where the tools
    find them on their own. Nothing is installed into the system Python, so an externally managed Python is no obstacle."""

    if host_has_packages():
        return {"mode": "host", "python": sys.executable}
    lock = pipeline_root / "requirements.lock"
    if not lock.is_file():
        raise SetupError(f"The pinned Python package list is missing: {lock}")
    venv_python = kit_python(pipeline_root)
    if not venv_python.is_file():
        run([str(uv_executable), "venv", "--python", sys.executable, str(pipeline_root / ".venv")], doing="make the kit's Python environment")
    install = [str(uv_executable), "pip", "install", "--python", str(venv_python), "--require-hashes", "-r", str(lock)]
    run(install, doing="install the kit's Python packages")
    probe = subprocess.run(
        [str(venv_python), "-c", "import numpy, PIL, scipy"], capture_output=True, encoding="utf-8", errors="replace", timeout=120
    )
    if probe.returncode != 0:
        raise SetupError(f"The kit's Python packages did not install: {last_line(probe.stderr)}")
    return {"mode": "kit_environment", "python": venv_python.as_posix()}


def ensure_uv(pipeline_root: Path = PIPELINE_ROOT) -> Path:
    """uv runs the Blender adapter from its committed lock. `UV_EXE` wins, otherwise the lock's pinned uv release is
    downloaded once for this user (checked against its SHA-256), so every machine resolves the adapter the same way."""
    explicit = os.environ.get("UV_EXE", "").strip()
    if explicit:
        if not Path(explicit).is_file():
            raise SetupError(f"UV_EXE points to {explicit}, which does not exist. Unset it or point it to uv.")
        return Path(explicit).resolve()
    version, entry = pinned_runtime(pipeline_root, "uv")
    target = user_data_root() / f"uv-{version}"
    executable = target / ("uv.exe" if WINDOWS else "uv")
    if not executable.is_file():
        url = f"https://github.com/astral-sh/uv/releases/download/{version}/{entry['name']}"
        cache = user_data_root() / "downloads" / entry["name"]
        download_verified(url, cache, entry["sha256"], GITHUB_DOWNLOAD_HOSTS)
        staging = target.with_name(f".{target.name}.{os.getpid()}")
        shutil.rmtree(staging, ignore_errors=True)
        extract_runtime_archive(cache, staging)
        found = next((path for path in staging.rglob("uv.exe" if WINDOWS else "uv") if path.is_file()), None)
        if found is None:
            shutil.rmtree(staging, ignore_errors=True)
            raise SetupError(f"The pinned uv archive {entry['name']} has no uv executable.")
        target.mkdir(parents=True, exist_ok=True)
        shutil.move(str(found), str(executable))
        if not WINDOWS:
            executable.chmod(0o755)
        shutil.rmtree(staging, ignore_errors=True)
        cache.unlink(missing_ok=True)
    return executable.resolve()


def npm_for_npx(npx: Path) -> Path:
    candidates = [npx.with_name("npm.cmd"), npx.with_name("npm.exe")]
    located = shutil.which("npm.cmd") or shutil.which("npm")
    if located:
        candidates.append(Path(located))
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()
    raise SetupError("npm could not be discovered next to the resolved npx executable.")


# What npm itself writes at the top of node_modules: its record of the install and its command shims. npm versions write
# different bytes for the same packages (npm 11 changed the record, npm 12 the Windows shims), and the runtime is started as
# `node .../dist/index.js`, which loads neither. The pin leaves out exactly these. Every package file stays hashed.
MESHY_NPM_RECORD = ".package-lock.json"
MESHY_NPM_SHIMS = ".bin/"


def mesh_y_tree_identity(root: Path) -> tuple[str, int]:
    files = sorted(
        (relative, path)
        for relative, path in ((path.relative_to(root).as_posix(), path) for path in root.rglob("*"))
        if relative != MESHY_NPM_RECORD and not relative.startswith(MESHY_NPM_SHIMS) and path.is_file() and not path.is_symlink()
    )
    digest = hashlib.sha256()
    for relative, path in files:
        data = path.read_bytes()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(len(data)).encode("ascii"))
        digest.update(b"\0")
        digest.update(data)
    return digest.hexdigest(), len(files)


def meshy_runtime_base() -> Path:
    """The per-user folder that holds the Meshy runtime. HOI4 Agentic Setup's launcher reads the same one on each platform."""

    if WINDOWS:
        value = os.environ.get("LOCALAPPDATA", "").strip()
        if not value:
            raise SetupError("LOCALAPPDATA is unavailable for the reviewed Meshy runtime.")
        return Path(value)
    if MACOS:
        return Path.home() / "Library/Application Support"
    value = os.environ.get("XDG_DATA_HOME", "").strip()
    return Path(value) if value else Path.home() / ".local/share"


def ensure_meshy_runtime(pipeline_root: Path, npx: Path) -> dict:
    npm = npm_for_npx(npx)
    package_spec = f"{MESHY_PACKAGE}@{MESHY_VERSION}"
    output = run([str(npm), "view", package_spec, "dist.integrity", "--json"])
    candidates: list[str] = []
    for line in output.splitlines():
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, str) and value.startswith("sha512-"):
            candidates.append(value)
    if len(candidates) != 1:
        raise SetupError("npm returned ambiguous Meshy integrity evidence.")
    integrity = candidates[0]
    if integrity != MESHY_INTEGRITY:
        raise SetupError("The pinned Meshy package integrity does not match the reviewed release.")
    source = pipeline_root / "meshy_runtime"
    package_json = source / "package.json"
    package_lock = source / "package-lock.json"
    if (
        not package_json.is_file()
        or sha256_path(package_json).lower() != MESHY_RUNTIME_PACKAGE_SHA256
        or not package_lock.is_file()
        or sha256_path(package_lock).lower() != MESHY_RUNTIME_LOCK_SHA256
    ):
        raise SetupError("The reviewed Meshy runtime lock files do not match their evidence.")
    runtime_root = (meshy_runtime_base() / "HOI4 Mod Setup" / "runtimes" / f"meshy-{MESHY_VERSION}").resolve()
    expected = (MESHY_RUNTIME_TREE_SHA256, MESHY_RUNTIME_FILE_COUNT)
    runtime_root.mkdir(parents=True, exist_ok=True)
    shutil.copy2(package_json, runtime_root / "package.json")
    shutil.copy2(package_lock, runtime_root / "package-lock.json")
    node_modules = runtime_root / "node_modules"
    identity = mesh_y_tree_identity(node_modules) if node_modules.is_dir() else ("", 0)
    if identity != expected:
        if node_modules.exists():
            if node_modules.is_symlink() or runtime_root not in node_modules.resolve().parents:
                raise SetupError("Refusing an unsafe Meshy runtime replacement target.")
            shutil.rmtree(node_modules)
        run(
            [
                str(npm),
                "ci",
                "--prefix",
                str(runtime_root),
                "--ignore-scripts",
                "--no-audit",
                "--no-fund",
            ]
        )
        identity = mesh_y_tree_identity(node_modules)
    if identity != expected:
        raise SetupError("The installed Meshy runtime does not match the reviewed lock.")
    return {
        "package": MESHY_PACKAGE,
        "version": MESHY_VERSION,
        "integrity": MESHY_INTEGRITY,
        "runtime_root": runtime_root.as_posix(),
        "runtime_tree_sha256": expected[0],
        "runtime_file_count": expected[1],
        "resolution": "pinned npm lock and verified complete runtime tree",
    }


def resolve_blender_mcp() -> dict:
    return {
        "repository": BLENDER_MCP_REPOSITORY,
        "ref_type": "commit",
        "ref": BLENDER_MCP_REVISION,
        "commit": BLENDER_MCP_REVISION,
        "resolution": "reviewed newest source commit pinned by the package",
    }


def ensure_blender_mcp(pipeline_root: Path, resolution: dict) -> Path:
    if resolution.get("commit") != BLENDER_MCP_REVISION or resolution.get("repository") != BLENDER_MCP_REPOSITORY:
        raise SetupError("Blender MCP resolution does not match the reviewed package pin.")
    vendor_root = pipeline_root / "vendor" / "blender_mcp"
    if not (vendor_root / ".git").exists():
        if vendor_root.exists():
            raise SetupError(f"Existing Blender MCP checkout is not a git repository: {vendor_root}")
        vendor_root.parent.mkdir(parents=True, exist_ok=True)
        run(["git", "clone", "--filter=blob:none", BLENDER_MCP_REPOSITORY, str(vendor_root)], doing="download the Blender MCP source")
    origin = run(["git", "remote", "get-url", "origin"], cwd=vendor_root).strip().rstrip("/")
    expected_origin = BLENDER_MCP_REPOSITORY.rstrip("/")
    normalized_origin = origin[:-4] if origin.endswith(".git") else origin
    normalized_expected = expected_origin[:-4] if expected_origin.endswith(".git") else expected_origin
    if normalized_origin != normalized_expected:
        raise SetupError(f"Blender MCP checkout has an unexpected origin: {origin}")
    exclude = vendor_root / ".git/info/exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    excluded_lines = exclude.read_text(encoding="utf-8").splitlines() if exclude.exists() else []
    if "uv.lock" not in excluded_lines:
        exclude.write_text("\n".join([*excluded_lines, "uv.lock"]).rstrip() + "\n", encoding="utf-8")
    if run(["git", "status", "--porcelain"], cwd=vendor_root).strip():
        raise SetupError(f"Blender MCP checkout has local changes and cannot be updated safely: {vendor_root}")
    run(["git", "fetch", "origin", BLENDER_MCP_REVISION], cwd=vendor_root, doing="download the Blender MCP source")
    try:
        run(["git", "cat-file", "-e", f"{resolution['commit']}^{{commit}}"], cwd=vendor_root)
    except SetupError:
        run(["git", "fetch", "origin", resolution["commit"]], cwd=vendor_root)
    run(["git", "checkout", "--detach", resolution["commit"]], cwd=vendor_root)
    head = run(["git", "rev-parse", "HEAD"], cwd=vendor_root).strip()
    if head.lower() != resolution["commit"].lower():
        raise SetupError(f"Blender MCP did not resolve to the reviewed source commit: {head}")
    project_candidates = [vendor_root, vendor_root / "mcp"]
    for project_root in project_candidates:
        pyproject = project_root / "pyproject.toml"
        if pyproject.exists() and "blender-mcp" in pyproject.read_text(encoding="utf-8"):
            return project_root.resolve()
    raise SetupError(f"Resolved Blender MCP checkout has no discoverable Python project: {vendor_root}")


def safe_extract(archive: zipfile.ZipFile, destination: Path) -> None:
    members = archive.infolist()
    if len(members) > MAX_ARCHIVE_FILES:
        raise SetupError("The io_pdx_mesh archive contains too many entries.")
    if destination.exists() and any(destination.iterdir()):
        raise SetupError("The io_pdx_mesh extraction destination is not empty.")
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    seen: set[str] = set()
    expanded = 0
    try:
        for member in members:
            name = member.filename
            relative = PurePosixPath(name)
            if (
                not name
                or "\\" in name
                or relative.is_absolute()
                or any(part in ("", ".", "..") for part in relative.parts)
            ):
                raise SetupError("The io_pdx_mesh archive contains an unsafe path.")
            collision_key = relative.as_posix().casefold()
            if collision_key in seen:
                raise SetupError("The io_pdx_mesh archive contains duplicate or case-colliding paths.")
            seen.add(collision_key)
            mode = (member.external_attr >> 16) & 0o170000
            if mode == stat.S_IFLNK:
                raise SetupError("The io_pdx_mesh archive contains a symbolic link.")
            if mode not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise SetupError("The io_pdx_mesh archive contains a special file.")
            if member.flag_bits & 0x1:
                raise SetupError("The io_pdx_mesh archive contains an encrypted entry.")
            if member.file_size > MAX_ARCHIVE_ENTRY_BYTES:
                raise SetupError("The io_pdx_mesh archive contains an oversized entry.")
            expanded += member.file_size
            if expanded > MAX_ARCHIVE_EXPANDED_BYTES:
                raise SetupError("The io_pdx_mesh archive expands beyond its reviewed byte limit.")
            if (
                member.file_size > 1024 * 1024
                and (
                    member.compress_size == 0
                    or member.file_size / member.compress_size > MAX_ARCHIVE_COMPRESSION_RATIO
                )
            ):
                raise SetupError("The io_pdx_mesh archive has an unsafe compression ratio.")
            target = (destination / Path(*relative.parts)).resolve()
            try:
                target.relative_to(root)
            except ValueError as exc:
                raise SetupError("The io_pdx_mesh archive escaped its destination.") from exc
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            with archive.open(member, "r") as source, target.open("xb") as output:
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > member.file_size or written > MAX_ARCHIVE_ENTRY_BYTES:
                        raise SetupError("The io_pdx_mesh archive entry exceeded its declared size.")
                    output.write(chunk)
            if written != member.file_size:
                raise SetupError("The io_pdx_mesh archive entry size did not match its evidence.")
    except Exception:
        shutil.rmtree(destination, ignore_errors=True)
        raise


def manifest_version(install_root: Path) -> str | None:
    return manifest_value(install_root, "version")


def manifest_value(install_root: Path, key: str) -> str | None:
    manifest = install_root / "blender_manifest.toml"
    if not manifest.exists():
        return None
    match = re.search(
        rf'^\s*{re.escape(key)}\s*=\s*["\']([^"\']+)',
        manifest.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    return match.group(1) if match else None


def archive_extension(source_root: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        return
    temporary = destination.with_name(f".{destination.name}.{os.getpid()}.tmp")
    if temporary.exists():
        temporary.unlink()
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for source in sorted(source_root.rglob("*")):
            if not source.is_file() or "__pycache__" in source.parts or source.suffix == ".pyc":
                continue
            archive.write(source, source.relative_to(source_root).as_posix())
    temporary.replace(destination)


def resolve_blender_extension_repo(
    blender_executable: Path,
    preferred_root: Path,
    extension_id: str,
) -> dict:
    target = json.dumps(str(preferred_root.resolve()))
    extension_id_literal = json.dumps(extension_id)
    code = (
        "import bpy\n"
        f"target = __import__('pathlib').Path({target}).resolve()\n"
        f"extension_id = {extension_id_literal}\n"
        "repos = list(bpy.context.preferences.extensions.repos)\n"
        "existing = [repo for repo in repos if repo.enabled and "
        "(__import__('pathlib').Path(repo.directory) / extension_id / 'blender_manifest.toml').exists()]\n"
        "preferred = [repo for repo in repos if repo.enabled and "
        "__import__('pathlib').Path(repo.directory).resolve() == target]\n"
        "selected = existing[0] if existing else (preferred[0] if preferred else None)\n"
        "print('CODEX_EXTENSION_REPO=' + (selected.module if selected else ''))\n"
        "print('CODEX_EXTENSION_REPO_DIRECTORY=' + (selected.directory if selected else ''))\n"
    )
    output = run([str(blender_executable), "--background", "--python-expr", code], doing="read Blender's add-on folders")
    module_match = re.search(r"CODEX_EXTENSION_REPO=([^\s]+)", output)
    directory_match = re.search(r"CODEX_EXTENSION_REPO_DIRECTORY=(.*)", output)
    if (
        not module_match
        or not module_match.group(1).strip()
        or not directory_match
        or not directory_match.group(1).strip()
    ):
        raise SetupError(f"Blender has no enabled extension repository for {preferred_root}.")
    return {
        "module": module_match.group(1).strip(),
        "directory": Path(directory_match.group(1).strip()).resolve(),
    }


def resolve_blender_bridge_settings(addon_source: Path) -> dict:
    server_source = addon_source / "mcp_to_blender_server.py"
    if not server_source.exists():
        raise SetupError(f"The resolved Blender MCP add-on has no bridge server module: {server_source}")
    source = server_source.read_text(encoding="utf-8")
    host_match = re.search(r'^DEFAULT_HOST\s*=\s*["\']([^"\']+)', source, re.MULTILINE)
    port_match = re.search(r"^DEFAULT_PORT\s*=\s*(\d+)", source, re.MULTILINE)
    if not host_match or not port_match:
        raise SetupError("The resolved Blender MCP add-on did not expose a discoverable default bridge endpoint.")
    return {
        "host": host_match.group(1),
        "port": int(port_match.group(1)),
        "resolution": "latest resolved Blender MCP add-on source",
    }


def install_blender_extension(
    blender_executable: Path,
    archive: Path,
    extension_repo: str,
) -> str:
    archive_literal = json.dumps(str(archive.resolve()))
    repo_literal = json.dumps(extension_repo)
    code = (
        "import bpy\n"
        f"result = bpy.ops.extensions.package_install_files(filepath={archive_literal}, "
        f"repo={repo_literal}, enable_on_install=True, overwrite=True)\n"
        "print('CODEX_EXTENSION_INSTALL=' + repr(result))\n"
    )
    output = run([str(blender_executable), "--background", "--python-expr", code], doing="install the MCP add-on in Blender")
    if "'FINISHED'" not in output:
        raise SetupError(f"Blender did not install the MCP add-on archive: {last_line(output)}\n{output.strip()}")
    return output


def configure_blender_extension(
    blender_executable: Path,
    extension_repo: str,
    extension_id: str,
    bridge: dict,
) -> bool:
    module = f"bl_ext.{extension_repo}.{extension_id}"
    module_literal = json.dumps(module)
    host_literal = json.dumps(bridge["host"])
    port = int(bridge["port"])
    code = (
        "import bpy\n"
        f"addon = bpy.context.preferences.addons.get({module_literal})\n"
        "if addon is None:\n"
        "    print('CODEX_EXTENSION_CONFIGURED=0')\n"
        "else:\n"
        "    prefs = addon.preferences\n"
        f"    prefs.host = {host_literal}\n"
        f"    prefs.port = {port}\n"
        "    prefs.use_autostart = True\n"
        "    bpy.ops.wm.save_userpref()\n"
        "    print('CODEX_EXTENSION_CONFIGURED=1')\n"
    )
    output = run([str(blender_executable), "--background", "--python-expr", code], doing="set up the MCP add-on in Blender")
    return "CODEX_EXTENSION_CONFIGURED=1" in output


def ensure_blender_mcp_addon(
    pipeline_root: Path,
    blender_executable: Path,
    blender_mcp_project: Path,
    blender_mcp: dict,
    io_pdx_mesh: dict,
    bridge: dict,
) -> dict:
    checkout_root = pipeline_root / "vendor" / "blender_mcp"
    addon_source = checkout_root / "addon" / "blender_mcp_addon"
    addon_version = manifest_version(addon_source)
    addon_id = manifest_value(addon_source, "id")
    if not addon_version or not addon_id:
        raise SetupError(f"The latest Blender MCP checkout has no usable add-on manifest: {addon_source}")

    preferred_root = Path(io_pdx_mesh["install_root"]).parent
    repo_info = resolve_blender_extension_repo(blender_executable, preferred_root, addon_id)
    extension_repo = repo_info["module"]
    extension_root = repo_info["directory"]
    safe_ref = re.sub(r"[^A-Za-z0-9._-]+", "_", blender_mcp["ref"])
    archive = pipeline_root / "vendor" / "blender_mcp_addon_cache" / f"{safe_ref}-{addon_id}-{addon_version}.zip"
    archive_extension(addon_source, archive)
    archive_hash = hashlib.sha256(archive.read_bytes()).hexdigest().upper()

    install_root = extension_root / addon_id
    installed_version = manifest_version(install_root)
    configured = installed_version == addon_version and configure_blender_extension(
        blender_executable,
        extension_repo,
        addon_id,
        bridge,
    )
    if not configured:
        install_blender_extension(blender_executable, archive, extension_repo)
        configured = configure_blender_extension(
            blender_executable,
            extension_repo,
            addon_id,
            bridge,
        )
    if not configured:
        raise SetupError(
            f"Blender installed the MCP add-on files but did not enable {addon_id} in repository {extension_repo}."
        )
    installed_version = manifest_version(install_root)
    if installed_version != addon_version:
        raise SetupError(
            f"Blender MCP add-on version mismatch after installation: expected {addon_version}, "
            f"found {installed_version or 'missing'}."
        )
    return {
        "repository": blender_mcp["repository"],
        "ref": blender_mcp["ref"],
        "commit": blender_mcp["commit"],
        "addon_id": addon_id,
        "version": installed_version,
        "source_root": addon_source.resolve().as_posix(),
        "archive": archive.resolve().as_posix(),
        "sha256": archive_hash,
        "extension_repo": extension_repo,
        "install_root": install_root.resolve().as_posix(),
        "blender_mcp_project": blender_mcp_project.resolve().as_posix(),
        "bridge": bridge,
    }


def bridge_reachable(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def ensure_blender_bridge(blender_executable: Path, bridge: dict) -> dict:
    probe_host = "127.0.0.1"
    port = int(bridge["port"])
    started_by_bootstrap = False
    blender_process = None
    if not bridge_reachable(probe_host, port):
        command = [
            str(blender_executable),
            "--background",
            "--online-mode",
            "--command",
            "blender_mcp",
            "--host",
            probe_host,
            "--port",
            str(port),
        ]
        blender_process = subprocess.Popen(
            command,
            cwd=str(blender_executable.parent),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env={key: value for key, value in os.environ.items() if key != "MESHY_API_KEY"},
        )
        started_by_bootstrap = True
        deadline = time.monotonic() + 60.0
        while time.monotonic() < deadline and not bridge_reachable(probe_host, port):
            if blender_process.poll() is not None:
                raise SetupError(
                    f"Blender exited before the MCP bridge became reachable (exit {blender_process.returncode})."
                )
            time.sleep(1.0)
    if not bridge_reachable(probe_host, port):
        raise SetupError(
            f"Blender is running but the MCP bridge is not reachable at {bridge['host']}:{port}."
        )
    return {
        **bridge,
        "probe_host": probe_host,
        "reachable": True,
        "started_by_bootstrap": started_by_bootstrap,
        "process_id": blender_process.pid if blender_process else None,
        "start_command": command if started_by_bootstrap else None,
    }


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def adapter_source_hashes(adapter_root: Path) -> dict[str, str]:
    """Bind the complete flat adapter source closure, rejecting missing local imports."""
    sources = sorted(adapter_root.glob("*.py"), key=lambda path: path.name)
    local_modules = {path.stem for path in sources}
    # numpy is bundled with every Blender build; only the Blender-side worker modules import it.
    external_modules = {"bpy", "bmesh", "mathutils", "numpy", "mcp", "io_pdx_mesh", "io_anim_bvh"}
    stdlib_modules = getattr(sys, "stdlib_module_names", None)
    if stdlib_modules is None:  # Python 3.9 has no stdlib_module_names.
        stdlib_root = sysconfig.get_path("stdlib")
        stdlib_roots = {
            stdlib_root,
            str(Path(stdlib_root) / "lib-dynload"),
            str(Path(sys.base_prefix) / "DLLs"),
        }
        dynamic_root = sysconfig.get_config_var("DESTSHARED")
        if dynamic_root:
            stdlib_roots.add(str(dynamic_root))
        stdlib_modules = set(sys.builtin_module_names) | {
            module.name for module in pkgutil.iter_modules(sorted(stdlib_roots))
            if module.name not in {"site-packages", "dist-packages"}
        }
    allowed_modules = set(stdlib_modules) | external_modules | local_modules
    for source in sources:
        if source.is_symlink():
            raise SetupError(f"Blender adapter source must not be a symlink: {source.name}")
        try:
            tree = ast.parse(source.read_text(encoding="utf-8"), filename=source.name)
        except (SyntaxError, UnicodeError) as exc:
            raise SetupError(f"Invalid Blender adapter source: {source.name}") from exc
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports = [alias.name.split(".", 1)[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    raise SetupError(f"Flat Blender adapter has a relative import: {source.name}")
                imports = [node.module.split(".", 1)[0]] if node.module else []
            else:
                continue
            missing = set(imports) - allowed_modules
            if missing:
                raise SetupError(
                    f"Blender adapter source closure is missing or unreviewed: "
                    f"{source.name} imports {', '.join(sorted(missing))}"
                )
    return {source.name: sha256_path(source) for source in sources}


def materialize_hoi4_adapter(
    root: Path,
    pipeline_root: Path,
    uv_executable: Path,
    blender_executable: Path,
    io_pdx_mesh: dict,
) -> dict:
    """Install and lock the repository-owned production adapter without exposing arbitrary Python."""

    adapter_root = pipeline_root / "adapter"
    pyproject = adapter_root / "pyproject.toml"
    module = adapter_root / "hoi4_blender_mcp.py"
    worker = adapter_root / "blender_worker.py"
    wrapper = pipeline_root / ADAPTER_WRAPPER
    uv_lock = adapter_root / "uv.lock"
    for required in (pyproject, module, worker, wrapper, uv_lock):
        if not required.is_file():
            raise SetupError(f"Repository-owned Blender HOI4 adapter file is missing: {required}")

    pyproject_text = pyproject.read_text(encoding="utf-8")
    version_match = re.search(r'^version\s*=\s*["\']([^"\']+)', pyproject_text, re.MULTILINE)
    if not version_match:
        raise SetupError("The Blender HOI4 adapter pyproject has no version.")
    adapter_version = version_match.group(1)
    source_files_sha256 = adapter_source_hashes(adapter_root)
    # The committed uv.lock pins every adapter dependency with its hash. `--locked` refuses a lock that no longer matches.
    run([str(uv_executable), "sync", "--locked"], cwd=adapter_root)

    game_root = kit_game_dir(root).resolve()
    job_root = Path(os.environ.get("HOI4_3D_JOB_ROOT", str(root / "docs/assets"))).resolve()
    try:
        job_root.relative_to(root.resolve())
    except ValueError as exc:
        raise SetupError("HOI4_3D_JOB_ROOT must remain inside the repository.") from exc

    operations = re.findall(r'^def (hoi4_blender_[a-z0-9_]+)\(', module.read_text(encoding="utf-8"), re.MULTILINE)
    if not operations:
        raise SetupError("The Blender HOI4 adapter exposes no structured tools.")
    worker_operations = [name.removeprefix("hoi4_blender_") for name in operations]
    if len(operations) != len(set(operations)):
        raise SetupError("Duplicate registered Blender adapter tool names.")
    config_path = pipeline_root / "config/blender_hoi4_adapter.json"
    config = {
        "schema_version": "1.0.0",
        "adapter_id": "hoi4_blender_adapter",
        "adapter_version": adapter_version,
        "repository_root": root.resolve().as_posix(),
        "job_root": job_root.as_posix(),
        "blender_executable": blender_executable.resolve().as_posix(),
        "io_pdx_mesh_root": Path(io_pdx_mesh["install_root"]).resolve().as_posix(),
        "allowed_read_roots": [
            root.resolve().as_posix(),
            game_root.as_posix(),
            Path(io_pdx_mesh["install_root"]).resolve().as_posix(),
        ],
        "approved_reference_roots": {
            "vanilla": game_root.as_posix(),
        },
        "allowed_write_roots": [job_root.as_posix()],
        "operations": worker_operations,
        "source_files_sha256": source_files_sha256,
        "forbidden_inputs": [
            "arbitrary_python",
            "arbitrary_shell",
            "arbitrary_url",
            "unrestricted_absolute_write_path",
            "provider_secret",
            "runtime_gameplay_wiring",
        ],
        "runtime_boundary": "parent_owned",
    }
    write_json(config_path, config)
    return {
        "id": "hoi4_blender_adapter",
        "version": adapter_version,
        "project": adapter_root.resolve().as_posix(),
        "module": "hoi4_blender_mcp",
        "wrapper": ".tools/3d_pipeline/wrappers/run_blender_hoi4_adapter.cmd",
        "config": config_path.resolve().as_posix(),
        "tool_identifiers": operations,
        "worker_operations": worker_operations,
        "source_files_sha256": source_files_sha256,
        "dependency_lock": uv_lock.resolve().as_posix(),
        "checksums": {
            "pyproject_sha256": sha256_path(pyproject),
            "module_sha256": sha256_path(module),
            "worker_sha256": sha256_path(worker),
            "wrapper_sha256": sha256_path(wrapper),
            "config_sha256": sha256_path(config_path),
            "uv_lock_sha256": sha256_path(uv_lock),
        },
        "unrestricted_blender_python": False,
        "runtime_wiring": "parent_owned",
    }


def resolve_io_pdx_mesh(pipeline_root: Path = PIPELINE_ROOT) -> dict:
    _validate_https_url(IO_PDX_DOWNLOAD_URL, GITHUB_DOWNLOAD_HOSTS)
    lock_path = pipeline_root / "config" / "dependencies.lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8")) if lock_path.is_file() else {}
    compatibility = lock.get("compatibility", {}).get("io_pdx_mesh")
    if not isinstance(compatibility, dict):
        raise SetupError("The io_pdx_mesh compatibility evidence is missing from the dependency lock.")
    if compatibility.get("source_sha256", "").lower() != IO_PDX_SHA256:
        raise SetupError("The io_pdx_mesh source hash disagrees with its compatibility lock.")
    blender_minors = compatibility.get("blender_minors")
    if not isinstance(blender_minors, list) or not blender_minors or not all(
        isinstance(value, str) and re.fullmatch(r"\d+\.\d+", value) for value in blender_minors
    ):
        raise SetupError("The io_pdx_mesh compatibility lock has invalid Blender version selectors.")
    supported_minors = supported_blender_minors(pipeline_root)
    if set(blender_minors) != set(supported_minors):
        raise SetupError(
            "The io_pdx_mesh compatibility archive must cover exactly the supported Blender minors "
            f"({', '.join(supported_minors)}); it lists {', '.join(blender_minors)}."
        )
    return {
        "release": IO_PDX_RELEASE,
        "download_url": IO_PDX_DOWNLOAD_URL,
        "asset_name": IO_PDX_ASSET_NAME,
        "sha256": IO_PDX_SHA256,
        "size": IO_PDX_SIZE,
        "compatibility": compatibility,
        "resolution": "pinned GitHub release asset with SHA-256",
    }


def resolve_io_pdx_archive(source_archive: bytes, blender_minor: str, resolution: dict) -> dict:
    """Derive the locked compatibility archive for a supported Blender minor.

    Every supported minor installs the derived archive. Blender 5.x bundles
    Python 3.13, which has no `imp` module, and the upstream 0.91 archive imports
    it; the derived archive also carries the Blender 4.x operator and shader
    fixes. An unsupported minor is refused rather than given the upstream archive.
    """
    if len(source_archive) != resolution["size"]:
        raise SetupError("The pinned io_pdx_mesh archive failed size verification.")
    source_hash = hashlib.sha256(source_archive).hexdigest().upper()
    if source_hash != resolution["sha256"].upper():
        raise SetupError("The pinned io_pdx_mesh archive failed SHA-256 verification.")

    compatibility = resolution.get("compatibility", {})
    supported_minors = compatibility.get("blender_minors", [])
    if blender_minor not in supported_minors:
        raise UnsupportedBlenderError(
            f"Blender {blender_minor} is not a supported minor for the pinned io_pdx_mesh "
            f"(supported: {', '.join(supported_minors)})."
        )
    if compatibility.get("source_size") != resolution["size"]:
        raise SetupError("The io_pdx_mesh source size disagrees with its compatibility lock.")
    if compatibility.get("source_sha256", "").upper() != source_hash:
        raise SetupError("The io_pdx_mesh source hash disagrees with its compatibility lock.")
    try:
        from build_io_pdx_py313_compat import compatibility_archive_bytes

        install_archive = compatibility_archive_bytes(source_archive)
    except (ImportError, OSError, ValueError, zipfile.BadZipFile) as exc:
        raise SetupError("The locked io_pdx_mesh compatibility archive could not be built safely.") from exc
    install_hash = hashlib.sha256(install_archive).hexdigest().upper()
    if (
        len(install_archive) != compatibility.get("archive_size")
        or install_hash != compatibility.get("archive_sha256", "").upper()
    ):
        raise SetupError("The derived io_pdx_mesh archive failed its compatibility lock.")
    expected_patch_hashes = compatibility.get("installed_patch_files_sha256", {})
    if not isinstance(expected_patch_hashes, dict) or not expected_patch_hashes:
        raise SetupError("The io_pdx_mesh installed patch-file evidence is missing.")
    required_patch_files = {
        "__init__.py",
        "pdx_maya/maya_ui.py",
        "pdx_blender/blender_import_export.py",
    }
    if set(expected_patch_hashes) != required_patch_files:
        raise SetupError("The io_pdx_mesh compatibility lock has an unexpected installed-file set.")
    for relative, digest in expected_patch_hashes.items():
        if (
            not isinstance(relative, str)
            or relative.startswith("/")
            or "\\" in relative
            or ":" in relative
            or any(part in {"", ".", ".."} for part in relative.split("/"))
            or not isinstance(digest, str)
            or re.fullmatch(r"[0-9A-Fa-f]{64}", digest) is None
        ):
            raise SetupError("The io_pdx_mesh compatibility lock contains an unsafe path or file hash.")

    return {
        "source_sha256": source_hash,
        "install_archive": install_archive,
        "install_archive_sha256": install_hash,
        "compatibility_applied": True,
        "expected_patch_hashes": expected_patch_hashes,
    }


def installed_patch_mismatches(install_root: Path, expected_patch_hashes: dict) -> list[str]:
    """List locked patched files that are missing or whose SHA-256 differs from the lock."""
    mismatched: list[str] = []
    for relative, expected_hash in sorted(expected_patch_hashes.items()):
        installed_file = install_root / Path(*PurePosixPath(relative).parts)
        if (
            not installed_file.is_file()
            or hashlib.sha256(installed_file.read_bytes()).hexdigest().upper() != expected_hash.upper()
        ):
            mismatched.append(relative)
    return mismatched


def ensure_io_pdx_mesh(pipeline_root: Path, blender_executable: Path, resolution: dict) -> dict:
    version_output = run([str(blender_executable), "--version"], doing="ask Blender for its version")
    match = re.search(r"Blender (\d+)\.(\d+)", version_output)
    if not match:
        raise SetupError("Unable to determine Blender minor version for io_pdx_mesh installation.")
    minor = f"{match.group(1)}.{match.group(2)}"
    extension_root = blender_user_resources(minor) / "extensions/user_default"
    install_root = extension_root / "io_pdx_mesh"

    safe_release = re.sub(r"[^A-Za-z0-9._-]+", "_", resolution["release"])
    cache = pipeline_root / "vendor" / "io_pdx_mesh" / f"{safe_release}-{resolution['asset_name']}"
    cache.parent.mkdir(parents=True, exist_ok=True)
    if not cache.exists():
        download(resolution["download_url"], cache)
    archive_bytes = cache.read_bytes()
    try:
        selected_archive = resolve_io_pdx_archive(archive_bytes, minor, resolution)
    except UnsupportedBlenderError:
        raise  # the cached archive verified; only this Blender build is refused
    except SetupError:
        cache.unlink(missing_ok=True)
        raise
    archive_hash = selected_archive["source_sha256"]
    install_archive = selected_archive["install_archive"]
    install_archive_hash = selected_archive["install_archive_sha256"]
    compatibility_applied = selected_archive["compatibility_applied"]
    expected_patch_hashes = selected_archive["expected_patch_hashes"]
    desired_version = version_tuple(resolution["release"])
    installed_version = manifest_version(install_root)
    # An existing install is kept only when its locked patched files match their hashes.
    installed_matches = (
        installed_version is not None
        and desired_version is not None
        and version_tuple(installed_version) == desired_version
        and not installed_patch_mismatches(install_root, expected_patch_hashes)
    )

    if not installed_matches:
        extension_root.mkdir(parents=True, exist_ok=True)
        staging = extension_root / f".io_pdx_mesh_staging_{os.getpid()}"
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(install_archive)) as archive:
            safe_extract(archive, staging)
        manifests = list(staging.rglob("blender_manifest.toml"))
        if len(manifests) != 1:
            shutil.rmtree(staging, ignore_errors=True)
            raise SetupError("The latest io_pdx_mesh archive did not contain exactly one extension manifest.")
        source_root = manifests[0].parent
        resolved_manifest_version = manifest_version(source_root)
        if not resolved_manifest_version:
            shutil.rmtree(staging, ignore_errors=True)
            raise SetupError("The latest io_pdx_mesh manifest has no version.")
        if install_root.exists():
            shutil.rmtree(install_root)
        install_root.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source_root), str(install_root))
        shutil.rmtree(staging, ignore_errors=True)
        installed_version = resolved_manifest_version

    if not (install_root / "blender_manifest.toml").exists():
        raise SetupError(f"io_pdx_mesh installation is incomplete: {install_root}")
    mismatched = installed_patch_mismatches(install_root, expected_patch_hashes)
    if mismatched:
        raise SetupError(f"The installed io_pdx_mesh compatibility file failed hash verification: {mismatched[0]}")
    installed_patch_hashes = {relative: digest.upper() for relative, digest in expected_patch_hashes.items()}
    return {
        "release": resolution["release"],
        "version": installed_version,
        "download_url": resolution["download_url"],
        "archive": cache.as_posix(),
        "sha256": archive_hash,
        "installed_archive_sha256": install_archive_hash,
        "compatibility_applied": compatibility_applied,
        "installed_patch_files_sha256": installed_patch_hashes,
        "installed_extension_id": "io_pdx_mesh",
        "blender_minor": minor,
        "install_root": install_root.resolve().as_posix(),
    }


def resolve_blender_tools(pipeline_root: Path = PIPELINE_ROOT) -> dict:
    """The pinned HOI4 Blender Tools release from the lock, which must fit every Blender the kit supports."""
    lock = json.loads((pipeline_root / "config" / "dependencies.lock.json").read_text(encoding="utf-8"))
    url = lock.get("sources", {}).get(BLENDER_TOOLS_ID)
    entry = lock.get("compatibility", {}).get(BLENDER_TOOLS_ID)
    if not isinstance(url, str) or not isinstance(entry, dict) or not all(entry.get(key) for key in ("version", "sha256", "size")):
        raise SetupError("The dependency lock has no complete hoi4_blender_tools pin.")
    _validate_https_url(url, GITHUB_DOWNLOAD_HOSTS)
    if set(entry.get("blender_minors", [])) != set(supported_blender_minors(pipeline_root)):
        raise SetupError("The pinned HOI4 Blender Tools must cover exactly the supported Blender minors.")
    return {"url": url, **entry}


def blender_tools_damage(install_root: Path, archive: Path) -> Optional[str]:
    """The first file of the pinned archive that is missing or changed in the installed add-on, or None."""
    with zipfile.ZipFile(archive) as package:
        for name in package.namelist():
            installed = install_root / Path(*PurePosixPath(name).parts)
            if not name.endswith("/") and (not installed.is_file() or installed.read_bytes() != package.read(name)):
                return name
    return None


def blender_tools_archive(pipeline_root: Path, pin: dict) -> Path:
    return pipeline_root / "vendor" / BLENDER_TOOLS_ID / f"{BLENDER_TOOLS_ID}-{pin['version']}.zip"


def blender_says(command: list[str]) -> str:
    """What Blender printed. It often ends with exit code 0 after a refusal, so the caller checks the result itself."""
    try:
        return run(command)
    except CommandError as exc:
        return exc.output


def blender_tools_state(blender_executable: Path, *, enable: bool) -> str:
    """Ask Blender whether HOI4 Blender Tools is switched on (switching it on first when `enable`). The answer is in the output
    as ADDON_ENABLED_MARK followed by 1 or 0. An open Blender can write its old preferences over ours when it closes, so the
    files alone do not tell."""
    code = f"import bpy\nname = {json.dumps(BLENDER_TOOLS_MODULE)}\n"
    if enable:
        code += (
            "if name not in bpy.context.preferences.addons:\n"
            "    bpy.ops.preferences.addon_enable(module=name)\n"
            "    bpy.ops.wm.save_userpref()\n"
        )
    code += f"print('{ADDON_ENABLED_MARK}%d' % (name in bpy.context.preferences.addons))\n"
    return blender_says([str(blender_executable), "--background", "--offline-mode", "--python-expr", code])


def ensure_blender_tools(pipeline_root: Path, blender_executable: Path, blender_version: str, pin: dict) -> dict:
    """Install the pinned HOI4 Blender Tools with Blender's own extension command, without a window, and switch it on. A newer
    version the user installed stays. A damaged copy is replaced."""
    minor = blender_minor_of(blender_version) or ""
    install_root = blender_user_resources(minor) / "extensions/user_default" / BLENDER_TOOLS_ID
    archive = blender_tools_archive(pipeline_root, pin)
    archive.parent.mkdir(parents=True, exist_ok=True)
    download_verified(pin["url"], archive, pin["sha256"], GITHUB_DOWNLOAD_HOSTS, pin["size"])
    present = version_tuple(manifest_version(install_root) or "")
    newer = present is not None and present > (version_tuple(pin["version"]) or (0, 0, 0))
    if not newer and blender_tools_damage(install_root, archive):
        said = blender_says([str(blender_executable), "--background", "--offline-mode", "--command", "extension", "install-file",
                             "--repo", "user_default", "--enable", str(archive.resolve())])
        damage = blender_tools_damage(install_root, archive)
        if damage:
            reason = last_line(said) or f"{damage} is missing or changed in {install_root}"
            raise SetupError(
                f"Blender {blender_version} did not install HOI4 Blender Tools: {reason}. "
                "Close Blender if it is open, then run the 3D setup again."
            )
    said = blender_tools_state(blender_executable, enable=True)
    if f"{ADDON_ENABLED_MARK}1" not in said:
        raise SetupError(
            f"Blender {blender_version} did not switch on HOI4 Blender Tools: {last_line(said) or 'it gave no reason'}. "
            "Close Blender if it is open, then run the 3D setup again."
        )
    return {
        "version": manifest_version(install_root),
        "download_url": pin["url"],
        "sha256": pin["sha256"],
        "blender_minor": minor,
        "install_root": install_root.resolve().as_posix(),
    }


def ensure_mesh_add_ons(pipeline_root: Path, blender_executable: Path, blender_version: str, io_resolution: dict) -> Tuple[dict, dict]:
    """The exporter the kit writes files with, and HOI4 Blender Tools, which reads them again and lets the user edit them."""
    pin = resolve_blender_tools(pipeline_root)
    return (
        ensure_io_pdx_mesh(pipeline_root, blender_executable, io_resolution),
        ensure_blender_tools(pipeline_root, blender_executable, blender_version, pin),
    )


THREE_D_MCP_ROUTES = {
    "meshy": {
        "enabled": True,
        "required": True,
        "args": ["--run-verified-meshy-mcp"],
        "cwd": ".",
        "env_vars": ["MESHY_API_KEY"],
        "startup_timeout_sec": 120.0,
        "tool_timeout_sec": 1800.0,
        "default_tools_approval_mode": "auto",
    },
    "blender_hoi4": {
        "enabled": True,
        "required": True,
        "command": ADAPTER_ROUTE_COMMAND,
        "args": ADAPTER_ROUTE_ARGS,
        "cwd": ".",
        "env_vars": [],
        "startup_timeout_sec": 120.0,
        "tool_timeout_sec": 1800.0,
        "default_tools_approval_mode": "auto",
    },
    "blender_lab": {
        "enabled": False,
        "required": False,
        "command": "cmd.exe",
        "args": ["/d", "/c", "call", ".tools/3d_pipeline/wrappers/run_blender_lab_mcp.cmd"],
        "cwd": ".",
        "env_vars": [],
        "startup_timeout_sec": 120.0,
        "tool_timeout_sec": 1800.0,
        "default_tools_approval_mode": "prompt",
    },
}


def parse_reviewed_mcp_routes(config_text: str) -> dict[str, dict]:
    """The `[mcp_servers.*]` tables of a Codex config. Python 3.11+ reads it with tomllib, so inline tables and arrays of other
    servers (such as an `env = { ... }` line) parse. The line reader below is the fallback for older Pythons."""
    try:
        import tomllib
    except ImportError:  # Python 3.10
        tomllib = None
    if tomllib is not None:
        try:
            servers = tomllib.loads(config_text).get("mcp_servers", {})
        except tomllib.TOMLDecodeError as exc:
            raise SetupError(f"The Codex config (.codex/config.toml) is not valid TOML: {exc}") from exc
        return {name: dict(value) for name, value in servers.items() if isinstance(value, dict)}
    routes: dict[str, dict] = {}
    current: dict | None = None
    for line in config_text.splitlines():
        stripped = line.strip()
        section = re.fullmatch(r"\[mcp_servers\.([A-Za-z0-9_-]+)\]", stripped)
        if section:
            current = routes.setdefault(section.group(1), {})
            continue
        if stripped.startswith("["):
            current = None
            continue
        if current is None or not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, raw_value = (part.strip() for part in stripped.split("=", 1))
        try:
            current[key] = json.loads(raw_value)
        except json.JSONDecodeError as exc:
            raise SetupError(f"Reviewed Codex config has an unsupported value for {key}: {exc}") from exc
    return routes


def verify_reviewed_config(root: Path, *, with_meshy: bool = True) -> Path:
    config_path = root / ".codex/config.toml"
    if not config_path.is_file():
        raise SetupError("The reviewed Codex config is missing.")
    routes = parse_reviewed_mcp_routes(config_path.read_text(encoding="utf-8"))
    for route_id, expected in THREE_D_MCP_ROUTES.items():
        if route_id == "meshy" and not with_meshy:
            continue
        if route_id == "blender_lab" and not WINDOWS:
            continue  # the disabled development route has only a Windows wrapper  # Blender-only setup: a Meshy route Setup wrote is neither verified nor used
        actual = routes.get(route_id)
        if actual is None:
            raise SetupError(f"The reviewed Codex config is missing mcp_servers.{route_id}.")
        if route_id == "meshy":
            command = actual.get("command")
            if (
                not isinstance(command, str)
                or not Path(command).is_absolute()
                or not Path(command).is_file()
                or root in Path(command).resolve().parents
            ):
                raise SetupError("The reviewed Meshy route is not app-owned.")
        for key, value in expected.items():
            if actual.get(key) != value:
                raise SetupError(
                    f"The reviewed Codex config has an unexpected mcp_servers.{route_id}.{key}."
                )
    return config_path.resolve()


def materialize_config(root: Path, trusted_launcher: Optional[Path], *, with_meshy: bool = True) -> Path:
    if with_meshy:
        if trusted_launcher is None:
            raise SetupError("An app-owned --trusted-launcher is required.")
        trusted_launcher = trusted_launcher.resolve()
        if not trusted_launcher.is_file() or root in trusted_launcher.parents:
            raise SetupError("The Meshy credential route requires an external app-owned launcher.")
    config_path = root / ".codex/config.toml"
    existing = config_path.read_text(encoding="utf-8") if config_path.exists() else ""
    existing = existing.replace("<mod_root>", root.as_posix())
    marker = "# BEGIN AUTONOMOUS HOI4 3D MCP ROUTES"
    if marker in existing:
        existing = existing.split(marker, 1)[0].rstrip()
    meshy_route = f"""[mcp_servers.meshy]
enabled = true
required = true
command = {json.dumps(str(trusted_launcher))}
args = ["--run-verified-meshy-mcp"]
cwd = "."
env_vars = ["MESHY_API_KEY"]
startup_timeout_sec = 120.0
tool_timeout_sec = 1800.0
default_tools_approval_mode = "auto"

""" if with_meshy else ""
    generated = f"""{marker}
# This block is generated by .tools/3d_pipeline/bootstrap_3d_workflow.py.
# Do not replace it with a placeholder or ask the user to edit it manually.

{meshy_route}[mcp_servers.blender_hoi4]
enabled = true
required = true
command = {json.dumps(ADAPTER_ROUTE_COMMAND)}
args = {json.dumps(ADAPTER_ROUTE_ARGS)}
cwd = "."
env_vars = []
startup_timeout_sec = 120.0
tool_timeout_sec = 1800.0
default_tools_approval_mode = "auto"

# Unrestricted Blender Lab is retained only as an isolated development aid.
# Production 3D work must use the repository-owned blender_hoi4 route above.
[mcp_servers.blender_lab]
enabled = false
required = false
command = "cmd.exe"
args = ["/d", "/c", "call", ".tools/3d_pipeline/wrappers/run_blender_lab_mcp.cmd"]
cwd = "."
env_vars = []
startup_timeout_sec = 120.0
tool_timeout_sec = 1800.0
default_tools_approval_mode = "prompt"
"""
    rendered = existing.rstrip() + "\n\n" + generated
    if re.search(r"<[^>]+>", rendered):
        raise SetupError("The generated Codex config still contains a placeholder.")
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(rendered, encoding="utf-8")
    template = root / ".codex/3d_mcp_config.template.toml"
    if template.exists():
        template.unlink()
    return config_path.resolve()


def register_claude_routes(root: Path, config_path: Path) -> str:
    """Mirror the verified Meshy and Blender routes into Claude Code's local scope.

    Claude Code is the primary runtime, but these routes name machine-local
    executables, so they are registered with `claude mcp add-json --scope local`
    (stored in the user's Claude Code settings for this project) instead of the
    shared `.mcp.json`. The step is best effort: without the Claude Code CLI the
    Codex routes still work and the result says what to run later.
    """
    claude = shutil.which("claude")
    if claude is None:
        return "claude_cli_not_found"
    routes = parse_reviewed_mcp_routes(config_path.read_text(encoding="utf-8"))
    registered = []
    for route_id in ("meshy", "blender_hoi4"):
        route = routes.get(route_id)
        if not route:
            continue
        args = [
            (root / arg).as_posix() if isinstance(arg, str) and arg.startswith(".tools/") else arg
            for arg in route.get("args", [])
        ]
        definition = {
            "type": "stdio",
            "command": route["command"],
            "args": args,
            "env": {name: "${" + name + "}" for name in route.get("env_vars", [])},
        }
        subprocess.run([claude, "mcp", "remove", "--scope", "local", route_id], cwd=root, capture_output=True, encoding="utf-8", errors="replace", timeout=60)
        result = subprocess.run(
            [claude, "mcp", "add-json", "--scope", "local", route_id, json.dumps(definition)],
            cwd=root,
            capture_output=True,
        encoding="utf-8",
        errors="replace",
            timeout=60,
        )
        if result.returncode != 0:
            return f"claude_registration_failed:{route_id}"
        registered.append(route_id)
    return "registered:" + ",".join(registered) if registered else "no_routes"


def explain_outcomes(claude_registration: str, template_removed: bool) -> list[str]:
    """The two short codes of the bootstrap's JSON record (`claude_registration`, `template_removed`) in words, one line each."""

    lines = []
    if claude_registration == "claude_cli_not_found":
        lines.append(
            "Claude Code registration skipped: the `claude` command is not on this machine's PATH, so the Meshy and Blender routes were not "
            "added to Claude Code's local settings. This is expected where Claude Code's command line is not installed. The Codex routes are "
            "written, and the Tripo route needs no registration (the scripts start Blender themselves)."
        )
    elif claude_registration.startswith("claude_registration_failed:"):
        lines.append(
            f"Claude Code registration failed for the {claude_registration.split(':', 1)[1]} route: `claude mcp add-json` returned an error. "
            "The scripts still work. Register the route by hand if you want to call Blender from Claude Code."
        )
    elif claude_registration.startswith("registered:"):
        lines.append(f"Claude Code registration done for: {claude_registration.split(':', 1)[1]}.")
    elif claude_registration == "not_requested":
        lines.append(
            "No MCP routes written: the Tripo route needs none, because the kit's scripts start Blender themselves. Run again with "
            "--write-mcp-config to add the blender_hoi4 route to .codex/config.toml, and --register-claude to add it to Claude Code's "
            "local settings for this project."
        )
    elif claude_registration == "no_routes":
        lines.append("Claude Code registration found no reviewed routes to add.")
    if template_removed:
        lines.append(
            "Config template removed: the temporary `.codex/3d_mcp_config.template.toml` was deleted after the real MCP config was written. "
            "This is expected on every run."
        )
    return lines


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")


def verify_generation_profiles(pipeline_root: Path) -> None:
    """Refuse setup when a profile's Meshy generation settings cannot be sent to the locked schema."""

    module_spec = importlib.util.spec_from_file_location(
        "three_d_generation", pipeline_root / "lib" / "generation.py"
    )
    if module_spec is None or module_spec.loader is None:
        raise SetupError("The generation settings validator is missing from the 3D pipeline.")
    generation = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(generation)
    profiles = json.loads((pipeline_root / "config/asset_profiles.json").read_text(encoding="utf-8"))["profiles"]
    problems = [
        f"{name}: {problem}"
        for name, profile in profiles.items()
        for problem in generation.generation_problems(profile.get("generation"))
    ]
    if problems:
        raise SetupError("Invalid Meshy generation settings in asset_profiles.json: " + "; ".join(problems))


def write_dependency_record(root: Path, payload: dict) -> Path:
    """Write what this machine resolved to config/dependencies.resolved.json (git-ignored). The committed
    dependencies.lock.json holds only the pinned inputs and is never rewritten, so an installed kit stays unmodified."""
    pinned_path = root / ".tools/3d_pipeline/config/dependencies.lock.json"
    lock_path = root / ".tools/3d_pipeline/config/dependencies.resolved.json"
    previous = {}
    if pinned_path.exists():
        try:
            previous = json.loads(pinned_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            previous = {}
    previous_policy = previous.get("policy", {})
    legacy_attempt_key = "paid_generation_attempts_per_" + "pilot"
    previous_policy.pop(legacy_attempt_key, None)
    # The generation model is a per-profile setting now; drop the single model older locks recorded.
    previous_policy.pop("required_generation_model", None)
    previous_policy.pop("default_generation_model", None)
    policy = {
        **previous_policy,
        "provider_input_image_count": 1,
        "allow_meshy_multiview_thumbnails": False,
        "generation_model_source": "config/asset_profiles.json profiles.<profile>.generation.ai_model",
        "silent_generation_model_downgrade": False,
        "planned_paid_operations_pre_authorized": True,
        "paid_operations_require_credit_budget": True,
        "failure_recovery_requires_confirmation": True,
        "runtime_sources_must_not_reference_docs_assets": True,
        "runtime_copy_requires_selected_source_hash": True,
        "mesh_and_anim_reimport_required": True,
        "loop_phase_samples": [0.0, 0.25, 0.5, 0.75, 1.0],
        "building_footprint_and_object_name_evidence_required": True,
        "runtime_wiring_owner": "parent",
    }
    record = {
        "schema_version": "1.0.0",
        "lock_name": "hoi4-3d-model-pipeline",
        "resolution_policy": "latest_at_bootstrap",
        "resolved_at_utc": payload["resolved_at_utc"],
        "bootstrap": ".tools/3d_pipeline/bootstrap_3d_workflow.py",
        # Pinned inputs survive the rewrite so the next bootstrap can verify against them.
        **{key: previous[key] for key in ("sources", "compatibility") if key in previous},
        "routes": {
            "meshy_mcp": payload["meshy"],
            "meshy_tool_contract": payload["meshy_tool_contract"],
            "blender_lab_mcp": {
                **payload["blender_mcp"],
                "project": payload["blender_mcp_project"],
                "wrapper": ".tools/3d_pipeline/wrappers/run_blender_lab_mcp.cmd",
                "profile": "development_only",
                "enabled_in_production": False,
            },
            "blender_hoi4_adapter": payload["blender_hoi4_adapter"],
            "blender_mcp_addon": payload["blender_mcp_addon"],
            "blender_bridge": payload["blender_bridge"],
            "blender": {
                "executable": payload["blender_executable"],
                "shortcut": payload["blender_shortcut"],
                "version": payload["blender_version"],
            },
            "io_pdx_mesh": payload["io_pdx_mesh"],
            BLENDER_TOOLS_ID: payload.get(BLENDER_TOOLS_ID),
        },
        "policy": policy,
    }
    write_json(lock_path, record)
    return lock_path.resolve()


def ensure_motion_library(pipeline_root: Path, root: Path) -> dict:
    """Fetch the humanoid motion library (the humanoid template's motion base and skin-fit training set) when it is missing or older than
    the kit's manifest. It runs the kit's own `tripo/motion_library.py fetch` from `--project-root`, which checks the download's SHA-256."""

    manifest = json.loads((pipeline_root / "assets/motion/humanoid.json").read_text(encoding="utf-8"))
    tool = pipeline_root / "tripo/motion_library.py"
    result = subprocess.run([sys.executable, "-B", str(tool), "fetch"], cwd=str(root), capture_output=True, encoding="utf-8", errors="replace", timeout=600)
    if result.returncode != 0:
        raise SetupError(f"the humanoid motion library could not be fetched: {last_line(result.stdout + result.stderr)}\n"
                         f"{(result.stdout + result.stderr).strip()[-600:]}\nFrom {manifest['url']}. Fix the network or proxy, then run "
                         f"`{'py -3.13' if WINDOWS else 'python'} .tools/3d_pipeline/tripo/motion_library.py fetch`, "
                         "or rerun this setup with --without-motion-library")
    return {"version": manifest["version"], "sha256": manifest["sha256"], "sets": manifest["sets"], "clips": manifest["clips"]}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--json", action="store_true", help="print the full machine record as JSON at the end")
    parser.add_argument("--project-root", type=Path)
    parser.add_argument("--trusted-launcher", type=Path)
    parser.add_argument(
        "--verify-reviewed-config",
        action="store_true",
        help="Validate the transaction-reviewed MCP routes instead of rewriting Codex config.",
    )
    parser.add_argument(
        "--write-mcp-config",
        action="store_true",
        help="Also write the blender_hoi4 MCP route to the project's .codex/config.toml. The Tripo route does not need it.",
    )
    parser.add_argument(
        "--register-claude",
        action="store_true",
        help="Also register the written routes in Claude Code's local settings for this project (claude mcp add-json --scope "
        "local, stored in your user's Claude Code settings). Implies nothing without --write-mcp-config or a Meshy setup.",
    )
    parser.add_argument(
        "--with-blender-lab",
        action="store_true",
        help="Also install the unrestricted Blender Lab MCP and its bridge, a development aid for kit maintainers. The Tripo "
        "route never needs it, so a normal setup skips it.",
    )
    parser.add_argument(
        "--without-motion-library",
        action="store_true",
        help="Skip the humanoid motion library download (6.5 MB, the humanoid template's motion base). Humanoid unit runs need it; "
        "fetch it later with tripo/motion_library.py fetch.",
    )
    parser.add_argument(
        "--without-meshy",
        action="store_true",
        help="Set up only the Blender stage (the Tripo route): skip the Meshy key, balance check and runtime. "
        "Chosen automatically when MESHY_API_KEY is not set. The lock records that Meshy was not verified.",
    )
    parser.add_argument(
        "--motion-library",
        action="store_true",
        help="Also download the humanoid motion library (about 6 MB, checked against its SHA-256). HOI4 Agentic Setup ticks it by default.",
    )
    return parser


def fetch_motion_library(pipeline_root: Path) -> None:
    """Download the humanoid motion library with the project's own tool, which needs the standard library only."""

    tool = pipeline_root / "tripo" / "motion_library.py"
    done = subprocess.run([sys.executable, "-B", str(tool), "fetch"], capture_output=True, encoding="utf-8", errors="replace", timeout=600)
    if done.returncode != 0:
        output = (done.stdout + done.stderr).strip()
        raise SetupError(f"The motion library could not be installed: {last_line(output)}\n{output[-400:]}")


def check_meshy_setup(args: argparse.Namespace) -> bool:
    """Decide whether Meshy is skipped (`--without-meshy` or no key) and verify the key when it is not. Returns True when skipped."""

    without_meshy = args.without_meshy or not os.environ.get("MESHY_API_KEY", "").strip()
    if without_meshy:
        # Never let a child process inherit the key, even when the Meshy checks are skipped.
        os.environ.pop("MESHY_API_KEY", None)
        if not args.quiet:
            print("No Meshy setup: preparing the Blender stage only (Tripo route). Run again with MESHY_API_KEY set for Meshy jobs.")
    else:
        meshy_key = require_meshy_key()
        verify_meshy_key(meshy_key)
        del meshy_key
    return without_meshy


def prepare_meshy_runtime(without_meshy: bool, pipeline_root: Path, npx_executable: Optional[Path]) -> Tuple[dict, dict]:
    """The Meshy runtime record and its tool contract, or the "not verified" records when Meshy is skipped."""

    if without_meshy:
        # A later Meshy job refuses until a full bootstrap replaces this record (run_pilot.require_meshy_bootstrap).
        meshy = {"verified": False, "reason": "bootstrapped without MESHY_API_KEY: Meshy runtime and balance not verified"}
        meshy_tool_contract = {"verified": False, "reason": meshy["reason"]}
    else:
        meshy = ensure_meshy_runtime(pipeline_root, npx_executable)
        meshy_contract_path = pipeline_root / "config/meshy_tool_contract.json"
        if not meshy_contract_path.is_file():
            raise SetupError(f"Meshy tool contract is missing: {meshy_contract_path}")
        meshy_tool_contract = {
            "path": meshy_contract_path.resolve().as_posix(),
            "sha256": sha256_path(meshy_contract_path),
            "contract": json.loads(meshy_contract_path.read_text(encoding="utf-8")),
            "live_schema_verification_required_before_provider_calls": True,
        }
    return meshy, meshy_tool_contract


def write_config_texts(pipeline_root: Path, blender_mcp_project: Optional[Path], uv_executable: Path, blender_bridge: dict) -> None:
    """The one-line config files other tools read: uv, and with `--with-blender-lab` the Blender MCP project and the bridge."""

    # The Windows wrapper reads this line with `set /p`, so it keeps native separators there.
    (pipeline_root / "config/uv_executable.txt").write_text(
        f"{uv_executable if WINDOWS else uv_executable.as_posix()}\n", encoding="utf-8"
    )
    if blender_mcp_project is None or blender_bridge.get("skipped"):
        return
    (pipeline_root / "config/blender_mcp_project.txt").write_text(
        f"{blender_mcp_project.as_posix()}\n", encoding="utf-8"
    )
    (pipeline_root / "config/blender_mcp_host.txt").write_text(
        f"{blender_bridge['host']}\n", encoding="utf-8"
    )
    (pipeline_root / "config/blender_mcp_port.txt").write_text(
        f"{blender_bridge['port']}\n", encoding="utf-8"
    )


def load_heavy_job(pipeline_root: Path = PIPELINE_ROOT):
    """The machine-wide Blender gate (lib/heavy_job.py), read by its path: it needs nothing else, and the pipeline's `lib` package must not
    join `sys.path` (the kit's own `.tools/lib` shares its name). HOI4 Agentic Setup runs a private copy of this script, so the gate
    is read from the selected project's pipeline, not from beside the script."""

    path = pipeline_root / "lib" / "heavy_job.py"
    if not path.is_file():
        raise SetupError(f"The selected project has no installed 3D workflow: {path} is missing.")
    spec = importlib.util.spec_from_file_location("kit_heavy_job", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextlib.contextmanager
def machine_turn(heavy_job) -> Iterator[None]:  # type: ignore[no-untyped-def]
    """The setup's turn with Blender: no free RAM floor, and a short wait for another Blender of the kit."""
    try:
        with heavy_job.hold("bootstrap_3d_workflow", floor_gb=0.0, wait_minutes=BOOTSTRAP_WAIT_MINUTES):
            yield
    except heavy_job.HeavyJobTimeout as exc:
        raise SetupError(
            f"Another 3D job of the kit is still using Blender, and the setup waited {BOOTSTRAP_WAIT_MINUTES:.0f} minutes for it. "
            "Let that job finish or close it, then run the 3D setup again."
        ) from exc


def main() -> int:
    try:
        early = argparse.ArgumentParser(add_help=False)
        early.add_argument("--project-root", type=Path)
        selected = early.parse_known_args()[0].project_root
        heavy_job = load_heavy_job((selected or repository_root()).resolve() / ".tools/3d_pipeline")
        parser = build_parser()
        heavy_job.add_argument(parser)
        args = parser.parse_args()
        heavy_job.apply(args)
        without_meshy = check_meshy_setup(args)
        root = (args.project_root or repository_root()).resolve()
        pipeline_root = root / ".tools/3d_pipeline"
        if not (pipeline_root / "bootstrap_3d_workflow.py").is_file():
            raise SetupError(f"The selected project has no installed 3D workflow: {pipeline_root}")
        pipeline_root.joinpath("config").mkdir(parents=True, exist_ok=True)
        # HOI4 Agentic Setup runs a private copy with `python -I`, so the pipeline's helper modules are imported from the project.
        if str(pipeline_root) not in sys.path:
            sys.path.insert(0, str(pipeline_root))

        if args.motion_library:
            fetch_motion_library(pipeline_root)
        npx_executable = None if without_meshy else ensure_npx()
        blender_executable, blender_shortcut, blender_version = find_blender(pipeline_root)
        uv_executable = ensure_uv(pipeline_root)
        meshy, meshy_tool_contract = prepare_meshy_runtime(without_meshy, pipeline_root, npx_executable)
        verify_generation_profiles(pipeline_root)
        with_lab = args.with_blender_lab
        if with_lab:
            blender_mcp = resolve_blender_mcp()
            blender_mcp_project = ensure_blender_mcp(pipeline_root, blender_mcp)
        else:
            blender_mcp = dict(LAB_SKIPPED)
            blender_mcp_project = None
        io_resolution = resolve_io_pdx_mesh(pipeline_root)
        # These steps start Blender several times (add-on checks, the bridge probe): wait for any other kit Blender first.
        with machine_turn(heavy_job):
            io_pdx_mesh, blender_tools = ensure_mesh_add_ons(pipeline_root, blender_executable, blender_version, io_resolution)
            blender_hoi4_adapter = materialize_hoi4_adapter(
                root,
                pipeline_root,
                uv_executable,
                blender_executable,
                io_pdx_mesh,
            )
            if with_lab:
                addon_source = pipeline_root / "vendor" / "blender_mcp" / "addon" / "blender_mcp_addon"
                bridge = resolve_blender_bridge_settings(addon_source)
                blender_mcp_addon = ensure_blender_mcp_addon(
                    pipeline_root,
                    blender_executable,
                    blender_mcp_project,
                    blender_mcp,
                    io_pdx_mesh,
                    bridge,
                )
                blender_bridge = ensure_blender_bridge(blender_executable, bridge)
            else:
                blender_mcp_addon = dict(LAB_SKIPPED)
                blender_bridge = dict(LAB_SKIPPED)
        # The Tripo route needs no MCP route: the kit's scripts start Blender themselves. So a plain run changes no project
        # config and no user-level client settings. Setup reviews its own config (--verify-reviewed-config), a Meshy setup
        # needs its route, and --write-mcp-config or --register-claude add the routes on request.
        config_path: Optional[Path] = None
        if args.verify_reviewed_config:
            config_path = verify_reviewed_config(root, with_meshy=not without_meshy)
        elif args.write_mcp_config or not without_meshy:
            config_path = materialize_config(root, args.trusted_launcher, with_meshy=not without_meshy)
        if args.register_claude and config_path is not None:
            claude_registration = register_claude_routes(root, config_path)
        else:
            claude_registration = "not_requested"
        if not args.quiet:
            for line in explain_outcomes(claude_registration, config_path is not None and not args.verify_reviewed_config):
                print(line, file=sys.stderr)
        motion_library = "skipped" if args.without_motion_library else ensure_motion_library(pipeline_root, root)
        resolved_at = utc_now()

        payload = {
            "resolved_at_utc": resolved_at,
            "repository_root": root.as_posix(),
            "blender_executable": blender_executable.as_posix(),
            "blender_shortcut": blender_shortcut.as_posix() if blender_shortcut else None,
            "blender_version": blender_version,
            "npx_executable": npx_executable.as_posix() if npx_executable else None,
            "uv_executable": uv_executable.as_posix(),
            "host_packages": ensure_host_packages(pipeline_root, uv_executable),
            "blender_mcp_project": blender_mcp_project.as_posix() if blender_mcp_project else None,
            "meshy": meshy,
            "meshy_tool_contract": meshy_tool_contract,
            "blender_mcp": blender_mcp,
            "blender_mcp_addon": blender_mcp_addon,
            "blender_bridge": blender_bridge,
            "io_pdx_mesh": io_pdx_mesh,
            BLENDER_TOOLS_ID: blender_tools,
            "blender_hoi4_adapter": blender_hoi4_adapter,
            "motion_library": motion_library,
            "config_path": config_path.as_posix() if config_path else None,
            "claude_registration": claude_registration,
            "template_removed": True,
        }
        lock_path = write_dependency_record(root, payload)
        runtime = {
            "schema_version": "1.0.0",
            **payload,
            "dependency_lock": lock_path.as_posix(),
            "resolution_policy": "latest_at_bootstrap",
        }
        runtime_path = pipeline_root / "config/runtime.json"
        write_json(runtime_path, runtime)
        write_config_texts(pipeline_root, blender_mcp_project, uv_executable, blender_bridge)
        if args.json:
            print(json.dumps(runtime, indent=2))
        elif not args.quiet:
            print(f"3D setup complete: Blender {blender_version}, record in {runtime_path}.")
            print(f"Next: run the check, {'py -3.13' if WINDOWS else 'python'} .tools/3d_pipeline/doctor.py")
        return 0
    except (SetupError, OSError, subprocess.SubprocessError) as exc:
        print(f"3D workflow setup blocked: {plain_reason(exc)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
