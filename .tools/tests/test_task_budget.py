"""Tests for sync/check_task_budget.py: the per-task context budget."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "sync" / "check_task_budget.py"
LIMITS = Path(__file__).resolve().parents[1] / "sync" / "read_limits.json"


def transcript(requests: int, first: int, rest: int) -> str:
    """A stream-json transcript of `requests` model messages; the first reads `first` tokens, the others `rest`."""
    lines = [json.dumps({"type": "system", "subtype": "init"})]
    for index in range(requests):
        tokens = first if index == 0 else rest
        usage = {"input_tokens": 2, "cache_creation_input_tokens": 0, "cache_read_input_tokens": tokens - 2}
        message = {"id": f"msg_{index}", "usage": usage, "content": []}
        lines.append(json.dumps({"type": "assistant", "message": message}))
        # A second event of the same message (a content block) must not count twice.
        lines.append(json.dumps({"type": "assistant", "message": message}))
    lines.append(json.dumps({"type": "result", "subtype": "success"}))
    return "\n".join(lines) + "\n"


class TaskBudget(unittest.TestCase):
    def run_check(self, task: str, text: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "run.jsonl"
            path.write_text(text, encoding="utf-8")
            return subprocess.run([sys.executable, "-B", str(SCRIPT), "--task", task, str(path)], capture_output=True, text=True)

    def test_budgets_are_complete(self) -> None:
        budgets = json.loads(LIMITS.read_text(encoding="utf-8"))["task_budgets"]
        self.assertEqual({"T1", "T2", "T3"}, set(budgets))
        for limits in budgets.values():
            self.assertTrue(all(isinstance(limits[key], int) and limits[key] > 0 for key in ("max_requests", "max_first_request_tokens", "max_total_input_tokens")))

    def test_a_small_run_passes(self) -> None:
        result = self.run_check("T1", transcript(3, 30000, 32000))
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("within the task budget", result.stdout)

    def test_a_message_is_counted_once(self) -> None:
        result = self.run_check("T1", transcript(2, 30000, 32000))
        self.assertIn("2 requests", result.stdout)

    def test_too_many_requests_fail(self) -> None:
        result = self.run_check("T1", transcript(500, 30000, 32000))
        self.assertEqual(1, result.returncode)
        self.assertIn("requests", result.stdout)

    def test_a_big_first_request_fails(self) -> None:
        result = self.run_check("T1", transcript(2, 900000, 900000))
        self.assertEqual(1, result.returncode)
        self.assertIn("first_request_tokens", result.stdout)

    def test_an_empty_transcript_is_an_error(self) -> None:
        self.assertEqual(2, self.run_check("T1", "{}\n").returncode)

    def test_an_unknown_task_is_an_error(self) -> None:
        self.assertEqual(2, self.run_check("T9", transcript(1, 1000, 1000)).returncode)


if __name__ == "__main__":
    unittest.main()
