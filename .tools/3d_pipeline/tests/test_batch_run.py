"""The batch runner and the set check (lib/set_check.py), on small synthetic game files. No Blender, no game."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tests"))
sys.path.insert(0, str(PIPELINE / "tripo"))

import numpy as np
from PIL import Image

import batch_run
from lib import model_dds, set_check
from test_deformation_checks import write_mesh

HEIGHT = 7.3518  # vanilla infantry's mesh height (config/asset_profiles.json)
BROWN, RED = (110, 85, 60), (255, 40, 40)


def box(low, high):
    x0, y0, z0 = low
    x1, y1, z1 = high
    points = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return points, [(a, b, c) for a, b, c, _d in quads] + [(a, c, d) for a, _b, c, d in quads]


def soldier(sideways=False):
    """A boxy standing figure in PDX space (y up): the toes reach toward -z, as vanilla's units face."""

    parts = [((-0.9, 0, -1.0), (-0.1, 0.3, 0.6)), ((0.1, 0, -1.0), (0.9, 0.3, 0.6)),  # feet
             ((-0.8, 0.9, -0.4), (-0.2, 2.2, 0.4)), ((0.2, 0.9, -0.4), (0.8, 2.2, 0.4)),  # shins
             ((-1.0, 2.2, -0.5), (1.0, 5.2, 0.5)), ((-0.5, 5.2, -0.5), (0.5, HEIGHT, 0.5))]  # torso, head
    points, triangles = [], []
    for low, high in parts:
        p, t = box(low, high)
        triangles += [(a + len(points), b + len(points), c + len(points)) for a, b, c in t]
        points += p
    points = np.array(points)
    if sideways:
        points = points[:, [2, 1, 0]]
    return points, triangles


def write_unit(root: Path, name: str, scale=1.0, colour=BROWN, sideways=False) -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    points, triangles = soldier(sideways)
    write_mesh(folder / f"{name}.mesh", points * scale, triangles)
    (folder / f"{name}_diffuse.dds").write_bytes(model_dds.dxt5_bytes(Image.new("RGBA", (8, 8), colour + (255,))))
    return folder


def entries(root: Path, spec):
    return [{"name": n, "unit_type": "infantry_melee", "folder": str(root / n)} for n in spec]


class SetCheckTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def run_set(self, **special):
        for name in "abcd":
            write_unit(self.root, name, **special.get(name, {}))
        return batch_run.batch(entries(self.root, "abcd"), self.root, self.root / "out", check_only=True)

    def test_clean_set_has_no_findings(self):
        summary = self.run_set()
        self.assertEqual(summary["findings"], [])
        self.assertTrue((self.root / "out" / "batch_sheet.png").is_file())
        self.assertEqual(batch_run.main([str(self._write_manifest()), "--check-only", "--out", str(self.root / "o2")]), 0)

    def _write_manifest(self):
        path = self.root / "m.json"
        path.write_text(json.dumps(entries(self.root, "abcd")), encoding="utf-8")
        return path

    def test_scale_fault_flags_exactly_that_unit(self):
        summary = self.run_set(c={"scale": 1.6})
        scale = [f for f in summary["findings"] if f["rule"] == "SET-SCALE"]
        self.assertEqual([f["unit"] for f in scale], ["c"])
        self.assertEqual(scale[0]["severity"], "error")
        self.assertEqual([f["unit"] for f in summary["findings"]], ["c"])
        self.assertEqual(summary["errors"], 1)

    def test_small_unit_is_flagged_too(self):
        summary = self.run_set(a={"scale": 0.5})
        self.assertEqual([(f["rule"], f["unit"]) for f in summary["findings"]], [("SET-SCALE", "a")])

    def test_palette_outlier(self):
        summary = self.run_set(d={"colour": RED})
        self.assertEqual([(f["rule"], f["unit"], f["severity"]) for f in summary["findings"]], [("SET-PALETTE", "d", "warning")])

    def test_facing_sideways(self):
        summary = self.run_set(b={"sideways": True})
        self.assertEqual([(f["rule"], f["unit"]) for f in summary["findings"]], [("SET-FACING", "b")])

    def test_unreadable_unit_is_a_finding_not_a_crash(self):
        write_unit(self.root, "a")
        summary = batch_run.batch(entries(self.root, "ab"), self.root, self.root / "out", check_only=True)
        self.assertEqual([(f["rule"], f["unit"]) for f in summary["findings"]], [("SET-UNIT-FILES", "b")])

    def test_static_kind_uses_vanilla_range(self):
        points, triangles = box((0, 0, 0), (1, 1, 1))
        folder = self.root / "tank"
        folder.mkdir()
        write_mesh(folder / "tank.mesh", np.array(points) * 6.76, triangles)
        facts = set_check.read_unit("tank", "building", folder)
        self.assertEqual(facts.kind, "building")
        self.assertIsNotNone(facts.vanilla)
        self.assertEqual(facts.facing, "none")


class RunTest(unittest.TestCase):
    def test_failed_unit_does_not_stop_the_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in "abc":
                write_unit(root, name)
            units = []
            for name in "abc":
                units.append({"name": name, "unit_type": "infantry_melee", "folder": str(root / name), "jobs_config": "jobs.json",
                              "rigged": "x.glb", "run": str(root / f"run_{name}")})
            calls = []

            def runner(command):
                calls.append(command)
                return 3 if command[3] == "b" else 0

            summary = batch_run.batch(units, root, root / "out", runner=runner, log=lambda _m: None)
            self.assertEqual([c[3] for c in calls], ["a", "b", "c"])
            states = {u["facts"]["name"]: u["run"] for u in summary["units"]}
            self.assertEqual(states["b"]["state"], "failed")
            self.assertEqual(states["b"]["exit"], 3)
            self.assertEqual(states["c"]["state"], "finished")
            self.assertEqual(summary["run_failures"], 1)

    def test_runner_that_raises_is_a_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            unit = {"name": "a", "unit_type": "infantry_melee", "jobs_config": "j.json", "rigged": "r.glb", "run": "run_a"}

            def runner(_command):
                raise OSError("no python")

            status = batch_run.run_units([unit], root, runner=runner, log=lambda _m: None)
            self.assertEqual(status["a"]["state"], "failed")

    def test_command_carries_the_unit_run_arguments(self):
        unit = {"name": "g", "unit_type": "archer", "jobs_config": "j.json", "rigged": "r.glb", "run": "run_g", "weapon_bone": "Bow", "only": ["intake"]}
        command = batch_run.unit_run_command(unit, Path("/base"), gate="slot take")
        self.assertIn("unit_run.py", command[2])
        for expected in ("g", "--unit-type", "archer", "--weapon-bone", "Bow", "--only", "intake", "--gate", "slot take"):
            self.assertIn(expected, command)

    def test_manifest_needs_names_and_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.json"
            path.write_text(json.dumps([{"name": "a"}]), encoding="utf-8")
            with self.assertRaises(ValueError):
                batch_run.load_manifest(path)
            self.assertEqual(batch_run.main([str(path)]), 2)


if __name__ == "__main__":
    unittest.main()
