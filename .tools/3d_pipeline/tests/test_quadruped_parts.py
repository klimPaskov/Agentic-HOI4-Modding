"""A loose piece of a quadruped follows the bone its job rule names, without Blender (adapter/quadruped_parts.py)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE / "adapter"))

import quadruped_parts as qparts

NAMES = ["Root", "Rear_Left_Hoof", "Tail_03"]
LANDMARKS = {"height": 1.0, "centre_x": 0.0, "mid_y": 0.0}


def tetra(origin, size=0.05):
    """Four points and four triangles of a small closed shell at `origin`."""

    o = np.asarray(origin, dtype=float)
    pts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float) * size + o
    return pts, np.array([[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]])


def scene():
    """A body (a larger shell), a wisp low behind it and a shell on the other side, with every vertex on the Rear_Left_Hoof bone."""

    body_points, body_triangles = tetra((-0.2, -0.2, 0.3), 0.4)
    body_points = np.vstack([body_points, body_points[[1]] + [0.1, 0.1, 0.1]])  # a fifth vertex: the body has the most vertices
    body_triangles = np.vstack([body_triangles, [[1, 2, 4]]])
    shells = [(body_points, body_triangles), tetra((0.1, 0.4, 0.05)), tetra((-0.3, -0.4, 0.05))]
    points, triangles, base = [], [], 0
    for pts, tri in shells:
        points.append(pts)
        triangles.append(tri + base)
        base += len(pts)
    points = np.concatenate(points)
    indices = np.ones((len(points), 4), dtype=int)
    weights = np.zeros((len(points), 4))
    weights[:, 0] = 1.0
    return points, np.concatenate(triangles), indices, weights


class BindPartsTests(unittest.TestCase):
    def test_a_piece_inside_the_box_follows_the_named_bone_and_the_rest_keep_theirs(self):
        points, triangles, indices, weights = scene()
        box = {"x": [0.0, 0.3], "y": [0.3, 0.6], "z": [0.0, 0.2]}
        out_i, out_w, report = qparts.bind_parts(points, triangles, NAMES, [{"box": box, "bone": "Tail_03"}], LANDMARKS, indices, weights)
        wisp = (points[:, 1] > 0.3)
        self.assertTrue((out_i[wisp] == 2).all())
        self.assertTrue(np.allclose(out_w[wisp][:, 0], 1.0) and np.allclose(out_w[wisp][:, 1:], 0.0))
        self.assertTrue((out_i[~wisp] == 1).all())
        self.assertEqual(report["bound_pieces"], [{"vertices": 4, "bone": "Tail_03"}])

    def test_the_body_is_never_bound(self):
        points, triangles, indices, weights = scene()
        everything = {"x": [-1.0, 1.0], "y": [-1.0, 1.0], "z": [0.0, 1.0]}
        out_i, _, report = qparts.bind_parts(points, triangles, NAMES, [{"box": everything, "bone": "Tail_03"}], LANDMARKS, indices, weights)
        body = points[:, 2] > 0.25
        self.assertTrue((out_i[body] == 1).all())
        self.assertEqual(len(report["bound_pieces"]), 2)

    def test_a_rule_that_matches_nothing_lists_the_pieces(self):
        points, triangles, indices, weights = scene()
        rule = {"box": {"x": [5.0, 6.0], "y": [5.0, 6.0], "z": [5.0, 6.0]}, "bone": "Tail_03"}
        with self.assertRaises(qparts.PartsError) as caught:
            qparts.bind_parts(points, triangles, NAMES, [rule], LANDMARKS, indices, weights)
        self.assertIn("matched no loose piece", str(caught.exception))
        self.assertIn("vertices", str(caught.exception))

    def test_an_unknown_bone_is_refused(self):
        points, triangles, indices, weights = scene()
        with self.assertRaises(qparts.PartsError):
            qparts.bind_parts(points, triangles, NAMES, [{"box": {"x": [0, 1]}, "bone": "Wing_9"}], LANDMARKS, indices, weights)

    def test_pieces_are_welded_across_a_texture_seam(self):
        """A vertex split in two at a seam (same position, two indices) does not make two pieces."""

        points, triangles = tetra((0, 0, 0.5), 0.5)
        seam = np.vstack([points, points[[1]]])  # vertex 4 repeats vertex 1
        triangles = np.vstack([triangles[:2], [[4, 2, 3]], triangles[3:]])
        labels = qparts.piece_labels(seam, triangles)
        self.assertEqual(len(set(labels.tolist())), 1)

    def test_describe_lists_the_loose_pieces_largest_first(self):
        points, triangles, _, _ = scene()
        rows = qparts.describe(points, triangles, LANDMARKS)
        self.assertEqual([row["vertices"] for row in rows], [4, 4])
        self.assertEqual(set(rows[0]["box"]), {"x", "y", "z"})


TAIL_NAMES = ["Root", "Spine", "Rear_Left_Cannon", "Tail_03"]


def limb_scene():
    """A body shell (the most vertices, on the Spine) and a tail shell whose lower half the position weights gave to a hind leg."""

    body_points, body_triangles = tetra((-0.2, -0.2, 0.3), 0.4)
    extra = body_points[[1]] + np.arange(1, 11)[:, None] * [0.01, 0.01, 0.01]  # ten more vertices: the body has the most
    body_triangles = np.vstack([body_triangles] + [[[1, 2, 4 + k]] for k in range(10)])
    body_points = np.vstack([body_points, extra])
    tail = []
    tail_triangles = []
    for k in range(6):  # a ribbon hanging down from z 0.5 to 0.0
        tail += [(0.3, 0.3, 0.5 - 0.09 * k), (0.33, 0.3, 0.5 - 0.09 * k)]
        if k:
            a = 2 * (k - 1)
            tail_triangles += [(a, a + 1, a + 2), (a + 1, a + 3, a + 2)]
    points = np.vstack([body_points, np.array(tail)])
    triangles = np.vstack([body_triangles, np.array(tail_triangles) + len(body_points)])
    indices = np.ones((len(points), 4), dtype=int)  # Spine
    weights = np.zeros((len(points), 4))
    weights[:, 0] = 1.0
    start = len(body_points)
    indices[start:] = 3  # Tail_03
    indices[start + 8:] = 2  # the tail's last four vertices went to Rear_Left_Cannon
    return points, triangles, indices, weights, start


class UnifyLimbsTests(unittest.TestCase):
    def test_a_tail_end_skinned_to_a_leg_follows_the_tail(self):
        points, triangles, indices, weights, start = limb_scene()
        out_i, out_w, report = qparts.unify_limbs(points, triangles, TAIL_NAMES, indices, weights)
        self.assertTrue((out_i[start:, 0] == 3).all())
        self.assertTrue(np.allclose(out_w.sum(axis=1), 1.0))
        self.assertEqual(report["unified_pieces"], [{"vertices": 4, "limb": "Tail"}])

    def test_the_body_and_a_piece_with_one_limb_stay_as_they_are(self):
        points, triangles, indices, weights, start = limb_scene()
        indices[start + 8:] = 3
        out_i, out_w, report = qparts.unify_limbs(points, triangles, TAIL_NAMES, indices, weights)
        self.assertTrue((out_i == indices).all() and (out_w == weights).all())
        self.assertEqual(report["unified_pieces"], [])

    def test_a_piece_with_no_limb_majority_is_left_alone(self):
        points, triangles, indices, weights, start = limb_scene()
        indices[start:start + 6] = 3
        indices[start + 6:] = 2  # half the piece on the tail, half on the leg: no majority
        out_i, _w, report = qparts.unify_limbs(points, triangles, TAIL_NAMES, indices, weights)
        self.assertEqual(report["unified_pieces"], [])
        self.assertTrue((out_i == indices).all())

    def test_a_piece_that_lies_mostly_on_the_body_is_left_alone(self):
        """Barding or a mane: mostly Spine, a little tail and leg weight. Body weight counts in the whole, so no limb holds a majority."""

        points, triangles, indices, weights, start = limb_scene()
        indices[start:start + 9] = 1  # nine of twelve vertices on the Spine
        indices[start + 9:start + 11] = 3
        indices[start + 11:] = 2
        out_i, _w, report = qparts.unify_limbs(points, triangles, TAIL_NAMES, indices, weights)
        self.assertEqual(report["unified_pieces"], [])
        self.assertTrue((out_i == indices).all())


class BindPartsRuleTests(unittest.TestCase):
    def test_a_rule_whose_pieces_an_earlier_rule_took_still_counts_as_matched(self):
        points, triangles, indices, weights = scene()
        everything = {"x": [-1.0, 1.0], "y": [-1.0, 1.0], "z": [0.0, 1.0]}
        wisp = {"x": [0.0, 0.3], "y": [0.3, 0.6], "z": [0.0, 0.2]}
        rules = [{"box": everything, "bone": "Tail_03"}, {"box": wisp, "bone": "Rear_Left_Hoof"}]
        out_i, _w, report = qparts.bind_parts(points, triangles, NAMES, rules, LANDMARKS, indices, weights)
        self.assertTrue((out_i[points[:, 1] > 0.3] == 2).all())  # the first rule that holds a piece wins
        self.assertEqual(len(report["bound_pieces"]), 2)

    def test_a_bone_that_does_not_deform_is_refused(self):
        points, triangles, indices, weights = scene()
        rule = {"box": {"x": [-1.0, 1.0], "y": [-1.0, 1.0], "z": [0.0, 1.0]}, "bone": "Root"}
        with self.assertRaises(qparts.PartsError) as caught:
            qparts.bind_parts(points, triangles, NAMES, [rule], LANDMARKS, indices, weights, fixed=["Root"])
        self.assertIn("deforming bone", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
