"""UNIT-LOOSE-PART: every part not joined to the body is skinned and stays attached in every frame."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))
sys.path.insert(0, str(PIPELINE / "tests"))

import check_unit_files
import test_motion_checks as legged
from lib import pdx_deform, pdx_motion

LIMITS = {**legged.LIMITS, "loose_gap": 0.0197}


def cube(centre, size, skin):
    """A closed cube as (vertices with skin, triangles with local indices)."""

    x, y, z = centre
    h = size / 2
    points = [(x + dx, y + dy, z + dz) for dx in (-h, h) for dy in (-h, h) for dz in (-h, h)]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return [(p, skin) for p in points], [(a, b, c) for a, b, c, _d in quads] + [(a, c, d) for a, _b, c, d in quads]


def slab(xs, ys, zs, skin):
    """A closed box between the given (low, high) ranges, as `cube` returns it."""

    points = [(x, y, z) for x in xs for y in ys for z in zs]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return [(p, skin) for p in points], [(a, b, c) for a, b, c, _d in quads] + [(a, c, d) for a, _b, c, d in quads]


def connected_body():
    """The legged unit as one surface: both legs and the torso meet a ribbon across the hips."""

    vertices, triangles = [], []
    for side, x in (("Left", 0.15), ("Right", -0.15)):
        leg = [(x, 0.0, 0.0), (x, 0.08, 0.0), (x, 0.5, 0.0), (x, 0.95, 0.0)]
        legged.ribbon(leg, [[(f"{side}Foot", 1.0)], [(f"{side}Foot", 1.0)], [(f"{side}Leg", 1.0)], [(f"{side}UpLeg", 1.0)]], vertices, triangles)
    legged.ribbon([(0.0, 0.95, 0.0), (0.0, 1.3, 0.0), (0.0, 1.8, 0.0)], [[("Hips", 1.0)], [("Spine", 1.0)], [("Head", 1.0)]], vertices, triangles)
    # The hip bar: its lower row lands on the legs' and the torso's top and bottom vertices, which weld.
    start = len(vertices)
    xs = (-0.18, -0.12, -0.03, 0.03, 0.12, 0.18)
    for x in xs:
        vertices.append(((x, 0.95, 0.0), [("Hips", 1.0)]))
        vertices.append(((x, 1.0, 0.0), [("Hips", 1.0)]))
    for step in range(len(xs) - 1):
        a, b, c, d = start + 2 * step, start + 2 * step + 1, start + 2 * step + 2, start + 2 * step + 3
        triangles += [(a, c, d), (a, d, b)]
    return vertices, triangles


def write_unit(folder: Path, extra, collision=None, prop=None) -> None:
    """The connected unit plus extra cubes in its own stream; `collision` adds a selection box shape, `prop` a held prop shape."""

    vertices, triangles = connected_body()
    for verts, tris in extra:
        offset = len(vertices)
        vertices += verts
        triangles += [(a + offset, b + offset, c + offset) for a, b, c in tris]
    folder.mkdir(parents=True, exist_ok=True)
    legged.write_mesh(folder / "u.mesh", vertices, triangles)
    if collision is not None:
        # Append a second shape whose material is the game's `Collision` shader (no skin).
        points, tris = collision
        data = (folder / "u.mesh").read_bytes()
        shape = legged._obj("collision_box", 2) + legged._obj("mesh", 3)
        shape += legged._prop("p", "f", [float(v) for p, _skin in points for v in p])
        shape += legged._prop("tri", "i", [int(i) for t in tris for i in t])
        shape += legged._obj("material", 4) + legged._prop("shader", "s", ["Collision"])
        (folder / "u.mesh").write_bytes(data + shape)
    if prop is not None:
        # A second shape, the way fit_prop.py adds a held weapon: its own skin and skeleton block.
        vertices, triangles = [], []
        for verts, tris in prop:
            offset = len(vertices)
            vertices += verts
            triangles += [(a + offset, b + offset, c + offset) for a, b, c in tris]
        with tempfile.TemporaryDirectory() as scratch:
            legged.write_mesh(Path(scratch) / "prop.mesh", vertices, triangles)
            shape = (Path(scratch) / "prop.mesh").read_bytes()
        header = b"@@b@" + legged._obj("object", 1) + legged._obj("unit", 2)
        assert shape.startswith(header)
        data = (folder / "u.mesh").read_bytes()
        (folder / "u.mesh").write_bytes(data + legged._obj("u_prop", 2) + shape[len(header):])
    legged.write_anim(folder / "u_move.anim", 20, legged.walk)


def findings(extra, collision=None, prop=None):
    with tempfile.TemporaryDirectory() as folder:
        write_unit(Path(folder), extra, collision, prop)
        found, facts = check_unit_files.check_files(Path(folder), None, None, limits=LIMITS)
    return [item for item in found if item.rule == "UNIT-LOOSE-PART"], facts


def polearm(bone: str, shift: float = 0.0):
    """A polearm in pieces, all bound wholly to `bone`: a grip at the left thigh, a shaft, a band set
    2.5 % of the height off the shaft, and a spike that sits beside the head at rest (a total conversion mod's halberd)."""

    skin = [(bone, 1.0)]
    x = 0.20 + shift
    pieces = [cube((x, 0.95, 0.0), 0.04, skin)]
    pieces += [cube((x, 0.95 + 0.05 * k, 0.0), 0.04, skin) for k in range(1, 15)]
    pieces.append(cube((x + 0.065, 1.2, 0.0), 0.02, skin))
    pieces.append(cube((0.06 + shift, 1.83, 0.0), 0.04, skin))
    return pieces


class HeldProps(unittest.TestCase):
    """A weapon fitted as its own shape and bound to the hand is one part, however many pieces it has."""

    def test_a_held_polearm_judged_as_one_part_passes(self) -> None:
        loose, facts = findings([], prop=polearm("LeftUpLeg"))
        self.assertEqual(loose, [])
        parts = facts["motion"]["u.mesh"]["loose_parts"]
        self.assertEqual([(part["prop_bone"], part["held_by"], part["pieces"]) for part in parts], [("LeftUpLeg", "LeftUpLeg", 17)])

    def test_its_pieces_judged_alone_would_fail(self) -> None:
        # The same pieces in the body's own shape: the band floats, and the spike, anchored to the head,
        # drifts as the leg it follows swings.
        loose, _facts = findings(polearm("LeftUpLeg"))
        messages = " ".join(item.message for item in loose)
        self.assertIn("float apart from the body at rest", messages)
        self.assertIn("drift off the body", messages)

    def test_a_prop_held_nowhere_fails(self) -> None:
        loose, _facts = findings([], prop=polearm("LeftUpLeg", shift=0.3))
        self.assertEqual(len(loose), 1)
        self.assertIn("nothing holds it", loose[0].message)

    def test_a_prop_bound_to_a_bone_that_does_not_hold_it_fails(self) -> None:
        # Gripped at the left thigh but bound to the right one: it is not where the right thigh is.
        loose, _facts = findings([], prop=polearm("RightUpLeg"))
        self.assertEqual(len(loose), 1)
        self.assertIn("follow RightUpLeg", loose[0].message)

    def test_a_prop_on_a_bone_without_body_vertices_is_judged_against_the_bone_that_carries_it(self) -> None:
        # A weapon bone under the thigh holds nothing itself: the thigh, its parent, holds the prop.
        mesh = pdx_deform.SkinnedMesh(
            positions=np.zeros((3, 3)), triangles=np.zeros((0, 3), dtype=np.int64), joints=np.array([[0, -1, -1, -1]] * 3),
            weights=np.array([[1.0, 0, 0, 0]] * 3), bones=["Thigh", "Weapon"], parents=[-1, 0], inverse_bind=np.zeros((2, 4, 4)),
        )
        holding, bone = pdx_motion.holding_vertices(mesh, 1, np.arange(3))
        self.assertEqual((list(holding), bone), ([0, 1, 2], 0))


class PropClearance(unittest.TestCase):
    """UNIT-PROP-CLIP: a held prop going inside the body in a frame is named, frame by frame."""

    # A closed torso block on the spine: the test body's own ribbons have no inside.
    TORSO = [cube((0.0, 1.4, 0.0), 0.3, [("Spine", 1.0)])]

    def clip_warnings(self, prop):
        with tempfile.TemporaryDirectory() as folder:
            write_unit(Path(folder), self.TORSO, None, prop)
            found, facts = check_unit_files.check_files(Path(folder), None, None, limits=LIMITS)
        return [item for item in found if item.rule == "UNIT-PROP-CLIP"], facts["motion"]["u.mesh"]["props"]

    def test_a_prop_beside_the_body_is_clear(self) -> None:
        # The spike is left off: it sits beside the head ribbon, and a point behind an open sheet reads as inside.
        warnings, props = self.clip_warnings(polearm("LeftUpLeg", shift=0.1)[:-1])
        self.assertEqual(warnings, [])
        self.assertEqual((props[0]["prop_bone"], props[0]["frames_over"]), ("LeftUpLeg", 0))

    def test_a_prop_through_the_torso_is_named_with_its_worst_frame(self) -> None:
        through = polearm("LeftUpLeg", shift=0.1)[:-1] + [cube((0.0, 1.3 + 0.05 * k, 0.0), 0.04, [("LeftUpLeg", 1.0)]) for k in range(4)]
        warnings, props = self.clip_warnings(through)
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0].severity, "warning")
        self.assertIn("u_move.anim frame", warnings[0].message)
        self.assertGreater(props[0]["worst_inside_share"], 0.02)

    def test_the_holding_hand_and_forearm_are_left_out(self) -> None:
        mesh = pdx_deform.SkinnedMesh(
            positions=np.zeros((1, 3)), triangles=np.zeros((0, 3), dtype=np.int64), joints=np.array([[0, -1, -1, -1]]),
            weights=np.array([[1.0, 0, 0, 0]]), bones=["Spine", "ForeArm", "Hand", "Finger", "Head"], parents=[-1, 0, 1, 2, 0],
            inverse_bind=np.zeros((5, 4, 4)),
        )
        self.assertEqual(pdx_motion._holding_bones(mesh, 2), {1, 2, 3})


