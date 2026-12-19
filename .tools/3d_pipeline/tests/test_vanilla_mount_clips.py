"""The game's horse clips move onto a kit mount's skeleton by bone pairing (lib/vanilla_mount_clips.py), without Blender or the game."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from lib import pdx_binary, pdx_deform as pd, pdx_write, vanilla_mount_clips as vmc  # noqa: E402


def mesh(names, parents, heads, height_pad=0.0):
    """A skeleton with identity bind rotations, bone heads at `heads` and a two-point 'surface' of the right height."""

    inverse = []
    for head in heads:
        m = np.eye(4)
        m[:3, 3] = -np.asarray(head, float)
        inverse.append(m)
    positions = np.array([[0, 0, 0], [0, 4.0 + height_pad, 0]], float)
    return pd.SkinnedMesh(positions, np.zeros((0, 3), int), np.zeros((2, 4), int), np.tile([1.0, 0, 0, 0], (2, 1)), names, parents, np.array(inverse))


def turn_x(degrees):
    a = np.radians(degrees)
    return np.array([np.sin(a / 2), 0, 0, np.cos(a / 2)])


class RetargetTests(unittest.TestCase):
    def setUp(self):
        self.source = mesh(["Root", "HorseSpineEnd", "HorseSpineMiddle", "HorseSpineTop", "HorseTailTop"], [-1, 0, 1, 2, 1],
                           [[0, 0, 0], [0, 4, 2], [0, 4, 0], [0, 4, -2], [0, 4, 3]], 12.0)
        self.target = mesh(["Root", "Pelvis", "Spine", "Chest", "Ear_Left_01", "Tail_01"], [-1, 0, 1, 2, 3, 1],
                           [[0, 0, 0], [0, 1, 0.5], [0, 1, 0], [0, 1, -0.5], [0.1, 1.2, -0.7], [0, 1, 0.8]])
        frames = 3
        ch = lambda: {"t": np.zeros((frames, 3)), "q": np.tile([0, 0, 0, 1.0], (frames, 1)), "s": np.ones(frames)}
        self.anim = pd.Animation(30.0, frames, {n: ch() for n in self.source.bones})
        # the source's local channels must be its bind locals for a rest frame
        local = pd._bind_locals(self.source)
        for i, name in enumerate(self.source.bones):
            self.anim.channels[name]["t"][:] = local[i, :3, 3]
        self.anim.channels["HorseSpineTop"]["q"][1] = turn_x(30)
        self.anim.channels["HorseSpineTop"]["q"][2] = turn_x(30)
        self.anim.channels["HorseTailTop"]["q"][1] = turn_x(60)
        self.anim.channels["HorseSpineEnd"]["t"][1] += [0, 1.0, 0]
        self.map = vmc.horse_bone_map()

    def world_angle_x(self, anim, mesh_, name, frame):
        world, _ = vmc.clip_worlds(mesh_, anim)
        r = world[frame, mesh_.bones.index(name), :3, :3]
        return float(np.degrees(np.arctan2(r[2, 1], r[1, 1])))

    def test_paired_bone_takes_the_source_turn_and_a_child_follows(self):
        moved = vmc.retarget(self.source, self.target, self.anim, self.map)
        self.assertAlmostEqual(self.world_angle_x(moved, self.target, "Chest", 0), 0.0, places=3)
        self.assertAlmostEqual(self.world_angle_x(moved, self.target, "Chest", 1), 30.0, places=3)
        self.assertAlmostEqual(self.world_angle_x(moved, self.target, "Ear_Left_01", 1), 30.0, places=3)

    def test_pelvis_takes_the_body_bob_scaled_by_the_height_ratio(self):
        moved = vmc.retarget(self.source, self.target, self.anim, self.map)
        world, _ = vmc.clip_worlds(self.target, moved)
        rise = world[1, self.target.bones.index("Pelvis"), 1, 3] - world[0, self.target.bones.index("Pelvis"), 1, 3]
        self.assertAlmostEqual(rise, 1.0 * self.target.height / self.source.height, places=4)

    def test_tail_takes_only_its_share_of_the_turn(self):
        moved = vmc.retarget(self.source, self.target, self.anim, self.map, tail_share=0.25)
        self.assertAlmostEqual(self.world_angle_x(moved, self.target, "Tail_01", 1), 15.0, places=3)

    def test_written_anim_reads_back_the_same(self):
        moved = vmc.retarget(self.source, self.target, self.anim, self.map)
        with tempfile.TemporaryDirectory() as folder:
            template, out = Path(folder, "t.anim"), Path(folder, "o.anim")
            info = pdx_binary.PdxNode("info", 1, {"fps": [30.0], "sa": [1], "j": [len(self.target.bones)]})
            for name in self.target.bones:
                info.children.append(pdx_binary.PdxNode(name, 2, {"sa": ["t"], "t": [0.0, 0.0, 0.0], "q": [0.0, 0.0, 0.0, 1.0], "s": [1.0]}))
            samples = pdx_binary.PdxNode("samples", 1, {"t": [0.0] * 3, "q": [0.0] * 4, "s": [1.0]})
            root = pdx_binary.PdxNode("File", 0, {"pdxasset": [1, 0]}, [info, samples])
            pdx_write.write(template, root)
            vmc.write_anim(out, template, moved)
            back = pd.load_anim(out)
        self.assertEqual(back.frames, moved.frames)
        for name in self.target.bones:
            np.testing.assert_allclose(back.channels[name]["q"], moved.channels[name]["q"], atol=1e-5)
            np.testing.assert_allclose(back.channels[name]["t"], moved.channels[name]["t"], atol=1e-5)

    def test_frame_check_refuses_a_mount_facing_the_wrong_way(self):
        flipped = mesh(["Root", "Head", "Tail_01", "Front_Left_Upper"], [-1, 0, 0, 0], [[0, 0, 0], [0, 2, 1], [0, 2, -1], [1, 2, 0]])
        with self.assertRaises(vmc.MountClipError):
            vmc.check_frames(flipped, "Head", "Tail_01", "Front_Left_Upper")

    def test_bone_map_pairs_the_four_legs_and_spine(self):
        self.assertEqual(self.map["HorseBackLeftKnee"], "Rear_Left_Cannon")
        self.assertEqual(self.map["HorseFrontRightHeel"], "Front_Right_Hoof")
        self.assertEqual(len(set(self.map.values())), len(self.map))


if __name__ == "__main__":
    unittest.main()
