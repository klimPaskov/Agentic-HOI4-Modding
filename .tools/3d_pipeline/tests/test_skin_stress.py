"""The skin stress gate (lib/skin_stress.py, tripo/skin_stress.py) on a synthetic standard humanoid: the body's axes, the range of motion's
aims, carrying clips between rest poses, the limits per source, and a skin with a hard seam failing where a rigid one holds. No Blender."""

from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tripo"))

import skin_stress as tool
from lib import pdx_deform, pdx_motion, skin_stress as S, tripo_shoulder

# A Mixamo-named biped facing +Z, its left on +X, arms out to the side (a T pose), 1.8 units tall.
JOINTS = {
    "Hips": (None, (0, 1.0, 0)), "LeftUpLeg": ("Hips", (0.1, 0.95, 0)), "LeftLeg": ("LeftUpLeg", (0.1, 0.5, 0)),
    "LeftFoot": ("LeftLeg", (0.1, 0.08, 0)), "LeftToeBase": ("LeftFoot", (0.1, 0.0, 0.12)), "RightUpLeg": ("Hips", (-0.1, 0.95, 0)),
    "RightLeg": ("RightUpLeg", (-0.1, 0.5, 0)), "RightFoot": ("RightLeg", (-0.1, 0.08, 0)), "RightToeBase": ("RightFoot", (-0.1, 0.0, 0.12)),
    "Spine": ("Hips", (0, 1.15, 0)), "Spine01": ("Spine", (0, 1.3, 0)), "Spine02": ("Spine01", (0, 1.42, 0)),
    "LeftShoulder": ("Spine02", (0.05, 1.5, 0)), "LeftArm": ("LeftShoulder", (0.18, 1.5, 0)), "LeftForeArm": ("LeftArm", (0.45, 1.5, 0)),
    "LeftHand": ("LeftForeArm", (0.7, 1.5, 0)), "neck": ("Spine02", (0, 1.55, 0)), "Head": ("neck", (0, 1.65, 0)),
    "RightShoulder": ("Spine02", (-0.05, 1.5, 0)), "RightArm": ("RightShoulder", (-0.18, 1.5, 0)),
    "RightForeArm": ("RightArm", (-0.45, 1.5, 0)), "RightHand": ("RightForeArm", (-0.7, 1.5, 0)),
}


def skeleton(arm_drop_degrees: float = 0.0):
    """Bone names, parents and inverse binds. `arm_drop_degrees` lowers each arm chain about its shoulder joint (an A pose)."""

    names = list(JOINTS)
    parents = [names.index(JOINTS[n][0]) if JOINTS[n][0] else -1 for n in names]
    positions = {n: np.array(JOINTS[n][1], dtype=float) for n in names}
    a = np.radians(arm_drop_degrees)
    for side, _sign in (("Left", 1), ("Right", -1)):
        pivot = positions[f"{side}Arm"]
        for part in ("ForeArm", "Hand"):
            d = positions[f"{side}{part}"] - pivot
            positions[f"{side}{part}"] = pivot + np.array([d[0] * np.cos(a), -abs(d[0]) * np.sin(a), d[2]])
    inverse = np.stack([np.linalg.inv(np.block([[np.eye(3), positions[n][:, None]], [np.zeros((1, 3)), np.ones((1, 1))]])) for n in names])
    return names, parents, inverse, positions


