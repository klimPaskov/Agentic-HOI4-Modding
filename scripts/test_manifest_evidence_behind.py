"""The published manifest's evidence must not lag HEAD at a release (validate_published_manifests --release)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate_manifest_evidence as generator
import validate_published_manifests as validator


def git(root: Path, *arguments: str) -> str:
    return subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
        "-C", str(root), *arguments], check=True, capture_output=True, text=True).stdout.strip()


class EvidenceBehindTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix="meb_")
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        git(self.root, "init", "-q")
        (self.root / "tools").mkdir()
        (self.root / "tools" / "a.py").write_bytes(b"print('a')\n")
        (self.root / "tools" / "notes.md").write_bytes(b"not installed\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "one")
        self.revision = git(self.root, "rev-parse", "HEAD")
        component = {"id": "tools", "source": {"kind": "tree", "path": "tools", "include": ["*.py"]}}
        component["expected_files"] = generator.git_evidence_for(component, generator.git_snapshot(self.root, self.revision))
        self.manifest = {"generated_for_revision": self.revision, "components": [component]}

    def commit(self, name: str, text: bytes) -> str:
        (self.root / "tools" / name).write_bytes(text)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", name)
        return git(self.root, "rev-parse", "HEAD")

    def test_evidence_at_head_is_current(self):
        self.assertEqual(validator.evidence_behind(self.root, self.manifest, head=self.revision), [])

    def test_an_unrelated_later_commit_is_fine(self):
        head = self.commit("notes.md", b"still not installed\n")
        self.assertEqual(validator.evidence_behind(self.root, self.manifest, head=head), [])

    def test_a_new_included_file_is_behind(self):
        head = self.commit("b.py", b"print('b')\n")
        self.assertEqual(validator.evidence_behind(self.root, self.manifest, head=head), ["tools: tools/b.py added"])

    def test_a_changed_included_file_is_behind(self):
        head = self.commit("a.py", b"print('changed')\n")
        self.assertEqual(validator.evidence_behind(self.root, self.manifest, head=head), ["tools: tools/a.py changed"])


if __name__ == "__main__":
    unittest.main()
