from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SPEC = importlib.util.spec_from_file_location("move_checked_commit", Path(__file__).with_name("move_checked_commit.py"))
assert SPEC and SPEC.loader
mover = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mover)


class MoveCheckedCommit(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        who = {f"GIT_{role}_{part}": "t@example.com" for role in ("AUTHOR", "COMMITTER") for part in ("NAME", "EMAIL")}
        environment = mock.patch.dict(os.environ, who)
        environment.start()
        self.addCleanup(environment.stop)
        self.remote, self.root = Path(folder.name) / "remote.git", Path(folder.name) / "work"
        subprocess.run(["git", "init", "-q", "--bare", str(self.remote)], check=True)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        mover.git(self.root, "config", "core.autocrlf", "false")
        mover.git(self.root, "remote", "add", "origin", str(self.remote))
        self.base = self.commit("1" * 40, "1.0.0")
        mover.git(self.root, "push", "-q", "origin", f"{self.base}:refs/heads/main")
        self.checked = self.commit("2" * 40, "1.0.1")
        mover.git(self.root, "checkout", "-q", self.base)

    def commit(self, marker: str, version: str, extra: str = "") -> str:
        (self.root / mover.MANIFEST).write_text(f'{{\n  "generated_for_revision": "{marker}",\n  "version": "{version}"\n}}\n', encoding="utf-8")
        (self.root / "tool.txt").write_text(version + extra, encoding="utf-8")
        mover.git(self.root, "add", "--all")
        mover.git(self.root, "commit", "-q", "-m", version)
        return mover.git(self.root, "rev-parse", "HEAD")

    def moved(self) -> tuple[int, str]:
        with contextlib.redirect_stdout(io.StringIO()):
            code = mover.move(self.root, "main", self.base, self.checked)
        return code, mover.git(self.root, "ls-remote", "origin", "refs/heads/main").split()[0]

    def test_a_branch_that_stood_still_moves_to_the_checked_commit(self) -> None:
        self.assertEqual(self.moved(), (0, self.checked))

    def test_the_refreshed_marker_does_not_stop_the_pin_and_the_checked_files_win(self) -> None:
        refreshed = self.commit("3" * 40, "1.0.0")
        mover.git(self.root, "push", "-q", "origin", f"{refreshed}:refs/heads/main")
        code, now = self.moved()
        self.assertEqual(code, 0)
        self.assertEqual(mover.git(self.root, "rev-parse", f"{now}^{{tree}}"), mover.git(self.root, "rev-parse", f"{self.checked}^{{tree}}"))
        self.assertEqual(mover.git(self.root, "rev-parse", f"{now}^1"), refreshed, "a fast-forward, nobody's commit is lost")

    def test_any_other_change_stops_the_pin(self) -> None:
        for version, extra in (("1.0.0", " and a repair"), ("1.0.9", "")):
            mover.git(self.root, "checkout", "-q", self.base)
            other = self.commit("3" * 40, version, extra)
            mover.git(self.root, "push", "-q", "--force", "origin", f"{other}:refs/heads/main")
            self.assertEqual(self.moved(), (1, other))


if __name__ == "__main__":
    unittest.main()
