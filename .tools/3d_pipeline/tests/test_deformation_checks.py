"""The surface and deformation rules of the unit checker, on small synthetic `.mesh` and `.anim` files."""

from __future__ import annotations

import math
import struct
import sys
import tempfile
import unittest
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

import numpy as np

import check_unit_files
from lib import pdx_deform, pdx_motion

# Limits as tight as a clean model: nothing open, flipped, bridged, stretched or off the ground.
STRICT = {
    "largest_open_loop": 0,
    "open_edge_share": 0.0,
    "winding_flips": 0,
    "inside_out_triangles": 0,
    "bridge_edges": 0,
    "stretched_share": 0.0,
    "squashed_share": 0.0,
    "worst_stretch_share": 0.05,
    "sink": 0.01,
    "death_sink": 0.01,
    "hover": 0.01,
    "seam_edges": 0,
    "knee_backward": 0.0,
    "still_motion": 0.0,
    "turn_per_frame": 180.0,
}


def _prop(name: str, kind: str, values) -> bytes:
    data = b"!" + struct.pack("<B", len(name)) + name.encode("latin-1") + kind.encode() + struct.pack("<i", len(values))
    if kind == "i":
        return data + struct.pack(f"<{len(values)}i", *values)
    if kind == "f":
        return data + struct.pack(f"<{len(values)}f", *values)
    for value in values:
        encoded = value.encode("latin-1") + b"\0"
        data += struct.pack("<i", len(encoded)) + encoded
    return data


def _obj(name: str, depth: int) -> bytes:
    return b"[" * depth + name.encode("latin-1") + b"\0"


# A skeleton with two arms: Root -> ArmL -> HandL and Root -> ArmR -> HandR (Y up).
BONES = [("Root", -1, (0, 1, 0)), ("ArmL", 0, (-1, 1, 0)), ("HandL", 1, (-2, 1, 0)), ("ArmR", 0, (1, 1, 0)), ("HandR", 3, (2, 1, 0))]


def write_mesh(path: Path, positions, triangles, bone_of_vertex=None, normals=None) -> None:
    data = b"@@b@" + _obj("object", 1) + _obj("unit", 2) + _obj("mesh", 3)
    data += _prop("p", "f", [float(v) for p in positions for v in p])
    if normals is not None:
        data += _prop("n", "f", [float(v) for n in normals for v in n])
    data += _prop("tri", "i", [int(i) for t in triangles for i in t])
    data += _obj("material", 4) + _prop("shader", "s", ["PdxMeshAdvanced"])
    if bone_of_vertex is not None:
        ix, w = [], []
        for bone in bone_of_vertex:
            ix += [bone, -1, -1, -1]
            w += [1.0, 0.0, 0.0, 0.0]
        data += _obj("skin", 4) + _prop("bones", "i", [4]) + _prop("ix", "i", ix) + _prop("w", "f", w)
        data += _obj("skeleton", 3)
        for index, (name, parent, (x, y, z)) in enumerate(BONES):
            data += _obj(name, 4) + _prop("ix", "i", [index])
            if parent >= 0:
                data += _prop("pa", "i", [parent])
            data += _prop("tx", "f", [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, -x, -y, -z])
    path.write_bytes(data)


def write_anim(path: Path, frames: int, pose, fps: float = 30.0) -> None:
    """`pose(frame)` returns {bone: (local translation, quaternion x y z w)} for the moving bones."""

    data = b"@@b@" + _obj("info", 1) + _prop("fps", "f", [fps]) + _prop("sa", "i", [frames]) + _prop("j", "i", [len(BONES)])
    rest_local = {}
    for name, parent, position in BONES:
        parent_position = BONES[parent][2] if parent >= 0 else (0, 0, 0)
        rest_local[name] = [position[i] - parent_position[i] for i in range(3)]
    for name, _parent, _position in BONES:
        data += _obj(name, 2) + _prop("sa", "s", ["tq"])
        data += _prop("t", "f", rest_local[name]) + _prop("q", "f", [0.0, 0.0, 0.0, 1.0]) + _prop("s", "f", [1.0])
    t, q = [], []
    for frame in range(frames):
        moved = pose(frame)
        for name, _parent, _position in BONES:
            translation, rotation = moved.get(name, (rest_local[name], (0.0, 0.0, 0.0, 1.0)))
            q += list(rotation)
            t += list(translation)
    data += _obj("samples", 1) + _prop("q", "f", q) + _prop("t", "f", t)
    path.write_bytes(data)