def body(seam: bool = False, arm_drop_degrees: float = 0.0) -> pdx_deform.SkinnedMesh:
    """A tetrahedron per bone, each bound to its bone, plus a strip from the chest to the left upper arm. With `seam` the strip's vertices
    alternate between the chest and the arm (a hard border); otherwise they blend along the strip."""

    names, parents, inverse, joints = skeleton(arm_drop_degrees)
    positions, triangles, rows = [], [], []
    for index, name in enumerate(names):
        base = len(positions)
        c = joints[name]
        positions += [c + d for d in ((0.02, 0, 0), (-0.02, 0, 0), (0, 0.02, 0), (0, 0, 0.02))]
        triangles += [(base, base + 1, base + 2), (base, base + 1, base + 3), (base, base + 2, base + 3), (base + 1, base + 2, base + 3)]
        rows += [{index: 1.0}] * 4
    chest, arm = names.index("Spine02"), names.index("LeftArm")
    start = len(positions)
    xs = np.linspace(0.0, 0.3, 16)
    for x in xs:
        for y in (1.40, 1.45):
            positions.append(np.array([x, y, 0.05]))
            share = (x / 0.3) if not seam else float(round(x / 0.3 * 15) % 2)
            rows.append({chest: 1.0 - share, arm: share})
    for i in range(len(xs) - 1):
        a, b, c, d = start + 2 * i, start + 2 * i + 1, start + 2 * i + 2, start + 2 * i + 3
        triangles += [(a, b, c), (b, d, c)]
    joint_rows = np.full((len(rows), 4), -1, dtype=np.int64)
    weight_rows = np.zeros((len(rows), 4))
    for v, row in enumerate(rows):
        for k, (bone, w) in enumerate(sorted(row.items(), key=lambda kv: -kv[1])[:4]):
            if w > 0:
                joint_rows[v, k], weight_rows[v, k] = bone, w
    return pdx_deform.SkinnedMesh(np.array(positions, dtype=float), np.array(triangles, dtype=np.int64), joint_rows, weight_rows,
                                  names, parents, inverse, shape=np.zeros(len(rows), dtype=np.int64))


class Axes(unittest.TestCase):
    def test_left_up_forward_follow_the_bone_names(self) -> None:
        up, left, forward = S.body_axes(body())
        np.testing.assert_allclose(up, [0, 1, 0], atol=1e-6)
        np.testing.assert_allclose(left, [1, 0, 0], atol=1e-6)
        np.testing.assert_allclose(forward, [0, 0, 1], atol=1e-6)

    def test_a_skeleton_without_arms_is_refused(self) -> None:
        mesh = body()
        mesh.bones = [b.replace("LeftArm", "LArm") for b in mesh.bones]
        with self.assertRaises(S.StressError):
            S.body_axes(mesh)


class RangeOfMotion(unittest.TestCase):
    def joint(self, mesh, anim, name, frame):
        return pdx_motion.posed_joints(mesh, anim)[frame, mesh.bones.index(name)]

    def test_every_clip_peaks_and_returns_to_rest(self) -> None:
        mesh = body()
        clips = S.rom_clips(mesh)
        self.assertEqual(sorted(clips), sorted(S.ROM))
        rest = pdx_motion.rest_joints(mesh)
        for name, anim in clips.items():
            last = pdx_motion.posed_joints(mesh, anim)[-1]
            np.testing.assert_allclose(last, rest, atol=1e-6, err_msg=name)

    def test_the_side_raise_lifts_both_hands_above_the_head_on_their_own_sides(self) -> None:
        mesh = body()
        anim = S.rom_clips(mesh)["rom_side_raise"]
        peak = S.FRAMES // 2
        head = self.joint(mesh, anim, "Head", peak)
        left, right = self.joint(mesh, anim, "LeftHand", peak), self.joint(mesh, anim, "RightHand", peak)
        self.assertGreater(left[1], head[1])
        self.assertGreater(right[1], head[1])
        self.assertGreater(left[0], 0.05)
        self.assertLess(right[0], -0.05)

    def test_the_same_aim_is_reached_from_an_a_pose(self) -> None:
        peak = S.FRAMES // 2
        t_pose, a_pose = body(), body(arm_drop_degrees=40)
        for name in ("rom_front_raise", "rom_guard"):
            hand_t = self.joint(t_pose, S.rom_clips(t_pose)[name], "LeftHand", peak)
            hand_a = self.joint(a_pose, S.rom_clips(a_pose)[name], "LeftHand", peak)
            np.testing.assert_allclose(hand_t, hand_a, atol=1e-3, err_msg=name)

    def test_the_fall_goes_backward_and_the_lunge_lowers_the_hips(self) -> None:
        mesh = body()
        clips = S.rom_clips(mesh)
        fall_head = pdx_motion.posed_joints(mesh, clips["rom_fall_back"])[:, mesh.bones.index("Head")]
        self.assertLess(fall_head[:, 2].min(), -0.3)
        hips = pdx_motion.posed_joints(mesh, clips["rom_lunge"])[:, mesh.bones.index("Hips")]
        self.assertLess(hips[:, 1].min(), 1.0 - 0.1 * mesh.height)


