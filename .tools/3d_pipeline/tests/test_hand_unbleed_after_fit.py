"""The hand bleed removed again after the weight fit (run_pilot.unbleed_hands_after_fit). The fit gives the forearm skin beside a hand a small
share of the hand's weight again, and TRIPO-HAND-BLEED judges the exported mesh, so the unbleed runs after the fit. No Blender."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tests"))
sys.path.insert(0, str(PIPELINE / "tripo"))

import run_pilot
from lib import pdx_deform, stretch_smooth


class Order(unittest.TestCase):
    def run_it(self, tripo: dict) -> tuple:
        calls: list = []
        with mock.patch.object(run_pilot, "smooth_stretched_weights", side_effect=lambda *a: calls.append("smooth") or {}), \
                mock.patch.object(run_pilot, "fit_clip_weights", side_effect=lambda *a: calls.append("fit") or {"fitted": True}), \
                mock.patch.object(run_pilot, "unbleed_hands_after_fit", side_effect=lambda *a: calls.append("unbleed") or {"changed": True}), \
                mock.patch.object(run_pilot, "tripo_quadruped", return_value=False), mock.patch.object(run_pilot, "job_has_plates", return_value=False):
            out = run_pilot._smooth_and_fit(Path("staged"), "u", ["attack"], None, {"tripo": tripo})
        return calls, out

    def test_the_unbleed_comes_after_the_fit_and_is_recorded(self) -> None:
        calls, out = self.run_it({})
        self.assertEqual(calls, ["smooth", "fit", "unbleed"])
        self.assertEqual(out["hand_unbleed_after_fit"], {"changed": True})

    def test_without_the_fit_there_is_nothing_to_undo(self) -> None:
        calls, out = self.run_it({"fit_weights": False})
        self.assertEqual(calls, ["smooth"])
        self.assertNotIn("hand_unbleed_after_fit", out)

    def test_a_mount_load_bone_stays_locked(self) -> None:
        with mock.patch.object(run_pilot, "smooth_stretched_weights", return_value={}), mock.patch.object(run_pilot, "fit_clip_weights", return_value={}), \
                mock.patch.object(run_pilot, "unbleed_hands_after_fit", return_value={}) as unbleed, \
                mock.patch.object(run_pilot, "tripo_quadruped", return_value=True), mock.patch.object(run_pilot, "job_has_plates", return_value=False):
            run_pilot._smooth_and_fit(Path("staged"), "u", ["attack"], None, {"tripo": {"load": True}})
        self.assertEqual(unbleed.call_args.args[3], ["Load"])


class Unbleed(unittest.TestCase):
    """The mesh on disk is replaced only when some hand weight moved, and the held weapon's bones stay locked."""

    def run_it(self, skinned: bool, bled: int) -> tuple:
        with tempfile.TemporaryDirectory() as folder:
            staged = Path(folder)
            (staged / "u.mesh").write_bytes(b"old")
            mesh = SimpleNamespace(skinned=skinned, positions=np.zeros((2, 3)), height=1.0)

            def write(_mesh, _path, out_path, _canon, _edges, locked):
                Path(out_path).write_bytes(b"new")
                write.locked = list(locked)
                return bled

            write.locked = None
            with mock.patch.object(pdx_deform, "load_mesh", return_value=mesh), mock.patch.object(pdx_deform, "weld", return_value=np.zeros(2, int)), \
                    mock.patch.object(pdx_deform, "mesh_edges", return_value=np.zeros((0, 2), int)), \
                    mock.patch.object(stretch_smooth, "write_unbled", side_effect=write), \
                    mock.patch.object(run_pilot, "held_bones", return_value=["Sword"]), mock.patch.object(run_pilot, "_parts", return_value=[]):
                record = run_pilot.unbleed_hands_after_fit(staged, "u", None, ["Load"])
            return record, (staged / "u.mesh").read_bytes(), (staged / "u.unbled.mesh").exists(), write.locked

    def test_bled_vertices_replace_the_mesh_and_leave_no_temporary_file(self) -> None:
        record, data, temp_left, locked = self.run_it(True, 97)
        self.assertEqual(record, {"changed": True, "vertices": 97})
        self.assertEqual(data, b"new")
        self.assertEqual(locked, ["Sword", "Load"])

    def test_a_mesh_without_bleed_is_left_as_it_is(self) -> None:
        record, data, _, _ = self.run_it(True, 0)
        self.assertEqual(record, {"changed": False, "vertices": 0})
        self.assertEqual(data, b"old")

    def test_an_unskinned_mesh_is_not_touched(self) -> None:
        record, data, _, locked = self.run_it(False, 5)
        self.assertEqual(record, {"changed": False, "vertices": 0})
        self.assertEqual(data, b"old")
        self.assertIsNone(locked)


class RealWeights(unittest.TestCase):
    """The fit's output on a body like the Beast's fur: a small share of the hand's weight on skin apart from the hand."""

    def test_a_small_hand_share_on_apart_skin_goes_back_to_that_skins_bones(self) -> None:
        from test_stretch_smooth import Pieces

        case = Pieces("test_hand_weight_on_skin_apart_from_the_hand_goes_to_that_skins_other_bones")
        mesh, dense, canon, edges = case.hand_body(joined=False)
        dense[16] = [0.9, 0.0, 0.1]  # 10 percent, inside the 5 to 13 percent the fit left on the Beast's forearm fur
        with mock.patch.object(__import__("lib.pdx_motion", fromlist=["x"]), "rest_joints", return_value=np.array([[0.0, 0, 0], [1.0, 0, 0], [2.0, 0, 0]])):
            out, changed = stretch_smooth.unbleed_hands(mesh, dense, canon, edges)
        self.assertEqual(changed, 1)
        np.testing.assert_allclose(out[16], [1.0, 0.0, 0.0])


if __name__ == "__main__":
    unittest.main()