def tetrahedron(offset=(0.0, 0.0, 0.0), size=0.4):
    x, y, z = offset
    points = [(x, y, z), (x + size, y, z), (x, y + size, z), (x, y, z + size)]
    # Outward winding (counter-clockwise seen from outside).
    return points, [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]


def two_arm_strip():
    """A strip of quads from the left hand to the right hand, at the arm bones' height."""

    xs = [-2.0, -1.0, 0.0, 1.0, 2.0]
    positions = [(x, 1.0, 0.0) for x in xs] + [(x, 1.2, 0.0) for x in xs]
    triangles = []
    for i in range(4):
        a, b, c, d = i, i + 1, i + 5, i + 6
        triangles += [(a, b, d), (a, d, c)]
    bones = [2, 1, 0, 3, 4] * 2  # HandL, ArmL, Root, ArmR, HandR
    return positions, triangles, bones


class SurfaceRules(unittest.TestCase):
    def check(self, positions, triangles):
        with tempfile.TemporaryDirectory() as folder:
            write_mesh(Path(folder) / "u.mesh", positions, triangles)
            findings, facts = check_unit_files.check_files(Path(folder), None, None, limits=STRICT)
        return {item.rule for item in findings}, facts

    def test_a_closed_outward_part_passes(self) -> None:
        rules, facts = self.check(*tetrahedron())
        self.assertFalse(rules & {"UNIT-HOLE", "UNIT-WINDING", "UNIT-INSIDE-OUT"})
        self.assertEqual(facts["surface"]["u.mesh"]["open_edges"], 0)

    def test_a_missing_triangle_is_a_hole(self) -> None:
        points, triangles = tetrahedron()
        rules, facts = self.check(points, triangles[:3])
        self.assertIn("UNIT-HOLE", rules)
        self.assertEqual(facts["surface"]["u.mesh"]["open_loops"], [3])

    def test_a_flipped_triangle_is_found(self) -> None:
        points, triangles = tetrahedron()
        a, b, c = triangles[3]
        rules, _ = self.check(points, triangles[:3] + [(a, c, b)])
        self.assertIn("UNIT-WINDING", rules)

    def test_an_inside_out_part_is_found(self) -> None:
        points, triangles = tetrahedron()
        rules, _ = self.check(points, [(a, c, b) for a, b, c in triangles])
        self.assertIn("UNIT-INSIDE-OUT", rules)
        self.assertNotIn("UNIT-WINDING", rules)

    def test_the_early_gate_finds_what_the_final_check_finds(self) -> None:
        # A run stops right after its repair on the rest-geometry errors (run_pilot.early_geometry_gate), with the final check's own rules.
        points, triangles = tetrahedron()
        for case in ([(a, c, b) for a, b, c in triangles], triangles[:3], triangles):
            with tempfile.TemporaryDirectory() as folder:
                write_mesh(Path(folder) / "u.mesh", points, case)
                early = {item.rule for item in check_unit_files.geometry_errors(Path(folder) / "u.mesh", None, STRICT)}
                final, _ = self.check(points, case)
            self.assertEqual(early, final & {"UNIT-HOLE", "UNIT-WINDING", "UNIT-INSIDE-OUT"})
        self.assertEqual(early, set())

    def test_split_vertices_are_welded(self) -> None:
        # The same tetrahedron with every triangle on its own vertices (split normals) is still closed.
        points, triangles = tetrahedron()
        split_points = [points[i] for t in triangles for i in t]
        split_triangles = [(3 * k, 3 * k + 1, 3 * k + 2) for k in range(len(triangles))]
        rules, _ = self.check(split_points, split_triangles)
        self.assertNotIn("UNIT-HOLE", rules)


