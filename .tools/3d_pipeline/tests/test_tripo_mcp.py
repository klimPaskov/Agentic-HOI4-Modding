"""The Tripo Studio MCP route: the route choice, the plan of calls, the ledger record and the download tool.

No test reaches Tripo. The MCP answers and downloads are mocked: a fake downloader writes the bytes a signed link would give, and a
fake runner stands in for glTF Transform. The tool names, arguments and prices come from Tripo's published skill
(config/tripo_mcp.json, `verified_live` false), so these tests check the kit's own logic, not Tripo's live schema.
"""

from __future__ import annotations

import io
import json
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT))
sys.path.insert(0, str(PIPELINE_ROOT / "tripo"))

from lib import tripo_mcp
from lib import tripo_presets
import access_route
import mcp_fetch
import mcp_plan
import mcp_in_place
import numpy as np

SECRET_LINK = "https://signed.example.invalid/models/unit.glb?X-Signature=secret-token-value"


def glb_bytes(extensions_required=(), extensions_used=()) -> bytes:
    payload = json.dumps({"asset": {"version": "2.0"}, "extensionsUsed": list(extensions_used),
                          "extensionsRequired": list(extensions_required)}).encode("utf-8")
    payload += b" " * (-len(payload) % 4)
    body = struct.pack("<II", len(payload), 0x4E4F534A) + payload
    return struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body


def writer(data: bytes):
    def download(url: str, target: Path):
        assert url == SECRET_LINK
        target.write_bytes(data)
        return None

    return download


def spec_for(preset: str, **extra) -> dict:
    return {"provider": "tripo", "preset": preset, "credit_budget": 400, "tripo": {"posture": "upright"}, **extra}


class RouteChoice(unittest.TestCase):
    def detect(self, **kwargs):
        with patch.object(access_route, "chrome_executable", return_value=Path("chrome")):
            return access_route.detect(environ=kwargs.pop("environ", {}), configured=kwargs.pop("configured", []), **kwargs)

    def test_a_connected_mcp_is_the_first_choice(self) -> None:
        result = self.detect(mcp="connected")
        self.assertEqual(result["chosen"], "mcp")
        self.assertTrue(result["routes"]["mcp"]["ready"])

    def test_an_unchecked_mcp_is_never_picked_and_asks_the_agent_to_check(self) -> None:
        result = self.detect(configured=["claude_code"])
        self.assertEqual(result["chosen"], "chrome")
        self.assertTrue(result["routes"]["mcp"]["needs_agent_check"])
        self.assertIn("claude_code", result["routes"]["mcp"]["detail"])
        self.assertIn("tripo_list_model_tasks", result["routes"]["mcp"]["detail"])

    def test_a_missing_mcp_gives_setup_lines_and_the_invite_link(self) -> None:
        result = self.detect(mcp="missing")
        setup = result["routes"]["mcp"]["setup"]
        self.assertIn("claude mcp add --transport http --scope user tripo https://msapi.tripo3d.ai/mcp", setup)
        self.assertIn("codex mcp add tripo --url https://msapi.tripo3d.ai/mcp", setup)
        self.assertIn("docs/3d-resources.md#tripo-sign-up", setup)
        self.assertEqual(result["chosen"], "chrome")

    def test_the_agent_can_report_the_check_through_the_environment(self) -> None:
        self.assertEqual(self.detect(environ={"HOI4_TRIPO_MCP": "connected"})["chosen"], "mcp")

    def test_the_user_can_still_choose_the_website(self) -> None:
        self.assertEqual(self.detect(mcp="connected", environ={"HOI4_TRIPO_ROUTE": "by_hand"})["chosen"], "by_hand")


