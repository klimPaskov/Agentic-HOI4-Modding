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


if __name__ == "__main__":
    unittest.main()
