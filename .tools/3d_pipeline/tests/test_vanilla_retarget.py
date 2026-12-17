"""Moving the base game's infantry clips onto a Mixamo-named humanoid (lib/vanilla_retarget.py). Synthetic small skeletons, no game files and
no Blender. One test reads the real game folder, and runs only when HOI4_GAME_DIR names it (it is reported as skipped otherwise)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from lib import clip_transfer as CT
from lib import pdx_deform
from lib import vanilla_retarget as V
from lib.tripo_arm_seat import write_glb

GAME = os.environ.get("HOI4_GAME_DIR", "")


def rot(axis, degrees):
    axis = np.asarray(axis, float) / np.linalg.norm(axis)
    half = np.radians(degrees) / 2.0
    return np.array([*(axis * np.sin(half)), np.cos(half)])


# name, parent, position in the game's space (x flipped against a glTF: Left joints at +x, toes toward -z)
SPEC = [
    ("Root", None, (0, 0, 0)), ("Hip", "Root", (0, 4, 0)), ("back_mid", "Hip", (0, 4.5, 0)), ("head", "back_mid", (0, 6.5, 0)),
    ("mid_back_node", "back_mid", (0, 4.6, 1.0)), ("Root_node_1", "Root", (0, 0, -1.4)), ("Root_node_2", "Root", (0, 0, -2.1)),
]
for sign, side in ((1, "Left"), (-1, "Right")):
    SPEC += [
        (f"{side}Shoulder", "back_mid", (sign * 0.3, 5.8, 0)), (f"{side}Arm", f"{side}Shoulder", (sign * 0.7, 5.8, 0)),
        (f"{side}ForeArm", f"{side}Arm", (sign * 1.6, 5.2, 0)), (f"{side}ForeArmRoll", f"{side}ForeArm", (sign * 2.0, 4.9, 0)),
        (f"{side}Hand", f"{side}ForeArmRoll", (sign * 2.4, 4.6, 0)),
        (f"{side}_Hand_node", f"{side}Hand", (sign * 2.6, 4.3, -0.3)), (f"{side}_Hand_node_2", f"{side}Hand", (sign * 2.6, 4.3, -0.4)),
        (f"{side}_Hand_node_3", f"{side}Hand", (sign * 2.6, 4.3, -0.5)), (f"{side}_Hand_node_4", f"{side}Hand", (sign * 2.6, 4.3, -0.6)),
        (f"{side}UpLeg", "Hip", (sign * 0.4, 3.5, 0)), (f"{side}Leg", f"{side}UpLeg", (sign * 0.5, 2.0, 0.1)),
        (f"{side}Foot", f"{side}Leg", (sign * 0.6, 0.5, 0.4)), (f"{side}ToeBase", f"{side}Foot", (sign * 0.7, 0.05, 0.0)),
    ]


def synthetic(scale: float = 1.0, drop=()) -> V.VanillaSkeleton:
    spec = [row for row in SPEC if row[0] not in drop]
    names = [name for name, _p, _x in spec]
    above = {name: parent for name, parent, _x in SPEC}

    def parent_of(name):
        parent = above[name]
        while parent in drop:
            parent = above[parent]
        return parent

    world = np.tile(np.eye(4), (len(names), 1, 1))
    for i, (_n, _p, position) in enumerate(spec):
        world[i][:3, 3] = np.asarray(position, float) * scale
    return V.VanillaSkeleton(names, [-1 if above[n] is None else names.index(parent_of(n)) for n in names], world)


def animation(skeleton: V.VanillaSkeleton, frames: int = 4, fps: float = 30.0, poses=None) -> pdx_deform.Animation:
    """Every joint at its bind local (translation from the world offsets), with `poses` {name: (frame -> quaternion or None, frame -> translation
    offset or None)} on top."""

    channels = {}
    for i, name in enumerate(skeleton.names):
        parent = skeleton.parents[i]
        t = skeleton.world[i][:3, 3] - (skeleton.world[parent][:3, 3] if parent >= 0 else 0.0)
        channels[name] = {"t": np.tile(t, (frames, 1)), "q": np.tile([0.0, 0.0, 0.0, 1.0], (frames, 1)), "s": np.ones(frames)}
    for name, (q_of, t_of) in (poses or {}).items():
        for f in range(frames):
            if q_of:
                channels[name]["q"][f] = q_of(f)
            if t_of:
                channels[name]["t"][f] = channels[name]["t"][f] + t_of(f)
    return pdx_deform.Animation(fps=fps, frames=frames, channels=channels)


def game_world_rotations(skeleton: V.VanillaSkeleton, anim: pdx_deform.Animation, frame: int) -> dict:
    """The game's own world rotation of every joint in a frame (the bind worlds here carry no rotation)."""

    out = {}
    for i, name in enumerate(skeleton.names):
        local = pdx_deform._quaternion_matrices(anim.channels[name]["q"][frame][None])[0]
        parent = skeleton.parents[i]
        out[name] = local if parent < 0 else out[skeleton.names[parent]] @ local
    return out


