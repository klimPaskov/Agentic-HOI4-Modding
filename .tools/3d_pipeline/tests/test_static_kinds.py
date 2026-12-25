"""The static-model route's rules that run without Blender (lib/static_kinds.py) and its contract (config/static_kinds.json)."""

from __future__ import annotations

import math
import sys
import tempfile
import unittest
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

import numpy as np

from lib import pdx_deform
from lib import static_kinds as sk

GAME = Path(r"C:/Program Files (x86)/Steam/steamapps/common/Hearts of Iron IV")


def box(low, high, count=4000, seed=0):
    """Points on the surface of an axis-aligned box."""

    rng = np.random.default_rng(seed)
    low, high = np.asarray(low, float), np.asarray(high, float)
    points = rng.random((count, 3)) * (high - low) + low
    axis = rng.integers(0, 3, count)
    side = rng.integers(0, 2, count)
    points[np.arange(count), axis] = np.where(side, high[axis], low[axis])
    return points


def cylinder(centre, radius, z0, z1, axis="z", count=3000, seed=1):
    rng = np.random.default_rng(seed)
    angle = rng.random(count) * math.tau
    along = rng.random(count) * (z1 - z0) + z0
    a, b = radius * np.cos(angle), radius * np.sin(angle)
    if axis == "z":
        return np.stack([centre[0] + a, centre[1] + b, along], axis=1)
    return np.stack([centre[0] + a, along, centre[2] + b], axis=1)  # along y


def tank(front=-1.0):
    """A hull with tracks, a narrower superstructure, a round turret and a barrel toward `front` y."""

    hull = box([-2.0, -4.0, 0.0], [2.0, 4.0, 1.6], 40000)
    deck = box([-2.0, -4.0, 1.55], [2.0, 4.0, 1.6], 20000, seed=5)
    upper = box([-1.3, -2.5, 1.6], [1.3, 2.0, 2.4], 15000, seed=2)
    roof = box([-1.3, -2.5, 2.35], [1.3, 2.0, 2.4], 12000, seed=6)
    turret = cylinder([0.0, 0.0], 0.9, 2.4, 3.4, count=12000)
    lid = box([-0.9, -0.9, 3.38], [0.9, 0.9, 3.4], 3000, seed=3)
    barrel = cylinder([0.0, 0.0, 2.9], 0.08, 0.0, 1.5, axis="y", count=800)
    barrel[:, 1] = -0.9 - barrel[:, 1] if front < 0 else 0.9 + barrel[:, 1]
    return np.concatenate([hull, deck, upper, roof, turret, lid, barrel])


class ScriptTests(unittest.TestCase):
    TEXT = '''# a comment { not a block
entity = {
\tname = "X_entity"
\tpdxmesh = "X_mesh"
\tstate = { name = "idle" animation = "idle" }
\tstate = { name = "attack" animation = "attack"
\t\tevent = { time = 0 node="barrel" particle = "p" }
\t\tevent = { time = 0 node="gone" particle = "p" }
\t}
\tstate = { name = "death" animation = "explode" }
\tscale = 0.7
}
'''

    def test_parse_keeps_blocks_and_their_text(self):
        items = sk.parse_script(self.TEXT)
        self.assertEqual(items[0][0], "entity")
        body = items[0][1]
        self.assertEqual(sk.scalar(body, "name"), "X_entity")
        self.assertEqual(sk.scalar(body, "scale"), "0.7")
        start, end = items[0][2]
        self.assertTrue(self.TEXT[start:end].startswith("entity"))
        self.assertTrue(self.TEXT[start:end].rstrip().endswith("}"))

    def test_entity_text_renames_and_keeps_only_what_the_model_has(self):
        text = sk.entity_text(self.TEXT.split("\n", 1)[1], "tank", "tank_mesh", ["barrel"], ["idle", "attack", "death"], 0.7)
        self.assertIn('name = "tank_entity"', text)
        self.assertIn('pdxmesh = "tank_mesh"', text)
        self.assertIn('node="barrel"', text)
        self.assertNotIn('node="gone"', text)
        self.assertNotIn('"explode"', text)  # a state playing an animation the model lacks plays idle
        self.assertEqual(text.count("scale = 0.7"), 1)
        self.assertEqual(text.count("{"), text.count("}"))
        self.assertTrue(sk.parse_script(text))

    def test_scan_definitions_and_entity_scale(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "gfx/entities").mkdir(parents=True)
            (root / "gfx/entities/a.asset").write_text(
                'pdxmesh = { name = "X_mesh" file = "gfx/models/x.mesh" scale = 0.6 animation = { id = "idle" type = "X_idle" } }\n'
                + self.TEXT + 'animation = { name = "X_idle" file = "x_idle.anim" }\n', encoding="utf-8")
            found = sk.scan_definitions(root)
            self.assertEqual(found["pdxmesh"]["X_mesh"]["animations"], {"idle": "X_idle"})
            self.assertIn("X_idle", found["animation"])
            self.assertEqual(sk.entity_scale(found, "gfx/models/x.mesh")["scale"], 0.42)

    def test_mesh_text_is_balanced(self):
        text = sk.pdxmesh_text("t", "gfx/models/t/t.mesh", {"idle": "t_idle_animation"},
                               [{"name": "tShape", "texture_diffuse": "d", "texture_normal": "n", "texture_specular": "s", "shader": "PdxMeshAdvanced"}], 0.6)
        self.assertEqual(text.count("{"), text.count("}"))
        self.assertIn("scale = 0.6", text)


class JobGlbTests(unittest.TestCase):
    def test_a_fetched_model_builds_under_the_name_the_fetch_saves(self):
        sys.path.insert(0, str(PIPELINE / "tripo"))
        import static_model

        with tempfile.TemporaryDirectory() as folder:
            job_path = Path(folder) / "tank.json"
            fetched = Path(folder) / "tank__model.glb"
            fetched.write_bytes(b"glb")
            self.assertEqual(static_model.job_glb(job_path, {"name": "tank"}), fetched.resolve())
            plain = Path(folder) / "tank.glb"
            plain.write_bytes(b"glb")
            self.assertEqual(static_model.job_glb(job_path, {"name": "tank"}), plain.resolve())
            self.assertEqual(static_model.job_glb(job_path, {"name": "tank", "glb": "x.glb"}), (Path(folder) / "x.glb").resolve())


