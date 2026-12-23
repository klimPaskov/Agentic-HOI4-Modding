"""The one command for an equipped rifleman (armed/soldier.py): what it refuses, and that nothing in it is tied to one computer."""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ARMED = Path(__file__).resolve().parents[1] / "armed"
BODY, GUN = ARMED / "example/soldier.glb", ARMED / "example/rifle.glb"


def soldier(*args: object) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", str(ARMED / "soldier.py"), *map(str, args)], capture_output=True, text=True, encoding="utf-8")


class ArmedSoldier(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.mod = self.work / "mod"
        (self.mod / "gfx/entities").mkdir(parents=True)
        (self.mod / "descriptor.mod").write_text('name="test"', encoding="utf-8")

    def refused(self, *args: object) -> str:
        done = soldier(*args, "--work", self.work / "out")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertFalse((self.work / "out").exists())
        return done.stdout

    def test_a_second_model_for_one_country_is_refused_before_the_build(self) -> None:
        asset = self.mod / "gfx/entities/old.asset"
        asset.write_text('entity = {\n\tname = "HYB_infantry_entity"\n}\n', encoding="utf-8")
        self.assertIn("already", self.refused(BODY, "new_man", GUN, "--mod", self.mod, "--country", "HYB"))

    def test_wrong_input_is_named(self) -> None:
        self.assertIn("no such file", self.refused(self.work / "none.glb", "man", GUN))
        self.assertIn("small letters", self.refused(BODY, "My Man", GUN))
        self.assertIn("three capitals", self.refused(BODY, "man", GUN, "--country", "Germany"))
        self.assertIn("descriptor.mod", self.refused(BODY, "man", GUN, "--mod", self.work))

    def test_every_clip_it_names_is_in_the_kit(self) -> None:
        text = (ARMED / "gun_clips.py").read_text(encoding="utf-8").split("SHOTS =")[0]
        for name in set(re.findall(r'(?:body|right|left)="([a-z-]+)"', text)):
            self.assertTrue((ARMED / f"clips/{name}.glb").is_file(), name)

    def test_no_file_holds_a_path_of_one_computer(self) -> None:
        for path in ARMED.glob("*.py"):
            self.assertNotRegex(path.read_text(encoding="utf-8"), r"[A-Za-z]:[\\/]+Users|kit-wt", path.name)


if __name__ == "__main__":
    unittest.main()