def glb_from(rig: CT.Rig, path: Path, name_prefix: str = "mixamorig:") -> None:
    """A skinned GLB of a NodeRig: every node a joint, its inverse bind matrices in one accessor, no mesh."""

    nodes = [{"name": "Armature", "children": [1]}]
    for node in rig.nodes:
        shifted = dict(node, name=name_prefix + node["name"])
        shifted["children"] = [c + 1 for c in node.get("children", [])]
        nodes.append(shifted)
    inverse = np.array([np.linalg.inv(rig.rest_world[i]).T.reshape(16) for i in range(len(rig.nodes))], np.float32)
    blob = inverse.tobytes()
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": nodes,
           "skins": [{"joints": list(range(1, len(nodes))), "inverseBindMatrices": 0}], "buffers": [{"byteLength": len(blob)}],
           "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(blob)}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(nodes) - 1, "type": "MAT4"}]}
    write_glb(path, doc, blob)


class MapTests(unittest.TestCase):
    def test_every_game_joint_is_accounted_for(self):
        known = set(V.ONE_TO_ONE) | set(V.SPLITS) | set(V.ROLLS) | set(V.ATTACH) | {"Root"}
        self.assertEqual([], [name for name in synthetic().names if name not in known])

    def test_a_skeleton_that_lacks_a_mapped_joint_is_refused_by_name(self):
        with self.assertRaises(V.RetargetError) as raised:
            V.SourceRig(synthetic(drop=("LeftHand", "back_mid")))
        self.assertIn("LeftHand", str(raised.exception))
        self.assertIn("back_mid", str(raised.exception))

    def test_the_source_rig_has_the_mixamo_joints_and_not_the_game_only_ones(self):
        rig = V.SourceRig(synthetic()).rig
        for name in ("Hips", "Spine", "Spine1", "Spine2", "Neck", "Head", "LeftForeArm", "RightToeBase"):
            self.assertIn(name, rig.joints)
        for name in ("Hip", "back_mid", "head", "LeftForeArmRoll", "Right_Hand_node", "Root"):
            self.assertNotIn(name, rig.joints)

    def test_the_source_rig_stands_the_way_a_glb_does(self):
        rig = V.SourceRig(synthetic()).rig
        frame = CT.body_frame(rig)
        np.testing.assert_allclose(frame[:, 2], [0, 0, 1], atol=1e-9)  # it faces +z
        np.testing.assert_allclose(frame[:, 0], [1, 0, 0], atol=1e-9)  # its left is +x
        self.assertFalse(CT.mirrored(rig))


