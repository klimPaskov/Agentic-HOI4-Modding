"""The grip fix (lib/grip_fix.py, tripo/grip_fix.py) on a synthetic Tripo-style unit written as a real .mesh: a mitten hand curled along a haft,
the weapon on its own `Weapon` bone under the hand and held near its head, as a total conversion mod's hobgoblin was (2026-12-04). No Blender."""

from __future__ import annotations

import io
import math
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tests"))
sys.path.insert(0, str(PIPELINE / "tripo"))

import grip_fix as cli  # tripo/grip_fix.py
import test_deformation_checks as TD
import tripo_checks
from lib import grip_fix, pdx_deform

WRIST = np.array([0.5, 1.0, 0.0])
OLD_AXIS = np.array([0.5, 0.0, 0.09])  # the old haft runs along Y here, beside the hand
BONES = [("Root", -1, (0.0, 0.0, 0.0)), ("Head", 0, (0.0, 2.0, 0.0)), ("LeftForeArm", 0, (0.5, 1.3, 0.0)),
         ("LeftHand", 2, tuple(WRIST)), ("Weapon", 3, tuple(WRIST))]
ROOT, HEAD, FORE, HAND, WEAPON = range(5)


def grid(rows: int, columns: int, start: int):
    out = []
    for i in range(rows - 1):
        for j in range(columns - 1):
            a, b, c, d = start + i * columns + j, start + i * columns + j + 1, start + (i + 1) * columns + j, start + (i + 1) * columns + j + 1
            out += [(a, b, d), (a, d, c)]
    return out


def unit_geometry():
    positions, triangles, owner = [], [], []

    def add(points, tris, bone):
        base = len(positions)
        positions.extend(points)
        triangles.extend(tuple(base + i for i in t) for t in tris)
        owner.extend([bone] * len(points))

    for bone, centre in ((ROOT, (0.0, 0.0, 0.0)), (HEAD, (0.0, 1.95, 0.0))):
        points, tris = TD.tetrahedron(centre, 0.05)
        add(points, tris, bone)
    # The forearm: a tube from the elbow to the wrist.
    ring = 10
    points = [(0.5 + 0.05 * math.cos(a), y, 0.05 * math.sin(a)) for y in np.linspace(1.3, 1.02, 8) for a in np.linspace(0, 2 * math.pi, ring, endpoint=False)]
    add(points, grid(8, ring, 0), FORE)
    # The mitten: a shell curled 150 degrees round the old haft, from the wrist down toward the fingertips, inner and outer surfaces.
    thetas = np.radians(np.linspace(-75, 75, 11))
    ys = np.linspace(1.0, 0.78, 12)
    for radius in (0.045, 0.07):
        points = [(OLD_AXIS[0] + radius * math.sin(t), y, OLD_AXIS[2] - radius * math.cos(t)) for y in ys for t in thetas]
        add(points, grid(len(ys), len(thetas), 0), HAND)
    # The weapon along Y: a haft of radius 0.03 from the butt (y 0.25) up to a wide head (radius 0.1) over its top 0.2.
    points = []
    heights = np.linspace(0.25, 1.25, 51)
    for y in heights:
        radius = 0.1 if y >= 1.05 else 0.03
        points += [(OLD_AXIS[0] + radius * math.cos(a), y, OLD_AXIS[2] + radius * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 12, endpoint=False)]
    add(points, grid(len(heights), 12, 0), WEAPON)
    return positions, triangles, owner


class Unit(unittest.TestCase):
    def setUp(self) -> None:
        saved = list(TD.BONES)
        TD.BONES[:] = BONES
        self.addCleanup(lambda: TD.BONES.__setitem__(slice(None), saved))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "unit"
        self.folder.mkdir()
        self.mesh_path = self.folder / "unit.mesh"
        TD.write_mesh(self.mesh_path, *unit_geometry())
        (self.folder / "unit_idle.anim").write_bytes(b"placeholder")
        self.mesh = pdx_deform.load_mesh(self.mesh_path)
        self.grip = grip_fix.find_grip(self.mesh)

    def moved(self, positions: np.ndarray) -> pdx_deform.SkinnedMesh:
        mesh = pdx_deform.load_mesh(self.mesh_path)
        mesh.positions = positions
        return mesh

    def enclosure(self, mesh: pdx_deform.SkinnedMesh) -> float:
        return tripo_checks.grip_runtime_findings(mesh, "Weapon", "LeftHand")[1]["enclosure_share"]

    def rigid(self, before: np.ndarray, after: np.ndarray) -> None:
        pick = np.linspace(0, len(before) - 1, 20).astype(int)
        np.testing.assert_allclose(np.linalg.norm(before[pick][:, None] - before[pick][None], axis=2),
                                   np.linalg.norm(after[pick][:, None] - after[pick][None], axis=2), atol=1e-9)


