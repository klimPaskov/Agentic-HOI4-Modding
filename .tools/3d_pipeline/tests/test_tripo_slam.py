"""An unarmed attack posed as a rear-up and a two-arm slam (lib/tripo_slam.py), on the synthetic biped of test_tripo_pose_upper (it faces +Z).
No Blender."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tests"))
sys.path.insert(0, str(PIPELINE / "tripo"))

import run_pilot
from lib import pdx_motion, tripo_slam as S
from test_tripo_pose_upper import Biped, local, turn

FRONT = np.array([0.0, 0.0, 1.0])
FRAMES = 100


def gesture(frame: int):
    """A slow wave of the right arm and the hips swaying: the clip's own motion, which the slam replaces for the arms and keeps for the hips."""

    return {"RightArm": (local("RightArm"), turn("z", 40.0 * np.sin(frame / 8.0))), "Hips": ((0.0, 0.55 + 0.01 * np.sin(frame / 5.0), 0.0), (0.0, 0.0, 0.0, 1.0))}


class Schedule(unittest.TestCase):
    def test_the_clip_starts_and_ends_at_rest_and_the_blow_is_a_short_fast_move(self) -> None:
        plan = S.schedule(FRAMES)
        weights = np.array([item[0] for item in plan])
        leans = np.array([item[1] for item in plan])
        self.assertEqual((weights[0], weights[-1], leans[0], leans[-1]), (0.0, 0.0, 0.0, 0.0))
        self.assertAlmostEqual(float(leans.max()), S.LEAN_WIND, delta=0.5)
        self.assertAlmostEqual(float(leans.min()), S.LEAN_IMPACT, delta=0.5)
        top, bottom = int(np.argmax(leans)), int(np.argmin(leans))
        self.assertGreater(bottom, top)
        # the lean goes from 90 percent of the wind-up to 90 percent of the impact within the slam's share of the clip plus a few frames
        fast = [f for f in range(top, bottom + 1) if leans[f] < S.LEAN_WIND - 0.9 * (S.LEAN_WIND - S.LEAN_IMPACT)]
        self.assertLessEqual(bottom - (fast[0] if fast else top), 0.5 * S.SLAM_SHARE * FRAMES + 2)

    def test_the_slam_speeds_up_toward_the_impact(self) -> None:
        leans = np.array([item[1] for item in S.schedule(400)])
        top = int(np.argmax(leans))
        drops = np.abs(np.diff(leans[top : top + int(S.SLAM_SHARE * 400) + 40]))
        peak = int(np.argmax(drops))
        self.assertGreater(peak, int(0.5 * S.SLAM_SHARE * 400), "the fastest frame is in the second half of the move")


