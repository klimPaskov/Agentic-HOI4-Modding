import unittest
import numpy as np
PIPELINE = __import__("pathlib").Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(PIPELINE))
from lib import static_swing as s


def box(lo, hi, n=2500, seed=1):
    r = np.random.default_rng(seed)
    return r.uniform(lo, hi, (n, 3))


class ArmSwing(unittest.TestCase):
    def test_curve_rest_windup_release_return(self):
        a = s.swing_angles(90)
        self.assertEqual(a[0], 0.0)
        self.assertEqual(a[-1], 0.0)
        self.assertAlmostEqual(a.min(), -s.RULE["windup_degrees"], places=3)
        self.assertGreater(a.max(), s.RULE["throw_degrees"] - 1e-6)
        self.assertLess(int(np.argmin(a)), int(np.argmax(a)))
        self.assertEqual(s.swing_findings(a), [])

    def test_findings_catch_a_short_or_unreturned_swing(self):
        a = s.swing_angles(90)
        self.assertTrue(any("throws" in f[2] for f in s.swing_findings(a * 0.3)))
        b = a.copy(); b[-1] = 40.0
        self.assertTrue(any("come back" in f[2] for f in s.swing_findings(b)))
        flat = np.zeros(90); self.assertTrue(s.swing_findings(flat))

    def test_rotation_about_the_pivot_axis_keeps_pivot_and_radius(self):
        pivot, axis = np.array([0.0, 1.0, 2.0]), np.array([1.0, 0.0, 0.0])
        m = s.swing_matrices(pivot, axis, [0.0, 50.0, 100.0])
        tip = np.array([0.0, 1.0 + 3.0, 2.0])
        for k in range(3):
            self.assertTrue(np.allclose(m[k, :3, :3] @ pivot + m[k, :3, 3], pivot))
            moved = m[k, :3, :3] @ tip + m[k, :3, 3]
            self.assertAlmostEqual(np.linalg.norm(moved - pivot), 3.0, places=9)
            self.assertAlmostEqual(moved[0], 0.0, places=9)  # stays in the plane square to the axle
        self.assertTrue(np.allclose(m[0], np.eye(4)))

    def test_throw_sense_goes_up_and_to_the_front_whichever_way_the_arm_lies(self):
        pivot, axis = np.zeros(3), np.array([1.0, 0, 0])
        for tip in ([0, 3.0, 0], [0, -3.0, 0], [0, 2.0, 1.0]):  # arm lying back, lying forward, up and back
            sign = s.throw_sign(pivot, axis, tip)
            m = s.swing_matrices(pivot, axis, [20.0], sign)[0]
            tip = np.array(tip, float)
            d = (m[:3, :3] @ tip + m[:3, 3]) - tip
            self.assertGreater(d @ (s.UP + s.FRONT), 0)

    def test_find_arm_pivot_on_an_arm_through_an_axle(self):
        arm = box([-0.1, -0.2, -0.1], [0.1, 3.8, 0.1], 4000)       # lies along +y, butt at y=-0.2, tip at 3.8
        axle = box([-1.0, 0.7, -0.15], [1.0, 0.9, 0.15], 3000, 2)  # a cross axle at y=0.8
        body = np.vstack([axle, box([-1.0, -3, -1.0], [1.0, -2, -0.9], 500, 3)])
        r = s.find_arm_pivot(arm, body)
        self.assertEqual(r["method"], "axle")
        self.assertAlmostEqual(r["pivot"][1], 0.8, delta=0.15)
        self.assertTrue(np.allclose(np.abs(r["axis"]), [1, 0, 0], atol=0.01))
        self.assertGreater(r["tip"][1], 3.5)  # the tip is the end far from the axle
        self.assertAlmostEqual(r["length"], 4.0, delta=0.1)

    def test_projectile_rides_then_flies(self):
        tip = np.array([[0, -0.1 * i, 3.0 + 0.1 * i] for i in range(20)], float)
        path = s.projectile_path(tip, 10, 9.8, 100, 1 / 30, 0.0)
        self.assertTrue(np.allclose(path[:11], tip[:11]))
        self.assertLess(path[-1][1], path[10][1])      # went on forward
        self.assertGreaterEqual(path[:, 2].min(), 0.0)

    def test_release_frame_is_the_fastest_up_frame(self):
        a = s.swing_angles(90)
        r = s.release_frame(a)
        self.assertEqual(r, int(np.argmax(np.diff(a))) + 1)
        self.assertGreater(r, int(np.argmin(a)))

    def test_a_machine_that_rests_cocked_throws_from_rest(self):
        a = s.swing_angles(90, {**s.RULE, "throw_degrees": 90, "windup_degrees": 0, "windup_share": 0.12})
        self.assertGreaterEqual(a.min(), 0.0)
        self.assertEqual(s.swing_findings(a), [])
        slow = 90 * np.sin(np.linspace(0, np.pi, 90))  # up as slowly as down: no throw
        self.assertTrue(any("faster" in f[2] for f in s.swing_findings(slow)))