class NormalsRule(unittest.TestCase):
    """UNIT-NORMALS: stored normals against the faces that use them."""

    def check(self, normals, unit_type=None):
        positions, triangles = tetrahedron()
        with tempfile.TemporaryDirectory() as folder:
            write_mesh(Path(folder) / "u.mesh", positions, triangles, normals=normals)
            findings, facts = check_unit_files.check_files(Path(folder), unit_type, None, limits=STRICT)
        return [item for item in findings if item.rule == "UNIT-NORMALS"], facts

    @staticmethod
    def outward(sign=1.0):
        positions, triangles = tetrahedron()
        centre = np.mean(positions, axis=0)
        return [tuple(sign * (np.array(p) - centre) / np.linalg.norm(np.array(p) - centre)) for p in positions]

    def test_normals_that_agree_with_the_faces_pass(self) -> None:
        found, facts = self.check(self.outward())
        self.assertEqual(found, [])
        self.assertEqual(facts["surface"]["u.mesh"]["normals_against_faces"], 0)

    def test_flipped_normals_are_an_error_that_names_the_shading(self) -> None:
        found, facts = self.check(self.outward(-1.0))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].severity, "error")
        self.assertIn("pale flat facets", found[0].message)
        self.assertEqual(facts["surface"]["u.mesh"]["normals_against_faces"], 4)

    def test_a_mesh_without_stored_normals_is_not_judged(self) -> None:
        self.assertEqual(self.check(None)[0], [])

    def test_a_vehicle_gets_the_vehicle_share(self) -> None:
        # Twenty tetrahedra with one turned inside out: 4 of 80 vertices (5 %). Above the organic
        # limit (1.24 %), below the vehicle limit (8.97 %).
        positions, triangles, normals = [], [], []
        for index in range(20):
            tetra, faces = tetrahedron((index * 1.0, 0.0, 0.0))
            centre = np.mean(tetra, axis=0)
            sign = -1.0 if index == 0 else 1.0
            triangles += [tuple(v + len(positions) for v in face) for face in faces]
            normals += [tuple(sign * (np.array(p) - centre) / np.linalg.norm(np.array(p) - centre)) for p in tetra]
            positions += tetra
        found = {}
        for group in ("organic", "vehicle"):
            with tempfile.TemporaryDirectory() as folder:
                write_mesh(Path(folder) / "u.mesh", positions, triangles, normals=normals)
                findings, _ = check_unit_files.check_files(Path(folder), {"calibration_group": group, "roles": {}}, None, limits=STRICT)
            found[group] = [item.rule for item in findings if item.rule == "UNIT-NORMALS"]
        self.assertEqual(found, {"organic": ["UNIT-NORMALS"], "vehicle": []})

    def test_the_verdict_names_the_free_normals_repair(self) -> None:
        from lib import stage_verdict

        steps, escalation = stage_verdict.next_for_findings(["UNIT-NORMALS", "UNIT-WINDING"], "u", "out")
        self.assertIsNone(escalation)
        self.assertIn("--repairs winding normals", steps[0])