class GeometryTests(unittest.TestCase):
    RULE = {"area_threshold": 0.45, "search_from": 0.47, "cell_share": 0.02, "min_height_share": 0.13}
    BARREL = {"width_threshold": 0.28, "min_length_share": 0.25}

    def test_tank_front_is_where_the_barrel_points(self):
        for front, turns in ((-1.0, 0), (1.0, 2)):
            self.assertEqual(sk.facing_quarter_turns(tank(front), "vehicle", self.RULE), turns)
        sideways = sk.rotate_quarter_turns(tank(-1.0), 1)  # front now toward +x
        turns = sk.facing_quarter_turns(sideways, "vehicle", self.RULE)
        self.assertEqual(turns, 3)
        back = sk.rotate_quarter_turns(sideways, turns)
        self.assertLess(back[:, 1].min(), -2.35)  # the barrel's muzzle is the front again

    def test_turret_cut_skips_the_superstructure_and_the_lid(self):
        cut = sk.turret_cut(tank(), self.RULE)
        self.assertAlmostEqual(cut["cut_z"], 2.4, delta=0.1)

    def test_barrel_cut_is_at_the_turret_face(self):
        cut = sk.barrel_cut(tank(), 2.45, self.BARREL)
        self.assertAlmostEqual(cut["cut_y"], -0.9, delta=0.15)
        self.assertAlmostEqual(cut["muzzle"][1], -2.4, delta=0.05)
        self.assertAlmostEqual(cut["pivot"][2], 2.9, delta=0.1)

    def test_no_barrel_is_an_error(self):
        points = tank()
        points = points[~((points[:, 1] < -0.95) & (points[:, 2] > 2.6))]
        with self.assertRaises(ValueError):
            sk.barrel_cut(points, 2.45, self.BARREL)

    def plane(self):
        fuselage = cylinder([0.0, 0.0, 2.0], 0.8, -5.0, 5.0, axis="y", count=6000)
        wing = box([-7.0, -2.5, 1.8], [7.0, -0.5, 2.0], 6000)
        tail = box([-2.5, 4.0, 1.9], [2.5, 4.8, 2.0], 1500, seed=4)
        fin = box([-0.05, 4.0, 2.0], [0.05, 4.8, 3.6], 800, seed=5)
        blades = box([-1.6, -5.4, 1.85], [1.6, -5.3, 2.15], 1500, seed=6)
        spinner = cylinder([0.0, 0.0, 2.0], 0.3, -5.5, -5.0, axis="y", count=500, seed=7)
        return np.concatenate([fuselage, wing, tail, fin, blades, spinner])

    def test_plane_nose_is_the_end_nearer_the_wing(self):
        plane = self.plane()
        self.assertEqual(sk.facing_quarter_turns(plane, "plane"), 0)
        self.assertEqual(sk.facing_quarter_turns(sk.rotate_quarter_turns(plane, 2), "plane"), 2)

    def test_propeller_cut_keeps_the_cowling(self):
        cut = sk.propeller_cut(self.plane(), {"search_share": 0.2, "width_threshold": 0.6})
        self.assertGreater(cut["cut_y"], -5.3)
        self.assertLess(cut["cut_y"], -4.6)
        self.assertAlmostEqual(cut["hub"][0], 0.0, delta=0.05)
        self.assertAlmostEqual(cut["hub"][2], 2.0, delta=0.1)

    def test_a_plane_with_no_blade_disc_at_the_nose_has_no_propeller_part(self):
        # a twin-engined plane carries its propellers on the wings and a glazed nose has none: the cut answers None, not an error
        fuselage = cylinder([0.0, 0.0, 2.0], 0.8, -5.0, 5.0, axis="y", count=6000)
        wing = box([-7.0, -2.5, 1.8], [7.0, -0.5, 2.0], 6000)
        plane = np.concatenate([fuselage, wing])
        rule = {"search_share": 0.2, "width_threshold": 0.6}
        self.assertIsNone(sk.try_propeller_cut(plane, rule))
        self.assertIsNotNone(sk.try_propeller_cut(self.plane(), rule))

    def test_waterline_is_where_the_hull_reaches_its_beam(self):
        rng = np.random.default_rng(3)
        z = rng.random(20000) * 2.0
        half = np.where(z < 0.5, 0.2 + 0.6 * z / 0.5, 0.8)  # a hull that curves in below z = 0.5
        y = rng.random(20000) * 10 - 5
        side = np.where(rng.random(20000) < 0.5, -1, 1)
        hull = np.stack([side * half, y, z], axis=1)
        self.assertAlmostEqual(sk.waterline_height(hull, 0.95), 0.47, delta=0.05)

    def test_a_round_hull_is_not_sunk_by_the_beam_rule(self):
        # A cog is widest at its rail, so the beam rule puts the waterline at the rail and sank the whole hull (the cog's mast and sail
        # stood in the sea). The keel goes no deeper than vanilla's draft, and the hull above it stays.
        rng = np.random.default_rng(5)
        n = 20000
        z = rng.random(n) * 1.0
        half = 0.2 + 0.8 * z  # round bottom, widest at the rail z = 1
        y = (rng.random(n) * 2 - 1) * 4.0
        side = np.where(rng.random(n) < 0.5, -1, 1)
        hull = np.stack([side * half, y, z], axis=1)
        mast = np.stack([np.zeros(500), np.zeros(500), 1.0 + rng.random(500) * 1.5], axis=1)
        points = np.concatenate([hull, mast])
        contract = {"size": {"source": 8.0, "centre_share": [0.0, 0.0, 0.1], "ground_share": 0.0}, "rules": {},
                    "waterline": {"width_share": 0.95, "draft_share": 0.0362}}
        self.assertGreater(sk.waterline_height(points, 0.95), 0.9 * 1.0 * 1.0)  # the beam rule alone sits at the rail
        scale, offset = sk.placement(points, "ship", contract)
        placed = points * scale + offset
        draft = 0.0362 * 8.0
        self.assertAlmostEqual(float(placed[:, 2].min()), -draft, places=6)  # keel at the draft, nothing to cut
        hull_height = float(np.ptp(hull[:, 2])) * scale
        self.assertGreater(float(placed[:n, 2].max()), 0.6 * hull_height)  # most of the hull stands above the water (the beam rule left none)

    def test_placement_gives_vanilla_size_and_ground(self):
        contract = {"size": {"source": 8.0, "centre_share": [0.0, 0.0, 0.2], "ground_share": 0.0}, "rules": {}}
        scale, offset = sk.placement(tank(), "vehicle", contract)
        placed = tank() * scale + offset
        # a tank is sized on the area the map camera sees
        self.assertAlmostEqual(sk.main_measure(placed, "vehicle"), 8.0, places=3)
        self.assertAlmostEqual(float(placed[:, 2].min()), 0.0, places=6)

    def test_a_taller_tank_is_drawn_smaller(self):
        squat, tall = tank(), tank()
        tall[:, 2] *= 1.5
        self.assertLess(sk.main_measure(squat, "vehicle"), sk.main_measure(tall, "vehicle"))
        self.assertAlmostEqual(sk.main_measure(squat, "ship"), sk.main_measure(tall, "ship"))  # a ship is sized on length alone

    def test_a_tall_short_tank_balances_height_and_footprint_against_vanilla(self):
        contract = {"size": {"span_bound": {"height_share": 0.52, "footprint_share": 0.87, "margin": 0.05}}}
        bound = sk.span_bound(contract)
        points = np.array([[0.0, 0.0, 0.0], [3.7, 5.9, 3.7]])
        measure = sk.main_measure(points, "vehicle", None, bound)
        wide = np.array([[-3.0, -3.0, 0.0], [3.0, 3.0, 0.5]])  # a broad flat one is still held to the footprint bound
        self.assertAlmostEqual(sk.main_measure(wide, "vehicle", None, bound), 6.0 / bound["footprint"], places=6)
        height_ratio = 3.7 / (0.52 * measure)
        footprint_ratio = float(np.sqrt(3.7 * 5.9)) / (0.87 * measure)
        # the height alone would hold it to 1.05 and its footprint to 0.8: the balance is as far over in height as under in footprint
        self.assertGreater(height_ratio, 1.05)
        self.assertAlmostEqual(height_ratio - 1.0, 1.0 - footprint_ratio, places=6)
        old = max(3.7 / bound["height"], float(np.sqrt(3.7 * 5.9)) / bound["footprint"])
        self.assertLess(measure, old)  # larger than the height bound alone gives
        # a model within the bounds is sized on what the camera sees, as before
        flat = np.array([[0.0, 0.0, 0.0], [3.0, 6.0, 2.5]])
        seen = sk.main_measure(flat, "vehicle")
        self.assertAlmostEqual(sk.main_measure(flat, "vehicle", None, bound), seen, places=6)

    def test_landing_clears_the_hull_the_short_way(self):
        hull = box([-2.0, -4.0, 0.0], [2.0, 4.0, 2.0])
        against_side = box([1.5, -0.5, 0.0], [3.0, 0.5, 1.0])
        shift = sk.landing_shift(against_side, hull)
        clearance = sk.LANDING_CLEARANCE_SHARE * 1.5  # a tenth of the part's own plan size
        self.assertAlmostEqual(shift[0], 0.5 + clearance, places=6)  # off the side and clear of it, not 7 m off the end
        self.assertEqual(shift[1], 0.0)
        clear = box([2.5, -0.5, 0.0], [3.5, 0.5, 1.0])
        self.assertFalse(sk.landing_shift(clear, hull).any())
        moved = against_side + shift
        self.assertFalse(sk.landing_shift(moved + [1e-6, 0, 0], hull).any())

    def test_a_landed_turret_sits_on_its_base(self):
        flipped = np.eye(4)
        flipped[:3, :3] = sk.quaternion_matrix(sk.axis_quaternion([1, 0, 0], 172.9))
        settle = sk.upright_turn(flipped)
        up = settle @ flipped[:3, :3] @ np.array([0.0, 0.0, 1.0])
        self.assertAlmostEqual(float(up[2]), 1.0, places=6)
        self.assertTrue(np.allclose(sk.upright_turn(np.eye(4)), np.eye(3)))

    def test_tall_landmarks_and_the_map_camera_measure(self):
        base = box([-16.0, -16.0, 0.0], [16.0, 16.0, 0.5], 8000)
        obelisk = box([-1.5, -1.5, 0.5], [1.5, 1.5, 29.0], 8000, seed=3)
        palace = box([-15.0, -10.0, 0.0], [15.0, 10.0, 8.0], 8000, seed=4)
        self.assertTrue(sk.tall_and_thin(np.vstack([base, obelisk])))
        self.assertFalse(sk.tall_and_thin(palace))
        self.assertAlmostEqual(sk.main_measure(np.vstack([base, obelisk]), "landmark"), 29.0, delta=0.1)
        self.assertAlmostEqual(sk.main_measure(palace, "landmark"), 30.0, delta=0.1)
        long_low, short_tall = box([-1, -4, 0], [1, 4, 1], 4000), box([-1, -3, 0], [1, 3, 2], 4000)
        # the camera sees length x (width sin 55 + height cos 55)
        self.assertAlmostEqual(sk.main_measure(long_low, "vehicle") ** 2, 8 * (2 * np.sin(np.radians(55)) + np.cos(np.radians(55))), delta=0.05)
        self.assertGreater(sk.main_measure(short_tall, "vehicle"), 0)

    def test_a_tall_landmark_on_a_wide_base_is_sized_on_the_base(self):
        contract = {"size": {"source": 30.0, "centre_share": [0.0, 0.0, 0.0], "ground_share": 0.0, "tall_base": {"max_share": 0.9}}}
        share = sk.tall_base_share(contract)
        self.assertAlmostEqual(share, 0.9)
        self.assertIsNone(sk.tall_base_share({"size": {}}))
        plaza = box([-16.0, -16.0, 0.0], [16.0, 16.0, 0.5], 8000)
        wide = np.vstack([plaza, box([-1.5, -1.5, 0.5], [1.5, 1.5, 29.0], 8000, seed=3)])
        slim = np.vstack([box([-8.0, -8.0, 0.0], [8.0, 8.0, 0.5], 8000), box([-1.5, -1.5, 0.5], [1.5, 1.5, 29.0], 8000, seed=3)])
        self.assertTrue(sk.tall_and_thin(wide) and sk.tall_and_thin(slim))
        # a base within the bound keeps the height measure, a wider one is sized on its base
        self.assertAlmostEqual(sk.main_measure(slim, "landmark", share), 29.0, delta=0.1)
        self.assertAlmostEqual(sk.main_measure(wide, "landmark", share), 32.0 / 0.9, delta=0.1)
        scale, offset = sk.placement(wide, "landmark", contract)
        placed = wide * scale + offset
        base = float(max(np.ptp(placed[:, 0]), np.ptp(placed[:, 1])))
        self.assertAlmostEqual(base, 0.9 * 30.0, delta=0.05)
        self.assertLess(float(np.ptp(placed[:, 2])), 30.0)
        # the check agrees: the placed model is not flagged, the unplaced one is
        self.assertAlmostEqual(sk.main_measure(placed, "landmark", share), 30.0, delta=0.05)
        self.assertGreater(abs(sk.main_measure(wide, "landmark", share) - 30.0), 0.02 * 30.0)
        # without a bound the old rule holds, and a palace is never bounded
        self.assertAlmostEqual(sk.main_measure(wide, "landmark"), 29.0, delta=0.1)
        palace = box([-15.0, -10.0, 0.0], [15.0, 10.0, 8.0], 8000, seed=4)
        self.assertAlmostEqual(sk.main_measure(palace, "landmark", share), 30.0, delta=0.1)

    @unittest.skipUnless((GAME / "gfx/models/buildings/landmarks").is_dir(), "the game is not installed here")
    def test_the_contract_bound_is_the_widest_vanilla_tall_base(self):
        contract = sk.kind_contract("landmark")
        tall_base = contract["size"]["tall_base"]
        self.assertEqual(max(m["share"] for m in tall_base["models"]), tall_base["max_share"])
        for row in tall_base["models"]:
            mesh = pdx_deform.load_mesh(GAME / row["rel"])
            points = np.array([sk.to_blender(p) for p in mesh.positions[~mesh.collision]])
            self.assertTrue(sk.tall_and_thin(points))
            self.assertAlmostEqual(sk.main_measure(points, "landmark", tall_base["max_share"]), float(np.ptp(points[:, 2])), places=3)

    def test_a_building_is_sized_on_what_the_map_camera_sees(self):
        low_wide, tall = box([-3, -2, 0], [3, 2, 2], 4000), box([-3, -2, 0], [3, 2, 6], 4000, seed=2)
        seen = 6 * (4 * np.sin(np.radians(55)) + 2 * np.cos(np.radians(55)))
        self.assertAlmostEqual(sk.main_measure(low_wide, "building") ** 2, seen, delta=0.05)
        # the same footprint with tall chimneys is drawn smaller, so it does not read bulkier than vanilla's
        self.assertGreater(sk.main_measure(tall, "building"), sk.main_measure(low_wide, "building"))

    def test_flight_progress_and_ground_lift(self):
        path = np.array([[0, 0, 0], [0, 0, 2], [1, 0, 3], [2, 0, 0]], dtype=float)
        progress = sk.flight_progress(path)
        self.assertEqual(progress[0], 0.0)
        self.assertEqual(progress[-1], 1.0)
        self.assertTrue((progress >= 0).all() and (progress <= 1).all())
        self.assertEqual(list(sk.ground_lift([0.1, -0.2, 0.0])), [0.0, 0.2, 0.0])


def box_mesh(low, high):
    """An 8-vertex closed box: (points, triangles)."""

    (x0, y0, z0), (x1, y1, z1) = low, high
    points = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0], [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], dtype=float)
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return points, np.array(faces)


def disc_mesh(centre, radius, thickness, sides=16):
    """A closed wheel facing x: (points, triangles)."""

    angles = np.linspace(0, 2 * np.pi, sides, endpoint=False)
    ring = np.stack([np.zeros(sides), radius * np.cos(angles), radius * np.sin(angles)], axis=1)
    outer = ring + np.array(centre) + [thickness / 2, 0, 0]
    inner = ring + np.array(centre) - [thickness / 2, 0, 0]
    points = np.vstack([outer, inner, [np.array(centre) + [thickness / 2, 0, 0]], [np.array(centre) - [thickness / 2, 0, 0]]])
    faces = []
    for k in range(sides):
        n = (k + 1) % sides
        faces += [(k, n, sides + n), (k, sides + n, sides + k), (2 * sides, n, k), (2 * sides + 1, sides + k, sides + n)]
    return points, np.array(faces)


