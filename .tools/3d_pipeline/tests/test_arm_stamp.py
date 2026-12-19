"""lib/arm_stamp.py and the unit run's guard: a unit armed with an older drive is refused, naming both hashes. No Blender."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tripo"))

from lib import arm_stamp
import unit_run as U

SPEC = {"asset_id": "hoi4_3d_model_jobs.tcm_spear", "tripo": {
    "weapon": {"source": "split", "hand": "RightHand", "name": "spear", "bone": "Weapon", "release_roles": ["death"]},
    "roles": {"idle": "idle", "attack": "chop"}}}


class ArmStamp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="arm_stamp_"))
        (self.tmp / "tripo").mkdir()
        self.drive = self.tmp / "tripo" / "drive_weapon.py"
        self.drive.write_text("THRUST = 'over the defend body'\n", encoding="utf-8")
        self.rigged = self.tmp / "tcm_spear__rigged.glb"
        self.rigged.write_bytes(b"glTF armed")
        self.files = ("tripo/drive_weapon.py",)

    def problem(self, spec=SPEC):
        return arm_stamp.problem(spec, self.rigged, self.tmp, self.files)

    def test_fresh_arm_passes(self):
        arm_stamp.write(SPEC, self.rigged, self.tmp, self.files)
        self.assertIsNone(self.problem())

    def test_changed_drive_rule_is_refused_with_both_hashes(self):
        arm_stamp.write(SPEC, self.rigged, self.tmp, self.files)
        old = json.loads(arm_stamp.stamp_path(self.rigged).read_text(encoding="utf-8"))["drive_hash"]
        self.drive.write_text("THRUST = 'over the idle body'\n", encoding="utf-8")
        found = self.problem()
        self.assertIn(old[:12], found)
        self.assertIn(arm_stamp.stamp(SPEC, self.rigged, self.tmp, self.files)["drive_hash"][:12], found)
        self.assertIn("tripo/drive_weapon.py", found)

    def test_a_module_the_drive_imports_makes_the_arm_stale(self):
        (self.tmp / "lib").mkdir()
        (self.tmp / "lib" / "tcm_motion.py").write_text("EASE = 0.3\n", encoding="utf-8")
        (self.tmp / "lib" / "tcm_split.py").write_text("from lib import tcm_motion\n", encoding="utf-8")
        self.drive.write_text("from lib import tcm_split\nTHRUST = 1\n", encoding="utf-8")
        self.assertEqual(arm_stamp.closure(self.tmp, self.files), ["lib/tcm_motion.py", "lib/tcm_split.py", "tripo/drive_weapon.py"])
        arm_stamp.write(SPEC, self.rigged, self.tmp, self.files)
        (self.tmp / "lib" / "tcm_motion.py").write_text("EASE = 0.5\n", encoding="utf-8")
        self.assertIn("lib/tcm_motion.py", self.problem())

    def test_the_real_drive_closure_holds_the_split_and_motion_modules(self):
        found = arm_stamp.closure()
        for name in ("tripo/drive_weapon.py", "lib/tripo_split.py", "lib/tripo_card.py"):
            self.assertIn(name, found)

    def test_missing_stamp_and_changed_file_are_refused(self):
        self.assertIn("no arm stamp", self.problem())
        arm_stamp.write(SPEC, self.rigged, self.tmp, self.files)
        self.rigged.write_bytes(b"glTF edited by hand")
        self.assertIn("changed after it was armed", self.problem())

    def test_changed_weapon_entry_is_refused_but_run_only_keys_are_not(self):
        arm_stamp.write(SPEC, self.rigged, self.tmp, self.files)
        run_only = json.loads(json.dumps(SPEC))
        run_only["tripo"]["weapon"]["release_roles"] = ["death", "retreat"]
        self.assertIsNone(self.problem(run_only))
        other = json.loads(json.dumps(SPEC))
        other["tripo"]["weapon"]["hand"] = "LeftHand"
        self.assertIn("job entry", self.problem(other))

    def test_unit_run_refuses_a_stale_arm_before_any_step(self):
        jobs = self.tmp / "3d_jobs.json"
        jobs.write_text(json.dumps({"jobs": {"tcm_spear": SPEC}}), encoding="utf-8")
        real = arm_stamp.problem
        problem = lambda spec, rigged: real(spec, rigged, self.tmp, self.files)
        with mock.patch("lib.arm_stamp.problem", problem):
            arm_stamp.write(SPEC, self.rigged, self.tmp, self.files)
            self.assertIsNone(U.stale_arm(jobs, "tcm_spear", self.rigged))
            self.drive.write_text("THRUST = 'over the idle body'\n", encoding="utf-8")
            self.assertIn("Arm it again", U.stale_arm(jobs, "tcm_spear", self.rigged))
            run = U.REPO / ".tmp" / "arm_stamp_test"
            self.assertEqual(U.main(["tcm_spear", "--jobs-config", str(jobs), "--rigged", str(self.rigged), "--run", str(run)]), 2)
            self.assertFalse(run.exists(), "a refused run makes no folder")

    def test_unarmed_unit_is_never_stale(self):
        jobs = self.tmp / "3d_jobs.json"
        jobs.write_text(json.dumps({"jobs": {"tcm_body": {"asset_id": "x.tcm_body", "tripo": {"roles": {}}}}}), encoding="utf-8")
        self.assertIsNone(U.stale_arm(jobs, "tcm_body", self.rigged))


if __name__ == "__main__":
    unittest.main()
