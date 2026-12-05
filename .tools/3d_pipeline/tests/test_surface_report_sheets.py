"""surface_report names a closed part inside out only when it can enclose a volume."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib import pdx_deform


def mesh_of(positions, triangles):
    positions = np.asarray(positions, float)
    count = len(positions)
    return pdx_deform.SkinnedMesh(
        positions=positions, triangles=np.asarray(triangles, dtype=np.int64), joints=np.array([[0, -1, -1, -1]] * count),
        weights=np.array([[1.0, 0.0, 0.0, 0.0]] * count), bones=["root"], parents=[-1], inverse_bind=np.array([np.eye(4)]),
    )


CUBE = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]]
OUT = [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]]


class InsideOut(unittest.TestCase):
    def test_a_closed_part_facing_inward_is_named(self) -> None:
        report = pdx_deform.surface_report(mesh_of(CUBE, [[a, c, b] for a, b, c in OUT]))
        self.assertEqual(report.inside_out_parts, [12])

    def test_a_closed_part_facing_outward_is_not(self) -> None:
        self.assertEqual(pdx_deform.surface_report(mesh_of(CUBE, OUT)).inside_out_parts, [])

    def test_a_doubled_sheet_has_no_inside_to_be_inside_out(self) -> None:
        # the same triangle twice (a thin fender exported as two coincident sheets): every edge is shared by both, so the
        # part reads as closed, and its signed volume (taken from the origin) is negative whenever the sheet faces it
        sheet = [[37.113, 41.317, 29.971], [37.921, 41.409, 30.288], [37.331, 42.037, 30.019]]
        for corners in (sheet, sheet[::-1]):
            report = pdx_deform.surface_report(mesh_of(corners, [[0, 1, 2], [0, 1, 2]]))
            self.assertEqual(report.inside_out_parts, [])


if __name__ == "__main__":
    unittest.main()
