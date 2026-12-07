#!/usr/bin/env python3
"""Install and verify the exact public HOI4 Agent Tools MCP package for this user."""

from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unicodedata
import urllib.error
import urllib.request
import zipfile


PACKAGE_NAME = "hoi4-agent-tools"
PACKAGE_VERSION = "4.22.1"
PACKAGE_SPEC = f"{PACKAGE_NAME}@{PACKAGE_VERSION}"
# Reviewed npm registry integrity and clean published installation evidence.
PACKAGE_INTEGRITY = "sha512-uKAeq0x6ya080sH6B9cKQBXE6pv4A/1o5cEzf3VoLSHtaGOTw7jrtJDnpP58GD4iYtvLvRIpm6y1BjhpT8DBKw=="
PACKAGE_TREE_SHA256 = "359bcfdd70c171a24965d9b3d69591bf76bf71bd4edbf9753a95644f1264cdd5"
PACKAGE_FILE_COUNT = 5959
LINUX_PACKAGE_TREE_SHA256 = "462d1c20e39a1f328baa0ca7c327c38bdff0e2dd75f1af6d1fe853d5f670a3ee"
LINUX_PACKAGE_FILE_COUNT = 5823
LINUX_PACKAGE_SYMLINKS = {
    "node_modules/.bin/node-which": "../which/bin/node-which",
    "node_modules/.bin/opencollective-postinstall": "../opencollective-postinstall/index.js",
    "node_modules/.bin/semver": "../semver/bin/semver.js",
}
MACOS_PACKAGE_TREE_SHA256 = "1def05dd19670efd7da864cc7834a654cb16f5880b6ab1383d5d6fd993760537"
MACOS_PACKAGE_FILE_COUNT = 5812
MACOS_PACKAGE_SYMLINKS = dict(LINUX_PACKAGE_SYMLINKS)
# macOS has no reviewed system Node.js location, so the bootstrap installs the official Node.js build into the
# private prefix. Archive and binary SHA-256 come from https://nodejs.org/dist/v24.22.0/SHASUMS256.txt and the
# extracted binary; only Apple Silicon has a reviewed route, because the package bundles its native engine and
# image libraries for darwin-arm64 only. Setup checks the binary's Developer ID signature (Node.js Foundation, Team ID HX7739G8FX).
MACOS_NODE_VERSION = "24.22.0"
MACOS_NODE_TEAM_ID = "HX7739G8FX"
MACOS_NODE_BUILDS = {
    "arm64": {
        "archive_sha256": "6a9724d9b50a5f22b4816cded441b5a8d9ddae546191a5e5b7efa5a5e2ee26d5",
        "binary_sha256": "b468fb9c67427c9d3aec07ee1105e63020923a631a9a2a00beb71a7ba3768bfd",
        "binary_size": 122503472,
    },
}
MACOS_NODE_ORIGIN = "https://nodejs.org/dist"
# winget has no current-user Node.js package: every OpenJS.NodeJS manifest is a machine-scope MSI, so
# `winget install OpenJS.NodeJS.LTS --scope user` fails with APPINSTALLER_CLI_ERROR_NO_APPLICABLE_INSTALLER
# (0x8A150010), and the LTS line has moved past the majors HOI4 Agent Tools supports. When no Node.js is installed,
# the bootstrap installs the official Node.js zip for the current user at %LOCALAPPDATA%/Programs/nodejs instead, a
# location both this bootstrap and HOI4 Agentic Setup already search, and adds it to the user's Path. Archive SHA-256
# from https://nodejs.org/dist/v24.22.0/SHASUMS256.txt; node.exe SHA-256 and size from the extracted file, which
# carries the OpenJS Foundation Authenticode signature HOI4 Agentic Setup checks.
WINDOWS_NODE_VERSION = MACOS_NODE_VERSION
WINDOWS_NODE_BUILD = {
    "archive_sha256": "f9683a19877e12a9b167305c8db71040d812876359de21f0d2e97c3f321f80c3",
    "binary_sha256": "ba93f9a70bd86fce3ebbb39ec758501458453467aa92a34a0a3602d1e3fc2b9c",
    "binary_size": 93882184,
}
MAX_NODE_ZIP_FILES = 5000
MAX_NODE_ZIP_EXPANDED_BYTES = 512 * 1024 * 1024
NODE_DOWNLOAD_PAGE = "https://nodejs.org/en/download"
MAX_NODE_ARCHIVE_BYTES = 160 * 1024 * 1024
MAX_NODE_BINARY_BYTES = 256 * 1024 * 1024
RUNTIME_ENTRY = "dist/bin/stdio.js"
RUNTIME_ENTRY_SHA256 = "979190337175f89fa5afec289faff8f243cf7128cda0f660e07edd8704b4dba5"
RUNTIME_ENTRY_SIZE = 4831
REGISTRY = "https://registry.npmjs.org"
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
MAX_PACKAGE_FILE_BYTES = 32 * 1024 * 1024
MAX_PACKAGE_TREE_BYTES = 512 * 1024 * 1024
MAX_PACKAGE_FILES = 10000
MAX_PACKAGE_ENTRIES = 20000
MAX_PACKAGE_DEPTH = 64
MAX_PACKAGE_ARCHIVE_BYTES = 512 * 1024 * 1024
NPM_TOOLCHAINS = {
    "windows": ("11.19.0", "sha512-SDd/hHg3KqHE5Ht2NHWxNYNtqCQ2pXAPLl6OtQhPyED5PHsRfrOtO199MZTIG2cQoQ1ZRI9t28shrD+2cr3AAw=="),
    "linux": ("10.9.9", "sha512-1g+6jLQvaIuB4zwvHL7yrXuXcWZwDsCtBX8bbWDqbvJSSr9nPiDDWTHNgwXR27iIcTTW7v3A57hDW9RYv2W4Yg=="),
    "macos": ("10.9.9", "sha512-1g+6jLQvaIuB4zwvHL7yrXuXcWZwDsCtBX8bbWDqbvJSSr9nPiDDWTHNgwXR27iIcTTW7v3A57hDW9RYv2W4Yg=="),
}
MAX_NPM_ARCHIVE_BYTES = 8 * 1024 * 1024
MAX_NPM_TAR_BYTES = 32 * 1024 * 1024
MAX_NPM_FILES = 4096
MAX_NPM_FILE_BYTES = 1024 * 1024


