"""tripo/drive_weapon.py: the rule's maths and its inputs. The whole stage was run on a total conversion mod's spear levy (2026-12-19):
the spear upright within 6 degrees in idle and no far point in the body in any role, in 4 s."""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tripo"))

import drive_weapon as D
from lib import tripo_body_rule as B


class RuleMathsTest(unittest.TestCase):
    def test_rot_between_takes_one_direction_to_another(self) -> None:
        for a, b in (([0, 1, 0], [0, 0, 1]), ([1, 0, 0], [-1, 0, 0]), ([0.3, 0.9, 0.1], [0.0, 1.0, 0.0])):
            R = D.rot_between(np.array(a, float), np.array(b, float))
            self.assertTrue(np.allclose(R @ D.unit(np.array(a, float)), D.unit(np.array(b, float)), atol=1e-9))
            self.assertAlmostEqual(float(np.linalg.det(R)), 1.0, places=9)

    def test_a_held_spear_leans_toward_the_facing_by_the_role_lean(self) -> None:
        # the lean the rule asks for: upright tipped toward the facing (+z) by ROLE_LEAN
        for role, lean in D.ROLE_LEAN.items():
            target = D.unit(D.UP * np.cos(np.radians(lean)) + D.FRONT * np.sin(np.radians(lean)))
            self.assertAlmostEqual(float(np.degrees(np.arccos(target @ D.UP))), abs(lean), places=6, msg=role)

    def test_the_blend_is_smooth_and_bounded(self) -> None:
        self.assertEqual(D.smooth(-1), 0.0)
        self.assertEqual(D.smooth(2), 1.0)
        self.assertAlmostEqual(D.smooth(0.5), 0.5)


class ShieldRuleTest(unittest.TestCase):
    def test_the_shield_face_turns_to_the_target_and_stays_upright(self) -> None:
        sd = object.__new__(D.ShieldDriver)
        sd.n0 = D.unit(np.array([1.0, 0.0, 0.2]))  # the picture's face: out to the side, a little forward
        sd.u0 = D.unit(D.UP - (D.UP @ sd.n0) * sd.n0)
        sd.frame0 = np.stack([sd.n0, sd.u0, np.cross(sd.n0, sd.u0)], 1)
        for target in ([0.0, 0.0, 1.0], [0.6, 0.0, 0.8], [-1.0, 0.0, 0.0]):
            n = D.unit(np.array(target))
            R = sd.orient(n, D.UP)
            self.assertTrue(np.allclose(R @ sd.n0, n, atol=1e-9))
            self.assertAlmostEqual(float((R @ sd.u0) @ D.UP), 1.0, places=9)
            self.assertAlmostEqual(float(np.linalg.det(R)), 1.0, places=9)

    def test_every_role_has_a_shield_face(self) -> None:
        self.assertEqual(set(D.SHIELD_FACE), set(D.ROLES))
        self.assertLess(D.SHIELD_FACE["defend"], D.SHIELD_FACE["idle"])  # toward the enemy when braced
        self.assertLess(D.SHIELD_FACE["idle"], D.SHIELD_FACE["retreat"])  # toward its side when running


