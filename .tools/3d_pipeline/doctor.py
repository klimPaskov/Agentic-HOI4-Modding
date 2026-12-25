"""Check that this machine is ready for the 3D unit workflow, and say how to fix each problem.

    python .tools/3d_pipeline/doctor.py            (Windows: py -3.13 .tools/3d_pipeline/doctor.py)
    python .tools/3d_pipeline/doctor.py --json     machine-readable result

It changes nothing and spends nothing. Each line is PASS, WARN, FAIL or INFO. A FAIL line says the one command or step that fixes
it. The exit code is 0 when nothing failed, 1 otherwise. Run it after the 3D setup (bootstrap_3d_workflow.py) and whenever
a 3D step fails in a way you do not understand.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

PIPELINE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PIPELINE_ROOT.parents[1]
MIN_PYTHON = (3, 11)
MIN_FREE_DISK_GB = 6
HOST_PACKAGES = {"numpy": "numpy", "PIL": "Pillow", "scipy": "scipy"}
WINDOWS = os.name == "nt"


def python_command() -> str:
    return "py -3.13" if WINDOWS else ("python" if sys.prefix != sys.base_prefix else "python3")


def setup_command() -> str:
    return f"{python_command()} .tools/3d_pipeline/bootstrap_3d_workflow.py"


class Report:
    def __init__(self) -> None:
        self.rows: List[Dict[str, str]] = []

    def add(self, status: str, name: str, detail: str, fix: str = "") -> None:
        self.rows.append({"status": status, "check": name, "detail": detail, "fix": fix})

    @property
    def failed(self) -> bool:
        return any(row["status"] == "FAIL" for row in self.rows)


def check_python(report: Report) -> None:
    version = sys.version_info
    text = f"Python {version.major}.{version.minor}.{version.micro} at {sys.executable}"
    if (version.major, version.minor) >= MIN_PYTHON:
        report.add("PASS", "python", text)
    else:
        report.add(
            "FAIL",
            "python",
            text,
            "Install Python 3.13 (python.org, or `brew install python@3.13` on macOS, or your Linux package manager) and run "
            "the kit's 3D commands with it.",
        )


def check_packages(report: Report) -> None:
    missing = []
    found = []
    for module, package in HOST_PACKAGES.items():
        try:
            imported = importlib.import_module(module)
            found.append(f"{package} {getattr(imported, '__version__', '?')}")
        except ImportError:
            missing.append(package)
    if not missing:
        report.add("PASS", "python packages", ", ".join(found))
        return
    # The bootstrap installs the packages into the kit's own environment when the running Python has none (see lib/__init__.py).
    venv_python = PIPELINE_ROOT / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")
    if venv_python.is_file():
        try:
            probe = subprocess.run(
                [str(venv_python), "-c", "import numpy, PIL, scipy; print(numpy.__version__, PIL.__version__, scipy.__version__)"],
                capture_output=True, text=True, timeout=120,
            )
        except (OSError, subprocess.SubprocessError):
            probe = None
        if probe is not None and probe.returncode == 0:
            report.add("PASS", "python packages", f"in the kit's own environment ({venv_python.parent.parent}): {probe.stdout.strip()}")
            return
    report.add(
        "FAIL",
        "python packages",
        f"missing: {', '.join(missing)}",
        f"Run {setup_command()}, which installs them into the kit's own environment. By hand instead: {python_command()} -m pip install --user --require-hashes -r .tools/3d_pipeline/requirements.lock "
        "(on macOS or Linux, if pip refuses with 'externally-managed-environment', make a virtual environment first: "
        "python3 -m venv .venv && . .venv/bin/activate, then run the same pip command without --user).",
    )


def load_bootstrap() -> Any:
    sys.path.insert(0, str(PIPELINE_ROOT))
    import bootstrap_3d_workflow as bootstrap

    return bootstrap


def check_blender(report: Report, bootstrap: Any) -> Optional[Path]:
    try:
        supported = bootstrap.supported_blender_minors(PIPELINE_ROOT)
        found = bootstrap.discover_blender_installs()
        executable, _shortcut, version = bootstrap.select_supported_blender(found, supported)
    except Exception as exc:  # noqa: BLE001 - every discovery failure becomes one plain line
        report.add(
            "FAIL",
            "blender",
            str(exc),
            f"Run {setup_command()}: it installs the pinned Blender for this user when none is found. Or install Blender "
            f"{' or '.join(bootstrap.supported_blender_minors(PIPELINE_ROOT))} from blender.org and set BLENDER_EXE to its "
            "executable.",
        )
        return None
    report.add("PASS", "blender", f"Blender {version} at {executable}")
    return Path(executable)


def check_io_pdx(report: Report, bootstrap: Any, blender_version_minor: Optional[str]) -> None:
    if blender_version_minor is None:
        report.add("WARN", "hoi4 mesh add-on", "skipped: no supported Blender found")
        return
    root = bootstrap.blender_user_resources(blender_version_minor) / "extensions/user_default/io_pdx_mesh"
    if not (root / "blender_manifest.toml").is_file():
        report.add("FAIL", "hoi4 mesh add-on", f"io_pdx_mesh is not installed for Blender {blender_version_minor} ({root})", f"Run {setup_command()}.")
        return
    try:
        lock = json.loads((PIPELINE_ROOT / "config/dependencies.lock.json").read_text(encoding="utf-8"))
        expected = lock["compatibility"]["io_pdx_mesh"]["installed_patch_files_sha256"]
        mismatched = bootstrap.installed_patch_mismatches(root, expected)
    except Exception as exc:  # noqa: BLE001
        report.add("FAIL", "hoi4 mesh add-on", f"cannot verify io_pdx_mesh: {exc}", f"Run {setup_command()}.")
        return
    if mismatched:
        report.add("FAIL", "hoi4 mesh add-on", f"io_pdx_mesh file changed: {mismatched[0]}", f"Run {setup_command()} (it reinstalls the add-on).")
    else:
        report.add("PASS", "hoi4 mesh add-on", f"io_pdx_mesh verified at {root}")


def blender_tools_problem(bootstrap: Any, root: Path, blender: Path) -> Optional[tuple]:
    """(status, detail, fix) of the first thing wrong with the installed add-on, or None."""
    from lib import blender_tools

    again = f"Close Blender and run {setup_command()}. Restart Blender if it was open."
    if blender_tools.newer_than_pin(root):
        failure = blender_tools.reader_failure(root)
        if failure:
            return "FAIL", f"the newer copy at {root} is damaged ({failure})", blender_tools.repair_hint(root)
    else:
        archive = bootstrap.blender_tools_archive(PIPELINE_ROOT, bootstrap.resolve_blender_tools())
        if not archive.is_file():
            return "WARN", f"cannot check the files at {root}: the setup has not run in this folder", again
        damage = bootstrap.blender_tools_damage(root, archive)
        if damage:
            return "FAIL", f"damaged: {damage} is missing or changed in {root}", again
    said = bootstrap.blender_tools_state(blender, enable=False)
    if f"{bootstrap.ADDON_ENABLED_MARK}0" in said:
        return "FAIL", "installed but switched off in Blender", again
    if f"{bootstrap.ADDON_ENABLED_MARK}1" not in said:
        return "WARN", f"could not ask Blender whether it is switched on: {bootstrap.last_line(said) or 'no answer'}", again
    return None


def check_blender_tools(report: Report, bootstrap: Any, blender_version_minor: Optional[str], blender: Optional[Path]) -> None:
    name = "hoi4 blender tools"
    if blender_version_minor is None or blender is None:
        report.add("WARN", name, "skipped: no supported Blender found")
        return
    root = bootstrap.blender_user_resources(blender_version_minor) / "extensions/user_default" / bootstrap.BLENDER_TOOLS_ID
    version = bootstrap.manifest_version(root)
    if version is None:
        report.add("FAIL", name, f"not installed for Blender {blender_version_minor} ({root})", f"Run {setup_command()}.")
        return
    try:
        problem = blender_tools_problem(bootstrap, root, blender)
    except Exception as exc:  # noqa: BLE001 - every failure becomes one plain line
        problem = "FAIL", f"cannot check the add-on: {exc}", f"Run {setup_command()}."
    if problem:
        report.add(problem[0], name, problem[1], problem[2])
    else:
        report.add("PASS", name, f"{version} at {root}")


def check_uv_and_adapter(report: Report, bootstrap: Any) -> None:
    uv_line = PIPELINE_ROOT / "config/uv_executable.txt"
    uv = Path(uv_line.read_text(encoding="utf-8").strip()) if uv_line.is_file() else None
    if uv is None or not uv.is_file():
        located = shutil.which("uv")
        detail = f"uv recorded by the setup is missing ({uv})" if uv else "the 3D setup has not run here yet"
        report.add("FAIL", "uv", detail + (f". A uv is on PATH at {located}." if located else ""), f"Run {setup_command()}.")
    else:
        report.add("PASS", "uv", str(uv))
    wrapper = PIPELINE_ROOT / bootstrap.ADAPTER_WRAPPER
    lock = PIPELINE_ROOT / "adapter/uv.lock"
    config_path = PIPELINE_ROOT / "config/blender_hoi4_adapter.json"
    if not wrapper.is_file() or not lock.is_file():
        report.add("FAIL", "blender adapter", f"kit files missing: {wrapper.name if not wrapper.is_file() else lock.name}", "Reinstall the kit (HOI4 Agentic Setup, or git pull in a clone).")
        return
    if not config_path.is_file():
        report.add("FAIL", "blender adapter", "not set up for this folder", f"Run {setup_command()}.")
        return
    config = json.loads(config_path.read_text(encoding="utf-8"))
    root = Path(config.get("repository_root", "")).resolve()
    blender = Path(config.get("blender_executable", ""))
    if root != REPO_ROOT.resolve():
        report.add("FAIL", "blender adapter", f"its config belongs to another folder ({root})", f"Run {setup_command()} in this folder.")
    elif not blender.is_file():
        report.add("FAIL", "blender adapter", f"its config names a Blender that is gone ({blender})", f"Run {setup_command()}.")
    else:
        report.add("PASS", "blender adapter", f"configured for {root}")
    if not WINDOWS and not os.access(wrapper, os.X_OK):
        report.add("WARN", "blender adapter", f"{wrapper.name} is not executable (the kit starts it with /bin/sh, so this is harmless)")


def check_game(report: Report, bootstrap: Any) -> None:
    root = bootstrap.kit_game_dir(REPO_ROOT)
    if (root / "gfx").is_dir() and (root / "common").is_dir():
        report.add("PASS", "hearts of iron iv", str(root))
    else:
        report.add(
            "WARN",
            "hearts of iron iv",
            f"no game folder at {root}. The checks that compare a unit with vanilla's size need it.",
            "Set HOI4_GAME_DIR to your Hearts of Iron IV folder (Steam: right-click the game, Manage, Browse local files), or "
            f"record it once with {python_command()} .tools/check.py setup --save-game-dir <folder>, then run "
            f"{setup_command()} again.",
        )


def check_disk(report: Report) -> None:
    free_gb = shutil.disk_usage(REPO_ROOT).free / 1024**3
    if free_gb >= MIN_FREE_DISK_GB:
        report.add("PASS", "free disk", f"{free_gb:.1f} GB free")
    else:
        report.add("WARN", "free disk", f"only {free_gb:.1f} GB free. Blender, renders and exports need about {MIN_FREE_DISK_GB} GB.", "Free some disk space.")


def check_presets(report: Report) -> None:
    sys.path.insert(0, str(PIPELINE_ROOT))
    try:
        from lib import tripo_presets

        problems = tripo_presets.check()
    except ImportError as exc:
        report.add("WARN", "tripo presets", f"not checked until the packages are installed ({exc})", "Fix the python packages line first.")
        return
    except Exception as exc:  # noqa: BLE001
        report.add("FAIL", "tripo presets", f"cannot load: {exc}", "Reinstall the kit.")
        return
    if problems:
        report.add("FAIL", "tripo presets", "; ".join(problems[:3]), "Reinstall the kit.")
    else:
        report.add("PASS", "tripo presets", "valid")


def check_motion_library(report: Report) -> None:
    """The humanoid motion library (assets/motion/humanoid/, fetched): humanoid unit runs need it for the skin and the motion base."""

    manifest = json.loads((PIPELINE_ROOT / "assets/motion/humanoid.json").read_text(encoding="utf-8"))
    stamp = PIPELINE_ROOT / "assets/motion/humanoid/.version.json"
    fix = f"Run {'py -3.13' if os.name == 'nt' else 'python'} .tools/3d_pipeline/tripo/motion_library.py fetch (6.5 MB)."
    if not stamp.is_file():
        report.add("FAIL", "motion library", "not fetched: humanoid unit runs need it", fix)
    elif json.loads(stamp.read_text(encoding="utf-8")).get("sha256") != manifest["sha256"]:
        report.add("FAIL", "motion library", f"older than the kit's version {manifest['version']}", fix)
    else:
        report.add("PASS", "motion library", f"version {manifest['version']}, {manifest['sets']} sets, {manifest['clips']} clips")


def run_checks() -> Report:
    sys.hoi4_kit_doctor = True  # lib/__init__.py: report missing packages here instead of stopping at the first import
    report = Report()
    check_python(report)
    check_packages(report)
    bootstrap = load_bootstrap()
    blender = check_blender(report, bootstrap)
    minor = None
    if blender is not None:
        for row in report.rows:
            if row["check"] == "blender" and row["status"] == "PASS":
                minor = bootstrap.blender_minor_of(row["detail"].split()[1])
    check_io_pdx(report, bootstrap, minor)
    check_blender_tools(report, bootstrap, minor, blender)
    check_uv_and_adapter(report, bootstrap)
    check_presets(report)
    check_motion_library(report)
    check_game(report, bootstrap)
    check_disk(report)
    check_tripo_routes(report)
    return report


def check_tripo_routes(report: Report, probe_api: bool = False) -> None:
    """One line per way of reaching Tripo (tripo/access_route.py). By hand is always available, so this never fails."""
    sys.path.insert(0, str(PIPELINE_ROOT / "tripo"))
    import access_route

    result = access_route.detect(probe_api=probe_api)
    for name, route in result["routes"].items():
        status = "PASS" if route["ready"] else "WARN" if name == "api" and "no Tripo API client" in route["detail"] else "INFO"
        report.add(status, f"tripo route {name}", route["detail"], route.get("setup", "") if not route["ready"] else "")
    report.add("INFO", "tripo route used", f"{result['chosen']} (set HOI4_TRIPO_ROUTE to mcp, chrome, by_hand or api to choose)")
    for warning in result["warnings"]:
        report.add("WARN", "tripo route", warning)
    report.add("INFO", "meshy", result["meshy"])


def main(argv: Optional[List[str]] = None, checks: Callable[[], Report] = run_checks) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    report = checks()
    if args.json:
        print(json.dumps({"ok": not report.failed, "checks": report.rows}, indent=2))
    else:
        for row in report.rows:
            print(f"{row['status']:4}  {row['check']}: {row['detail']}")
            if row["fix"] and row["status"] not in ("PASS", "INFO"):
                print(f"      fix: {row['fix']}")
        print("Ready for 3D units." if not report.failed else "Not ready: fix the FAIL lines above, then run this check again.")
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
