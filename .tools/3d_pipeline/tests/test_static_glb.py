"""A Tripo mount export is made fit for the plain-model route: the rig dropped and the animal's axis turned onto Y (lib/static_glb)."""

from __future__ import annotations

import math
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lib import mount_size, static_glb  # noqa: E402


def quadruped(yaw_degrees: float, rigged: bool) -> bytes:
    """Four feet at the corners of a 0.3 x 0.9 rectangle (long along Y), a body slab on them, turned by `yaw_degrees`, as a GLB."""

    rng = np.random.default_rng(3)
    parts = []
    for x in (-0.15, 0.15):
        for y in (-0.45, 0.45):
            leg = np.c_[x + rng.uniform(-0.03, 0.03, 400), y + rng.uniform(-0.03, 0.03, 400), rng.uniform(0.0, 0.4, 400)]
            parts.append(leg)
    parts.append(np.c_[rng.uniform(-0.2, 0.2, 2000), rng.uniform(-0.55, 0.55, 2000), rng.uniform(0.4, 0.6, 2000)])
    points = np.concatenate(parts)
    angle = math.radians(yaw_degrees)
    c, s = math.cos(angle), math.sin(angle)
    turned = np.c_[points[:, 0] * c - points[:, 1] * s, points[:, 0] * s + points[:, 1] * c, points[:, 2]]
    gltf = np.c_[turned[:, 0], turned[:, 2], -turned[:, 1]].astype(np.float32)  # working (x, y, z up) to glTF (x, z, -y)
    normals = np.tile(np.array([0.0, 0.0, 1.0], np.float32), (len(gltf), 1))
    triangles = np.arange(len(gltf) // 3 * 3, dtype=np.uint32)
    blob = gltf.tobytes() + normals.tobytes() + triangles.tobytes()
    document = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(blob)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": gltf.nbytes},
            {"buffer": 0, "byteOffset": gltf.nbytes, "byteLength": normals.nbytes},
            {"buffer": 0, "byteOffset": gltf.nbytes + normals.nbytes, "byteLength": triangles.nbytes},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(gltf), "type": "VEC3", "min": gltf.min(0).tolist(), "max": gltf.max(0).tolist()},
            {"bufferView": 1, "componentType": 5126, "count": len(gltf), "type": "VEC3"},
            {"bufferView": 2, "componentType": 5125, "count": len(triangles), "type": "SCALAR"},
        ],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": 2}]}],
        "nodes": [{"mesh": 0}],
        "scenes": [{"nodes": [0]}],
        "scene": 0,
    }
    if rigged:
        document["nodes"] = [{"children": [1], "matrix": [0, 0, 1, 0, 0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 0, 1]}, {"mesh": 0, "skin": 0}, {"name": "bone"}]
        document["scenes"] = [{"nodes": [0]}]
        document["skins"] = [{"joints": [2]}]
    return static_glb.join_glb(document, blob)


class StaticGlbTests(unittest.TestCase):
    def prepare(self, yaw: float, rigged: bool, load: bool = False):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "m.glb"
        path.write_bytes(quadruped(yaw, rigged))
        return path, static_glb.prepare_mount_glb(path, load)

    def test_a_yawed_animal_is_turned_onto_y(self):
        path, report = self.prepare(40.0, rigged=False)
        self.assertTrue(report["turned"])
        points, _ = mount_size.read_glb(path)
        self.assertGreater(float(np.ptp(points[:, 1])), 1.0)  # the 0.9 + body length lies along Y again
        self.assertLess(float(np.ptp(points[:, 0])), 0.5)

    def test_an_aligned_plain_model_is_left_untouched(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "m.glb"
        original = quadruped(0.0, rigged=False)
        path.write_bytes(original)
        report = static_glb.prepare_mount_glb(path, False)
        self.assertFalse(report["turned"])
        self.assertFalse(report["rig_dropped"])
        self.assertEqual(path.read_bytes(), original)

    def test_a_tripo_rig_is_dropped(self):
        path, report = self.prepare(0.0, rigged=True)
        self.assertTrue(report["rig_dropped"])
        document, _ = static_glb.split_glb(path.read_bytes())
        self.assertNotIn("skins", document)
        self.assertEqual(document["nodes"], [{"name": "mesh_0", "mesh": 0}])

    def test_zero_area_triangles_are_dropped(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "m.glb"
        data = quadruped(0.0, rigged=False)
        document, binary = static_glb.split_glb(data)
        index = document["accessors"][2]
        view = document["bufferViews"][2]
        indices = np.frombuffer(binary, np.uint32, index["count"], view["byteOffset"])
        indices[0:3] = [5, 5, 5]  # one triangle of a single point
        path.write_bytes(static_glb.join_glb(document, bytes(binary)))
        report = static_glb.prepare_mount_glb(path, False)
        self.assertEqual(report["degenerate_triangles_dropped"], 1)
        after, _ = static_glb.split_glb(path.read_bytes())
        self.assertEqual(after["accessors"][2]["count"], index["count"] - 3)

    def test_the_turn_follows_the_sign_of_the_yaw(self):
        for yaw in (-35.0, 35.0):
            path, _ = self.prepare(yaw, rigged=False)
            points, triangles = mount_size.read_glb(path)
            self.assertLess(abs(static_glb.feet_yaw_degrees(points, triangles, False)), 1.5, yaw)


if __name__ == "__main__":
    unittest.main()