class FindAndScore(Unit):
    def test_the_weapon_and_its_hand_are_found(self) -> None:
        self.assertEqual(self.grip.hand, "LeftHand")
        self.assertEqual(len(self.grip.weapon), 51 * 12)
        self.assertGreater(float(self.grip.axis[1]), 0.9, "the head (the wide end) is up")

    def test_a_weapon_held_near_its_head_fails_right_way(self) -> None:
        read = grip_fix.right_way(self.mesh, self.grip)
        self.assertFalse(read["pass"])
        self.assertAlmostEqual(read["palm_to_head"], 0.25, places=3)

    def test_a_unit_without_a_weapon_bone_has_no_grip(self) -> None:
        self.assertIsNone(grip_fix.find_grip(self.mesh, "Sword"))


class Slide(Unit):
    def test_the_palm_ends_at_the_grip_share_from_the_butt(self) -> None:
        positions = grip_fix.slide(self.mesh, self.grip)
        read = grip_fix.right_way(self.moved(positions), self.grip)
        self.assertTrue(read["pass"])
        self.assertAlmostEqual(read["grip_share"], grip_fix.GRIP_SHARE, places=2)

    def test_only_the_weapon_moves_and_it_stays_rigid(self) -> None:
        positions = grip_fix.slide(self.mesh, self.grip)
        rest = np.setdiff1d(np.arange(len(positions)), self.grip.weapon)
        np.testing.assert_array_equal(positions[rest], self.mesh.positions[rest])
        self.rigid(self.mesh.positions[self.grip.weapon], positions[self.grip.weapon])

    def test_turning_the_weapon_about_the_palm_would_not_help(self) -> None:
        """The reason the fix slides: a half turn about the palm keeps both distances from the palm."""

        p = self.grip.centre + float((self.grip.wrist - self.grip.centre) @ self.grip.axis) * self.grip.axis
        turn = 2.0 * np.outer([1.0, 0.0, 0.0], [1.0, 0.0, 0.0]) - np.eye(3)
        positions = self.mesh.positions.copy()
        positions[self.grip.weapon] = (positions[self.grip.weapon] - p) @ turn.T + p
        before, after = grip_fix.right_way(self.mesh, self.grip), grip_fix.right_way(self.moved(positions), self.grip)
        self.assertAlmostEqual(before["palm_to_head"], after["palm_to_head"], places=6)
        self.assertFalse(after["pass"])


class CloseHand(Unit):
    def setUp(self) -> None:
        super().setUp()
        self.closed = grip_fix.close_hand(self.mesh, self.grip)
        self.after = self.moved(self.closed.positions)

    def test_the_open_hand_fails_and_the_closed_hand_passes_the_enclosure(self) -> None:
        self.assertLess(self.enclosure(self.mesh), tripo_checks.MIN_ENCLOSURE_SHARE)
        self.assertGreaterEqual(self.enclosure(self.after), tripo_checks.MIN_ENCLOSURE_SHARE)

    def test_the_weapon_is_the_right_way_round_and_across_the_palm(self) -> None:
        self.assertTrue(grip_fix.right_way(self.after, self.grip)["pass"])
        self.assertAlmostEqual(abs(float(self.closed.haft_axis @ self.grip.axis)), 0.0, places=6)

    def test_no_hand_vertex_is_inside_the_haft(self) -> None:
        self.assertEqual(self.closed.numbers["hand_vertices_inside_haft"], 0)

    def test_the_weapon_stays_rigid_and_the_rest_of_the_body_does_not_move(self) -> None:
        self.rigid(self.mesh.positions[self.grip.weapon], self.closed.positions[self.grip.weapon])
        rest = np.setdiff1d(np.arange(len(self.mesh.positions)), np.concatenate([self.grip.weapon, self.grip.hand_vertices]))
        np.testing.assert_array_equal(self.closed.positions[rest], self.mesh.positions[rest])

    def test_the_hand_still_meets_the_wrist(self) -> None:
        """The hand's ring at the wrist is where it was, so the seam with the forearm does not open."""

        at_wrist = self.grip.hand_vertices[np.abs(self.mesh.positions[self.grip.hand_vertices, 1] - 1.0) < 1e-9]
        np.testing.assert_allclose(self.closed.positions[at_wrist], self.mesh.positions[at_wrist], atol=1e-9)


