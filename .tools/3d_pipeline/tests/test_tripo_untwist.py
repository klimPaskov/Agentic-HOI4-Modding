"""The waist untwist on an exported clip (lib/tripo_untwist.py, TRIPO-WAIST-TWIST). The synthetic biped of test_tripo_pose_upper. No Blender."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tests"))

from unittest import mock

import run_pilot
from lib import pdx_deform, tripo_pose as P, tripo_untwist as U
from test_tripo_pose_upper import StanceTwistClip


class Untwist(StanceTwistClip):
    def untwisted(self, hips: float, spine: float, role: str = "attack"):
        clip = self.wrung(hips, spine)
        path = self.folder / f"unit_{role}.anim"
        out = self.folder / f"out_{role}.anim"
        result = U.untwist_clip(self.mesh_path, path, out, role)
        return result, clip, pdx_deform.load_anim(out), path, out

    def test_a_twist_past_the_limit_is_brought_to_the_targeted_share_of_it(self) -> None:
        result, clip, after, _path, _out = self.untwisted(45.0, 15.0)
        limit = P.WAIST_TWIST_LIMITS["attack"]
        self.assertTrue(result.changed, result)
        self.assertAlmostEqual(result.twist_before, 60.0, delta=0.5)
        self.assertLessEqual(result.twist_after, limit * U.TARGET_SHARE + 0.5)
        self.assertLessEqual(float(np.nanmax(np.abs(P.stance_twist(self.mesh, after)))), limit)

    def test_only_the_lowest_spine_bone_changes(self) -> None:
        result, clip, after, _path, _out = self.untwisted(45.0, 15.0)
        self.assertEqual(result.bone, "Spine")
        for name, channel in clip.channels.items():
            if name == "Spine":
                self.assertFalse(np.allclose(channel["q"], after.channels[name]["q"], atol=1e-4))
            else:
                np.testing.assert_allclose(channel["q"], after.channels[name]["q"], atol=1e-5, err_msg=name)

    def test_the_turn_is_no_faster_than_the_twist_it_removes(self) -> None:
        _result, clip, after, _path, _out = self.untwisted(45.0, 15.0)
        track, original = after.channels["Spine"]["q"], clip.channels["Spine"]["q"]
        steps = max(P.quaternion_turn(a, b) for a, b in zip(track[:-1], track[1:]))
        rate = float(np.nanmax(np.abs(np.diff(P.stance_twist(self.mesh, clip)))))
        self.assertLessEqual(steps, rate + 0.5, "the spine never turns faster than the chest's twist grows")

    def test_a_clip_under_the_limit_is_left_byte_for_byte(self) -> None:
        result, _clip, _after, path, out = self.untwisted(10.0, 20.0)
        self.assertFalse(result.changed)
        self.assertEqual(path.read_bytes(), out.read_bytes())

    def test_a_role_without_a_limit_is_left_alone(self) -> None:
        clip = self.wrung(45.0, 15.0)
        out = self.folder / "out.anim"
        result = U.untwist_clip(self.mesh_path, self.folder / "unit_attack.anim", out, "dance")
        self.assertFalse(result.changed)
        self.assertEqual((self.folder / "unit_attack.anim").read_bytes(), out.read_bytes())

    def test_the_waist_bone_is_the_ancestor_of_the_arms_under_the_pelvis(self) -> None:
        self.assertEqual(self.mesh.bones[U.waist_bone(self.mesh, 0)], "Spine")
        self.assertEqual(U.waist_bone(self.mesh, -1), -1)


class Pilot(unittest.TestCase):
    def run_it(self, spec: dict, roles=("attack", "defend", "idle"), quadruped: bool = False):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            staged = Path(folder)
            records = {}
            for role in roles:
                (staged / f"u_{role}.anim").write_bytes(b"")
                records[f"u_{role}.anim"] = {}
            result = U.UntwistResult(True, bone="Spine", frames=3, largest_turn=4.0, twist_before=56.0, twist_after=44.0)
            with mock.patch.object(U, "untwist_clip", return_value=result) as untwist, mock.patch.object(run_pilot, "file_record", lambda path, relative_to=None: {"hash": "x"}),                     mock.patch.object(run_pilot, "tripo_quadruped", return_value=quadruped):
                run_pilot.untwist_staged_waists(staged, staged, dict(spec, runtime_stem="u"), list(roles), records)
        return untwist, records

    def test_every_role_is_untwisted_after_the_eases_and_recorded(self) -> None:
        untwist, records = self.run_it({})
        self.assertEqual([call.args[3] for call in untwist.call_args_list], ["attack", "defend", "idle"])
        self.assertEqual(records["u_defend.anim"]["waist_untwist"]["twist_after"], 44.0)
        self.assertEqual(records["u_defend.anim"]["staged"], {"hash": "x"})

    def test_the_job_can_limit_or_switch_it_off_and_a_quadruped_is_left_alone(self) -> None:
        untwist, _ = self.run_it({"tripo": {"untwist": ["defend"]}})
        self.assertEqual([call.args[3] for call in untwist.call_args_list], ["defend"])
        for spec, quadruped in (({"tripo": {"untwist": False}}, False), ({"tripo": {"untwist": []}}, False), ({}, True)):
            untwist, _ = self.run_it(spec, quadruped=quadruped)
            untwist.assert_not_called()


if __name__ == "__main__":
    unittest.main()
