"""The preview sheet widens its frame only for a unit larger than the game's designer frame (tripo/weapon_sheets.preview_widen)."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tripo"))

import weapon_sheets as W
from lib import designer_preview as D


def box(height: float) -> np.ndarray:
    return np.array([[x, y, z] for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (0.0, height)], float)


class PreviewWiden(unittest.TestCase):
    def widen_for(self, height: float, scale: float = 0.8) -> float:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "tcm_unit.mesh").write_bytes(b"")
            loaded = mock.Mock(positions=box(height))
            with mock.patch.object(W.pdx_deform, "load_mesh", return_value=loaded):
                return W.preview_widen(Path(folder), scale)

    def test_a_unit_of_infantry_size_keeps_the_game_frame(self):
        self.assertEqual(self.widen_for(7.35), 1.0)

    def test_a_giant_widens_so_its_rest_pose_fills_the_limit(self):
        widen = self.widen_for(20.0)
        _w, h = D.frame_fill(box(20.0), 0.8)
        self.assertGreater(widen, 1.0)
        self.assertAlmostEqual(max(_w, h) / widen, W.PREVIEW_MAX_FILL)

    def test_no_mesh_keeps_the_frame(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(W.preview_widen(Path(folder), 0.8), 1.0)


if __name__ == "__main__":
    unittest.main()
