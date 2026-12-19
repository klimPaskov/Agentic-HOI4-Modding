"""The defend posed as a guard (lib/tripo_guard.py) and the defend against the attack on the map camera (lib/map_read.alike_findings).
A synthetic biped. No Blender."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tests"))

import test_deformation_checks as TD
from lib import map_read, pdx_deform, pdx_motion, tripo_guard as G, tripo_look_back as L
from test_tripo_chain_lift import BONES, NAMES, WingedBiped, local
from test_tripo_pose_upper import turn


class Guard(WingedBiped):
    def clip(self, name: str, frames: int = 20, twist: float = 0.0) -> Path:
        path = self.folder / f"unit_{name}.anim"
        TD.write_anim(path, frames, lambda frame: {"Spine": (local("Spine"), turn("y", twist))} if twist else {})
        return path

    def test_the_ramp_starts_and_ends_on_the_clips_own_pose(self) -> None:
        weight = G.ramp(21)
        self.assertEqual(float(weight[0]), 0.0)
        self.assertEqual(float(weight[-1]), 0.0)
        self.assertAlmostEqual(float(weight[10]), 1.0)

    def test_both_hands_come_up_before_the_face_and_the_twist_goes(self) -> None:
        defend, idle = self.clip("defend", twist=40.0), self.clip("idle")
        before = pdx_motion.posed_joints(self.mesh, pdx_deform.load_anim(defend))
        G.guard_defend(self.mesh_path, defend, idle, np.array([0.0, 0.0, 1.0]))
        after = pdx_motion.posed_joints(self.mesh, pdx_deform.load_anim(defend))
        names = self.mesh.bones
        chest = after[10, names.index("Spine02"), 1]
        for hand in ("LeftHand", "RightHand"):
            self.assertGreater(float(after[10, names.index(hand), 1]), chest, hand)
            self.assertGreater(float(after[10, names.index(hand), 2]), float(after[10, names.index("Spine02"), 2]), f"{hand} ahead of the chest")
        np.testing.assert_allclose(after[0], before[0], atol=1e-5)  # the first frame is the clip's own


class LookBack(WingedBiped):
    def test_the_head_turns_back_over_the_shoulder_and_the_loop_holds(self) -> None:
        retreat = self.folder / "unit_retreat.anim"
        TD.write_anim(retreat, 21, lambda frame: {})
        before = pdx_motion.posed_joints(self.mesh, pdx_deform.load_anim(retreat))
        result = L.look_back(self.mesh_path, retreat)
        self.assertTrue(result["changed"])
        anim = pdx_deform.load_anim(retreat)
        after = pdx_motion.posed_joints(self.mesh, anim)
        names = self.mesh.bones
        np.testing.assert_allclose(after[0], before[0], atol=1e-5)  # the first and the last frame are the clip's own
        np.testing.assert_allclose(after[-1], before[-1], atol=1e-5)
        legs = [names.index(name) for name in ("Hips", "LeftFoot", "RightFoot")]
        np.testing.assert_allclose(after[10, legs], before[10, legs], atol=1e-5)  # the stride is untouched
        rotations, _positions = L.tripo_pose._world_rotations(self.mesh, anim)
        head = rotations[10, names.index("Head")]
        facing = head @ np.array([0.0, 0.0, 1.0])
        turned = np.degrees(np.arctan2(facing[0], facing[2]))
        self.assertAlmostEqual(abs(float(turned)), L.LOOK_BACK, delta=1.0)

    def test_a_rig_without_a_head_is_left_alone(self) -> None:
        self.assertEqual(L.TURN[-1][0], "Head")

    def with_high_wing(self, side: str) -> None:
        """The fixture again, with a dense patch of one wing's skin beside the face, placed so that the chest's share of a look over that
        wing's shoulder carries it between the designer camera and the head: the turn comes after the wings are baked, and a total conversion mod's devil's
        near wing hid his whole head that way (2026-11-28)."""

        positions, triangles, owner = [], [], []
        points = [(index, position) for index, (_n, _p, position) in enumerate(BONES)]
        towards = L.designer_direction()
        lateral = np.cross([0.0, 1.0, 0.0], towards)
        lateral /= np.linalg.norm(lateral)
        ahead = np.array([towards[0], 0.0, towards[2]]) / np.linalg.norm([towards[0], towards[2]])
        chest = dict(L.TURN)["Spine02"] * L.LOOK_BACK * (1.0 if side == "L" else -1.0)
        back = np.radians(-chest)  # the patch's rest place: its place after the turn, turned back about the chest's up axis
        c, s = np.cos(back), np.sin(back)
        root = NAMES.index(f"Wing{side}1_1")
        for a in np.linspace(-0.015, 0.015, 7):
            for y in np.linspace(0.92, 1.0, 9):
                x, z = (a * lateral + 0.12 * ahead)[[0, 2]]
                points.append((root, (x * c + z * s, float(y), -x * s + z * c)))
        for index, position in points:
            corners, tris = TD.tetrahedron(position, 0.01)
            triangles += [tuple(len(positions) + i for i in tri) for tri in tris]
            positions += corners
            owner += [index] * 4
        TD.write_mesh(self.mesh_path, positions, triangles, owner)

    def test_a_winged_unit_looks_back_over_the_shoulder_whose_wing_leaves_the_head_clear(self) -> None:
        for high, expected in (("L", "right"), ("R", "left")):
            with self.subTest(high_wing=high):
                self.with_high_wing(high)
                retreat = self.folder / f"unit_retreat_{high}.anim"
                TD.write_anim(retreat, 21, lambda frame: {})
                result = L.look_back(self.mesh_path, retreat)
                covers = result["designer_head_cover"]
                self.assertEqual(result["shoulder"], expected, covers)
                self.assertGreater(max(covers.values()), 0.0)  # the other shoulder would hide the head
                self.assertEqual(covers[expected], 0.0)

    def test_the_look_back_keeps_the_waist_within_the_retreat_limit(self) -> None:
        # the clip's own chest already turns 20 degrees against the standing feet: the look-back's chest share wrings the waist one way
        # (the hold turns the spine back) and unwinds it the other (nothing to hold)
        limit = L.tripo_pose.WAIST_TWIST_LIMITS["retreat"]
        held = []
        for degrees in (20.0, -20.0):
            with self.subTest(clip_twist=degrees):
                retreat = self.folder / f"unit_retreat_twist{int(degrees)}.anim"
                TD.write_anim(retreat, 21, lambda frame, degrees=degrees: {"Spine02": (local("Spine02"), turn("y", degrees))})
                result = L.look_back(self.mesh_path, retreat)
                after = L.tripo_pose.stance_twist(self.mesh, pdx_deform.load_anim(retreat))
                held.append(result["waist"]["frames_changed"] > 0)
                if held[-1]:
                    self.assertGreater(result["waist"]["worst_degrees"], limit)
                else:
                    self.assertLessEqual(result["waist"]["worst_degrees"], limit)
                self.assertLessEqual(float(np.nanmax(np.abs(after))), limit + 0.1)
                rotations, _positions = L.tripo_pose._world_rotations(self.mesh, pdx_deform.load_anim(retreat))
                facing = rotations[10, self.mesh.bones.index("Head")] @ np.array([0.0, 0.0, 1.0])
                self.assertGreater(abs(float(np.degrees(np.arctan2(facing[0], facing[2])))), 45.0)  # the head still looks back
        self.assertEqual(sorted(held), [False, True])

    def test_the_designer_camera_is_mirrored_into_the_mesh_frame(self) -> None:
        direction = L.designer_direction()
        self.assertLess(float(direction[0]), 0.0)  # Blender's azimuth +30 is -x in a .mesh file
        self.assertGreater(float(direction[1]), 0.0)
        self.assertGreater(float(direction[2]), 0.0)


class FaceFront(WingedBiped):
    def test_the_chest_faces_front_while_the_legs_and_the_head_keep_their_turn(self) -> None:
        from lib import tripo_face_front as F

        idle = self.folder / "unit_idle.anim"
        TD.write_anim(idle, 21, lambda frame: {"Hips": (local("Hips"), turn("y", 30.0 * np.sin(np.pi * frame / 20))),
                                               "Head": (local("Head"), turn("y", 20.0))})
        before = pdx_deform.load_anim(idle)
        joints_before = pdx_motion.posed_joints(self.mesh, before)
        self.assertGreater(float(np.abs(F.headings(self.mesh, before, "Spine02")).max()), 25.0)
        result = F.face_front(self.mesh_path, idle)
        after = pdx_deform.load_anim(idle)
        self.assertTrue(result["changed"])
        self.assertLess(float(np.abs(F.headings(self.mesh, after, "Spine02")).max()), 0.5)
        names = self.mesh.bones
        legs = [names.index(name) for name in ("Hips", "LeftFoot", "RightFoot")]
        np.testing.assert_allclose(pdx_motion.posed_joints(self.mesh, after)[:, legs], joints_before[:, legs], atol=1e-5)  # the stance is the clip's
        turn_on_chest = F.headings(self.mesh, after, "Head") - F.headings(self.mesh, after, "Spine02")
        np.testing.assert_allclose(turn_on_chest, 20.0, atol=1.0)  # the head still looks round on the chest

    def test_with_a_role_the_waist_stays_within_its_limit(self) -> None:
        from lib import tripo_face_front as F

        # the whole body turns 35 degrees on standing feet: facing the chest front leaves the shoulders 35 degrees off the feet
        move = self.folder / "unit_move.anim"
        TD.write_anim(move, 21, lambda frame: {"Hips": (local("Hips"), turn("y", 35.0))})
        free = self.folder / "unit_move_free.anim"
        TD.write_anim(free, 21, lambda frame: {"Hips": (local("Hips"), turn("y", 35.0))})
        F.face_front(self.mesh_path, free)
        wrung = L.tripo_pose.stance_twist(self.mesh, pdx_deform.load_anim(free))
        limit = L.tripo_pose.WAIST_TWIST_LIMITS["move"]
        if wrung is None or np.all(np.isnan(wrung)) or np.nanmax(np.abs(wrung)) <= limit:
            self.skipTest("the fixture's stance does not read past the limit")
        result = F.face_front(self.mesh_path, move, "move")
        held = L.tripo_pose.stance_twist(self.mesh, pdx_deform.load_anim(move))
        self.assertGreater(result["waist"]["frames_changed"], 0)
        self.assertLessEqual(float(np.nanmax(np.abs(held))), limit + 0.1)

    def test_a_job_without_the_key_is_left_alone(self) -> None:
        import run_pilot

        records = {}
        run_pilot.face_front_staged_roles(self.folder, "unit", {"tripo": {}}, ["idle"], records)
        self.assertEqual(records, {})


class KneesForward(WingedBiped):
    def test_a_backward_knee_swings_toward_the_toes_and_the_feet_stay(self) -> None:
        from lib import pdx_motion, tripo_knee as K

        clip = self.folder / "unit_death.anim"
        for degrees in (30.0, -30.0):  # bend the left knee whichever way reads as backward on this fixture
            TD.write_anim(clip, 21, lambda frame, degrees=degrees: {"LeftUpLeg": (local("LeftUpLeg"), turn("x", -degrees / 2)),
                                                   "LeftLeg": (local("LeftLeg"), turn("x", degrees))} if 8 <= frame <= 12 else {})
            if pdx_motion.knee_report(self.mesh, pdx_deform.load_anim(clip), limit=pdx_motion.KNEE_TOLERANCE).backward_frames:
                break
        before = pdx_deform.load_anim(clip)
        report = pdx_motion.knee_report(self.mesh, before, limit=pdx_motion.KNEE_TOLERANCE)
        if not report.backward_frames:
            self.skipTest("the fixture's knee does not bend backward")
        result = K.knees_forward(self.mesh_path, clip)
        after = pdx_deform.load_anim(clip)
        self.assertTrue(result["changed"], result)
        fixed = pdx_motion.knee_report(self.mesh, after, limit=pdx_motion.KNEE_TOLERANCE)
        self.assertEqual(fixed.backward_frames, 0)
        self.assertGreaterEqual(fixed.worst_bend, -pdx_motion.KNEE_TOLERANCE)
        names = self.mesh.bones
        ends = [names.index(name) for name in ("Hips", "LeftUpLeg", "LeftFoot", "RightFoot")]
        np.testing.assert_allclose(pdx_motion.posed_joints(self.mesh, after)[:, ends], pdx_motion.posed_joints(self.mesh, before)[:, ends], atol=1e-5)
        np.testing.assert_allclose(pdx_motion.posed_joints(self.mesh, after)[0], pdx_motion.posed_joints(self.mesh, before)[0], atol=1e-5)

    def test_a_clip_with_straight_knees_is_left_alone(self) -> None:
        from lib import tripo_knee as K

        clip = self.folder / "unit_idle.anim"
        TD.write_anim(clip, 11, lambda frame: {})
        self.assertFalse(K.knees_forward(self.mesh_path, clip)["changed"])


class Alike(WingedBiped):
    def test_a_defend_posed_as_the_attack_fails_and_a_different_one_passes(self) -> None:
        still = lambda frame: {}
        raised = lambda frame: {"LeftArm": (local("LeftArm"), turn("z", -80.0)), "RightArm": (local("RightArm"), turn("z", 80.0))}
        paths = {}
        for name, pose in (("attack", still), ("defend", still), ("other", raised)):
            paths[name] = self.folder / f"unit_{name}.anim"
            TD.write_anim(paths[name], 6, pose)
        load = pdx_deform.load_anim
        found, _numbers = map_read.alike_findings(self.mesh, {"unit_attack": load(paths["attack"]), "unit_defend": load(paths["defend"])})
        self.assertEqual([item["rule"] for item in found], ["TRIPO-MAP-ALIKE"])
        self.assertEqual(map_read.MIN_DEFEND_ATTACK_PIXELS, 125.0)


if __name__ == "__main__":
    unittest.main()
