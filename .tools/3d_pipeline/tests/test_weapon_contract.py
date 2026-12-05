"""The weapon contract (lib/weapon_contract.py) and the checks that judge against it (tripo/owner_motion_checks.py) on the skin stress test's synthetic
humanoid with a weapon skinned to a hand: a reversed weapon, a two-handed weapon whose off hand leaves it, a fist attack on an armed unit, a thrust that
goes backward, a weapon through the other arm and one under the ground. No Blender."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tests"))
sys.path.insert(0, str(PIPELINE / "tripo"))

import owner_motion_checks as MC
from lib import pdx_deform, weapon_body, weapon_contract
from test_designer_checks import moving
from test_map_outline import quat
from test_skin_stress import body

LEFT_HAND = np.array([0.7, 1.5, 0.0])
FORWARD = np.array([0.0, 0.0, 1.0])


def armed(start=LEFT_HAND, direction=(1.0, 0.0, 0.0), length: float = 0.9, head: str = "far", head_radius: float = 0.12, haft: float = 0.01,
          bone: str = "LeftHand", offset=(0.02, 0.0, 0.0)) -> pdx_deform.SkinnedMesh:
    """The humanoid with a weapon skinned to `bone`: a narrow haft along `direction` from `start`, with a head at its `head` end (`far`, `near` or `none`)."""

    base = body()
    hand = base.bones.index(bone)
    direction = np.asarray(direction, float) / np.linalg.norm(direction)
    side = np.cross(direction, [0.0, 1.0, 0.0])
    if np.linalg.norm(side) < 1e-6:
        side = np.cross(direction, [1.0, 0.0, 0.0])
    side /= np.linalg.norm(side)
    up = np.cross(direction, side)
    points = []
    for s in np.linspace(0.0, 1.0, 40):
        radius = haft
        if head == "far":
            radius += (head_radius - haft) * max(0.0, (s - 0.7) / 0.3)
        elif head == "near":
            radius += (head_radius - haft) * max(0.0, (0.3 - s) / 0.3)
        for k in range(6):
            angle = k * np.pi / 3
            points.append(np.asarray(start) + np.asarray(offset) + direction * s * length + radius * (np.cos(angle) * side + np.sin(angle) * up))
    count = len(points)
    joints = np.full((count, 4), -1, dtype=np.int64)
    weights = np.zeros((count, 4))
    joints[:, 0], weights[:, 0] = hand, 1.0
    return pdx_deform.SkinnedMesh(np.vstack([base.positions, points]), base.triangles, np.vstack([base.joints, joints]), np.vstack([base.weights, weights]),
                                  base.bones, base.parents, base.inverse_bind, shape=np.zeros(len(base.positions) + count, dtype=np.int64))


def two_handed(head: str = "far") -> pdx_deform.SkinnedMesh:
    """A weapon from the left hand across to the right hand, which rests on it (the weapon's far end is at the right hand)."""

    return armed(direction=(-1.0, 0.0, 0.0), length=1.4, head=head, head_radius=0.03)


def clips(mesh, **extra):
    out = {"unit_idle": moving(mesh, [{}], frames=6)}
    out.update(extra)
    return out


def rules(found):
    return [item["rule"] for item in found]


class Contract(unittest.TestCase):
    def test_an_axe_with_its_head_away_from_the_hand(self):
        mesh = armed()
        row = weapon_contract.contract(mesh, clips(mesh)["unit_idle"])["LeftHand"]
        self.assertEqual((row["kind"], row["kind_source"], row["business"], row["two_handed"]), ("swing", "guess", "far", False))
        self.assertTrue(0.4 < row["length"] < 0.55, row["length"])  # the 6% of the height round the hand is not counted as weapon
        self.assertGreater(row["far_extent"], 0.4)
        self.assertLess(row["near_extent"], row["far_extent"])
        self.assertAlmostEqual(float(np.linalg.norm(row["axis"])), 1.0, places=3)
        json.dumps(weapon_contract.contract(mesh, clips(mesh)["unit_idle"]))

    def test_a_reversed_weapon_has_its_business_end_at_the_hand(self):
        mesh = armed(head="near")
        row = weapon_contract.contract(mesh, clips(mesh)["unit_idle"])["LeftHand"]
        self.assertEqual((row["business"], row["kind"]), ("near", "swing"))
        self.assertIn("TRIPO-GRIP-REVERSED", rules(MC.motion_findings(mesh, clips(mesh))[0]))

    def test_a_long_plain_shaft_is_a_gun_and_a_spearhead_a_thrust(self):
        mesh = armed(head="none")
        self.assertEqual(weapon_contract.contract(mesh, clips(mesh)["unit_idle"])["LeftHand"]["kind"], "shoot")
        mesh = armed(head="far", head_radius=0.04, length=1.2)
        self.assertEqual(weapon_contract.contract(mesh, clips(mesh)["unit_idle"])["LeftHand"]["kind"], "thrust")

    def test_the_job_hint_beats_the_guess(self):
        mesh = armed()
        row = weapon_contract.contract(mesh, clips(mesh)["unit_idle"], "thrust")["LeftHand"]
        self.assertEqual((row["kind"], row["kind_source"]), ("thrust", "job"))

    def test_the_entity_fields_are_there(self):
        mesh = two_handed()
        row = weapon_contract.contract(mesh, clips(mesh)["unit_idle"])["LeftHand"]
        for name in ("grip_point", "axis", "business_dir", "two_handed", "offhand_share", "length", "length_units"):
            self.assertIn(name, row)
        self.assertAlmostEqual(float(np.linalg.norm(row["business_dir"])), 1.0, places=3)
        self.assertGreater(row["offhand_share"], 0.8)  # the off hand rests near the far end
        self.assertIsNone(weapon_contract.contract(armed(), clips(armed())["unit_idle"])["LeftHand"]["offhand_share"])

    def test_a_weapon_resting_in_the_other_hand_is_two_handed(self):
        mesh = two_handed()
        self.assertTrue(weapon_contract.contract(mesh, clips(mesh)["unit_idle"])["LeftHand"]["two_handed"])
        self.assertFalse(weapon_contract.contract(armed(), clips(armed())["unit_idle"])["LeftHand"]["two_handed"])

    def test_an_unarmed_unit_has_no_contract(self):
        mesh = body()
        self.assertIsNone(weapon_contract.contract(mesh, clips(mesh)["unit_idle"]))


class OffHand(unittest.TestCase):
    def test_an_off_hand_that_stays_on_the_weapon_passes(self):
        mesh = two_handed()
        found, numbers = MC.motion_findings(mesh, clips(mesh, unit_move=moving(mesh, [{}, {}], frames=6)))
        self.assertNotIn("TRIPO-OFFHAND-OFF", rules(found))
        self.assertLess(numbers["offhand"]["unit_idle:LeftHand"]["offset"], 0.1)

    def test_an_off_hand_that_leaves_the_weapon_fails(self):
        mesh = two_handed()
        found, numbers = MC.motion_findings(mesh, clips(mesh, unit_move=moving(mesh, [{}, {"RightArm": quat(1, 70.0)}], frames=6)))
        self.assertEqual([item["subject"] for item in found if item["rule"] == "TRIPO-OFFHAND-OFF"], ["unit_move"])
        self.assertGreater(numbers["offhand"]["unit_move:LeftHand"]["offset"], MC.MAX_OFFHAND_OFF)

    def test_a_one_handed_weapon_is_not_judged(self):
        mesh = armed()
        found, _ = MC.motion_findings(mesh, clips(mesh, unit_move=moving(mesh, [{}, {"RightArm": quat(1, 70.0)}], frames=6)))
        self.assertNotIn("TRIPO-OFFHAND-OFF", rules(found))

    def test_the_off_hand_may_leave_once_the_weapon_is_let_go_in_a_death(self):
        mesh = two_handed()
        keys = [{}, {}, {"RightArm": quat(1, 70.0)}]
        fall = lambda frame: np.array([0.0, -1.0 * min(max(frame - 8, 0), 6) / 6, 0.0])
        death = moving(mesh, keys, frames=24, root_shift=fall)
        found, numbers = MC.motion_findings(mesh, clips(mesh, unit_death=death))
        self.assertNotIn("TRIPO-OFFHAND-OFF", rules(found), numbers["offhand"])


class AttackUse(unittest.TestCase):
    def swing(self):
        return [{}, {"LeftArm": quat(1, -50.0)}, {}]

    def test_a_fist_attack_on_an_armed_unit_is_refused(self):
        mesh = armed()
        punch = moving(mesh, [{}, {"RightArm": quat(1, 70.0), "RightForeArm": quat(1, 30.0)}, {}], frames=30)
        found, numbers = MC.motion_findings(mesh, clips(mesh, unit_attack=punch))
        self.assertIn("TRIPO-ATTACK-NO-WEAPON", rules(found), numbers["attack"])

    def test_the_weapon_arm_striking_with_the_weapon_is_the_striking_end(self):
        mesh = armed()
        blow = moving(mesh, self.swing(), frames=30)
        _found, numbers = MC.motion_findings(mesh, clips(mesh, unit_attack=blow))
        self.assertEqual(numbers["use"]["unit_attack:LeftHand"]["end"], "LeftHand:tip")

    def test_a_thrust_that_goes_backward_is_refused(self):
        mesh = armed(direction=(0.0, 0.0, 1.0), length=0.9, head="far", head_radius=0.04, offset=(0.0, 0.0, 0.02))
        back = moving(mesh, [{}, {"LeftArm": quat(1, 45.0)}, {}], frames=30)
        found, numbers = MC.motion_findings(mesh, clips(mesh, unit_attack=back), kind_hint="thrust")
        self.assertIn("TRIPO-ATTACK-NO-WEAPON", rules(found), numbers["use"])
        self.assertLess(numbers["use"]["unit_attack:LeftHand"]["forward"], 0.0)

    def test_a_guessed_thrust_or_a_one_handed_gun_is_reported_not_failed(self):
        self.assertFalse(MC.blocking_kind({"kind": "thrust", "kind_source": "guess", "two_handed": False}))
        self.assertFalse(MC.blocking_kind({"kind": "shoot", "kind_source": "guess", "two_handed": False}))
        self.assertTrue(MC.blocking_kind({"kind": "shoot", "kind_source": "guess", "two_handed": True}))
        self.assertTrue(MC.blocking_kind({"kind": "thrust", "kind_source": "job", "two_handed": False}))
        self.assertTrue(MC.blocking_kind({"kind": "swing", "kind_source": "guess", "two_handed": False}))

    def test_a_support_attack_with_a_fist_is_not_judged(self):
        mesh = armed()
        punch = moving(mesh, [{}, {"RightArm": quat(1, 70.0), "RightForeArm": quat(1, 30.0)}, {}], frames=30)
        found, _ = MC.motion_findings(mesh, clips(mesh, unit_support_attack=punch))
        self.assertNotIn("TRIPO-ATTACK-NO-WEAPON", rules(found))

    def test_a_swing_with_no_forward_travel_is_refused_and_a_forward_one_passes(self):
        good = {"forward": 0.2, "travel": 0.4, "along": 0.0, "aim_run": 0.0, "aim_best": 0.0}
        bad = dict(good, forward=-0.2)
        self.assertEqual(MC.use_findings("c", "H", "swing", "H:tip", good), [])
        self.assertEqual(rules(MC.use_findings("c", "H", "swing", "H:tip", bad)), ["TRIPO-ATTACK-NO-WEAPON"])

    def test_a_thrust_must_go_forward_along_its_own_direction(self):
        good = {"forward": 0.3, "travel": 0.3, "along": 0.95, "aim_run": 0.0, "aim_best": 0.0}
        self.assertEqual(MC.use_findings("c", "H", "thrust", "H:tip", good), [])
        self.assertEqual(rules(MC.use_findings("c", "H", "thrust", "H:tip", dict(good, along=0.2))), ["TRIPO-ATTACK-NO-WEAPON"])
        self.assertEqual(rules(MC.use_findings("c", "H", "thrust", "H:tip", dict(good, forward=-0.2))), ["TRIPO-ATTACK-NO-WEAPON"])

    def test_a_gun_must_be_aimed_to_the_front_for_a_stretch(self):
        good = {"forward": 0.0, "travel": 0.0, "along": 0.0, "aim_run": 0.6, "aim_best": 1.0}
        self.assertEqual(MC.use_findings("c", "H", "shoot", "H:tip", good), [])
        self.assertEqual(rules(MC.use_findings("c", "H", "shoot", "H:tip", dict(good, aim_run=0.0))), ["TRIPO-ATTACK-NO-WEAPON"])

    def test_a_gun_aimed_forward_in_the_clip_is_measured_as_aimed(self):
        mesh = armed(direction=(0.0, 0.0, 1.0), length=0.9, head="none", offset=(0.0, 0.0, 0.02))
        found, numbers = MC.motion_findings(mesh, clips(mesh, unit_attack=moving(mesh, [{}, {"Spine": quat(0, 5.0)}, {}], frames=30)))
        self.assertEqual(numbers["use"]["unit_attack:LeftHand"]["kind"], "shoot")
        self.assertGreater(numbers["use"]["unit_attack:LeftHand"]["aim_run"], MC.MIN_AIM_RUN)
        self.assertNotIn("TRIPO-ATTACK-NO-WEAPON", rules(found))


class WeaponInBody(unittest.TestCase):
    def test_the_check_runs_on_a_clip_that_is_not_an_attack(self):
        mesh = armed()
        _found, numbers = MC.motion_findings(mesh, clips(mesh, unit_move=moving(mesh, [{}, {}], frames=4)))
        self.assertIn("unit_move:LeftHand", numbers["weapon"])
        self.assertIn("unit_idle:LeftHand", numbers["weapon"])

    def test_every_frame_is_sampled(self):
        mesh = armed()
        anim = moving(mesh, [{}, {}], frames=5)
        hand, vertices = next(iter(weapon_body.weapon_vertices(mesh).items()))
        shares = weapon_body.inside_shares(mesh, anim, hand, vertices, 1)
        self.assertFalse(np.isnan(shares).any())
        self.assertTrue(np.isnan(weapon_body.inside_shares(mesh, anim, hand, vertices, 2)[1]))

    def test_a_weapon_through_the_other_arm_counts_as_inside_the_body(self):
        # the weapon lies along the right forearm: its own hand's hold is left out of the body, the other arm is not
        mesh = armed(start=np.array([-0.45, 1.5, -0.45]), direction=(0.0, 0.0, 1.0), length=0.9, head="none", offset=(0.0, 0.0, 0.0))
        hand, vertices = next(iter(weapon_body.weapon_vertices(mesh).items()))
        with_arm = weapon_body.inside_shares(mesh, moving(mesh, [{}, {}], frames=3), hand, vertices, 1).max()
        bare = pdx_deform.SkinnedMesh(mesh.positions, mesh.triangles[
            ~np.isin(pdx_deform.dominant_bones(mesh)[mesh.triangles[:, 0]], [mesh.bones.index(n) for n in ("RightForeArm", "RightArm", "RightHand")])],
            mesh.joints, mesh.weights, mesh.bones, mesh.parents, mesh.inverse_bind, shape=mesh.shape)
        without_arm = weapon_body.inside_shares(bare, moving(bare, [{}, {}], frames=3), hand, vertices, 1).max()
        self.assertGreater(with_arm, without_arm)


    def test_the_butt_behind_the_grip_through_the_same_side_shoulder_counts(self):
        # the weapon lies from the hand back along the left arm into the left shoulder: the butt half is counted, the arm above the forearm is body
        mesh = armed(start=LEFT_HAND, direction=(-1.0, 0.0, 0.0), length=0.75, head="none", offset=(0.0, 0.0, 0.0))
        hand, vertices = next(iter(weapon_body.weapon_vertices(mesh).items()))
        anim = moving(mesh, [{}, {}], frames=3)
        with_arm = weapon_body.inside_shares(mesh, anim, hand, vertices, 1).max()
        keep = ~np.isin(pdx_deform.dominant_bones(mesh)[mesh.triangles[:, 0]], [mesh.bones.index(n) for n in ("LeftArm", "LeftShoulder", "Spine02")])
        bare = pdx_deform.SkinnedMesh(mesh.positions, mesh.triangles[keep], mesh.joints, mesh.weights, mesh.bones, mesh.parents, mesh.inverse_bind, shape=mesh.shape)
        self.assertGreater(with_arm, weapon_body.inside_shares(bare, moving(bare, [{}, {}], frames=3), hand, vertices, 1).max())


class BelowGround(unittest.TestCase):
    def test_a_weapon_under_the_feet_is_refused(self):
        mesh = armed(start=np.array([0.7, 0.2, 0.0]), direction=(0.0, -1.0, 0.0), length=0.9, head="none", offset=(0.0, 0.0, 0.0))
        found, numbers = MC.motion_findings(mesh, clips(mesh))
        self.assertIn("TRIPO-WEAPON-BELOW-GROUND", rules(found), numbers["ground"])

    def test_a_weapon_held_up_passes(self):
        mesh = armed()
        found, _ = MC.motion_findings(mesh, clips(mesh))
        self.assertNotIn("TRIPO-WEAPON-BELOW-GROUND", rules(found))


class Rules(unittest.TestCase):
    def test_the_new_rules_are_listed(self):
        for rule in ("TRIPO-OFFHAND-OFF", "TRIPO-ATTACK-NO-WEAPON", "TRIPO-WEAPON-BELOW-GROUND"):
            self.assertIn(rule, MC.RULES)


if __name__ == "__main__":
    unittest.main()