def loop_mesh(x0, width, length, height, thick, segments=16):
    """A track run seen from the side as a closed band round a stadium (from y = -length/2, z = 0), extruded across x."""

    radius = height / 2
    outline = [(-length / 2 + radius + radius * np.cos(a), radius + radius * np.sin(a)) for a in np.linspace(np.pi / 2, 1.5 * np.pi, segments)]
    outline += [(length / 2 - radius + radius * np.cos(a), radius + radius * np.sin(a)) for a in np.linspace(-np.pi / 2, np.pi / 2, segments)]
    outer = np.array(outline)
    inner = np.array([0.0, radius]) + (outer - [0.0, radius]) * (1 - thick / radius)
    n = len(outer)
    points = np.array([[x, y, z] for x in (x0, x0 + width) for ring in (outer, inner) for y, z in ring])
    faces = []
    for k in range(n):
        j = (k + 1) % n
        for side in (0, 2 * n):
            faces += [(side + k, side + j, side + n + j), (side + k, side + n + j, side + n + k)]
        for ring in (0, n):
            faces += [(ring + k, 2 * n + ring + k, 2 * n + ring + j), (ring + k, 2 * n + ring + j, ring + j)]
    return points, np.array(faces)


def assemble(parts):
    points, triangles, offset = [], [], 0
    for p, t in parts:
        points.append(p)
        triangles.append(t + offset)
        offset += len(p)
    return np.vstack(points), np.vstack(triangles)


class RunningGearTests(unittest.TestCase):
    RULE = {"x_share": 0.5, "diameter_share": [0.03, 0.28], "round_ratio": 1.67, "track_length_share": 0.5, "top_margin_share": 0.02}

    def test_wheels_and_tracks_of_a_tank_in_pieces(self):
        parts = [box_mesh([-1.5, -4.0, 0.6], [1.5, 4.0, 2.5])]  # hull
        for side in (-1, 1):
            parts.append(loop_mesh(side * 2.0 - 0.3, 0.6, 8.0, 1.4, 0.1))  # a track run: a loop round the wheels
            for y in (-2.4, -0.8, 0.8, 2.4):
                parts.append(disc_mesh([side * 1.8, y, 0.5], 0.45, 0.25))  # road wheels inside the track loop
        parts.append(disc_mesh([1.9, 0.0, 3.0], 0.2, 0.1))  # a round fitting high on the hull: not a wheel
        points, triangles = assemble(parts)
        gear = sk.running_gear(points, triangles, self.RULE)
        self.assertEqual(len(gear["wheels"]), 8)
        for wheel in gear["wheels"]:
            self.assertAlmostEqual(wheel["radius"], 0.45, delta=0.02)
            self.assertAlmostEqual(wheel["centre"][2], 0.5, delta=0.02)
        self.assertEqual(len(gear["tracks"]), 2 * 4 * 32)  # both loops, 4 rings of 32 vertices each
        self.assertEqual([round(w["centre"][1], 1) for w in gear["wheels"][:2]], [-2.4, -2.4])  # front first, left then right

    def test_a_coarse_piece_does_not_spin(self):
        round_wheel = disc_mesh([1.8, 0.0, 0.5], 0.45, 0.25, sides=16)[0]
        diamond = disc_mesh([1.8, 0.0, 0.5], 0.45, 0.25, sides=4)[0]
        self.assertEqual(sk.rim_coverage(round_wheel, np.array([1.8, 0.0, 0.5])), 1.0)
        self.assertLessEqual(sk.rim_coverage(diamond, np.array([1.8, 0.0, 0.5])), 0.34)

    def test_an_arm_is_not_round_about_its_axle(self):
        wheel = disc_mesh([1.8, 0.0, 0.5], 0.45, 0.25, sides=16)[0]
        self.assertLess(sk.half_turn_mismatch(wheel, np.array([1.8, 0.0, 0.5]), 0.45), 0.01)
        arm = np.array([[1.8, -0.4, 0.2], [1.8, 0.0, 0.5], [1.8, 0.4, 0.6], [1.8, 0.1, 0.9], [1.8, -0.3, 0.7]])
        self.assertGreater(sk.half_turn_mismatch(arm, np.array([1.8, 0.0, 0.55]), 0.45), 0.2)

    def test_a_tank_in_one_piece_has_no_wheels(self):
        points, triangles = box_mesh([-2.0, -4.0, 0.0], [2.0, 4.0, 2.5])
        gear = sk.running_gear(points, triangles, self.RULE)
        self.assertEqual(gear["wheels"], [])


class ClipTests(unittest.TestCase):
    def test_resample_keeps_seconds_or_the_count_asked(self):
        q = np.array([sk.axis_quaternion([0, 0, 1], a) for a in np.linspace(0, 90, 16)])
        motion = {"b": {"q": q, "d": np.zeros((16, 3))}}
        out, frames = sk.resample(motion, 15.0)
        self.assertEqual(frames, 31)
        self.assertAlmostEqual(sk.rotation_angle(out["b"]["q"][-1]), 90.0, places=3)
        self.assertAlmostEqual(sk.rotation_angle(out["b"]["q"][15]), 45.0, places=1)
        _out, frames = sk.resample(motion, 15.0, count=21)
        self.assertEqual(frames, 21)

    def test_spin_closes_whole_turns(self):
        frames = sk.spin_frames(1.85, 36.0)
        self.assertEqual(((frames - 1) * 36.0) % 360.0, 0.0)

    def test_local_motion_turns_about_the_bone(self):
        # two bones: root at the origin, turret at (0, 1, 0) in PDX (y up), turning 90 degrees about up
        inverse = np.stack([np.eye(4), np.eye(4)])
        inverse[1, :3, 3] = [0.0, -1.0, 0.0]
        mesh = pdx_deform.SkinnedMesh(positions=np.zeros((3, 3)), triangles=np.array([[0, 1, 2]]), joints=np.zeros((3, 4), dtype=np.int64),
                                      weights=np.tile([1.0, 0, 0, 0], (3, 1)), bones=["root", "turret"], parents=[-1, 0], inverse_bind=inverse)
        half = math.sin(math.radians(45))
        channels = {
            "root": {"t": np.zeros((2, 3)), "q": np.tile([0.0, 0.0, 0.0, 1.0], (2, 1)), "s": np.ones(2)},
            "turret": {"t": np.tile([0.0, 1.0, 0.0], (2, 1)), "q": np.array([[0.0, 0.0, 0.0, 1.0], [0.0, half, 0.0, half]]), "s": np.ones(2)},
        }
        motion = sk.local_motion(mesh, pdx_deform.Animation(fps=30.0, frames=2, channels=channels))
        self.assertAlmostEqual(sk.rotation_angle(motion["turret"]["q"][1]), 90.0, places=3)
        self.assertLess(float(np.abs(motion["turret"]["d"]).max()), 1e-9)  # a turn about its own pivot moves it nowhere
        axis = motion["turret"]["q"][1][1:]
        self.assertAlmostEqual(abs(axis[2]) / np.linalg.norm(axis), 1.0, places=6)  # PDX up is Blender z


class TrackTests(unittest.TestCase):
    def test_track_uvs_run_across_and_along_the_hull(self):
        left = box([-2.0, -4.0, 0.0], [-1.4, 4.0, 1.0], 3000)
        right = box([1.4, -4.0, 0.0], [2.0, 4.0, 1.0], 3000, seed=3)
        points = np.concatenate([left, right])
        uv = sk.track_uvs(points, 0.75, 1.0)
        self.assertAlmostEqual(float(uv[:, 0].min()), 0.03, places=6)  # u spans the run's width, as vanilla's 0.03 to 0.97
        self.assertAlmostEqual(float(uv[:, 0].max()), 0.97, places=6)
        mirrored = np.abs(points[:, 0])
        order = np.argsort(mirrored)
        self.assertTrue(np.all(np.diff(uv[order, 0]) >= -1e-9))  # both runs map their outer edge to the same u
        slope = np.polyfit(points[:, 1], uv[:, 1], 1)[0]
        self.assertAlmostEqual(float(slope), 0.75, places=6)  # v grows along the hull at the asked density
        self.assertAlmostEqual(float(uv[:, 1].min()), 0.0, places=6)
        backwards = sk.track_uvs(points, 0.75, -1.0)
        self.assertAlmostEqual(float(np.polyfit(points[:, 1], backwards[:, 1], 1)[0]), -0.75, places=6)

    def test_tread_images_are_the_asked_size_and_tangent_space(self):
        images = sk.tread_images(np.array([90.0, 85.0, 70.0]), 5, (64, 32))
        self.assertEqual(set(images), {"diffuse", "normal", "specular"})
        for role, array in images.items():
            self.assertEqual(array.shape, (32, 64, 4), role)
            self.assertEqual(array.dtype, np.uint8, role)
        self.assertEqual(int(images["normal"][..., 2].max()), 0)  # PDX normal maps keep x in green and y in alpha
        rows = images["diffuse"][..., :3].astype(float).mean(axis=(1, 2))
        self.assertEqual(sk.tread_links(rows), 5)  # as many links a tile as asked, counted as calibration counts vanilla's
        self.assertLess(abs(float(np.median(images["diffuse"][..., :3].reshape(-1, 3), axis=0)[0]) - 90.0), 40.0)

    def test_tread_links_count_the_gaps_round_the_tile(self):
        self.assertEqual(sk.tread_links([71, 119, 116, 96, 99, 89, 61, 92, 117, 100, 95, 107, 64, 73, 109, 99, 90, 106, 68, 50,
                                         106, 112, 93, 108, 102, 70, 88, 117, 101, 96, 114, 78]), 5)  # vanilla's tank_threads_01 rows
        self.assertEqual(sk.tread_links([50, 100, 100, 100, 50, 100, 100, 50]), 2)  # a gap across the seam counts once
        self.assertEqual(sk.tread_links([90] * 8), 1)

    def test_the_vehicle_contract_carries_vanillas_track_rule(self):
        rule = sk.kind_contract("vehicle")["rules"]["tracks"]
        self.assertEqual(rule["shader"], "PdxMeshAdvancedAnim")
        self.assertGreater(rule["v_per_measure"], 0)
        self.assertIn(rule["v_sign"], (1.0, -1.0))
        self.assertGreater(rule["links"], 0)
        self.assertGreater(rule["texture_anim_speed"], 0)

    def test_clipped_hull_fittings_stay_on_the_hull(self):
        shell = np.linspace(3.08, 4.24, 50)  # the turret, from its cut to its roof
        fender = np.array([3.08, 3.09, 3.1])  # a fender corner the cut clipped 2 cm under its top
        hatch = np.array([4.2, 4.3])  # a hatch on the roof
        mantlet = np.linspace(3.2, 4.0, 10)  # in front, at the turret's height
        self.assertEqual(sk.cut_slivers([shell, fender, hatch, mantlet], 3.08, 4.3), [1])

    def test_a_landed_part_is_judged_by_tilt_and_gap(self):
        points = np.array([sk.to_blender(p) for p in box([-1, -1, 0], [1, 1, 0.5], 500)])  # PDX space via the swap
        flat = np.eye(4)
        tilt, lowest = sk.landed_pose(flat, points)
        self.assertAlmostEqual(tilt, 0.0, places=6)
        self.assertAlmostEqual(lowest, 0.0, places=6)
        lifted = np.eye(4)
        lifted[1, 3] = 1.44  # PDX y is up: the turret the review saw floating
        self.assertAlmostEqual(sk.landed_pose(lifted, points)[1], 1.44, places=6)
        tipped = np.eye(4)
        tipped[:3, :3] = sk.SWAP @ sk.quaternion_matrix(sk.axis_quaternion([1, 0, 0], 30.0))[:3, :3] @ sk.SWAP
        self.assertAlmostEqual(sk.landed_pose(tipped, points)[0], 30.0, places=4)