class Slam(Biped):
    def posed(self):
        path = self.clip("attack", FRAMES, gesture)
        before = pdx_motion.posed_joints(self.mesh, self.load(path))
        result = S.slam_attack(self.mesh_path, path, FRONT)
        return result, before, pdx_motion.posed_joints(self.mesh, self.load(path))

    def test_the_arms_go_up_then_come_down_in_front_and_the_clip_loops(self) -> None:
        result, before, after = self.posed()
        self.assertTrue(result["changed"], result)
        names = self.mesh.bones
        head = names.index("Head")
        n = FRAMES
        wind = int(0.20 * n)
        impact = int(0.40 * n)
        for hand in (names.index("LeftHand"), names.index("RightHand")):
            self.assertGreater(float(after[wind, hand, 1]), float(after[0, hand, 1]) + 0.15, "both hands are raised in the wind-up")
            self.assertLess(float(after[impact, hand, 1]), float(after[wind, hand, 1]) - 0.3, "and come down at the impact")
            self.assertGreater(float(after[impact, hand, 2]), float(after[0, hand, 2]) + 0.1, "in front of where they began")
        np.testing.assert_allclose(after[0], before[0], atol=1e-5)  # starts and ends on the clip's own first pose
        hips = names.index("Hips")
        upper = [names.index(n) for n in ("Spine", "Spine02", "LeftHand", "RightHand", "LeftForeArm", "RightForeArm")]
        np.testing.assert_allclose(after[-1, upper] - after[-1, hips], before[0, upper] - before[0, hips], atol=1e-5)  # the loop holds
        self.assertGreater(float(abs(after[wind, head, 2] - after[impact, head, 2])), 0.03, "the torso leans back and then forward")

    def test_the_arms_and_torso_rest_on_the_idles_first_frame_not_the_clips_own(self) -> None:
        idle = self.clip("idle", 20, lambda frame: {"LeftArm": (local("LeftArm"), turn("z", 25.0)), "Spine": (local("Spine"), turn("x", 10.0))})
        stance = pdx_motion.posed_joints(self.mesh, self.load(idle))[0]
        path = self.clip("attack", FRAMES, gesture)
        S.slam_attack(self.mesh_path, path, FRONT, idle)
        after = pdx_motion.posed_joints(self.mesh, self.load(path))
        names = self.mesh.bones
        arms = [names.index(n) for n in ("LeftArm", "LeftHand", "Spine", "Spine02", "Head")]
        np.testing.assert_allclose(after[0, arms], stance[arms], atol=1e-5)
        hips = names.index("Hips")
        np.testing.assert_allclose(after[-1, arms] - after[-1, hips], stance[arms] - stance[hips], atol=1e-5)

    def test_a_tilted_hips_does_not_tip_the_torso_and_head_at_rest(self) -> None:
        # the Beast's made attack tilted its hips back and lowered them: the idle's local turns alone would lean the whole upper body with them
        idle = self.clip("idle", 20, lambda frame: {})
        stance = pdx_motion.posed_joints(self.mesh, self.load(idle))[0]
        path = self.clip("attack", FRAMES, lambda frame: {"Hips": ((0.0, 0.52, 0.0), turn("x", 8.0))})
        S.slam_attack(self.mesh_path, path, FRONT, idle)
        after = pdx_motion.posed_joints(self.mesh, self.load(path))
        names = self.mesh.bones
        head, chest = names.index("Head"), names.index("Spine02")
        for frame in (0, FRAMES - 1):
            np.testing.assert_allclose(after[frame, head] - after[frame, chest], stance[head] - stance[chest], atol=1e-5)

    def test_the_legs_keep_the_clips_own_motion(self) -> None:
        _result, before, after = self.posed()
        names = self.mesh.bones
        keep = [names.index(n) for n in ("Hips", "LeftFoot", "RightFoot", "LeftLeg", "RightLeg")]
        np.testing.assert_allclose(after[:, keep], before[:, keep], atol=1e-5)

    def test_a_rig_without_the_chest_or_arms_is_left_alone(self) -> None:
        path = self.clip("attack", FRAMES, gesture)
        raw = path.read_bytes()
        with mock.patch.object(S.tripo_guard, "ARMS", {"Left": ("LeftArm", "Nope", "LeftHand"), "Right": ("RightArm", "RightForeArm", "RightHand")}), \
                mock.patch.object(S, "ARMS", {"Left": ("LeftArm", "Nope", "LeftHand"), "Right": ("RightArm", "RightForeArm", "RightHand")}):
            result = S.slam_attack(self.mesh_path, path, FRONT)
        self.assertFalse(result["changed"])
        self.assertEqual(path.read_bytes(), raw)


class Hook(unittest.TestCase):
    def test_the_job_switches_it_on_and_only_for_the_attack(self) -> None:
        records = {"u_attack.anim": {}}
        with mock.patch.object(S, "slam_attack", return_value={"changed": True}) as slam, mock.patch("lib.pdx_deform.load_mesh"), mock.patch("lib.map_read.front_of", return_value=FRONT):
            run_pilot.slam_staged_attack(Path("s"), "u", {"tripo": {"attack_pose": "slam"}}, ["attack", "idle"], records)
            self.assertEqual(records["u_attack.anim"]["slam"], {"changed": True})
            self.assertEqual(slam.call_args.args[3], Path("s") / "u_idle.anim", "the idle is the stance")
            slam.reset_mock()
            run_pilot.slam_staged_attack(Path("s"), "u", {"tripo": {"attack_pose": "grab"}}, ["attack"], {"u_attack.anim": {}})
            run_pilot.slam_staged_attack(Path("s"), "u", {"tripo": {"attack_pose": "slam"}}, ["idle"], {})
            run_pilot.slam_staged_attack(Path("s"), "u", {}, ["attack"], {"u_attack.anim": {}})
            slam.assert_not_called()


if __name__ == "__main__":
    unittest.main()