class BootstrapError(RuntimeError):
    pass


def platform_name() -> str:
    if os.name == "nt":
        return "windows"
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "darwin":
        return "macos"
    raise BootstrapError("The reviewed bootstrap supports native Windows, Linux and macOS.")


def posix_layout(platform: str | None = None) -> bool:
    """npm's global layout on Linux and macOS: lib/node_modules plus a bin/ link to the entry."""
    return (platform or platform_name()) in {"linux", "macos"}


def platform_evidence(platform: str | None = None) -> dict:
    platform = platform or platform_name()
    pins = {
        "windows": (PACKAGE_TREE_SHA256, PACKAGE_FILE_COUNT, {}),
        "linux": (LINUX_PACKAGE_TREE_SHA256, LINUX_PACKAGE_FILE_COUNT, LINUX_PACKAGE_SYMLINKS),
        "macos": (MACOS_PACKAGE_TREE_SHA256, MACOS_PACKAGE_FILE_COUNT, MACOS_PACKAGE_SYMLINKS),
    }
    if platform not in pins:
        raise BootstrapError("The MCP platform has no reviewed package evidence.")
    tree, count, links = pins[platform]
    return {
        "package_tree_sha256": tree,
        "package_file_count": count,
        "runtime_entry_sha256": RUNTIME_ENTRY_SHA256,
        "runtime_entry_size": RUNTIME_ENTRY_SIZE,
        "package_symlinks": dict(links),
    }


def modules_directory(prefix: Path) -> Path:
    modules = prefix / ("lib/node_modules" if posix_layout() else "node_modules")
    for path in (modules, *modules.parents):
        if path == prefix.parent:
            break
        if path.is_symlink():
            raise BootstrapError("The MCP installation directory contains a link.")
    return modules


def minimal_environment() -> dict:
    keep = {"PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "ALLUSERSPROFILE", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"}
    return {key: value for key, value in os.environ.items() if key.upper() in keep}


