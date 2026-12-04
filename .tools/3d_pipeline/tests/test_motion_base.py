"""The humanoid motion base (lib/motion_base.py) on the synthetic humanoid of test_skin_stress. No Blender."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tests"))

from lib import motion_base as M, pdx_motion, skin_stress as S
from test_skin_stress import body


def clip(mesh):
    return next(iter(S.rom_clips(mesh).values()))


def joint(mesh, anim, name):
    return pdx_motion.posed_joints(mesh, anim)[:, mesh.bones.index(name)]


class Layers(unittest.TestCase):
    def setUp(self):
        self.mesh = body()
        self.anim = clip(self.mesh)

    def test_tempo_plays_the_clip_faster_and_one_keeps_it(self):
        fast = M.retime(self.anim, 2.0)
        self.assertEqual(fast.frames, round(self.anim.frames / 2))
        same = M.retime(self.anim, 1.0)
        for bone, channel in self.anim.channels.items():
            np.testing.assert_allclose(same.channels[bone]["q"], channel["q"])

    def test_zero_amplitude_holds_the_mean_pose(self):
        still = M.apply_layers(self.mesh, self.anim, M.Layers(amplitude=0.0))
        for bone in S.HUMANOID_BONES:
            q = still.channels[bone]["q"]
            q = np.where(q[:, 3:4] < 0, -q, q)
            self.assertLess(float(np.ptp(q, axis=0).max()), 1e-6, bone)

    def test_lean_brings_the_head_forward_and_stance_widens_the_feet(self):
        up, left, forward = S.body_axes(self.mesh)
        plain = M.apply_layers(self.mesh, self.anim, M.Layers())
        leaning = M.apply_layers(self.mesh, self.anim, M.Layers(lean=10.0))
        ahead = (joint(self.mesh, leaning, "Head") - joint(self.mesh, plain, "Head")) @ forward
        self.assertGreater(float(ahead.mean()), 0.01 * self.mesh.height)
        wide = M.apply_layers(self.mesh, self.anim, M.Layers(stance=8.0))
        span = lambda a: np.abs((joint(self.mesh, a, "LeftFoot") - joint(self.mesh, a, "RightFoot")) @ left).mean()  # noqa: E731
        self.assertGreater(span(wide), span(plain) + 0.01 * self.mesh.height)

    def turned(self, degrees):
        anim = M._copy(self.anim)
        root = next(b for b, p in zip(self.mesh.bones, self.mesh.parents) if p < 0)
        up = S.body_axes(self.mesh)[0]
        turn = M.Rotation.from_rotvec(up * np.radians(degrees))
        anim.channels[root]["q"] = (turn * M._rot(anim.channels[root]["q"])).as_quat()
        anim.channels[root]["t"] = turn.apply(anim.channels[root]["t"])
        return anim

    def test_a_clip_turned_sideways_is_turned_back_to_face_the_front(self):
        before = M.hip_turn(self.mesh, self.turned(60.0))
        self.assertGreater(abs(float(before.mean())), 50.0)
        for degrees in (60.0, -60.0):
            after = M.hip_turn(self.mesh, M.apply_layers(self.mesh, self.turned(degrees), M.Layers()))
            self.assertLess(abs(float(after.mean())), 1.0, degrees)

    def test_a_clip_that_turns_past_the_limit_is_refused_by_the_facing_gate(self):
        faults, numbers = M._gate(self.mesh, "defend", self.turned(M.MAX_TURN["defend"] + 15.0), armed=False)
        self.assertTrue(faults and faults[0].startswith("TRIPO-BASE-FACING"), faults)
        self.assertGreater(numbers["turn"], M.MAX_TURN["defend"])

    def test_every_frame_is_put_back_on_the_ground(self):
        before = M._lowest_feet(self.mesh, self.anim)
        after = M._lowest_feet(self.mesh, M.apply_layers(self.mesh, self.anim, M.Layers(lean=7.0, stance=5.0, amplitude=1.2)))
        np.testing.assert_allclose(after, before, atol=1e-6)


class Distinct(unittest.TestCase):
    def test_the_same_clip_is_not_distinct_and_another_tempo_is(self):
        mesh = body()
        anim = M.apply_layers(mesh, clip(mesh), M.Layers())
        self.assertLess(M.distinctness(mesh, (anim, 1.0), (anim, 1.0)), 1e-6)
        self.assertEqual(M.distinctness(mesh, (anim, 1.0), (anim, 1.16)), 1.0)

    def test_the_layer_order_is_fixed_per_type_and_differs_between_types(self):
        self.assertEqual(M.layer_grid("archer", False), M.layer_grid("archer", False))
        self.assertNotEqual(M.layer_grid("archer", False)[:4], M.layer_grid("spearman", False)[:4])
        self.assertFalse(M.layer_grid("archer", True)[0].tempo > 1.0)  # a heavy build starts no faster than normal


class Record(unittest.TestCase):
    def test_saving_a_unit_keeps_the_others(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "mod" / M.RECORD
            M.save_unit(path, "a", {"roles": {"idle": {"set": "x", "layers": {}, "kind": ""}}})
            M.save_unit(path, "b", {"roles": {}})
            M.save_unit(path, "a", {"roles": {}})
            self.assertEqual(sorted(M.load_record(path)["units"]), ["a", "b"])
            self.assertEqual(M.load_record(None)["units"], {})


class Refusals(unittest.TestCase):
    def test_an_empty_library_is_refused_with_the_fetch_command(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(M.BaseError) as raised:
                M.build(body(), "u", "archer", {}, M.load_record(None), Path(folder))
        self.assertIn("motion_library.py fetch", str(raised.exception))


if __name__ == "__main__":
    unittest.main()


class BaseFaults(unittest.TestCase):
    """The faults a fresh review found in a base trial: a clawed free hand locked against the belly, a retreat that stands in place and a
    defend that reads as the idle."""

    def setUp(self):
        self.mesh = body()
        self.anim = clip(self.mesh)

    def test_a_long_weapon_is_carried_and_a_claw_is_a_free_hand(self):
        from test_weapon_contract import armed

        axe = armed(length=0.9)
        idle = clip(axe)
        self.assertEqual(list(M.weapon_hands(axe, idle)), ["LeftHand"])
        claw = armed(length=0.35)
        self.assertTrue(M.weapon_body.weapon_vertices(claw), "the claw reaches past the grip")
        self.assertEqual(M.weapon_hands(claw, clip(claw)), {})
        self.assertEqual(M.carry_pose(claw, clip(claw)), {})
        self.assertEqual(M.free_hands(claw, {}), ["LeftHand", "RightHand"])

    def sunk(self):
        anim = M._copy(self.anim)
        forward = S.body_axes(self.mesh)[2]
        M._turn(anim.channels, "LeftArm", M._local_axis(self.mesh, "LeftArm", forward), 80.0)
        return anim

    def test_a_free_hand_in_the_body_is_moved_out_and_the_gate_measures_it(self):
        sunk = self.sunk()
        self.assertGreater(M.free_hand_inside(self.mesh, sunk, "LeftHand"), M.MAX_FREE_HAND_INSIDE)
        faults, numbers = M.free_hand_faults(self.mesh, sunk, ["LeftHand"])
        self.assertTrue(faults and faults[0].startswith("TRIPO-FREE-HAND-IN-BODY LeftHand"), faults)
        cleared = M.clear_free_hands(self.mesh, sunk, ["LeftHand"])
        self.assertLessEqual(M.free_hand_inside(self.mesh, cleared, "LeftHand"), M.MAX_FREE_HAND_INSIDE)
        np.testing.assert_allclose(cleared.channels["RightArm"]["q"], sunk.channels["RightArm"]["q"])

    def test_a_hand_already_clear_is_left_alone(self):
        cleared = M.clear_free_hands(self.mesh, self.anim, ["LeftHand", "RightHand"])
        for bone, channel in self.anim.channels.items():
            np.testing.assert_allclose(cleared.channels[bone]["q"], channel["q"])

    def still(self):
        return M.apply_layers(self.mesh, self.anim, M.Layers(amplitude=0.0))

    def test_a_move_that_does_not_walk_and_a_retreat_in_place_are_refused(self):
        faults, numbers = M.role_faults(self.mesh, "move", self.still(), {})
        self.assertTrue(faults and faults[0].startswith("TRIPO-BASE-NO-GAIT"), faults)
        faults, numbers = M.role_faults(self.mesh, "retreat", self.still(), {})
        self.assertTrue(faults and faults[0].startswith("TRIPO-BASE-RETREAT-IN-PLACE"), faults)

    def test_a_retreat_that_walks_back_or_turns_away_passes(self):
        for kind in ("backward", "turned"):
            faults, _ = M.role_faults(self.mesh, "retreat", self.still(), {}, {"kind": kind, "slide": 0.3, "turn": 0.0})
            self.assertEqual(faults, [], kind)

    def test_a_defend_that_holds_the_idle_stance_is_refused(self):
        idle = self.still()
        faults, numbers = M.role_faults(self.mesh, "defend", idle, {"idle": idle})
        self.assertTrue(faults and faults[0].startswith("TRIPO-BASE-DEFEND-AS-IDLE"), faults)
        guard = M.apply_layers(self.mesh, self.anim, M.Layers(amplitude=0.0, lean=25.0, stance=12.0))
        faults, numbers = M.role_faults(self.mesh, "defend", guard, {"idle": idle})
        self.assertEqual(faults, [], numbers)
        self.assertGreaterEqual(numbers["pose_gap"], M.MIN_POSE_GAP)
