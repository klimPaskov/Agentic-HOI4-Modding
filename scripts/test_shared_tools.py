"""The shared tool copies match the hashes recorded from their upstream (scripts/shared_tools.json)."""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import check_shared_tools


class SharedTools(unittest.TestCase):
    def test_copies_match_the_lock(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = check_shared_tools.main([])
        self.assertEqual(status, 0, output.getvalue())

    def test_upstream_mode_only_touches_the_chosen_repository(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "mod").mkdir()
            (base / "hf").mkdir()
            (base / "pkg").mkdir()
            (base / "mod" / "a.txt").write_text("mod new\n", encoding="utf-8")
            (base / "hf" / "b.txt").write_text("hf new\n", encoding="utf-8")
            (base / "pkg" / "a.txt").write_text("a old\n", encoding="utf-8")
            (base / "pkg" / "b.txt").write_text("b old\n", encoding="utf-8")
            lock = base / "lock.json"
            files = {
                "a.txt": {"sha256": check_shared_tools.normalised_sha256(base / "pkg" / "a.txt"), "upstream": "a.txt"},
                "b.txt": {"sha256": check_shared_tools.normalised_sha256(base / "pkg" / "b.txt"), "upstream": "b.txt",
                          "repository": "owner/other"},
            }
            lock.write_text(json.dumps({"files": files}), encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                status = check_shared_tools.main(["--upstream", str(base / "hf"), "--repository", "owner/other"],
                                                 lock_path=lock, root=base / "pkg")
            self.assertEqual(status, 1, output.getvalue())
            self.assertIn("b.txt", output.getvalue())
            self.assertNotIn("DRIFT: a.txt", output.getvalue())
            with contextlib.redirect_stdout(io.StringIO()):
                status = check_shared_tools.main(["--upstream", str(base / "mod"), "--write"], lock_path=lock, root=base / "pkg")
            self.assertEqual(status, 0)
            self.assertEqual((base / "pkg" / "a.txt").read_text(encoding="utf-8"), "mod new\n")
            self.assertEqual((base / "pkg" / "b.txt").read_text(encoding="utf-8"), "b old\n")


if __name__ == "__main__":
    unittest.main()
