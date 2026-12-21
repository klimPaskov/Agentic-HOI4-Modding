"""Guards of the automatic HOI4 Agent Tools pin. No test calls npm or GitHub."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auto_pin_agent_tools as auto  # noqa: E402


class AutoPinGuards(unittest.TestCase):
    def test_a_prerelease_is_never_pinned(self) -> None:
        for version in ("4.24.0-beta.1", "4.24", "v4.24.0", "4.24.0rc1"):
            with self.subTest(version=version), self.assertRaises(SystemExit):
                auto.version_key(version)

    def test_an_older_or_equal_version_is_skipped_before_any_download(self) -> None:
        with mock.patch.object(auto, "load_bootstrap", return_value=types.SimpleNamespace(PACKAGE_VERSION="4.23.0")), \
                mock.patch.object(auto, "fetch", side_effect=AssertionError("no download")):
            for version in ("4.23.0", "4.22.9", "3.99.99"):
                with self.subTest(version=version):
                    self.assertTrue(auto.resolve(version, "")["skip"])

    def test_a_tarball_that_differs_from_its_release_identity_is_refused(self) -> None:
        identity = {"package": "hoi4-agent-tools", "version": "4.24.0", "tag": "v4.24.0",
                    "filename": "hoi4-agent-tools-4.24.0.tgz", "sha256": "0" * 64, "sha512": "0" * 128}
        tarball_url = "https://registry.npmjs.org/hoi4-agent-tools/-/hoi4-agent-tools-4.24.0.tgz"
        answers = {
            "https://registry.npmjs.org/hoi4-agent-tools/4.24.0": json.dumps(
                {"name": "hoi4-agent-tools", "version": "4.24.0", "dist": {"integrity": "sha512-x", "tarball": tarball_url}}).encode(),
            "https://api.github.com/repos/hoops-mccann-dev/hoi4-agent-tools/releases/tags/v4.24.0": b'{"draft": false, "prerelease": false}',
            "https://github.com/hoops-mccann-dev/hoi4-agent-tools/releases/download/v4.24.0/release-identity.json": json.dumps(identity).encode(),
        }

        def fake_fetch(url: str, limit: int = 0, token: str = "") -> bytes:
            return answers.get(url, b"tarball bytes")

        with mock.patch.object(auto, "load_bootstrap", return_value=types.SimpleNamespace(PACKAGE_VERSION="4.23.0")), \
                mock.patch.object(auto, "fetch", side_effect=fake_fetch), self.assertRaises(SystemExit):
            auto.resolve("4.24.0", "")

    def test_a_prerelease_github_release_is_refused(self) -> None:
        tarball_url = "https://registry.npmjs.org/hoi4-agent-tools/-/hoi4-agent-tools-4.24.0.tgz"
        answers = {
            "https://registry.npmjs.org/hoi4-agent-tools/4.24.0": json.dumps(
                {"name": "hoi4-agent-tools", "version": "4.24.0", "dist": {"integrity": "sha512-x", "tarball": tarball_url}}).encode(),
            "https://api.github.com/repos/hoops-mccann-dev/hoi4-agent-tools/releases/tags/v4.24.0": b'{"draft": false, "prerelease": true}',
        }
        with mock.patch.object(auto, "load_bootstrap", return_value=types.SimpleNamespace(PACKAGE_VERSION="4.23.0")), \
                mock.patch.object(auto, "fetch", side_effect=lambda url, limit=0, token="": answers[url]), \
                self.assertRaises(SystemExit):
            auto.resolve("4.24.0", "")

    def test_apply_refuses_platforms_that_disagree_and_writes_nothing(self) -> None:
        base = {"package_name": "hoi4-agent-tools", "package_version": "4.24.0", "package_integrity": "sha512-a",
                "package_tree_sha256": "1" * 64, "package_file_count": 1, "runtime_entry": "dist/bin/stdio.js",
                "runtime_entry_sha256": "2" * 64, "runtime_entry_size": 1, "required_tools": [], "package_symlinks": {}}
        with tempfile.TemporaryDirectory() as folder:
            for platform, entry in (("linux", "2"), ("macos", "2"), ("windows", "3")):
                Path(folder, f"{platform}.json").write_text(
                    json.dumps(dict(base, platform=platform, runtime_entry_sha256=entry * 64)), encoding="utf-8")
            with mock.patch.object(auto.pin, "repin", side_effect=AssertionError("nothing is written")), \
                    self.assertRaises(SystemExit):
                auto.apply(Path(folder), "4.24.0")


if __name__ == "__main__":
    unittest.main()