def run(arguments: list[str], timeout: int = 900, *, environment: dict | None = None, cwd: Path | None = None) -> str:
    if not arguments or any("\x00" in argument for argument in arguments):
        raise BootstrapError("The reviewed MCP command arguments are invalid.")
    try:
        result = subprocess.run(
            arguments,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
            shell=False,
            env=minimal_environment() if environment is None else environment,
            cwd=cwd,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BootstrapError("A reviewed MCP setup command could not complete.") from exc
    output = result.stdout[: MAX_OUTPUT_BYTES + 1]
    diagnostics = result.stderr[: MAX_OUTPUT_BYTES + 1]
    if len(output) > MAX_OUTPUT_BYTES or len(diagnostics) > MAX_OUTPUT_BYTES:
        raise BootstrapError("A reviewed MCP setup command exceeded its output limit.")
    # npm writes warnings and notices to stderr; keep them out of the JSON
    # results read from stdout, but use them to explain failures.
    text = output.decode("utf-8", errors="replace")
    if result.returncode != 0:
        text = text + "\n" + diagnostics.decode("utf-8", errors="replace")
        if "EBUSY" in text and ".dll" in text.lower():
            raise BootstrapError(
                "npm could not replace loaded MCP native libraries. "
                "Close or reconnect existing HOI4 MCP clients, then rerun the exact-package installer."
            )
        raise BootstrapError(f"A reviewed MCP setup command failed with exit code {result.returncode}.")
    return text


def candidate_node_roots() -> list[Path]:
    candidates: list[Path] = []
    located = shutil.which("node.exe") or shutil.which("node")
    if located:
        candidates.append(Path(located).resolve().parent)
    for variable, relative in [
        ("ProgramFiles", "nodejs"),
        ("LOCALAPPDATA", "Programs/nodejs"),
    ]:
        value = os.environ.get(variable, "").strip()
        if value:
            candidates.append((Path(value) / relative).resolve())
    unique: list[Path] = []
    for candidate in candidates:
        if candidate not in unique:
            unique.append(candidate)
    return unique


def supported_node_version(version: str) -> bool:
    match = re.fullmatch(r"v(22|24)\.(\d+)\.(\d+)", version.strip())
    return bool(match and (match[1] == "24" or int(match[2]) >= 19))


def verify_node_runtime(node: Path) -> None:
    if not supported_node_version(run([str(node), "--version"]).strip()):
        raise BootstrapError("HOI4 Agent Tools requires Node.js 22.19+ in major 22, or Node.js 24 LTS.")
    expected = macos_node_arch() if platform_name() == "macos" else "x64"
    if run([str(node), "-p", "process.arch"]).strip() != expected:
        raise BootstrapError(f"The reviewed HOI4 Agent Tools runtime requires native {expected} Node.js.")


def macos_node_arch() -> str:
    """The native architecture of this Mac. A translated (Rosetta) Python still reports arm64 hardware."""
    try:
        if run(["/usr/sbin/sysctl", "-n", "hw.optional.arm64"], timeout=30).strip() == "1":
            return "arm64"
    except BootstrapError:
        pass
    raise BootstrapError("HOI4 Agent Tools on macOS needs an Apple Silicon Mac; Intel Macs have no reviewed engine build.")


def macos_node_path(prefix: Path) -> Path:
    """The private official Node.js binary; HOI4 Agentic Setup registers this exact path with the coding clients."""
    return prefix / "node/bin/node"


def file_sha256(path: Path, maximum: int) -> str:
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            total += len(chunk)
            if total > maximum:
                raise BootstrapError("A verified Node.js file exceeds its size bound.")
            digest.update(chunk)
    return digest.hexdigest()


def macos_node_matches(node: Path, build: dict) -> bool:
    try:
        metadata = node.lstat()
        if not node.is_file() or node.is_symlink() or metadata.st_size != build["binary_size"]:
            return False
        return file_sha256(node, MAX_NODE_BINARY_BYTES) == build["binary_sha256"]
    except (OSError, BootstrapError):
        return False


def verify_macos_node_signature(node: Path) -> None:
    requirement = (
        "anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists and "
        "certificate leaf[field.1.2.840.113635.100.6.1.13] exists and "
        f'certificate leaf[subject.OU] = "{MACOS_NODE_TEAM_ID}"'
    )
    try:
        run(["/usr/bin/codesign", "--verify", "--strict", f"-R={requirement}", str(node)], timeout=120)
    except BootstrapError as exc:
        raise BootstrapError("The private Node.js runtime does not carry the Node.js Foundation signature.") from exc


def download_macos_node_archive(arch: str, build: dict, destination: Path) -> None:
    download_node_archive(MACOS_NODE_VERSION, f"node-v{MACOS_NODE_VERSION}-darwin-{arch}.tar.gz", build, destination)


def download_node_archive(version: str, name: str, build: dict, destination: Path) -> None:
    url = f"{MACOS_NODE_ORIGIN}/v{version}/{name}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    digest = hashlib.sha256()
    total = 0
    try:
        with opener.open(url, timeout=120) as response, destination.open("xb") as output:
            if response.status != 200 or response.url != url:
                raise BootstrapError("The pinned Node.js archive response is invalid.")
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_NODE_ARCHIVE_BYTES:
                    raise BootstrapError("The pinned Node.js archive exceeds its size bound.")
                digest.update(chunk)
                output.write(chunk)
    except (OSError, urllib.error.URLError) as exc:
        raise BootstrapError("The official Node.js runtime could not be downloaded. Retry the setup.") from exc
    if digest.hexdigest() != build["archive_sha256"]:
        raise BootstrapError("The pinned Node.js archive SHA-256 does not match.")


def extract_macos_node_binary(archive_path: Path, arch: str, build: dict, destination: Path) -> None:
    """Extract only the node executable, by its exact member name, with no links or path from the archive."""
    member_name = f"node-v{MACOS_NODE_VERSION}-darwin-{arch}/bin/node"
    try:
        with tarfile.open(archive_path, mode="r:gz") as archive:
            member = archive.getmember(member_name)
            if not member.isfile() or member.linkname or member.size != build["binary_size"]:
                raise BootstrapError("The Node.js archive executable is not the reviewed file.")
            source = archive.extractfile(member)
            if source is None:
                raise BootstrapError("The Node.js archive executable is unreadable.")
            digest = hashlib.sha256()
            with source, destination.open("xb") as output:
                while chunk := source.read(1024 * 1024):
                    digest.update(chunk)
                    output.write(chunk)
    except (OSError, EOFError, KeyError, tarfile.TarError) as exc:
        raise BootstrapError("The Node.js archive could not be safely extracted.") from exc
    if digest.hexdigest() != build["binary_sha256"]:
        raise BootstrapError("The extracted Node.js executable SHA-256 does not match.")
    destination.chmod(0o755)


def ensure_macos_node(prefix: Path) -> Path:
    arch = macos_node_arch()
    build = MACOS_NODE_BUILDS[arch]
    node = macos_node_path(prefix)
    if not macos_node_matches(node, build):
        node.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        for path in (node.parent, *node.parent.parents):
            if path == prefix.parent:
                break
            if path.is_symlink():
                raise BootstrapError("The private Node.js directory contains a link.")
        with tempfile.TemporaryDirectory(prefix="hoi4-setup-node-", dir=node.parent) as temporary:
            staging = Path(temporary)
            archive = staging / "node.tar.gz"
            download_macos_node_archive(arch, build, archive)
            extracted = staging / "node"
            extract_macos_node_binary(archive, arch, build, extracted)
            os.replace(extracted, node)
    if not macos_node_matches(node, build):
        raise BootstrapError("The private Node.js runtime does not match the reviewed build.")
    verify_macos_node_signature(node)
    verify_node_runtime(node)
    return node


def resolve_node_and_npm() -> tuple[Path, Path]:
    if platform_name() == "macos":
        # npm always comes from the separately pinned private toolchain.
        node = ensure_macos_node(user_prefix())
        return node, node
    if platform_name() == "linux":
        node_value = shutil.which("node")
        npm_value = shutil.which("npm")
        if node_value and npm_value:
            node = Path(node_value).resolve(strict=True)
            npm_path = Path(npm_value).resolve(strict=True)
            if node.is_file() and npm_path.is_file() and node.suffix != ".exe" and npm_path.suffix != ".cmd":
                verify_node_runtime(node)
                return node, npm_path
        raise BootstrapError("Install native Node.js LTS and npm; imported Windows executables are not Linux dependencies.")
    for root in candidate_node_roots():
        node = root / "node.exe"
        npm = root / "npm.cmd"
        if node.is_file() and npm.is_file():
            try:
                verify_node_runtime(node)
            except BootstrapError:
                continue
            return node, npm
    raise BootstrapError("Install native x64 Node.js 22.19+ in major 22, or Node.js 24 LTS, then retry.")


def unsupported_windows_node() -> str | None:
    """Describe the first installed Node.js the Windows search finds, when none of them is supported."""
    for root in candidate_node_roots():
        node = root / "node.exe"
        if not node.is_file():
            continue
        try:
            version = run([str(node), "--version"], timeout=60).strip()
            arch = run([str(node), "-p", "process.arch"], timeout=60).strip()
        except BootstrapError:
            return "an installed Node.js that could not report its version"
        if not re.fullmatch(r"v\d+\.\d+\.\d+", version) or not re.fullmatch(r"[a-z0-9]{1,16}", arch):
            return "an installed Node.js that reported an unexpected version"
        return f"Node.js {version} ({arch})"
    return None


def windows_user_node_root() -> Path:
    value = os.environ.get("LOCALAPPDATA", "").strip()
    if not value or not Path(value).is_absolute():
        raise BootstrapError("LOCALAPPDATA is unavailable, so Node.js could not be installed for this user.")
    return Path(value) / "Programs" / "nodejs"


def extract_windows_node_archive(archive_path: Path, destination: Path) -> None:
    """Extract the official zip's single top folder into destination, refusing links, traversal and oversize."""
    top = f"node-v{WINDOWS_NODE_VERSION}-win-x64/"
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = archive.infolist()
            if len(members) > MAX_NODE_ZIP_FILES:
                raise BootstrapError("The Node.js archive has too many entries.")
            if sum(member.file_size for member in members) > MAX_NODE_ZIP_EXPANDED_BYTES:
                raise BootstrapError("The Node.js archive expansion exceeds its bound.")
            destination.mkdir(mode=0o700)
            for member in members:
                name = member.filename
                if not name.startswith(top) or "\\" in name or ":" in name:
                    raise BootstrapError("The Node.js archive contains an unexpected path.")
                relative = PurePosixPath(name[len(top):])
                if any(part in {".", ".."} for part in relative.parts) or ".." in name.split("/"):
                    raise BootstrapError("The Node.js archive contains an unexpected path.")
                if (member.external_attr >> 16) & 0o170000 == 0o120000:
                    raise BootstrapError("The Node.js archive contains a link.")
                if not relative.parts:
                    continue
                target = destination.joinpath(*relative.parts)
                if member.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output, 1024 * 1024)
    except (OSError, EOFError, zipfile.BadZipFile) as exc:
        raise BootstrapError("The Node.js archive could not be safely extracted.") from exc
    node = destination / "node.exe"
    if not node.is_file() or node.stat().st_size != WINDOWS_NODE_BUILD["binary_size"]:
        raise BootstrapError("The extracted Node.js executable is not the reviewed file.")
    if file_sha256(node, MAX_NODE_BINARY_BYTES) != WINDOWS_NODE_BUILD["binary_sha256"]:
        raise BootstrapError("The extracted Node.js executable SHA-256 does not match.")


