"""The per-role pool (run_pilot.per_role) writes the same files and returns the same records as one role after another."""

import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_pilot  # noqa: E402


def write_role(folder: str, role: str, size: int) -> dict:
    """A stand-in role stage: writes only its own file, deterministically, and returns its record."""

    data = hashlib.sha256(f"{role}:{size}".encode()).digest() * size
    Path(folder, f"u_{role}.anim").write_bytes(data)
    return {"role": role, "bytes": len(data)}


class PerRole(unittest.TestCase):
    def run_with(self, workers: str):
        old = os.environ.get("KIT_ROLE_WORKERS")
        os.environ["KIT_ROLE_WORKERS"] = workers
        try:
            with tempfile.TemporaryDirectory() as folder:
                roles = ["idle", "move", "attack", "defend", "retreat", "death"]
                records = run_pilot.per_role(write_role, [(folder, role, 100 + k) for k, role in enumerate(roles)])
                files = {path.name: path.read_bytes() for path in sorted(Path(folder).iterdir())}
            return records, files
        finally:
            if old is None:
                os.environ.pop("KIT_ROLE_WORKERS", None)
            else:
                os.environ["KIT_ROLE_WORKERS"] = old

    def test_the_pool_matches_one_after_another(self) -> None:
        self.assertEqual(self.run_with("1"), self.run_with("3"))

    def test_the_default_keeps_to_three_workers(self) -> None:
        old = os.environ.pop("KIT_ROLE_WORKERS", None)
        try:
            self.assertLessEqual(run_pilot.role_workers(6), 3)
            self.assertEqual(run_pilot.role_workers(1), 1)
        finally:
            if old is not None:
                os.environ["KIT_ROLE_WORKERS"] = old


if __name__ == "__main__":
    unittest.main()
