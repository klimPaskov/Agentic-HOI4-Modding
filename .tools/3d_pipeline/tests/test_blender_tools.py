"""HOI4 Blender Tools: the 3D setup installs the pinned add-on, and check_unit_files uses it as a second reader.

Blender and the network are replaced by fakes. The real install was tried in Blender 5.1.2 and 5.2.2.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT))

import bootstrap_3d_workflow as bootstrap
from lib import blender_tools

CLI = """import json, sys
from pathlib import Path
broken = "broken" in Path(sys.argv[2]).name
print(json.dumps({"issues": [{"severity": "error", "code": "WEIGHTS", "where": "body", "message": "Invalid skin row"}] if broken else
                  [{"severity": "warning", "code": "TEXTURE", "message": "unresolved"}]}))
"""


def package(version: str = "0.1.0") -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("__init__.py", "")
        archive.writestr("cli.py", CLI)
        archive.writestr("blender_manifest.toml", f'id = "hoi4_blender_tools"\nversion = "{version}"\n')
    return data.getvalue()


class BlenderToolsTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.install_root = self.root / "blender/extensions/user_default/hoi4_blender_tools"
        self.starts: list[list[str]] = []
        self.blender_works = True

    def ensure(self) -> dict:
        data = package()
        pin = {"url": "https://github.com/x.zip", "version": "0.1.0", "sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
               "blender_minors": ["5.1", "5.2"]}

        def blender(command: list[str]) -> str:
            self.starts.append(command)
            if self.blender_works:
                with zipfile.ZipFile(command[-1]) as archive:
                    archive.extractall(self.install_root)
            return ""

        with patch.dict(os.environ, {"BLENDER_USER_RESOURCES": str(self.root / "blender")}), patch.object(
            bootstrap, "download", side_effect=lambda _url, target, *_: target.write_bytes(data)
        ), patch.object(bootstrap, "run", side_effect=blender):
            return bootstrap.ensure_blender_tools(self.root / "pipeline", Path("blender"), "5.2.3", pin)

    def test_the_lock_pins_one_release_for_every_supported_blender(self) -> None:
        pin = bootstrap.resolve_blender_tools()
        self.assertIn(f"/v{pin['version']}/", pin["url"])
        self.assertRegex(pin["sha256"], "^[0-9a-f]{64}$")

    def test_it_is_installed_once_without_a_window_and_repaired_when_damaged(self) -> None:
        self.assertEqual(self.ensure()["version"], "0.1.0")
        self.assertIn("--background", self.starts[0])
        self.ensure()
        self.assertEqual(len(self.starts), 1)
        (self.install_root / "cli.py").write_text("changed", encoding="utf-8")
        self.ensure()
        self.assertEqual(((self.install_root / "cli.py").read_text(encoding="utf-8"), len(self.starts)), (CLI, 2))

    def test_a_newer_version_of_the_user_stays(self) -> None:
        self.ensure()
        (self.install_root / "blender_manifest.toml").write_text('version = "0.2.0"\n', encoding="utf-8")
        self.assertEqual((self.ensure()["version"], len(self.starts)), ("0.2.0", 1))

    def test_an_install_that_blender_did_not_do_is_an_error(self) -> None:
        self.blender_works = False
        with self.assertRaisesRegex(bootstrap.SetupError, "did not install HOI4 Blender Tools"):
            self.ensure()

    def test_the_second_reader_reports_a_broken_mesh_once_and_nothing_for_good_files(self) -> None:
        install_root = Path(self.ensure()["install_root"])
        found: list[tuple] = []
        good, broken = self.root / "good.mesh", self.root / "broken.mesh"
        with patch.object(blender_tools, "installed", return_value=install_root):
            blender_tools.second_reading(
                [(good, None), (broken, None), (self.root / "good_idle.anim", good), (self.root / "broken_idle.anim", broken)],
                lambda *finding: found.append(finding))
        self.assertEqual([(rule, severity, path.name) for rule, severity, path, _ in found], [("UNIT-SECOND-READER", "error", "broken.mesh")])
        self.assertIn("WEIGHTS", found[0][3])

    def test_without_the_add_on_nothing_is_reported(self) -> None:
        (self.root / "config").mkdir()
        self.assertIsNone(blender_tools.installed(self.root))
        (self.root / "config/runtime.json").write_text(json.dumps({"hoi4_blender_tools": {"install_root": "gone"}}), encoding="utf-8")
        self.assertIsNone(blender_tools.installed(self.root))


if __name__ == "__main__":
    unittest.main()
