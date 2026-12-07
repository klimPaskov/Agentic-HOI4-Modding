"""Install the setup package into a scratch mod as HOI4 Agentic Setup does and run what it installs.

Every component's files are copied to their destinations (all components, so optional ones are covered too). Then:
every kit script an installed file names must be there, `check.py lessons` and the other checks must start, and every
Claude Code hook must run. A script that no component installs fails here, not in a user's mod.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from generate_manifest_evidence import glob_matches

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = re.compile(r"\.tools/[A-Za-z0-9_./-]+\.(?:py|sh)")
GUIDE = re.compile(r"docs/3d-[a-z-]+\.md")
# Kit maintenance tools that installed files only name for work done in a kit checkout.
KIT_CHECKOUT_ONLY = {".tools/gfx/shelf/build_shelf.py", ".tools/wiki/wiki_status.py"}
# Instructions, skills, agents and hooks whose commands a user's agent runs.
CALLERS = ("CLAUDE.md", "AGENTS.md", ".claude/")
MISSING = ("can't open file", "No such file or directory", "ModuleNotFoundError")


def installed_files() -> dict[str, str]:
    """Map each destination path in a mod to the kit file the package copies there."""
    listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], check=True, capture_output=True).stdout
    tracked = [name for name in listed.decode("utf-8").split("\0") if name]
    manifest = json.loads((ROOT / "hoi4-mod-setup.manifest.json").read_text(encoding="utf-8"))
    files: dict[str, str] = {}
    for component in manifest["components"]:
        source = component.get("source", {})
        destination = component.get("destination", {})
        if source.get("kind") not in ("file", "tree") or destination.get("outside_project"):
            continue
        root = source["path"]
        if source["kind"] == "file":
            files[destination["path"]] = root
            continue
        for name in tracked:
            if not name.startswith(root + "/"):
                continue
            relative = name[len(root) + 1 :]
            include = source.get("include")
            if include and not any(glob_matches(pattern, relative) for pattern in include):
                continue
            if any(glob_matches(pattern, relative) for pattern in source.get("exclude", [])):
                continue
            files[destination["path"].rstrip("/") + "/" + relative] = name
    return files


class InstalledPackageTest(unittest.TestCase):
    mod: Path
    files: dict[str, str]

    @classmethod
    def setUpClass(cls) -> None:
        folder = tempfile.TemporaryDirectory(prefix="hoi4_kit_install_", ignore_cleanup_errors=True)
        cls.addClassCleanup(folder.cleanup)
        cls.mod = Path(folder.name) / "mod"
        cls.files = installed_files()
        for destination, source in cls.files.items():
            if not (ROOT / source).is_file():
                continue
            target = cls.mod / destination
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / source, target)
        (cls.mod / "descriptor.mod").write_text('name="Scratch"\nversion="1.0"\nsupported_version="1.*"\n', encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(cls.mod)], check=True, capture_output=True)

    def run_in_mod(self, command: list[str], stdin: str = "") -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, CLAUDE_PROJECT_DIR=self.mod.as_posix(), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        env["HOI4_AGENT_HOME"] = str(self.mod.parent / "agent-home")
        env.pop("PYTHONPATH", None)
        return subprocess.run(command, cwd=self.mod, env=env, input=stdin, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=300)

    def assert_no_missing_file(self, result: subprocess.CompletedProcess[str], what: str) -> None:
        output = result.stdout + result.stderr
        for sign in MISSING:
            self.assertNotIn(sign, output, f"{what}\n{output[-1500:]}")

    def test_every_named_script_is_installed(self) -> None:
        missing = []
        for destination in sorted(self.files):
            if not destination.startswith(CALLERS) or not destination.endswith((".md", ".json")):
                continue
            text = (self.mod / destination).read_text(encoding="utf-8")
            for path in sorted(set(SCRIPT.findall(text)) | set(GUIDE.findall(text))):
                # A name that is not a file of this repository belongs to the mod or is an example.
                if path not in KIT_CHECKOUT_ONLY and (ROOT / path).is_file() and not (self.mod / path).is_file():
                    missing.append(f"{path} (named by {destination})")
        self.assertEqual(missing, [], "add these to a component in hoi4-mod-setup.manifest.json")

    def test_every_check_starts(self) -> None:
        check = (self.mod / ".tools" / "check.py").read_text(encoding="utf-8")
        scripts = re.findall(r'run_report_tool\(\s*"([^"]+)",\s*"([^"]+\.py)"', check)
        self.assertIn(("lessons", "learn/learn.py"), scripts)
        for name, script in scripts:
            self.assertTrue((self.mod / ".tools" / script).is_file(), f"check {name} calls .tools/{script}, not installed")
        result = self.run_in_mod([sys.executable, "-B", ".tools/check.py", "full", "--only", "lessons"])
        self.assert_no_missing_file(result, "check.py full --only lessons")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which("sh"), "the hooks run through sh")
    def test_every_hook_runs(self) -> None:
        settings = json.loads((self.mod / ".claude" / "settings.json").read_text(encoding="utf-8"))
        commands = [hook["command"] for groups in settings["hooks"].values() for group in groups for hook in group["hooks"]]
        self.assertTrue(commands)
        event = json.dumps({"cwd": self.mod.as_posix(), "session_id": "install-test", "prompt": "hello",
                            "tool_name": "Bash", "tool_input": {"command": "echo hello"}})
        for command in commands:
            with self.subTest(command=command):
                result = self.run_in_mod(["sh", "-c", command], stdin=event)
                self.assert_no_missing_file(result, command)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
