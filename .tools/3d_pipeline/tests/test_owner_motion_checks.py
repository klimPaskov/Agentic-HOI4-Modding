"""The motion rules of tripo/owner_motion_checks.py: the attack's stroke (lib/strike_path.py), a limb that warps (lib/body_pass.py), a weapon in the
body's limit and a mod's backward-walk share. Synthetic paths and the box humanoid of test_map_outline, no Blender, no unit files."""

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
from lib import body_pass, strike_path
from lib import pdx_deform as P
from test_designer_checks import moving
from test_map_outline import humanoid

FRONT = np.array([0.0, 0.0, 1.0])
FPS = 30.0
HEIGHT = 1.0


def stroke(frames: int = 45, windup: float = 0.04) -> np.ndarray:
    """A blow: a slow draw back, a fast thrust to the front over five frames, a hold, a slow return."""

    t = np.zeros((frames, 3))
    z = np.zeros(frames)
    z[:10] = np.linspace(0.0, -windup, 10)
    z[10:15] = np.linspace(-windup, 0.5, 5)
    z[15:25] = 0.5
    z[25:] = np.linspace(0.5, 0.0, frames - 25)
    t[:, 2] = z
    return t


def wave(frames: int = 45) -> np.ndarray:
    """An arm waved to and fro all through the clip: it never lands."""

    t = np.zeros((frames, 3))
    t[:, 2] = 0.25 * np.sin(np.linspace(0, 8 * np.pi, frames))
    return t


def numbers(track: np.ndarray) -> dict:
    return strike_path.path_numbers(track, np.zeros_like(track), FRONT, HEIGHT, FPS)


class StrikePath(unittest.TestCase):
    def test_a_blow_lands_and_stops(self):
        row = numbers(stroke())
        self.assertGreater(row["stop"], 0.9)
        self.assertGreater(row["forward"], 0.9)
        self.assertGreater(row["fast_travel"], 0.4)
        self.assertLessEqual(row["windup"], MC.MAX_WINDUP)

    def test_a_wave_never_lands(self):
        found, row = MC.attack_path_findings("unit_attack", {"hand": numbers(wave())})
        self.assertTrue(row["stop"] < MC.MIN_STOP or found == [], row)
        self.assertEqual(MC.attack_path_findings("unit_attack", {"hand": numbers(stroke())})[0], [])

    def test_a_blow_that_continues_past_its_stroke_is_refused(self):
        row = dict(numbers(stroke()), stop=0.05)
        found, _ = MC.attack_path_findings("unit_attack", {"hand": row})
        self.assertEqual([item["rule"] for item in found], ["TRIPO-ATTACK-PATH"])

    def test_a_deep_windup_is_refused(self):
        row = dict(numbers(stroke()), windup=MC.MAX_WINDUP + 0.01)
        found, _ = MC.attack_path_findings("unit_attack", {"hand": row})
        self.assertEqual([item["rule"] for item in found], ["TRIPO-ATTACK-PATH"])

    def test_the_striking_end_is_the_one_with_the_longest_stroke(self):
        small, large = numbers(wave()), numbers(stroke())
        self.assertEqual(MC.striking_end({"head": small, "RightHand:tip": large})[0], "RightHand:tip")

    def test_a_clip_too_short_to_measure_is_skipped(self):
        self.assertIsNone(strike_path.path_numbers(np.zeros((4, 3)), np.zeros((4, 3)), FRONT, HEIGHT, FPS))

    def test_roles(self):
        self.assertEqual([MC.role_of(n) for n in ("u_attack", "u_support_attack", "u_laser_attack", "u_retreat")],
                         ["attack", "support_attack", "laser_attack", "retreat"])


class RetreatVariety(unittest.TestCase):
    def test_a_mod_of_backward_walks_is_refused(self):
        kinds = {"a": "backward", "b": "backward", "c": "backward", "d": "turned"}
        found = MC.retreat_variety_findings(kinds)
        self.assertEqual([item["rule"] for item in found], ["TRIPO-RETREAT-VARIETY"])
        self.assertEqual(found[0]["units"], ["a", "b", "c"])

    def test_a_varied_mod_passes(self):
        self.assertEqual(MC.retreat_variety_findings({"a": "backward", "b": "turned", "c": "other", "d": "other"}), [])

    def test_a_mod_of_fewer_than_three_retreats_is_not_judged(self):
        self.assertEqual(MC.retreat_variety_findings({"a": "backward", "b": "backward"}), [])

    def test_the_cap_sits_below_the_share_the_review_found(self):
        # the reviewed mod had 15 backward walks in 37 retreats (0.41); the cap must refuse that and allow a third
        self.assertLess(MC.MAX_BACKWARD_SHARE, 15 / 37)
        self.assertGreaterEqual(MC.MAX_BACKWARD_SHARE, 1 / 3)


class LimbWarp(unittest.TestCase):
    def test_a_limb_that_keeps_its_length_passes(self):
        mesh = humanoid()
        anim = moving(mesh, [{}, {}], frames=6)
        change, _ = body_pass.limb_warp(mesh, anim)
        self.assertLess(change, 1e-6)

    def test_a_stretched_forearm_is_found(self):
        mesh = humanoid()
        anim = moving(mesh, [{}, {}], frames=6)
        index = mesh.bones.index("LeftForeArm")
        anim.channels["LeftForeArm"]["t"][3] = anim.channels["LeftForeArm"]["t"][3] * 2.0
        change, bone = body_pass.limb_warp(mesh, anim)
        self.assertEqual(bone, "LeftForeArm")
        self.assertGreater(change, MC.MAX_LIMB_CHANGE)
        self.assertGreater(index, 0)


class Limits(unittest.TestCase):
    def test_every_limit_is_set(self):
        for name in ("MIN_STOP", "MAX_WINDUP", "MAX_WEAPON_INSIDE", "MAX_PASS_SHARE", "MAX_LIMB_CHANGE", "MAX_BACKWARD_SHARE", "MAX_OFFHAND_OFF", "MAX_WEAPON_BELOW_GROUND", "MIN_THRUST_FORWARD", "MIN_AIM_RUN"):
            self.assertGreater(getattr(MC, name), 0.0, name)

    def test_the_rules_are_named(self):
        self.assertEqual(len(MC.RULES), 9)


if __name__ == "__main__":
    unittest.main()