class ContractTests(unittest.TestCase):
    def test_every_kind_has_a_measured_contract(self):
        kinds = sk.load_kinds()
        self.assertEqual(set(kinds), set(sk.KINDS))
        for kind, contract in kinds.items():
            self.assertTrue(contract["references"], kind)
            self.assertGreater(contract["size"]["source"], 0, kind)
            self.assertGreater(contract["triangle_budget"]["value"], 0, kind)
            self.assertTrue(contract["entity"]["reference"], kind)
            if contract["skeleton"]["bones"]:
                self.assertEqual(contract["skeleton"]["bones"][0]["name"], "root", kind)
        self.assertEqual(set(kinds["vehicle"]["clips"]), {"idle", "move", "attack", "death"})
        self.assertEqual(set(kinds["ship"]["clips"]), {"idle", "death"})  # what vanilla's two-bone ships play
        self.assertEqual(kinds["ship"]["role_aliases"], {"defend": "idle", "attack": "idle"})
        self.assertTrue(kinds["building"]["collision"] and kinds["landmark"]["collision"])
        self.assertLess(kinds["plane"]["spin"]["degrees_per_frame"], 45.0)

    @unittest.skipUnless((GAME / "gfx/models/units/tanks").is_dir(), "the game is not installed here")
    def test_turret_rule_matches_vanilla_skinning(self):
        """The turret rule, run on vanilla's light tanks, puts nine in ten of their surface where their own skin does."""

        import calibrate_static_kinds as calibrate

        rule = sk.load_kinds()["vehicle"]["rules"]["turret"]
        for rel in rule["validation"]:  # the light tanks whose skin has a turret and a hull to compare with
            mesh = pdx_deform.load_mesh(GAME / rel)
            points, labels = calibrate.labelled_samples(mesh)
            cut = sk.turret_cut(points, rule)["cut_z"]
            upper = np.isin(labels, ["turret", "barrel_base", "barrel_tip"])
            judged = upper | (labels == "chassie")
            self.assertGreater(float(((points[:, 2] >= cut) == upper)[judged].mean()), 0.9, rel)

    @unittest.skipUnless((GAME / "gfx/models/units/tanks").is_dir(), "the game is not installed here")
    def test_role_clips_from_vanilla(self):
        sys.path.insert(0, str(PIPELINE / "tripo"))
        import static_model

        tank, barrel = static_model.clip_motion(GAME, sk.kind_contract("vehicle"))
        self.assertEqual(set(tank), {"idle", "move", "attack", "death"})
        spin = tank["move"]["wheel_spin"]["degrees"]
        self.assertLess(min(spin[-1] % 360.0, 360.0 - spin[-1] % 360.0), 12.0)  # the wheels close whole turns over the loop
        self.assertIsNone(tank["idle"]["wheel_spin"])
        self.assertGreater(barrel, 0)
        self.assertNotIn("turret", tank["attack"]["extras"])  # vanilla's attack never turns the turret for the shot
        plane, _ = static_model.clip_motion(GAME, sk.kind_contract("plane"))
        spin = plane["idle"]["extras"]["propeller"][0]["degrees_per_frame"]
        self.assertEqual(((plane["idle"]["frames"] - 1) * spin) % 360.0, 0.0)  # the loop closes a whole turn
        ship, _ = static_model.clip_motion(GAME, sk.kind_contract("ship"))
        self.assertIn("ship", ship["death"]["bones"])
        self.assertNotIn("attack", ship)

    @unittest.skipUnless((GAME / "gfx/entities").is_dir(), "the game is not installed here")
    def test_every_kind_gets_a_parsable_entity_from_vanilla(self):
        definitions = sk.scan_definitions(GAME, ("gfx/entities",))
        for kind, contract in sk.load_kinds().items():
            reference = definitions["entity"][contract["entity"]["reference"]]["text"]
            nodes = [loc["name"] for loc in contract["locators"]] + [bone["name"] for bone in contract["skeleton"]["bones"]]
            text = sk.entity_text(reference, "x", "x_mesh", nodes, list(contract["clips"]), contract["entity"]["entity_scale"])
            items = sk.parse_script(text)
            self.assertEqual(items[0][0], "entity", kind)
            self.assertEqual(sk.scalar(items[0][1], "name"), "x_entity", kind)
            self.assertEqual(text.count("{"), text.count("}"), kind)
            for name, value, _span in items[0][1]:
                if name == "state":
                    played = sk.scalar(value, "animation")
                    self.assertTrue(played is None or played in contract["clips"], (kind, played))

    def test_wheel_rule_finds_every_vanilla_wheel(self):
        """The wheel rule, run on vanilla's light tanks, finds every vertex their wheel bones carry."""

        for rel, row in sk.load_kinds()["vehicle"]["rules"]["wheels"]["validation"].items():
            self.assertGreaterEqual(row["recall"], 0.99, rel)
            self.assertGreaterEqual(row["wheels"], 4, rel)

    @unittest.skipUnless((GAME / "gfx/models/units/tanks").is_dir(), "the game is not installed here")
    def test_kind_rules_fire_on_an_unscaled_vanilla_tank(self):
        findings = sk.kind_findings(GAME / "gfx/models/units/tanks/GER_tank_light.mesh", sk.kind_contract("vehicle"))
        rules = {rule for rule, _severity, _message in findings}
        self.assertIn("STATIC-SIZE", rules)  # vanilla's own mesh is 0.77 of the size the reference entity scale needs
        self.assertNotIn("STATIC-BONES", rules)
        self.assertNotIn("STATIC-COLLISION", rules)
        self.assertNotIn("STATIC-SHADER", rules)  # its track runs use vanilla's scrolling shader, which the contract allows



def plate_mesh(low, high, cells=4):
    """A flat open sheet in the plane z = low[2], `cells` by `cells` squares: (points, triangles)."""

    xs = np.linspace(low[0], high[0], cells + 1)
    ys = np.linspace(low[1], high[1], cells + 1)
    points = np.array([[x, y, low[2]] for y in ys for x in xs])
    faces = []
    for j in range(cells):
        for i in range(cells):
            a = j * (cells + 1) + i
            faces += [(a, a + 1, a + cells + 2), (a, a + cells + 2, a + cells + 1)]
    return points, np.array(faces)


def tube_mesh(start, end, radius, sides=8):
    """A closed thin tube (a barrel or an antenna) from `start` to `end` along y: (points, triangles)."""

    angles = np.linspace(0, 2 * np.pi, sides, endpoint=False)
    ring = np.stack([radius * np.cos(angles), np.zeros(sides), radius * np.sin(angles)], axis=1)
    points = np.vstack([ring + start, ring + end, [start], [end]])
    faces = []
    for k in range(sides):
        n = (k + 1) % sides
        faces += [(k, n, sides + n), (k, sides + n, sides + k), (2 * sides, n, k), (2 * sides + 1, sides + k, sides + n)]
    return points, np.array(faces)


def rope_mesh(path, radius=0.012):
    """A three-sided rope tube along the points of `path`, its rings shared from segment to segment: (points, triangles)."""

    path = np.asarray(path, dtype=float)
    points, faces = [], []
    for k, centre in enumerate(path):
        along = path[min(k + 1, len(path) - 1)] - path[max(k - 1, 0)]
        side = np.cross(along, [0.0, 0.0, 1.0] if abs(along[2]) < 0.9 * np.linalg.norm(along) else [0.0, 1.0, 0.0])
        side /= np.linalg.norm(side)
        up = np.cross(along, side) / np.linalg.norm(along)
        points += [centre + radius * (math.cos(a) * side + math.sin(a) * up) for a in (0.0, 2.0944, 4.1888)]
    for k in range(len(path) - 1):
        for i in range(3):
            a, b = 3 * k + i, 3 * k + (i + 1) % 3
            faces += [(a, b, b + 3), (a, b + 3, a + 3)]
    return np.array(points), np.array(faces)


def wedge_flake(origin, size=0.04, thickness=0.005):
    """A small open wedge of four triangles (a Smart Mesh fender gusset): two side plates and the sloped strip."""

    o = np.asarray(origin, dtype=float)
    points = np.array([o, o + [0, size, 0], o + [0, 0, size], o + [thickness, 0, 0], o + [thickness, size, 0], o + [thickness, 0, size]])
    return points, np.array([(0, 1, 2), (3, 5, 4), (1, 4, 5), (1, 5, 2)])


