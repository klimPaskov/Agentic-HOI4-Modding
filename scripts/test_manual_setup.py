"""The manual setup steps copy everything the shipped Claude Code hooks run.

A hook that points at a file the user was never told to copy fails on every
prompt, and on Linux a missing script exits 2, which Claude Code treats as a
block.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def hook_paths() -> set[str]:
    settings = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))
    commands = [
        hook["command"]
        for groups in settings["hooks"].values()
        for group in groups
        for hook in group["hooks"]
    ]
    return {path for command in commands for path in re.findall(r"\$\{CLAUDE_PROJECT_DIR\}/([^\"\s]+)", command)}


def copy_step(document: str, start: str) -> str:
    return next(line for line in (ROOT / document).read_text(encoding="utf-8").splitlines() if line.startswith(start))


class ManualSetupCopiesWhatHooksRun(unittest.TestCase):
    def test_hooks_use_the_tools_folder(self) -> None:
        paths = hook_paths()
        self.assertTrue(paths)
        for path in paths:
            self.assertTrue((ROOT / path).is_file(), path)
            self.assertTrue(path.startswith(".tools/"), path)

    def test_both_guides_copy_the_whole_tools_folder(self) -> None:
        # The hooks' scripts import their neighbours (`.tools/lib`, `.tools/audits`),
        # so a list of single subfolders is not enough.
        for document, start in (("docs/manual-setup.md", "3. Copy"), ("docs/site/index.md", "Copy `CLAUDE_template.md`")):
            line = copy_step(document, start)
            self.assertIn("`.tools/`", line, document)


if __name__ == "__main__":
    unittest.main()
