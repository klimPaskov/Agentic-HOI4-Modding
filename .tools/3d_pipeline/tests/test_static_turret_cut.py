"""The static route's turret cut choice (tripo/static_model.py): cut by default, one rigid body when the cut fails its part checks."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from tripo import static_model


class CutChoice(unittest.TestCase):
    def test_a_vehicle_tries_the_cut_by_default(self) -> None:
        self.assertEqual(static_model.cut_choice({}, "vehicle"), "auto")

    def test_the_job_can_force_either_way(self) -> None:
        self.assertIs(static_model.cut_choice({"turret_cut": True}, "vehicle"), True)
        self.assertIs(static_model.cut_choice({"turret_cut": False}, "vehicle"), False)

    def test_other_kinds_have_no_turret_cut(self) -> None:
        self.assertIs(static_model.cut_choice({}, "plane"), False)


class PartFailures(unittest.TestCase):
    def verdict(self, rules) -> Path:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: [p.unlink() for p in folder.iterdir()] and folder.rmdir())
        path = folder / "verdict_check.json"
        path.write_text(json.dumps({"findings": [{"rule": rule, "file": "x", "message": "m"} for rule in rules]}), encoding="utf-8")
        return path

    def test_a_part_clip_asks_for_the_uncut_build(self) -> None:
        self.assertEqual(static_model.part_failures(self.verdict(["STATIC-PART-CLIP", "STATIC-SIZE"])), ["STATIC-PART-CLIP"])

    def test_a_fault_the_cut_does_not_cause_keeps_the_cut(self) -> None:
        self.assertEqual(static_model.part_failures(self.verdict(["STATIC-SIZE", "UNIT-PARTICLE-FOREIGN"])), [])

    def test_a_missing_verdict_is_no_part_failure(self) -> None:
        self.assertEqual(static_model.part_failures(Path(tempfile.gettempdir()) / "no-such-verdict.json"), [])


if __name__ == "__main__":
    unittest.main()
