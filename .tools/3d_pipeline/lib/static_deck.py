"""Holes in a ship's deck, and the sheets that close them.

A generated sailing ship can come with a deck sheet that does not reach its own bulwarks, or with a piece of planking
missing: the player looks down into the ship and sees the water under it. The route closes such a hole with a flat sheet
just under the deck beside it, textured with that deck's planking. Nothing of the model is moved, cut or repainted.

Plain numpy, so the tests run it without Blender.
"""

from __future__ import annotations

from typing import Iterator, List, Optional, Sequence, Tuple

import numpy as np

from lib.static_kinds import ROPE_WIDTH

DECK_CELL = 0.002     # the plan's raster cell, of the ship's length
DECK_FACE = 0.01      # a deck face holds at least this share of the level area above the waterline
DECK_SINK = 0.002     # a sheet lies this far under the deck beside it, of the length
DECK_REACH = 0.025    # the hull's outline is what stands between half this under the main deck and this above it
DECK_SPECK = 0.01     # a hole smaller than a square of this side, of the length, is left
DECK_OVERLAP = 3      # cells a sheet reaches under the deck and into the hull's side
DECK_BESIDE = 0.25    # a hole in a deck has level floor along at least this share of its surround
PLANK_MATCH = 0.004   # texture units within which a face lies in the donor's own planar mapping


def _spread(mask: np.ndarray) -> np.ndarray:
    wider = mask.copy()
    wider[1:] |= mask[:-1]
    wider[:-1] |= mask[1:]
    wider[:, 1:] |= mask[:, :-1]
    wider[:, :-1] |= mask[:, 1:]
    return wider


def _grow(mask: np.ndarray, cells: int) -> np.ndarray:
    for _ in range(cells):
        mask = _spread(mask)
    return mask


def _flood(seed: np.ndarray, within: np.ndarray) -> np.ndarray:
    """Every cell of `within` joined to the seed."""

    count = -1
    while int(seed.sum()) != count:
        count = int(seed.sum())
        seed = _spread(seed) & within
    return seed


def _regions(mask: np.ndarray) -> Iterator[np.ndarray]:
    left = mask.copy()
    while left.any():
        seed = np.zeros_like(mask)
        seed[tuple(np.argwhere(left)[0])] = True
        region = _flood(seed, left)
        left &= ~region
        yield region


def _fill(polygons: Sequence[np.ndarray], shape: Tuple[int, int], edges: bool = False) -> np.ndarray:
    """The cells whose centre lies in one of the convex polygons (grid coordinates), exactly: a drawn outline would
    widen a slit away. With `edges`, the cells the outlines run through too, so a wall seen edge on still counts."""

    mask = np.zeros(shape, dtype=bool)
    last = np.array(shape) - 1
    for corners in polygons:
        if len(corners) < 2:
            continue
        following = np.roll(corners, -1, axis=0)
        low = np.maximum(np.ceil(corners.min(axis=0)).astype(int), 0)
        high = np.minimum(np.floor(corners.max(axis=0)).astype(int), last)
        if (high >= low).all():
            rows, columns = np.mgrid[low[0]:high[0] + 1, low[1]:high[1] + 1]
            sides = np.array([(b[0] - a[0]) * (columns - a[1]) - (b[1] - a[1]) * (rows - a[0])
                              for a, b in zip(corners, following)])
            mask[rows, columns] |= (sides >= -1e-6).all(axis=0) | (sides <= 1e-6).all(axis=0)
        if edges:
            for a, b in zip(corners, following):
                steps = int(np.ceil(np.linalg.norm(b - a) * 3)) + 1
                cells = np.clip(np.rint(a + (b - a) * np.linspace(0.0, 1.0, steps)[:, None]).astype(int), 0, last)
                mask[cells[:, 0], cells[:, 1]] = True
    return mask


def _clip(polygon: np.ndarray, height: float, above: bool) -> np.ndarray:
    """The part of a polygon above (or below) a height."""

    side = (polygon[:, 2] - height) * (1.0 if above else -1.0) if len(polygon) else np.zeros(0)
    out = []
    for k, point in enumerate(polygon):
        following = (k + 1) % len(polygon)
        if side[k] >= 0:
            out.append(point)
        if (side[k] >= 0) != (side[following] >= 0):
            out.append(point + (polygon[following] - point) * side[k] / (side[k] - side[following]))
    return np.array(out).reshape(-1, 3)