def add_to_user_path(directory: Path) -> None:
    """Append directory to the current user's Path, as a current-user Node.js installer does, and to this process."""
    import winreg  # Windows only.

    wanted = os.path.normcase(os.path.normpath(str(directory)))
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
        try:
            current, kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            current, kind = "", winreg.REG_EXPAND_SZ
        if kind not in {winreg.REG_SZ, winreg.REG_EXPAND_SZ} or not isinstance(current, str):
            raise BootstrapError("The user Path has an unexpected registry type, so Node.js was not added to it.")
        entries = [entry for entry in current.split(";") if entry.strip()]
        expanded = [os.path.normcase(os.path.normpath(os.path.expandvars(entry))) for entry in entries]
        if wanted not in expanded:
            winreg.SetValueEx(key, "Path", 0, kind, ";".join([*entries, str(directory)]))
            try:
                import ctypes

                # HWND_BROADCAST, WM_SETTINGCHANGE, SMTO_ABORTIFHUNG: apps started later see the new Path.
                ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, None)
            except (AttributeError, OSError):
                pass
    process_path = os.environ.get("PATH", "")
    if wanted not in [os.path.normcase(os.path.normpath(entry)) for entry in process_path.split(";") if entry]:
        os.environ["PATH"] = f"{process_path};{directory}" if process_path else str(directory)


