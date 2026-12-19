"""motion_preview.py: frame strips and per-frame numbers from a rigged GLB."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE / "tripo"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import motion_preview
import rig_glb


class Verdict(unittest.TestCase):
    def test_each_limit_fails_on_its_own(self) -> None:
        calm = {"stretched_pct": [1.0, 2.0], "weapon_bend_pct": [0.1, 0.2], "grip_drift_pct": [0.0, 0.5]}
        self.assertEqual(motion_preview.verdict(calm)["verdict"], "pass")
        for key, bad in (("stretched_pct", 6.0), ("weapon_bend_pct", 9.0), ("grip_drift_pct", 4.0)):
            with self.subTest(key=key):
                series = {k: list(v) for k, v in calm.items()}
                series[key].append(bad)
                result = motion_preview.verdict(series)
                self.assertEqual(result["verdict"], "fail")
                self.assertEqual(len(result["reasons"]), 1)

    def test_a_unit_without_a_weapon_is_judged_on_stretch_alone(self) -> None:
        self.assertEqual(motion_preview.verdict({"stretched_pct": [0.0]})["verdict"], "pass")

    def test_the_box_is_in_shares_of_the_rest_bounding_box(self) -> None:
        rest = np.array([[0.0, 0.0, 0.0], [1.0, 2.0, 1.0], [0.9, 1.9, 0.5]])
        self.assertEqual(motion_preview.box_mask(rest, [0.8, 0.8, 0.0, 1.0, 1.0, 1.0]).tolist(), [False, True, True])


class Strips(unittest.TestCase):
    def test_an_unarmed_rig_gets_a_strip_per_clip_a_sheet_and_a_report(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            glb = Path(folder) / "unit__rigged.glb"
            rig_glb.write_rig_glb(glb)
            out = Path(folder) / "preview"
            code = motion_preview.main([str(glb), "--out", str(out), "--frames", "3", "--weapon", "none"])
            report = json.loads((out / "preview.json").read_text(encoding="utf-8"))
            self.assertEqual(sorted(report["clips"]), ["idle", "walk"])
            for name, clip in report["clips"].items():
                with self.subTest(clip=name):
                    self.assertTrue((out / clip["strip"]).is_file())
                    self.assertEqual(len(clip["series"]["stretched_pct"]), 3)
                    self.assertNotIn("weapon_bend_pct", clip["series"])
            self.assertTrue((out / "sheet.png").is_file())
            self.assertEqual(code, 1 if any(c["verdict"] == "fail" for c in report["clips"].values()) else 0)

    def test_a_fused_weapon_box_measures_bend_and_grip(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            glb = Path(folder) / "unit__rigged.glb"
            rig_glb.write_rig_glb(glb)
            report = motion_preview.preview(glb, Path(folder) / "p", frames=2, weapon=None, weapon_box=[0, 0, 0, 1, 1, 1], hand="Hips")
            self.assertTrue(report["weapon"].startswith("fused"))
            for clip in report["clips"].values():
                self.assertEqual(len(clip["series"]["weapon_bend_pct"]), 2)
                self.assertEqual(len(clip["series"]["grip_drift_pct"]), 2)


if __name__ == "__main__":
    unittest.main()