class BridgeRule(unittest.TestCase):
    def bridges(self, positions, triangles, bones):
        with tempfile.TemporaryDirectory() as folder:
            write_mesh(Path(folder) / "u.mesh", positions, triangles, bones)
            report = pdx_deform.bridge_edges(pdx_deform.load_mesh(Path(folder) / "u.mesh"))
            findings, _ = check_unit_files.check_files(Path(folder), None, None, limits=STRICT)
        return report, {item.rule for item in findings}

    def test_a_sheet_joining_both_hands_is_a_bridge(self) -> None:
        # One quad whose left edge follows HandL and right edge HandR, as when a hand is fused to the other side.
        positions = [(-2.0, 1.0, 0.0), (2.0, 1.0, 0.0), (-2.0, 1.2, 0.0), (2.0, 1.2, 0.0)]
        report, rules = self.bridges(positions, [(0, 1, 3), (0, 3, 2)], [2, 4, 2, 4])
        self.assertEqual(report.pairs, {"HandL-HandR": 3})  # bottom, top and diagonal
        self.assertIn("UNIT-BRIDGE", rules)

    def test_a_strip_through_the_joints_is_not_a_bridge(self) -> None:
        # Every edge of the arm strip joins neighbouring bones (at most two parent steps).
        report, rules = self.bridges(*two_arm_strip())
        self.assertEqual(report.edges, 0)
        self.assertNotIn("UNIT-BRIDGE", rules)

    def test_a_blended_join_is_not_a_bridge(self) -> None:
        # The same hand-to-hand quad, but the right vertices carry 30 % HandL: a soft join that bends instead of tearing.
        with tempfile.TemporaryDirectory() as folder:
            positions = [(-2.0, 1.0, 0.0), (2.0, 1.0, 0.0), (-2.0, 1.2, 0.0), (2.0, 1.2, 0.0)]
            write_mesh(Path(folder) / "u.mesh", positions, [(0, 1, 3), (0, 3, 2)], [2, 4, 2, 4])
            mesh = pdx_deform.load_mesh(Path(folder) / "u.mesh")
        mesh.joints[[1, 3], 1] = 2
        mesh.weights[[1, 3]] = [0.7, 0.3, 0.0, 0.0]
        self.assertEqual(pdx_deform.bridge_edges(mesh).edges, 0)

    def test_hops_follow_the_hierarchy(self) -> None:
        hops = pdx_deform.bone_hops([parent for _name, parent, _p in BONES])
        self.assertEqual(hops[2, 4], 4)  # HandL to HandR through the root
        self.assertEqual(hops[1, 2], 1)
        self.assertEqual(hops[0, 0], 0)