def install_windows_node() -> Path:
    """Install the pinned official Node.js zip for the current user; no administrator rights or winget needed."""
    root = windows_user_node_root()
    if root.exists() or root.is_symlink():
        raise BootstrapError(
            f"{root} already exists but holds no supported Node.js. Remove that folder or install Node.js 24 LTS "
            f"from {NODE_DOWNLOAD_PAGE}, then run the setup again."
        )
    root.parent.mkdir(parents=True, exist_ok=True)
    if any(path.is_symlink() for path in (root.parent, *root.parent.parents)):
        raise BootstrapError("The Node.js installation directory contains a link.")
    with tempfile.TemporaryDirectory(prefix="hoi4-setup-node-", dir=root.parent) as temporary:
        staging = Path(temporary)
        archive = staging / "node.zip"
        download_node_archive(WINDOWS_NODE_VERSION, f"node-v{WINDOWS_NODE_VERSION}-win-x64.zip", WINDOWS_NODE_BUILD, archive)
        extracted = staging / "nodejs"
        extract_windows_node_archive(archive, extracted)
        os.replace(extracted, root)
    verify_node_runtime(root / "node.exe")
    add_to_user_path(root)
    return root


def ensure_node() -> tuple[Path, Path]:
    try:
        return resolve_node_and_npm()
    except BootstrapError:
        if platform_name() in {"linux", "macos"}:
            raise
        installed = unsupported_windows_node()
        if installed:
            # Installing a second Node.js would not help: the command HOI4 MCP clients start runs the first `node` on
            # Path, which stays the unsupported one.
            raise BootstrapError(
                f"HOI4 Agent Tools needs Node.js 24 LTS, or Node.js 22.19 or later in major 22 (64-bit), but this PC "
                f"has {installed}. Install Node.js 24 LTS from {NODE_DOWNLOAD_PAGE} (pick version 24 there), or "
                "uninstall the current Node.js so the setup can install Node.js 24 for you. Then run the setup again."
            ) from None
        install_windows_node()
        return resolve_node_and_npm()


class PinnedNpm:
    def __init__(self, root: Path, entry: Path, environment: dict) -> None:
        self.root = root
        self.entry = entry
        self.environment = environment


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        raise BootstrapError("The pinned npm archive must not redirect.")


def download_npm_archive(version: str, integrity: str) -> bytes:
    url = f"{REGISTRY}/npm/-/npm-{version}.tgz"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(url, timeout=60) as response:
            if response.status != 200 or response.url != url:
                raise BootstrapError("The pinned npm archive response is invalid.")
            data = response.read(MAX_NPM_ARCHIVE_BYTES + 1)
    except (OSError, urllib.error.URLError) as exc:
        raise BootstrapError("The verified npm toolchain could not be downloaded. Retry the setup.") from exc
    if len(data) > MAX_NPM_ARCHIVE_BYTES:
        raise BootstrapError("The pinned npm archive exceeds its size bound.")
    actual = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode("ascii")
    if actual != integrity:
        raise BootstrapError("The pinned npm archive integrity does not match.")
    return data