class _Plan:
    """The ship seen from above: its faces, and a raster whose rows run along the hull."""

    def __init__(self, points: np.ndarray, triangles: np.ndarray) -> None:
        span = np.ptp(points[:, :2], axis=0)
        self.along = int(np.argmax(span))
        self.across = 1 - self.along
        self.size = float(span[self.along])
        self.cell = DECK_CELL * self.size
        self.low = points[:, :2].min(axis=0) - 4 * self.cell
        self.shape = (int(np.ceil(span[self.along] / self.cell)) + 9, int(np.ceil(span[self.across] / self.cell)) + 9)
        self.middle = (points[:, :2].min(axis=0) + points[:, :2].max(axis=0)) / 2
        self.corners = points[triangles]
        normal = np.cross(self.corners[:, 1] - self.corners[:, 0], self.corners[:, 2] - self.corners[:, 0])
        self.area = np.linalg.norm(normal, axis=1) / 2
        self.rise = normal[:, 2] / np.maximum(2 * self.area, 1e-12)
        self.height = self.corners[:, :, 2].mean(axis=1)

    def grid(self, points: np.ndarray) -> np.ndarray:
        order = [self.along, self.across]
        return (points[..., order] - self.low[order]) / self.cell

    def cover(self, faces: np.ndarray, edges: bool = False) -> np.ndarray:
        return _fill([self.grid(self.corners[f]) for f in faces], self.shape, edges)


def _outline(plan: _Plan, main: float) -> np.ndarray:
    """The cells the hull's bulwarks and sides take at deck height. Ropes are left out (an outboard rope must not fence
    in open air), and so is the flare of the sides below: water seen past the rail is no hole."""

    top, bottom = main + DECK_REACH * plan.size, main - DECK_REACH * plan.size / 2
    longest = np.linalg.norm(plan.corners - np.roll(plan.corners, 1, axis=1), axis=2).max(axis=1)
    wide = 2 * plan.area / np.maximum(longest, 1e-12) > ROPE_WIDTH * plan.size
    heights = plan.corners[:, :, 2]
    walls = np.flatnonzero(wide & (heights.max(axis=1) > bottom) & (heights.min(axis=1) < top))
    return _fill([plan.grid(_clip(_clip(plan.corners[f], top, False), bottom, True)) for f in walls], plan.shape, True)


def _holes(plan: _Plan, flat: np.ndarray, main: float) -> Tuple[np.ndarray, np.ndarray]:
    """(the see-through cells inside the hull, the cells of open air around the ship)."""

    # what closes the view down: the deck and what stands on it, and every level surface above. A sail over a hole
    # does not, since the camera looks in under it.
    low = (plan.corners[:, :, 2].max(axis=1) < main + DECK_REACH * plan.size)
    floor = (plan.rise > 0.5) & (plan.corners[:, :, 2].min(axis=1) > 0) & (low | flat)
    covered = plan.cover(np.flatnonzero(floor))
    solid = _outline(plan, main) | covered
    border = np.zeros(plan.shape, dtype=bool)
    border[0, :] = border[-1, :] = True
    border[:, 0] = border[:, -1] = True
    outside = _flood(border & ~solid, ~solid)
    holes = ~covered & ~outside
    # a seam under two cells wide lets nothing through; a wider hole keeps its narrow tips
    block = holes[1:, 1:] & holes[:-1, 1:] & holes[1:, :-1] & holes[:-1, :-1]
    broad = np.zeros_like(holes)
    for r, c in ((0, 0), (0, 1), (1, 0), (1, 1)):
        broad[r:r + block.shape[0], c:c + block.shape[1]] |= block
    return holes & _grow(broad, 2), outside


