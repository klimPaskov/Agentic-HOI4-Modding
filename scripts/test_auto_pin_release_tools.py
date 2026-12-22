from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

import auto_pin_release_tools as pin

ROOT = Path(__file__).resolve().parents[1]
FILES = (pin.PROVIDERS, pin.LIVE, pin.MANIFEST, "CHANGELOG.md", *pin.IMAGEGEN_DOCS, *pin.LIVE_DOCS)


class AutoPinReleaseTools(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for name in FILES:
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, self.root / name)

    def run_pin(self, version: str = "99.0.0", digest: str = "", **state: bool) -> None:
        """Both tools publish `version`, with files that hold their own name."""
        def fetch(url: str) -> bytes:
            if not url.startswith("https://api.github.com/"):
                return url.rsplit("/", 1)[1].encode()
            names = [f"hoi4-live-tools-{version}.zip"] + [f"hoi4-imagegen-v{version}-{triple}.{kind}" for triple in (
                "x86_64-pc-windows-msvc", "aarch64-apple-darwin", "x86_64-apple-darwin", "x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu") for kind in ("zip", "tar.gz")]
            assets = [{"name": name, "size": len(name), "browser_download_url": f"https://example.invalid/{name}",
                "digest": digest or "sha256:" + hashlib.sha256(name.encode()).hexdigest()} for name in names]
            return json.dumps({"tag_name": f"v{version}", "draft": False, "prerelease": False, "assets": assets, **state}).encode()

        with mock.patch.object(pin, "fetch", fetch):
            self.assertEqual(pin.main([], self.root), 0)

    def texts(self) -> dict[str, str]:
        return {name: (self.root / name).read_text(encoding="utf-8") for name in FILES}

    def test_a_new_release_reaches_every_place(self) -> None:
        self.run_pin()
        self.assertEqual(pin.value(self.root, pin.PROVIDERS, "IMAGEGEN_VERSION"), "99.0.0")
        self.assertEqual(pin.value(self.root, pin.LIVE, "RELEASE_VERSION"), "99.0.0")
        name = "hoi4-live-tools-99.0.0.zip"
        manifest = json.loads((self.root / pin.MANIFEST).read_text(encoding="utf-8"))
        workflow = next(item for item in manifest["components"] if item["id"] == "workflow.live_tools")
        parameters = next(rule for rule in workflow["validation"] if rule["id"] == "live.bootstrap")["parameters"]
        self.assertEqual((parameters["release_version"], parameters["release_size"], parameters["release_sha256"]),
            ("99.0.0", len(name), hashlib.sha256(name.encode()).hexdigest()))
        self.assertIn("Pin HOI4 Live Tools 99.0.0", self.texts()["CHANGELOG.md"])

    def test_an_older_or_the_same_release_changes_nothing(self) -> None:
        before = self.texts()
        self.run_pin("0.0.1")
        self.assertEqual(self.texts(), before)

    def test_a_prerelease_a_draft_and_a_wrong_checksum_are_refused(self) -> None:
        before = self.texts()
        for arguments in ({"prerelease": True}, {"draft": True}, {"digest": "sha256:" + "0" * 64}):
            with self.assertRaises(SystemExit):
                self.run_pin(**arguments)
            self.assertEqual(self.texts(), before, arguments)


if __name__ == "__main__":
    unittest.main()
