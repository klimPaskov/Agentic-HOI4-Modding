"""find_legs on a squat body: the chain one joint below a leg is not a second pair of legs (lib/pdx_motion._without_nested). No Blender."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from lib import pdx_motion

# The Beast of Umbravel's proportions (share of the height): hips 52.5%, thigh joint 49%, shin 30%, foot 12%, toe 4.9%, so the shin's own
# chain (shin, foot, toe) passes the height rules too.
BONES = [
    ("Hips", -1, (0.0, 5.25, 0.0)),
    ("LeftUpLeg", 0, (0.8, 4.9, 0.0)),
    ("LeftLeg", 1, (0.8, 3.0, 0.0)),
    ("LeftFoot", 2, (0.8, 1.2, 0.0)),
    ("LeftToeBase", 3, (0.8, 0.5, -1.2)),
    ("RightUpLeg", 0, (-0.8, 4.9, 0.0)),
    ("RightLeg", 5, (-0.8, 3.0, 0.0)),
    ("RightFoot", 6, (-0.8, 1.2, 0.0)),
    ("RightToeBase", 7, (-0.8, 0.5, -1.2)),
    ("Head", 0, (0.0, 9.5, 0.0)),
]


def squat_mesh() -> SimpleNamespace:
    positions = np.array([[0.0, 0.0, 0.0], [0.0, 10.0, 0.0]])
    return SimpleNamespace(bones=[name for name, _, _ in BONES], parents=[parent for _, parent, _ in BONES], positions=positions, height=10.0,
                           inverse_bind=np.zeros((len(BONES), 4, 4)), joints=np.zeros((2, 4), int), weights=np.zeros((2, 4)))


class SquatBody(unittest.TestCase):
    def legs(self):
        mesh = squat_mesh()
        joints = np.array([position for _, _, position in BONES], float)
        with mock.patch.object(pdx_motion, "rest_joints", return_value=joints), mock.patch.object(pdx_motion, "_skinned_bones", return_value=np.ones(len(BONES), bool)):
            return mesh, pdx_motion.find_legs(mesh)

    def test_two_legs_from_the_thigh_joint_and_the_hips_as_their_pelvis(self) -> None:
        mesh, found = self.legs()
        self.assertEqual(sorted((mesh.bones[leg.hip], mesh.bones[leg.knee], mesh.bones[leg.ankle]) for leg in found.legs),
                         [("LeftUpLeg", "LeftLeg", "LeftFoot"), ("RightUpLeg", "RightLeg", "RightFoot")])
        self.assertEqual(mesh.bones[found.pelvis], "Hips")

    def test_the_shift_rule_only_drops_a_chain_inside_another(self) -> None:
        leg = pdx_motion.Leg
        outer, inner, apart = leg(1, 2, 3, 4, 1.0), leg(2, 3, 4, 5, 1.0), leg(6, 7, 8, 9, 1.0)
        self.assertEqual(pdx_motion._without_nested([outer, inner, apart]), [outer, apart])
        self.assertEqual(pdx_motion._without_nested([inner]), [inner], "a chain alone is kept: a hoofed body's knee, hock and hoof")


if __name__ == "__main__":
    unittest.main()
