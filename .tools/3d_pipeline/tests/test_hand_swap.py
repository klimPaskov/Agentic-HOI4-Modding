"""The hand swap (lib/hand_swap.py, tripo/hand_swap.py) on a synthetic Tripo-style unit written as a real .mesh: a forearm tube that ends in a finger-less
mitten (the same tube, weighted to the hand bone below the wrist), and a weapon on its own `Weapon` bone across the hand, held near its head. No Blender.
The swap replaces the mitten with a fist and moves the weapon only along its own axis and across it, never turning it."""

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

import hand_swap as cli  # tripo/hand_swap.py
import test_deformation_checks as TD
import tripo_checks
from lib import grip_fix, hand_swap, pdx_deform

WRIST = np.array([0.5, 1.0, 0.0])
BONES = [("Root", -1, (0.0, 0.0, 0.0)), ("Head", 0, (0.0, 2.0, 0.0)), ("LeftForeArm", 0, (0.5, 1.3, 0.0)),
         ("LeftHand", 2, tuple(WRIST)), ("Weapon", 3, tuple(WRIST))]
ROOT, HEAD, FORE, HAND, WEAPON = range(5)
RING = 10
HAFT = 0.03


def grid(rows: int, columns: int, start: int):
    out = []
    for i in range(rows - 1):
        for j in range(columns):
            j2 = (j + 1) % columns
            a, b, c, d = start + i * columns + j, start + i * columns + j2, start + (i + 1) * columns + j, start + (i + 1) * columns + j2
            out += [(a, b, d), (a, d, c)]
    return out


def unit_geometry():
    positions, triangles, owner, uv = [], [], [], []

    def add(points, tris, bone, uvs=None):
        base = len(positions)
        positions.extend(points)
        triangles.extend(tuple(base + i for i in t) for t in tris)
        owner.extend(bone if isinstance(bone, list) else [bone] * len(points))
        uv.extend(uvs if uvs is not None else [(0.25, 0.75)] * len(points))

    for bone, centre in ((ROOT, (0.0, 0.0, 0.0)), (HEAD, (0.0, 1.95, 0.0))):
        points, tris = TD.tetrahedron(centre, 0.05)
        add(points, tris, bone)
    # The forearm and the mitten are one outward-wound tube from the elbow down past the wrist; the rows below the wrist belong to the hand bone.
    ys = np.linspace(1.35, 0.74, 16)
    angles = np.linspace(0.0, 2.0 * math.pi, RING, endpoint=False)
    points = [(0.5 + 0.075 * math.cos(a), y, 0.075 * math.sin(a)) for y in ys for a in angles]
    bones = [FORE if y >= 1.0 else HAND for y in ys for _ in angles]
    add(points, grid(len(ys), RING, 0), bones, [(0.2 + 0.1 * j / RING, 0.7 + 0.1 * i / len(ys)) for i in range(len(ys)) for j in range(RING)])
    # The weapon crosses the hand along +Z, 0.12 below the wrist, held near its head (the wrist is 0.4 from the head end and 1.2 from the butt): a haft of radius 0.03, a wide head (radius 0.1) over the last 0.3.
    points = []
    zs = np.linspace(-1.2, 0.4, 81)
    for z in zs:
        radius = 0.1 if z >= 0.1 else HAFT
        points += [(0.5 + radius * math.cos(a), 0.88 + radius * math.sin(a), z) for a in np.linspace(0, 2 * math.pi, 12, endpoint=False)]
    add(points, grid(len(zs), 12, 0), WEAPON)
    return positions, triangles, owner, uv


def write_full_mesh(path: Path, positions, triangles, owner, uv) -> None:
    """The kit's own fixture writer lacks normals, tangents, UVs, aabb and boundingsphere, which the swap has to rewrite too."""

    count = len(positions)
    data = b"@@b@" + TD._obj("object", 1) + TD._obj("unit", 2) + TD._obj("mesh", 3)
    data += TD._prop("p", "f", [float(v) for p in positions for v in p])
    data += TD._prop("n", "f", [0.0, 0.0, 1.0] * count)
    data += TD._prop("ta", "f", [1.0, 0.0, 0.0, 1.0] * count)
    data += TD._prop("u0", "f", [float(v) for p in uv for v in p])
    data += TD._prop("tri", "i", [int(i) for t in triangles for i in t])
    lo, hi = np.min(positions, axis=0), np.max(positions, axis=0)
    data += TD._prop("boundingsphere", "f", [0.0, 1.0, 0.0, 2.0])
    data += TD._obj("aabb", 4) + TD._prop("min", "f", [float(v) for v in lo]) + TD._prop("max", "f", [float(v) for v in hi])
    data += TD._obj("material", 4) + TD._prop("shader", "s", ["PdxMeshAdvanced"])
    ix, w = [], []
    for bone in owner:
        ix += [bone, -1, -1, -1]
        w += [1.0, 0.0, 0.0, 0.0]
    data += TD._obj("skin", 4) + TD._prop("bones", "i", [4]) + TD._prop("ix", "i", ix) + TD._prop("w", "f", w)
    data += TD._obj("skeleton", 3)
    for index, (name, parent, (x, y, z)) in enumerate(BONES):
        data += TD._obj(name, 4) + TD._prop("ix", "i", [index])
        if parent >= 0:
            data += TD._prop("pa", "i", [parent])
        data += TD._prop("tx", "f", [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, -x, -y, -z])
    path.write_bytes(data)