class SplitTests(unittest.TestCase):
    def test_fractions_of_a_rotation_compose_to_the_whole(self):
        q = rot([0.3, 1.0, -0.4], 130)
        third = V.q_fraction(q, 1 / 3)
        whole = V.q_mul(V.q_mul(third, third), third)
        self.assertAlmostEqual(abs(float(whole @ q)), 1.0, places=9)
        self.assertAlmostEqual(abs(float(V.q_fraction(q, 0.0) @ [0, 0, 0, 1])), 1.0, places=9)

    def test_the_game_joints_world_turns_arrive_on_the_mixamo_joints(self):
        skeleton = synthetic()
        poses = {
            "Hip": (lambda f: rot([0, 1, 0], 20 * f), None), "back_mid": (lambda f: rot([1, 0.2, 0], 25 * f), None),
            "head": (lambda f: rot([0, 0.3, 1], 15 * f), None), "LeftArm": (lambda f: rot([0, 0, 1], -30 * f), None),
            "LeftForeArm": (lambda f: rot([0, 1, 0], 40 * f), None), "LeftForeArmRoll": (lambda f: rot([1, 0, 0], 35 * f), None),
            "LeftHand": (lambda f: rot([0, 1, 1], 10 * f), None), "RightLeg": (lambda f: rot([1, 0, 0], 50 * f), None),
        }
        anim = animation(skeleton, 3, poses=poses)
        source = V.SourceRig(skeleton)
        channels = source.channels(anim)
        flip = V.FLIP
        for frame in (0, 2):
            game = game_world_rotations(skeleton, anim, frame)
            world = source.rig.world_at({node: {path: values[frame] for path, (_t, values) in paths.items()} for node, paths in channels.items()})
            for mixamo, vanilla in (("Hips", "Hip"), ("Spine2", "back_mid"), ("Head", "head"), ("LeftArm", "LeftArm"), ("LeftHand", "LeftHand"),
                                    ("RightLeg", "RightLeg"), ("LeftForeArm", "LeftForeArmRoll")):
                expected = flip @ game[vanilla] @ flip
                actual = CT.rotation_part(world[source.index[mixamo]])
                np.testing.assert_allclose(actual, expected, atol=1e-6, err_msg=f"{mixamo} in frame {frame}")

    def test_the_spine_takes_a_third_each_and_the_neck_a_third_of_the_head(self):
        skeleton = synthetic()
        anim = animation(skeleton, 2, poses={"back_mid": (lambda f: rot([1, 0, 0], 60 * f), None), "head": (lambda f: rot([1, 0, 0], 50 * f), None)})
        source = V.SourceRig(skeleton)
        channels = source.channels(anim)

        def degrees(name, frame=1):
            q = channels[source.index[name]]["rotation"][1][frame]
            return abs(np.degrees(2 * np.arctan2(np.linalg.norm(q[:3]), q[3])))

        for name in ("Spine", "Spine1", "Spine2"):
            self.assertAlmostEqual(degrees(name), 20.0, places=5)
        self.assertAlmostEqual(degrees("Neck"), 15.0, places=5)
        self.assertAlmostEqual(degrees("Head"), 35.0, places=5)


