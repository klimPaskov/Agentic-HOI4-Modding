"""Every kit script that an installed file runs must be installed by the setup package."""

from __future__ import annotations

import json
import re
import subprocess
import unittest
from pathlib import Path

from generate_manifest_evidence import glob_matches

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = re.compile(r"\.tools/[A-Za-z0-9_./-]+\.(?:py|sh)")
# Kit maintenance tools that installed files only name for work done in a kit checkout.
KIT_CHECKOUT_ONLY = {".tools/gfx/shelf/build_shelf.py", ".tools/wiki/wiki_status.py"}
CHECK_TOOL = re.compile(r'run_report_tool\(\s*"[^"]+",\s*"([^"]+\.py)"')
# Instructions and hooks that Setup copies into a mod.
CALLERS = ("CLAUDE_template.md", "AGENTS_template.md", ".claude/settings.json", ".claude/skills", ".claude/agents")


def installed(components: list[dict], path: str) -> bool:
    for component in components:
        source = component.get("source", {})
        root = source.get("path", "")
        if source.get("kind") == "file" and root == path:
            return True
        if source.get("kind") != "tree" or not path.startswith(root + "/"):
            continue
        relative = path[len(root) + 1 :]
        include = source.get("include")
        if include and not any(glob_matches(pattern, relative) for pattern in include):
            continue
        if not any(glob_matches(pattern, relative) for pattern in source.get("exclude", [])):
            return True
    return False


def called_scripts() -> dict[str, str]:
    listed = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--", *CALLERS], check=True, capture_output=True
    ).stdout.decode("utf-8")
    calls: dict[str, str] = {}
    for name in filter(None, listed.split("\0")):
        if not name.endswith((".md", ".json")):
            continue
        for match in SCRIPT.finditer((ROOT / name).read_text(encoding="utf-8")):
            calls.setdefault(match.group(0), name)
    check = (ROOT / ".tools" / "check.py").read_text(encoding="utf-8")
    for script in CHECK_TOOL.findall(check):
        calls.setdefault(".tools/" + script, ".tools/check.py")
    # A name that is not a file of this repository belongs to the mod or is an example.
    return {path: caller for path, caller in calls.items() if (ROOT / path).is_file()}


class InstalledToolsTest(unittest.TestCase):
    def test_every_called_script_is_installed(self) -> None:
        manifest = json.loads((ROOT / "hoi4-mod-setup.manifest.json").read_text(encoding="utf-8"))
        components = manifest["components"]
        if isinstance(components, dict):
            components = list(components.values())
        calls = called_scripts()
        self.assertIn(".tools/learn/learn.py", calls)
        missing = sorted(f"{path} (called by {caller})" for path, caller in calls.items() if path not in KIT_CHECKOUT_ONLY and not installed(components, path))
        self.assertEqual(missing, [], "add these to an include list in hoi4-mod-setup.manifest.json")


if __name__ == "__main__":
    unittest.main()