def _beside(plan: _Plan, flat: np.ndarray, region: np.ndarray, main: float) -> Optional[Tuple[float, List[int]]]:
    """(the level of the floor round a hole, the level faces there), or None for open air with no floor round it (the
    eye of a rope coil, the fork of a stem)."""

    near = _grow(region, 3)
    found = []
    for f in np.flatnonzero(flat & (plan.corners[:, :, 2].max(axis=1) < main + 2 * DECK_REACH * plan.size)):
        box = plan.grid(plan.corners[f])
        low, high = np.floor(box.min(axis=0)).astype(int), np.ceil(box.max(axis=0)).astype(int) + 1
        if not near[max(low[0], 0):high[0], max(low[1], 0):high[1]].any():
            continue
        touching = int((_fill([box], plan.shape, True) & near).sum())
        if touching:
            found.append((touching, int(f)))
    if not found:
        return None
    ring = near & ~region
    floored = ring & plan.cover(np.array([f for _, f in found]))
    if floored.sum() < DECK_BESIDE * ring.sum():
        return None
    level = float(plan.height[max(found, key=lambda b: b[0] * plan.area[b[1]])[1]])
    return level, [f for _, f in found]


def _strips(reach: np.ndarray) -> List[Tuple[int, int, int, int]]:
    """Rectangles (first row, past row, first column, past column) over the cells: a rectangle grows by a row whose run
    differs by a cell at most from every run in it."""

    strips: List[List[int]] = []  # first row, past row, earliest start, latest end, latest start, earliest end
    for row in np.flatnonzero(reach.any(axis=1)):
        line = np.flatnonzero(reach[row])
        for run in np.split(line, np.flatnonzero(np.diff(line) > 1) + 1):
            a, b = int(run[0]), int(run[-1]) + 1
            for s in strips:
                if s[1] == row and max(s[4], a) - min(s[2], a) <= 1 and max(s[3], b) - min(s[5], b) <= 1:
                    s[1:] = [int(row) + 1, min(s[2], a), max(s[3], b), max(s[4], a), min(s[5], b)]
                    break
            else:
                strips.append([int(row), int(row) + 1, a, b, a, b])
    return [(s[0], s[1], s[2], s[3]) for s in strips]


def _move(plan: _Plan, reach: np.ndarray, board: np.ndarray) -> np.ndarray:
    """The smallest move (x, y) that lays the whole sheet on the donor deck's planking, else the one that lays most of
    it there. A move across the beam keeps the planks' run, so it is preferred."""

    cells = np.argwhere(reach)
    middle = plan.low + plan.cell * cells.mean(axis=0)[[plan.along, plan.across]]
    inward_row = 1 if middle[plan.along] < plan.middle[plan.along] else -1
    inward_column = 1 if middle[plan.across] < plan.middle[plan.across] else -1
    rows, columns = plan.shape[0] // 3, plan.shape[1] // 2
    moves = sorted(((r * inward_row, c * inward_column) for r in range(0, rows, 2) for c in range(-columns, columns, 2)),
                   key=lambda m: abs(m[0]) * 2 + abs(m[1]))
    best, most = (0, 0), 0.0
    for step in moves:
        at = cells + step
        if (at < 0).any() or (at >= plan.shape).any():
            continue
        share = float(board[at[:, 0], at[:, 1]].mean())
        if share > most + 0.005:
            best, most = step, share
            if share > 0.995:
                break
    move = np.zeros(2)
    move[plan.along], move[plan.across] = best[0] * plan.cell, best[1] * plan.cell
    return move


