"""One run at a time on a unit's job folder (`docs/assets/hoi4_3d_model_jobs/models_3d/<unit>`).

Every run of a unit reads and writes that one folder. A second run started while the first is still going (a restart script that took
the first for stopped) takes its export into the folder and builds it again, or deletes it for a fresh start, and the first run ends
with no files. So `tripo/unit_run.py`, `tripo_intake.py` and `run_pilot.py` claim the folder first and refuse to start while another
live process holds it.

A claim is an operating system lock on a small file in the temporary folder, beside the Blender lock of `lib/heavy_job.py`. The system
frees it when its process ends, however it ends, and deleting the job folder does not remove it. The steps of a run inherit its claim
(`HOI4_KIT_JOB_HELD`) and hold a second lock of their own, so a step still going after its run was killed keeps the folder taken.

A claim cannot stop a script from deleting the folder. Such a script asks first:

    py -3.13 -B .tools/3d_pipeline/lib/job_lock.py <job folder>

It exits 0 when the folder is free and 1, naming the holder, while a run holds it.
"""

from __future__ import annotations

import argparse
import atexit
import hashlib
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

if __package__:
    from lib import heavy_job
else:  # run as a script
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from lib import heavy_job

HELD_ENV = "HOI4_KIT_JOB_HELD"
RUN, STEP = "run", "step"  # the lock of the process that claimed the folder first, and of a step it started
_held: Dict[str, heavy_job.FileLock] = {}


class JobInUse(RuntimeError):
    """Another live process is working in the job folder."""


@atexit.register
def _close() -> None:
    """The system frees the locks anyway. Closing them first keeps Python from warning about open files."""

    for lock in _held.values():
        lock.release()


def _key(job_root: Path) -> str:
    return os.path.normcase(str(Path(job_root).resolve()))


def lock_path(job_root: Path, kind: str = RUN) -> Path:
    digest = hashlib.sha256(_key(job_root).encode("utf-8")).hexdigest()[:16]
    return heavy_job.lock_path().with_name(f"hoi4-kit-job-{digest}.{kind}.lock")


def holder(job_root: Path) -> Optional[str]:
    """Who works in the folder now, as `<pid> <label>`, or None when it is free. A claim this process holds counts."""

    for kind in (RUN, STEP):
        probe = heavy_job.FileLock(lock_path(job_root, kind))
        # an existing lock file is probed by taking it for a moment, a missing one was never claimed
        if probe.path.exists():
            if not probe.try_acquire("a check"):
                return probe.holder() or "holder unknown"
            probe.release()
    return None


def claim(job_root: Path, label: str) -> None:
    """Take the job folder until this process ends, or raise `JobInUse`. A second claim of the same folder is a no-op."""

    key = _key(job_root)
    if key in _held:
        return
    inherited: List[str] = [item for item in os.environ.get(HELD_ENV, "").split(os.pathsep) if item]
    if key in inherited:
        step = heavy_job.FileLock(lock_path(job_root, STEP))
        if step.try_acquire(label):  # a step inside a step holds nothing more
            _held[key] = step
        return
    lock = heavy_job.FileLock(lock_path(job_root, RUN))
    orphan = heavy_job.FileLock(lock_path(job_root, STEP))
    free = orphan.try_acquire(label)
    if free:
        orphan.release()
    if not free or not lock.try_acquire(label):
        raise JobInUse(f"another run is still working in {job_root} ({holder(job_root) or 'holder unknown'}). Wait for it to finish "
                       "or stop it, and do not delete or move that folder while it runs.")
    _held[key] = lock
    os.environ[HELD_ENV] = os.pathsep.join([*inherited, key])


def release(job_root: Path) -> None:
    """Give a claim back before the process ends (tests, and a tool that works through several units)."""

    key = _key(job_root)
    lock = _held.pop(key, None)
    if lock is None:
        return
    lock.release()
    os.environ[HELD_ENV] = os.pathsep.join(item for item in os.environ.get(HELD_ENV, "").split(os.pathsep) if item and item != key)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Say whether a run is working in a job folder (exit 1) or the folder is free (exit 0).")
    parser.add_argument("job_folder", type=Path)
    args = parser.parse_args(argv)
    who = holder(args.job_folder)
    print(f"in use by {who}: do not delete or move {args.job_folder}" if who else f"free: {args.job_folder}")
    return 1 if who else 0


if __name__ == "__main__":
    raise SystemExit(main())