def extract_npm_archive(data: bytes, destination: Path, version: str) -> Path:
    if destination.exists() or len(data) > MAX_NPM_ARCHIVE_BYTES:
        raise BootstrapError("The npm extraction destination or archive is invalid.")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as compressed:
            expanded = compressed.read(MAX_NPM_TAR_BYTES + 1)
        if len(expanded) > MAX_NPM_TAR_BYTES or len(expanded) > max(1, len(data)) * 200:
            raise BootstrapError("The npm archive expansion exceeds its bound.")
        with tarfile.open(fileobj=io.BytesIO(expanded), mode="r:") as archive:
            members = archive.getmembers()
            if len(members) > MAX_NPM_FILES:
                raise BootstrapError("The npm archive has too many entries.")
            seen = set()
            total = 0
            for member in members:
                path = PurePosixPath(member.name)
                parts = member.name.split("/")
                if not member.isfile() or member.linkname or path.is_absolute() or parts[0] != "package" or len(parts) < 2 or len(parts) > 32:
                    raise BootstrapError("The npm archive contains an unreviewed entry.")
                if len(member.name.encode("utf-8")) > 1024 or any(
                    part in {"", ".", ".."} or part.casefold() == ".git" or ":" in part or "\\" in part
                    or any(ord(char) < 32 for char in part) or len(part.encode("utf-8")) > 255
                    or part.rstrip(" .") != part or re.match(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", part, re.I)
                    for part in parts
                ):
                    raise BootstrapError("The npm archive contains an unsafe path.")
                key = unicodedata.normalize("NFC", member.name).casefold()
                if key in seen:
                    raise BootstrapError("The npm archive contains duplicate paths.")
                seen.add(key)
                total += member.size
                if not 0 <= member.size <= MAX_NPM_FILE_BYTES or total > MAX_NPM_TAR_BYTES:
                    raise BootstrapError("The npm archive file sizes exceed their bounds.")
            destination.mkdir(mode=0o700)
            for member in members:
                target = destination.joinpath(*PurePosixPath(member.name).parts)
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                source = archive.extractfile(member)
                if source is None:
                    raise BootstrapError("The npm archive member is unreadable.")
                with source, target.open("xb") as output:
                    content = source.read(member.size + 1)
                    if len(content) != member.size:
                        raise BootstrapError("The npm archive member is truncated.")
                    output.write(content)
                target.chmod(0o600)
        metadata = read_json(destination / "package/package.json", MAX_NPM_FILE_BYTES)
        if metadata.get("name") != "npm" or metadata.get("version") != version:
            raise BootstrapError("The private npm package identity is incorrect.")
        entry = destination / "package/bin/npm-cli.js"
        if not entry.is_file() or entry.is_symlink():
            raise BootstrapError("The private npm entry is missing.")
        return entry
    except (OSError, EOFError, tarfile.TarError, ValueError) as exc:
        raise BootstrapError("The private npm archive could not be safely extracted.") from exc


@contextmanager
def pinned_npm_runtime():
    version, integrity = NPM_TOOLCHAINS[platform_name()]
    with tempfile.TemporaryDirectory(prefix="hoi4-setup-npm-") as temporary:
        root = Path(temporary).resolve(strict=True)
        entry = extract_npm_archive(download_npm_archive(version, integrity), root / "runtime", version)
        environment = minimal_environment()
        for name in ("home", "config", "data", "cache", "tmp"):
            (root / name).mkdir(mode=0o700)
        for name in ("user.npmrc", "global.npmrc"):
            (root / name).write_bytes(b"")
        environment.update({
            "HOME": str(root / "home"), "USERPROFILE": str(root / "home"),
            "APPDATA": str(root / "config"), "LOCALAPPDATA": str(root / "data"),
            "TEMP": str(root / "tmp"), "TMP": str(root / "tmp"),
            "NPM_CONFIG_USERCONFIG": str(root / "user.npmrc"),
            "NPM_CONFIG_GLOBALCONFIG": str(root / "global.npmrc"),
            "NPM_CONFIG_CACHE": str(root / "cache"), "CI": "true",
        })
        yield PinnedNpm(root, entry, environment)


def npm(node: Path, runtime: PinnedNpm, arguments: list[str], timeout: int = 900) -> str:
    if not isinstance(runtime, PinnedNpm):
        raise BootstrapError("Only the verified private npm toolchain may run.")
    return run([
        str(node), str(runtime.entry),
        f"--userconfig={runtime.root / 'user.npmrc'}",
        f"--globalconfig={runtime.root / 'global.npmrc'}",
        f"--cache={runtime.root / 'cache'}", f"--registry={REGISTRY}", *arguments,
    ], timeout=timeout, environment=runtime.environment, cwd=runtime.root)


def user_prefix() -> Path:
    if platform_name() == "macos":
        root = (Path.home() / "Library/Application Support").resolve()
        prefix = (root / "hoi4-mod-setup/npm").resolve()
        try:
            prefix.relative_to(root)
        except ValueError as exc:
            raise BootstrapError("The current-user npm prefix escaped application-data storage.") from exc
        return prefix
    if platform_name() == "linux":
        xdg = os.environ.get("XDG_DATA_HOME", "").strip()
        if xdg:
            if "\x00" in xdg or len(xdg) > 4096 or not Path(xdg).is_absolute():
                raise BootstrapError("XDG_DATA_HOME must be a bounded absolute directory.")
            root = Path(xdg).resolve()
        else:
            root = (Path.home() / ".local/share").resolve()
        prefix = (root / "hoi4-mod-setup/npm").resolve()
        try:
            prefix.relative_to(root)
        except ValueError as exc:
            raise BootstrapError("The current-user npm prefix escaped application-data storage.") from exc
        return prefix
    appdata = os.environ.get("APPDATA", "").strip()
    if not appdata or "\x00" in appdata or len(appdata) > 4096:
        raise BootstrapError("The current-user application-data directory is unavailable.")
    root = Path(appdata).resolve()
    prefix = (root / "npm").resolve()
    try:
        prefix.relative_to(root)
    except ValueError as exc:
        raise BootstrapError("The current-user npm prefix escaped application-data storage.") from exc
    return prefix


def verify_registry_integrity(node: Path, npm_cmd: Path) -> None:
    output = npm(
        node,
        npm_cmd,
        ["view", PACKAGE_SPEC, "dist.integrity", "--json", f"--registry={REGISTRY}"],
    )
    try:
        integrity = json.loads(output)
    except json.JSONDecodeError as exc:
        raise BootstrapError("npm returned invalid package-integrity evidence.") from exc
    if integrity != PACKAGE_INTEGRITY:
        raise BootstrapError("The npm registry package integrity does not match the reviewed release.")


def verify_local_tarball(path: Path) -> Path:
    """Verify an explicitly selected local archive; never discover a fallback."""
    try:
        archive = path.resolve(strict=True)
        if not archive.is_file() or archive.stat().st_size > MAX_PACKAGE_ARCHIVE_BYTES:
            raise BootstrapError("The selected local MCP archive is missing or oversized.")
        digest = hashlib.sha512()
        total_bytes = 0
        with archive.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                total_bytes += len(chunk)
                if total_bytes > MAX_PACKAGE_ARCHIVE_BYTES:
                    raise BootstrapError("The selected local MCP archive is oversized.")
                digest.update(chunk)
    except OSError as exc:
        raise BootstrapError("The selected local MCP archive could not be read.") from exc
    integrity = "sha512-" + base64.b64encode(digest.digest()).decode("ascii")
    if integrity != PACKAGE_INTEGRITY:
        raise BootstrapError("The selected local MCP archive integrity does not match the reviewed release.")
    return archive


def install_package(node: Path, npm_cmd: Path, prefix: Path, local_tarball: Path | None = None) -> None:
    package_source = PACKAGE_SPEC if local_tarball is None else str(verify_local_tarball(local_tarball))
    npm(
        node,
        npm_cmd,
        [
            "install",
            "--global",
            "--prefix",
            str(prefix),
            "--ignore-scripts",
            "--no-audit",
            "--no-fund",
            f"--registry={REGISTRY}",
            package_source,
        ],
        timeout=1800,
    )


def read_json(path: Path, maximum: int) -> dict:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > maximum:
        raise BootstrapError("Installed MCP package evidence is missing or oversized.")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BootstrapError("Installed MCP package evidence is malformed.") from exc
    if not isinstance(value, dict):
        raise BootstrapError("Installed MCP package evidence is not an object.")
    return value


PACKAGE_READ_WORKERS = 8


def package_entries(package_root: Path):
    """Yield every entry below the package root with its directory-listing record.

    Like Path.rglob, it never descends into a link. Directories are yielded before their contents so the caller
    can reject a reparse point or an excessive tree before reading it.
    """
    pending = [package_root]
    while pending:
        with os.scandir(pending.pop()) as listing:
            for entry in listing:
                path = Path(entry.path)
                yield path, entry
                if entry.is_dir(follow_symlinks=False):
                    pending.append(path)


def read_package_file(path: Path) -> bytes:
    with path.open("rb") as source:
        return source.read(MAX_PACKAGE_FILE_BYTES + 1)


def reviewed_link_record(path: Path, package_root: Path, allowed_symlinks: dict[str, str]) -> tuple[str, bytes]:
    """Check one reviewed link inside the package and return its relative path and digest record."""
    relative = path.relative_to(package_root).as_posix()
    target = os.readlink(path)
    if allowed_symlinks.get(relative) != target:
        raise BootstrapError("The installed MCP package contains an unreviewed link.")
    destination = path.parent / target
    try:
        destination.resolve(strict=True).relative_to(package_root.resolve(strict=True))
    except (OSError, ValueError) as exc:
        raise BootstrapError("The installed MCP package link escapes its tree.") from exc
    for part in (destination, *destination.parents):
        if part == package_root.parent:
            break
        if part.is_symlink():
            raise BootstrapError("The installed MCP package link target contains a link.")
    if not destination.is_file():
        raise BootstrapError("The installed MCP package link target is not a regular file.")
    return relative, b"symlink\0" + target.encode("utf-8")


def read_package_files(unread: list[tuple[str, Path]]) -> list[tuple[str, bytes]]:
    """Read the listed files concurrently and check their sizes against what was actually read.

    Reading thousands of small files is bound by per-file open latency (real-time antivirus on Windows). The
    bytes, and so the digest, are the same as a sequential read.
    """
    with ThreadPoolExecutor(max_workers=PACKAGE_READ_WORKERS) as pool:
        contents = list(pool.map(read_package_file, (path for _, path in unread)))
    read_bytes = 0
    files = []
    for (relative, _), data in zip(unread, contents):
        read_bytes += len(data)
        if len(data) > MAX_PACKAGE_FILE_BYTES or read_bytes > MAX_PACKAGE_TREE_BYTES:
            raise BootstrapError("The installed MCP package contains an oversized file.")
        files.append((relative, data))
    return files


def package_tree_sha256(package_root: Path, allowed_symlinks: dict[str, str] | None = None) -> tuple[str, int]:
    allowed_symlinks = platform_evidence()["package_symlinks"] if allowed_symlinks is None else allowed_symlinks
    if package_root.is_symlink():
        raise BootstrapError("The installed MCP package root contains a link.")
    files: list[tuple[str, bytes]] = []
    unread: list[tuple[str, Path]] = []
    seen_symlinks = set()
    total_bytes = 0
    entries = 0
    for path, entry in package_entries(package_root):
        entries += 1
        # The directory listing already carries the file type and size, so this needs no further stat calls.
        metadata = entry.stat(follow_symlinks=False)
        if entries > MAX_PACKAGE_ENTRIES or len(path.relative_to(package_root).parts) > MAX_PACKAGE_DEPTH:
            raise BootstrapError("The installed MCP package exceeds its directory bounds.")
        if getattr(metadata, "st_file_attributes", 0) & 0x400:
            raise BootstrapError("The installed MCP package contains a Windows reparse point.")
        if len(files) + len(unread) >= MAX_PACKAGE_FILES:
            raise BootstrapError("The installed MCP package exceeds its file-count bound.")
        if entry.is_symlink():
            relative, record = reviewed_link_record(path, package_root, allowed_symlinks)
            seen_symlinks.add(relative)
            files.append((relative, record))
        elif entry.is_file(follow_symlinks=False):
            if metadata.st_size > MAX_PACKAGE_FILE_BYTES or total_bytes + metadata.st_size > MAX_PACKAGE_TREE_BYTES:
                raise BootstrapError("The installed MCP package contains an oversized file.")
            total_bytes += metadata.st_size
            unread.append((path.relative_to(package_root).as_posix(), path))
    files.extend(read_package_files(unread))
    if seen_symlinks != set(allowed_symlinks):
        raise BootstrapError("The installed MCP package is missing a reviewed link.")
    digest = hashlib.sha256()
    for relative, data in sorted(files):
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(len(data)).encode("ascii"))
        digest.update(b"\0")
        digest.update(data)
    return digest.hexdigest(), len(files)


