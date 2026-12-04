"""The public install path: pinned Blender and uv per platform, checksum-verified downloads, safe unpacking, the macOS and Linux
discovery and wrapper, and the doctor's plain report."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT))

import bootstrap_3d_workflow as bootstrap  # noqa: E402
import doctor  # noqa: E402


class PinnedRuntimes(unittest.TestCase):
    def test_every_pinned_file_has_a_full_sha256(self) -> None:
        lock = json.loads((PIPELINE_ROOT / "config/dependencies.lock.json").read_text(encoding="utf-8"))
        for section in (lock["compatibility"]["blender"]["portable"], lock["compatibility"]["uv"]):
            self.assertRegex(section["version"], r"^\d+\.\d+\.\d+$")
            for _key, entry in section["files"].items():
                with self.subTest(file=entry["name"]):
                    self.assertRegex(entry["sha256"], r"^[0-9a-f]{64}$")
                    if section is lock["compatibility"]["blender"]["portable"]:
                        self.assertIn(section["version"], entry["name"])
        blender_files = lock["compatibility"]["blender"]["portable"]["files"]
        for key in ("windows-x64", "linux-x64", "macos-arm64"):
            self.assertIn(key, blender_files)
            self.assertGreater(blender_files[key]["size"], 100_000_000)

    def test_a_machine_without_a_pinned_build_gets_a_plain_refusal(self) -> None:
        with patch.object(bootstrap, "platform_key", return_value="linux-riscv64"):
            with self.assertRaisesRegex(bootstrap.SetupError, "no pinned blender build for this machine"):
                bootstrap.pinned_runtime(PIPELINE_ROOT, "blender")

    def test_platform_keys(self) -> None:
        cases = {("AMD64", True, False): "windows-x64", ("x86_64", False, False): "linux-x64", ("arm64", False, True): "macos-arm64"}
        for (machine, windows, macos), expected in cases.items():
            with self.subTest(expected=expected), patch("platform.machine", return_value=machine), patch.object(
                bootstrap, "WINDOWS", windows
            ), patch.object(bootstrap, "MACOS", macos), patch.object(bootstrap.sys, "platform", "linux" if not (windows or macos) else sys.platform):
                self.assertEqual(bootstrap.platform_key(), expected)


class VerifiedDownloads(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def fake_download(self, payload: bytes):
        def write(url: str, destination: Path, *_args: object) -> None:
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(payload)

        return write

    def test_a_file_with_the_wrong_hash_is_deleted_and_refused(self) -> None:
        target = self.root / "blender.zip"
        with patch.object(bootstrap, "download", side_effect=self.fake_download(b"tampered")):
            with self.assertRaisesRegex(bootstrap.SetupError, "SHA-256"):
                bootstrap.download_verified("https://download.blender.org/x.zip", target, "0" * 64, bootstrap.BLENDER_DOWNLOAD_HOSTS)
        self.assertFalse(target.exists())

    def test_a_cached_good_file_is_not_downloaded_again(self) -> None:
        payload = b"good bytes"
        target = self.root / "uv.zip"
        target.write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        with patch.object(bootstrap, "download") as fetched:
            bootstrap.download_verified("https://github.com/x.zip", target, digest, bootstrap.GITHUB_DOWNLOAD_HOSTS, len(payload))
        fetched.assert_not_called()

    def test_downloads_stay_on_their_reviewed_hosts(self) -> None:
        with self.assertRaises(bootstrap.SetupError):
            bootstrap.download("https://example.com/blender.zip", self.root / "x", bootstrap.BLENDER_DOWNLOAD_HOSTS)


class SafeUnpacking(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_a_zip_entry_outside_its_folder_is_refused(self) -> None:
        archive = self.root / "bad.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("../escape.txt", "x")
        with self.assertRaisesRegex(bootstrap.SetupError, "outside its folder"):
            bootstrap.extract_runtime_archive(archive, self.root / "out")
        self.assertFalse((self.root / "escape.txt").exists())

    def test_a_tar_link_outside_its_folder_is_refused(self) -> None:
        archive = self.root / "bad.tar.gz"
        with tarfile.open(archive, "w:gz") as bundle:
            link = tarfile.TarInfo("blender/evil")
            link.type = tarfile.SYMTYPE
            link.linkname = "../../../etc/passwd"
            bundle.addfile(link)
        with self.assertRaisesRegex(bootstrap.SetupError, "outside its folder"):
            bootstrap.extract_runtime_archive(archive, self.root / "out")

    def test_a_good_tar_unpacks(self) -> None:
        archive = self.root / "uv.tar.gz"
        with tarfile.open(archive, "w:gz") as bundle:
            data = b"#!/bin/sh\n"
            info = tarfile.TarInfo("uv-x86_64-unknown-linux-gnu/uv")
            info.size = len(data)
            bundle.addfile(info, io.BytesIO(data))
        bootstrap.extract_runtime_archive(archive, self.root / "out")
        self.assertTrue((self.root / "out/uv-x86_64-unknown-linux-gnu/uv").is_file())


class PosixRoutes(unittest.TestCase):
    def test_the_wrapper_and_route_follow_the_platform(self) -> None:
        wrapper = PIPELINE_ROOT / "wrappers/run_blender_hoi4_adapter.sh"
        self.assertTrue(wrapper.is_file())
        self.assertTrue(wrapper.read_bytes().startswith(b"#!/bin/sh\n"))
        self.assertNotIn(b"\r", wrapper.read_bytes())
        self.assertIn(b"run --locked", wrapper.read_bytes())
        self.assertIn(b"run --locked", (PIPELINE_ROOT / "wrappers/run_blender_hoi4_adapter.cmd").read_bytes())
        self.assertTrue((PIPELINE_ROOT / "adapter/uv.lock").is_file())
        if os.name == "nt":
            self.assertEqual(bootstrap.adapter_command(Path("w.cmd"))[:4], ["cmd.exe", "/d", "/c", "call"])
        else:
            self.assertEqual(bootstrap.adapter_command(Path("w.sh")), ["/bin/sh", "w.sh"])

    def test_macos_app_bundles_and_the_kit_copy_are_found(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            bundle = home / "Applications/Blender 5.2.3.app/Contents/MacOS/Blender"
            bundle.parent.mkdir(parents=True)
            bundle.write_text("")
            with patch.object(bootstrap, "MACOS", True), patch.object(bootstrap.Path, "home", return_value=home), patch.object(
                bootstrap.shutil, "which", return_value=None
            ):
                self.assertIn(bundle, bootstrap.posix_blender_candidates())

    def test_linux_user_folders(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            with patch.object(bootstrap, "WINDOWS", False), patch.object(bootstrap, "MACOS", False), patch.object(
                bootstrap.Path, "home", return_value=home
            ), patch.dict(os.environ, {"XDG_DATA_HOME": "", "XDG_CONFIG_HOME": "", "BLENDER_USER_RESOURCES": ""}):
                os.environ.pop("XDG_DATA_HOME")
                os.environ.pop("XDG_CONFIG_HOME")
                os.environ.pop("BLENDER_USER_RESOURCES")
                self.assertEqual(bootstrap.user_data_root(), home / ".local/share/hoi4-kit")
                self.assertEqual(bootstrap.blender_user_resources("5.2"), home / ".config/blender/5.2")
                self.assertEqual(bootstrap.default_game_root(), home / ".local/share/Steam/steamapps/common/Hearts of Iron IV")
                kit_copy = home / ".local/share/hoi4-kit/blender-5.2.3/blender-5.2.3-linux-x64/blender"
                kit_copy.parent.mkdir(parents=True)
                kit_copy.write_text("")
                with patch.object(bootstrap.shutil, "which", return_value=None):
                    self.assertIn(kit_copy, bootstrap.posix_blender_candidates())

    def test_uv_exe_wins_and_a_missing_one_is_named(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            uv = Path(temp) / "uv"
            uv.write_text("")
            with patch.dict(os.environ, {"UV_EXE": str(uv)}):
                self.assertEqual(bootstrap.ensure_uv(), uv.resolve())
            with patch.dict(os.environ, {"UV_EXE": str(Path(temp) / "gone")}):
                with self.assertRaisesRegex(bootstrap.SetupError, "does not exist"):
                    bootstrap.ensure_uv()


class SetupRunsAPrivateCopy(unittest.TestCase):
    """HOI4 Mod Setup copies the bootstrap to a private folder and runs it with `python -I --project-root <mod>`."""

    def run_copy(self, *args: str):
        import subprocess

        with tempfile.TemporaryDirectory() as temp:
            copy = Path(temp) / "bootstrap_3d_workflow.py"
            copy.write_bytes((PIPELINE_ROOT / "bootstrap_3d_workflow.py").read_bytes())
            return subprocess.run([sys.executable, "-I", str(copy), *args], capture_output=True, text=True, timeout=120)

    def test_the_copy_loads_the_project_pipeline(self) -> None:
        result = self.run_copy("--project-root", str(PIPELINE_ROOT.parents[1]), "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--with-blender-lab", result.stdout)

    def test_a_project_without_the_pipeline_gets_a_plain_refusal(self) -> None:
        with tempfile.TemporaryDirectory() as empty:
            result = self.run_copy("--project-root", empty, "--without-meshy")
        self.assertEqual(result.returncode, 2)
        self.assertIn("3D workflow setup blocked", result.stderr)
        self.assertNotIn("Traceback", result.stderr)


class CodexConfig(unittest.TestCase):
    def test_other_servers_inline_tables_parse(self) -> None:
        text = (
            '[mcp_servers.hoi4_agent_tools]\ncommand = "node"\nenv = { A = "1", B = "all" }\n\n'
            '[mcp_servers.blender_hoi4]\nenabled = true\nargs = ["x"]\nstartup_timeout_sec = 120.0\n'
        )
        routes = bootstrap.parse_reviewed_mcp_routes(text)
        self.assertEqual(routes["hoi4_agent_tools"]["env"], {"A": "1", "B": "all"})
        self.assertEqual(routes["blender_hoi4"]["args"], ["x"])

    def test_a_plain_run_writes_no_mcp_config_and_registers_nothing(self) -> None:
        args = bootstrap.build_parser().parse_args([])
        self.assertFalse(args.write_mcp_config)
        self.assertFalse(args.register_claude)


class TripoRoutes(unittest.TestCase):
    """Three ways reach Tripo: the user's Chrome, the website by hand, or the API with the user's key."""

    def setUp(self) -> None:
        sys.path.insert(0, str(PIPELINE_ROOT / "tripo"))
        import access_route

        self.route = access_route

    def test_by_hand_is_always_ready_and_a_missing_key_gives_setup_steps(self) -> None:
        with patch.object(self.route, "chrome_executable", return_value=None):
            result = self.route.detect(environ={})
        self.assertEqual(result["chosen"], "by_hand")
        self.assertFalse(result["routes"]["api"]["ready"])
        self.assertIn("TRIPO_API_KEY", result["routes"]["api"]["setup"])
        self.assertIn("Claude in Chrome", result["routes"]["chrome"]["setup"])
        self.assertIn("fully supported", result["meshy"])

    def test_a_key_is_found_but_never_printed_and_the_api_is_offered_not_picked(self) -> None:
        with patch.object(self.route, "chrome_executable", return_value=Path("chrome")), patch.object(
            self.route, "probe_api_key", side_effect=AssertionError("no network without --probe-api")
        ):
            result = self.route.detect(environ={"TRIPO_API_KEY": "tsk_secret_value"})
        self.assertNotIn("tsk_secret_value", json.dumps(result))
        self.assertTrue(result["routes"]["api"]["ready"])
        self.assertIn("Not recommended", result["routes"]["api"]["detail"])
        self.assertEqual(result["chosen"], "chrome")

    def test_the_api_route_is_chosen_only_when_the_user_names_it(self) -> None:
        with patch.object(self.route, "chrome_executable", return_value=None):
            result = self.route.detect(environ={"TRIPO_API_KEY": "k", "HOI4_TRIPO_ROUTE": "api"})
        self.assertEqual(result["chosen"], "api")

    def test_the_user_can_choose_a_ready_route(self) -> None:
        with patch.object(self.route, "chrome_executable", return_value=Path("chrome")):
            result = self.route.detect(environ={"HOI4_TRIPO_ROUTE": "by_hand"})
        self.assertEqual(result["chosen"], "by_hand")


class MotionLibraryStep(unittest.TestCase):
    def test_the_flag_is_off_unless_asked_for(self) -> None:
        self.assertFalse(bootstrap.build_parser().parse_args([]).motion_library)
        self.assertTrue(bootstrap.build_parser().parse_args(["--motion-library"]).motion_library)

    def test_fetch_loads_with_the_standard_library_only(self) -> None:
        code = "import sys; sys.modules['numpy'] = None; import runpy; sys.argv=['m','--help']; runpy.run_path(r'%s', run_name='__main__')"
        tool = PIPELINE_ROOT / "tripo" / "motion_library.py"
        done = subprocess.run([sys.executable, "-B", "-c", code % tool], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_failed_fetch_stops_the_setup_with_the_reason(self) -> None:
        failed = subprocess.CompletedProcess([], 2, "motion library: fetch failed: no network", "")
        with patch.object(bootstrap.subprocess, "run", return_value=failed), self.assertRaises(bootstrap.SetupError) as raised:
            bootstrap.fetch_motion_library(PIPELINE_ROOT)
        self.assertIn("no network", str(raised.exception))


class Doctor(unittest.TestCase):
    def test_it_reports_with_none_of_the_packages_installed(self) -> None:
        code = (
            "import sys, runpy\n"
            "for name in ('numpy', 'PIL', 'scipy'):\n    sys.modules[name] = None\n"
            "sys.argv = ['doctor.py', '--json']\n"
            f"sys.path.insert(0, {str(PIPELINE_ROOT)!r})\n"
            f"runpy.run_path({str(PIPELINE_ROOT / 'doctor.py')!r}, run_name='__main__')\n"
        )
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=300)
        self.assertIn(done.returncode, (0, 1), done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        rows = {row["check"]: row for row in json.loads(done.stdout)["checks"]}
        self.assertEqual(rows["python packages"]["status"], "FAIL")
        self.assertTrue(rows["python packages"]["fix"])
        self.assertIn("free disk", rows)

    def test_a_failure_prints_its_fix_and_exits_one(self) -> None:
        report = doctor.Report()
        report.add("PASS", "python", "Python 3.13")
        report.add("FAIL", "blender", "none found", "Run the setup.")
        out = io.StringIO()
        with patch("sys.stdout", out):
            code = doctor.main([], checks=lambda: report)
        self.assertEqual(code, 1)
        self.assertIn("fix: Run the setup.", out.getvalue())
        self.assertIn("Not ready", out.getvalue())

    def test_json_output(self) -> None:
        report = doctor.Report()
        report.add("PASS", "python", "ok")
        out = io.StringIO()
        with patch("sys.stdout", out):
            self.assertEqual(doctor.main(["--json"], checks=lambda: report), 0)
        self.assertTrue(json.loads(out.getvalue())["ok"])

    def test_host_package_lock_pins_every_package_with_hashes(self) -> None:
        text = (PIPELINE_ROOT / "requirements.lock").read_text(encoding="utf-8")
        for package in ("numpy==", "pillow==", "scipy=="):
            self.assertIn(package, text.lower())
        self.assertIn("--hash=sha256:", text)


if __name__ == "__main__":
    unittest.main()
