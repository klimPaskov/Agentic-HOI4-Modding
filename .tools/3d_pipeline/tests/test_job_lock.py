"""lib/job_lock.py: a second run does not start in a job folder a live run holds, and the claim ends with its process."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tripo"))

import run_pilot
import tripo_intake
import unit_run
from lib import heavy_job, job_lock
from lib.paths import resolve_job_root

# claims the folder, says so, and keeps it until a line arrives on its input
CHILD = ("import sys; sys.path.insert(0, sys.argv[1]); from lib import job_lock; job_lock.claim(sys.argv[2], 'a child run'); "
         "print('held', flush=True); sys.stdin.readline()")


class Locks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.job = self.root / "models_3d" / "u"
        environment = mock.patch.dict(os.environ, {heavy_job.LOCK_DIR_ENV: str(self.root / "locks")})
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop(job_lock.HELD_ENV, None)
        held = mock.patch.dict(job_lock._held, clear=True)
        held.start()
        self.addCleanup(held.stop)
        self.addCleanup(lambda: [lock.release() for lock in job_lock._held.values()])  # runs before the patches stop

    def child(self) -> subprocess.Popen:
        process = subprocess.Popen([sys.executable, "-B", "-c", CHILD, str(PIPELINE), str(self.job)], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.kill)
        self.assertEqual(process.stdout.readline().strip(), "held")
        return process

    def other_run(self, job: Path) -> None:
        """Hold the folder as another process would, with a handle of its own."""

        lock = heavy_job.FileLock(job_lock.lock_path(job))
        self.assertTrue(lock.try_acquire("another run"))
        self.addCleanup(lock.release)

    def test_a_second_run_is_refused_while_the_first_lives_and_starts_after_it(self):
        first = self.child()
        with self.assertRaisesRegex(job_lock.JobInUse, "a child run"):
            job_lock.claim(self.job, "second")
        first.communicate("end\n", timeout=60)
        self.job.mkdir(parents=True)
        job_lock.claim(self.job, "second")  # the system freed the claim with the process
        job_lock.claim(self.job, "second")  # the same process again

    def test_a_step_inherits_the_claim_and_keeps_the_folder_when_its_run_is_gone(self):
        job_lock.claim(self.job, "unit_run")
        step = self.child()  # inherits HOI4_KIT_JOB_HELD, so it is not refused
        job_lock.release(self.job)  # the run is killed, its step goes on
        with self.assertRaisesRegex(job_lock.JobInUse, "a child run"):
            job_lock.claim(self.job, "restart")
        step.communicate("end\n", timeout=60)
        job_lock.claim(self.job, "restart")

    def test_a_script_asks_before_it_deletes_the_folder(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(job_lock.main([str(self.job)]), 0)
            job_lock.claim(self.job, "unit_run u")
            self.assertEqual(job_lock.main([str(self.job)]), 1)
        self.assertIn("unit_run u", out.getvalue())

    def test_the_intake_the_pilot_and_the_unit_run_refuse_a_folder_in_use(self):
        spec = {"asset_id": "hoi4_3d_model_jobs.job_lock_test"}
        self.other_run(resolve_job_root("job_lock_test"))
        with self.assertRaises(job_lock.JobInUse):
            run_pilot.initialize_job(spec)
        argv = ["tripo_intake.py", "--jobs-config", "jobs.json", "--inbox", "inbox", "u"]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(run_pilot, "load_job_configs", return_value={"u": spec}), \
                mock.patch.object(tripo_intake, "run_intake") as intake:
            with self.assertRaises(job_lock.JobInUse):
                tripo_intake.main()
        intake.assert_not_called()
        jobs = self.root / "jobs.json"
        jobs.write_text(json.dumps({"jobs": {"u": spec}}), encoding="utf-8")
        with self.assertRaisesRegex(unit_run.RunRefused, "another run"):
            unit_run.claim_job(jobs, "u")


if __name__ == "__main__":
    unittest.main()
