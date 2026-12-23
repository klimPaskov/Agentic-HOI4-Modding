"""Move the HOI4 Agent Tools pin to a new published release, for the pin workflow.

Steps, each a subcommand that `.github/workflows/pin-agent-tools.yml` runs:

- `resolve` picks the version (the input, or npm's `latest`), refuses a prerelease, a draft and any
  version that is not newer than the pin, and checks the published npm tarball against the GitHub
  release: its SHA-256 and SHA-512 must equal the release's `release-identity.json` and the tarball
  asset of the release, and npm's `dist.integrity` must be the same SHA-512.
- `target` writes only the version and integrity into the bootstrap, so the bootstrap installs the
  new version the way HOI4 Agentic Setup does.
- `measure` measures one installed package tree. With `--calibrate` it measures the pinned version
  and fails unless the result equals the recorded pin, which proves the method on that runner.
- `cross-install` installs a package for another platform with npm's `--os` and `--cpu`, the way the
  macOS pin is measured without a Mac runner.
- `apply` writes the measured evidence of every platform into the bootstrap and the manifest.

No step takes a checksum from the tool's word alone: every value is measured from the published
release bytes or from a clean installation of them.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import refresh_mcp_package_pin as pin  # noqa: E402

PACKAGE = "hoi4-agent-tools"
REPOSITORY = "hoops-mccann-dev/hoi4-agent-tools"
REGISTRY = "https://registry.npmjs.org"
STABLE = re.compile(r"\d+\.\d+\.\d+")
MAX_TARBALL = 64 * 1024 * 1024
CROSS = {"linux": ("linux", "x64"), "macos": ("darwin", "arm64")}


def load_bootstrap():
    spec = importlib.util.spec_from_file_location("pinned_bootstrap", pin.BOOTSTRAP)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def version_key(version: str) -> tuple[int, int, int]:
    if STABLE.fullmatch(version) is None:
        raise SystemExit(f"auto-pin: {version!r} is not a stable release version (X.Y.Z), so it is never pinned.")
    major, minor, patch = (int(part) for part in version.split("."))
    return major, minor, patch


def fetch(url: str, limit: int = MAX_TARBALL, token: str = "") -> bytes:
    if not url.startswith(("https://registry.npmjs.org/", "https://api.github.com/", "https://github.com/")):
        raise SystemExit(f"auto-pin: refusing an unexpected download address {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "hoi4-kit-auto-pin"})
    if token and url.startswith("https://api.github.com/"):
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310 - fixed https hosts above
        data = response.read(limit + 1)
    if len(data) > limit:
        raise SystemExit(f"auto-pin: {url} is larger than {limit} bytes")
    return data


def npm_json(url: str) -> dict:
    return json.loads(fetch(url, 16 * 1024 * 1024))


def resolve(requested: str, token: str, allow_current: bool = False) -> dict:
    current = load_bootstrap().PACKAGE_VERSION
    if requested in ("", "latest"):
        requested = npm_json(f"{REGISTRY}/{PACKAGE}")["dist-tags"]["latest"]
    # A dry run may measure the pinned version itself, which proves the workflow without moving anything.
    if version_key(requested) < version_key(current) or (version_key(requested) == version_key(current) and not allow_current):
        return {"skip": True, "version": requested, "reason": f"{requested} is not newer than the pin {current}"}
    meta = npm_json(f"{REGISTRY}/{PACKAGE}/{requested}")
    if meta.get("name") != PACKAGE or meta.get("version") != requested:
        raise SystemExit("auto-pin: npm answered for another package or version.")
    dist = meta.get("dist") or {}
    integrity, tarball_url = dist.get("integrity", ""), dist.get("tarball", "")
    if tarball_url != f"{REGISTRY}/{PACKAGE}/-/{PACKAGE}-{requested}.tgz":
        raise SystemExit(f"auto-pin: unexpected npm tarball address {tarball_url}")
    try:
        release = json.loads(fetch(f"https://api.github.com/repos/{REPOSITORY}/releases/tags/v{requested}", 4 * 1024 * 1024, token))
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        # npm comes first, the release page follows minutes later: the next scheduled run takes it
        return {"skip": True, "version": requested, "reason": f"{requested} is on npm, its GitHub release is not public yet"}
    if release.get("draft") or release.get("prerelease"):
        raise SystemExit(f"auto-pin: the GitHub release v{requested} is a draft or a prerelease, so it is never pinned.")
    base = f"https://github.com/{REPOSITORY}/releases/download/v{requested}"
    identity = json.loads(fetch(f"{base}/release-identity.json", 1024 * 1024))
    expected = {"package": PACKAGE, "version": requested, "tag": f"v{requested}", "filename": f"{PACKAGE}-{requested}.tgz"}
    for key, value in expected.items():
        if identity.get(key) != value:
            raise SystemExit(f"auto-pin: release-identity.json has {key}={identity.get(key)!r}, expected {value!r}")
    npm_tarball = fetch(tarball_url)
    release_tarball = fetch(f"{base}/{PACKAGE}-{requested}.tgz")
    sha256 = hashlib.sha256(npm_tarball).hexdigest()
    sha512 = hashlib.sha512(npm_tarball)
    checks = {
        "npm tarball SHA-256 equals release-identity.json": sha256 == identity.get("sha256"),
        "npm tarball SHA-512 equals release-identity.json": sha512.hexdigest() == identity.get("sha512"),
        "npm tarball equals the release's tarball asset": hashlib.sha256(release_tarball).hexdigest() == sha256,
        "npm dist.integrity is the measured SHA-512": integrity == "sha512-" + base64.b64encode(sha512.digest()).decode("ascii"),
    }
    for name, passed in checks.items():
        print(f"auto-pin: {'ok' if passed else 'FAILED'}: {name}")
    if not all(checks.values()):
        raise SystemExit("auto-pin: the published package does not match its release, so nothing is pinned.")
    return {"skip": False, "version": requested, "integrity": integrity, "sha256": sha256, "previous": current}


def target(version: str, integrity: str) -> None:
    version_key(version)
    source = pin.BOOTSTRAP.read_text(encoding="utf-8")
    for constant, value in (("PACKAGE_VERSION", version), ("PACKAGE_INTEGRITY", integrity)):
        source, count = re.subn(rf"^{constant} = .+$", f"{constant} = {json.dumps(value)}", source, flags=re.MULTILINE)
        if count != 1:
            raise SystemExit(f"auto-pin: expected one bootstrap constant {constant}")
    pin.BOOTSTRAP.write_bytes(source.encode("utf-8"))


def measure(version: str, integrity: str, platform: str, prefix: Path | None, calibrate: bool, routes: bool, out: Path | None) -> None:
    bootstrap = load_bootstrap()
    if prefix is None:
        prefix = bootstrap.user_prefix()
    evidence = pin.measure(prefix, integrity, version, platform)
    if calibrate:
        recorded = bootstrap.platform_evidence(platform)
        got = (evidence["package_tree_sha256"], evidence["package_file_count"])
        want = (recorded["package_tree_sha256"], recorded["package_file_count"])
        if got != want:
            raise SystemExit(f"auto-pin: calibration FAILED on {platform}: measured {got}, pinned {want}. "
                             "This runner does not reproduce the pin, so its measurement of a new version is not trusted.")
        print(f"auto-pin: calibration ok on {platform}: {got[0]} {got[1]} files")
    if routes:
        modules = prefix.resolve(strict=True) / ("lib/node_modules" if platform in {"linux", "macos"} else "node_modules")
        pin.check_routes(["node", str(modules / PACKAGE / evidence["runtime_entry"])])
        print("auto-pin: the tool list equals the reviewed contract")
    print("MEASURED " + json.dumps(evidence, sort_keys=True))
    if out:
        out.write_text(json.dumps(evidence, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n")


def cross_install(version: str, platform: str, prefix: Path) -> None:
    version_key(version)
    if prefix.exists() and any(prefix.iterdir()):
        raise SystemExit(f"auto-pin: {prefix} is not empty")
    npm_os, cpu = CROSS[platform]
    npm = "npm.cmd" if os.name == "nt" else "npm"
    subprocess.run([npm, "install", "--global", "--prefix", str(prefix), f"--os={npm_os}", f"--cpu={cpu}",
                    "--ignore-scripts", "--no-audit", "--no-fund", f"--registry={REGISTRY}", f"{PACKAGE}@{version}"], check=True)


GUIDE = pin.ROOT / "docs/systems/hoi4_agent_tools_mcp_integration.md"
CHANGELOG = pin.ROOT / "CHANGELOG.md"


def apply(evidence_dir: Path, version: str, previous: str = "") -> None:
    found = {}
    for platform in ("linux", "macos", "windows"):
        path = evidence_dir / f"{platform}.json"
        evidence = json.loads(path.read_text(encoding="utf-8"))
        if evidence.get("platform") != platform or evidence.get("package_version") != version:
            raise SystemExit(f"auto-pin: {path} is not the {platform} evidence of {version}")
        found[platform] = evidence
    shared = {key for key in ("package_integrity", "runtime_entry", "runtime_entry_sha256", "runtime_entry_size")}
    for key in shared:
        if len({json.dumps(item[key]) for item in found.values()}) != 1:
            raise SystemExit(f"auto-pin: the platforms disagree on {key}")
    # Windows last: its tree is also the manifest's top-level pin.
    for platform in ("linux", "macos", "windows"):
        pin.repin(found[platform])
    if previous:
        guide = GUIDE.read_text(encoding="utf-8")
        GUIDE.write_bytes(guide.replace(f"Agent Tools {previous}", f"Agent Tools {version}")
                          .replace(f"{PACKAGE}-{previous}.tgz", f"{PACKAGE}-{version}.tgz")
                          .replace(f"{PACKAGE}@{previous}", f"{PACKAGE}@{version}").encode("utf-8"))
        log = CHANGELOG.read_text(encoding="utf-8")
        line = (f"- Pin HOI4 Agent Tools {version} (was {previous}), measured on Windows, Linux and macOS by the pin "
                "workflow. The 47-tool contract is unchanged.\n")
        if "## Unreleased\n\n" not in log:
            raise SystemExit("auto-pin: CHANGELOG.md has no Unreleased section")
        CHANGELOG.write_bytes(log.replace("## Unreleased\n\n", "## Unreleased\n\n" + line, 1).encode("utf-8"))
    print(f"auto-pin: pinned {PACKAGE} {version} for linux, macos and windows")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("resolve")
    r.add_argument("--version", default="latest")
    r.add_argument("--github-output", type=Path)
    r.add_argument("--allow-current", action="store_true")
    t = sub.add_parser("target")
    t.add_argument("--version", required=True)
    t.add_argument("--integrity", required=True)
    m = sub.add_parser("measure")
    m.add_argument("--version", required=True)
    m.add_argument("--integrity", required=True)
    m.add_argument("--platform", choices=("windows", "linux", "macos"), required=True)
    m.add_argument("--prefix", type=Path)
    m.add_argument("--calibrate", action="store_true")
    m.add_argument("--routes", action="store_true")
    m.add_argument("--out", type=Path)
    c = sub.add_parser("cross-install")
    c.add_argument("--version", required=True)
    c.add_argument("--platform", choices=tuple(CROSS), required=True)
    c.add_argument("--prefix", type=Path, required=True)
    a = sub.add_parser("apply")
    a.add_argument("--evidence-dir", type=Path, required=True)
    a.add_argument("--version", required=True)
    a.add_argument("--previous", default="")
    args = parser.parse_args()
    if args.command == "resolve":
        result = resolve(args.version.strip(), os.environ.get("GH_TOKEN", ""), args.allow_current)
        print(json.dumps(result, sort_keys=True))
        if args.github_output:
            with args.github_output.open("a", encoding="utf-8", newline="\n") as handle:
                for key in ("skip", "version", "integrity", "previous"):
                    value = result.get(key, "")
                    handle.write(f"{key}={str(value).lower() if isinstance(value, bool) else value}\n")
    elif args.command == "target":
        target(args.version, args.integrity)
    elif args.command == "measure":
        measure(args.version, args.integrity, args.platform, args.prefix, args.calibrate, args.routes, args.out)
    elif args.command == "cross-install":
        cross_install(args.version, args.platform, args.prefix)
    else:
        apply(args.evidence_dir, args.version, args.previous)


if __name__ == "__main__":
    main()
