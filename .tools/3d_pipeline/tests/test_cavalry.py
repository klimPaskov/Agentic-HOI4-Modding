"""Mounted unit checks run on the kit's soldier, generated geometry and temporary files."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from armed.soldier import Stop
from cavalry import cavalry, check, fall, gaits, horse, inputs, preview, register, rider, stirrups
from lib import pdx_deform as deform, skin_normals, unit_sounds


class Cavalry(unittest.TestCase):
    def test_tail_mask_excludes_a_hind_hoof_across_a_uv_seam(self):
        # The hair hangs between the legs. Its tip and the left hoof share x and y.
        p = np.array([[.05, .40, .01], [.06, .40, .05], [.06, .42, .05],
                      [.06, .40, .05], [.05, .41, .18], [.06, .42, .22],
                      [-.12, .20, .04], [-.10, .20, .05], [-.12, .20, .23],
                      [.05, .40, .13], [.02, .44, .17], [.03, .44, .30],
                      [.04, .40, .53]])
        faces = np.array([[0, 1, 2], [3, 4, 5], [6, 7, 8], [9, 10, 11],
                          [5, 12, 4], [11, 12, 10]])
        lm = {"height": 1., "belly_z": .42, "legs": {
            "Rear_Left": {"lower": p[1]}, "Rear_Right": {"lower": p[6]}}}
        np.testing.assert_array_equal(horse.hind_skin(p, faces, lm), np.arange(9))

    def test_horse_skin_is_checked_in_map_units(self):
        p = np.array([[0., 0., 0.], [.01, 0., 0.], [0., .02, 0.]])
        mesh = SimpleNamespace(positions=p, height=1., triangles=np.array([[0, 1, 2]]))
        edges, limit = check.mount_edges(mesh, .4)
        posed = p * .4
        self.assertEqual(check.torn_edges(posed, edges, limit), 0)
        posed[2, 0] += .4 * .11
        self.assertEqual(check.torn_edges(posed, edges, limit), 2)

    def test_plate_gap_uses_surfaces_even_when_the_support_has_no_vertex_under_the_sole(self):
        foot = np.array([[[-.025, .004, -.025], [0., .004, .025], [.025, .004, -.025]]])
        plate = np.array([[[-.09, -.003, -.06], [0., -.003, .075], [.09, -.003, -.06]]])
        self.assertAlmostEqual(stirrups.plate_gap(foot, plate, 1.), .007)
        self.assertTrue(np.isinf(stirrups.plate_gap(foot, plate + [.11, 0., 0.], 1.)))

    def test_boot_clears_the_flank_at_heel_as_well_as_toe(self):
        # The toe is outboard. Only the heel cuts through the inclined saddle blanket.
        cloth = np.array([[[.25, .4, .2], [.15, .4, -.2], [.2, .8, 0.]]])
        toe, heel = np.array([[.2, .5, -.1], [.2, .5, .1]])
        for sign in (-1, 1):
            reflect = np.array([sign, 1, 1])
            self.assertAlmostEqual(stirrups.flank_gap(toe[None] * reflect, cloth * reflect, sign), .025)
            self.assertAlmostEqual(stirrups.flank_gap([toe, heel] * reflect, cloth * reflect, sign), -.025)

    def test_flank_contact_ignores_the_lowest_iron_on_an_older_rig(self):
        names = ["Pelvis", "Spine", "Spine", "Rear_Left"]
        y = np.array([.14, 0., .087, .15])
        self.assertEqual(y[horse.torso_vertices(names, [1])].min(), .087)
        with self.assertRaises(Stop):
            horse.torso_vertices(names, [0, 1, 2])

    def test_loaded_stirrup_folds_only_after_the_boot_leaves(self):
        hinge = SimpleNamespace(head=(0, 0, 4), tail=(0, 0, 3))
        irons = dict.fromkeys(["Stirrup_Left", "Stirrup_Right"], hinge)
        layout = SimpleNamespace(names=irons.keys, bone=irons.get, landmarks={"death": {"roll": -92}})
        rows = {}
        gaits.fold_iron(layout, rows, .40)
        self.assertEqual(rows["__leather__"], ("Stirrup_Right", 0.))
        self.assertFalse(any(angle for _, angle in rows["Stirrup_Right"]))
        gaits.fold_iron(layout, rows, 1.)
        self.assertGreater(rows["__leather__"][1], 0.)
        self.assertLess(rows["Stirrup_Right"][0][1], 0.)
        self.assertNotIn("Stirrup_Left", rows)

    def test_strike_is_measured_relative_to_the_saddle(self):
        # The horse alone carries the hand forward. The lance must advance in the rider's pose too.
        turns = np.repeat(np.eye(4)[None], 14, axis=0)
        turns[:, 2, 3] = -np.linspace(0, .8, len(turns))
        pose = SimpleNamespace(saddles=turns, rs=1., fps=30., rider=SimpleNamespace(height=1.))
        frames = np.repeat(np.eye(4)[None, None], len(turns), axis=0)
        clip = SimpleNamespace(name="attack", M=frames)
        report = object.__new__(check.Check)
        report.bones = ["Weapon"]
        report.gun = {"line": [0., 0., -1.]}
        report.note, report.seen = {}, {}
        report.joint = lambda m, _: m[0, :3, 3]
        report.thrust(pose, clip)
        self.assertIn(("attack", "weak lance thrust, hand advance %"), report.seen)
        report.seen.clear()
        frames[:, 0, 2, 3] = [-.34 * rider.charge(t)[1] for t in np.linspace(.28, .62, len(frames))]
        report.thrust(pose, clip)
        self.assertFalse(report.seen)
        self.assertGreater(report.note["lance hand thrust %"], 30.)

    def test_fallen_shield_rolls_up_and_out_without_leaving_the_forearm(self):
        body = object.__new__(fall.C.Body)
        body.i = {"RightArm": 0, "LeftArm": 1, "LeftForeArm": 2, "LeftHand": 3, "Shield": 4}
        body.kids = [[], [2], [3], [4], []]
        body.rest = np.repeat(np.eye(4)[None], 5, axis=0)
        body.rest[:, :3, 3] = [[-.1, 0, 0], [.1, 0, 0], [.1, 0, .2], [.1, 0, .4], [.2, 0, .3]]
        body.ib = np.linalg.inv(body.rest)
        body.P, body.lead = np.array([[.2, 0., .3]]), np.array([4])
        end = body.rest.copy()
        fall.roll_shield(body, end)
        self.assertAlmostEqual(end[3, 0, 3], .5)
        self.assertGreater(end[4, 1, 3], .09)
        np.testing.assert_allclose(end[4] @ body.ib[4], end[2] @ body.ib[2], atol=1e-8)

    def test_lance_falls_butt_first_then_rests_on_the_ground(self):
        points = np.array([[0., 0., 0.], [0., 1.5, 0.], [.2, 0., 0.]])
        body = SimpleNamespace(i={"Weapon": 0}, lead=np.array([0, 0, 1]), P=points, H=1.,
                               shaft=(None, np.array([0., 1., 0.]), 1.5), rest=[np.eye(4)], ib=[np.eye(4)],
                               skin=lambda frame: points)
        frames = [[np.eye(4)] for _ in range(25)]
        for frame in frames:
            frame[0][1, 3] = .48
        fall.release(body, frames, 1, 1)
        ends = np.array([points[:2] @ f[0][1, :3] + f[0][1, 3] for f in frames])
        self.assertGreater(ends[1, 0] - ends[7, 0], .16)
        self.assertGreater(ends[7, 1], 1.)
        self.assertGreaterEqual(ends.min(), -1e-8)
        np.testing.assert_allclose(ends[-5:], 0., atol=1e-8)

    def test_lance_clears_the_widest_knee_pose_over_the_whole_stride(self):
        body = SimpleNamespace(i={"RightLeg": 0, "RightUpLeg": 1, "Weapon": 2}, H=1.,
                               lead=np.array([0, 1]), ib=[np.eye(4)] * 3,
                               shaft=(np.zeros(3), np.array([0., 1, 0]), 1.),
                               skin=lambda frame: np.array([[frame[0], .6, 0], [-.3, 1.2, 0]]))
        frames = [[x, None, np.eye(4)] for x in [.2, -.01, .1]]
        self.assertAlmostEqual(rider.clearance(body, frames), .026)

    def test_correct_inverted_normals_before_building_uv_tangents(self):
        p = np.array([[0., 0, 0], [1., 0, 0], [0., 1, 0], [0., -1, 0]])
        faces = np.array([[0, 1, 2], [0, 1, 3]])
        old = np.tile([0., 0, -1], (4, 1))
        fixed = skin_normals.outward(p, old, faces)
        np.testing.assert_array_equal(old[:, 2], [-1, -1, -1, -1])
        np.testing.assert_array_equal(fixed[:, 2], [-1, -1, 1, -1])
        ta = skin_normals.tangents(p, fixed, p[:, :2], faces)
        np.testing.assert_array_equal(ta[:, 0], np.ones(4))
        np.testing.assert_array_equal(ta[:, 3], fixed[:, 2])

    def test_rider_height_uses_both_entity_scales(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            name = "hussar"
            out = register.entity("AAA_cavalry_entity", "hussar_horse", "hussar_rider_entity", 1.)
            (folder / "hussar.asset").write_text(out, encoding="utf-8")
            (folder / "hussar_rider.asset").write_text(
                'entity = { name = "weapon" scale = 1 }\nentity = { name = "hussar_rider_entity" scale = 0.8 }', encoding="utf-8")
            mount = preview.scale_of(folder, name, "AAA_cavalry_entity")
            rider = preview.scale_of(folder, name + "_rider", "hussar_rider_entity")
            self.assertAlmostEqual(mount * rider * 7.35, 3.822)

    def test_bad_mount_and_rifle_shield_are_refused_before_build(self):
        soldier, rifle = (PIPELINE / "armed/example" / f"{name}.glb" for name in ("soldier", "rifle"))
        with tempfile.TemporaryDirectory() as root:
            work = Path(root) / "build"
            args = cavalry.parser().parse_args([str(soldier), "hussar", str(rifle), "--mount", str(soldier), "--work", str(work)])
            with self.assertRaisesRegex(Stop, "unrigged horse"):
                cavalry.build(args)
            self.assertEqual(args.weapon_class, "rifle")
            args.shield = rifle
            with self.assertRaisesRegex(Stop, "both hands"):
                cavalry.build(args)
            self.assertFalse(work.exists())

    def test_plain_grip_selects_a_lance(self):
        self.assertEqual(inputs.weapon_class({"nodes": [{"name": "grip"}]}, "auto"), "lance")
        with self.assertRaisesRegex(Stop, "fore"):
            inputs.weapon_class({"nodes": [{"name": "muzzle"}]}, "auto")

    def test_seat_intersects_faces_and_skips_a_low_back_behind_the_rim(self):
        # The lowest point is behind the saddle. The actual hollow has no vertices along the centreline.
        shape = [(-.5, .82), (-.29, .89), (-.14, 1.), (-.05, .8), (.01, .81), (.09, .96), (.16, .71), (.5, .78)]
        p = np.array([(x, y, z) for y, z in shape for x in (-.12, .12)])
        triangles = np.array([face for k in range(0, len(p) - 2, 2) for face in ((k, k + 1, k + 2), (k + 2, k + 1, k + 3))])
        lm = {"front_y": -.5, "rear_y": .5, "centre_x": 0., "height": 1., "back_z": .9}
        np.testing.assert_allclose(horse.seat(p, triangles, lm), [0, -.05, .8], atol=.009)

    def test_asymmetric_stirrups_keep_their_own_treads(self):
        lm = {"height": 1., "saddle": np.array([0., .05, .8]), "belly_z": .36}
        bar = np.array([(x, y, z) for x in (.15, .16) for y in (-.07, -.02) for z in (.41, .43)])
        p = np.vstack((bar, bar * [-1, 1, 1] + [-.03, .04, .02]))
        treads = horse.irons(p, lm)
        np.testing.assert_allclose(treads["Left"], [.155, -.045, .43])
        np.testing.assert_allclose(treads["Right"], [-.185, -.005, .45])
        with self.assertRaisesRegex(Stop, "both stirrups"):
            horse.irons(bar, lm)
        with self.assertRaisesRegex(Stop, "both stirrups"):
            horse.irons(p * [.65, 1., 1.], lm)

    def test_mismatched_clips_do_not_loop_independently(self):
        data = [(deform.Animation(30, 21, {}), None), (deform.Animation(30, 26, {}), None)]
        with patch.object(preview, "clip_data", side_effect=data):
            with self.assertRaisesRegex(ValueError, "different frame"):
                preview.Mounted("move", {"horse": None, "rider": None}, {"horse": (None,), "rider": (None,)}, (.65, .8))

    def test_mount_is_the_cavalry_entity_and_each_action_has_its_own_name(self):
        block = register.entity("AAA_cavalry_entity", "hussar_horse", "hussar_rider_entity", 1.)
        self.assertIn('Saddle_Node = "hussar_rider_entity"', block)
        self.assertIn('pdxmesh = "hussar_horse_mesh"', block)
        self.assertFalse(unit_sounds.sound_findings(block))
        for role in ("idle", "move", "defend", "attack", "retreat", "death"):
            self.assertIn(f'name = "{role}" animation = "{role}"', block)


if __name__ == "__main__":
    unittest.main()