class ShieldBiteTest(unittest.TestCase):
    """The shield's middle left in the body moves into the shield's mesh with its faces, so nothing joins it to the arm."""

    def mesh(self, doc, blob, name, pos, faces):
        n = len(pos)
        attrs = {
            "POSITION": D.add_typed(doc, blob, np.asarray(pos, np.float32), 5126, "VEC3"),
            "NORMAL": D.add_typed(doc, blob, np.tile([0, 0, 1], (n, 1)).astype(np.float32), 5126, "VEC3"),
            "TEXCOORD_0": D.add_typed(doc, blob, np.zeros((n, 2), np.float32), 5126, "VEC2"),
            "JOINTS_0": D.add_typed(doc, blob, np.zeros((n, 4), np.uint16), 5123, "VEC4"),
            "WEIGHTS_0": D.add_typed(doc, blob, np.tile([1, 0, 0, 0], (n, 1)).astype(np.float32), 5126, "VEC4"),
        }
        idx = D.add_typed(doc, blob, np.asarray(faces, np.uint32).reshape(-1), 5125, "SCALAR")
        doc["meshes"].append({"primitives": [{"attributes": attrs, "indices": idx, "material": 0}]})
        doc["nodes"].append({"name": name, "mesh": len(doc["meshes"]) - 1, "skin": 0})

    def test_faces_touching_the_bite_move_to_the_shield(self):
        doc = {"nodes": [], "meshes": [], "accessors": [], "bufferViews": [], "buffers": [{"byteLength": 0}]}
        blob = bytearray()
        # body: two triangles sharing an edge, vertex 3 is the bite
        self.mesh(doc, blob, "tripo_part_0", [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], [[0, 1, 2], [1, 3, 2]])
        self.mesh(doc, blob, "tripo_part_2", [[5, 0, 0], [6, 0, 0], [5, 1, 0]], [[0, 1, 2]])
        mask = np.array([False, False, False, True])
        self.assertTrue(D.move_faces_to_shield(doc, blob, mask, 7))
        body, shield = (doc["meshes"][i]["primitives"][0] for i in (0, 1))
        self.assertEqual(D.G.get(doc, blob, body["indices"]).size, 3)
        self.assertEqual(D.G.get(doc, blob, body["attributes"]["POSITION"]).shape[0], 3)
        self.assertEqual(D.G.get(doc, blob, shield["indices"]).size, 6)
        joints = D.G.get(doc, blob, shield["attributes"]["JOINTS_0"])
        self.assertEqual(joints.shape[0], 6)
        self.assertTrue((joints[3:, 0] == 7).all())
        tri = D.G.get(doc, blob, shield["indices"]).reshape(-1, 3)[1]
        pos = D.G.get(doc, blob, shield["attributes"]["POSITION"])
        self.assertEqual(sorted(map(tuple, pos[tri].tolist())), [(0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0)])


class CutRuleTest(unittest.TestCase):
    """The one-handed cut winds up over the shoulder before it cuts down, and gives the arm back to the clip at both ends."""

    def test_keys(self):
        cut = D.Cut.__new__(D.Cut)
        self.assertEqual(cut.at(0.0)[0], 0.0)
        self.assertAlmostEqual(cut.at(1.0)[0], 0.0)
        apex = max((cut.at(s / 100)[1] for s in range(5, 95)), key=float)
        self.assertGreater(apex, 150.0)  # raised past the head
        s_up = next(s / 100 for s in range(100) if cut.at(s / 100)[1] >= apex)
        s_blow = next(s / 100 for s in range(int(s_up * 100), 100) if cut.at(s / 100)[1] <= 75.0)
        self.assertLess(s_up, 0.34)  # the wind-up takes the first third
        self.assertLess(s_blow, 0.5)  # the blow lands by the middle
        self.assertLess(cut.at(s_blow)[2], 20.0)  # with the elbow nearly straight


    def test_the_swing_never_spins_the_weapon(self):
        # The goblin's weapon rolled 67 degrees in one frame where the shortest turn's axis swung round near straight up (vanilla: 37).
        cut = D.Cut.__new__(D.Cut)
        cut.hips, cut.side = 0, -1.0
        cut.W0 = np.eye(4)[None]
        Wt = np.eye(4)[None]
        head = D.unit(np.array([0.05, 1.0, 0.02]))
        turns = [cut.swing(Wt, head, deg) for deg in np.linspace(0.0, 300.0, 301)]
        for before, after in zip(turns, turns[1:]):
            angle = np.degrees(np.arccos(np.clip((np.trace(after @ before.T) - 1) / 2, -1, 1)))
            self.assertLess(angle, 3.0)
        np.testing.assert_allclose(turns[200] @ head, cut.dirn(Wt, 200.0), atol=1e-9)


    def test_raising_a_hanging_arm_never_rolls_it(self):
        # The shortest turn from an arm hanging down to one over the head is nearly a half turn with no defined axis: it rolled the goblin's
        # hand 88 degrees in one frame. The carry swings about the side axis, so each step of the target is a small step of the turn.
        cut = D.Cut.__new__(D.Cut)
        cut.hips, cut.side = 0, -1.0
        cut.W0 = np.eye(4)[None]
        Wt = np.eye(4)[None]
        hanging = D.unit(np.array([0.02, -1.0, 0.03]))
        turns = [cut.carry(Wt, hanging, deg) for deg in np.linspace(0.0, 300.0, 301)]
        for before, after in zip(turns, turns[1:]):
            self.assertLess(np.degrees(np.arccos(np.clip((np.trace(after @ before.T) - 1) / 2, -1, 1))), 3.0)

    def test_a_blend_through_a_half_turn_keeps_its_way_round(self):
        # Blending a weapon into a drop half a turn away flipped the shortest way's axis between frames: 140 degrees in one frame.
        R = np.eye(3)
        previous, last, worst = None, None, 0.0
        for k in range(40):
            S = D.axis_turn(D.unit(np.array([0.0, 1.0, 0.002 * (-1) ** k])), 179.0 + 2.0 * (k % 2))
            out, previous = D.steady_blend(R, S, (k + 1) / 40, previous)
            if last is not None:
                worst = max(worst, np.degrees(np.arccos(np.clip((np.trace(out @ last.T) - 1) / 2, -1, 1))))
            last = out
        self.assertLess(worst, 20.0)