class DeformationRules(unittest.TestCase):
    def run_clip(self, pose, frames=8):
        positions, triangles, bones = two_arm_strip()
        with tempfile.TemporaryDirectory() as folder:
            write_mesh(Path(folder) / "u.mesh", positions, triangles, bones)
            write_anim(Path(folder) / "u_idle.anim", frames, pose)
            mesh = pdx_deform.load_mesh(Path(folder) / "u.mesh")
            report = pdx_deform.deformation_report(mesh, pdx_deform.load_anim(Path(folder) / "u_idle.anim"))
            limits = dict(STRICT, bridge_edges=1000)
            findings, _ = check_unit_files.check_files(Path(folder), None, None, limits=limits)
        return report, {item.rule for item in findings}

    def test_the_rest_pose_does_not_deform(self) -> None:
        report, rules = self.run_clip(lambda frame: {})
        self.assertEqual(report.stretched_edges, 0)
        self.assertAlmostEqual(report.lowest, 0.0, places=5)
        self.assertFalse(rules & {"UNIT-ANIM-STRETCH", "UNIT-ANIM-GROUND"})

    def test_pulling_a_hand_away_stretches_the_strip(self) -> None:
        # HandR slides 1.5 units further out: the edges into it stretch.
        report, rules = self.run_clip(lambda frame: {"HandR": ((1.0 + 1.5 * frame / 7, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))})
        self.assertGreater(report.stretched_edges, 0)
        self.assertAlmostEqual(report.worst_stretch_share, 1.5 / 0.2, places=3)  # 1.5 units of growth on a strip 0.2 tall
        self.assertIn("HandR", " ".join(report.worst_pairs))
        self.assertIn("UNIT-ANIM-STRETCH", rules)

    def test_a_rotation_skins_through_the_hierarchy(self) -> None:
        # ArmR turns 90 degrees about Z: HandR swings from (2, 1) to (1, 2), so its vertices rise one unit.
        half = math.radians(90) / 2
        report, _rules = self.run_clip(lambda frame: {"ArmR": ((1.0, 0.0, 0.0), (0.0, 0.0, math.sin(half), math.cos(half)))})
        self.assertGreater(report.highest_lowest, -1e-6)
        positions, triangles, bones = two_arm_strip()
        with tempfile.TemporaryDirectory() as folder:
            write_mesh(Path(folder) / "u.mesh", positions, triangles, bones)
            write_anim(Path(folder) / "u_idle.anim", 1, lambda frame: {"ArmR": ((1.0, 0.0, 0.0), (0.0, 0.0, math.sin(half), math.cos(half)))})
            mesh = pdx_deform.load_mesh(Path(folder) / "u.mesh")
            matrices = pdx_deform.skinning_matrices(mesh, pdx_deform.load_anim(Path(folder) / "u_idle.anim"))
            moved = pdx_deform.skin(mesh, matrices[0])
        np.testing.assert_allclose(moved[4], (1.0, 2.0, 0.0), atol=1e-5)  # HandR's lower vertex

    def test_sinking_below_the_ground_is_found(self) -> None:
        report, rules = self.run_clip(lambda frame: {"Root": ((0.0, -0.3, 0.0), (0.0, 0.0, 0.0, 1.0))})
        self.assertLess(report.lowest, -0.5)
        self.assertEqual(report.lowest_frame, 0)
        self.assertIn("UNIT-ANIM-GROUND", rules)


    def test_a_part_resting_on_a_dropped_shield_is_measured_to_the_body(self) -> None:
        # A small piece on the arm (ArmR) lies against a shield bound to HandR, nearer the shield than the body. When the shield falls in the
        # death the piece must not read as drifting off the body: a released part is no anchor (the levy's arm guard, 19 Dec 2026).
        body, body_tris = tetrahedron(size=1.0)
        piece, piece_tris = tetrahedron((1.05, 0.0, 0.0), 0.02)
        shield, shield_tris = tetrahedron((1.071, 0.0, 0.0), 0.4)
        positions = body + piece + shield
        triangles = body_tris + [tuple(i + 4 for i in tri) for tri in piece_tris] + [tuple(i + 8 for i in tri) for tri in shield_tris]
        bones = [2] * 4 + [3] * 4 + [4] * 4  # Root for the body, ArmR for the piece, HandR (its child) for the shield
        gaps = {}
        for label, released in (("named", ["HandR"]), ("unnamed", [])):
            with tempfile.TemporaryDirectory() as folder:
                write_mesh(Path(folder) / "u.mesh", positions, triangles, bones)
                write_anim(Path(folder) / "u_death.anim", 4, lambda frame: {"HandR": ((0.0, -0.5 * frame / 3, 0.0), (0.0, 0.0, 0.0, 1.0))})
                mesh = pdx_deform.load_mesh(Path(folder) / "u.mesh")
                parts = pdx_motion.loose_parts(mesh, {"u_death.anim": pdx_deform.load_anim(Path(folder) / "u_death.anim")}, released)
            gaps[label] = max(part.worst_gap for part in parts if part.triangles == 4 and part.rigid_to != "HandR")
        self.assertLess(gaps["named"], 0.06)
        self.assertGreater(gaps["unnamed"], 0.2)

    def test_a_released_weapon_does_not_decide_the_death_sink(self) -> None:
        # HandR stands in for a dropped weapon that ends 0.5 units under the ground in the death clip: the unit check leaves it out
        # when the job names its bone (run_pilot grounds the body without it, TRIPO-WEAPON-BELOW-GROUND judges it), and still counts it otherwise.
        positions, triangles, bones = two_arm_strip()
        found = {}
        for label, weapon_bones in (("named", ["HandR"]), ("unnamed", [])):
            with tempfile.TemporaryDirectory() as folder:
                write_mesh(Path(folder) / "u.mesh", positions, triangles, bones)
                write_anim(Path(folder) / "u_death.anim", 4, lambda frame: {"HandR": ((0.0, -0.5, 0.0), (0.0, 0.0, 0.0, 1.0))})
                findings, _ = check_unit_files.check_files(Path(folder), None, None, limits=dict(STRICT, bridge_edges=1000, stretched_share=1.0, squashed_share=1.0, worst_stretch_share=9.0), weapon_bones=weapon_bones)
            found[label] = "UNIT-ANIM-GROUND" in {item.rule for item in findings}
        self.assertEqual(found, {"named": False, "unnamed": True})


