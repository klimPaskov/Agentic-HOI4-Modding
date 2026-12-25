"""Regression examples for the hand placement, low stride and preview of a completed unit."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

PIPE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPE))

from armed import equip, field_motion, gun_nodes, port, stock_fit


def stock_with_guard(y):
    # The stock has only two rings of vertices. The loop under the stock and a
    # bolt on top are separate shells, as in a typical low-poly weapon.
    points, faces = [], []

    def block(back, front, bottom, top):
        start = len(points)
        for end in (back, front):
            for x, z in ((-.02, bottom), (.02, bottom), (.02, top), (-.02, top)):
                points.append([x, end, z])
        for i in range(4):
            a, b = start + i, start + (i + 1) % 4
            faces.extend([[a, b, b + 4], [b + 4, a + 4, a]])

    block(-.3, .7, -.02, .02)
    block(.01, .045, .02, .05)
    if y is not None:
        block(y, y + .05, -.047, -.02)
    return np.array(points), np.array(faces)


class Rifle(unittest.TestCase):
    def test_colour_follows_the_active_material_past_an_unused_normal_map(self):
        doc = {"meshes": [{"primitives": [{"material": 1}]}],
               "materials": [{}, {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
               "textures": [{"extensions": {"EXT_texture_webp": {"source": 1}}}, {"source": 0}],
               "images": [{"bufferView": 0}, {"bufferView": 1}],
               "bufferViews": [{"byteOffset": 0}, {"byteOffset": 256}]}
        pbr = equip.material(doc)["pbrMetallicRoughness"]
        self.assertEqual(equip.image_view(doc, pbr["baseColorTexture"])["byteOffset"], 256)
        with self.assertRaisesRegex(equip.Stop, "base colour"):
            equip.image_view(doc, None)

    def test_muzzle_marker_and_mesh_share_coordinates_even_with_a_protruding_bayonet(self):
        from scipy.spatial.transform import Rotation

        placement = np.eye(4)
        placement[:3, 3] = [.0, .8, .03]
        doc = {"nodes": [{"translation": [0., 1., 0.], "children": [1, 2]},
                         {"mesh": 0}, {"name": "muzzle", "matrix": placement.T.ravel().tolist()}]}
        muzzle = gun_nodes.locations(doc)["muzzle"]
        np.testing.assert_allclose(muzzle, [0., .8, .03])
        gun = {"line": [0., 1., 0.], "top": [0., 0., 1.], "muzzle": muzzle}
        blade = np.array([[-.05, -.2, 0.], [0., .8, .03], [0., 1., .01]])
        tip, quaternion = stock_fit.muzzle_frame(blade, np.eye(4), gun, 1.8)
        np.testing.assert_allclose(tip, [0., .8072, .03])
        np.testing.assert_allclose(Rotation.from_quat(quaternion).apply([0., 0., -1.]), gun["line"], atol=1e-10)
        del gun["muzzle"]
        fallback, _ = stock_fit.muzzle_frame(blade, np.eye(4), gun, 1.8)
        self.assertAlmostEqual(fallback[1], 1.0072)

    def test_move_the_hand_forward_or_back_to_meet_the_guard(self):
        for start in (.034, .110):
            with self.subTest(start=start):
                points, faces = stock_with_guard(start)
                grip = stock_fit.stock_grip(points, faces, np.zeros(3), .062)
                self.assertAlmostEqual(start - grip[1], .065, delta=.002)
                np.testing.assert_allclose(grip[[0, 2]], 0., atol=1e-8)

    def test_a_bolt_above_the_stock_does_not_move_the_firing_hand(self):
        points, faces = stock_with_guard(None)
        mark = np.array([0., .003, -.002])
        np.testing.assert_array_equal(stock_fit.stock_grip(points, faces, mark, .062), mark)

    def test_long_stock_clears_the_thigh_by_turning_upright(self):
        thigh = np.array([[-.18, -.35, .145], [-.02, -.35, .145],
                           [-.18, -.52, .145], [-.02, -.52, .145]])
        faces = np.array([[0, 1, 2], [1, 2, 3]])
        shoulder = np.array([-.10, .0, .0])
        goal = np.array([[-.055, -.225, .185], [-.055, -.225, .50]])
        grips = port.within_reach(shoulder, goal, .32)
        self.assertAlmostEqual(np.linalg.norm(grips[1] - shoulder), .32)
        tilted = np.array([[-.07, -.15, -.055]])
        upright = np.array([[-.07, -.16, -.01]])
        gap = port.clearance(thigh, faces, grips, [tilted, upright])
        self.assertAlmostEqual(gap[0, 0], -.015)
        self.assertAlmostEqual(gap[1, 0], .030)

    def test_low_retreat_continuous_across_the_loop(self):
        samples = np.array([field_motion.foot_path(phase) for phase in np.linspace(0, 1, 201)])
        np.testing.assert_allclose(samples[0], samples[-1], atol=1e-8)
        self.assertGreater(samples[:, 1].max(), .04)
        self.assertLess(samples[:, 1].max(), .09)
        self.assertLess(np.diff(samples[:, 0]).max(), .012)
        self.assertLess(np.ptp(np.diff(samples[:80, 0])), 1e-8)


if __name__ == "__main__":
    unittest.main()