def _planking(plan: _Plan, uvs: np.ndarray, donor: int, others: Sequence[int], reach: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """(the donor face's planar texture mapping, the move that puts the sheet over faces in that same mapping)."""

    def flat_points(f: int) -> np.ndarray:
        return np.c_[plan.corners[f][:, :2], np.ones(3)]

    mapping = np.linalg.lstsq(flat_points(donor), uvs[donor], rcond=None)[0]
    planks = [f for f in dict.fromkeys(others) if np.abs(flat_points(f) @ mapping - uvs[f]).max() < PLANK_MATCH]
    return mapping, _move(plan, reach, plan.cover(np.array(planks, dtype=int), True))


def _quad(plan: _Plan, strip: Tuple[int, int, int, int], height: float) -> np.ndarray:
    """A strip's four corners, in the order that faces up."""

    r0, r1, c0, c1 = strip
    quad = np.zeros((4, 3))
    quad[:, plan.along] = plan.low[plan.along] + plan.cell * (np.array([r0, r1, r1, r0]) - 0.5)  # cells are centred
    quad[:, plan.across] = plan.low[plan.across] + plan.cell * (np.array([c0, c0, c1, c1]) - 0.5)
    quad[:, 2] = height
    if np.cross(quad[1] - quad[0], quad[2] - quad[0])[2] < 0:
        quad = quad[[0, 3, 2, 1]]
    return quad


def deck_patches(points: np.ndarray, triangles: np.ndarray, uvs: Optional[np.ndarray] = None):
    """Sheets that close the holes a player sees through in a ship's deck.

    `points` are z-up with the waterline at z 0, `uvs` the texture coordinates of every triangle's corners (n, 3, 2). A
    hole is a part of the plan inside the hull's outline at deck height with no upward surface above the waterline. Each
    gets a flat sheet just under the deck beside it, reaching under that deck and into the hull's side, and takes the
    planking of that deck: the deck face's own mapping, moved to where the same shape lies on deck.

    Returns (vertices, triangles, vertex uvs or None, report)."""

    points, triangles = np.asarray(points, dtype=float), np.asarray(triangles, dtype=np.int64)
    report: dict = {"holes": 0, "open_air": 0, "faces": 0, "sheets": []}
    vertices: List[np.ndarray] = []
    faces: List[List[int]] = []
    mapped: List[np.ndarray] = []

    def result():
        report["faces"] = len(faces)
        return (np.array(vertices).reshape(-1, 3), np.array(faces, dtype=np.int64).reshape(-1, 3),
                None if uvs is None else np.array(mapped).reshape(-1, 2), report)

    if not len(triangles):
        return result()
    plan = _Plan(points, triangles)
    flat = (plan.rise > 0.9) & (plan.corners[:, :, 2].min(axis=1) > 0)
    deck = np.flatnonzero(flat & (plan.area >= DECK_FACE * plan.area[flat].sum()))
    if not len(deck):
        return result()
    main = float(plan.corners[deck[np.argmax(plan.area[deck])], :, 2].max())
    holes, outside = _holes(plan, flat, main)
    # the parts of one hole that a post or a rope divides are one hole
    for group in _regions(_grow(holes, 2)):
        region = group & holes
        if region.sum() < (DECK_SPECK / DECK_CELL) ** 2:
            continue
        beside = _beside(plan, flat, region, main)
        if beside is None:
            report["open_air"] += 1
            continue
        level, near = beside
        reach_of_level = DECK_REACH * plan.size
        height = min(float(plan.corners[f, :, 2].min()) for f in near
                     if abs(plan.height[f] - level) < reach_of_level) - DECK_SINK * plan.size
        reach = region
        for _ in range(DECK_OVERLAP):  # under the deck and into the side: never into the open air outside the hull
            reach = _spread(reach) & ~outside
        quads = [_quad(plan, strip, height) for strip in _strips(reach)]
        sheet = {"height": round(height, 4), "quads": len(quads),
                 "centre": [round(float(v), 3) for v in np.mean([q.mean(axis=0) for q in quads], axis=0)[:2]]}
        if uvs is not None:
            same = [int(f) for f in deck if abs(plan.height[f] - level) < 2 * reach_of_level] or [int(f) for f in deck]
            donor = max([f for f in same if f in set(near)] or same, key=lambda f: float(plan.area[f]))
            mapping, move = _planking(plan, np.asarray(uvs, dtype=float), donor, near + [int(f) for f in deck], reach)
            sheet["texture_move"] = [round(float(v), 3) for v in move]
        for quad in quads:
            base = len(vertices)
            vertices.extend(quad)
            faces.extend([[base, base + 1, base + 2], [base, base + 2, base + 3]])
            if uvs is not None:
                mapped.extend(np.c_[quad[:, :2] + move, np.ones(4)] @ mapping)
        report["holes"] += 1
        report["sheets"].append(sheet)
    return result()
