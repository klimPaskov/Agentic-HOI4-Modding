"""The independent visual review step: sheet assembly, the reviewer request and the recorded verdict."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from PIL import Image

import review_unit

PASS_REPLY = """UNIT: tcm_knights
VERDICT: pass
DEFECTS: none. Checked rest, idle, move, attack, defend, retreat and death.
"""

FAIL_REPLY = """UNIT: tcm_knights
VERDICT: fail
DEFECTS:
- [attack f12 left] 2 The cape stretches into a spike. major.
- [death f40 front] 5 The body floats above the ground. minor.
"""


def write_tiles(folder: Path) -> None:
    clips = []
    for name, frames in (("rest", [1]), ("u_idle", [1, 9, 17])):
        rows = []
        for frame in frames:
            tiles = {}
            for view in review_unit.VIEWS:
                tile = f"{name}_{frame:04d}_{view}.png"
                Image.new("RGB", (32, 32), (frame * 10 % 255, 40, 40)).save(folder / tile)
                tiles[view] = tile
            rows.append({"frame": frame, "tiles": tiles})
        clips.append({"name": name, "rows": rows})
    (folder / "index.json").write_text(json.dumps({"clips": clips}), encoding="utf-8")


class Verdict(unittest.TestCase):
    def test_pass_needs_the_verdict_and_no_defects(self) -> None:
        self.assertEqual(review_unit.parse_verdict(PASS_REPLY)["verdict"], "pass")

    def test_a_listed_defect_fails_even_under_a_pass_verdict(self) -> None:
        mixed = PASS_REPLY.replace("DEFECTS: none.", "DEFECTS:\n- [idle f1 front] 4 The sword clips the leg. minor.")
        result = review_unit.parse_verdict(mixed)
        self.assertEqual((result["verdict"], result["stated_verdict"], result["defects"]), ("fail", "pass", 1))

    def test_a_reply_without_a_verdict_fails(self) -> None:
        self.assertEqual(review_unit.parse_verdict("Looks good to me.")["verdict"], "fail")

    def test_record_keeps_the_reply_and_hashes_the_sheets(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            (out / "sheets").mkdir()
            Image.new("RGB", (8, 8)).save(out / "sheets" / "u_idle.png")
            reply = out / "reply.md"
            reply.write_text(FAIL_REPLY, encoding="utf-8")
            result = review_unit.record(out, reply)
            saved = json.loads((out / "verdict.json").read_text(encoding="utf-8"))
            self.assertEqual((result["verdict"], result["defects"]), ("fail", 2))
            self.assertEqual(saved["sheets"].keys(), {"u_idle.png"})
            self.assertEqual((out / "review_reply.md").read_text(encoding="utf-8"), FAIL_REPLY)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(review_unit.main([folder, "--out", folder, "--record", str(reply)]), 1)

    def test_recording_before_rendering_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            reply = Path(folder) / "reply.md"
            reply.write_text(PASS_REPLY, encoding="utf-8")
            with self.assertRaises(SystemExit):
                review_unit.record(Path(folder), reply)


class Sheets(unittest.TestCase):
    def test_one_sheet_per_clip_with_a_row_per_frame(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            tiles = Path(folder) / "tiles"
            tiles.mkdir()
            write_tiles(tiles)
            sheets = review_unit.build_sheets(tiles, Path(folder) / "sheets")
            self.assertEqual([sheet.name for sheet in sheets], ["rest.png", "u_idle.png"])
            with Image.open(sheets[1]) as sheet:
                self.assertEqual(sheet.size, (32 * len(review_unit.VIEWS), (32 + review_unit.LABEL_HEIGHT) * 3))

    def test_a_clip_with_diagnostic_rows_gets_a_diagnostics_sheet(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            tiles = Path(folder) / "tiles"
            tiles.mkdir()
            write_tiles(tiles)
            index = json.loads((tiles / "index.json").read_text(encoding="utf-8"))
            diag = {}
            for view in review_unit.DIAGNOSTIC_VIEWS:
                diag[view] = f"u_idle_0009_{view}_diag.png"
                Image.new("RGB", (32, 32), (200, 200, 200)).save(tiles / diag[view])
            index["clips"][1]["diagnostic_rows"] = [{"frame": 9, "tiles": diag, "worst_share": 0.031}]
            (tiles / "index.json").write_text(json.dumps(index), encoding="utf-8")
            sheets = review_unit.build_sheets(tiles, Path(folder) / "sheets")
            self.assertEqual([sheet.name for sheet in sheets], ["rest.png", "u_idle.png", "u_idle_diagnostics.png"])
            with Image.open(sheets[2]) as sheet:
                self.assertEqual(sheet.size[1], review_unit.LABEL_HEIGHT + 32 + review_unit.LABEL_HEIGHT)
            request = review_unit.write_request(Path(folder), "u", sheets, tiles).read_text(encoding="utf-8")
            self.assertIn("Diagnostic sheets", request)
            self.assertIn("cyan open edge", request)

    def test_the_request_carries_the_prompt_and_every_sheet(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            sheets = [out / "rest.png", out / "u_idle.png"]
            request = review_unit.write_request(out, "u", sheets, out / "tiles").read_text(encoding="utf-8")
            self.assertIn("VERDICT: pass | fail", request)
            self.assertIn("magenta", request)
            for sheet in sheets:
                self.assertIn(str(sheet.resolve()), request)


class Frames(unittest.TestCase):
    """Every round shows the same frames of a clip: a fixed spread, with the flagged frames and the extremes on top (2026-11-16: the orc's
    extremes moved between rounds, so two rounds showed different attack frames and one passed by luck)."""

    def test_the_fixed_frames_depend_only_on_the_clips_length(self) -> None:
        self.assertEqual(review_unit.spread_frames(146), [0, 15, 30, 45, 60, 75, 90, 105, 120, 135, 145])
        self.assertEqual(review_unit.spread_frames(31), [0, 15, 30])
        self.assertEqual(review_unit.spread_frames(1), [0])

    def test_the_extremes_and_flagged_frames_come_on_top_of_the_fixed_ones_with_why(self) -> None:
        sys.path.insert(0, str(PIPELINE / "tests"))
        import test_deformation_checks as TD
        from lib import pdx_deform

        with tempfile.TemporaryDirectory() as folder:
            mesh_path, anim_path = Path(folder) / "u.mesh", Path(folder) / "u_attack.anim"
            positions, triangles, bones = TD.two_arm_strip()
            TD.write_mesh(mesh_path, positions, triangles, bones)
            TD.write_anim(anim_path, 40, lambda f: {"HandR": ((3.0 if f == 22 else 1.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))})
            mesh = pdx_deform.load_mesh(mesh_path)
            report = Path(folder) / "checks.json"
            report.write_text(json.dumps({"findings": [{"rule": "TRIPO-WAIST-TWIST", "subject": "u_attack", "frame": 37},
                                                       {"rule": "TRIPO-LOOP-POP", "subject": "u_idle", "frame": 5}]}), encoding="utf-8")
            flagged = review_unit.flagged_frames([report], "u_attack")
            self.assertEqual(flagged, {37: "TRIPO-WAIST-TWIST"})
            frames, why = review_unit.review_frames(mesh, anim_path, flagged=flagged)
            self.assertTrue(set(review_unit.spread_frames(40)) <= set(frames), "every fixed frame stays")
            self.assertIn(37, frames)
            self.assertEqual(why[37], "flagged TRIPO-WAIST-TWIST")
            self.assertIn("worst stretch", why[22])
            again, _ = review_unit.review_frames(mesh, anim_path)
            self.assertTrue(set(review_unit.spread_frames(40)) <= set(again))

    def test_a_long_clip_is_split_into_pages_and_an_extra_frame_says_why_it_is_shown(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            tiles = Path(folder) / "tiles"
            tiles.mkdir()
            rows = []
            for frame in range(1, review_unit.SHEET_ROWS + 3):
                names = {}
                for view in review_unit.VIEWS:
                    names[view] = f"u_attack_{frame:04d}_{view}.png"
                    Image.new("RGB", (32, 32), (40, 40, 40)).save(tiles / names[view])
                rows.append({"frame": frame, "tiles": names})
            (tiles / "index.json").write_text(json.dumps({"clips": [{"name": "u_attack", "rows": rows}]}), encoding="utf-8")
            sheets = review_unit.build_sheets(tiles, Path(folder) / "sheets", {"u_attack": {2: "worst stretch"}})
            self.assertEqual([sheet.name for sheet in sheets], ["u_attack.png", "u_attack_p2.png"])
            with Image.open(sheets[0]) as first, Image.open(sheets[1]) as second:
                self.assertEqual(first.size[1], (32 + review_unit.LABEL_HEIGHT) * review_unit.SHEET_ROWS)
                self.assertEqual(second.size[1], (32 + review_unit.LABEL_HEIGHT) * 2)


CHECKED = "\nCHECKLIST:\n" + "\n".join(f"{number}: ok" for number in range(1, 8)) + "\n"


class Rounds(unittest.TestCase):
    """Decision 3D-7: fixed notes, an item-by-item checklist, and intermediate rounds on changed clips only."""

    def request(self, out: Path, **scope) -> str:
        sheets = [out / "rest.png", out / "u_attack.png"]
        return review_unit.write_request(out, "u", sheets, out / "tiles", **scope).read_text(encoding="utf-8")

    def test_fixed_notes_and_the_checklist_reach_the_reviewer(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            note = "The long coat has a ragged, torn hem by design."
            request = self.request(out, notes=[note])
            scope = json.loads((out / review_unit.SCOPE_FILE).read_text(encoding="utf-8"))
        self.assertIn("## Fixed notes for this unit (the same every round)", request)
        self.assertIn(f"- {note}", request)
        self.assertIn("including any hole in the body", request)
        self.assertIn("CHECKLIST:\n1: ok | defects", request)
        self.assertIn("7: ok | defects", request)
        self.assertIn("This is a full review", request)
        self.assertEqual(scope, {"round": "full", "clips": [], "checklist": True, "notes": [note]})

    def test_an_intermediate_round_names_its_clips(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            request = self.request(out, clips=["attack", "death"], checklist=False)
            scope = json.loads((out / review_unit.SCOPE_FILE).read_text(encoding="utf-8"))
        self.assertIn("This is an intermediate round", request)
        self.assertIn("attack, death", request)
        self.assertNotIn("CHECKLIST:", request)
        self.assertEqual((scope["round"], scope["clips"]), ("intermediate", ["attack", "death"]))

    def test_clips_are_chosen_by_role_or_file_stem(self) -> None:
        anims = [Path(f"u_{role}.anim") for role in ("idle", "move", "attack", "death")]
        self.assertEqual([a.stem for a in review_unit.select_clips(anims, "u", ["attack", "u_death"])], ["u_attack", "u_death"])
        self.assertEqual(review_unit.select_clips(anims, "u", None), anims)
        with self.assertRaises(SystemExit):
            review_unit.select_clips(anims, "u", ["dance"])

    def test_a_reply_must_answer_every_checklist_item(self) -> None:
        self.assertEqual(review_unit.parse_verdict(PASS_REPLY + CHECKED, checklist=True)["verdict"], "pass")
        mixed = PASS_REPLY + CHECKED.replace("6: ok", "6: defects")
        self.assertEqual(review_unit.parse_verdict(mixed, checklist=True)["verdict"], "fail")
        partial = PASS_REPLY + "\nCHECKLIST:\n1: ok\n2: ok\n3: ok\n"
        result = review_unit.parse_verdict(partial, checklist=True)
        self.assertEqual((result["verdict"], result["checklist_missing"]), ("fail", [4, 5, 6, 7]))
        # Without the checklist round, the old reply format still passes.
        self.assertEqual(review_unit.parse_verdict(PASS_REPLY)["verdict"], "pass")

    def test_an_intermediate_pass_names_the_full_round_still_owed(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            (out / "sheets").mkdir()
            Image.new("RGB", (8, 8)).save(out / "sheets" / "rest.png")
            self.request(out, clips=["attack"])
            reply = out / "reply.md"
            reply.write_text(PASS_REPLY + CHECKED, encoding="utf-8")
            with redirect_stdout(io.StringIO()) as printed:
                code = review_unit.main([folder, "--out", folder, "--record", str(reply)])
            recorded = json.loads((out / "verdict.json").read_text(encoding="utf-8"))
        payload = json.loads(printed.getvalue())
        self.assertEqual((code, payload["verdict"], recorded["round"]), (0, "pass", "intermediate"))
        self.assertIn("full round", payload["next"][0])
        self.assertIn("no --clips", payload["next"][0])


class Inputs(unittest.TestCase):
    def test_a_rider_sharing_the_mount_folder_gets_only_its_clips(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            for name in ("knights_idle", "knights_move", "knights_rider_idle", "knights_rider_attack"):
                (Path(folder) / f"{name}.anim").write_bytes(b"")
            stems = ["knights", "knights_rider"]
            self.assertEqual([p.stem for p in review_unit.owned_anims(Path(folder), "knights", stems)], ["knights_idle", "knights_move"])
            self.assertEqual(len(review_unit.owned_anims(Path(folder), "knights_rider", stems)), 2)

    def test_each_shape_gets_the_diffuse_its_meshsettings_name(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            unit = Path(folder) / "gfx" / "models" / "units" / "elephant"
            unit.mkdir(parents=True)
            for name in ("elephant_body_diffuse.dds", "elephant_howdah_diffuse.dds"):
                (unit / name).write_bytes(b"")
            gfx = (
                'objectTypes = {\n\tpdxmesh = {\n\t\tname = "elephant_mesh"\n\t\tfile = "gfx/models/units/elephant/elephant.mesh"\n'
                '\t\tmeshsettings = {\n\t\t\tname = "Body"\n\t\t\ttexture_diffuse = "elephant_body_diffuse.dds"\n\t\t}\n'
                '\t\tmeshsettings = {\n\t\t\tname = "Howdah"\n\t\t\ttexture_diffuse = "elephant_howdah_diffuse.dds"\n\t\t}\n\t}\n}\n'
            )
            maps = review_unit.diffuse_maps(unit / "elephant.mesh", [gfx])
            self.assertTrue(maps["Body"].endswith("elephant_body_diffuse.dds"))
            self.assertTrue(maps["Howdah"].endswith("elephant_howdah_diffuse.dds"))
            self.assertIn("*", maps)

    def test_a_later_stream_of_a_shape_keeps_the_body_map(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            unit = Path(folder) / "gfx" / "models" / "units" / "tank"
            unit.mkdir(parents=True)
            for name in ("tank_diffuse.dds", "tank_tracks_diffuse.dds"):
                (unit / name).write_bytes(b"")
            gfx = (
                'objectTypes = {\n\tpdxmesh = {\n\t\tname = "tank_mesh"\n\t\tfile = "gfx/models/units/tank/tank.mesh"\n'
                '\t\tmeshsettings = {\n\t\t\tname = "tankShape"\n\t\t\tindex = 0\n\t\t\ttexture_diffuse = "tank_diffuse.dds"\n\t\t}\n'
                '\t\tmeshsettings = {\n\t\t\tname = "tankShape"\n\t\t\tindex = 1\n\t\t\ttexture_diffuse = "tank_tracks_diffuse.dds"\n\t\t}\n\t}\n}\n'
            )
            maps = review_unit.diffuse_maps(unit / "tank.mesh", [gfx])
            self.assertTrue(maps["tankShape"].endswith("tank_diffuse.dds"))  # the tracks stream draws its own maps

    def test_the_prompt_states_the_quality_bar(self) -> None:
        prompt = review_unit.PROMPT.read_text(encoding="utf-8")
        for rule in ("No holes", "No stretching", "No weights leaking", "Feet meet the ground", "The rig fits the body"):
            self.assertIn(rule, prompt)


if __name__ == "__main__":
    unittest.main()


class PeakMotion(unittest.TestCase):
    def test_the_frame_a_bone_moves_furthest_is_reviewed(self) -> None:
        import numpy as np

        recoil = np.zeros((149, 3))
        recoil[1:22, 1] = np.concatenate([np.linspace(0.1, 0.48, 4), np.linspace(0.48, 0.0, 17)])
        anim = review_unit.pdx_deform.Animation(fps=15.0, frames=149, channels={"barrel_tip": {"t": recoil, "q": np.tile([0.0, 0.0, 0.0, 1.0], (149, 1)), "s": np.ones(149)}})
        self.assertEqual(review_unit.peak_motion_frame(anim), 4)

    def test_a_still_clip_has_no_peak(self) -> None:
        import numpy as np

        anim = review_unit.pdx_deform.Animation(fps=15.0, frames=10, channels={"root": {"t": np.zeros((10, 3)), "q": np.tile([0.0, 0.0, 0.0, 1.0], (10, 1)), "s": np.ones(10)}})
        self.assertIsNone(review_unit.peak_motion_frame(anim))