class Unit(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        saved = list(TD.BONES)
        TD.BONES[:] = BONES
        cls._saved = saved
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.folder = cls.root / "unit"
        cls.folder.mkdir()
        cls.mesh_path = cls.folder / "unit.mesh"
        write_full_mesh(cls.mesh_path, *unit_geometry())
        (cls.folder / "unit_idle.anim").write_bytes(b"placeholder")
        cls.original = cls.mesh_path.read_bytes()
        cls.mesh = pdx_deform.load_mesh(cls.mesh_path)
        cls.grip = grip_fix.find_grip(cls.mesh)
        cls.uv = hand_swap.read_uv(cls.mesh_path)
        cls.plan = hand_swap.plan_swap(cls.mesh, cls.grip, cls.uv)
        cls.out = cls.root / "swapped" / "unit.mesh"
        cls.out.parent.mkdir()
        cls.written = hand_swap.write_swapped(cls.mesh_path, cls.out, cls.mesh, cls.grip, cls.plan)
        cls.after = pdx_deform.load_mesh(cls.out)
        cls.new_grip = grip_fix.find_grip(cls.after)
        cls.checks = hand_swap.check_swapped(cls.mesh, cls.after, cls.grip, cls.new_grip, cls.plan)

    @classmethod
    def tearDownClass(cls) -> None:
        TD.BONES[:] = cls._saved
        cls.temp.cleanup()


class Fixture(Unit):
    def test_the_weapon_and_its_hand_are_found(self) -> None:
        self.assertEqual(self.grip.hand, "LeftHand")
        self.assertEqual(len(self.grip.weapon), 81 * 12)
        self.assertEqual(len(self.grip.hand_vertices), 7 * RING, "the mitten rows below the wrist")
        self.assertFalse(grip_fix.right_way(self.mesh, self.grip)["pass"], "held near its head")


class Swap(Unit):
    def test_the_file_loads_and_the_counts_are_consistent(self) -> None:
        w = self.written
        self.assertEqual(w["vertices_before"], len(self.mesh.positions))
        self.assertEqual(w["vertices_after"], len(self.after.positions))
        self.assertEqual(w["vertices_after"], w["vertices_before"] - w["dropped_vertices"] + w["new_vertices"])
        self.assertEqual(w["triangles_after"], len(self.after.triangles))
        self.assertGreater(w["dropped_vertices"], 0)
        self.assertTrue((self.after.triangles >= 0).all() and (self.after.triangles < len(self.after.positions)).all())
        self.assertEqual(self.after.normals.shape, self.after.positions.shape)
        self.assertEqual(len(hand_swap.read_uv(self.out)), len(self.after.positions))
        self.assertFalse(np.isnan(self.after.positions).any())

    def test_streams_aabb_and_bounding_sphere_follow_the_vertices(self) -> None:
        from lib.pdx_binary import read

        node = [c for c in read(self.out).child("object").children[0].children if c.name == "mesh"][0]
        count = len(self.after.positions)
        self.assertEqual(len(node.properties["p"]), 3 * count)
        self.assertEqual(len(node.properties["ta"]), 4 * count)
        self.assertEqual(len(node.properties["u0"]), 2 * count)
        self.assertEqual(len(node.properties["skin"] if "skin" in node.properties else node.child("skin").properties["ix"]), 4 * count)
        self.assertEqual(len(node.child("skin").properties["w"]), 4 * count)
        np.testing.assert_allclose(node.child("aabb").properties["min"], self.after.positions.min(axis=0), atol=1e-5)
        np.testing.assert_allclose(node.child("aabb").properties["max"], self.after.positions.max(axis=0), atol=1e-5)
        sphere = np.array(node.properties["boundingsphere"])
        self.assertLessEqual(float(np.linalg.norm(self.after.positions - sphere[:3], axis=1).max()), sphere[3] + 1e-5)

    def test_the_new_hand_is_skinned_one_hundred_percent_to_the_hand_bone(self) -> None:
        new = self.new_grip.hand_vertices
        self.assertEqual(len(new), self.written["new_vertices"])
        hand = self.after.bones.index("LeftHand")
        np.testing.assert_array_equal(self.after.joints[new][:, 0], hand)
        np.testing.assert_allclose(self.after.weights[new][:, 0], 1.0)
        self.assertTrue(self.checks["hand_weights_all_one"])

    def test_the_old_mitten_is_gone_and_the_forearm_does_not_move(self) -> None:
        self.assertEqual(self.checks["non_hand_max_move"], 0.0)
        self.assertGreater(self.plan.removed.sum(), 0)
        self.assertEqual(self.checks["open_edges_after"], self.checks["open_edges_before"] - RING, "the seam is welded: only the old mitten's open end is gone")
        self.assertEqual(self.checks["winding_flips_after"], 0)
        self.assertEqual(self.checks["nonmanifold_after"], 0)
        self.assertEqual(self.checks["inside_out_after"], [])

    def test_the_weapon_is_only_translated(self) -> None:
        weapon_before = self.mesh.positions[self.grip.weapon]
        dom = pdx_deform.dominant_bones(self.after)
        weapon_after = self.after.positions[dom == self.after.bones.index("Weapon")]
        self.assertEqual(len(weapon_after), len(weapon_before))
        shift = weapon_after - weapon_before
        np.testing.assert_allclose(shift, np.tile(self.plan.weapon_delta, (len(shift), 1)), atol=1e-5)
        self.assertLess(self.checks["weapon_translation_error"], 1e-5)
        # Turned, the haft's axis would differ: it does not.
        self.assertAlmostEqual(abs(float(self.new_grip.axis @ self.grip.axis)), 1.0, places=6)

    def test_no_vertex_of_the_hand_is_inside_the_haft_and_nothing_is_degenerate(self) -> None:
        self.assertEqual(self.checks["hand_vertices_inside_haft"], 0)
        self.assertEqual(self.checks["zero_area_triangles_in_new_hand"], 0)
        self.assertEqual(self.checks["nan_positions"], 0)

    def test_the_new_hand_is_closed_but_for_ring_zero(self) -> None:
        edges = hand_swap.new_body_open_edges(self.plan)
        self.assertEqual(edges["open_edges_not_on_ring0"], 0)
        self.assertEqual(edges["open_edges"], edges["ring0_edges"])
        self.assertEqual(edges["edges_used_more_than_twice"], 0)

    def test_the_weapon_is_the_right_way_round_and_the_hand_closes_on_the_haft(self) -> None:
        self.assertTrue(grip_fix.right_way(self.after, self.new_grip)["pass"])
        before = tripo_checks.grip_runtime_findings(self.mesh, "Weapon", "LeftHand")[1]["enclosure_share"]
        after = tripo_checks.grip_runtime_findings(self.after, "Weapon", "LeftHand")[1]["enclosure_share"]
        self.assertGreater(after, before)
        self.assertGreaterEqual(after, tripo_checks.MIN_ENCLOSURE_SHARE)

    def test_four_fingers_and_a_thumb_curl_by_a_bounded_arc(self) -> None:
        arcs = self.plan.numbers["finger_arcs_degrees"]
        self.assertEqual(len(arcs), 4)
        self.assertTrue(all(0.0 < arc <= hand_swap.MAX_ARC_DEGREES for arc in arcs))
        self.assertEqual(self.plan.numbers["sign"] in (1, -1), True)
        self.assertTrue(set(self.plan.geometry.part.tolist()) == set(range(6)), "body, four fingers, thumb")


class Command(Unit):
    def run_cli(self, *args) -> int:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return cli.main([str(a) for a in args])

    def test_it_writes_a_copy_and_leaves_the_unit_untouched(self) -> None:
        out = self.root / "cli_out"
        code = self.run_cli(self.folder, "--out", out, "--json", self.root / "report.json")
        self.assertEqual(code, 0)
        self.assertEqual(self.mesh_path.read_bytes(), self.original)
        self.assertTrue((out / "unit_idle.anim").is_file())
        report = __import__("json").loads((self.root / "report.json").read_text(encoding="utf-8"))
        self.assertTrue(report["pass"])
        self.assertEqual(report["checks"]["hand_vertices_inside_haft"], 0)
        fixed = pdx_deform.load_mesh(out / "unit.mesh")
        self.assertEqual(len(fixed.positions), report["written"]["vertices_after"])

    def test_it_never_writes_into_the_unit_or_a_folder_with_files(self) -> None:
        self.assertEqual(self.run_cli(self.folder, "--out", self.folder), 2)
        self.assertEqual(self.run_cli(self.folder, "--out", self.root), 2, "the folder that holds the unit")
        busy = self.root / "busy"
        busy.mkdir()
        (busy / "keep.txt").write_text("x", encoding="utf-8")
        self.assertEqual(self.run_cli(self.folder, "--out", busy), 2)
        self.assertTrue((busy / "keep.txt").is_file())
        self.assertEqual(self.mesh_path.read_bytes(), self.original)

    def test_a_unit_without_the_weapon_bone_is_refused(self) -> None:
        self.assertEqual(self.run_cli(self.folder, "--out", self.root / "none", "--bone", "Sword"), 2)


if __name__ == "__main__":
    unittest.main()