def verify_installation(prefix: Path) -> Path:
    modules = modules_directory(prefix)
    package_root = modules / PACKAGE_NAME
    package = read_json(package_root / "package.json", 1024 * 1024)
    if package.get("name") != PACKAGE_NAME or package.get("version") != PACKAGE_VERSION:
        raise BootstrapError("The installed MCP package name or version is incorrect.")
    lock_path = modules / ".package-lock.json"
    if lock_path.exists():
        lock = read_json(lock_path, 16 * 1024 * 1024)
        packages = lock.get("packages")
        installed = packages.get(f"node_modules/{PACKAGE_NAME}") if isinstance(packages, dict) else None
        if not isinstance(installed, dict) or installed.get("integrity") != PACKAGE_INTEGRITY:
            raise BootstrapError("The installed MCP package does not retain the reviewed integrity.")
    tree_digest, file_count = package_tree_sha256(package_root)
    evidence = platform_evidence()
    if tree_digest != evidence["package_tree_sha256"] or file_count != evidence["package_file_count"]:
        raise BootstrapError("The installed MCP package tree does not match the reviewed release.")
    entry = package_root / RUNTIME_ENTRY
    if not entry.is_file() or entry.stat().st_size != RUNTIME_ENTRY_SIZE:
        raise BootstrapError("The installed MCP runtime entry has the wrong size.")
    digest = hashlib.sha256(entry.read_bytes()).hexdigest()
    if digest != RUNTIME_ENTRY_SHA256:
        raise BootstrapError("The installed MCP runtime entry has the wrong SHA-256.")
    wrapper = prefix / ("bin/hoi4-agent-tools" if posix_layout() else "hoi4-agent-tools.cmd")
    if not wrapper.is_file():
        raise BootstrapError("The installed MCP command wrapper is missing.")
    if posix_layout():
        if not wrapper.is_symlink() or os.readlink(wrapper) != f"../lib/node_modules/{PACKAGE_NAME}/{RUNTIME_ENTRY}" or wrapper.resolve() != entry.resolve():
            raise BootstrapError("The installed native MCP locator does not point to its reviewed entry.")
    return wrapper