class RetargetTests(unittest.TestCase):
    def setUp(self):
        self.skeleton = synthetic()
        self.source = V.SourceRig(self.skeleton)

    def test_a_clip_played_on_the_same_proportions_keeps_the_game_poses(self):
        poses = {"Hip": (lambda f: rot([0, 1, 0], 10 * f), lambda f: np.array([0, -0.1 * f, 0.05 * f])), "LeftUpLeg": (lambda f: rot([1, 0, 0], -30 * f), None),
                 "LeftLeg": (lambda f: rot([1, 0, 0], 40 * f), None), "RightArm": (lambda f: rot([0, 0, 1], 40 * f), None)}
        anim = animation(self.skeleton, 4, poses=poses)
        target = V.SourceRig(self.skeleton).rig
        moved = V.retarget_clip(self.source, target, anim, "walk", in_place="none", ground=False)
        got = V.joint_positions(target, moved.times, moved.tracks)
        channels = self.source.channels(anim)
        own = V.joint_positions(self.source.rig, moved.times, {n: {p: v for p, (_t, v) in d.items()} for n, d in channels.items()})
        for name in ("Hips", "LeftFoot", "LeftToeBase", "RightHand", "Head"):
            np.testing.assert_allclose(got[name], own[name], atol=2e-3, err_msg=name)

    def test_the_hips_move_by_the_ratio_of_the_hip_heights(self):
        anim = animation(self.skeleton, 3, poses={"Hip": (None, lambda f: np.array([0, 0.1 * f, 0]))})
        for ratio in (1.0, 2.0, 0.5):
            target = V.SourceRig(synthetic(ratio)).rig
            moved = V.retarget_clip(self.source, target, anim, "x", in_place="mean", ground=False)
            hips = target.joints["Hips"]
            rise = moved.tracks[hips]["translation"][2, 1] - moved.tracks[hips]["translation"][0, 1]
            self.assertAlmostEqual(rise, 0.2 * ratio, delta=0.01 * ratio)

    def test_a_clip_keeps_its_frame_count_and_rate(self):
        anim = animation(self.skeleton, 7, fps=30.5)
        moved = V.retarget_clip(self.source, V.SourceRig(self.skeleton).rig, anim, "idle", ground=False)
        self.assertEqual((moved.frames, moved.fps, len(moved.times)), (7, 30.5, 7))
        self.assertAlmostEqual(float(moved.times[-1]), 6 / 30.5)

    def test_in_place_modes_take_the_mean_or_the_start_or_nothing(self):
        # the game's z is the glTF's -z: the hips sit 0.3 off their rest from the start and travel 0.5 a frame
        anim = animation(self.skeleton, 5, poses={"Hip": (None, lambda f: np.array([0.0, 0.0, 0.3 + 0.5 * f]))})
        target = V.SourceRig(self.skeleton).rig
        hips = target.joints["Hips"]
        rest = target.nodes[hips]["translation"][2]
        z = {}
        for mode in ("mean", "start", "none"):
            z[mode] = V.retarget_clip(self.source, target, anim, "x", in_place=mode, ground=False).tracks[hips]["translation"][:, 2]
        self.assertAlmostEqual(float(z["none"][0]), rest - 0.3, places=5)
        self.assertAlmostEqual(float(z["start"][0]), rest, places=5)  # begins at the rest spot and travels on
        self.assertAlmostEqual(float(z["start"][4]), rest - 2.0, places=5)
        self.assertAlmostEqual(float(z["mean"].mean()), rest, places=5)  # the mean level shift is gone
        self.assertAlmostEqual(float(z["mean"][4] - z["mean"][0]), -2.0, places=5)
        with self.assertRaises(CT.TransferError):
            V.retarget_clip(self.source, target, anim, "x", in_place="sideways")

    def test_a_sinking_foot_is_lifted_and_a_raised_one_is_left_alone(self):
        anim = animation(self.skeleton, 3, poses={"Hip": (None, lambda f: np.array([0, [-0.3, 0.0, 0.5][f], 0]))})
        target = V.SourceRig(self.skeleton).rig
        moved = V.retarget_clip(self.source, target, anim, "x", in_place="none", ground=True)
        positions = V.joint_positions(target, moved.times, moved.tracks, V.foot_names(target))
        rest = min(target.rest_world[target.joints[n]][1, 3] for n in V.foot_names(target))
        lowest = [min(positions[n][f, 1] for n in V.foot_names(target)) for f in range(3)]
        self.assertGreater(lowest[0], rest - 0.01 * V.rig_height(target) * 0.3)
        self.assertGreater(lowest[2], rest + 0.1)  # the raised frame was not lowered


