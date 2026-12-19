"""The fixed review notes of a tank follow how it was made: a one-piece tank (the default) is not judged by a cut tank's notes.

Three fresh reviews in a row failed a one-piece tank because the notes told them the turret flies off and the gun recoils
(2026-12-18). No Blender: the mesh reader is given a parsed tree."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tripo"))

import static_sheets
from lib.pdx_binary import PdxNode


def tank(weighted: dict) -> PdxNode:
    """A parsed tank mesh whose vertices are weighted to the named bones."""

    bones = ["root", "chassie", "turret", "barrel_base", "propeller"]
    ix, w = [], []
    for bone, count in weighted.items():
        ix += [bones.index(bone)] * count
        w += [1.0] * count
    skin = PdxNode("skin", 3, {"bones": [1], "ix": ix, "w": w})
    mesh = PdxNode("mesh", 2, {}, [skin])
    skeleton = PdxNode("skeleton", 2, {}, [PdxNode(name, 3) for name in bones])
    shape = PdxNode("tankShape", 1, {}, [mesh, skeleton])
    return PdxNode("root", 0, {}, [PdxNode("object", 1, {}, [shape])])


class TankNotes(unittest.TestCase):
    def notes(self, tree: PdxNode) -> list:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "tank.mesh").write_bytes(b"")
            with mock.patch("lib.pdx_binary.read", return_value=tree):
                return static_sheets.kind_notes(Path(folder), "vehicle")

    def test_a_one_piece_tank_is_told_its_turret_stays_on(self) -> None:
        notes = " ".join(self.notes(tank({"chassie": 30})))
        self.assertIn("ONE rigid body", notes)
        self.assertIn("turret still on the hull", notes)
        self.assertNotIn("blown off", notes)

    def test_a_cut_tank_keeps_the_cut_notes(self) -> None:
        notes = " ".join(self.notes(tank({"chassie": 30, "turret": 5, "barrel_base": 2})))
        self.assertIn("blown off the hull", notes)

    def test_a_plane_without_a_nose_propeller_is_not_promised_a_spinning_one(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "plane.mesh").write_bytes(b"")
            with mock.patch("lib.pdx_binary.read", return_value=tank({"root": 30})):
                notes = " ".join(static_sheets.kind_notes(Path(folder), "plane"))
        self.assertIn("do not spin", notes)
        self.assertNotIn("single-engine", notes)

    def test_other_kinds_are_unchanged(self) -> None:
        self.assertEqual(static_sheets.kind_notes(Path("."), "ship"), static_sheets.KIND_NOTES["ship"])


if __name__ == "__main__":
    unittest.main()