def installed_wrapper(prefix: Path) -> Path | None:
    """The command wrapper of the installed package when it is exactly the reviewed release, otherwise None."""
    try:
        return verify_installation(prefix)
    except (BootstrapError, OSError, ValueError):
        return None


def installed_package_matches(prefix: Path) -> bool:
    return installed_wrapper(prefix) is not None


def remove_mismatched_package(node: Path, npm_cmd: Path, prefix: Path) -> None:
    """Remove an installed package that is not the reviewed release.

    npm upgrades a package that ships a shrinkwrap in place without pruning
    modules the previous release needed, so the upgraded tree keeps stale files
    and never matches the reviewed tree identity. A clean reinstall does.
    """
    package_root = modules_directory(prefix) / PACKAGE_NAME
    if not package_root.exists():
        return
    npm(
        node,
        npm_cmd,
        [
            "uninstall",
            "--global",
            "--prefix",
            str(prefix),
            "--ignore-scripts",
            "--no-audit",
            "--no-fund",
            PACKAGE_NAME,
        ],
    )
    if package_root.exists():
        raise BootstrapError(
            "The previous HOI4 Agent Tools installation could not be removed. "
            "Close or reconnect existing HOI4 MCP clients, then rerun the exact-package installer."
        )


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--local-tarball", type=Path, help="Explicitly install the exact reviewed local archive without a registry integrity query.")
    return parser.parse_args()


def main() -> int:
    arguments = parse_arguments()
    platform_name()
    node, _ = ensure_node()
    prefix = user_prefix()
    if arguments.local_tarball is not None:
        verify_local_tarball(arguments.local_tarball)
    # An installation whose complete tree already matches the reviewed release needs neither the private npm
    # toolchain nor the registry: nothing is installed or removed, and the tree hash is the evidence. Verify it
    # once and keep that result instead of hashing the tree again afterwards.
    wrapper = installed_wrapper(prefix)
    if wrapper is None:
        # A first install can take many minutes. Without these lines it looks hung.
        def progress(text: str) -> None:
            if not arguments.quiet:
                print(text, file=sys.stderr, flush=True)

        progress(f"Installing {PACKAGE_SPEC}. This downloads files and can take several minutes, or longer on a slow connection.")
        progress("1/4 Getting the installer's own copy of npm...")
        with pinned_npm_runtime() as npm_cmd:
            if arguments.local_tarball is None:
                progress("2/4 Checking the package with the npm registry...")
                verify_registry_integrity(node, npm_cmd)
            remove_mismatched_package(node, npm_cmd, prefix)
            progress("3/4 Downloading and installing the package (the slowest step)...")
            install_package(node, npm_cmd, prefix, arguments.local_tarball)
        progress("4/4 Checking the installed files...")
        wrapper = verify_installation(prefix)
    if not arguments.quiet:
        print(f"Installed {PACKAGE_SPEC} at {wrapper.parent}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BootstrapError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