class ThrustRuleTest(unittest.TestCase):
    """The polearm's thrust and guard are places on the body (lib/tripo_body_rule.py): a fresh review of the levy (run g15) read the
    arm-angle thrust as a lowered spear, with the hand moving 0.08 of the height and the body still."""

    def test_the_thrust_draws_back_then_drives_far_forward(self):
        _w, drawn = B.ease_plan(B.THRUST_PLAN, 0.34)
        w, struck = B.ease_plan(B.THRUST_PLAN, 0.55)
        self.assertEqual(w, 1.0)
        self.assertLess(drawn[0][0], 0.0)  # the hand goes behind the shoulder
        self.assertGreater(struck[0][0] - drawn[0][0], 0.3)  # and drives out a third of the height
        self.assertGreater(struck[1], 10.0)  # the torso leans into it
        self.assertGreater(struck[5], 0.05)  # with a step
        self.assertEqual(B.ease_plan(B.THRUST_PLAN, 0.0)[0], 0.0)  # the clip's own pose at both ends: the loop does not pop
        self.assertEqual(B.ease_plan(B.THRUST_PLAN, 1.0)[0], 0.0)
        self.assertLess(B.ATTACK_SECONDS, 2.5)

    def test_two_bones_reach_a_target_in_reach(self):
        # A straight arm along x from the origin: shoulder 0, elbow 1, wrist 2, one joint per bone.
        W = np.stack([np.eye(4) for _ in range(3)])
        for k in range(3):
            W[k][:3, 3] = [k * 1.0, 0.0, 0.0]
        target = np.array([1.2, 0.9, 0.3])
        down = np.array([0.0, -1.0, 0.0])
        out = B.two_bone(W, np.array([0, 1, 2]), np.array([1, 2]), 0, 1, 2, target, down, W.copy(), down)
        np.testing.assert_allclose(out[2][:3, 3], target, atol=1e-6)
        self.assertAlmostEqual(float(np.linalg.norm(out[1][:3, 3] - out[0][:3, 3])), 1.0, places=6)  # bones keep their length
        self.assertLess(float(out[1][1, 3]), float(target[1]) / 2)  # the elbow bends toward the pole

    def test_a_fallen_prop_lies_clear_of_the_body(self):
        # A body lying along z, 0.3 wide; a spear along z starting on top of it steps out to the side until it clears it.
        body = np.array([[x, 0.0, z] for x in np.linspace(-0.15, 0.15, 7) for z in np.linspace(-0.5, 0.5, 21)])
        spear = np.array([[0.0, 0.0, z] for z in np.linspace(-0.6, 0.6, 25)])
        at = B.lie_beside(body, spear, np.zeros(3), np.array([-1.0, 0.0, 0.0]), 1.0)
        self.assertLess(at[0], -0.15 - B.LIE_MARGIN_SHARE + 1e-9)
        self.assertGreater(at[0], -0.15 - B.LIE_MARGIN_SHARE - 2 * B.LIE_STEP_SHARE)
        centre, long_, _across = B.footprint_axes(body)
        self.assertAlmostEqual(abs(float(long_[2])), 1.0, places=6)

    def test_a_retreating_spear_trails(self):
        self.assertLess(D.ROLE_LEAN["retreat"], 0.0)