def findings_with_weapon_bones(extra, weapon_bones):
    with tempfile.TemporaryDirectory() as folder:
        write_unit(Path(folder), extra)
        found, facts = check_unit_files.check_files(Path(folder), None, None, limits=LIMITS, weapon_bones=weapon_bones)
    return [item for item in found if item.rule == "UNIT-LOOSE-PART"], facts


class WeaponBone(unittest.TestCase):
    """A part bound wholly to a bone the job records as a weapon bone may leave the body; nothing else gets that."""

    knee_part = [cube((0.15, 0.5, 0.04), 0.06, [("Head", 1.0)])]

    def test_it_drifts_off_without_the_rule(self) -> None:
        loose, _facts = findings_with_weapon_bones(self.knee_part, ())
        self.assertIn("drift off the body", loose[0].message)

    def test_a_part_bound_wholly_to_the_recorded_weapon_bone_is_not_judged_for_drifting(self) -> None:
        loose, facts = findings_with_weapon_bones(self.knee_part, ("Head",))
        self.assertEqual(loose, [])
        self.assertEqual(facts["motion"]["u.mesh"]["loose_parts"][0]["rigid_to"], "Head")

    def test_another_bone_name_does_not_excuse_it(self) -> None:
        loose, _facts = findings_with_weapon_bones(self.knee_part, ("Weapon",))
        self.assertIn("drift off the body", loose[0].message)

    def test_a_weapon_bone_part_floating_apart_at_rest_still_fails(self) -> None:
        loose, _facts = findings_with_weapon_bones([cube((0.6, 1.2, 0.0), 0.08, [("Head", 1.0)])], ("Head",))
        self.assertEqual(len(loose), 1)
        self.assertIn("float apart from the body at rest", loose[0].message)

    def test_the_surface_distance_is_to_the_face_not_its_corners(self) -> None:
        # A long thin triangle, like a decimated haft: a point beside its middle is near its surface and far from all three corners.
        corners = np.array([[[0.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.01, 0.5, 0.0]]])
        point = np.array([[0.005, 0.5, 0.001]])
        self.assertLess(pdx_motion.point_surface_distance(point, corners), 0.002)
        self.assertGreater(float(np.linalg.norm(corners[0] - point, axis=1).min()), 0.004)
        self.assertAlmostEqual(pdx_motion.point_surface_distance(np.array([[0.0, 2.0, 0.0]]), corners), 1.0, places=6)

    def test_a_part_that_follows_the_weapon_bone_only_partly_is_still_judged(self) -> None:
        loose, _facts = findings_with_weapon_bones([cube((0.15, 0.5, 0.04), 0.06, [("Head", 0.5), ("Spine", 0.5)])], ("Head",))
        self.assertTrue(loose)


