"""Cutting a made clip to its motion (lib/cut_clip.py)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from lib import cut_clip as C


class MovingWindow(unittest.TestCase):
    def test_a_strike_in_a_long_ready_pose_is_cut_to_its_motion(self) -> None:
        """The demon strike of 2026-11-29: 1.0 s ready, 1.0 s strike, 2.9 s ready, with 12 degrees of breathing a frame throughout."""

        motion = np.full(119, 12.0)
        motion[24:48] = 150.0
        start, end = C.moving_window(motion)
        self.assertAlmostEqual(start, 24 / 24.0 - C.LEAD_SECONDS, delta=0.1)
        self.assertAlmostEqual(end, 48 / 24.0 + C.SETTLE_SECONDS, delta=0.1)
        self.assertLess(end - start, 2.5)

    def test_a_clip_that_moves_throughout_is_kept_whole(self) -> None:
        self.assertIsNone(C.moving_window(np.full(100, 40.0)))

    def test_a_still_clip_is_left_alone(self) -> None:
        self.assertIsNone(C.moving_window(np.zeros(100)))

    def test_resampling_keeps_the_motion_in_the_window(self) -> None:
        times = np.arange(0, 5.0, 0.1)
        values = np.stack([times, times * 2], axis=1)
        new_times, new_values = C._resample(times, values, False, 1.0, 3.0)
        self.assertAlmostEqual(float(new_times[0]), 0.0)
        self.assertAlmostEqual(float(new_times[-1]), 2.0)
        np.testing.assert_allclose(new_values[0], [1.0, 2.0], atol=1e-6)
        np.testing.assert_allclose(new_values[-1], [3.0, 6.0], atol=0.2)

    def test_rotations_stay_unit_length(self) -> None:
        times = np.arange(0, 2.0, 0.1)
        angle = times
        quats = np.stack([np.zeros_like(times), np.sin(angle / 2), np.zeros_like(times), np.cos(angle / 2)], axis=1)
        _t, out = C._resample(times, quats, True, 0.2, 1.5)
        np.testing.assert_allclose(np.linalg.norm(out, axis=1), 1.0, atol=1e-6)


if __name__ == "__main__":
    unittest.main()
