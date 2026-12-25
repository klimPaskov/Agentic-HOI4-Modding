"""Mounted charge and fall checks on joint rotations, without source models."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cavalry import gaits


def horse(roll):
    legs = {f"{limb}_{part}" for limb in gaits.CONTACT for part in gaits.SEGMENTS}
    names = legs | {"Head", "Neck_01", "Neck_02", "Spine"}
    return SimpleNamespace(names=lambda: names, landmarks={"death": {"roll": roll, "leg_drop": .2}})


class MountedGaits(unittest.TestCase):
    def test_strides_extend_at_thrust_and_repeat_on_the_loop(self):
        layout = horse(-92)
        poses = [gaits.pose(layout, "attack", k / 54) for k in range(55)]
        for limb in gaits.CONTACT:
            for joint in gaits.SEGMENTS:
                key = f"{limb}_{joint}"
                self.assertAlmostEqual(poses[0][key][0][1], poses[-1][key][0][1])
        for k in (8, 26, 44):
            for limb in gaits.CONTACT:
                angle = sum(poses[k][f"{limb}_{part}"][0][1] for part in ("Upper", "Lower"))
                self.assertGreater(angle if limb.startswith("Rear") else -angle, 25)
        self.assertGreater(poses[26]["Neck_01"][0][1], poses[8]["Neck_01"][0][1])

    def test_fall_preserves_roll_and_folds_uppermost_limbs_farther(self):
        for roll, upper, lower in ((-92, "Left", "Right"), (92, "Right", "Left")):
            layout = horse(roll)
            end = gaits.pose(layout, "death", 1.)
            self.assertEqual(end["__root_roll__"][0][1], roll)
            for limb, sign in (("Front", 1), ("Rear", -1)):
                high = sign * end[f"{limb}_{upper}_Cannon"][0][1]
                low = sign * end[f"{limb}_{lower}_Cannon"][0][1]
                self.assertGreater(low, 25)
                self.assertGreater(high - low, 20)
                self.assertAlmostEqual(end[f"{limb}_{lower}_Cannon"][1][1], -np.sign(roll) * 42 * .2)


if __name__ == "__main__":
    unittest.main()
