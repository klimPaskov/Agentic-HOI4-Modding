"""lib/vanilla_bind_check.py on in-memory skinned meshes: the skeleton, the weights and the bones an exported vanilla-rig body may use."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from lib import pdx_deform, vanilla_bind_check as C


def mesh(bones=("Root", "Hip", "head"), weight=1.0, joints_per_vertex=1, vertices=6):
    inverse = np.stack([np.eye(4) for _ in bones])
    for i in range(len(bones)):
        inverse[i][0, 3] = -0.1 * i
    joints = np.full((vertices, 4), -1, dtype=np.int64)
    weights = np.zeros((vertices, 4))
    for k in range(joints_per_vertex):
        joints[:, k] = k % len(bones)
        weights[:, k] = weight / joints_per_vertex
    return pdx_deform.SkinnedMesh(
        positions=np.zeros((vertices, 3)), triangles=np.zeros((0, 3), dtype=np.int64), joints=joints, weights=weights, bones=list(bones),
        parents=[-1] + [0] * (len(bones) - 1), inverse_bind=inverse, collision=np.zeros(vertices, dtype=bool),
    )


class Check(unittest.TestCase):
    def test_a_clean_export_passes(self):
        result = C.check_meshes(mesh(joints_per_vertex=2), mesh())
        self.assertTrue(result["passed"], result["problems"])
        self.assertEqual(result["max_influences"], 2)
        self.assertEqual(result["bones_used"], ["Hip", "Root"])

    def test_an_altered_skeleton_is_named(self):
        changed = mesh()
        changed.inverse_bind[1][0, 3] += 1.0
        result = C.check_meshes(changed, mesh())
        self.assertFalse(result["passed"])
        self.assertTrue(any("Hip has a different inverse bind" in p for p in result["problems"]))

    def test_unweighted_vertices_and_foreign_bones_fail(self):
        result = C.check_meshes(mesh(weight=0.5), mesh())
        self.assertTrue(any("carry no full skin weight" in p for p in result["problems"]))
        exported = mesh(bones=("Root", "Hip", "head", "Tail"))
        exported.joints[:, 0] = 3
        result = C.check_meshes(exported, mesh())
        self.assertTrue(any("Tail is not in vanilla" in p for p in result["problems"]))
        self.assertTrue(any("weights sit on bones vanilla lacks: Tail" in p for p in result["problems"]))


if __name__ == "__main__":
    unittest.main()