class AshHeap(unittest.TestCase):
    """A burn death's hidden ash heap is judged by the BURN rules, not as a loose part."""

    knee_part = [cube((0.15, 0.5, 0.04), 0.06, [("Head", 1.0)])]

    def test_a_part_bound_wholly_to_the_heap_bone_is_not_judged(self) -> None:
        with mock.patch("lib.tripo_burn.HEAP_BONE", "Head"):
            loose, facts = findings(self.knee_part)
        self.assertEqual(loose, [])
        self.assertEqual(facts["motion"]["u.mesh"]["loose_parts"][0]["rigid_to"], "Head")

    def test_a_part_on_another_bone_still_drifts(self) -> None:
        with mock.patch("lib.tripo_burn.HEAP_BONE", "Spine"):
            loose, _facts = findings(self.knee_part)
        self.assertIn("drift off the body", loose[0].message)


class LooseParts(unittest.TestCase):
    def test_a_part_resting_on_the_hips_and_weighted_to_them_passes(self) -> None:
        loose, facts = findings([cube((0.0, 1.0, 0.06), 0.1, [("Hips", 1.0)])])
        self.assertEqual(loose, [])
        self.assertEqual(len(facts["motion"]["u.mesh"]["loose_parts"]), 1)

    def test_a_part_on_the_knee_weighted_to_the_head_drifts_off(self) -> None:
        loose, _facts = findings([cube((0.15, 0.5, 0.04), 0.06, [("Head", 1.0)])])
        self.assertEqual(len(loose), 1)
        self.assertIn("drift off the body", loose[0].message)
        self.assertIn("u_move.anim", loose[0].message)

    def test_a_part_floating_beside_the_body_fails_at_rest(self) -> None:
        loose, _facts = findings([cube((0.6, 1.2, 0.0), 0.08, [("Spine", 1.0)])])
        self.assertEqual(len(loose), 1)
        self.assertIn("float apart from the body at rest", loose[0].message)

    def test_a_part_of_one_leg_standing_against_the_other_leg_is_anchored_to_its_own_leg(self) -> None:
        """A shell weighted to the right leg that touches the left leg at rest follows the right leg: it is judged against the right leg's skin."""

        loose, _facts = findings([slab((-0.09, 0.115), (0.49, 0.51), (-0.01, 0.01), [("RightLeg", 1.0)])])
        self.assertEqual(loose, [])

    def own_limb_mesh(self, gap: float):
        """Bones: 0 Hips, 1 RightLeg (child of 0), 2 LeftLeg (child of 0). Skin: the right leg at x=0, the left leg at x=1, the part at x=`gap`."""

        positions = np.array([[0.0, 0.5, 0.0], [0.0, 0.6, 0.0], [1.0, 0.5, 0.0], [1.0, 0.6, 0.0], [gap, 0.5, 0.0]])
        joints = np.array([[1, 0, 0, 0], [1, 0, 0, 0], [2, 0, 0, 0], [2, 0, 0, 0], [1, 0, 0, 0]])
        weights = np.zeros((5, 4))
        weights[:, 0] = 1.0
        return pdx_deform.SkinnedMesh(positions, np.zeros((0, 3), dtype=int), joints, weights, ["Hips", "RightLeg", "LeftLeg"], [-1, 0, 0], np.zeros((3, 4, 4)))

    def test_the_skin_a_part_is_judged_against_is_its_own_limbs_when_it_touches_it(self) -> None:
        mesh = self.own_limb_mesh(0.01)
        narrowed = pdx_motion._own_limb_skin(mesh, np.array([4]), np.array([4]), np.array([0, 1, 2, 3]), 1.0)
        self.assertEqual(narrowed.tolist(), [0, 1])

    def test_the_whole_body_stays_the_skin_when_the_part_touches_nothing_of_its_own_limb(self) -> None:
        mesh = self.own_limb_mesh(0.5)
        narrowed = pdx_motion._own_limb_skin(mesh, np.array([4]), np.array([4]), np.array([0, 1, 2, 3]), 1.0)
        self.assertEqual(narrowed.tolist(), [0, 1, 2, 3])

    def test_skin_of_the_limbs_parent_is_not_its_own_limb(self) -> None:
        """A part weighted to the right leg that touches only skin of the Hips (the leg's parent) keeps the whole body as its skin."""

        mesh = self.own_limb_mesh(0.5)
        mesh.joints[2, 0] = 0  # one vertex of skin on the Hips, beside the part; the left leg keeps vertex 3
        mesh.positions[2, 0] = 0.51
        narrowed = pdx_motion._own_limb_skin(mesh, np.array([4]), np.array([4]), np.array([0, 1, 2, 3]), 1.0)
        self.assertEqual(narrowed.tolist(), [0, 1, 2, 3])

    def test_a_part_weighted_to_one_leg_that_touches_only_the_other_still_drifts(self) -> None:
        loose, _facts = findings([cube((0.09, 0.5, 0.0), 0.04, [("RightLeg", 1.0)])])
        self.assertEqual(len(loose), 1)
        self.assertIn("drift off the body", loose[0].message)

    def test_an_unskinned_part_fails(self) -> None:
        loose, _facts = findings([cube((0.0, 1.0, 0.06), 0.1, [])])
        self.assertTrue(any("no skin weight" in item.message for item in loose))

    def test_many_attached_parts_are_fine(self) -> None:
        plates = [cube((0.0, 1.05 + 0.05 * k, 0.05), 0.04, [("Spine", 1.0)]) for k in range(6)]
        loose, facts = findings(plates)
        self.assertEqual(loose, [])
        self.assertEqual(len(facts["motion"]["u.mesh"]["loose_parts"]), 6)

    def test_the_archer_case_ninety_plates_on_the_body_pass(self) -> None:
        # A smart-topology archer welds to 96 parts: a body and many small plates, all skinned and resting on it.
        plates = [cube((0.0, 1.0 + 0.008 * k, 0.05), 0.02, [("Spine" if k % 2 else "Hips", 1.0)]) for k in range(45)]
        plates += [cube((0.15, 0.5 + 0.009 * k, 0.04), 0.02, [("LeftLeg" if k < 22 else "LeftUpLeg", 1.0)]) for k in range(45)]
        loose, facts = findings(plates)
        self.assertEqual(loose, [])
        self.assertEqual(len(facts["motion"]["u.mesh"]["loose_parts"]), 10)  # the facts keep the ten farthest

    def test_the_selection_box_is_not_a_loose_part(self) -> None:
        box = cube((0.0, 0.9, 0.0), 1.8, [])
        loose, facts = findings([], collision=box)
        self.assertEqual(loose, [])
        self.assertEqual(facts["motion"]["u.mesh"]["loose_parts"], [])

    def test_collision_shapes_are_marked_when_loading(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            write_unit(Path(folder), [], collision=cube((0.0, 0.9, 0.0), 1.8, []))
            mesh = pdx_deform.load_mesh(Path(folder) / "u.mesh")
        self.assertEqual(int(mesh.collision.sum()), 8)
        self.assertEqual(pdx_motion.loose_parts(mesh, {}), [])


if __name__ == "__main__":
    unittest.main()
