"""Holes in a ship's deck get a sheet in the deck's own planking (`lib/static_deck.py`)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib import static_deck

DECK = 0.8  # the deck's height over the waterline of a hull 10 long and 3 wide, along y


def quad(a, b, c, d):
    return [(a, b, c), (a, c, d)]


def level(x0, x1, y0, y1, z=DECK):
    return quad((x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z))


def sides():
    corners = [(-1.5, -5.0), (1.5, -5.0), (1.5, 5.0), (-1.5, 5.0)]
    faces = []
    for (x0, y0), (x1, y1) in zip(corners, corners[1:] + corners[:1]):
        faces += quad((x0, y0, -0.5), (x1, y1, -0.5), (x1, y1, 1.2), (x0, y0, 1.2))
    return faces


def broken_deck():
    """A deck that misses a triangle by one bulwark and stops short of the other along a slot."""

    faces = level(-1.5, 1.5, -5.0, -4.0) + level(-1.4, 1.5, -4.0, -2.0) + level(-1.5, 1.5, -2.0, 1.0)
    faces += level(-1.5, 0.4, 1.0, 3.0) + [((0.4, 1.0, DECK), (1.5, 3.0, DECK), (0.4, 3.0, DECK))]
    return faces + level(-1.5, 1.5, 3.0, 5.0)


def sound_deck():
    return level(-1.5, 1.5, -5.0, 5.0)


def ship(faces):
    corners = np.array(faces, dtype=float)
    points = corners.reshape(-1, 3)
    return points, np.arange(len(points)).reshape(-1, 3)


def planar_uvs(points, triangles):
    return np.stack([points[:, 0] * 0.1 + 0.5, points[:, 1] * 0.05 + 0.5], axis=1)[triangles]


def within(point, vertices, faces):
    """Whether a plan point lies in one of the faces."""

    for face in faces:
        a, b, c = vertices[face][:, :2]
        sides_of = [(q[0] - p[0]) * (point[1] - p[1]) - (q[1] - p[1]) * (point[0] - p[0]) for p, q in ((a, b), (b, c), (c, a))]
        if all(v >= -1e-9 for v in sides_of) or all(v <= 1e-9 for v in sides_of):
            return True
    return False


class DeckSheets(unittest.TestCase):
    def patches(self, faces):
        points, triangles = ship(faces)
        return static_deck.deck_patches(points, triangles, planar_uvs(points, triangles))

    def test_a_hole_and_a_slot_in_the_deck_are_closed_just_under_it(self):
        vertices, faces, _uvs, report = self.patches(sides() + broken_deck())
        self.assertEqual(report["holes"], 2)
        for point in ((1.2, 1.3), (1.45, 2.5), (0.7, 1.1), (-1.45, -3.0), (-1.45, -2.2), (-1.45, -3.8)):
            self.assertTrue(within(point, vertices, faces), point)
        self.assertTrue(((vertices[:, 2] < DECK) & (vertices[:, 2] > DECK - 0.05)).all())
        self.assertTrue((np.abs(vertices[:, 0]) <= 1.54).all() and (np.abs(vertices[:, 1]) <= 5.04).all())
        normals = np.cross(vertices[faces[:, 1]] - vertices[faces[:, 0]], vertices[faces[:, 2]] - vertices[faces[:, 0]])
        self.assertTrue((normals[:, 2] > 0).all())

    def test_a_sheet_takes_the_planking_of_the_deck_moved_onto_deck(self):
        points, triangles = ship(sides() + broken_deck())
        vertices, faces, uvs, _report = static_deck.deck_patches(points, triangles, planar_uvs(points, triangles))
        deck_points, deck_faces = ship(broken_deck())
        for face in faces:
            # the texture's place, read back through the deck's mapping, is a place on the deck itself
            u, v = uvs[face].mean(axis=0)
            self.assertTrue(within(((u - 0.5) / 0.1, (v - 0.5) / 0.05), deck_points, deck_faces), vertices[face].mean(axis=0))

    def test_a_sound_deck_and_a_hatch_with_a_floor_get_nothing(self):
        self.assertEqual(len(self.patches(sides() + sound_deck())[1]), 0)
        hatch = broken_deck() + level(-1.5, 1.5, 0.9, 3.1, DECK - 0.3) + level(-1.5, -1.3, -4.1, -1.9, DECK - 0.3)
        self.assertEqual(len(self.patches(sides() + hatch)[1]), 0)

    def test_a_sail_over_a_hole_does_not_hide_it(self):
        sail = quad((0.0, 0.5, 1.6), (2.0, 0.5, 1.6), (2.0, 3.5, 5.0), (0.0, 3.5, 5.0))  # a billowing sail, leaning
        vertices, faces, _uvs, _report = self.patches(sides() + broken_deck() + sail)
        self.assertTrue(within((1.2, 1.3), vertices, faces))

    def test_an_outboard_rope_fences_in_no_water(self):
        rope = []
        for x0, y0, x1, y1 in ((1.5, -1.0, 2.6, -1.0), (2.6, -1.0, 2.6, 1.0), (2.6, 1.0, 1.5, 1.0)):
            rope.append(((x0, y0, DECK), (x1, y1, DECK), (x1, y1, DECK + 0.02)))
        vertices, faces, _uvs, _report = self.patches(sides() + sound_deck() + rope)
        self.assertEqual(len(faces), 0, vertices)

    def test_geometry_without_a_texture_is_closed_too(self):
        points, triangles = ship(sides() + broken_deck())
        _vertices, faces, uvs, report = static_deck.deck_patches(points, triangles)
        self.assertIsNone(uvs)
        self.assertEqual(report["faces"], len(faces))
        self.assertGreater(len(faces), 0)


if __name__ == "__main__":
    unittest.main()
