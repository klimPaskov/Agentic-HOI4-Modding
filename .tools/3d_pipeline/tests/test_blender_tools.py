"""HOI4 Blender Tools: the 3D setup installs the pinned add-on, and check_unit_files uses it as a second reader.

Blender and the network are replaced by fakes. The real install was tried in Blender 5.1.2 and 5.2.2.
"""

from __future__ import annotations

import contextlib
import errno
import functools
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT))

import bootstrap_3d_workflow as bootstrap
import doctor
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
        self.enabled = False
        self.refusal = ""

    def blender(self, command: list[str], **_options: object) -> str:
        """A fake Blender: it installs the add-on, and answers whether it is switched on."""
        if "install-file" in command:
            self.starts.append(command)
            if self.blender_works:
                with zipfile.ZipFile(command[-1]) as archive:
                    archive.extractall(self.install_root)
                self.enabled = True
            return self.refusal
        if "addon_enable" in command[-1] and self.blender_works:
            self.enabled = True
        return f"{bootstrap.ADDON_ENABLED_MARK}{int(self.enabled)}\n{self.refusal}"

    def ensure(self) -> dict:
        data = package()
        pin = {"url": "https://github.com/x.zip", "version": "0.1.0", "sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
               "blender_minors": ["5.1", "5.2"]}

        with patch.dict(os.environ, {"BLENDER_USER_RESOURCES": str(self.root / "blender")}), patch.object(
            bootstrap, "download", side_effect=lambda _url, target, *_: target.write_bytes(data)
        ), patch.object(bootstrap, "run", side_effect=self.blender):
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

    def doctor_row(self) -> dict:
        report = doctor.Report()
        with patch.dict(os.environ, {"BLENDER_USER_RESOURCES": str(self.root / "blender")}), patch.object(
            doctor, "PIPELINE_ROOT", self.root / "pipeline"
        ), patch.object(bootstrap, "run", side_effect=self.blender):
            doctor.check_blender_tools(report, bootstrap, "5.2", Path("blender"))
        return report.rows[0]

    def test_the_setup_does_not_wait_for_free_ram_and_only_briefly_for_another_blender(self) -> None:
        heavy_job = bootstrap.load_heavy_job(PIPELINE_ROOT)
        now = [0.0]
        waits = functools.partial(heavy_job.hold, clock=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
                                  free_ram=lambda: heavy_job.GIB // 2, say=lambda _line: None, max_polls=1000)
        environment = {key: value for key, value in os.environ.items() if not key.startswith("HOI4_KIT_")}
        environment[heavy_job.LOCK_DIR_ENV] = str(self.root)
        with patch.dict(os.environ, environment, clear=True), patch.object(heavy_job, "hold", waits):
            with bootstrap.machine_turn(heavy_job):
                self.assertEqual(now[0], 0.0)
            other = heavy_job.FileLock(heavy_job.lock_path())
            self.assertTrue(other.try_acquire("a render"))
            self.addCleanup(other.release)
            with self.assertRaisesRegex(bootstrap.SetupError, "^Another 3D job of the kit is still using Blender"):
                with bootstrap.machine_turn(heavy_job):
                    self.fail("the lock is held")
        self.assertLessEqual(now[0], 5 * 60 + heavy_job.POLL_SECONDS)

    def test_the_first_line_of_a_failed_step_is_the_reason(self) -> None:
        script = "print('working'); print('error: no space for the package'); print('Blender quit'); raise SystemExit(1)"
        with self.assertRaises(bootstrap.SetupError) as caught:
            bootstrap.run([sys.executable, "-c", script], doing="install the packages")
        self.assertEqual(str(caught.exception).splitlines()[0], "Could not install the packages: error: no space for the package")
        self.blender_works, self.refusal = False, "ERROR Error extracting archive: bad file\nBlender quit\n"
        with self.assertRaises(bootstrap.SetupError) as caught:
            self.ensure()
        self.assertEqual(str(caught.exception), "Blender 5.2.3 did not install HOI4 Blender Tools: ERROR Error extracting archive: bad file. "
                                                "Close Blender if it is open, then run the 3D setup again.")

    def test_every_machine_fault_ends_as_one_plain_line(self) -> None:
        cases = [
            (OSError(errno.ENOSPC, "No space left on device", "x"), "The disk is full."),
            (PermissionError(errno.EACCES, "Access is denied", "x"), "A file is in use or access to it was refused."),
            (subprocess.TimeoutExpired(["blender.exe"], 300), "blender.exe did not finish within 5 minutes"),
            (OSError(errno.EIO, "Input/output error"), "The computer refused a file step"),
        ]
        for fault, words in cases:
            printed = io.StringIO()
            with patch.object(bootstrap, "check_meshy_setup", side_effect=fault), patch.object(sys, "argv", ["bootstrap"]), \
                    contextlib.redirect_stderr(printed):
                self.assertEqual(bootstrap.main(), 2)
            self.assertEqual(len(printed.getvalue().splitlines()), 1)
            self.assertIn(f"3D workflow setup blocked: {words}", printed.getvalue())
        with patch.object(bootstrap, "check_meshy_setup", side_effect=TypeError("bug")), patch.object(sys, "argv", ["bootstrap"]):
            self.assertRaises(TypeError, bootstrap.main)

    def test_an_add_on_that_is_off_is_switched_on_again(self) -> None:
        self.ensure()
        self.enabled = False  # an open Blender wrote its old preferences over ours
        self.assertEqual((self.doctor_row()["status"], self.doctor_row()["detail"]), ("FAIL", "installed but switched off in Blender"))
        self.ensure()
        self.assertTrue(self.enabled)
        self.assertEqual(len(self.starts), 1)

    def test_a_reader_that_fails_warns_once_and_a_damaged_copy_does_not_pass(self) -> None:
        self.ensure()
        self.assertEqual(self.doctor_row()["status"], "PASS")
        (self.install_root / "cli.py").write_text("raise RuntimeError('half a file')", encoding="utf-8")
        row = self.doctor_row()
        self.assertEqual(row["status"], "FAIL")
        self.assertIn("cli.py is missing or changed", row["detail"])
        found: list[tuple] = []
        meshes = [(self.root / "good.mesh", None), (self.root / "other.mesh", None)]
        with patch.object(blender_tools, "installed", return_value=self.install_root):
            self.assertIsNone(blender_tools.second_reading(meshes, lambda *finding: found.append(finding)))
            (self.install_root / "blender_manifest.toml").write_text('version = "0.2.0"\n', encoding="utf-8")
            blender_tools.second_reading(meshes, lambda *finding: found.append(finding))
        self.assertEqual([severity for _, severity, _, _ in found], ["warning", "warning"])
        self.assertIn("half a file", found[0][3])
        self.assertIn("Run bootstrap_3d_workflow.py again", found[0][3])
        self.assertIn("Reinstall HOI4 Blender Tools in Blender", found[1][3])
        self.assertIn("damaged", self.doctor_row()["detail"])

    def test_without_the_add_on_nothing_is_reported(self) -> None:
        (self.root / "config").mkdir()
        self.assertIsNone(blender_tools.installed(self.root))
        (self.root / "config/runtime.json").write_text(json.dumps({"hoi4_blender_tools": {"install_root": "gone"}}), encoding="utf-8")
        self.assertIsNone(blender_tools.installed(self.root))


if __name__ == "__main__":
    unittest.main()