class TurnShare(Unit):
    def test_a_share_under_one_keeps_part_of_the_weapons_direction_and_swings_the_hand(self) -> None:
        full = grip_fix.close_hand(self.mesh, self.grip)
        half = grip_fix.close_hand(self.mesh, self.grip, turn_share=0.5)
        none = grip_fix.close_hand(self.mesh, self.grip, turn_share=0.0)
        self.assertAlmostEqual(full.numbers["turn_degrees"], 90.0, places=3)
        self.assertAlmostEqual(half.numbers["turn_degrees"], 45.0, places=3)
        self.assertAlmostEqual(none.numbers["turn_degrees"], 0.0, places=3)
        self.assertAlmostEqual(half.numbers["swing_degrees"], -45.0, places=3)
        np.testing.assert_allclose(none.haft_axis, self.grip.axis, atol=1e-9)
        self.assertAlmostEqual(float(half.haft_axis @ self.grip.axis), np.cos(np.radians(45.0)), places=6)

    def test_the_swung_weapon_stays_rigid_and_the_wrist_ring_does_not_move(self) -> None:
        half = grip_fix.close_hand(self.mesh, self.grip, turn_share=0.5)
        self.rigid(self.mesh.positions[self.grip.weapon], half.positions[self.grip.weapon])
        at_wrist = self.grip.hand_vertices[np.abs(self.mesh.positions[self.grip.hand_vertices, 1] - 1.0) < 1e-9]
        np.testing.assert_allclose(half.positions[at_wrist], self.mesh.positions[at_wrist], atol=1e-9)


class Command(Unit):
    def run_cli(self, *args: str) -> int:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return cli.main([str(a) for a in args])

    def test_the_closed_copy_passes_and_the_unit_is_untouched(self) -> None:
        original = self.mesh_path.read_bytes()
        out = self.root / "fixed"
        self.assertEqual(self.run_cli(self.folder, "--out", out, "--hand", "close", "--json", self.root / "report.json"), 0)
        self.assertEqual(self.mesh_path.read_bytes(), original)
        self.assertTrue((out / "unit_idle.anim").is_file())
        fixed = pdx_deform.load_mesh(out / "unit.mesh")
        self.assertGreaterEqual(self.enclosure(fixed), tripo_checks.MIN_ENCLOSURE_SHARE)
        self.assertTrue(grip_fix.right_way(fixed, grip_fix.find_grip(fixed))["pass"])

    def test_keep_is_the_default_and_only_slides(self) -> None:
        out = self.root / "slid"
        self.assertEqual(self.run_cli(self.folder, "--out", out), 3, "the open hand still fails the enclosure")
        original = pdx_deform.load_mesh(self.mesh_path)
        fixed_hand = pdx_deform.load_mesh(out / "unit.mesh")
        grip = grip_fix.find_grip(original)
        np.testing.assert_array_equal(fixed_hand.positions[grip.hand_vertices], original.positions[grip.hand_vertices])
        fixed = pdx_deform.load_mesh(out / "unit.mesh")
        self.assertTrue(grip_fix.right_way(fixed, grip_fix.find_grip(fixed))["pass"])

    def test_it_never_writes_into_the_unit_or_a_folder_with_files(self) -> None:
        self.assertEqual(self.run_cli(self.folder, "--out", self.folder), 2)
        self.assertEqual(self.run_cli(self.folder, "--out", self.root), 2, "the folder that holds the unit")
        busy = self.root / "busy"
        busy.mkdir()
        (busy / "keep.txt").write_text("x", encoding="utf-8")
        self.assertEqual(self.run_cli(self.folder, "--out", busy), 2)
        self.assertTrue((busy / "keep.txt").is_file())


if __name__ == "__main__":
    unittest.main()