class SurfaceCleanupTests(unittest.TestCase):
    def test_a_needle_sticking_out_of_an_open_edge_is_found_and_a_barrel_is_not(self):
        plate, plate_t = plate_mesh([0, 0, 0], [1, 1, 0])
        # a needle hanging off the plate's edge: its base is the plate's edge between two of its vertices, its tip far out
        tip = np.array([[0.01, 0.0, 0.0], [0.0, -0.6, 0.3]])
        needle = (np.vstack([plate, tip]), np.vstack([plate_t, [(len(plate), 0, len(plate) + 1)]]))
        self.assertEqual(sk.needle_triangles(*needle, size=1.0), [len(plate_t)])
        barrel = assemble([(plate, plate_t), tube_mesh(np.array([0.5, 0.5, 0.2]), np.array([0.5, 2.5, 0.2]), 0.02)])
        self.assertEqual(sk.needle_triangles(*barrel, size=2.5), [])  # a closed thin tube has no open edge
        # a long thin triangle lying in the surface beside its neighbours (a fan into a seam) is no needle either
        flat_tip = np.array([[0.01, 0.0, 0.0], [0.0, 0.6, 0.0]])
        seam = (np.vstack([plate, flat_tip]), np.vstack([plate_t, [(len(plate), 0, len(plate) + 1)]]))
        self.assertEqual(sk.needle_triangles(*seam, size=1.0), [])

    def test_tiny_open_flakes_are_found_and_closed_or_large_pieces_are_not(self):
        hull = box_mesh([0, 0, 0], [1, 0.6, 0.4])
        flake = wedge_flake([0.3, 0.6, 0.4])
        small_closed = box_mesh([0.1, 0.1, 0.4], [0.13, 0.13, 0.43])
        plate = plate_mesh([0, 0, 0.5], [0.5, 0.5, 0.5])
        points, triangles = assemble([hull, flake, small_closed, plate])
        flakes = sk.loose_flakes(points, triangles, 1.0)
        self.assertEqual(len(flakes), 1)
        self.assertEqual(sorted(flakes[0].tolist()), [12, 13, 14, 15])  # the wedge's four triangles, nothing else

    def test_flat_cards_get_a_thickness_bounded_by_their_neighbours(self):
        disc, disc_t = disc_mesh([0.0, 0.0, 0.0], 0.15, 0.0, sides=16)
        # an open card: the fan of one face of a zero-thickness disc
        card = (disc, disc_t[[k for k in range(len(disc_t)) if k % 4 == 2]])
        hull = box_mesh([0.2, -0.5, -0.2], [0.9, 0.5, 0.3])
        points, triangles = assemble([card, hull])
        cards = sk.flat_cards(points, triangles, 1.0)
        self.assertEqual(len(cards), 1)
        self.assertAlmostEqual(abs(float(cards[0]["normal"][0])), 1.0, places=6)
        self.assertAlmostEqual(sk.card_thickness(cards[0], points, triangles, 1.0), sk.CARD_THICKNESS_SHARE, places=9)
        # a closed plate 3 mm in front of it bounds it: each side grows into at most CARD_GAP_USE of the gap
        wall = box_mesh([0.003, -0.2, -0.2], [0.03, 0.2, 0.2])
        points, triangles = assemble([card, hull, wall])
        thickness = sk.card_thickness(sk.flat_cards(points, triangles, 1.0)[0], points, triangles, 1.0)
        self.assertAlmostEqual(thickness, 2 * sk.CARD_GAP_USE * 0.003, places=6)
        # a belt passing through the card does not bound it (it touches it already)
        belt = box_mesh([-0.003, -0.2, 0.1], [0.003, 0.2, 0.12])
        points, triangles = assemble([card, hull, belt])
        self.assertAlmostEqual(sk.card_thickness(sk.flat_cards(points, triangles, 1.0)[0], points, triangles, 1.0), sk.CARD_THICKNESS_SHARE, places=9)
        # a closed wheel is no card
        wheel = disc_mesh([0.0, 0.0, 0.0], 0.15, 0.03)
        self.assertEqual(sk.flat_cards(*assemble([wheel, hull]), 1.0), [])

    def test_the_rules_run_in_blenders_python(self):
        """Blender's own Python has NumPy and no SciPy: the stage imports these rules there."""

        self.assertNotIn("scipy", (PIPELINE / "lib" / "static_kinds.py").read_text(encoding="utf-8"))

    def test_a_sheet_on_a_long_open_rim_is_found_with_the_faces_that_complete_it(self):
        # a deck panel of 8 by 8 squares (a 32-edge rim) beside a closed hull: over a limit of 24 edges, under one of 32
        panel = plate_mesh([0, 0, 0.5], [1, 1, 0.5], cells=8)
        points, triangles = assemble([panel, box_mesh([2, 0, 0], [3, 1, 1])])
        rim, sheet, longest = sk.long_rim_faces(points, triangles, 24)
        self.assertEqual(longest, 32)
        self.assertEqual(sorted(rim + sheet), list(range(len(panel[1]))))  # the whole panel, nothing of the box
        self.assertTrue(sheet and not set(rim) & set(sheet))
        self.assertEqual(sk.long_rim_faces(points, triangles, 32), ([], [], 32))
        # a wall standing on the panel's edge, welded to it, is not part of the panel's sheet (it faces another way)
        wall = (np.array([[0, 0, 0.5], [0.125, 0, 0.5], [0.125, 0, 0.9], [0, 0, 0.9]]), np.array([(0, 1, 2), (0, 2, 3)]))
        points, triangles = assemble([panel, wall])
        rim, sheet, _longest = sk.long_rim_faces(points, triangles, 24)
        self.assertFalse(set(sheet) & {len(panel[1]), len(panel[1]) + 1})

    def test_loose_rope_loops_and_stretched_webs_are_found_and_rigging_is_not(self):
        hull = box_mesh([-4, -1, 0], [4, 1, 1])
        mast = box_mesh([-0.05, -0.05, 1], [0.05, 0.05, 7])
        stay = rope_mesh([(0, 0, 7), (1, 0, 5.5), (2, 0, 4), (3, 0, 2.5), (3.9, 0, 1)])
        slack = rope_mesh([(0, 0, 6), (1.5, 0.2, 2.5), (3, 0.5, 1)])  # sags, but within the ship's outline
        spar = rope_mesh([(4, 0, 1), (4.5, 0, 1.2), (5, 0, 1.4)])  # a bowsprit: far outside the outline, straight
        loop = rope_mesh([(-1, -1, 1), (-0.7, -1.7, 1.1), (0, -2, 1.1), (0.7, -1.7, 1.1), (1, -1, 1)])  # bulges past the hull
        back_stay = rope_mesh([(0, 0, 7), (-1.3, 0, 5), (-2.6, 0, 3), (-3.9, 0, 1)])
        debris = box_mesh([-0.1, 2.9, 1.0], [0.1, 3.1, 1.2])  # a fitting floating in the air off the side
        parts = [hull, mast, stay, slack, spar, loop, back_stay, debris]
        points, triangles = assemble(parts)
        first = np.cumsum([0] + [len(t) for _p, t in parts])
        # the web: one wide face from the back stay's foot to the masthead and a point below it
        foot = len(points) - len(debris[0]) - 3
        head = foot - 9
        points = np.vstack([points, [[0, 0, 6.5]]])
        triangles = np.vstack([triangles, [(head, foot, len(points) - 1)]])
        loops, webs, count = sk.rigging_defects(points, triangles)
        self.assertEqual(count, 1)
        self.assertEqual(loops, list(range(first[5], first[6])) + list(range(first[7], first[8])))
        self.assertEqual(webs, [len(triangles) - 1])
        # an oar's blade far outside the hull hangs on its shaft and stays
        oar, board = rope_mesh([(0.5, 0.9, 1.0), (0.5, 2.2, 0.7), (0.5, 3.4, 0.4)]), box_mesh([0.4, 3.39, 0.36], [0.6, 3.7, 0.44])
        self.assertEqual(sk.rigging_defects(*assemble([hull, mast, oar, board])), ([], [], 0))
        # the same wide face lying on the deck is part of the ship (a keel or a plank), not a web
        deck_rope = rope_mesh([(-3.9, 0.5, 1.0), (0, 0.5, 1.0), (3.9, 0.5, 1.0)])
        points, triangles = assemble([hull, mast, deck_rope])
        points = np.vstack([points, [[0, 0.8, 1.0]]])
        base = len(hull[0]) + len(mast[0])
        triangles = np.vstack([triangles, [(base, base + 6, len(points) - 1)]])
        self.assertEqual(sk.rigging_defects(points, triangles), ([], [], 0))

    def test_a_rope_hanging_in_a_bight_through_free_air_is_slack_and_a_held_rope_is_not(self):
        hull = box_mesh([-4, -1, 0], [4, 1, 1])
        mast = box_mesh([-0.05, -0.05, 1], [0.05, 0.05, 7])
        bight = rope_mesh([(1, -0.4, 3), (1.2, -0.4, 1.9), (1.6, -0.4, 1.6), (2.0, -0.4, 1.9), (2.2, -0.4, 3)])  # inside the outline
        stay = rope_mesh([(0, 0, 7), (1.5, 0.2, 3.5), (3, 0.5, 1)])  # a stay that gives a little
        arch = rope_mesh([(-2.2, -0.4, 2), (-1.6, -0.4, 3), (-1.0, -0.4, 2)])  # a sail's foot rope arches up
        on_deck = rope_mesh([(-3, 0, 1.01), (-2.5, 0.6, 1.01), (-2, 0, 1.01)])  # coiled on the deck
        parts = [hull, mast, bight, stay, arch, on_deck]
        points, triangles = assemble(parts)
        first = np.cumsum([0] + [len(t) for _p, t in parts])
        self.assertEqual(sk.rigging_defects(points, triangles), (list(range(first[2], first[3])), [], 1))
        # a forked rope (shrouds joined into one piece) is no single bight: it stays
        stem, leg, other = (rope_mesh(path) for path in ([(0, 0, 7), (1.6, -0.4, 3)], [(1.6, -0.4, 3), (2.6, -0.4, 1.2)],
                                                          [(1.6, -0.4, 3), (0.8, -0.4, 1.2)]))
        leg[0][:3], other[0][:3] = stem[0][3:6], stem[0][3:6]  # the legs start on the stem's last ring
        points, triangles = assemble([hull, mast, stem, leg, other])
        self.assertEqual(sk.rigging_defects(points, triangles), ([], [], 0))
        # the same bight resting against a sail is the sail's rope
        sail = box_mesh([1.0, -0.38, 1.5], [2.2, -0.18, 3.0])
        points, triangles = assemble([hull, mast, bight, sail])
        self.assertEqual(sk.rigging_defects(points, triangles), ([], [], 0))

    def test_open_edges_and_pieces(self):
        plate = plate_mesh([0, 0, 0], [1, 1, 0], cells=2)
        self.assertEqual(sk.open_edge_count(plate[1]), 8)
        self.assertEqual(sk.open_edge_count(box_mesh([0, 0, 0], [1, 1, 1])[1]), 0)
        labels = sk.triangle_pieces(assemble([plate, box_mesh([2, 0, 0], [3, 1, 1])])[1])
        self.assertEqual(len(set(labels.tolist())), 2)


class GroundingTests(unittest.TestCase):
    def test_track_ground_finding(self):
        self.assertEqual(sk.track_ground_findings([0.0, 0.01, 0.0], 0.0, 1.0, 0.0314, "x_move.anim"), [])
        finding = sk.track_ground_findings([0.0, 0.0323, 0.0], 0.0, 1.0, 0.0314, "x_move.anim")
        self.assertEqual(finding[0][0], "STATIC-TRACK-GROUND")
        self.assertIn("frame 1", finding[0][2])

    @unittest.skipUnless((GAME / "gfx/models/units/tanks").is_dir(), "the game is not installed here")
    def test_vanillas_whole_tank_bounce_passes_the_track_ground_check(self):
        """Vanilla's light tank move bounces the tracks with the hull through tank_base: the route plays that bounce, so
        the check's limit is vanilla's own travel and vanilla passes it."""

        tanks = GAME / "gfx/models/units/tanks"
        findings = sk.kind_findings(tanks / "GER_tank_light.mesh", sk.kind_contract("vehicle"),
                                    [tanks / "GER_tank_light_moving.anim", tanks / "GER_tank_light_idle.anim"])
        self.assertEqual([message for rule, _severity, message in findings if rule == "STATIC-TRACK-GROUND"], [])


class SpanBoundTests(unittest.TestCase):
    def test_a_tall_tank_is_sized_on_its_height_and_a_low_one_on_what_the_camera_sees(self):
        contract = sk.kind_contract("vehicle")
        bound = sk.span_bound(contract)
        self.assertIsNotNone(bound)
        self.assertIsNone(sk.span_bound(sk.kind_contract("building")))
        source = contract["size"]["source"]
        tall = box([-1.0, -2.0, 0.0], [1.0, 2.0, 3.0])
        scale, _offset = sk.placement(tall, "vehicle", contract)
        # held to vanilla's height alone it would be at bound["height"]: the balance lets it stand a little taller, as far over in
        # height as it is under in footprint
        height_ratio = float(np.ptp(tall[:, 2])) * scale / source / bound["height_reference"]
        footprint_ratio = float(np.sqrt(2.0 * 4.0)) * scale / source / bound["footprint_reference"]
        self.assertGreater(float(np.ptp(tall[:, 2])) * scale, bound["height"] * source)
        self.assertAlmostEqual(height_ratio - 1.0, 1.0 - footprint_ratio, places=6)
        self.assertAlmostEqual(sk.contract_measure(tall * scale, contract), source, places=6)  # STATIC-SIZE measures the same way
        low = box([-1.67, -3.66, 0.0], [1.67, 3.66, 2.9])  # about vanilla's reference: under both bounds
        self.assertAlmostEqual(sk.contract_measure(low, contract), sk.main_measure(low, "vehicle"), places=9)
        wide = box([-3.0, -3.0, 0.0], [3.0, 3.0, 0.5])
        scale, _offset = sk.placement(wide, "vehicle", contract)
        self.assertAlmostEqual(6.0 * scale, bound["footprint"] * source, places=6)  # a broad flat tank is sized on its footprint

    def test_the_bound_is_vanillas_reference_with_a_small_margin(self):
        contract = sk.kind_contract("vehicle")
        self.assertEqual(contract["size"]["span_bound"]["reference"], contract["size"]["nearest"]["rel"])
        self.assertLessEqual(contract["size"]["span_bound"]["margin"], 0.1)
        self.assertGreater(contract["rules"]["move_ground"]["max_share"], 0.0)