class VehicleType(unittest.TestCase):
    def test_the_vehicle_type_is_judged_against_the_vehicle_group(self) -> None:
        types = check_unit_files.load_unit_types()
        self.assertEqual(types["vehicle"]["calibration_group"], "vehicle")
        self.assertIsNone(types["vehicle"]["body"])
        self.assertEqual(types["vehicle"]["rig"], "blender_live")
        # A flat 25 x 25 grid has one open loop of 100 edges: over the organic limit (56), under the vehicle's (122).
        n = 25
        positions = [(x, 0.0, z) for z in range(n + 1) for x in range(n + 1)]
        triangles = []
        for z in range(n):
            for x in range(n):
                a = z * (n + 1) + x
                triangles += [(a, a + n + 1, a + 1), (a + 1, a + n + 1, a + n + 2)]
        found = {}
        for name in ("infantry_melee", "vehicle"):
            with tempfile.TemporaryDirectory() as folder:
                write_mesh(Path(folder) / "u.mesh", positions, triangles)
                unit_type = {**types[name], "roles": {}}
                findings, _ = check_unit_files.check_files(Path(folder), unit_type, None)
            found[name] = [item.rule for item in findings if item.rule == "UNIT-HOLE"]
        self.assertEqual(found, {"infantry_melee": ["UNIT-HOLE"], "vehicle": []})


class Calibration(unittest.TestCase):
    def test_the_shipped_calibration_has_every_limit(self) -> None:
        for group in ("organic", "vehicle", "air_naval"):
            limits = check_unit_files.load_calibration(group)
            self.assertIsNotNone(limits, "config/deformation_calibration.json is missing; run calibrate_deformation.py")
            # Loose parts are calibrated on a vanilla soldier and horse only, so only organic units have that limit.
            self.assertEqual(set(STRICT) | ({"loose_gap"} if group == "organic" else set()), set(limits))
        # Soldiers and animals get far tighter hole limits than vehicles with open panel backs.
        organic, vehicle = check_unit_files.load_calibration("organic"), check_unit_files.load_calibration("vehicle")
        self.assertLess(organic["open_edge_share"], vehicle["open_edge_share"])

    def test_without_calibration_the_rules_warn_and_skip(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            points, triangles = tetrahedron()
            write_mesh(Path(folder) / "u.mesh", points, triangles[:3])
            original = check_unit_files.CALIBRATION
            check_unit_files.CALIBRATION = Path(folder) / "missing.json"
            try:
                findings, _ = check_unit_files.check_files(Path(folder), None, None)
            finally:
                check_unit_files.CALIBRATION = original
        rules = {item.rule for item in findings}
        self.assertIn("UNIT-CALIBRATION-MISSING", rules)
        self.assertNotIn("UNIT-HOLE", rules)


if __name__ == "__main__":
    unittest.main()


class RimFlapTest(unittest.TestCase):
    def grid(self):
        points = np.array([[x, 0.0, z] for z in range(3) for x in range(4)], float)
        tris = []
        for z in range(2):
            for x in range(3):
                a, b, c, d = z * 4 + x, z * 4 + x + 1, (z + 1) * 4 + x, (z + 1) * 4 + x + 1
                tris += [[a, b, d], [a, d, c]]
        return points, np.array(tris)

    def test_the_flipped_rim_triangle_is_picked_and_its_neighbours_are_not(self):
        from lib import pdx_deform

        points, tris = self.grid()
        self.assertEqual(len(pdx_deform.flap_triangles(points, tris, 1e-6)), 0)
        tris[2] = tris[2][::-1]  # a rim triangle (bottom row) walks its edges the other way
        self.assertEqual(pdx_deform.flap_triangles(points, tris, 1e-6).tolist(), [2])

    def test_a_flip_inside_the_sheet_is_left_to_the_winding_repair(self):
        from lib import pdx_deform

        points = np.array([[0, 0, 0], [2, 0, 0], [1, 0, 2], [1, 0, 0.7], [-1, 0, 1], [3, 0, 1], [1, 0, -1]], float)
        tris = np.array([[0, 1, 3], [1, 2, 3], [3, 2, 0], [0, 3, 1]])  # the last one doubles the first the other way: an inner fold
        picked = pdx_deform.flap_triangles(points, tris, 1e-6).tolist()
        self.assertNotIn(1, picked)
