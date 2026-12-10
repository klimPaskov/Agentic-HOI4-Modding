"""adapter/vanilla_rig.py on a synthetic vanilla-like body (a box per bone, Y up): nearest surface point, weight transfer, fitting a differently
sized and turned T-posed body to the vanilla rest pose, the fit and proportion verdicts and the skeleton comparison. No Blender, no game files."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE / "adapter"))

import vanilla_rig as V

BONES = ["Hip", "head", "LeftArm", "LeftForeArm", "LeftHand", "RightArm", "RightForeArm", "RightHand",
         "LeftUpLeg", "LeftLeg", "LeftFoot", "RightUpLeg", "RightLeg", "RightFoot"]
CUBE = [(0, 1, 2), (0, 2, 3), (4, 6, 5), (4, 7, 6), (0, 4, 5), (0, 5, 1), (1, 5, 6), (1, 6, 2), (2, 6, 7), (2, 7, 3), (3, 7, 4), (3, 4, 0)]


def box(start, end, radius):
    start, end = np.asarray(start, dtype=float), np.asarray(end, dtype=float)
    d = (end - start) / np.linalg.norm(end - start)
    p1 = np.array([0.0, 0.0, 1.0])
    p2 = np.cross(d, p1)
    ring = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
    return np.array([s + radius * (a * p1 + b * p2) for s in (start, end) for a, b in ring])


def body(arm_degrees=36.0, scale=1.0, bulk=1.0, hands=True):
    """A 1.8 tall body: Y up, the left arm on +X, the arms hanging `arm_degrees` below horizontal. Returns positions, triangles, joints,
    weights (every vertex on one bone) and the bone positions."""

    a = np.radians(arm_degrees)
    direction = np.array([np.cos(a), -np.sin(a), 0.0])
    joints = {"Hip": (0, 0.9, 0), "head": (0, 1.5, 0), "LeftUpLeg": (0.1, 0.9, 0), "LeftLeg": (0.1, 0.5, 0), "LeftFoot": (0.1, 0.08, 0),
              "RightUpLeg": (-0.1, 0.9, 0), "RightLeg": (-0.1, 0.5, 0), "RightFoot": (-0.1, 0.08, 0)}
    segments = [("Hip", (0, 0.9, 0), (0, 1.5, 0), 0.16 * bulk), ("head", (0, 1.5, 0), (0, 1.8, 0), 0.1 * bulk),
                ("LeftUpLeg", (0.1, 0.9, 0), (0.1, 0.5, 0), 0.07 * bulk), ("LeftLeg", (0.1, 0.5, 0), (0.1, 0.08, 0), 0.06 * bulk),
                ("LeftFoot", (0.1, 0.08, 0), (0.1, 0.0, 0.0), 0.05 * bulk),
                ("RightUpLeg", (-0.1, 0.9, 0), (-0.1, 0.5, 0), 0.07 * bulk), ("RightLeg", (-0.1, 0.5, 0), (-0.1, 0.08, 0), 0.06 * bulk),
                ("RightFoot", (-0.1, 0.08, 0), (-0.1, 0.0, 0.0), 0.05 * bulk)]
    for side, sign in (("Left", 1.0), ("Right", -1.0)):
        flip = np.array([sign, 1.0, 1.0])
        pivot = np.array([0.2 * sign, 1.45, 0.0])
        points = [pivot, pivot + flip * direction * 0.3, pivot + flip * direction * 0.55, pivot + flip * direction * 0.65]
        for name, begin, end, r in (("Arm", 0, 1, 0.05), ("ForeArm", 1, 2, 0.045), ("Hand", 2, 3, 0.04)):
            if name == "Hand" and not hands:
                continue
            segments.append((side + name, points[begin], points[end], r * bulk))
        joints[side + "Arm"], joints[side + "ForeArm"], joints[side + "Hand"] = points[0], points[1], points[2]
    positions, triangles, bone_ids = [], [], []
    for name, start, end, radius in segments:
        base = len(positions)
        positions.extend(box(start, end, radius))
        triangles.extend((base + i, base + j, base + k) for i, j, k in CUBE)
        bone_ids.extend([BONES.index(name)] * 8)
    positions = np.array(positions)
    forward = np.isin(np.array(bone_ids), [BONES.index(n) for n in ("head", "LeftFoot", "RightFoot")])
    positions[forward, 2] += 0.08  # head and toes forward, so the body has a front
    j = np.full((len(positions), 4), -1, dtype=np.int64)
    j[:, 0] = bone_ids
    w = np.zeros((len(positions), 4))
    w[:, 0] = 1.0
    bone_positions = {k: np.asarray(v, dtype=float) * scale for k, v in joints.items()}
    return positions * scale, np.array(triangles), j, w, bone_positions


def vanilla():
    return body()


def skeleton(offset=0.0):
    matrices = []
    for i in range(len(BONES)):
        m = np.eye(4)
        m[:3, 3] = (-i * 0.1 + offset, 0.0, 0.0)
        matrices.append(m)
    parents = [-1] + [0] * (len(BONES) - 1)
    return SimpleNamespace(bones=list(BONES), parents=parents, inverse_bind=np.stack(matrices))


class NearestSurface(unittest.TestCase):
    positions = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=float)
    triangles = np.array([[0, 1, 2]])

    def query(self, point):
        index, bary, distance = V.nearest_surface(np.array([point], dtype=float), self.positions, self.triangles)
        return bary[0], distance[0]

    def test_above_the_interior(self):
        bary, distance = self.query((0.25, 0.25, 0.5))
        np.testing.assert_allclose(bary, (0.5, 0.25, 0.25), atol=1e-9)
        self.assertAlmostEqual(distance, 0.5)

    def test_beside_an_edge(self):
        bary, distance = self.query((0.5, 0.5, 0.0))
        self.assertAlmostEqual(distance, 0.0)
        np.testing.assert_allclose(bary, (0.0, 0.5, 0.5), atol=1e-9)
        bary, distance = self.query((0.5, -1.0, 0.0))
        np.testing.assert_allclose(bary, (0.5, 0.5, 0.0), atol=1e-9)
        self.assertAlmostEqual(distance, 1.0)

    def test_beyond_a_corner(self):
        bary, distance = self.query((3.0, -1.0, 0.0))
        np.testing.assert_allclose(bary, (0.0, 1.0, 0.0), atol=1e-9)
        self.assertAlmostEqual(distance, np.hypot(2.0, 1.0))

    def test_picks_the_nearer_triangle_and_chunks_agree(self):
        positions = np.vstack([self.positions, self.positions + [0, 0, 5]])
        triangles = np.array([[0, 1, 2], [3, 4, 5]])
        points = np.array([[0.2, 0.2, 4.0], [0.2, 0.2, 1.0]])
        whole = V.nearest_surface(points, positions, triangles)
        tiny = V.nearest_surface(points, positions, triangles, budget=2)
        self.assertEqual(whole[0].tolist(), [1, 0])
        for a, b in zip(whole, tiny):
            np.testing.assert_allclose(a, b)


class Transfer(unittest.TestCase):
    def test_top_influences_keep_four_and_normalise(self):
        dense = np.array([[0.4, 0.3, 0.2, 0.06, 0.04, 0.0], [0.005, 0.0, 0.0, 0.0, 0.0, 0.0]])
        joints, weights = V.top_influences(dense)
        self.assertEqual(joints[0].tolist(), [0, 1, 2, 3])
        self.assertAlmostEqual(weights[0].sum(), 1.0)
        self.assertEqual(weights[1].sum(), 0.0)
        self.assertEqual(joints[1].tolist(), [-1, -1, -1, -1])

    def test_the_same_mesh_keeps_its_bones(self):
        pos, tri, j, w, _ = vanilla()
        result = V.transfer_weights(pos, pos, tri, j, w, len(BONES))
        self.assertLess(result.distance.max(), 1e-9)
        # A vertex on a face two boxes share is as near one bone as the other, so most vertices keep their bone, not all.
        same = (V.dominant_bone(result.joints, result.weights) == j[:, 0]).mean()
        self.assertGreater(same, 0.8)
        np.testing.assert_allclose(result.weights.sum(axis=1), 1.0)

    def test_a_point_between_two_bones_blends_them(self):
        positions = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=float)
        joints = np.array([[0, -1, -1, -1], [1, -1, -1, -1], [1, -1, -1, -1]])
        weights = np.array([[1.0, 0, 0, 0]] * 3)
        result = V.transfer_weights(np.array([[0.25, 0.25, 0.3]]), positions, np.array([[0, 1, 2]]), joints, weights, 2)
        got = dict(zip(result.joints[0].tolist(), result.weights[0].tolist()))
        self.assertAlmostEqual(got[0], 0.5)
        self.assertAlmostEqual(got[1], 0.5)
        self.assertEqual(sum(1 for k in result.joints[0] if k >= 0), 2)


class Fit(unittest.TestCase):
    def test_scale_turn_and_move_are_undone(self):
        pos, *_ = vanilla()
        rotated = V.rotate_yaw(pos, V.FILE_AXES, 1, np.array([0.0, 0.0, 0.0])) * 1.6 + [0.7, 0.3, -0.4]
        fitted, info = V.fit_to_vanilla(rotated, pos, V.FILE_AXES)
        self.assertEqual(info["yaw_degrees"], 270)
        self.assertAlmostEqual(info["scale"], 1 / 1.6, places=6)
        np.testing.assert_allclose(fitted, pos, atol=1e-6)

    def test_feet_stand_on_vanilla_feet(self):
        pos, *_ = vanilla()
        fitted, _ = V.fit_to_vanilla(pos * 0.5 + [0, 4.0, 0], pos, V.FILE_AXES)
        self.assertAlmostEqual(fitted[:, 1].min(), pos[:, 1].min(), places=6)
        self.assertAlmostEqual(V.height(fitted, V.FILE_AXES), V.height(pos, V.FILE_AXES), places=6)

    def test_arm_angle(self):
        self.assertAlmostEqual(V.arm_angle(np.array([0, 1, 0.0]), np.array([1, 0, 0.0]), V.FILE_AXES), 45.0)
        self.assertAlmostEqual(V.arm_angle(np.array([0, 1, 0.0]), np.array([2, 1, 0.0]), V.FILE_AXES), 0.0)

    def test_posing_the_arms_moves_no_leg(self):
        pos, _, _, _, bones = body(arm_degrees=0.0)
        posed = V.pose_arms(pos, V.FILE_AXES, {"left": bones["LeftArm"], "right": bones["RightArm"]}, 36.0, 0.1, 0.9)
        legs = pos[:, 1] < 0.9
        np.testing.assert_array_equal(posed[legs], pos[legs])
        hands = pos[:, 0] > 0.6
        self.assertTrue((posed[hands, 1] < pos[hands, 1] - 0.1).all())
        np.testing.assert_allclose(posed[:, 0] * np.where(pos[:, 0] > 0, 1, -1) >= 0, True)


class Bind(unittest.TestCase):
    def run_bind(self, new, axes=V.FILE_AXES, vanilla_data=None, **kwargs):
        pos, tri, j, w, bones = vanilla_data or vanilla()
        return V.bind(new[0], new[1], pos, tri, j, w, BONES, bones, axes, **kwargs)

    def test_a_t_posed_larger_turned_body_binds(self):
        pos, tri, *_ = body(arm_degrees=0.0, scale=1.25)
        pos = V.rotate_yaw(pos, V.FILE_AXES, 2, np.zeros(3)) + [0.3, 0.2, 0.1]
        result = self.run_bind((pos, tri), source_arm_degrees=0.0)
        self.assertEqual(result["fit"]["yaw_degrees"], 180)
        self.assertAlmostEqual(result["fit"]["arm_degrees_applied"], 36.0, places=3)
        self.assertTrue(result["passed"], result["fit_report"]["problems"] + result["proportions"]["problems"])
        for name in BONES:
            self.assertGreater(result["fit_report"]["coverage"].get(name, 0.0), 0.0, name)
        self.assertEqual(result["fit_report"]["uncovered_bones"], [])
        self.assertLess(result["fit_report"]["far_vertices"], 0.1)

    def test_the_same_body_in_blender_axes(self):
        pos, tri, *_ = body(arm_degrees=0.0, scale=1.1)
        blender = lambda p: np.stack([p[:, 0], -p[:, 2], p[:, 1]], axis=1)  # Y up to Z up, the way io_pdx_mesh imports
        vpos, vtri, j, w, bones = vanilla()
        data = (blender(vpos), vtri, j, w, {k: blender(v[None])[0] for k, v in bones.items()})
        result = self.run_bind((blender(pos), tri), axes=V.BLENDER_AXES, vanilla_data=data, source_arm_degrees=0.0)
        self.assertTrue(result["passed"], result["fit_report"]["problems"] + result["proportions"]["problems"])

    def test_a_subject_too_bulky_for_vanilla_is_named(self):
        pos, tri, *_ = body(arm_degrees=36.0, bulk=3.0)
        result = self.run_bind((pos, tri), source_arm_degrees=36.0)
        self.assertFalse(result["passed"])
        self.assertTrue(any("chest depth" in line or "shoulders" in line for line in result["proportions"]["problems"]), result["proportions"])

    def test_a_body_without_hands_leaves_the_hands_uncovered(self):
        pos, tri, *_ = body(arm_degrees=36.0, hands=False)
        result = self.run_bind((pos, tri), source_arm_degrees=36.0)
        self.assertEqual(sorted(result["fit_report"]["uncovered_bones"]), ["LeftHand", "RightHand"])
        self.assertFalse(result["fit_report"]["passed"])

    def test_far_vertices_fail_the_fit(self):
        pos, tri, j, w, _ = vanilla()
        transfer = V.transfer_weights(pos + [0.0, 0.0, 0.5], pos, tri, j, w, len(BONES))
        report = V.fit_report(transfer, V.height(pos, V.FILE_AXES), BONES, j, w)
        self.assertGreater(report["far_vertices"], 0.5)
        self.assertFalse(report["passed"])


class Skeleton(unittest.TestCase):
    def test_same_skeleton_has_no_differences(self):
        self.assertEqual(V.skeleton_unchanged(skeleton(), skeleton()), [])

    def test_differences_are_named(self):
        changed = skeleton()
        changed.bones[2] = "Extra"
        changed.parents[3] = 5
        changed.inverse_bind[4][0, 3] += 0.5
        text = "\n".join(V.skeleton_unchanged(changed, skeleton()))
        self.assertIn("LeftArm is missing", text)
        self.assertIn("Extra is not in vanilla", text)
        self.assertIn("LeftForeArm has parent", text)
        self.assertIn("LeftHand has a different inverse bind", text)


if __name__ == "__main__":
    unittest.main()
