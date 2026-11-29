"""The weight fit's second round on the eased clips (run_pilot.refit_after_ease). No Blender."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tripo"))

import run_pilot


class Refit(unittest.TestCase):
    def run_it(self, tripo: dict, quadruped: bool = False):
        calls = []
        records = {"u.mesh": {}}
        with mock.patch.object(run_pilot, "fit_clip_weights", side_effect=lambda *a: calls.append("fit") or {"changed": True}), \
                mock.patch.object(run_pilot, "unbleed_hands_after_fit", side_effect=lambda *a: calls.append("unbleed") or {"changed": False}), \
                mock.patch.object(run_pilot, "ease_staged_poses", side_effect=lambda *a: calls.append("ease")), \
                mock.patch.object(run_pilot, "file_record", lambda path, relative_to=None: {"hash": "x"}), \
                mock.patch.object(run_pilot, "job_has_plates", return_value=False), mock.patch.object(run_pilot, "tripo_quadruped", return_value=quadruped):
            run_pilot.refit_after_ease(Path("j"), Path("s"), "u", {"tripo": tripo}, ["attack", "idle"], None, records)
        return calls, records

    def test_the_fit_runs_again_then_the_hand_bleed_goes_then_the_eases_run_again(self) -> None:
        calls, records = self.run_it({"refit_after_ease": True})
        self.assertEqual(calls, ["fit", "unbleed", "ease"])
        self.assertEqual(records["u.mesh"]["refit_after_ease"]["weight_fit"], {"changed": True})
        self.assertEqual(records["u.mesh"]["staged"], {"hash": "x"})

    def test_it_is_off_unless_the_job_asks_and_off_without_the_fit_or_for_a_quadruped(self) -> None:
        for tripo, quadruped in (({}, False), ({"refit_after_ease": True, "fit_weights": False}, False), ({"refit_after_ease": True}, True), ({"refit_after_ease": "yes"}, False)):
            calls, _ = self.run_it(tripo, quadruped)
            self.assertEqual(calls, [], (tripo, quadruped))


if __name__ == "__main__":
    unittest.main()