class NamedParts(unittest.TestCase):
    def test_the_contract_gets_a_bone_per_axle_and_no_powder_smoke_for_an_arm(self):
        from lib import static_kinds as sk
        gun = sk.kind_contract("artillery")
        two = sk.with_moving_parts(gun, "arm", 2)
        self.assertEqual(sk.wheel_bones(two["parts"]), ["wheel_base", "wheel_base_2"])
        self.assertEqual(two["mounts"]["wheel_base_2"], two["parts"]["body"])
        self.assertEqual(two["skeleton"]["bones"][-1]["name"], "wheel_base_2")
        self.assertEqual(two["entity"]["particles"]["states"]["attack"], ["artillery_tyre_tracks_particle"])
        self.assertIn("light_tank_attack_barrel_particle", sk.with_moving_parts(gun, "barrel")["entity"]["particles"]["states"]["attack"])
        self.assertNotIn("wheel_base_2", gun["mounts"])
        with self.assertRaises(ValueError):
            sk.with_moving_parts(sk.kind_contract("plane"), "arm")

    def test_a_dropped_particle_keeps_its_sound(self):
        from lib import static_kinds as sk
        entity = 'state = { name = "attack" animation = "attack"\n\tevent = { time = 0 node="muzzle" particle = "gun_flash" keep_particle = yes sound = { soundeffect = shot_01 } }\n}'
        text, _ = sk.conform_particles(entity, {"attack": []})
        self.assertNotIn("gun_flash", text)
        self.assertIn("event = { time = 0 sound = { soundeffect = shot_01 } }", text)

    def test_the_sling_whips_out_and_the_stone_flies_and_is_loaded_again(self):
        turns = s.swing_angles(100, {**s.RULE, "windup_degrees": 0.0, "throw_degrees": 130.0})
        pivot, tip, stone = np.zeros(3), np.array([0.0, 1.5, -1.0]), np.array([0.0, 1.0, -1.7])
        poses = s.rider_poses(turns, 1.0, pivot, tip, tip, stone, {"release_share": 0.8})
        arm = s.swing_matrices(pivot, (1, 0, 0), turns)
        release = int(np.argmax(turns >= 0.8 * turns.max()))
        world = [a @ q @ p for a, q, p in zip(arm, poses["sling"], poses["load"])]
        at = np.array([w[:3, :3] @ stone + w[:3, 3] for w in world])
        size = np.array([abs(np.linalg.det(w[:3, :3])) ** (1 / 3) for w in world])
        for k in (0, -1):  # it starts and ends as modelled
            np.testing.assert_allclose(world[k], np.eye(4), atol=1e-6)
        straight = arm[release][:3, :3] @ tip
        self.assertGreater(float(at[release] @ straight / np.linalg.norm(at[release]) / np.linalg.norm(straight)), 0.999)
        self.assertLess(at[release + 6][1], at[release][1] - 0.5)  # off to the front
        self.assertAlmostEqual(size[release], 1.0, places=5)
        self.assertLess(size[release + s.RIDER_RULE["flight_frames"]:-8].max(), 0.02)
        turned = [np.degrees(np.arccos(np.clip((np.trace((a @ q)[:3, :3].T @ (b @ r)[:3, :3]) - 1) / 2, -1, 1))) for a, q, b, r in zip(arm, poses["sling"], arm[1:], poses["sling"][1:])]
        self.assertLess(max(turned), 45.0)
        spun = [np.degrees(np.arccos(np.clip((np.trace((p[:3, :3] / a).T @ (q[:3, :3] / b)) - 1) / 2, -1, 1))) for p, q, a, b in zip(world, world[1:], size, size[1:])]
        self.assertLess(max(spun), 45.0)  # also while it is not seen

    def test_the_bow_snaps_the_cord_straightens_and_the_bolt_flies(self):
        pivots, tips = [(0.26, -0.6, 1.0), (-0.26, -0.6, 1.0)], [(1.10, -0.24, 1.0), (-1.10, -0.24, 1.0)]
        nock, bolt = np.array([0.0, 0.12, 1.0]), np.array([0.0, -0.45, 1.0])
        p = s.bow_poses(100, pivots, tips, nock, bolt)
        move = lambda m, q: m[:3, :3] @ np.asarray(q, float) + m[:3, 3]
        for f in range(100):
            ends = [move(p[f"bow_{k}"][f] @ p[f"cord_{k}"][f], nock) for k in (1, 2)]
            np.testing.assert_allclose(ends[0], ends[1], atol=2e-3)  # the halves stay together, and tied to the arms
            self.assertAlmostEqual(ends[0][0], 0.0, delta=2e-3)
        straight = move(p["bow_1"][8] @ p["cord_1"][8], nock)
        self.assertLess(straight[1], nock[1] - 0.3)  # forward
        self.assertLess(abs(straight[1] - move(p["bow_1"][8], tips[0])[1]), 0.08)
        self.assertLess(move(p["barrel"][12], bolt)[1], bolt[1] - 1.0)
        for key in p:
            for f in (0, -1):
                np.testing.assert_allclose(p[key][f], np.eye(4), atol=1e-6)

    def test_the_rope_runs_out_and_is_wound_in(self):
        start, tied = np.array([0.0, 1.0, 0.7]), np.array([0.0, 0.8, 0.8])
        turns = s.swing_angles(100, {**s.RULE, "windup_degrees": 0.0, "throw_degrees": 86.0})
        track = np.array([m[:3, :3] @ tied + m[:3, 3] for m in s.swing_matrices((0.0, 0.0, 0.7), (1, 0, 0), turns)])
        p = s.haul_poses([(start, track)], 7, (0.0, 1.0, 0.62))
        for f in range(100):
            first, last = p["haul_1_1"][f], p["haul_1_7"][f]
            np.testing.assert_allclose(first[:3, :3] @ start + first[:3, 3], start, atol=1e-9)
            np.testing.assert_allclose(last[:3, :3] @ tied + last[:3, 3], track[f], atol=1e-6)  # it always reaches the arm
        gaps = np.linalg.norm(track - start, axis=1).max() / 7
        self.assertLess(gaps, np.linalg.norm(tied - start))  # no gap between the pieces
        spin = np.degrees(np.unwrap([np.arctan2(m[2, 1], m[1, 1]) for m in p["winch"]]))
        self.assertLessEqual(np.abs(np.diff(spin)).max(), s.HAUL_TURN + 1e-6)
        self.assertAlmostEqual(spin[-1], 0.0, places=6)

    def test_the_hinged_weight_stays_upright(self):
        turns = s.swing_angles(100, {**s.RULE, "windup_degrees": 0.0, "throw_degrees": 117.0})
        hinge = np.array([0.0, -0.7, 2.3])
        p = s.weight_poses(turns, 1.0, hinge)
        world = [a @ w for a, w in zip(s.swing_matrices((0.0, 0.0, 2.0), (1, 0, 0), turns), p)]
        tilt = np.array([np.degrees(np.arctan2(m[2, 1], m[1, 1])) for m in world])
        self.assertLessEqual(np.abs(tilt).max(), s.WEIGHT_SWAY + 1e-6)
        self.assertGreater(np.abs(tilt).max(), 2.0)
        np.testing.assert_allclose(p[0], np.eye(4), atol=1e-9)
        np.testing.assert_allclose(p[-1], np.eye(4), atol=1e-9)

    def test_only_an_arm_carries_a_stone(self):
        from lib import static_kinds as sk
        contract = sk.kind_contract("artillery")
        armed = sk.with_moving_parts(contract, "arm", 2, ["sling", "load"])
        self.assertEqual((armed["mounts"]["arm_load"], armed["mounts"]["arm_sling"], armed["thrown"]), ("arm_sling", armed["parts"]["barrel"], ["arm_load"]))
        with self.assertRaises(ValueError):
            sk.with_moving_parts(contract, "barrel", 1, ["load"])

    def test_the_arm_may_touch_the_frame_only_at_its_axle(self):
        from lib import static_kinds as sk
        points = np.array([[0, 0, 0], [0, .05, 0], [0, 0, .05], [0, 4, 0], [0, 3.9, 0], [0, 4, .1], [1, 0, 0], [1, .1, 0], [1, 0, .1], [1, 2, 0], [1, 2.1, 0], [1, 2, .1]], float)
        arm, base = sk.arm_seam_masks(points, np.array([[0, 1, 2], [3, 4, 5]]), np.array([[6, 7, 8], [9, 10, 11]]), np.zeros(3))
        self.assertEqual((int(arm.sum()), int(base.sum())), (3, 3))


if __name__ == "__main__":
    unittest.main()