class TrackLoopTests(unittest.TestCase):
    def test_v_runs_round_the_loop_in_whole_tiles(self):
        # a stadium-shaped loop seen from the side: two runs and two half-circle ends, on both sides of the hull
        angles = np.linspace(0, np.pi, 9)[1:-1]
        top = [[y, 1.0] for y in np.linspace(-3, 3, 13)]
        rear = [[3 + 0.5 * np.sin(a), 0.5 + 0.5 * np.cos(a)] for a in angles]
        bottom = [[y, 0.0] for y in np.linspace(3, -3, 13)]
        front = [[-3 - 0.5 * np.sin(a), 0.5 - 0.5 * np.cos(a)] for a in angles]
        outline = np.array(top + rear + bottom + front)
        n = len(outline)
        points = np.vstack([np.column_stack([np.full(n, x), outline]) for x in (-1.8, -1.5, 1.5, 1.8)])
        place, total = sk.loop_positions(points[:n])
        self.assertAlmostEqual(total, 12 + np.pi * 0.5 * 2, delta=0.1)  # two runs and two half circles
        on_bottom = np.isclose(points[:n, 2], 0.0)
        order = np.argsort(points[:n][on_bottom, 1])
        self.assertTrue(np.all(np.diff(place[on_bottom][order]) > 0))  # growing toward the rear on the ground run
        faces = [[k, (k + 1) % n, n + k] for k in range(n)]  # a strip across the run on the left side
        uvs = sk.track_face_uvs(points, faces, 0.9, 1.0)
        spans = [float(np.ptp(face[:, 1])) for face in uvs]
        self.assertLess(max(spans), 1.0)  # no face smears the whole loop (the seam face takes the next tile)
        ends = [k for k in range(n) if abs(points[k, 1]) > 3.0]
        self.assertTrue(all(spans[k] > 0.05 for k in ends))  # the curved ends get tread too, not one stretched row
        v = np.concatenate([face[:, 1] for face in uvs])
        self.assertAlmostEqual(float(np.ptp(v)), round(total * 0.9), delta=1.0)  # a whole number of tiles round the loop


class MountSurfaceTests(unittest.TestCase):
    def test_a_part_on_a_large_flat_triangle_rests_on_it_away_from_its_vertices(self):
        # a reduced hull top: one 4 x 4 square of two triangles, and a turret ring point over its middle
        positions = np.array([[0, 0, 0], [4, 0, 0], [4, 4, 0], [0, 4, 0], [9, 9, 9]], dtype=float)
        triangles = np.array([[0, 1, 2], [0, 2, 3], [4, 4, 4]])
        mount = np.array([True, True, True, True, False])
        ring = np.array([[2.0, 2.0, 0.0]])
        self.assertGreater(sk._nearest_gap(ring, positions[mount]), 2.8)
        seat = sk.mount_surface(positions, triangles, mount)
        self.assertLess(sk._nearest_gap(ring, seat), 0.15)
        self.assertTrue((seat[:, 2] == 0).all() and seat[:, :2].min() >= 0 and seat[:, :2].max() <= 4)
        lifted = ring + [0, 0, 0.5]
        self.assertGreater(sk._nearest_gap(lifted, seat), 0.49)  # a real lift still shows
        np.testing.assert_array_equal(seat, sk.mount_surface(positions, triangles, mount))  # repeats

    def test_a_big_hull_seat_is_dense_enough_that_resting_reads_as_resting(self):
        # a hull with a surface of 2 x 12 x 12 = 288 square units (a tank hull with its tracks and sides): its seat of 2,000
        # points was over 0.2 from some ring points resting on its top, so a turret turned on it read as lifted past
        # the 1 % limit (0.068) by sampling alone (the twin-turret tank: 0.070 measured, 0.019 truly)
        positions = np.array([[0, 0, 0], [12, 0, 0], [12, 12, 0], [0, 12, 0], [0, 0, -1], [12, 0, -1], [12, 12, -1], [0, 12, -1]], dtype=float)
        triangles = np.array([[0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6]])
        mount = np.ones(8, dtype=bool)
        rng = np.random.default_rng(3)
        rings = np.column_stack([rng.uniform(1, 11, 60), rng.uniform(1, 11, 60), np.zeros(60)])
        dense = sk.mount_surface(positions, triangles, mount)
        sparse = sk.mount_surface(positions, triangles, mount, 2000)
        self.assertLess(max(sk._nearest_gap(ring[None], dense) for ring in rings), 0.2)
        self.assertGreater(max(sk._nearest_gap(ring[None], sparse) for ring in rings), 0.2)
        self.assertGreater(sk._nearest_gap(rings[:1] + [0, 0, 0.3], dense), 0.29)  # a real lift still shows


def _box(points, triangles, low, high):
    """Append a closed box (12 triangles) to the lists and return its triangle indices."""

    base = len(points)
    for x in (low[0], high[0]):
        for y in (low[1], high[1]):
            for z in (low[2], high[2]):
                points.append((x, y, z))
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    start = len(triangles)
    for a, b, c, d in quads:
        triangles.append((base + a, base + b, base + c))
        triangles.append((base + a, base + c, base + d))
    return list(range(start, len(triangles)))


class TurretTraverseTests(unittest.TestCase):
    """A turret with a post on its side turns until the post would pass through a deck block at a quarter turn."""

    def setUp(self) -> None:
        points, triangles = [], []
        hull = _box(points, triangles, (-1.0, -1.0, 0.0), (1.0, 1.0, 1.0))
        hull += _box(points, triangles, (-0.05, 0.55, 1.0), (0.05, 0.65, 1.3))  # a deck block at 90 degrees, radius 0.6
        turret = _box(points, triangles, (-0.3, -0.3, 1.0), (0.3, 0.3, 1.5))
        turret += _box(points, triangles, (0.3, -0.02, 1.2), (0.62, 0.02, 1.25))  # an arm out from the turret side
        turret += _box(points, triangles, (0.58, -0.02, 1.05), (0.62, 0.02, 1.45))  # and a post at its end
        self.points = np.array(points, float)
        triangles = np.array(triangles)
        self.hull, self.turret = triangles[hull], triangles[turret]

    def test_the_turn_stops_short_of_the_deck_block_on_its_side_only(self) -> None:
        negative, positive = sk.turret_clear_yaw(self.points, self.turret, self.hull, (0.0, 0.0, 1.0))
        self.assertEqual(negative, -180.0)  # nothing stands on the other side
        self.assertGreater(positive, 60.0)
        self.assertLess(positive, 90.0)  # the post meets the block before the quarter turn

    def test_a_clear_turret_turns_all_the_way(self) -> None:
        hull = self.hull[:12]  # the hull box alone
        self.assertEqual(sk.turret_clear_yaw(self.points, self.turret, hull, (0.0, 0.0, 1.0)), (-180.0, 180.0))

    def test_the_clip_keeps_its_shape_and_only_turns_less(self) -> None:
        yaws = np.array([0.0, 40.0, 120.0, 60.0, -30.0, -90.0, 0.0])
        turns, shares = sk.scaled_turns(yaws, (-180.0, 80.0))
        self.assertEqual(shares, (1.0, 80.0 / 120.0))
        np.testing.assert_allclose(turns, [0.0, 40.0 * 2 / 3, 80.0, 40.0, -30.0, -90.0, 0.0])
        same, kept = sk.scaled_turns(yaws, (-180.0, 180.0))
        self.assertEqual(kept, (1.0, 1.0))
        np.testing.assert_array_equal(same, yaws)


class FixedTurretTests(unittest.TestCase):
    """A turret with a post that meets a block either side within one step cannot turn: it becomes a fixed turret."""

    def setUp(self) -> None:
        points, triangles = [], []
        hull = _box(points, triangles, (-1.0, -1.0, 0.0), (1.0, 1.0, 1.0))
        hull += _box(points, triangles, (0.5, 0.03, 1.0), (0.7, 0.2, 1.3))  # 0.01 beside the post, on its +y side
        hull += _box(points, triangles, (0.5, -0.2, 1.0), (0.7, -0.03, 1.3))  # and on its -y side
        turret = _box(points, triangles, (-0.3, -0.3, 1.0), (0.3, 0.3, 1.5))
        turret += _box(points, triangles, (0.3, -0.02, 1.2), (0.62, 0.02, 1.25))
        turret += _box(points, triangles, (0.58, -0.02, 1.05), (0.62, 0.02, 1.45))
        self.points = np.array(points, float)
        triangles = np.array(triangles)
        self.hull, self.turret = triangles[hull], triangles[turret]

    def test_a_turret_boxed_in_on_both_sides_is_fixed_and_its_clip_does_not_turn(self) -> None:
        clear = sk.turret_clear_yaw(self.points, self.turret, self.hull, (0.0, 0.0, 1.0))
        self.assertEqual(clear, (0.0, 0.0))
        self.assertTrue(sk.turret_is_fixed(clear))
        turns, shares = sk.scaled_turns(np.array([0.0, 21.7, -20.0, 0.0]), clear)
        self.assertEqual(shares, (0.0, 0.0))
        np.testing.assert_array_equal(turns, [0.0, 0.0, 0.0, 0.0])

    def test_a_turret_that_turns_some_way_is_not_fixed(self) -> None:
        self.assertFalse(sk.turret_is_fixed((-180.0, 4.0)))
        self.assertFalse(sk.turret_is_fixed((0.0, 2.0)))

    def test_the_hull_kick_comes_once_with_the_shot_and_settles(self) -> None:
        recoil = np.zeros(120)
        recoil[10:16] = [0.1, 0.3, 0.2, 0.1, 0.05, 0.02]
        kick = sk.hull_kick(120, recoil, 2.0, 40)
        self.assertEqual(float(np.abs(kick[:10]).max()), 0.0)  # nothing before the shot
        self.assertEqual(float(kick.max()), 2.0)
        self.assertEqual(int(np.argmax(kick)), 11)  # up in two frames
        self.assertEqual(float(kick[-1]), 0.0)  # and settled by the end
        self.assertTrue(np.all(np.diff(kick[11:52]) <= 1e-12))  # one settle, no second swing
        self.assertEqual(sk.FIXED_KICK["degrees"], 2.05)

    def test_the_turn_before_the_shot_counts_in_the_turret_turn(self) -> None:
        # an attack clip whose channel holds no twist: its turn before the shot is the whole traverse, so it is scaled too
        extras = [{"type": "turn", "axis": [0.0, 0.0, 1.0], "degrees": [0.0, 10.0, 21.7, 0.0]}, {"type": "spin", "axis": [0, 0, 1], "degrees_per_frame": 5}]
        total = sk.turret_turn_with_extras([0.0, 0.0, 0.0, 0.0], extras)
        np.testing.assert_allclose(total, [0.0, 10.0, 21.7, 0.0])
        turns, shares = sk.scaled_turns(total, (0.0, 0.0))
        self.assertEqual(float(np.abs(turns).max()), 0.0)
        half, shares = sk.scaled_turns(total, (-180.0, 10.85))
        self.assertAlmostEqual(float(half.max()), 10.85)

    @staticmethod
    def _pierces(a, b, t, eps=1e-6) -> bool:
        """Moller-Trumbore, one pair, as edge_crossing_mask tests it."""

        e1, e2, d = t[1] - t[0], t[2] - t[0], b - a
        h = np.cross(d, e2)
        det = float(e1 @ h)
        if abs(det) <= 1e-14:
            return False
        s = a - t[0]
        u = float(s @ h) / det
        q = np.cross(s, e1)
        v = float(d @ q) / det
        w = float(e2 @ q) / det
        return u > eps and v > eps and u + v < 1 - eps and eps < w < 1 - eps

    def test_the_broad_phase_finds_the_same_crossings_as_every_pair(self) -> None:
        edges = sk._edges_of(self.turret)
        rng = np.random.default_rng(3)
        for _ in range(4):
            moved = self.points + rng.normal(0.0, 0.05, self.points.shape)
            fast = sk.edge_crossing_mask(moved, edges, moved[self.hull.reshape(-1, 3)])
            tri = moved[self.hull.reshape(-1, 3)]
            slow = np.array([any(self._pierces(moved[i], moved[j], t) for t in tri) for i, j in edges])
            np.testing.assert_array_equal(fast, slow)


