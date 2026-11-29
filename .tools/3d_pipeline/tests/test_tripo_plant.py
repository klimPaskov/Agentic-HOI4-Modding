"""The boot planted on the ground at the end of a death (lib/tripo_plant.py, TRIPO-DEATH-FEET), on the synthetic biped of test_tripo_pose. No Blender."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tests"))

from lib import tripo_plant as PL, tripo_pose as P
from test_tripo_pose import Unit, lying_death


class Plant(Unit):
    def lifted(self, path: Path) -> float:
        return P.lifted_death_feet_height(self.mesh, self.load(path))

    def test_a_death_with_both_boots_in_the_air_gets_one_boot_on_the_ground(self) -> None:
        # The zombie's death: straight knees, both thighs lifted 30 degrees, so the boots hang over the ground.
        path = self.clip("death", 70, lying_death(0.0, 30.0))
        self.assertGreater(self.lifted(path), P.DEATH_FEET_LIMIT)
        out = self.folder / "planted.anim"
        result = PL.plant_death_boot(self.mesh_path, path, out)
        self.assertTrue(result.changed, result)
        self.assertLessEqual(self.lifted(out), P.DEATH_FEET_TARGET + 1e-6)
        self.assertLess(result.height_after, result.height_before)
        before, after = self.load(path), self.load(out)
        changed = [joint for joint in before.channels if not np.allclose(before.channels[joint]["q"], after.channels[joint]["q"], atol=1e-6)]
        self.assertEqual(changed, [result.joint])
        self.assertIn(result.joint, ("LeftUpLeg", "RightUpLeg"))
        self.assertLessEqual(result.degrees, PL.MAX_DEGREES)

    def test_the_turn_is_ramped_in_from_the_frame_the_hips_come_down(self) -> None:
        path = self.clip("death", 70, lying_death(0.0, 30.0))
        out = self.folder / "planted.anim"
        result = PL.plant_death_boot(self.mesh_path, path, out)
        before, after = self.load(path), self.load(out)
        q0, q1 = before.channels[result.joint]["q"], after.channels[result.joint]["q"]
        self.assertTrue(np.allclose(q0[: result.from_frame], q1[: result.from_frame], atol=1e-6))

    def test_a_death_with_its_boots_on_the_ground_is_left_alone(self) -> None:
        path = self.clip("death", 70, lying_death(0.0))
        out = self.folder / "planted.anim"
        result = PL.plant_death_boot(self.mesh_path, path, out)
        self.assertFalse(result.changed)
        self.assertEqual(path.read_bytes(), out.read_bytes())


if __name__ == "__main__":
    unittest.main()