class Retarget(unittest.TestCase):
    def test_a_clip_carried_onto_its_own_body_is_unchanged(self) -> None:
        mesh = body()
        anim = S.rom_clips(mesh)["rom_strike"]
        moved = S.retarget(mesh, anim, mesh)
        np.testing.assert_allclose(pdx_motion.posed_joints(mesh, moved), pdx_motion.posed_joints(mesh, anim), atol=1e-6)

    def test_a_clip_carried_from_a_t_pose_onto_an_a_pose_keeps_each_bones_turn(self) -> None:
        # By world turn from rest, as lib/clip_transfer does: the target keeps its own stance, so each bone turns as far as the source's.
        t_pose, a_pose = body(), body(arm_drop_degrees=40)
        anim = S.rom_clips(t_pose)["rom_front_raise"]
        moved = S.retarget(t_pose, anim, a_pose)
        turns_source = pdx_deform.skinning_matrices(t_pose, anim)[:, :, :3, :3]
        turns_moved = pdx_deform.skinning_matrices(a_pose, moved)[:, :, :3, :3]
        for name in ("LeftArm", "LeftForeArm", "Spine02", "RightUpLeg"):
            index = t_pose.bones.index(name)
            np.testing.assert_allclose(turns_moved[:, index], turns_source[:, index], atol=1e-6, err_msg=name)


class Limits(unittest.TestCase):
    def test_the_range_of_motion_and_added_sets_have_their_own_limits(self) -> None:
        row = S.ClipStress("rom", "rom_lunge", S.ROM_GIRDLE_LIMIT + 0.01, 0.0, S.ROM_EDGE_SHARE_LIMIT + 0.01, 0.0, 3)
        self.assertEqual(len(row.failures()), 2)
        added = S.ClipStress("zombie", "attack", S.ROM_GIRDLE_LIMIT + 0.01, 0.0, 0.5, 0.0, 3)
        self.assertEqual(added.failures(), [])  # under the clip limit, and no edge limit for a made clip
        added.girdle = tripo_shoulder.GIRDLE_LIMIT + 0.01
        self.assertEqual(len(added.failures()), 1)

    def test_the_limits_sit_below_the_clip_limits(self) -> None:
        self.assertLess(S.ROM_GIRDLE_LIMIT, tripo_shoulder.GIRDLE_LIMIT)
        self.assertLess(S.ROM_SWELL_LIMIT, tripo_shoulder.SWELL_LIMIT)


class Gate(unittest.TestCase):
    def test_a_hard_seam_fails_where_a_blended_strip_holds(self) -> None:
        blended = S.stress(body(seam=False))
        seamed = S.stress(body(seam=True))
        worst = lambda report: max(max(r.stretched_share, r.squashed_share) for r in report.rows)
        self.assertGreater(worst(seamed), worst(blended))
        self.assertTrue(any("edges" in f for r in seamed.failed for f in r.failures()))
        found = S.findings(seamed)
        self.assertTrue(found and all(f["rule"] == "TRIPO-SKIN-STRESS" for f in found))

    def test_the_tool_refuses_a_missing_file(self) -> None:
        with redirect_stdout(io.StringIO()) as out:
            code = tool.main([str(PIPELINE / "no_such_unit.mesh")])
        self.assertEqual(code, 2)
        self.assertIn("refused", out.getvalue())


if __name__ == "__main__":
    unittest.main()