class DeathDropTest(unittest.TestCase):
    def test_the_weapon_is_let_go_as_the_body_falls(self):
        # Standing still to 2.0 s, then falling: the props wait for the fall (the levy let go at 1.5 s, still standing).
        heights = [1.0] * 60 + list(np.linspace(1.0, 0.2, 40)) + [0.2] * 30
        frame = D.fall_frame(heights)
        self.assertGreater(frame, 60)
        self.assertLess(frame, 80)
        self.assertEqual(D.fall_frame([1.0] * 10), 0)

    def test_the_drop_starts_slowly_and_ends_lying(self):
        R, P = np.eye(3), np.array([0.0, 1.0, 0.0])
        R_lie, P_lie = D.axis_turn(np.array([1.0, 0.0, 0.0]), 90.0), np.array([0.3, 0.0, 0.0])
        _r, start = D.lying_drop(R, P, R_lie, P_lie, 0.1)
        r_end, end = D.lying_drop(R, P, R_lie, P_lie, 1.0)
        self.assertLess(np.linalg.norm(start - P), 0.02)
        np.testing.assert_allclose(end, P_lie)
        np.testing.assert_allclose(r_end, R_lie, atol=1e-9)


class LyingLiftTest(unittest.TestCase):
    def test_a_weapon_let_go_is_lifted_straight_up(self):
        # A haft lying flat 0.05 under its floor: moved along itself it stayed in the ground (the export then lifted the whole fallen
        # body 0.1 of the height, run g15); let go, it rises straight up onto the floor it is given.
        d = D.Driver.__new__(D.Driver)
        d.weap0 = np.array([[0.0, y, 0.0] for y in np.linspace(-0.5, 0.5, 11)])
        d.g0, d.head_up, d.ground, d.H = np.zeros(3), np.array([0.0, 1.0, 0.0]), 0.0, 1.0
        R = D.axis_turn(np.array([1.0, 0.0, 0.0]), 90.0)
        P = d.above_ground(R, np.array([0.0, -0.15, 0.0]), vertical=True, floor=-0.1)
        np.testing.assert_allclose(P, [0.0, -0.1 + D.GROUND_MARGIN_SHARE, 0.0], atol=1e-9)


class DrawRuleTest(unittest.TestCase):
    """The bow's shot aims the bow arm ahead and holds a full draw through the middle, and gives both arms back at the ends."""

    def test_keys(self):
        draw = D.Draw.__new__(D.Draw)
        self.assertEqual(draw.at(0.0)[0], 0.0)
        self.assertAlmostEqual(draw.at(1.0)[0], 0.0)
        w, bow, string = draw.at(0.5)
        self.assertEqual(w, 1.0)
        self.assertGreater(bow[0][0], 0.9)  # the bow arm straight ahead
        self.assertLess(string[0][0], 0.0)  # the string elbow back
        self.assertGreater(string[1][0], 0.0)  # its forearm forward to the face

    def test_bow_is_a_class(self):
        self.assertIn("bow", D.CLASSES)
        self.assertGreater(D.BOW_LEAN["defend"], D.BOW_LEAN["idle"])  # lowered in defend


class InputsTest(unittest.TestCase):
    def test_every_role_needs_a_clip(self) -> None:
        clips = D.parse_clips("idle=idle,move=walk,attack=chop,defend=hit,retreat=flee,death=defeat")
        self.assertEqual(clips["attack"], "chop")
        with self.assertRaises(SystemExit):
            D.parse_clips("idle=idle,move=walk")
        with self.assertRaises(SystemExit):
            D.parse_clips("idle=idle,move=walk,attack=chop,defend=hit,retreat=flee,death=defeat,wave=x")

    def test_the_attack_takes_the_thrust_clips_body_motion_under_its_own_name(self) -> None:
        doc = {"animations": [{"name": "chop", "samplers": [{"input": 1}], "channels": [{"sampler": 0, "target": {"node": 3}}]},
                              {"name": "hit", "samplers": [{"input": 7}, {"input": 8}],
                               "channels": [{"sampler": 1, "target": {"node": 5}}]}]}
        D.copy_body_motion(doc, "chop", "hit")
        chop = doc["animations"][0]
        self.assertEqual(chop["name"], "chop")
        self.assertEqual([s["input"] for s in chop["samplers"]], [7, 8])
        chop["samplers"][0]["input"] = 99  # its own copy: the source clip is untouched
        self.assertEqual(doc["animations"][1]["samplers"][0]["input"], 7)

    def test_a_clip_prefix_must_name_exactly_one_clip(self) -> None:
        doc = {"animations": [{"name": "hit_to_body_01"}, {"name": "hit_to_stomach"}]}
        self.assertEqual(D.find_clip(doc, "hit_to_b"), "hit_to_body_01")
        with self.assertRaises(SystemExit):
            D.find_clip(doc, "hit")


if __name__ == "__main__":
    unittest.main()
