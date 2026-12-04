"""TRIPO-GRIP-REVERSED (lib/grip_direction.py, tripo/owner_motion_checks.py) on a synthetic armed humanoid: a weapon with its wide head away from the
hand passes, the same weapon flipped fails, a short weapon is skipped and a unit without an idle clip is not judged. No Blender."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tests"))
sys.path.insert(0, str(PIPELINE / "tripo"))

import owner_motion_checks as MC
from lib import grip_direction, pdx_deform
from test_designer_checks import moving
from test_skin_stress import body

HAND = np.array([0.7, 1.5, 0.0])


def armed(length: float = 0.7, flipped: bool = False) -> pdx_deform.SkinnedMesh:
    """The skin stress test's humanoid with a weapon along +X from the left hand: a narrow haft (radius 0.01) widening to a head (radius 0.12)."""

    base = body()
    hand = base.bones.index("LeftHand")
    points = []
    for s in np.linspace(0.0, 1.0, 40):
        radius = 0.01 + 0.11 * max(0.0, (s - 0.7) / 0.3)
        if flipped:
            radius = 0.01 + 0.11 * max(0.0, (0.3 - s) / 0.3)
        for k in range(6):
            angle = k * np.pi / 3
            points.append(HAND + np.array([0.02 + s * length, radius * np.cos(angle), radius * np.sin(angle)]))
    count = len(points)
    joints = np.full((count, 4), -1, dtype=np.int64)
    weights = np.zeros((count, 4))
    joints[:, 0], weights[:, 0] = hand, 1.0
    return pdx_deform.SkinnedMesh(np.vstack([base.positions, points]), base.triangles, np.vstack([base.joints, joints]), np.vstack([base.weights, weights]),
                                  base.bones, base.parents, base.inverse_bind, shape=np.zeros(len(base.positions) + count, dtype=np.int64))


def idle(mesh: pdx_deform.SkinnedMesh) -> dict:
    return {"unit_idle": moving(mesh, [{}], frames=3)}


class GripReversed(unittest.TestCase):
    def test_a_head_away_from_the_hand_passes(self):
        mesh = armed()
        ratio = grip_direction.head_ratios(mesh, idle(mesh)["unit_idle"])["LeftHand"]["ratio"]
        self.assertGreater(ratio, 1.0)
        found, numbers = MC.motion_findings(mesh, idle(mesh))
        self.assertNotIn("TRIPO-GRIP-REVERSED", [f["rule"] for f in found])
        self.assertIn("LeftHand", numbers["grip"])

    def test_the_same_weapon_flipped_fails(self):
        mesh = armed(flipped=True)
        ratio = grip_direction.head_ratios(mesh, idle(mesh)["unit_idle"])["LeftHand"]["ratio"]
        self.assertLess(ratio, MC.MIN_HEAD_RATIO)
        found, _ = MC.motion_findings(mesh, idle(mesh))
        self.assertEqual([f["rule"] for f in found if f["rule"] == "TRIPO-GRIP-REVERSED"], ["TRIPO-GRIP-REVERSED"])

    def test_a_short_weapon_is_skipped(self):
        mesh = armed(length=0.3, flipped=True)
        self.assertEqual(grip_direction.head_ratios(mesh, idle(mesh)["unit_idle"]), {})
        found, _ = MC.motion_findings(mesh, idle(mesh))
        self.assertNotIn("TRIPO-GRIP-REVERSED", [f["rule"] for f in found])

    def test_a_unit_without_an_idle_clip_is_not_judged(self):
        mesh = armed(flipped=True)
        found, _ = MC.motion_findings(mesh, {"unit_move": moving(mesh, [{}], frames=3)})
        self.assertNotIn("TRIPO-GRIP-REVERSED", [f["rule"] for f in found])

    def test_the_rule_is_listed(self):
        self.assertIn("TRIPO-GRIP-REVERSED", MC.RULES)


if __name__ == "__main__":
    unittest.main()
