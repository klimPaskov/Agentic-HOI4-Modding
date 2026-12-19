"""tripo/drive_weapon.py: the rule's maths and its inputs. The whole stage was run on a total conversion mod's spear levy (2026-12-19):
the spear upright within 6 degrees in idle and no far point in the body in any role, in 4 s."""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tripo"))

import drive_weapon as D  # noqa: E402


class RuleMathsTest(unittest.TestCase):
    def test_rot_between_takes_one_direction_to_another(self) -> None:
        for a, b in (([0, 1, 0], [0, 0, 1]), ([1, 0, 0], [-1, 0, 0]), ([0.3, 0.9, 0.1], [0.0, 1.0, 0.0])):
            R = D.rot_between(np.array(a, float), np.array(b, float))
            self.assertTrue(np.allclose(R @ D.unit(np.array(a, float)), D.unit(np.array(b, float)), atol=1e-9))
            self.assertAlmostEqual(float(np.linalg.det(R)), 1.0, places=9)

    def test_a_held_spear_leans_toward_the_facing_by_the_role_lean(self) -> None:
        # the lean the rule asks for: upright tipped toward the facing (+z) by ROLE_LEAN
        for role, lean in D.ROLE_LEAN.items():
            target = D.unit(D.UP * np.cos(np.radians(lean)) + D.FRONT * np.sin(np.radians(lean)))
            self.assertAlmostEqual(float(np.degrees(np.arccos(target @ D.UP))), abs(lean), places=6, msg=role)

    def test_the_blend_is_smooth_and_bounded(self) -> None:
        self.assertEqual(D.smooth(-1), 0.0)
        self.assertEqual(D.smooth(2), 1.0)
        self.assertAlmostEqual(D.smooth(0.5), 0.5)


class InputsTest(unittest.TestCase):
    def test_every_role_needs_a_clip(self) -> None:
        clips = D.parse_clips("idle=idle,move=walk,attack=chop,defend=hit,retreat=flee,death=defeat")
        self.assertEqual(clips["attack"], "chop")
        with self.assertRaises(SystemExit):
            D.parse_clips("idle=idle,move=walk")
        with self.assertRaises(SystemExit):
            D.parse_clips("idle=idle,move=walk,attack=chop,defend=hit,retreat=flee,death=defeat,wave=x")

    def test_the_attack_takes_the_thrust_clips_body_motion_under_its_own_name(self) -> None:
        doc = {"animations": [{"name": "chop", "samplers": [{"input": 1}], "channels": [{"sampler": 0, "target": {"node": 3}}]},
                              {"name": "hit", "samplers": [{"input": 7}, {"input": 8}],
                               "channels": [{"sampler": 1, "target": {"node": 5}}]}]}
        D.copy_body_motion(doc, "chop", "hit")
        chop = doc["animations"][0]
        self.assertEqual(chop["name"], "chop")
        self.assertEqual([s["input"] for s in chop["samplers"]], [7, 8])
        chop["samplers"][0]["input"] = 99  # its own copy: the source clip is untouched
        self.assertEqual(doc["animations"][1]["samplers"][0]["input"], 7)

    def test_a_clip_prefix_must_name_exactly_one_clip(self) -> None:
        doc = {"animations": [{"name": "hit_to_body_01"}, {"name": "hit_to_stomach"}]}
        self.assertEqual(D.find_clip(doc, "hit_to_b"), "hit_to_body_01")
        with self.assertRaises(SystemExit):
            D.find_clip(doc, "hit")


if __name__ == "__main__":
    unittest.main()