class NearestGapTests(unittest.TestCase):
    def test_the_tree_gives_the_distance_matrix_answer(self) -> None:
        rng = np.random.default_rng(5)
        for count_a, count_b in ((30, 50), (1500, 900), (3000, 45000)):
            a = rng.normal(0.0, 1.0, (count_a, 3))
            b = rng.normal(0.5, 1.0, (count_b, 3))
            self.assertAlmostEqual(sk._nearest_gap(a, b), sk._nearest_gap_matrix(a, b), places=9)

    def test_touching_parts_have_no_gap(self) -> None:
        a = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]])
        self.assertEqual(sk._nearest_gap(a, a[:1] + [0.0, 0.0, 0.0]), 0.0)


class SizeReferenceTests(unittest.TestCase):
    def test_a_named_vanilla_tank_sets_the_size_and_the_sheet_model(self) -> None:
        contract = sk.kind_contract("vehicle")
        sized = sk.with_size_reference(contract, "USA_tank_light")
        row = next(r for r in contract["size"]["per_model"] if r["rel"].endswith("USA_tank_light.mesh"))
        # a vehicle is sized by its footprint to the named model's (D-134), its height following its own proportions
        self.assertEqual(sized["size"]["basis"], "footprint")
        self.assertAlmostEqual(sized["size"]["runtime"], row["footprint"] * row["scale"])
        self.assertAlmostEqual(sized["size"]["source"] * contract["entity"]["scale"], row["footprint"] * row["scale"])
        self.assertEqual(sized["size"]["nearest"]["rel"], row["rel"])
        self.assertEqual(sk.with_size_reference(contract, row["rel"])["size"]["source"], sized["size"]["source"])
        self.assertNotIn("span_bound", sized["size"])
        self.assertIsNone(sk.span_bound(sized))
        tall = np.array([[0.0, 0.0, 0.0], [1.0, 4.0, 2.2]])  # a tall tank, 1 wide and 4 long: its footprint is 2
        self.assertAlmostEqual(sk.contract_measure(tall, sized), 2.0)
        low = np.array([[0.0, 0.0, 0.0], [1.0, 4.0, 0.8]])  # the same ground, lower: the same size
        self.assertAlmostEqual(sk.contract_measure(low, sized), sk.contract_measure(tall, sized))
        self.assertNotEqual(sk.contract_measure(low, contract), sk.contract_measure(tall, contract))  # the median's measure sees the height

    def test_a_battleship_can_be_sized_to_vanillas_battleship_not_only_the_destroyer(self) -> None:
        contract = sk.kind_contract("ship")
        sized = sk.with_size_reference(contract, "generic_battleship")
        destroyer = sk.with_size_reference(contract, "generic_destroyer")
        self.assertGreater(sized["size"]["runtime"], destroyer["size"]["runtime"])
        self.assertEqual(contract["size"]["runtime"], destroyer["size"]["runtime"])  # the median stays the destroyer's
        self.assertTrue(sized["size"]["nearest"]["rel"].endswith("generic_battleship.mesh"))

    def test_no_name_keeps_the_median_and_an_unknown_name_is_refused(self) -> None:
        contract = sk.kind_contract("vehicle")
        self.assertIs(sk.with_size_reference(contract, None), contract)
        with self.assertRaisesRegex(ValueError, "USA_tank_light"):
            sk.with_size_reference(contract, "M2A4")


class RecoilTests(unittest.TestCase):
    def test_a_long_gun_recoils_by_its_own_length_and_a_short_one_no_less_than_the_model_scale(self) -> None:
        self.assertAlmostEqual(sk.recoil_share(1.5, 0.5), 3.0)  # a barrel longer than vanilla's at the model's scale
        self.assertEqual(sk.recoil_share(0.2, 0.5), 1.0)  # the M2A4's short gun: vanilla's recoil at the model's scale


class FlightClearanceTests(unittest.TestCase):
    def test_a_blown_off_turret_passes_over_the_hull_and_lands_beside_it_unlifted(self) -> None:
        hull = np.array([[x, y, z] for x in (0.0, 2.0) for y in (0.0, 4.0) for z in (0.0, 1.0)])
        cube = np.array([[x, y, z] for x in (0.0, 1.0) for y in (0.0, 1.0) for z in (0.0, 1.0)])
        # in its mount, then low over the hull (its base 0.4 under the roof), then beside the hull on the ground
        path = [(0.5, 1.5, 0.9), (0.6, 1.5, 0.9), (1.2, 1.5, 0.6), (2.5, 1.5, 0.3), (3.5, 1.5, 0.0)]
        free = [cube + np.array(p) for p in path]
        flying = [False, True, True, True, True]
        lifts = sk.flight_clearance(free, [hull] * len(path), flying, margin=0.05, ease=1)
        self.assertEqual(lifts[0], 0.0)  # still in its mount
        self.assertAlmostEqual(lifts[2], 1.0 + 0.05 - 0.6)  # over the hull: its base goes over the roof
        self.assertEqual(lifts[-1], 0.0)  # landed beside the hull, on the ground
        self.assertGreater(lifts[3], 0.0)  # eased out after the hull, not dropped at once


def towed_gun(elevation=10.0):
    """A towed gun in pieces (Blender space, front -y): a box carriage, an elevated barrel toward -y, two road wheels as
    separate discs with a gap, an axle between them and two trail legs running back to the spade."""

    tilt = math.radians(elevation)
    axis = np.array([0.0, -math.cos(tilt), math.sin(tilt)])
    pivot = np.array([0.0, -0.4, 1.0])
    rng = np.random.default_rng(7)
    along = rng.random(1500) * 2.4
    angle = rng.random(1500) * math.tau
    side = np.cross(axis, [1.0, 0.0, 0.0])
    barrel = pivot + np.outer(along, axis) + 0.07 * (np.outer(np.cos(angle), [1.0, 0.0, 0.0]) + np.outer(np.sin(angle), side))
    carriage = box([-0.35, -0.6, 0.6], [0.35, 0.6, 1.2], 4000, seed=11)
    wheels = np.vstack([disc_mesh([x, 0.0, 0.55], 0.55, 0.12, sides=24)[0] for x in (-0.75, 0.75)])
    trails = np.vstack([box([x - 0.06, 0.6, 0.0], [x + 0.06, 3.2, 0.5], 1500, seed=int(20 + x * 10)) for x in (-0.3, 0.3)])
    return np.vstack([barrel, carriage, wheels, trails]), {"pivot": pivot, "axis": axis, "length": 2.4}


