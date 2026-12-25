from __future__ import annotations

import importlib.util
import importlib.machinery
import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock


SCRIPT = Path(__file__).parents[1] / ".tools/3d_pipeline/bootstrap_3d_workflow.py"
SPEC = importlib.util.spec_from_file_location("three_d_bootstrap", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
BOOTSTRAP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BOOTSTRAP)


class AdapterSourceClosureTests(unittest.TestCase):
    def test_real_adapter_has_complete_source_closure(self) -> None:
        adapter = SCRIPT.parent / "adapter"
        hashes = BOOTSTRAP.adapter_source_hashes(adapter)
        self.assertEqual(set(hashes), {path.name for path in adapter.glob("*.py")})
        self.assertIn("identity_leaf_alias.py", hashes)

    def test_python39_stdlib_fallback_preserves_source_closure(self) -> None:
        with mock.patch.object(BOOTSTRAP.sys, "stdlib_module_names", None, create=True):
            self.test_real_adapter_has_complete_source_closure()
            self.test_missing_local_import_is_rejected()

    def test_missing_local_import_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            adapter = Path(temporary)
            (adapter / "worker.py").write_text("from missing_repair import repair\n", encoding="utf-8")
            with self.assertRaisesRegex(BOOTSTRAP.SetupError, "missing_repair"):
                BOOTSTRAP.adapter_source_hashes(adapter)

    def test_python39_fallback_finds_stdlib_extensions_without_site_packages(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            stdlib = root / "stdlib"
            dynamic = root / "extensions"
            adapter = root / "adapter"
            for directory in (stdlib, dynamic, adapter):
                directory.mkdir()
            (dynamic / ("_reviewed_extension" + importlib.machinery.EXTENSION_SUFFIXES[0])).write_bytes(b"")
            third_party = stdlib / "site-packages"
            third_party.mkdir()
            (third_party / "unreviewed_dependency.py").write_text("", encoding="utf-8")
            worker = adapter / "worker.py"
            with mock.patch.object(BOOTSTRAP.sys, "stdlib_module_names", None, create=True), \
                mock.patch.object(BOOTSTRAP.sysconfig, "get_path", return_value=str(stdlib)), \
                mock.patch.object(BOOTSTRAP.sysconfig, "get_config_var", return_value=str(dynamic)):
                worker.write_text("import _reviewed_extension\n", encoding="utf-8")
                self.assertEqual(set(BOOTSTRAP.adapter_source_hashes(adapter)), {"worker.py"})
                worker.write_text("import unreviewed_dependency\n", encoding="utf-8")
                with self.assertRaisesRegex(BOOTSTRAP.SetupError, "unreviewed_dependency"):
                    BOOTSTRAP.adapter_source_hashes(adapter)

    def test_source_changes_are_bound_by_hash(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            adapter = Path(temporary)
            worker = adapter / "worker.py"
            worker.write_text("import math\n", encoding="utf-8")
            before = BOOTSTRAP.adapter_source_hashes(adapter)
            worker.write_text("import math\nvalue = 1\n", encoding="utf-8")
            self.assertNotEqual(before, BOOTSTRAP.adapter_source_hashes(adapter))


class ReviewedConfigTests(unittest.TestCase):
    def test_materialized_routes_pass_reviewed_config_verification(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "project"
            root.mkdir()
            launcher = Path(temporary) / "installed/trusted-setup.exe"
            launcher.parent.mkdir()
            launcher.write_bytes(b"app")
            config = BOOTSTRAP.materialize_config(root, launcher)

            self.assertEqual(BOOTSTRAP.verify_reviewed_config(root), config)

    def test_changed_reviewed_route_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "project"
            root.mkdir()
            launcher = Path(temporary) / "installed/trusted-setup.exe"
            launcher.parent.mkdir()
            launcher.write_bytes(b"app")
            config = BOOTSTRAP.materialize_config(root, launcher)
            config.write_text(
                config.read_text(encoding="utf-8").replace(
                    f"command = {BOOTSTRAP.json.dumps(str(launcher.resolve()))}",
                    'command = "unreviewed.exe"',
                    1,
                ),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(BOOTSTRAP.SetupError, "app-owned"):
                BOOTSTRAP.verify_reviewed_config(root)

    def test_only_meshy_route_receives_the_meshy_credential(self) -> None:
        self.assertEqual(BOOTSTRAP.THREE_D_MCP_ROUTES["meshy"]["env_vars"], ["MESHY_API_KEY"])
        self.assertEqual(BOOTSTRAP.THREE_D_MCP_ROUTES["blender_hoi4"]["env_vars"], [])
        self.assertEqual(BOOTSTRAP.THREE_D_MCP_ROUTES["blender_lab"]["env_vars"], [])


class CredentialBoundaryTests(unittest.TestCase):
    def test_meshy_key_is_removed_before_dependency_children_can_inherit_it(self) -> None:
        with mock.patch.dict(os.environ, {"MESHY_API_KEY": "msy_test_value"}, clear=False):
            self.assertEqual(BOOTSTRAP.require_meshy_key(), "msy_test_value")
            self.assertNotIn("MESHY_API_KEY", os.environ)

    def test_meshy_verification_uses_the_bounded_authenticated_endpoint(self) -> None:
        with mock.patch.object(BOOTSTRAP, "fetch_json", return_value={"balance": 1.25}) as fetch:
            BOOTSTRAP.verify_meshy_key("msy_test_value")
        fetch.assert_called_once_with(
            BOOTSTRAP.MESHY_BALANCE_API,
            allowed_hosts=BOOTSTRAP.MESHY_API_HOSTS,
            max_bytes=BOOTSTRAP.MAX_MESHY_RESPONSE_BYTES,
            headers={"Authorization": "Bearer msy_test_value"},
        )

    def test_dependency_child_environment_never_contains_meshy_key(self) -> None:
        completed = mock.Mock(returncode=0, stdout="ok")
        with mock.patch.dict(os.environ, {"MESHY_API_KEY": "msy_test_value"}, clear=False), \
            mock.patch.object(BOOTSTRAP.subprocess, "run", return_value=completed) as run:
            self.assertEqual(BOOTSTRAP.run(["C:/approved/tool.exe"]), "ok")
        self.assertNotIn("MESHY_API_KEY", run.call_args.kwargs["env"])

    def test_provider_rejection_stops_before_project_writes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "project"
            with mock.patch.dict(os.environ, {"MESHY_API_KEY": "msy_invalid"}, clear=False), mock.patch.object(
                BOOTSTRAP, "verify_meshy_key", side_effect=BOOTSTRAP.SetupError("rejected")
            ), mock.patch.object(
                BOOTSTRAP.sys, "argv", [str(SCRIPT), "--project-root", str(root), "--quiet"]
            ):
                self.assertEqual(BOOTSTRAP.main(), 2)
            self.assertFalse(root.exists())


class BlenderOnlyBootstrapTests(unittest.TestCase):
    """The Tripo route needs the Blender stage only: no Meshy key, balance check, Node or Meshy runtime."""

    STEPS = (
        "find_blender", "ensure_uv", "verify_generation_profiles", "resolve_blender_mcp", "ensure_blender_mcp",
        "resolve_io_pdx_mesh", "materialize_hoi4_adapter", "resolve_blender_bridge_settings",
        "ensure_blender_mcp_addon", "ensure_blender_bridge", "register_claude_routes", "ensure_motion_library", "ensure_host_packages",
    )

    def run_main(self, root: Path, arguments: list, environment: dict) -> int:
        (root / ".tools/3d_pipeline").mkdir(parents=True)
        (root / ".tools/3d_pipeline/bootstrap_3d_workflow.py").write_text("", encoding="utf-8")
        # The bootstrap loads its machine gate from the selected project, as HOI4 Agentic Setup runs a private copy.
        (root / ".tools/3d_pipeline/lib").mkdir()
        (root / ".tools/3d_pipeline/lib/heavy_job.py").write_bytes((SCRIPT.parent / "lib/heavy_job.py").read_bytes())
        patches = [mock.patch.object(BOOTSTRAP, name, return_value={"id": name, "port": 1, "host": "h"}) for name in self.STEPS]
        self.keys_seen_by_children = []

        def find_blender(_pipeline_root):
            self.keys_seen_by_children.append(os.environ.get("MESHY_API_KEY"))
            return Path("blender.exe"), None, "5.2.2"

        patches.append(mock.patch.object(BOOTSTRAP, "find_blender", side_effect=find_blender))
        patches.append(mock.patch.object(BOOTSTRAP, "ensure_uv", return_value=Path("uv.exe")))
        patches.append(mock.patch.object(BOOTSTRAP, "ensure_mesh_add_ons", return_value=({"version": "0.91"}, {"version": "0.1.0"})))
        patches.append(mock.patch.object(BOOTSTRAP, "ensure_blender_mcp", return_value=Path("project")))
        patches.append(mock.patch.object(BOOTSTRAP, "register_claude_routes", return_value="skipped"))
        forbidden = {
            name: mock.patch.object(BOOTSTRAP, name, side_effect=AssertionError(f"{name} must not run without Meshy"))
            for name in ("ensure_npx", "ensure_meshy_runtime", "verify_meshy_key")
        }
        started = [patch.start() for patch in patches + list(forbidden.values())]
        self.addCleanup(mock.patch.stopall)
        with mock.patch.dict(os.environ, environment, clear=False), mock.patch.object(
            BOOTSTRAP.sys, "argv", [str(SCRIPT), "--project-root", str(root), "--quiet", *arguments]
        ):
            return BOOTSTRAP.main()

    def test_without_a_meshy_key_the_blender_stage_is_set_up_and_meshy_is_recorded_unverified(self) -> None:
        environment = {key: value for key, value in os.environ.items() if key != "MESHY_API_KEY"}
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, environment, clear=True):
            root = Path(temporary) / "project"
            self.assertEqual(self.run_main(root, ["--write-mcp-config"], {}), 0)
            lock = BOOTSTRAP.json.loads((root / ".tools/3d_pipeline/config/dependencies.resolved.json").read_text(encoding="utf-8"))
            self.assertIs(lock["routes"]["meshy_mcp"]["verified"], False)
            self.assertIn("blender_hoi4_adapter", lock["routes"])
            runtime = BOOTSTRAP.json.loads((root / ".tools/3d_pipeline/config/runtime.json").read_text(encoding="utf-8"))
            self.assertIsNone(runtime["npx_executable"])
            config = (root / ".codex/config.toml").read_text(encoding="utf-8")
            self.assertNotIn("mcp_servers.meshy", config)
            self.assertIn("mcp_servers.blender_hoi4", config)

    def test_the_flag_skips_meshy_even_with_a_key_and_the_key_is_not_inherited(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "project"
            self.assertEqual(self.run_main(root, ["--without-meshy"], {"MESHY_API_KEY": "msy_test_value"}), 0)
            self.assertEqual(self.keys_seen_by_children, [None])

    def test_a_blender_only_config_passes_its_own_review_and_not_the_full_one(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "project"
            root.mkdir()
            config = BOOTSTRAP.materialize_config(root, None, with_meshy=False)
            self.assertEqual(BOOTSTRAP.verify_reviewed_config(root, with_meshy=False), config)
            with self.assertRaisesRegex(BOOTSTRAP.SetupError, "mcp_servers.meshy"):
                BOOTSTRAP.verify_reviewed_config(root)

    def test_the_normal_mode_still_needs_the_launcher_and_the_key(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "project"
            root.mkdir()
            with self.assertRaisesRegex(BOOTSTRAP.SetupError, "trusted-launcher"):
                BOOTSTRAP.materialize_config(root, None)


class DependencyBoundaryTests(unittest.TestCase):
    def test_blender_resolution_is_immutable_and_does_not_resolve_mutable_refs(self) -> None:
        with mock.patch.object(BOOTSTRAP, "run") as run:
            resolution = BOOTSTRAP.resolve_blender_mcp()
        run.assert_not_called()
        self.assertEqual(resolution["commit"], "dbbf836ad4b1025f14a2b3b504c43903f39e0b04")
        self.assertEqual(resolution["repository"], BOOTSTRAP.BLENDER_MCP_REPOSITORY)
        with mock.patch.object(BOOTSTRAP, "run") as run:
            with self.assertRaisesRegex(BOOTSTRAP.SetupError, "package pin"):
                BOOTSTRAP.ensure_blender_mcp(Path("absent"), {**resolution, "commit": "0" * 40})
        run.assert_not_called()

    def test_meshy_package_is_pinned_to_exact_registry_integrity(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = Path(temporary) / "pipeline"
            source = pipeline / "meshy_runtime"
            source.mkdir(parents=True)
            (source / "package.json").write_text("{}", encoding="utf-8")
            (source / "package-lock.json").write_text("{}", encoding="utf-8")
            with mock.patch.object(BOOTSTRAP, "npm_for_npx", return_value=Path("C:/node/npm.cmd")), \
                mock.patch.object(BOOTSTRAP, "sha256_path", side_effect=[
                    BOOTSTRAP.MESHY_RUNTIME_PACKAGE_SHA256,
                    BOOTSTRAP.MESHY_RUNTIME_LOCK_SHA256,
                ]), mock.patch.object(
                    BOOTSTRAP, "mesh_y_tree_identity", return_value=(
                        BOOTSTRAP.MESHY_RUNTIME_TREE_SHA256,
                        BOOTSTRAP.MESHY_RUNTIME_FILE_COUNT,
                    )
                ), mock.patch.object(
                    BOOTSTRAP, "run", return_value=f'"{BOOTSTRAP.MESHY_INTEGRITY}"'
                ), mock.patch.dict(
                    os.environ, {"LOCALAPPDATA": str(Path(temporary) / "local")}, clear=False
                ), mock.patch.object(BOOTSTRAP, "WINDOWS", True):
                resolution = BOOTSTRAP.ensure_meshy_runtime(pipeline, Path("C:/node/npx.cmd"))
        self.assertEqual(resolution["version"], BOOTSTRAP.MESHY_VERSION)
        self.assertEqual(resolution["integrity"], BOOTSTRAP.MESHY_INTEGRITY)
        self.assertEqual(resolution["runtime_tree_sha256"], BOOTSTRAP.MESHY_RUNTIME_TREE_SHA256)

    def test_meshy_runtime_follows_each_platforms_folder_and_pin(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            pipeline = base / "pipeline"
            source = pipeline / "meshy_runtime"
            source.mkdir(parents=True)
            (source / "package.json").write_text("{}", encoding="utf-8")
            (source / "package-lock.json").write_text("{}", encoding="utf-8")
            pin = (BOOTSTRAP.MESHY_RUNTIME_TREE_SHA256, BOOTSTRAP.MESHY_RUNTIME_FILE_COUNT)
            cases = (
                (True, False, {"LOCALAPPDATA": str(base / "local")}, base / "local", pin),
                (False, True, {}, base / "home/Library/Application Support", pin),
                (False, False, {"XDG_DATA_HOME": ""}, base / "home/.local/share", pin),
                (False, False, {"XDG_DATA_HOME": str(base / "xdg")}, base / "xdg", pin),
            )
            for is_windows, is_macos, environment, data_root, _pin in cases:
                commands = []

                def run(command, **_kwargs):
                    commands.append(command)
                    return f'"{BOOTSTRAP.MESHY_INTEGRITY}"'

                with mock.patch.object(BOOTSTRAP, "WINDOWS", is_windows), mock.patch.object(BOOTSTRAP, "MACOS", is_macos), \
                        mock.patch.object(BOOTSTRAP.Path, "home", return_value=base / "home"), \
                        mock.patch.dict(os.environ, environment, clear=False), \
                        mock.patch.object(BOOTSTRAP, "npm_for_npx", return_value=Path("npm")), \
                        mock.patch.object(BOOTSTRAP, "run", side_effect=run), \
                        mock.patch.object(BOOTSTRAP, "mesh_y_tree_identity", return_value=pin), \
                        mock.patch.object(BOOTSTRAP, "sha256_path", side_effect=[
                            BOOTSTRAP.MESHY_RUNTIME_PACKAGE_SHA256, BOOTSTRAP.MESHY_RUNTIME_LOCK_SHA256]):
                    resolution = BOOTSTRAP.ensure_meshy_runtime(pipeline, Path("npx"))
                expected_root = (data_root / "HOI4 Mod Setup/runtimes" / f"meshy-{BOOTSTRAP.MESHY_VERSION}").resolve()
                self.assertEqual(resolution["runtime_root"], expected_root.as_posix())
                self.assertEqual((resolution["runtime_tree_sha256"], resolution["runtime_file_count"]), pin)

    def test_host_packages_go_into_the_kits_own_environment_only_when_the_host_has_none(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = Path(temporary)
            (pipeline / "requirements.lock").write_text("numpy==2.2.6 --hash=sha256:00\n", encoding="utf-8")
            commands = []

            def run(command, **_kwargs):
                commands.append(command)
                if command[1] == "venv":
                    python = BOOTSTRAP.kit_python(pipeline)
                    python.parent.mkdir(parents=True)
                    python.write_text("", encoding="utf-8")
                return ""

            with mock.patch.object(BOOTSTRAP, "host_has_packages", return_value=True), \
                    mock.patch.object(BOOTSTRAP, "run", side_effect=run):
                self.assertEqual(BOOTSTRAP.ensure_host_packages(pipeline, Path("uv"))["mode"], "host")
            self.assertEqual(commands, [])

            with mock.patch.object(BOOTSTRAP, "host_has_packages", return_value=False), \
                    mock.patch.object(BOOTSTRAP, "run", side_effect=run), \
                    mock.patch.object(BOOTSTRAP.subprocess, "run", return_value=mock.Mock(returncode=0, stderr="")):
                result = BOOTSTRAP.ensure_host_packages(pipeline, Path("uv"))
            self.assertEqual(result["mode"], "kit_environment")
            self.assertEqual([command[1] for command in commands], ["venv", "pip"])
            self.assertIn("--require-hashes", commands[1])
            self.assertIn(str(pipeline / "requirements.lock"), commands[1])
            self.assertNotIn("--user", commands[1])
            self.assertEqual(result["python"], BOOTSTRAP.kit_python(pipeline).as_posix())

    def test_meshy_integrity_parsing_tolerates_npm_notice_but_rejects_ambiguity(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = Path(temporary) / "pipeline"
            source = pipeline / "meshy_runtime"
            source.mkdir(parents=True)
            (source / "package.json").write_text("{}", encoding="utf-8")
            (source / "package-lock.json").write_text("{}", encoding="utf-8")
            common = [
                mock.patch.object(BOOTSTRAP, "npm_for_npx", return_value=Path("C:/node/npm.cmd")),
                mock.patch.object(BOOTSTRAP, "sha256_path", side_effect=[
                    BOOTSTRAP.MESHY_RUNTIME_PACKAGE_SHA256,
                    BOOTSTRAP.MESHY_RUNTIME_LOCK_SHA256,
                ]),
                mock.patch.object(BOOTSTRAP, "mesh_y_tree_identity", return_value=(
                    BOOTSTRAP.MESHY_RUNTIME_TREE_SHA256,
                    BOOTSTRAP.MESHY_RUNTIME_FILE_COUNT,
                )),
                mock.patch.dict(os.environ, {"LOCALAPPDATA": str(Path(temporary) / "local")}, clear=False),
                mock.patch.object(BOOTSTRAP, "WINDOWS", True),
            ]
            with common[0], common[1], common[2], common[3], common[4], mock.patch.object(
                BOOTSTRAP,
                "run",
                return_value=f'npm notice update available\n"{BOOTSTRAP.MESHY_INTEGRITY}"\n',
            ):
                BOOTSTRAP.ensure_meshy_runtime(pipeline, Path("C:/node/npx.cmd"))
            with mock.patch.object(BOOTSTRAP, "npm_for_npx", return_value=Path("C:/node/npm.cmd")), \
                mock.patch.object(
                    BOOTSTRAP,
                    "run",
                    return_value=f'"{BOOTSTRAP.MESHY_INTEGRITY}"\n"{BOOTSTRAP.MESHY_INTEGRITY}"',
                ), self.assertRaisesRegex(BOOTSTRAP.SetupError, "ambiguous"):
                BOOTSTRAP.ensure_meshy_runtime(pipeline, Path("C:/node/npx.cmd"))

    def test_meshy_route_uses_only_the_external_app_owned_launcher(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "project"
            root.mkdir()
            launcher = Path(temporary) / "installed/HOI4 Mod Setup.exe"
            launcher.parent.mkdir()
            launcher.write_bytes(b"app")
            config = BOOTSTRAP.materialize_config(root, launcher).read_text(encoding="utf-8")
        self.assertIn("--run-verified-meshy-mcp", config)
        self.assertNotIn("run_meshy_mcp.cmd", config)
        self.assertNotIn("run_verified_meshy.py", config)
        self.assertNotIn('command = "python', config.lower())


    def test_tampered_cached_io_pdx_archive_is_deleted_before_extraction(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            resolution = BOOTSTRAP.resolve_io_pdx_mesh()
            cache = root / "vendor/io_pdx_mesh" / f"{resolution['release']}-{resolution['asset_name']}"
            cache.parent.mkdir(parents=True)
            cache.write_bytes(b"tampered")
            with mock.patch.object(BOOTSTRAP, "run", return_value="Blender 4.3.0"), \
                mock.patch.dict(os.environ, {"APPDATA": str(root / "appdata")}, clear=False), \
                self.assertRaisesRegex(BOOTSTRAP.SetupError, "size"):
                BOOTSTRAP.ensure_io_pdx_mesh(root, Path("C:/Blender/blender.exe"), resolution)
            self.assertFalse(cache.exists())

    def test_npx_is_found_where_the_agent_tools_bootstrap_installs_node(self) -> None:
        # winget cannot install Node.js for the current user (0x8A150010), so npx is never installed with it.
        with tempfile.TemporaryDirectory() as temporary:
            npx = Path(temporary) / "Programs/nodejs/npx.cmd"
            npx.parent.mkdir(parents=True)
            npx.write_text("", encoding="utf-8")
            with mock.patch.object(BOOTSTRAP.shutil, "which", return_value=None), mock.patch.object(
                BOOTSTRAP, "run"
            ) as run, mock.patch.dict(os.environ, {"LOCALAPPDATA": temporary, "ProgramFiles": ""}, clear=False):
                self.assertEqual(BOOTSTRAP.ensure_npx(), npx.resolve())
            run.assert_not_called()

    def test_missing_node_stops_with_an_actionable_message_and_no_winget(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            with mock.patch.object(BOOTSTRAP.shutil, "which", return_value=None), mock.patch.object(
                BOOTSTRAP, "run"
            ) as run, mock.patch.dict(os.environ, {"LOCALAPPDATA": temporary, "ProgramFiles": temporary}, clear=False):
                with self.assertRaisesRegex(BOOTSTRAP.SetupError, "Install Node.js 24 LTS from https://nodejs.org"):
                    BOOTSTRAP.ensure_npx()
            run.assert_not_called()

    def test_unapproved_download_hosts_and_ports_are_rejected(self) -> None:
        for url in (
            "http://github.com/example.zip",
            "https://example.com/example.zip",
            "https://github.com:8443/example.zip",
            "https://user@github.com/example.zip",
        ):
            with self.subTest(url=url), self.assertRaises(BOOTSTRAP.SetupError):
                BOOTSTRAP._validate_https_url(url, BOOTSTRAP.GITHUB_DOWNLOAD_HOSTS)

    def test_response_bytes_are_bounded_even_without_content_length(self) -> None:
        class Response:
            headers: dict[str, str] = {}

            def __init__(self) -> None:
                self.stream = io.BytesIO(b"x" * 9)

            def read(self, size: int) -> bytes:
                return self.stream.read(size)

        with self.assertRaisesRegex(BOOTSTRAP.SetupError, "byte limit"):
            BOOTSTRAP._read_bounded_response(Response(), 8)

    def test_archive_duplicate_cleanup_is_atomic(self) -> None:
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("a.txt", "first")
            archive.writestr("A.txt", "second")
        payload.seek(0)
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "staging"
            with zipfile.ZipFile(payload) as archive, self.assertRaisesRegex(
                BOOTSTRAP.SetupError, "duplicate"
            ):
                BOOTSTRAP.safe_extract(archive, destination)
            self.assertFalse(destination.exists())

    def test_archive_traversal_and_extreme_compression_are_rejected(self) -> None:
        traversal = io.BytesIO()
        with zipfile.ZipFile(traversal, "w") as archive:
            archive.writestr("../escape.txt", "escape")
        traversal.seek(0)
        compressed = io.BytesIO()
        with zipfile.ZipFile(compressed, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("large.txt", b"0" * (2 * 1024 * 1024))
        compressed.seek(0)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with zipfile.ZipFile(traversal) as archive, self.assertRaises(BOOTSTRAP.SetupError):
                BOOTSTRAP.safe_extract(archive, root / "traversal")
            with zipfile.ZipFile(compressed) as archive, self.assertRaisesRegex(
                BOOTSTRAP.SetupError, "compression ratio"
            ):
                BOOTSTRAP.safe_extract(archive, root / "compressed")


if __name__ == "__main__":
    unittest.main()