class ConfiguredClients(unittest.TestCase):
    def test_only_files_that_name_the_server_count_and_nothing_else_is_read_out(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home, project = Path(tmp) / "h", Path(tmp) / "p"
            (home / ".codex").mkdir(parents=True)
            (project / ".cursor").mkdir(parents=True)
            (home / ".claude.json").write_text(json.dumps({"mcpServers": {"other": {"url": "https://example.invalid"}}, "token": "x"}))
            (home / ".codex" / "config.toml").write_text('[mcp_servers.tripo]\nurl = "https://msapi.tripo3d.ai/mcp"\n')
            (project / ".cursor" / "mcp.json").write_text('{"mcpServers": {"tripo": {"url": "https://msapi.tripo3d.ai/mcp"}}}')
            found = tripo_mcp.configured_clients(home=home, project=project)
        self.assertEqual(found, ["codex", "cursor"])


class Plan(unittest.TestCase):
    def test_an_unarmed_unit_keeps_the_card_settings_and_shortlists_one_clip_per_role(self) -> None:
        preset = {"name": "humanoid", **tripo_presets.get("humanoid")}
        plan = tripo_mcp.build_plan("orc", spec_for("humanoid"), preset)
        steps = [item["step"] for item in plan["steps"]]
        self.assertEqual(steps, ["picture", "upload_picture", "hd_model", "auto_rig", "preset_clips", "export_rigged"])
        self.assertFalse(plan["steps"][0]["mcp"])
        model = plan["steps"][2]["calls"][0]
        self.assertEqual(model["tool"], "tripo_image_to_model")
        for key, value in {"family": "hd", "model_version": "v3.1-20260211", "texture": True, "pbr": True, "quad": False,
                           "face_limit": 20000, "generate_parts": False}.items():
            self.assertEqual(model["arguments"][key], value)
        self.assertEqual(model["arguments"]["idempotency_key"], "hoi4kit-orc-hd_model-a1")
        clips = [c["candidate"]["clip"] for c in plan["steps"][4]["calls"] if c.get("candidate")]
        self.assertEqual(clips, ["idle", "walk", "hit_to_stomach", "flee_01", "defeat_02"])
        keys = [c["arguments"]["idempotency_key"] for c in plan["steps"][4]["calls"] if c.get("candidate")]
        self.assertEqual(len(set(keys)), len(keys))
        self.assertEqual(plan["total"], 30 + 20 + 10 * len(clips))
        self.assertEqual(plan["website_total"], 50)
        self.assertEqual(plan["steps"][-1]["fetch_to"], "inbox/orc__rigged.glb")
        self.assertEqual(plan["steps"][-1]["then"],
                         'py -3.13 -B .tools/3d_pipeline/tripo/mcp_in_place.py <job folder>/inbox/orc__rigged.glb --death "defeat_03"')

    def test_held_and_never_fitting_clips_are_left_out(self) -> None:
        preset = {"name": "humanoid", **tripo_presets.get("humanoid")}
        plan = tripo_mcp.build_plan("orc", spec_for("humanoid"), preset, held={"walk": "goblin"}, never=["flee"])
        clips = [c["candidate"]["clip"] for c in plan["steps"][4]["calls"] if c.get("candidate")]
        self.assertNotIn("walk", clips)
        self.assertFalse(any("flee" in clip for clip in clips))

    def test_a_new_attempt_gets_new_keys(self) -> None:
        preset = {"name": "quadruped", **tripo_presets.get("quadruped")}
        first = tripo_mcp.build_plan("horse", spec_for("quadruped"), preset)
        second = tripo_mcp.build_plan("horse", spec_for("quadruped"), preset, attempt=2)
        key = lambda plan: plan["steps"][2]["calls"][0]["arguments"]["idempotency_key"]
        self.assertNotEqual(key(first), key(second))
        self.assertEqual(first["steps"][-1]["fetch_to"], "inbox/horse__model.glb")

    def test_every_paid_call_of_a_plan_has_its_own_key(self) -> None:
        for name in ("humanoid", "quadruped", "building"):
            preset = {"name": name, **tripo_presets.get(name)}
            plan = tripo_mcp.build_plan("unit", spec_for(name), preset)
            keys = [call["arguments"]["idempotency_key"] for step in plan["steps"] for call in step.get("calls", [])
                    if "idempotency_key" in call.get("arguments", {})]
            self.assertTrue(keys, name)
            self.assertEqual(len(set(keys)), len(keys), name)

    def test_every_candidate_of_every_preset_is_the_live_preset_of_its_tile(self) -> None:
        # Every role and fallback the plan can retarget: each tile must be a live MCP preset, under the id the live list gives that
        # title. The tile defeat_02 once went out as the preset defeat_02 (the tile defeat), which never lies down (December 2026).
        from lib import anim_claims

        table = tripo_mcp.load()["preset_motion_ids"]
        self.assertEqual(anim_claims.EXPORT_NAMES, table["tile_titles"])
        checked = set()
        for name, preset in tripo_presets.load()["presets"].items():
            if preset.get("route") != "tripo_rig":
                continue
            for role, entries in (preset.get("clips") or {}).items():
                for tile in tripo_mcp._clip_names(entries):
                    checked.add(tile)
                    motion = tripo_mcp.preset_motion_id(tile)
                    self.assertIsNotNone(motion, f"{name} {role}: {tile} is no live MCP preset")
                    self.assertEqual(motion, "preset:biped:" + table["tile_titles"].get(tile, tile), f"{name} {role}: {tile}")
        self.assertGreaterEqual(len(checked), 11)
        self.assertEqual(tripo_mcp.preset_motion_id("stretch"), "preset:biped:scratch")

    def test_a_clip_held_by_another_unit_is_matched_by_its_export_name(self) -> None:
        # the registry holds export names: defeat_03 held means the tile defeat_02 is taken, and defeat_02 held frees it
        clips = {"death": ["defeat_02", "fall"]}
        self.assertEqual([c["clip"] for c in tripo_mcp.shortlist(clips, held={"defeat_03": "ogre"})], ["fall"])
        self.assertEqual([c["clip"] for c in tripo_mcp.shortlist(clips, held={"defeat_02": "ogre"})], ["defeat_02"])

    def test_the_budget_stops_the_plan_before_the_call_it_cannot_cover(self) -> None:
        preset = {"name": "humanoid", **tripo_presets.get("humanoid")}
        plan = tripo_mcp.build_plan("orc", {**spec_for("humanoid"), "credit_budget": 60}, preset)
        self.assertIn("preset_clips", plan["stop_before"])
        self.assertIn("STOP", tripo_mcp.render(plan))

    def test_an_armed_unit_gets_its_weapon_model_and_the_body_file(self) -> None:
        preset = {"name": "armed_humanoid", **tripo_presets.get("armed_humanoid")}
        plan = tripo_mcp.build_plan("hob", spec_for("armed_humanoid", tripo={"weapon": {"hand": "LeftHand"}}), preset)
        steps = {item["step"]: item for item in plan["steps"]}
        self.assertFalse(steps["weapon_picture"]["mcp"])
        self.assertEqual(steps["weapon_model"]["fetch_to"], "armed/hob_weapon__model.glb")
        self.assertEqual(steps["export_rigged"]["fetch_to"], "armed/hob__body.glb")

    def test_a_tank_is_one_hd_v35_multiview_call_at_the_preset_polycount(self) -> None:
        preset = {"name": "tank", **tripo_presets.get("tank")}
        polycount = preset["polycount"]
        plan = tripo_mcp.build_plan("m2a4", spec_for("tank"), preset, polycount=polycount)
        steps = [item["step"] for item in plan["steps"]]
        self.assertLess(steps.index("multiview_images"), steps.index("hd_static"))
        call = next(item for item in plan["steps"] if item["step"] == "hd_static")["calls"][0]
        self.assertEqual(call["tool"], "tripo_multiview_to_model")
        self.assertEqual(call["arguments"]["front"], "<object_key of the picture upload>")
        self.assertEqual(call["arguments"]["model_version"], "v3.5-20261108")
        self.assertEqual(call["arguments"]["face_limit"], polycount)
        self.assertTrue(call["arguments"]["texture"] and call["arguments"]["pbr"])
        self.assertNotIn("smart_mesh", steps)
        self.assertEqual(plan["total"], 50)
        job = tripo_presets.get("tank")["job"]
        self.assertEqual(job["texture_size"], 1024)
        # one rigid body by default: a cut leaves flat caps that reviewers read as discs in the death
        self.assertNotIn("turret_cut", job)
        # the job's raise keeps the model at the preset's polycount: the kind's 3,948 plus the raise
        self.assertGreaterEqual(3948 + job["running_gear_triangles"], polycount - 500)

    def test_the_other_static_kinds_take_one_picture(self) -> None:
        for name in ("plane", "artillery", "ship", "building"):
            preset = {"name": name, **tripo_presets.get(name)}
            plan = tripo_mcp.build_plan("p", spec_for(name), preset, polycount=7000)
            call = [c for item in plan["steps"] if item["step"] == "hd_picture" for c in item["calls"]][0]
            self.assertEqual(call["arguments"]["model_version"], "v3.5-20261108")
            self.assertEqual(call["arguments"]["face_limit"], 7000)
            self.assertTrue(call["arguments"]["texture"])
            self.assertEqual(plan["total"], 45)

    def test_every_preset_has_a_plan_and_every_step_a_mapping(self) -> None:
        config = tripo_mcp.load()
        for name in tripo_presets.names():
            preset = {"name": name, **tripo_presets.get(name)}
            for step in preset["tripo_steps"]:
                self.assertIn(step, config["steps"], f"{name}: no MCP mapping for {step}")
            tripo_mcp.build_plan("x", spec_for(name), preset, polycount=5000)

    def test_every_biped_candidate_gets_a_live_preset_id(self) -> None:
        for name in tripo_presets.names():
            preset = tripo_presets.get(name)
            if preset.get("route") != "tripo_rig":
                continue
            for role, entries in (preset.get("clips") or {}).items():
                for clip in tripo_mcp._clip_names(entries):
                    if "*" in clip:
                        continue
                    self.assertIsNotNone(tripo_mcp.preset_motion_id(clip), f"{name} {role}: no live preset id for {clip}")

    def test_the_kit_clip_name_is_the_preset_id(self) -> None:
        self.assertEqual(tripo_mcp.preset_motion_id("walk"), "preset:biped:walk")
        # the tile defeat_02 exports as defeat_03, and the MCP's id is the export name: the preset defeat_02 never lies down
        self.assertEqual(tripo_mcp.preset_motion_id("defeat_02"), "preset:biped:defeat_03")
        self.assertEqual(tripo_mcp.preset_motion_id("defeat"), "preset:biped:defeat_02")
        self.assertEqual(tripo_mcp.preset_motion_id("stretch"), "preset:biped:scratch")
        self.assertIsNone(tripo_mcp.preset_motion_id("moonwalk"))
        preset = {"name": "humanoid", **tripo_presets.get("humanoid")}
        plan = tripo_mcp.build_plan("orc", spec_for("humanoid"), preset)
        ids = [c["arguments"]["motion_id"] for c in plan["steps"][4]["calls"] if c.get("candidate")]
        self.assertTrue(all(motion.startswith("preset:biped:") for motion in ids), ids)

    def test_arguments_use_the_live_schema_names(self) -> None:
        config = tripo_mcp.load()
        segment = config["steps"]["made_clip"]["calls"][0]["arguments"]["segments"][0]
        self.assertIn("duration_seconds", segment)
        self.assertNotIn("pbr", config["settings"]["texture"])
        tools = [call["tool"] for call in config["steps"]["smart_mesh_texture"]["calls"]]
        self.assertEqual(tools, ["tripo_texture_model", "tripo_generate_pbr"])
        # the live texture tool refuses a call with no texture reference ("Provide exactly one texture reference"):
        # the texture step carries the picture the model was made from
        texture = config["steps"]["smart_mesh_texture"]["calls"][0]["arguments"]
        self.assertEqual(texture["image_key"], "<object_key of the picture upload>")

    def test_every_file_step_exports_because_the_asset_read_gives_no_model_file(self) -> None:
        # tripo_get_model_asset returns a preview picture, never a model file (live MCP, December 2026)
        config = tripo_mcp.load()
        self.assertEqual(config["steps"]["export_model"]["calls"][0]["tool"], "tripo_export_model")
        for name, step in config["steps"].items():
            for call in step.get("calls", []):
                self.assertNotEqual((call["tool"], call.get("fetch")), ("tripo_get_model_asset", "model"), name)
        self.assertIn("tripo_export_model", tripo_mcp.EXPORT_FIRST)


class Record(unittest.TestCase):
    def test_a_finished_call_goes_into_the_ledger_with_its_reference_price(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            row = mcp_plan.record("orc", "preset_clips", "tripo_retarget_model", "task-1", "model-1", "walk", "success", job)
            calls = (job / "provider" / "mcp" / "calls.jsonl").read_text(encoding="utf-8")
            ledger = (job / "provider" / "credits" / "ledger.jsonl").read_text(encoding="utf-8")
        self.assertEqual(row["estimate_credits"], 10)
        self.assertIn("task-1", calls)
        self.assertIn("Usage History", ledger)


class ReferencePrice(unittest.TestCase):
    def test_the_texture_steps_pbr_call_is_priced_as_pbr(self) -> None:
        config = tripo_mcp.load()
        self.assertEqual(tripo_mcp.reference_credits("smart_mesh_texture", tool="tripo_texture_model"), config["prices"]["smart_mesh_texture"]["credits"])
        self.assertEqual(tripo_mcp.reference_credits("smart_mesh_texture", tool="tripo_generate_pbr"), config["prices"]["pbr"]["credits"])
        self.assertEqual(tripo_mcp.reference_credits("preset_clips", tool="tripo_retarget_model"), config["prices"]["preset_clip"]["credits"])


class Fetch(unittest.TestCase):
    def test_a_plain_glb_is_saved_and_the_link_never_printed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "inbox" / "orc__rigged.glb"
            code, line = mcp_fetch.fetch(SECRET_LINK, target, downloader=writer(glb_bytes()))
            self.assertEqual(code, 0, line)
            self.assertTrue(target.exists())
        self.assertNotIn("secret-token-value", line)
        self.assertNotIn("signed.example", line)

    def test_a_meshopt_glb_is_decoded_and_the_original_kept(self) -> None:
        calls = []

        def runner(command):
            calls.append(command)
            Path(command[3]).write_bytes(glb_bytes())
            return 0, ""

        with tempfile.TemporaryDirectory() as tmp, patch.object(mcp_fetch.shutil, "which", return_value="gltf-transform"):
            target = Path(tmp) / "orc__rigged.glb"
            code, line = mcp_fetch.fetch(SECRET_LINK, target, runner=runner,
                                         downloader=writer(glb_bytes(["EXT_meshopt_compression"], ["EXT_meshopt_compression"])))
            self.assertEqual(code, 0, line)
            self.assertTrue(target.with_name(target.name + ".compressed").exists())
            self.assertEqual(mcp_fetch.glb_extensions(target)[1], [])
        self.assertEqual(calls[0][1], "dequantize")
        self.assertIn("decoded", line)

    def test_a_compressed_glb_without_gltf_transform_says_how_to_install_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.object(mcp_fetch.shutil, "which", return_value=None):
            code, line = mcp_fetch.fetch(SECRET_LINK, Path(tmp) / "a.glb", downloader=writer(glb_bytes(["EXT_meshopt_compression"])))
        self.assertEqual(code, 3)
        self.assertIn(mcp_fetch.GLTF_TRANSFORM_INSTALL, line)

    def test_with_node_but_no_global_gltf_transform_npx_runs_the_pinned_version(self) -> None:
        calls = []

        def runner(command):
            calls.append(command)
            Path(command[-1]).write_bytes(glb_bytes())
            return 0, ""

        which = {"gltf-transform": None, "npx": "npx"}
        with tempfile.TemporaryDirectory() as tmp, patch.object(mcp_fetch.shutil, "which", side_effect=which.get):
            code, line = mcp_fetch.fetch(SECRET_LINK, Path(tmp) / "a.glb", runner=runner,
                                         downloader=writer(glb_bytes(["EXT_meshopt_compression"], ["EXT_meshopt_compression"])))
        self.assertEqual(code, 0, line)
        self.assertEqual(calls[0][:4], ["npx", "-y", f"@gltf-transform/cli@{mcp_fetch.GLTF_TRANSFORM_VERSION}", "dequantize"])

    def test_a_cut_download_and_an_existing_file_are_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "a.glb"
            code, line = mcp_fetch.fetch(SECRET_LINK, target, downloader=writer(glb_bytes()[:-8]))
            self.assertEqual(code, 2)
            self.assertIn("cut short", line)
            code, line = mcp_fetch.fetch(SECRET_LINK, target, downloader=writer(glb_bytes()))
            self.assertEqual(code, 2)
            self.assertIn("--force", line)

    def test_a_link_that_is_not_https_is_refused_before_any_download(self) -> None:
        def never(url, target):
            raise AssertionError("no download")

        code, line = mcp_fetch.fetch("file:///etc/passwd", Path("unused.glb"), downloader=never)
        self.assertEqual(code, 2)

    def test_the_link_is_read_from_standard_input_only(self) -> None:
        with patch.object(sys, "stdin", io.StringIO(SECRET_LINK + "\n")), patch.object(mcp_fetch, "fetch", return_value=(0, "saved")) as fetch:
            with redirect_stdout(io.StringIO()):
                self.assertEqual(mcp_fetch.main(["out.glb"]), 0)
        self.assertEqual(fetch.call_args[0][0].strip(), SECRET_LINK)


if __name__ == "__main__":
    unittest.main()


def walking_glb() -> bytes:
    """A one-joint Mixamo rig whose walk moves the hips 2 m forward, 0.05 m sideways and 0.1 m up and down, and whose kept clip moves
    them sideways."""

    times = np.array([0.0, 0.5, 1.0], np.float32)
    walk = np.array([[0.0, 1.0, 0.0], [0.05, 1.1, 1.0], [0.0, 1.0, 2.0]], np.float32)
    side = np.array([[0.0, 1.0, 0.0], [0.5, 1.0, 0.0], [1.0, 1.0, 0.0]], np.float32)
    blob = times.tobytes() + walk.tobytes() + side.tobytes()
    views = [{"buffer": 0, "byteOffset": 0, "byteLength": 12}, {"buffer": 0, "byteOffset": 12, "byteLength": 36},
             {"buffer": 0, "byteOffset": 48, "byteLength": 36}]
    accessors = [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "SCALAR", "min": [0.0], "max": [1.0]},
                 {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC3"},
                 {"bufferView": 2, "componentType": 5126, "count": 3, "type": "VEC3"}]
    clip = lambda name, out: {"name": name, "samplers": [{"input": 0, "output": out}],
                              "channels": [{"sampler": 0, "target": {"node": 1, "path": "translation"}}]}
    doc = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": len(blob)}], "bufferViews": views, "accessors": accessors,
           "scene": 0, "scenes": [{"nodes": [0]}],
           "nodes": [{"name": "Armature", "children": [1]}, {"name": "mixamorig:Hips", "translation": [0.0, 1.0, 0.0], "children": [2, 4]},
                     {"name": "mixamorig:LeftFoot", "translation": [0.1, -0.9, 0.0], "children": [3]},
                     {"name": "mixamorig:LeftToeBase", "translation": [0.0, 0.0, 0.1]},
                     {"name": "mixamorig:RightFoot", "translation": [-0.1, -0.9, 0.0], "children": [5]},
                     {"name": "mixamorig:RightToeBase", "translation": [0.0, 0.0, 0.1]}],
           "skins": [{"joints": [1, 2, 3, 4, 5]}], "animations": [clip("walk", 1), clip("defeat_02", 2)]}
    payload = json.dumps(doc).encode("utf-8")
    payload += b" " * (-len(payload) % 4)
    body = struct.pack("<II", len(payload), 0x4E4F534A) + payload + struct.pack("<II", len(blob), 0x004E4942) + blob
    return struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body


class InPlace(unittest.TestCase):
    def test_a_sway_that_is_too_wide_is_scaled_down_keeping_its_shape(self) -> None:
        times = np.array([0.0, 0.5, 1.0])
        across = np.array([[0.0, 0.0, 0.0], [0.4, 0.0, 0.0], [0.0, 0.0, 0.0]])
        left = mcp_in_place.steady(times, across, 0.09)
        self.assertAlmostEqual(float(np.ptp(left, axis=0).max()), 0.09)
        self.assertAlmostEqual(float(left[1, 0]), 0.09)

    def test_travel_goes_and_the_bob_stays_and_a_kept_clip_is_untouched(self) -> None:
        from lib import glb_root

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "orc__rigged.glb"
            target.write_bytes(walking_glb())
            self.assertGreater(glb_root.root_travel(target)["walk"], 1.0)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(mcp_in_place.main([str(target), "--keep", "defeat"]), 0)
            travel = glb_root.root_travel(target)
            self.assertAlmostEqual(travel["walk"], 0.05, places=3)  # the drift goes, the sway stays
            self.assertGreater(travel["defeat_02"], 0.5)
            self.assertTrue((Path(folder) / "orc__rigged.travelling.glb").exists())
            doc, blob = glb_root._read(target)
            heights = glb_root._accessor(doc, blob, 1)[:, 1]
            self.assertAlmostEqual(float(heights[1]), 1.1, places=5)

    def test_a_death_within_the_death_limit_keeps_its_fall(self) -> None:
        from lib import glb_root

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "orc__rigged.glb"
            target.write_bytes(walking_glb())
            with redirect_stdout(io.StringIO()):
                self.assertEqual(mcp_in_place.main([str(target), "--death", "defeat_02"]), 0)
            travel = glb_root.root_travel(target)
            self.assertAlmostEqual(travel["defeat_02"], 1.0, places=3)
            self.assertAlmostEqual(travel["walk"], 0.05, places=3)

    def test_a_unit_facing_plus_x_is_turned_to_face_plus_z(self) -> None:
        from lib import glb_root

        toe = {"translation": [0.1, 0.0, 0.0]}
        nodes = [{"name": "Armature", "children": [1], "translation": [1.0, 0.0, 0.0]},
                 {"name": "mixamorig:Hips", "children": [2, 4], "translation": [0.0, 1.0, 0.0]},
                 {"name": "mixamorig:LeftFoot", "children": [3], "translation": [0.1, -0.9, 0.0]},
                 {"name": "mixamorig:LeftToeBase", **toe},
                 {"name": "mixamorig:RightFoot", "children": [5], "translation": [-0.1, -0.9, 0.0]},
                 {"name": "mixamorig:RightToeBase", **toe}]
        doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": nodes, "skins": [{"joints": [1, 2, 3, 4, 5]}]}
        with tempfile.TemporaryDirectory() as folder:
            source, turned = Path(folder) / "a.glb", Path(folder) / "b.glb"
            source.write_bytes(mcp_in_place._glb(doc, b""))
            self.assertAlmostEqual(float(mcp_in_place.facing(glb_root._read(source)[0])[0]), 1.0)
            self.assertEqual(mcp_in_place.face_front(source, turned), -90.0)
            x, z = mcp_in_place.facing(glb_root._read(turned)[0])
            self.assertAlmostEqual(float(z), 1.0, places=5)
            self.assertAlmostEqual(float(glb_root._read(turned)[0]["nodes"][0]["translation"][2]), 1.0, places=5)
            self.assertEqual(mcp_in_place.face_front(turned, Path(folder) / "c.glb"), 0.0)
