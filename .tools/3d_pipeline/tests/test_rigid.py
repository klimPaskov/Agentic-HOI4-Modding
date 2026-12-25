"""Regression cases for the GLB-to-unit command and source-dependent rigid parts."""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import check_unit_files
import preview_mobile
import rigid
import wire_unit
from lib import motorised, static_kinds, static_propellers, static_video
from tripo import static_model


class OfflineCommand(unittest.TestCase):
    def test_partial_build_and_mod_are_untouched(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "unit.glb"
            path.write_bytes(b"glTF\x02\x00\x00\x00")
            partial = root / "model" / "log.txt"
            partial.parent.mkdir()
            partial.write_bytes(b"previous run")
            args = ["tank", str(path), "model", "--work"]
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(rigid.main([*args, temp]), 1)
                self.assertEqual(rigid.main([*args, str(root / "mod" / "build"), "--mod", str(root / "mod"), "--country", "ZZZ"]), 1)
            self.assertIn("already exists", err.getvalue())
            self.assertIn("outside the mod", err.getvalue())
            self.assertEqual(partial.read_bytes(), b"previous run")
            self.assertFalse((root / "mod").exists())

    def test_standalone_plane_uses_the_same_default_airframe_size(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "gfx/entities").mkdir(parents=True)
            (root / "common/units").mkdir(parents=True)
            path = root / "unit.glb"
            path.write_bytes(b"glTF\x02\x00\x00\x00")
            args = ["plane", str(path), "bomber", "--work", temp, "--game", temp]
            with patch.object(rigid.unit_complete, "game_equipment_sprite", return_value=("medium_plane", "airframes")) as lookup, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(rigid.main(args), 1)
            lookup.assert_called_once_with(root.resolve(), "medium_plane_airframe")
            self.assertIn("generic_plane_medium.mesh", err.getvalue())

    def test_scale_follows_the_resolved_sprite_unless_overridden(self):
        args = SimpleNamespace(kind="plane", name="plane", body=Path("body.glb"), front=None, size_reference=None)
        for kind, choices in rigid.SIZE_BY_SPRITE.items():
            args.kind = kind
            for sprite, reference in choices.items():
                contract, _ = static_model.job_contract(rigid.make_job(args, sprite))
                self.assertEqual(Path(contract["size"]["nearest"]["rel"]).stem, reference)
        args.kind, args.size_reference = "plane", "ENG_plane_medium.mesh"
        self.assertEqual(rigid.make_job(args, "medium_plane")["size_reference"], "ENG_plane_medium")

    def test_size_reference_checks_the_whole_path(self):
        relative = "gfx/models/units/tanks/generic_tank_heavy.mesh"
        args = SimpleNamespace(kind="tank", name="tank", body=Path("body.glb"), front=None, game=Path.cwd())
        for path in (relative, str(args.game / relative)):
            args.size_reference = path
            contract, _ = static_model.job_contract(rigid.make_job(args))
            self.assertEqual(contract["size"]["reference_named"], relative)
        args.size_reference = "wrong/generic_tank_heavy.mesh"
        with self.assertRaisesRegex(ValueError, "reference"):
            static_model.job_contract(rigid.make_job(args))

    def test_rejects_an_incompatible_sprite_before_export(self):
        args = SimpleNamespace(kind="tank", sub_unit="destroyer")
        with patch.object(rigid.unit_complete, "game_subunit", return_value=("sprite = destroyer", "ships.txt")):
            with self.assertRaisesRegex(ValueError, "destroyer.*--sub-unit light_armor"):
                rigid.target_sprite(args, Path("."))

    def test_preset_keeps_detail_and_takes_the_requested_scale(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "field gun.glb"
            path.write_bytes(b"glTF\x02\x00\x00\x00")
            args = rigid.arguments(["artillery", str(path), "long_gun", "--work", temp, "--front=-x", "--size-reference", "ENG_artillery.mesh"])
            job = rigid.make_job(args)
            contract, _ = static_model.job_contract(job)
            self.assertEqual(job["front"], "-x")
            self.assertTrue(contract["size"]["reference_named"].endswith("ENG_artillery.mesh"))
            self.assertEqual(job["detail_triangles"], 8000)

    def test_can_only_install_a_named_country_unit(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            rigid.arguments(["motorised", "truck.glb", "truck", "--work", "build", "--mod", "example"])

    def test_existing_sound_survives_without_new_events(self):
        result = dict(dry_run=True, stem="unit", mod_root="example", plan=[], counters=[],
                      subunit=dict(sprite="motorized", subunits=[], missing_localisation=[]),
                      sound=dict(already={"move": ["engine"]}, events=[]), warnings=[], errors=[], verdict="pass")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            wire_unit.print_text(result)
        self.assertIn("existing entity sounds: move engine", out.getvalue())
        self.assertIn("new sound events: none", out.getvalue())

    def test_only_an_attached_mesh_without_a_rig_or_states_can_omit_its_roles(self):
        entities = {
            "horse": SimpleNamespace(pdxmesh="horse", attaches=[("saddle", "rider", 1)], name="horse", states=["idle"]),
            "rider": SimpleNamespace(pdxmesh="rider", attaches=[("hand", "lance", 2)], name="rider", states=[]),
            "lance": SimpleNamespace(pdxmesh="lance", attaches=[], name="lance", states=[]),
        }
        lookup = SimpleNamespace(mod=SimpleNamespace(entities=entities), find_file=lambda path: path)
        meshes = [SimpleNamespace(name=name, file=name, animations=[]) for name in entities]
        with patch("lib.pdx_binary.read", side_effect=lambda path: path), patch(
            "lib.pdx_binary.summarize_mesh", side_effect=lambda path: SimpleNamespace(bones=[] if path == "lance" else ["root"])
        ):
            self.assertEqual(check_unit_files.rigid_attachments(meshes, lookup), {"lance"})
            entities["rider"].attaches.clear()
            self.assertFalse(check_unit_files.rigid_attachments(meshes, lookup))


class Tank(unittest.TestCase):
    def test_welded_hull_cannot_sink_in_a_middle_death_frame_or_pass_without_weights(self):
        mesh = SimpleNamespace(
            bones=["hull", "tracks"], parents=[-1, 0],
            positions=np.array([[0., 0., 0.], [1., 0., 1.], [0., 1., 0.]]),
            joints=np.zeros((3, 1), dtype=int), weights=np.ones((3, 1)))
        contract = dict(kind="vehicle", parts=dict(body="hull", tracks="tracks"),
                        rules=dict(move_ground=dict(max_share=0.0768)))
        args = mesh, np.ones(3, dtype=bool), [Path("unit_death.anim")], contract
        matrices = np.tile(np.eye(4), (3, 2, 1, 1))
        with patch("lib.pdx_deform.load_anim", return_value=SimpleNamespace(frames=3)), \
                patch("lib.pdx_deform.skinning_matrices", return_value=matrices):
            matrices[1, 0, 1, 3] = -.033
            self.assertIn("frame 2", static_kinds._track_ground(*args)[0][2])
            matrices[1, 0, 1, 3] = .009
            self.assertEqual(static_kinds._track_ground(*args), [])
            mesh.weights[:] = 0.
            self.assertIn("No weighted", static_kinds._track_ground(*args)[0][2])

    def test_traverse_alone_does_not_disable_a_tank_and_a_blocked_gun_requires_a_tilt(self):
        mesh = SimpleNamespace(
            bones=["hull", "turret", "gun"], collision=np.zeros(3, dtype=bool),
            positions=np.eye(3), joints=np.arange(3)[:, None], weights=np.ones((3, 1)),
            inverse_bind=np.tile(np.eye(4), (3, 1, 1)))
        parts = dict(body="hull", turret="turret", barrel="gun")
        matrices = np.tile(np.eye(4), (3, 3, 1, 1))
        matrices[-1, 1:, :3, :3] = static_kinds.quaternion_matrix([1., 0., 1., 0.])
        self.assertFalse(static_kinds.tank_end(mesh, matrices, parts)[1])
        # A gun which swings up instead of down cannot count as a droop.
        pitch = static_kinds.quaternion_matrix([1., .25, 0., 0.])
        original = matrices[-1, 1, :3, :3]
        matrices[-1, 2, :3, :3] = original @ pitch
        self.assertFalse(static_kinds.tank_end(mesh, matrices, parts)[1])
        matrices[-1, 2, :3, :3] = original @ pitch.T
        self.assertTrue(static_kinds.tank_end(mesh, matrices, parts)[1])
        worlds = [{"hull": np.eye(4)} for _ in range(50)]
        self.assertFalse(static_kinds.settle_wreck(worlds, [25.]))
        self.assertTrue(static_kinds.settle_wreck(worlds, [2.]))
        plate = np.array([[-1., 0., 0.], [1., 0., 0.], [0., 0., 2.]])
        static_kinds.ground_tank(worlds, {"hull": plate}, False)
        end = worlds[-1]["hull"]
        self.assertAlmostEqual(static_kinds._apply(end, plate)[:, 2].min(), 0.)
        matrices[-1] = end[[0, 2, 1, 3]][:, [0, 2, 1, 3]]
        description, passed = static_kinds.tank_end(mesh, matrices, parts)
        self.assertTrue(passed)
        self.assertIn("13.0 degrees", description)

    def test_move_roll_stays_visible_without_losing_contact_or_shifting_the_turret(self):
        body = np.eye(4)
        body[:3, :3] = static_kinds.quaternion_matrix([1., 0., 0.02, 0.])
        body[2, 3] = -0.15
        swivel = np.eye(4)
        swivel[2, 3] = 2.
        pose = {"body": body, "gun": body @ swivel}
        feet = np.array([[-2., 0., 0.], [2., 0., 0.], [0., 0., 3.]])
        static_kinds.ground_tank([pose], {"body": feet}, True)
        low = static_kinds._apply(pose["body"], feet[:2])[:, 2]
        self.assertAlmostEqual(float(low.min()), 0.)
        self.assertTrue(0 < low.max() < 0.04)
        np.testing.assert_allclose(np.linalg.inv(pose["body"]) @ pose["gun"], swivel, atol=1e-8)

    def test_disabled_gun_falls_only_after_traverse_and_clears_the_deck(self):
        points = np.array([[-.1, -2., 1.], [.1, -2., 1.], [0., 0., 1.],
                           [-1., -3., .5], [1., -3., .5], [0., 0., .5]])
        yaw = static_kinds.wreck_yaw(57, (0., 0.))
        yaw[:28] = np.linspace(-20., -1., 28)
        drop = static_kinds.dropped_gun(points, np.array([[0, 1, 2]]), np.array([[3, 4, 5]]),
                                         points[2], points[2], yaw)
        self.assertTrue(np.all(drop[:29] == 0))
        self.assertTrue(10 < drop.max() < 15)
        self.assertTrue(10 < drop[-1] < drop.max())

    def test_tread_shader_follows_two_ground_strips_and_rejects_a_flat_base(self):
        points, triangles = [], []
        def strip(left, right, contour):
            start = len(points)
            for y, z in contour:
                points.extend([[left, y, z], [right, y, z]])
            for a in range(start, len(points) - 2, 2):
                triangles.extend([[a, a + 1, a + 2], [a + 1, a + 2, a + 3]])

        rim = [(-3., 1.), (-3.1, .6), (-3., .3), (-2.8, .1), (-2.5, 0.)]
        for side in (-1, 1):
            strip(side, 1.5 * side, rim + [(-y, z) for y, z in reversed(rim)])
        strip(-1., 1., [(-2., 3.), (2., 3.)])
        selected = static_kinds.fused_tread_faces(np.array(points), np.array(triangles))
        self.assertEqual(selected, list(range(len(triangles) - 2)))
        strip(-1., 1., [(-2., 0.), (2., 0.)])
        self.assertFalse(static_kinds.fused_tread_faces(np.array(points), np.array(triangles)))

    def test_metallic_fit_keeps_the_gradient_and_leaves_dim_materials_alone(self):
        source = Image.fromarray(np.arange(256, dtype=np.uint8).reshape(16, 16))
        fitted = static_model.fit_metallic(source, {})
        self.assertLessEqual(np.percentile(np.asarray(fitted), 95), 112.5)
        self.assertGreater(len(np.unique(fitted)), 100)
        self.assertIs(static_model.fit_metallic(fitted, {}), fitted)

    def test_only_a_turret_fit_error_can_trigger_a_fixed_hull_rebuild(self):
        error = {"rule": "STATIC-PART-CLIP", "message": "the turret and the chassie pass through each other"}
        verdict = {"findings": [error], "findings_total": 1}
        self.assertTrue(static_model.turret_fit_failed(verdict))
        self.assertFalse(static_model.turret_fit_failed(dict(verdict, findings_total=2)))
        self.assertFalse(static_model.turret_fit_failed(dict(verdict, findings=[dict(error, rule="STATIC-LANDING")])))
        self.assertFalse(static_model.turret_fit_failed(dict(verdict, findings=[dict(error, message="the wheel clips")])))

    def test_only_a_detached_turret_must_land_independently(self):
        mesh = SimpleNamespace(
            bones=["hull", "turret"], positions=np.array([[0., 0., 0.], [0., 2., 0.], [0., 2., 1.], [1., 2., 0.]]),
            joints=np.array([[0], [1], [1], [1]]), weights=np.ones((4, 1)), inverse_bind=np.tile(np.eye(4), (2, 1, 1)))
        matrices = np.tile(np.eye(4), (3, 2, 1, 1))
        matrices[-1, :, 1, 3] = 0.05
        args = mesh, np.ones(4, dtype=bool), [Path("unit_death.anim")], {"mounts": {"turret": "hull"}}
        with patch("lib.pdx_deform.load_anim"), patch("lib.pdx_deform.skinning_matrices", return_value=matrices):
            self.assertEqual(static_kinds._landing(*args), [])
            matrices[-1, 1, :3, :3] = [[0., 0., 1.], [0., 1., 0.], [-1., 0., 0.]]
            self.assertEqual(static_kinds._landing(*args), [])
            matrices[-1, 1, 0, 3] = 2.
            self.assertEqual(static_kinds._landing(*args)[0][0], "STATIC-LANDING")

    def test_wreck_stops_within_clearance_and_stays_there(self):
        yaw = static_kinds.wreck_yaw(57, (-20., 45.))
        self.assertEqual(yaw[0], 0.)
        self.assertTrue(np.all(np.diff(yaw) >= 0))
        self.assertTrue(np.all(yaw[28:] == 0.85 * 45.))
        self.assertEqual(static_kinds.wreck_yaw(57, (-180., 30.))[-1], -68.)


class Movie(unittest.TestCase):
    def test_only_visible_pose_matches_reuse_pixels_and_clock_still_changes(self):
        clip = static_video.Pose.__new__(static_video.Pose)
        clip.frames, clip.fps, clip.role, clip.height = 3, 30, "idle", 1.
        clip.matrices = np.tile(np.eye(4), (3, 2, 1, 1))
        clip.active, clip.scrolling = [0], False
        clip.matrices[1, 1, 0, 3] = 1.  # an unweighted locator
        clip.matrices[2, 0, 0, 3] = 1.
        clip.parts = lambda k: [(np.array([[float(k == 2), 0., 0.]]),)]
        size = 180
        def render(scene, *_args, **_kwargs):
            return Image.new("RGB", (size, size), (int(100 + scene[0][0][0, 0] * 100), 0, 0))

        with patch.object(preview_mobile.raster, "raster", side_effect=render) as raster:
            cached = list(preview_mobile.frames(clip, size, 1))
            self.assertEqual(raster.call_count, 2 * len(preview_mobile.VIEWS))
            clip.scrolling = True
            self.assertFalse(clip.same_pose(1))
            full = list(preview_mobile.frames(clip, size, 1))
            self.assertEqual(raster.call_count, 5 * len(preview_mobile.VIEWS))
        self.assertEqual(cached, full)
        self.assertNotEqual(cached[0], cached[1])
        header = preview_mobile.HEADER * size * 3 * len(preview_mobile.VIEWS)
        self.assertEqual(cached[0][header:], cached[1][header:])
        self.assertNotEqual(cached[1][header:], cached[2][header:])


class FieldGun(unittest.TestCase):
    def test_towing_lifts_both_spades_on_the_worst_frame(self):
        body = np.array([[-1., 4., 0.], [1., 4., 0.]])
        wheels = np.array([[0., 0., 0.]])
        centre = np.array([0., 0., 1.])
        worlds = [dict(body=np.eye(4), wheels=np.eye(4)) for _ in range(2)]
        worlds[-1]["body"][2, 3] = -0.10
        pitch = static_kinds.tow_pitch(body, wheels, centre, 1., worlds, "body", "wheels")
        self.assertAlmostEqual(1. + 4. * np.sin(pitch) - 1.10 * np.cos(pitch), .32)
        self.assertEqual(static_kinds.tow_pitch(body * .2, wheels, centre, 1., worlds, "body", "wheels"), 0.)


class Truck(unittest.TestCase):
    def test_reduction_prioritises_the_hub_before_the_cover(self):
        points = np.array([[0., 0., 0.], [1., 3., 2.], [0., 2., 2.], [0., 3., 2.], [1., 0., .5]])
        faces = np.array([[0, 1, 4], [1, 2, 3]])
        axle = dict(centre=np.array([.85, 0., .5]), radius=.5, side=1)
        self.assertEqual(motorised.detail_vertices(points, faces, [axle], 6), [4])

    def test_tandem_at_back_with_and_without_quarter_turn(self):
        points = np.array([[x, y, z] for x in (-1, 1) for y in (-3, 1, 2) for z in (0, 0.01)] +
                          [[1, -4, 2], [-1, 4, 2]])
        for turns in range(4):
            facing = static_kinds.facing_quarter_turns(static_kinds.rotate_quarter_turns(points, turns), "motorised")
            self.assertEqual((turns + facing) % 4, 0)

    def test_suspension_respects_mudguard_and_wheels_loop(self):
        wheels = {"wheel": {"centre": [1., 0., 1.], "radius": 1.}}
        body = {"q": [[1., 0., 0., 0.]] * 3, "d": [[0., 0., 1.], [0., 0., .7], [0., 0., 1.]]}
        clip = {"bones": {"chassi": body}, "wheel_spin": {"degrees": np.linspace(0, 709, 21), "radius": 1.}}
        motorised.prepare_clip(clip, "move", wheels)
        self.assertAlmostEqual(clip["wheel_spin"]["degrees"][-1], 720)
        motorised.suspension_share(body, [0., 0., 0.], wheels, np.array([[1., 0., 2.1]]))
        self.assertAlmostEqual(body["d"][1][2], -.08)

    def test_half_axle_is_an_error(self):
        wheels = [{"centre": [x, y, 0.5], "radius": .5} for x in (-1, 1) for y in (-2, 1)]
        self.assertFalse(motorised.axle_problem(wheels, 0))
        self.assertIn("complete axles", motorised.axle_problem(wheels[:-1], 0))

    def test_disc_fit_ignores_the_continuous_bed_above_two_or_three_axles(self):
        rule = static_kinds.kind_contract("motorised")["rules"]["wheels"]
        angle = np.linspace(0, 2 * np.pi, 160)
        for axles in ((-2.1, 1.8), (-2.1, 1., 2.2)):
            points = [[-1.1, -3.2, 1.1], [1.1, 3.2, 2.6]]
            for side in (-1, 1):
                points.extend([[side, y, 1.1] for y in np.linspace(-3.2, 3.2, 250)])
                for axle in axles:
                    for x in (.7, .85, 1.):
                        points.extend(np.stack([np.full(len(angle), x * side), axle + .5 * np.cos(angle), .5 + .5 * np.sin(angle)], axis=1))
            found = motorised.fitted_axles(np.array(points), rule)
            self.assertEqual(len(found), 2 * len(axles))
            for wheel, along in zip(found, np.repeat(axles, 2)):
                self.assertAlmostEqual(wheel["centre"][1], along, delta=.015)
                self.assertAlmostEqual(wheel["radius"], .5, delta=.015)


class WingDiscs(unittest.TestCase):
    def test_twin_spinner_axes_come_from_blades_and_reject_single_or_round_cowlings(self):
        points = [[-10, 4, 0], [10, 4, 0], [0, 15, 2]]
        for x in (-3.5, 3.5):
            for a in np.linspace(0, 2 * np.pi, 30):
                for y in np.linspace(0, 1.3, 25):
                    points.append([x + .4 * np.cos(a), y, 3 + .4 * np.sin(a)])
        self.assertFalse(static_propellers.wing_discs(np.array(points)))
        for x in (-3.5, 3.5):
            for a in np.arange(3) * 2 * np.pi / 3:
                for r in np.linspace(.4, 2., 90):
                    points.append([x + r * np.cos(a), .8 + .1 * r * np.sin(a), 3 + r * np.sin(a)])
            discs = static_propellers.wing_discs(np.array(points))
            self.assertEqual(len(discs), 2 if x > 0 else 0)
        self.assertAlmostEqual(discs["propeller"]["axis"][2], -.1, places=2)