class AttachTests(unittest.TestCase):
    def test_the_attach_points_sit_on_the_hand_at_the_scaled_game_offset(self):
        skeleton = synthetic()
        source = V.SourceRig(skeleton)
        for ratio in (1.0, 2.0):
            target = V.SourceRig(synthetic(ratio)).rig
            added = V.add_attach_bones(target, source)
            self.assertEqual(11, len(added))
            hand = target.rest_world[target.joints["RightHand"]][:3, 3]
            node = target.rest_world[target.joints["Right_Hand_node"]][:3, 3]
            vanilla = np.linalg.norm(np.array([-2.6, 4.3, -0.3]) - np.array([-2.4, 4.6, 0.0]))
            self.assertAlmostEqual(float(np.linalg.norm(node - hand)), float(vanilla * ratio), delta=0.03 * ratio)
            self.assertIn("Left_Hand_node_4", target.joints)
            self.assertIn("mid_back_node", target.joints)

    def test_a_target_that_names_its_sides_the_other_way_gets_the_node_on_the_same_body_side(self):
        skeleton = synthetic()
        source = V.SourceRig(skeleton)
        target = V.SourceRig(skeleton).rig
        for node in target.nodes:  # left and right swapped: the Left joints lie on the body's right
            node["name"] = V.side_swapped(node["name"])
        target.joints = {V.short(n["name"]): i for i, n in enumerate(target.nodes) if n["name"] != "Root"}
        V.add_attach_bones(target, source, only=["Right_Hand_node"])
        holder = target.nodes[target.parent[target.joints["Right_Hand_node"]]]["name"]
        self.assertEqual("LeftHand", holder)  # the joint named Left lies on the body's right here
        self.assertLess(target.rest_world[target.joints["Right_Hand_node"]][0, 3], 0.0)  # and the vanilla right node is on the body's right (-x)

    def test_a_glb_gets_the_bones_in_its_skin_and_the_clips_in_its_animations(self):
        skeleton = synthetic()
        source = V.SourceRig(skeleton)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "figure.glb"
            glb_from(V.SourceRig(synthetic(1.5)).rig, path)
            target = CT.Rig(path)
            before = len(target.doc["skins"][0]["joints"])
            added = V.add_attach_bones(target, source)
            self.assertEqual(len(added) + before, len(target.doc["skins"][0]["joints"]))
            ibm = CT.get(target.doc, target.blob, target.doc["skins"][0]["inverseBindMatrices"])
            self.assertEqual(len(ibm), before + len(added))
            wanted = np.linalg.inv(target.rest_world[target.joints["Right_Hand_node"]]).T.reshape(16)
            slot = target.doc["skins"][0]["joints"].index(target.joints["Right_Hand_node"])
            np.testing.assert_allclose(ibm[slot], wanted, atol=1e-5)
            self.assertEqual("mixamorig:Right_Hand_node", target.nodes[target.joints["Right_Hand_node"]]["name"])
            clips = [V.retarget_clip(source, target, animation(skeleton, n, poses={"Hip": (None, lambda f: np.array([0, 0.01 * f, 0]))}), s, ground=False)
                     for s, n in (("idle", 5), ("move", 3))]
            out = Path(folder) / "figure_clips.glb"
            V.clips_into_glb(target, clips, out)
            again = CT.Rig(out)
            self.assertEqual(["idle", "move"], list(again.clips()))
            idle = again.clips()["idle"]
            self.assertEqual(5, len(CT.clip_times(idle)))
            self.assertIn("Right_Hand_node", again.joints)
            self.assertEqual(30.0, again.doc["animations"][0]["extras"]["fps"])


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.rig = V.SourceRig(synthetic()).rig
        V.add_attach_bones(self.rig, V.SourceRig(synthetic()))
        self.height = V.rig_height(self.rig)

    def positions(self, frames, toe_x, toe_y=0.0):
        rest = {n: self.rig.rest_world[self.rig.joints[n]][:3, 3] for n in ("LeftToeBase", "RightToeBase")}
        return {"LeftToeBase": np.array([rest["LeftToeBase"] + [toe_x(f), toe_y, 0.0] for f in range(frames)]),
                "RightToeBase": np.array([rest["RightToeBase"] + [0.0, 1.0, 0.0] for _ in range(frames)])}

    def test_a_planted_foot_that_drifts_fails_and_one_that_stays_passes(self):
        stays = V.foot_slide(self.rig, self.positions(6, lambda f: 0.0))
        self.assertTrue(stays.passed)
        drifts = V.foot_slide(self.rig, self.positions(6, lambda f: 0.04 * self.height * f))
        self.assertTrue(drifts.passed)  # a steady drift is the unit's own travel: the clip plays in place
        jerks = V.foot_slide(self.rig, self.positions(6, lambda f: 0.0 if f % 2 else 0.05 * self.height))
        self.assertFalse(jerks.passed)
        self.assertGreater(jerks.value, V.SLIDE_LIMIT)

    def test_a_foot_in_the_air_is_not_judged(self):
        flying = V.foot_slide(self.rig, self.positions(6, lambda f: 0.5 * self.height * (f % 2), toe_y=0.5))
        self.assertTrue(flying.passed)
        self.assertEqual(0, flying.detail["planted_pairs"])

    def test_the_weapon_node_must_stay_where_it_was_on_the_hand(self):
        hand = self.rig.rest_world[self.rig.joints["RightHand"]][:3, 3]
        node = self.rig.rest_world[self.rig.joints["Right_Hand_node"]][:3, 3]
        held = {"RightHand": np.array([hand + [0.0, 0.1 * f, 0.0] for f in range(4)]), "Right_Hand_node": np.array([node + [0.0, 0.1 * f, 0.0] for f in range(4)])}
        self.assertTrue(V.hand_hold(self.rig, held).passed)
        loose = dict(held, Right_Hand_node=np.array([node + [0.0, 0.1 * f, 0.0] + [0.0, 0.0, 0.05 * self.height * f] for f in range(4)]))
        result = V.hand_hold(self.rig, loose)
        self.assertFalse(result.passed)
        self.assertGreater(result.value, V.HOLD_LIMIT)


