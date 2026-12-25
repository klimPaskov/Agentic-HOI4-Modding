"""Independent cloth panels must keep their seam while adjacent loose fabric stretches."""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from armed.soft_cloth import sewn_contacts


class ClothContacts(unittest.TestCase):
    def test_only_matched_contacts_survive_face_reordering(self):
        # A triangular hem beside a closed torso. Only its first corner shares
        # both the position and the bone mix of the skin underneath.
        points = np.array([
            [0, 0, 0], [.1, 0, 0], [0, .1, 0], [0, 0, -.1],
            [0, 0, .011], [.1, 0, .011], [0, .1, .04],
        ])
        triangles = np.array([[0, 1, 2], [1, 2, 3], [0, 1, 3], [0, 2, 3], [4, 5, 6]])
        weights = np.array([[.5, .5]] * 4 + [[.48, .52], [.9, .1], [.5, .5]])
        for faces in (triangles, triangles[::-1, ::-1]):
            held = sewn_contacts(points, faces, weights)
            np.testing.assert_array_equal(np.flatnonzero(held), [0, 4])


if __name__ == "__main__":
    unittest.main()
