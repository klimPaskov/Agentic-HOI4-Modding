"""Tripo API client against hand-written responses (no live key, no network). See tripo/tripo_api.py."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT / "tripo"))

import tripo_api  # noqa: E402

KEY = "tsk_secret_value"


class FakeTripo:
    """Answers like the documented v2 openapi: every JSON answer is {code, data}."""

    def __init__(self, balances=(500, 450, 430, 430, 430), fail_task=None):
        self.calls = []
        self.balances = list(balances)
        self.fail_task = fail_task
        self.polls = {}

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, dict(headers), body))
        if url.startswith("https://files.example/"):
            return 200, b"GLB" + url.encode()
        path = url[len(tripo_api.BASE_URL):]
        if path == "/user/balance":
            value = self.balances.pop(0) if len(self.balances) > 1 else self.balances[0]
            return 200, json.dumps({"code": 0, "data": {"balance": value}}).encode()
        if path == "/upload":
            return 200, json.dumps({"code": 0, "data": {"image_token": "tok1"}}).encode()
        if path == "/task":
            payload = json.loads(body)
            task_id = f"t_{payload['type']}_{sum(1 for c in self.calls if c[1].endswith('/task') and c[0] == 'POST')}"
            return 200, json.dumps({"code": 0, "data": {"task_id": task_id}}).encode()
        if path.startswith("/task/"):
            task_id = path.split("/")[-1]
            count = self.polls[task_id] = self.polls.get(task_id, 0) + 1
            if task_id == self.fail_task:
                return 200, json.dumps({"code": 0, "data": {"task_id": task_id, "status": "failed"}}).encode()
            if count < 2:
                return 200, json.dumps({"code": 0, "data": {"task_id": task_id, "status": "running", "progress": 40}}).encode()
            output = {"pbr_model": f"https://files.example/{task_id}.glb"}
            return 200, json.dumps({"code": 0, "data": {"task_id": task_id, "status": "success", "output": output}}).encode()
        return 404, json.dumps({"code": 2001, "message": "no such route"}).encode()


def api_for(fake):
    return tripo_api.TripoApi(KEY, transport=fake, sleep=lambda _s: None)


class TripoApiClient(unittest.TestCase):
    def test_no_key_is_refused_without_any_call(self) -> None:
        with self.assertRaises(tripo_api.TripoApiError):
            tripo_api.TripoApi("  ")

    def test_balance_sends_the_key_only_as_a_bearer_header(self) -> None:
        fake = FakeTripo()
        self.assertEqual(api_for(fake).balance(), 500)
        _method, url, headers, _body = fake.calls[0]
        self.assertEqual(headers["Authorization"], f"Bearer {KEY}")
        self.assertNotIn(KEY, url)

    def test_a_unit_run_makes_model_rig_and_each_clip_and_never_sends_the_key_to_downloads(self) -> None:
        fake = FakeTripo()
        with tempfile.TemporaryDirectory() as tmp:
            picture = Path(tmp) / "orc.png"
            picture.write_bytes(b"\x89PNG fake")
            logged = []
            files = tripo_api.make_unit(api_for(fake), picture, Path(tmp) / "inbox", "orc", ["preset:idle", "preset:walk"], 120, logged.append)
            self.assertEqual([f.name for f in files], ["orc__idle.glb", "orc__walk.glb"])
            self.assertTrue(files[0].read_bytes().startswith(b"GLB"))
        posts = [json.loads(c[3]) for c in fake.calls if c[0] == "POST" and c[1].endswith("/task")]
        self.assertEqual([p["type"] for p in posts], ["image_to_model", "animate_rig", "animate_retarget", "animate_retarget"])
        self.assertEqual(posts[0]["file"]["file_token"], "tok1")
        self.assertEqual(posts[2]["animation"], "preset:idle")
        downloads = [c for c in fake.calls if c[1].startswith("https://files.example/")]
        self.assertEqual(len(downloads), 2)
        self.assertTrue(all("Authorization" not in c[2] for c in downloads))
        self.assertNotIn(KEY, "\n".join(logged))

    def test_the_credit_cap_stops_the_run_before_the_next_paid_step(self) -> None:
        fake = FakeTripo(balances=(500, 380, 380, 380))  # the model alone cost 120
        with tempfile.TemporaryDirectory() as tmp:
            picture = Path(tmp) / "orc.png"
            picture.write_bytes(b"x")
            with self.assertRaises(tripo_api.TripoApiError) as raised:
                tripo_api.make_unit(api_for(fake), picture, Path(tmp), "orc", ["preset:idle"], 100, lambda _m: None)
        self.assertIn("over the cap", str(raised.exception))
        types = [json.loads(c[3])["type"] for c in fake.calls if c[0] == "POST" and c[1].endswith("/task")]
        self.assertEqual(types, ["image_to_model"])

    def test_a_failed_task_and_an_api_error_raise_without_the_key(self) -> None:
        fake = FakeTripo(fail_task="t_image_to_model_1")
        with tempfile.TemporaryDirectory() as tmp:
            picture = Path(tmp) / "a.png"
            picture.write_bytes(b"x")
            with self.assertRaises(tripo_api.TripoApiError) as raised:
                tripo_api.make_unit(api_for(fake), picture, Path(tmp), "a", ["preset:idle"], 100, lambda _m: None)
        self.assertIn("failed", str(raised.exception))
        refused = lambda *_a: (403, json.dumps({"code": 2002, "message": "bad key"}).encode())  # noqa: E731
        with self.assertRaises(tripo_api.TripoApiError) as raised:
            tripo_api.TripoApi(KEY, transport=refused).balance()
        self.assertIn("HTTP 403", str(raised.exception))
        self.assertNotIn(KEY, str(raised.exception))

    def test_a_task_that_never_ends_stops(self) -> None:
        stuck = lambda *_a: (200, json.dumps({"code": 0, "data": {"status": "running"}}).encode())  # noqa: E731
        api = tripo_api.TripoApi(KEY, transport=stuck, sleep=lambda _s: None, max_polls=3)
        with self.assertRaises(tripo_api.TripoApiError):
            api.wait("t1")

    def test_the_command_line_refuses_to_spend_without_yes(self) -> None:
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, {"TRIPO_API_KEY": KEY}):
            self.assertEqual(tripo_api.main(["unit", "p.png", "inbox", "x", "--clip", "preset:idle", "--max-credits", "50"]), 2)


if __name__ == "__main__":
    unittest.main()