class TowedGunTests(unittest.TestCase):
    RULE = sk.load_kinds()["artillery"]["rules"]

    def test_the_artillery_contract_is_measured_on_vanillas_towed_guns(self):
        contract = sk.kind_contract("artillery")
        self.assertEqual(set(contract["clips"]), {"idle", "move", "attack"})  # vanilla's gun plays no death clip
        self.assertEqual(contract["role_aliases"], {})  # the attack fires: it is not aliased to the idle
        self.assertEqual(contract["parts"], {"body": "orient_base", "wheels": "wheel_base", "barrel": "barrel_base"})
        self.assertEqual(contract["entity"]["reference"], "artillery_gun_entity")
        self.assertEqual({loc["name"] for loc in contract["locators"]}, {"muzzle", "smoke", "left_wheel", "right_wheel"})
        for rel, row in self.RULE["wheels"]["validation"].items():
            self.assertEqual(row["wheels"], 2, rel)
            self.assertEqual(row["precision"], 1.0, rel)  # the wheel rule takes nothing but wheel
        for rel, row in self.RULE["barrel"]["validation"].items():
            self.assertEqual(row["precision"], 1.0, rel)  # the barrel rule takes nothing but barrel
            self.assertGreaterEqual(row["length_share"], 2 * self.RULE["barrel"]["min_length_share"] - 1e-4, rel)
        self.assertLess(self.RULE["recoil"]["min_share"], min(self.RULE["recoil"]["per_model"].values()))
        self.assertLess(self.RULE["wheel_turn"]["min_rim_share"], min(self.RULE["wheel_turn"]["per_model"].values()))
        # vanilla's own gun stands still in its idle, and its attack differs from the idle only by the recoil
        self.assertEqual(self.RULE["vanilla_clips"]["still"], ["idle"])
        self.assertIn("idle+attack", self.RULE["vanilla_clips"]["same_pairs"])

    def test_the_barrel_is_walked_back_along_its_elevated_axis(self):
        points, truth = towed_gun(12.0)
        barrel = sk.gun_barrel(points, self.RULE["barrel"])
        self.assertAlmostEqual(barrel["elevation_degrees"], 12.0, delta=1.0)
        self.assertGreater(float(np.dot(barrel["axis"], truth["axis"])), 0.998)
        self.assertAlmostEqual(barrel["radius"], 0.07, delta=0.015)
        # the cut is at the carriage's face, not inside the carriage and not halfway down the barrel
        cut_along = float((np.asarray(barrel["pivot"]) - truth["pivot"]) @ truth["axis"])
        self.assertGreater(cut_along, 0.15)
        self.assertLess(cut_along, 0.45)
        muzzle_along = float((np.asarray(barrel["muzzle"]) - truth["pivot"]) @ truth["axis"])
        self.assertAlmostEqual(muzzle_along, truth["length"], delta=0.05)

    def test_only_faces_near_the_bore_are_barrel(self):
        points, truth = towed_gun(12.0)
        barrel = sk.gun_barrel(points, self.RULE["barrel"])
        probes = np.array([truth["pivot"] + 1.5 * truth["axis"],  # on the bore
                           truth["pivot"] + 1.5 * truth["axis"] + [0.0, 0.0, 0.5],  # above the bore
                           [0.75, 0.0, 0.55],  # a wheel's hub
                           truth["pivot"] - 0.3 * truth["axis"]])  # inside the carriage, behind the cut
        self.assertEqual(sk.in_barrel(probes, barrel).tolist(), [True, False, False, False])

    def test_a_gun_whose_front_is_a_shield_has_no_barrel(self):
        shield = box([-0.8, -0.7, 0.3], [0.8, -0.6, 1.6], 3000, seed=4)
        points = np.vstack([shield, box([-0.35, -0.6, 0.6], [0.35, 0.6, 1.2], 3000, seed=5)])
        with self.assertRaises(ValueError):
            sk.gun_barrel(points, self.RULE["barrel"])

    def test_the_two_road_wheels_are_the_round_pieces_each_side(self):
        parts = [box_mesh([-0.35, -0.6, 0.6], [0.35, 0.6, 1.2]),  # the carriage
                 box_mesh([-0.62, -0.04, 0.51], [0.62, 0.04, 0.59]),  # the axle between the wheels
                 box_mesh([-0.36, 0.6, 0.0], [-0.24, 3.2, 0.4]), box_mesh([0.24, 0.6, 0.0], [0.36, 3.2, 0.4]),  # trail legs
                 disc_mesh([-0.75, 0.0, 0.55], 0.55, 0.12, sides=24), disc_mesh([0.75, 0.0, 0.55], 0.55, 0.12, sides=24)]
        points, triangles = assemble(parts)
        wheels = sk.gun_wheels(points, triangles, self.RULE["wheels"])
        self.assertEqual(len(wheels), 2)
        self.assertGreater(wheels[0]["centre"][0], 0)  # left (+x) first
        self.assertLess(wheels[1]["centre"][0], 0)
        for wheel in wheels:
            self.assertAlmostEqual(wheel["radius"], 0.55, delta=0.03)
            self.assertAlmostEqual(wheel["centre"][2], 0.55, delta=0.03)
        fused = assemble(parts[:4])  # wheels fused into the carriage: none to find
        self.assertEqual(sk.gun_wheels(*fused, self.RULE["wheels"]), [])

    def test_a_towed_gun_faces_its_muzzle(self):
        points, _truth = towed_gun(12.0)
        self.assertEqual(sk.facing_quarter_turns(points, "artillery"), 0)
        turned = points * [-1.0, -1.0, 1.0]  # the muzzle toward +y: half a turn
        self.assertEqual(sk.facing_quarter_turns(turned, "artillery") % 4, 2)

    def test_a_named_towed_gun_is_sized_by_its_footprint_not_the_camera_area(self):
        """A long raised barrel inflates the area the camera sees, so a howitzer sized to ENG_artillery by that area stood
        at 83 % of vanilla's wheel track. The rows carry a footprint, as a tank's do, and a named gun is sized to it."""

        contract = sk.with_size_reference(sk.kind_contract("artillery"), "ENG_artillery")
        self.assertEqual(contract["size"]["basis"], "footprint")
        self.assertGreater(contract["size"]["runtime"], 0)

    def test_wheels_of_a_gun_in_one_skin_are_found_by_their_circle(self):
        parts = [box_mesh([-0.35, -0.6, 0.6], [0.35, 0.6, 1.2]),
                 box_mesh([-0.62, -0.04, 0.51], [0.62, 0.04, 0.59]),
                 box_mesh([-0.36, 0.6, 0.0], [-0.24, 3.2, 0.4]), box_mesh([0.24, 0.6, 0.0], [0.36, 3.2, 0.4]),
                 disc_mesh([-0.75, 0.0, 0.55], 0.55, 0.12, sides=72), disc_mesh([0.75, 0.0, 0.55], 0.55, 0.12, sides=72)]
        points, triangles = assemble(parts)
        # one skin: a strip of triangles joins every part to the carriage, as an HD model comes welded
        first = np.cumsum([0] + [len(p[0]) for p in parts[:-1]])
        triangles = np.vstack([triangles] + [[[0, 1, int(k)]] for k in first[1:]])
        wheels = sk.gun_wheels(points, triangles, self.RULE["wheels"])
        self.assertEqual([w.get("fused") for w in wheels], [True, True])
        for wheel, x in zip(wheels, (0.75, -0.75)):
            np.testing.assert_allclose(wheel["centre"], [x, 0.0, 0.55], atol=0.03)
            self.assertAlmostEqual(wheel["radius"], 0.55, delta=0.02)
            self.assertAlmostEqual(abs(wheel["inner"]), 0.69, delta=0.03)

    def test_a_fixed_brake_bracket_cannot_rotate_beside_the_tyre(self):
        tyre = disc_mesh([.75, 0., .55], .55, .12, sides=72)
        brace = box_mesh([.51, -.03, .76], [.58, .03, 1.07])
        mirror = disc_mesh([-.75, 0., .55], .55, .12, sides=72)
        points, triangles = assemble([tyre, brace, mirror])
        # Eight extra corners on the upper rim distort a single depth percentile.
        wheels = sk.fused_gun_wheels(points, triangles)
        self.assertAlmostEqual(wheels[0]["inner"], .69, delta=.015)
        self.assertEqual(sk.loose_wheel_parts(points, triangles, points[:, 0] > 0), 1)
        self.assertEqual(sk.loose_wheel_parts(points, triangles, points[:, 0] < 0), 0)

    def test_a_strip_across_the_axle_is_not_a_separate_round_hub(self):
        tyre = disc_mesh([.75, 0., .55], .55, .12, sides=72)
        hub = disc_mesh([.53, 0., .55], .13, .08, sides=36)
        strip = box_mesh([.51, -.02, .25], [.55, .02, .85])
        for piece, expected in ((hub, 0), (strip, 1)):
            points, triangles = assemble([tyre, piece])
            self.assertEqual(sk.loose_wheel_parts(points, triangles, points[:, 0] > 0), expected)

    def test_the_wheel_ground_finding_names_the_wheels(self):
        finding = sk.track_ground_findings([0.0, 0.2, 0.0], 0.0, 1.0, 0.0606, "x_move.anim", wheels=True)
        self.assertEqual(finding[0][0], "STATIC-WHEEL-GROUND")
        self.assertEqual(sk.track_ground_findings([0.0, 0.05, 0.0], 0.0, 1.0, 0.0606, "x_move.anim", wheels=True), [])

    def test_recoil_and_hub_seams_are_only_where_parts_slide_and_turn(self):
        # PDX space (y up, front -z): a barrel running forward from the breech at z 0 to the muzzle at z -2, in a body behind it
        barrel_points, barrel_faces = box_mesh([-0.05, 0.95, -2.0], [0.05, 1.05, 0.0])
        body_points, body_faces = box_mesh([-0.3, 0.6, 0.0], [0.3, 1.4, 1.0])
        rest = np.vstack([barrel_points, body_points])
        moving, base = sk.recoil_seam_masks(rest, barrel_faces, body_faces + 8, slide=0.5)
        edges = sk._edges_of(barrel_faces)
        mid = (rest[edges[:, 0]] + rest[edges[:, 1]]) / 2
        self.assertTrue(moving[mid[:, 2] >= -0.1].all())  # the barrel's breech end slides into the cradle
        self.assertFalse(moving[mid[:, 2] <= -1.9].any())  # its muzzle end never does
        self.assertTrue(base.any())
        wheel_points, wheel_faces = disc_mesh([0.75, 0.0, 0.55], 0.55, 0.12, sides=24)
        hub_rest = np.vstack([wheel_points, body_points])
        wheel_mask, _base_mask = sk.hub_seam_masks(hub_rest, wheel_faces, body_faces + len(wheel_points))
        wheel_edges = sk._edges_of(wheel_faces)
        reach = np.linalg.norm((hub_rest[wheel_edges[:, 0]] + hub_rest[wheel_edges[:, 1]])[:, 1:] / 2 - [0.0, 0.55], axis=1)
        self.assertTrue(wheel_mask[reach < 0.1].all())  # the spokes at the hub
        self.assertFalse(wheel_mask[reach > 0.4].any())  # the rim never

    def test_check_unit_files_takes_vanillas_still_idle_and_close_pairs_from_the_contract(self):
        import check_unit_files

        stand_in = check_unit_files.model_kind_type("artillery")
        self.assertEqual(stand_in["vanilla_clips"]["still"], ["idle"])
        self.assertEqual(check_unit_files.model_kind_type("vehicle")["vanilla_clips"], {})  # a tank is held to every rule

    def test_a_long_trail_plays_less_of_vanillas_carriage_rock_so_the_wheels_stay_down(self):
        wheels = disc_mesh([0.75, 0.0, 0.55], 0.55, 0.12, sides=24)[0]
        body = np.vstack([wheels, box([-0.3, -3.0, 0.0], [0.3, 3.0, 1.2], 2000, seed=9)])
        pivot = [0.0, 2.8, 0.0]
        qs = [sk.axis_quaternion([-1.0, 0.0, 0.0], degrees) for degrees in np.linspace(0.0, 3.0, 12)]
        ds = [[0.0, 0.0, 0.0]] * len(qs)
        full = sk._carriage_wheel_lift(qs, ds, np.array(pivot), wheels, body, 1.0)
        self.assertGreater(full, 0.12)  # 2.8 from the axle to the pivot, turned 3 degrees
        share = sk.carriage_pitch_share(qs, ds, pivot, wheels, body, 0.06)
        self.assertLess(share, 1.0)
        lift = sk._carriage_wheel_lift(qs, ds, np.array(pivot), wheels, body, share)
        self.assertLessEqual(lift, 0.06)
        self.assertGreater(lift, 0.055)  # the most of vanilla's rock that fits, not less
        self.assertEqual(sk.carriage_pitch_share(qs, ds, pivot, wheels, body, 1.0), 1.0)

    @unittest.skipUnless((GAME / "gfx/models/buildings/artillery.mesh").is_file(), "the game is not installed here")
    def test_artillery_clips_recoil_turn_the_wheels_and_sound_every_state(self):
        sys.path.insert(0, str(PIPELINE / "tripo"))
        import static_model
        from lib import unit_sounds

        contract = sk.kind_contract("artillery")
        gun, _barrel = static_model.clip_motion(GAME, contract)
        self.assertEqual(set(gun), {"idle", "move", "attack"})
        recoil = gun["attack"]["recoil"]
        self.assertEqual(len(recoil), gun["attack"]["frames"])
        self.assertGreater(max(recoil), 0.0)
        self.assertLessEqual(abs(recoil[-1]), contract["rules"]["recoil"]["return_share"] * max(recoil))  # it runs out again
        self.assertIsNotNone(gun["move"]["wheel_spin"])
        self.assertIsNone(gun["idle"]["wheel_spin"])
        written = static_model.registration("x_gun", "artillery", contract, list(contract["clips"]),
                                            [loc["name"] for loc in contract["locators"]] + [b["name"] for b in contract["skeleton"]["bones"]], GAME)
        entity = written["gfx/entities/x_gun.asset"]
        self.assertEqual(unit_sounds.sound_findings(entity), [])
        sounds = unit_sounds.state_sounds(entity)
        self.assertIn("motorized_unit_move_animation", sounds["move"])
        self.assertIn("explosion_small", sounds["death"])
        self.assertIn("artillery_unit_fire_01", sounds["attack"])  # vanilla's own firing sound is kept
        self.assertEqual(entity.count("{"), entity.count("}"))


if __name__ == "__main__":
    unittest.main()
