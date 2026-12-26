"""tripo/clip_videos.py and lib/video_encode.py: the frames of the clip videos, the encoder, and the review request that lists the videos.
No Blender: the tiles are drawn here. The encoder tests need ffmpeg and skip without it."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tripo"))

import clip_videos as V
from lib import designer_preview, video_encode


def ffmpeg_or_skip(case: unittest.TestCase) -> str:
    try:
        return video_encode.find_ffmpeg()
    except video_encode.FfmpegMissing:
        case.skipTest("ffmpeg is not installed")


def chequer(size: int = 249) -> Image.Image:
    """A tile with one red pixel at (1, 2) on a magenta field."""

    tile = Image.new("RGB", (size, size), (255, 0, 255))
    tile.putpixel((1, 2), (255, 0, 0))
    return tile


class Frames(unittest.TestCase):
    def test_the_designer_frame_is_the_tile_enlarged_3x_without_smoothing_under_a_caption_band(self):
        frame = V.designer_frame(chequer(), "idle   frame 1/2")
        self.assertEqual(frame.size, (747 + 1, 747 + V.BAND + (V.BAND + 747) % 2), "the canvas sides are even, as yuv420p needs")
        for dx in range(3):
            for dy in range(3):
                self.assertEqual(frame.getpixel((3 + dx, V.BAND + 6 + dy)), (255, 0, 0), "one game pixel is a 3 by 3 block")
        self.assertEqual(frame.getpixel((2, V.BAND + 6)), (255, 0, 255))
        self.assertEqual(frame.getpixel((740, 5)), V.GROUND, "the caption band is a plain dark strip")

    def test_the_closeup_frame_keeps_the_tiles_size(self):
        frame = V.closeup_frame(Image.new("RGB", (1080, 1080), (255, 0, 255)), "attack   frame 3/9")
        self.assertEqual(frame.size, (1080, 1080))
        self.assertEqual(frame.getpixel((540, 600)), (255, 0, 255))
        self.assertEqual(frame.getpixel((540, 5)), V.GROUND)

    def test_the_grid_puts_the_reference_first_and_labels_every_cell(self):
        cells = [(chequer(), "vanilla infantry")] + [(Image.new("RGB", (249, 249), (0, 255, 0)), f"clip {n}") for n in range(6)]
        grid = V.grid_frame(cells)
        self.assertEqual(grid.size, (4 * 498, 2 * (498 + V.BAND)))
        self.assertEqual(grid.getpixel((2, V.BAND + 4)), (255, 0, 0), "the reference is the first cell")
        self.assertEqual(grid.getpixel((498 + 100, V.BAND + 100)), (0, 255, 0))
        self.assertEqual(grid.getpixel((3 * 498 + 100, V.BAND + 498 + V.BAND + 100)), V.GROUND, "the unused cell is empty")

    def test_roles_come_in_the_games_order_then_any_other_clip(self):
        self.assertEqual(V.ordered(["death", "zeta", "idle", "attack", "alpha", "move"]), ["idle", "move", "attack", "death", "alpha", "zeta"])

    def test_the_role_of_a_clip_is_what_follows_the_unit_stem(self):
        self.assertEqual(V.role_of("orc_k_attack", "orc_k"), "attack")
        self.assertEqual(V.role_of("attack", "orc_k"), "attack")


class Settings(unittest.TestCase):
    def test_a_unit_whose_job_names_no_reference_gets_vanillas_infantry_not_the_tank(self):
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp) / "game"
            jobs = Path(temp) / "jobs.json"
            jobs.write_text('{"jobs": {"orc": {"runtime_entity_scale": 0.9}}}', encoding="utf-8")
            with mock.patch.object(V.weapon_sheets.run_pilot, "installed_game_dir", return_value=game):
                settings = V.video_settings(jobs, "orc", None, None, None)
        self.assertEqual((settings["entity_scale"], settings["reference"].name, settings["reference_scale"]), (0.9, "western_european_infantry.mesh", 0.8))

    def test_a_job_reference_wins(self):
        with tempfile.TemporaryDirectory() as temp:
            jobs = Path(temp) / "jobs.json"
            jobs.write_text('{"jobs": {"t": {"runtime_entity_scale": 0.7, "vanilla_scale_reference": {"mesh": "gfx/models/units/tanks/USA_tank_light.mesh", '
                            '"entity_scale": 0.85}}}}', encoding="utf-8")
            with mock.patch.object(V.weapon_sheets.run_pilot, "installed_game_dir", return_value=Path(temp)):
                settings = V.video_settings(jobs, "t", None, None, None)
        self.assertEqual((settings["reference"].name, settings["reference_scale"]), ("USA_tank_light.mesh", 0.85))

    def test_the_designer_framing_enlarges_the_games_249_pixel_frame_3x(self):
        self.assertEqual(V.DESIGNER_ZOOM, 3)
        self.assertEqual(designer_preview.PREVIEW_PX * V.DESIGNER_ZOOM, 747)


class Encoder(unittest.TestCase):
    def test_a_missing_ffmpeg_says_how_to_install_it(self):
        with mock.patch.dict("os.environ", {video_encode.ENV: ""}), mock.patch("shutil.which", return_value=None), \
                mock.patch("glob.glob", return_value=[]):
            with self.assertRaisesRegex(video_encode.FfmpegMissing, "winget install"):
                video_encode.find_ffmpeg()
        with mock.patch.dict("os.environ", {video_encode.ENV: "/no/such/ffmpeg"}), mock.patch("shutil.which", return_value=None):
            with self.assertRaisesRegex(video_encode.FfmpegMissing, "not a program"):
                video_encode.find_ffmpeg()

    def test_the_command_makes_even_sided_yuv420p_h264_with_faststart(self):
        line = video_encode.command("ffmpeg", (747, 781), 30.0, Path("o.mp4"))
        self.assertIn("libx264", line)
        self.assertIn("yuv420p", line)
        self.assertIn("+faststart", line)
        self.assertIn("pad=ceil(iw/2)*2:ceil(ih/2)*2", line)
        self.assertEqual(line[line.index("-r") + 1], "30")

    def test_frames_encode_to_a_video_with_every_frame_and_a_filmstrip_reads_it_back(self):
        ffmpeg = ffmpeg_or_skip(self)
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "v" / "clip.mp4"
            with video_encode.Encoder(out, (64, 64), 30.0, ffmpeg) as encoder:
                for number in range(12):
                    encoder.write(Image.new("RGB", (64, 64), (number * 20, 0, 255 - number * 20)))
                with self.assertRaises(ValueError):
                    encoder.write(b"short")
            self.assertEqual(video_encode.frame_count(out, ffmpeg), 12)
            self.assertLess(video_encode.size_mb(out), 1)
            strip = video_encode.strip(out, Path(temp) / "s" / "strip.png", columns=3, rows=2, width=32, ffmpeg=ffmpeg)
            with Image.open(strip) as image:
                self.assertEqual(image.size, (96, 64))

    def test_an_odd_sided_frame_encodes_through_the_pad(self):
        ffmpeg = ffmpeg_or_skip(self)
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "odd.mp4"
            with video_encode.Encoder(out, (63, 61), 30.0, ffmpeg) as encoder:
                encoder.write(Image.new("RGB", (63, 61), (10, 20, 30)))
                encoder.write(Image.new("RGB", (63, 61), (30, 20, 10)))
            self.assertEqual(video_encode.frame_count(out, ffmpeg), 2)

    def test_a_killed_encode_leaves_no_hung_process(self):
        ffmpeg = ffmpeg_or_skip(self)
        with tempfile.TemporaryDirectory() as temp:
            try:
                with video_encode.Encoder(Path(temp) / "k.mp4", (16, 16), 30.0, ffmpeg) as encoder:
                    encoder.write(Image.new("RGB", (16, 16)))
                    raise KeyError("a render died")
            except KeyError:
                pass
            self.assertIsNotNone(encoder.process.poll())


class Scope(unittest.TestCase):
    """The tool is on demand: a few short clips for the user's approval, never a step of the unit run or of the fresh reviewer."""

    def test_the_default_clips_are_the_attack_the_death_and_the_move_at_a_modest_rate(self):
        self.assertEqual(V.DEFAULT_ROLES, ("attack", "death", "move"))
        self.assertEqual(V.CLOSEUP_PX, 720)

    def test_a_looping_clip_repeats_whole_until_the_video_is_at_least_8_seconds(self):
        sequence = V.play_sequence(16, 15.0, loop=True)
        self.assertEqual(len(sequence), 16 * 8)  # 8.5 s: whole cycles only, so the loop's seam is the clip's own
        self.assertEqual(sequence[:17], list(range(16)) + [0])
        self.assertGreaterEqual(len(sequence) / 15.0, 8.0)

    def test_a_one_shot_clip_plays_with_half_a_second_held_on_its_last_frame_after_each_play(self):
        sequence = V.play_sequence(25, 15.0, loop=False)
        one_play = list(range(25)) + [24] * 8  # 0.5 s at 15 frames a second
        self.assertEqual(sequence, one_play * 4, "three plays are 6.6 s, so a fourth makes 8 s")
        self.assertGreaterEqual(len(sequence) / 15.0, 8.0)

    def test_a_short_one_shot_clip_plays_more_than_three_times_to_reach_8_seconds(self):
        sequence = V.play_sequence(10, 15.0, loop=False)
        self.assertGreaterEqual(len(sequence) / 15.0, 8.0)
        self.assertEqual(len(sequence) % (10 + 8), 0)
        self.assertGreater(len(sequence) // 18, 3)

    def test_a_long_one_shot_clip_still_plays_three_times(self):
        self.assertEqual(len(V.play_sequence(78, 15.0, loop=False)), (78 + 8) * 3)

    def test_the_approval_set_is_one_close_up_per_clip_from_a_raised_camera_over_a_lit_ground(self):
        import inspect

        self.assertFalse(inspect.signature(V.make_videos).parameters["designer"].default, "the designer-size videos are opt-in")
        self.assertFalse(inspect.signature(V.make_videos).parameters["grid"].default)
        self.assertEqual(V.CLOSEUP_ANGLE[1], 20)
        self.assertEqual(set(V.SCENE), {"backdrop", "ground_radius", "ground_lit", "sun_angle", "follow_views", "fit_clip"})
        self.assertEqual(V.SCENE["follow_views"], ["closeup"], "only the close-up follows a unit that travels; the designer view is the game's fixed camera")

    def test_the_users_look_is_opt_in_and_the_reviewers_sheet_keeps_its_magenta(self):
        import weapon_sheets

        self.assertEqual(weapon_sheets.LOOK, {}, "no look is added to a render unless a caller asks")
        self.assertEqual(set(weapon_sheets.OWNER_LOOK), {"backdrop", "ground_radius", "ground_lit", "sun_angle"})
        self.assertTrue(set(weapon_sheets.OWNER_LOOK) < set(V.SCENE))
        self.assertIn("--owner-look", (PIPELINE / "tripo" / "weapon_sheets.py").read_text(encoding="utf-8"))

    def test_each_clip_is_filmed_at_15_frames_a_second_or_more(self):
        import weapon_sheets

        self.assertEqual([weapon_sheets.frame_step(fps) for fps in (30.0, 24.0, 60.0, 120.0, 10.0, 0.0)], [2, 1, 4, 8, 1, 2])
        self.assertIsNone(V.FRAME_STEP, "the default step is each clip's own")

    def test_the_looping_roles_are_idle_move_and_retreat(self):
        self.assertEqual(V.LOOP_ROLES, ("idle", "move", "retreat"))

    def test_a_tile_is_labelled_with_its_time_in_the_clip(self):
        self.assertEqual(V.time_label("attack", {"frame": 31}, 30.0, 5.0, "x"), "attack   1.00 s / 5.00 s   x")

    def test_the_unit_run_and_the_review_request_do_not_make_or_list_videos(self):
        run = (PIPELINE / "tripo" / "unit_run.py").read_text(encoding="utf-8")
        review = (PIPELINE / "review_unit.py").read_text(encoding="utf-8")
        self.assertNotIn("clip_videos", run)
        self.assertNotIn("clip_videos", review)

    def test_only_the_asked_for_frames_are_rendered_and_a_missing_role_is_skipped(self):
        import weapon_sheets

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "u.mesh").write_bytes(b"x")
            for role in ("attack", "idle"):
                (folder / f"u_{role}.anim").write_bytes(b"x")
            self.assertEqual([V.role_of(anim.stem, "u") for anim in V.review_anims(folder, "u")], ["attack", "idle"])
            with self.assertRaises(SystemExit) as stopped:
                V.make_videos(folder, folder / "out", {"entity_scale": 0.8}, ["death", "move"])
            self.assertIn("none of the clips death, move", str(stopped.exception))
        self.assertIn("step", weapon_sheets.render_tiles.__code__.co_varnames)

    def test_the_hand_close_ups_focus_each_hand_bone_from_two_mirrored_views(self):
        self.assertEqual(V.hand_bones(["Hips", "LeftHand", "Weapon", "RightHand", "LeftHandle"]), ["LeftHand", "RightHand"])
        self.assertEqual(V.hand_bones(["Hips", "paw_hand_l", "Tail"]), ["paw_hand_l"], "without the standard names, a bone with hand in its name")
        self.assertEqual(V.hand_bones(["Hips", "Tail"]), [])
        request = V.hand_request(["LeftHand", "RightHand"], 360, 0.22)
        self.assertEqual(request["views"], ["LeftHand_front", "LeftHand_palm", "RightHand_front", "RightHand_palm"])
        self.assertEqual(request["size"], 360)
        self.assertEqual(request["extra"]["view_focus"], {"LeftHand_front": "LeftHand", "LeftHand_palm": "LeftHand",
                                                          "RightHand_front": "RightHand", "RightHand_palm": "RightHand"})
        self.assertEqual(request["extra"]["focus_share"], 0.22)
        angles = request["angles"]
        self.assertEqual(angles["LeftHand_front"][0], -angles["LeftHand_palm"][0], "the palm view mirrors the front view across the body")
        self.assertEqual(angles["LeftHand_front"][0], -angles["RightHand_front"][0], "each hand's front view is from its own side")

    def test_the_renderer_centres_its_camera_on_a_focus_bone_only_when_asked(self):
        text = (PIPELINE / "blender" / "review_render.py").read_text(encoding="utf-8")
        self.assertIn('request.get("view_focus", {}).get(view) or request.get("focus_bone")', text)
        self.assertIn('request.get("focus_share", 0.22)', text)
        self.assertIn("if focus is not None:", text, "a request without the key keeps the old framing")

    @unittest.skipUnless((PIPELINE.parents[1] / "docs" / "3d-units.md").is_file(), "an installed mod without the kit's docs")
    def test_the_hands_sheet_is_made_by_hands_and_by_sheet(self):
        text = (PIPELINE / "tripo" / "clip_videos.py").read_text(encoding="utf-8")
        self.assertIn("if args.hands or args.sheet:", text)
        self.assertIn('"hands_closeup.png"', text)
        self.assertIn("hands_closeup.png", (PIPELINE.parents[1] / "docs" / "3d-units.md").read_text(encoding="utf-8"))

    def test_the_weapon_close_ups_frame_the_whole_weapon_from_three_views_on_its_side(self):
        request = V.weapon_request("RightHand", 0.4, 360)
        self.assertEqual(request["views"], ["RightHand_front", "RightHand_side", "RightHand_high"])
        self.assertEqual(set(request["extra"]["view_focus"].values()), {"RightHand"})
        self.assertAlmostEqual(request["extra"]["focus_share"], V.WEAPON_MARGIN * 0.4)
        self.assertLess(request["angles"]["RightHand_side"][0], 0, "a right-hand weapon is seen from the unit's right")
        self.assertEqual(V.weapon_request("LeftHand", 0.05)["extra"]["focus_share"], V.WEAPON_MIN_SHARE, "a short weapon keeps a readable frame")

    @unittest.skipUnless((PIPELINE.parents[1] / "docs" / "3d-units.md").is_file(), "an installed mod without the kit's docs")
    def test_the_weapon_sheet_is_made_by_weapons_and_by_sheet(self):
        text = (PIPELINE / "tripo" / "clip_videos.py").read_text(encoding="utf-8")
        self.assertIn("if args.weapons or args.sheet:", text)
        self.assertIn("weapon_closeup.png", (PIPELINE.parents[1] / "docs" / "3d-units.md").read_text(encoding="utf-8"))

    def test_a_stand_in_flame_is_not_what_approves_the_fire(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            plan = {"events": [{"role": "attack", "standin": "fire"}, {"role": "death", "standin": "smoke"}]}
            (folder / "unit_effects.json").write_text(json.dumps(plan), encoding="utf-8")
            self.assertIn("FIRE-NEEDS-GAME-CAPTURE", V.fire_note(folder, "unit", ["attack"]))
            self.assertIn("attack", V.fire_note(folder, "unit", ["all"]))
            self.assertIsNone(V.fire_note(folder, "unit", ["death", "idle"]))

    def test_a_geometry_only_folder_is_not_filmed_for_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "GEOMETRY_ONLY.txt").write_text("placeholder\n", encoding="utf-8")
            with mock.patch.object(V, "make_videos") as filmed, self.assertRaises(SystemExit) as refused:
                V.main([str(folder), "--out", str(folder / "videos")])
            self.assertIn("GEOMETRY-ONLY", str(refused.exception))
            filmed.assert_not_called()

    @unittest.skipUnless((PIPELINE.parents[1] / "docs" / "3d-units.md").is_file(), "an installed mod without the kit's docs")
    def test_the_route_names_the_approval_step_and_its_order(self):
        text = (PIPELINE.parents[1] / "docs" / "3d-units.md").read_text(encoding="utf-8")
        self.assertIn("clip_videos.py", text)
        self.assertLess(text.index("automatic checks"), text.index("clip_videos.py"))


if __name__ == "__main__":
    unittest.main()
