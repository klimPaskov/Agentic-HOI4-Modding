"""TS.generate in tripo/tripo_studio.js says why no task started when Tripo refuses the press. Runs the page driver in Node with a
stub page whose fetch answers like Tripo does; skipped when Node is not installed. No Blender."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

DRIVER = Path(__file__).resolve().parents[1] / "tripo" / "tripo_studio.js"
SCRIPT = """
const fs = require("fs");
const answer = JSON.parse(process.argv[2]);
global.location = {};
global.window = {
  fetch: async () => ({
    ok: answer.status < 400,
    status: answer.status,
    clone() { return { text: async () => JSON.stringify(answer.body) }; },
  }),
};
const button = { innerText: "Generate 55", click() { window.fetch("https://api.example/v2/studio/operation/image_to_model"); } };
global.document = {
  body: { innerText: "" },
  querySelectorAll: (s) => (s === "button" ? [button] : []),
  dispatchEvent() {},
};
eval(fs.readFileSync(process.argv[1], "utf8"));
window.TS.generate(55, { timeoutMs: 3000 }).then((r) => console.log(JSON.stringify(r)));
"""


def press(status: int, body: dict) -> dict:
    run = subprocess.run(["node", "-e", SCRIPT, str(DRIVER), json.dumps({"status": status, "body": body})],
                         capture_output=True, text=True, timeout=60, check=True)
    return json.loads(run.stdout)


@unittest.skipUnless(shutil.which("node"), "Node is not installed")
class RefusedPress(unittest.TestCase):
    def test_a_full_project_limit_is_named_with_its_next_step(self) -> None:
        # 2026-12-18: four presses each got 403, code 9103, and the page showed nothing
        result = press(403, {"code": 9103, "message": "Project count limit exceeded"})
        self.assertEqual(result["started"], [])
        self.assertEqual(result["refused"]["code"], 9103)
        self.assertEqual(result["refused"]["operation"], "image_to_model")
        self.assertIn("project limit", result["next"])

    def test_an_unknown_refusal_still_stops_a_second_click(self) -> None:
        result = press(403, {"code": 1, "message": "something else"})
        self.assertIn("do not click again", result["next"])

    def test_an_accepted_press_is_not_a_refusal(self) -> None:
        result = press(200, {"code": 0})
        self.assertNotIn("refused", result)


if __name__ == "__main__":
    unittest.main()