@unittest.skipUnless(GAME and Path(GAME).is_dir(), "HOI4_GAME_DIR does not name a game folder: the real-clip check was not run")
class GameClipTests(unittest.TestCase):
    """The game's own clips, played on a figure with the game's own proportions, must pass the checks: a check has to pass on the game's own
    motion before it judges ours."""

    @classmethod
    def setUpClass(cls):
        cls.game = Path(GAME)
        cls.skeleton = V.load_vanilla(cls.game)
        cls.source = V.SourceRig(cls.skeleton)
        cls.target = V.SourceRig(cls.skeleton).rig
        V.add_attach_bones(cls.target, cls.source)

    def moved(self, clip, in_place="mean"):
        anim = V.read_clip(self.game, "GER_infantry", clip)
        moved = V.retarget_clip(self.source, self.target, anim, clip, in_place)
        self.assertEqual(anim.frames, moved.frames)
        self.assertAlmostEqual(anim.fps, moved.fps, places=3)
        return moved, V.judge(self.target, moved)

    def test_the_clips_that_stand_or_walk_pass_both_checks(self):
        for clip in ("idle_rifle", "moving_rifle", "attack_stand_rifle"):
            moved, checks = self.moved(clip)
            self.assertEqual({"FOOT-SLIDE", "HAND-HOLD"}, {c.name for c in checks})
            for check in checks:
                self.assertTrue(check.passed, f"{clip}: {check.line()}")
                self.assertGreater(check.detail.get("planted_pairs", 1), 0, clip)

    def test_the_death_keeps_the_weapon_in_the_hand(self):
        moved, checks = self.moved("death_rifle", "start")
        hold = [c for c in checks if c.name == "HAND-HOLD"][0]
        self.assertTrue(hold.passed, hold.line())


if __name__ == "__main__":
    unittest.main()
