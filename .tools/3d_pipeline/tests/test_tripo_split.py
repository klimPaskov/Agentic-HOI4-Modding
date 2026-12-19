"""lib/tripo_split.find_weapon: the weapon modelled in the hand is found by its hand weights, finger skin and cloth stay in the body."""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib import tripo_split as S


def tube(x, y, z0, z1, radius, rings, sides=8):
    """A closed-side tube along z: (points, triangles)."""

    angles = np.linspace(0, 2 * np.pi, sides, endpoint=False)
    points = np.array([[x + radius * np.cos(a), y + radius * np.sin(a), z] for z in np.linspace(z0, z1, rings) for a in angles])
    tris = []
    for r in range(rings - 1):
        for s in range(sides):
            a, b = r * sides + s, r * sides + (s + 1) % sides
            tris += [[a, b, a + sides], [b, b + sides, a + sides]]
    return points, np.array(tris)


def scene(cloth_weight=0.9, spear=True):
    """A body column (height 1), a spear through a palm at (0.25, 0, 0.5) from z 0.02 to 0.98, a fist of finger skin round the palm, and a
    short strip of cloth by the hand skinned to the fingers."""

    parts, weights = [], []
    body, body_t = tube(0.0, 0.0, 0.0, 1.0, 0.12, 21)
    parts.append((body, body_t)); weights.append(np.zeros(len(body)))
    if spear:
        pole, pole_t = tube(0.25, 0.0, 0.02, 0.98, 0.01, 49, 6)
        w = np.ones(len(pole))
        near = np.abs(pole[:, 2] - 0.5) < 0.08
        w[near] = 0.6  # inside the fist the rig mixes hand and forearm
        parts.append((pole, pole_t)); weights.append(w)
    fist, fist_t = tube(0.25, 0.0, 0.46, 0.54, 0.03, 5)
    parts.append((fist, fist_t)); weights.append(np.ones(len(fist)))
    cloth, cloth_t = tube(0.2, 0.05, 0.40, 0.46, 0.02, 4)
    parts.append((cloth, cloth_t)); weights.append(np.full(len(cloth), cloth_weight))
    points, tris, offset = [], [], 0
    for p, t in parts:
        points.append(p); tris.append(t + offset); offset += len(p)
    return np.concatenate(points), np.concatenate(weights), np.concatenate(tris), [len(p) for p, _t in parts]


class FindWeaponTest(unittest.TestCase):
    def test_spear_found_whole_and_alone(self):
        points, weights, tris, sizes = scene()
        found = S.find_weapon(points, weights, np.array([0.25, 0.0, 0.5]), tris)
        body, spear, fist, cloth = np.split(found["mask"], np.cumsum(sizes)[:-1])
        self.assertFalse(body.any())
        self.assertTrue(spear.all(), "the haft inside the fist belongs to the weapon too")
        self.assertFalse(fist.any(), "finger skin wraps the haft further out and stays in the body")
        self.assertFalse(cloth.any(), "cloth by the hand reaches too little from the palm")
        self.assertAlmostEqual(found["length_share"], 0.96, places=2)
        self.assertGreater(abs(found["head_dir"][2]), 0.99)
        np.testing.assert_allclose(found["grip"], [0.25, 0.0, 0.5], atol=0.01)

    def test_no_weapon_in_the_hand_is_refused(self):
        points, weights, tris, _sizes = scene(spear=False)
        with self.assertRaises(S.NoWeapon):
            S.find_weapon(points, weights, np.array([0.25, 0.0, 0.5]), tris)


class FindStrappedTest(unittest.TestCase):
    def test_shield_off_the_forearm_is_found_and_the_arm_is_not(self):
        arm, arm_t = tube(-0.3, 0.0, 0.40, 0.65, 0.025, 11)  # the forearm skin, close round the bone
        shield, shield_t = tube(-0.3, -0.15, 0.38, 0.72, 0.09, 9, 16)  # a drum standing off the arm, as a shield on its strap
        points = np.concatenate([arm, shield])
        tris = np.concatenate([arm_t, shield_t + len(arm)])
        points = np.concatenate([points, [[0, 0, 0], [0, 0, 1.0]]])  # the body's height
        weights = np.concatenate([np.ones(len(arm)), np.ones(len(shield)), [0, 0]])
        mask = S.find_strapped(points, weights, (np.array([-0.3, 0, 0.65]), np.array([-0.3, 0, 0.40])), tris)
        self.assertFalse(mask[: len(arm)].any())
        self.assertGreater(mask[len(arm): len(arm) + len(shield)].mean(), 0.9)


if __name__ == "__main__":
    unittest.main()


class ShieldCrumbsTest(unittest.TestCase):
    def test_crumbs_on_the_shield_go_with_it_and_the_arm_stays(self):
        # A shield disc of 40 faces, a 4-face crumb on its surface left out of the strap mask, and an arm tube beside the
        # disc: the crumb goes with the shield (it drifted 4.9% of the height left on the forearm), the arm stays (it is the body).
        angles = np.linspace(0, 2 * np.pi, 21)[:-1]
        disc = np.array([[0.0, 0.3, 0.6]] + [[0.15 * np.cos(a), 0.3, 0.6 + 0.15 * np.sin(a)] for a in angles])
        disc_faces = [(0, 1 + k, 1 + (k + 1) % 20) for k in range(20)] * 2
        crumb = disc[[0, 1, 2, 3, 4]] + [0.0, 0.0005, 0.0]
        crumb_faces = [(21, 22, 23), (21, 23, 24), (21, 24, 25), (21, 25, 22)]
        arm, arm_tris = tube(0.0, 0.2, 0.3, 0.6, 0.04, 5, sides=8)
        rest = np.vstack([disc, crumb, arm, [[0.0, 0.0, 0.0], [0.0, 0.0, 1.0]]])
        faces = disc_faces + crumb_faces + [tuple(int(v) + 26 for v in f) for f in arm_tris] + [(len(rest) - 2, len(rest) - 1, 26)]
        in_shield = np.array([True] * len(disc_faces) + [False] * (len(faces) - len(disc_faces)))
        extra = S.shield_crumbs(rest, faces, in_shield)
        self.assertTrue(extra[len(disc_faces):len(disc_faces) + 4].all())
        self.assertFalse(extra[len(disc_faces) + 4:].any())
        self.assertFalse(extra[:len(disc_faces)].any())

    def test_a_small_piece_off_the_shield_stays(self):
        rest = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.5, 0.5, 0.5], [0.6, 0.5, 0.5], [0.5, 0.6, 0.5]])
        extra = S.shield_crumbs(rest, [(0, 1, 2), (3, 4, 5)], np.array([True, False]))
        self.assertFalse(extra.any())


class HaftGapTest(unittest.TestCase):
    def test_the_gap_in_the_fist_is_found(self):
        low, _ = tube(0, 0, 0.0, 0.45, 0.01, 46)
        high, _ = tube(0, 0, 0.5, 1.0, 0.01, 51)
        gap = S.haft_gap(np.vstack([low, high]), np.array([0, 0, 0.47]), np.array([0, 0, 1.0]), 0.01, 1.0)
        self.assertIsNotNone(gap)
        self.assertAlmostEqual(gap[0], -0.02, places=3)
        self.assertAlmostEqual(gap[1], 0.03, places=3)

    def test_a_whole_haft_has_no_gap(self):
        whole, _ = tube(0, 0, 0.0, 1.0, 0.01, 30)
        self.assertIsNone(S.haft_gap(whole, np.array([0, 0, 0.47]), np.array([0, 0, 1.0]), 0.01, 1.0))
