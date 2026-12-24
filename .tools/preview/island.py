"""A map picture of a new island in seconds, before the slow map call, and a natural coast for its outline.

`hoi4.map_rewrite` with `preview: true` checks an island, but it takes minutes and its pictures are technical. This tool draws
the same outline on the installed game's own sea and land in the colours of a map, so the user can judge place, size and shape,
and choose between outlines. It writes no map file and proves nothing about provinces or states: the map call does that.
The written map is shown with `hoi4.map_inspect`, `layer: "look"`.

	python -B .tools/preview/island.py docs/mod/map/isle.json --out docs/mod/plan/land.png
	python -B .tools/preview/island.py docs/mod/map/isle.json --natural docs/mod/map/isle.json --out docs/mod/plan/land.png

The JSON is the `geography` of `add_landmass`: {"version": 1, "lands": [{"id", "name", "polygons": [[[x, y], ...]]}]}, x and y
from 0 to 1 over the map. `--natural` gives long straight edges a ragged coast and saves the outline there: build from that
file, so that the map gets the coast the user saw. The same outline and `--seed` give the same coast.
"""

import argparse
import json
import math
import random
import struct
import sys
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib import game

Point = Tuple[float, float]
SEA_LEVEL = 95
SHORTEST = 3.0  # map pixels: a coast finer than this is lost in the province bitmap
SEA = ((24, 52, 74), (38, 76, 98), (74, 122, 138))
LAND = ((116, 133, 84), (150, 148, 98), (146, 124, 92), (206, 200, 190))
NEW_LAND = ((128, 150, 88), (164, 164, 104), (156, 134, 98), (214, 208, 196))
COAST = (28, 34, 34)
NEW_COAST = (250, 226, 150)


class Bitmap:
	"""Rows of an uncompressed 8 or 24 bit BMP, read one at a time: the game's maps are too large to hold for a crop."""

	def __init__(self, path: Path) -> None:
		self.file = path.open("rb")
		head = self.file.read(54)
		self.offset, _, self.width, height, _, self.bits, packed = struct.unpack("<IIiiHHI", head[10:34])
		if head[:2] != b"BM" or packed or self.bits not in (8, 24):
			raise SystemExit(f"island: {path} is not an uncompressed 8 or 24 bit BMP")
		self.height, self.bottom_up = abs(height), height > 0
		self.stride = (self.width * self.bits // 8 + 3) & ~3

	def row(self, y: int, left: int, count: int) -> bytes:
		"""`count` pixels of row `y` from `left`, wrapped around the date line. A row outside the map is its edge row."""
		y = min(max(y, 0), self.height - 1)
		self.file.seek(self.offset + self.stride * (self.height - 1 - y if self.bottom_up else y))
		line, size = self.file.read(self.stride), self.bits // 8
		return b"".join(line[x % self.width * size:x % self.width * size + size] for x in range(left, left + count))


def crosses(a: Point, b: Point, c: Point, d: Point) -> bool:
	def side(p: Point, q: Point, r: Point) -> float:
		return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
	return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def tangled(ring: Sequence[Point]) -> bool:
	edges = [(ring[i - 1], ring[i]) for i in range(len(ring))]
	return any(crosses(*edges[i], *edges[j]) for i in range(len(edges)) for j in range(i + 2, len(edges)))


def split(a: Point, b: Point, strength: float, dice: random.Random) -> List[Point]:
	"""An edge broken again and again near its middle, each time pushed to one side. The end point is left out."""
	if math.dist(a, b) < 2 * SHORTEST:
		return [a]
	push, at = dice.uniform(-strength, strength), dice.uniform(0.4, 0.6)
	middle = (a[0] + (b[0] - a[0]) * at - (b[1] - a[1]) * push, a[1] + (b[1] - a[1]) * at + (b[0] - a[0]) * push)
	return split(a, middle, strength, dice) + split(middle, b, strength, dice)


def ragged(ring: Sequence[Point], seed: int) -> List[Point]:
	"""The ring with bays and headlands on every long edge. Gentler until no two edges cross."""
	for strength in (0.24, 0.17, 0.11, 0.06):
		dice = random.Random(seed)
		found = [point for i in range(len(ring)) for point in split(ring[i], ring[(i + 1) % len(ring)], strength, dice)]
		if not tangled(found):
			return found
	return list(ring)


def polygons(geography: Dict[str, Any], width: int, height: int) -> List[List[Point]]:
	lands = geography.get("lands")
	if not isinstance(lands, list) or not lands:
		raise SystemExit("island: the file has no `lands`; it must be the `geography` of `add_landmass`")
	return [[(float(x) * width, float(y) * height) for x, y in ring] for land in lands for ring in land["polygons"]]


def filled(rings: Sequence[Sequence[Point]], left: float, top: float, scale: int, columns: int, rows: int) -> List[bytearray]:
	"""1 where a picture pixel lies in a ring."""
	mask = [bytearray(columns) for _ in range(rows)]
	for ring in rings:
		for row in range(rows):
			y = top + (row + 0.5) / scale
			cuts = sorted(a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
				for a, b in ((ring[i - 1], ring[i]) for i in range(len(ring))) if (a[1] > y) != (b[1] > y))
			for start, end in zip(cuts[::2], cuts[1::2]):
				first, last = max(0, math.ceil((start - left) * scale - 0.5)), min(columns, math.ceil((end - left) * scale - 0.5))
				if last > first:
					mask[row][first:last] = b"\x01" * (last - first)
	return mask


def blurred(field: Sequence[Sequence[float]], radius: int) -> List[List[float]]:
	"""The field after two box blurs, edges repeated: a slope without steps."""
	def pass_over(lines: Sequence[Sequence[float]]) -> List[List[float]]:
		done = []
		for line in lines:
			padded = [line[0]] * (radius + 1) + list(line) + [line[-1]] * radius
			total, sums = 0.0, [0.0]
			for value in padded:
				total += value
				sums.append(total)
			done.append([(sums[i + 2 * radius + 2] - sums[i + 1]) / (2 * radius + 1) for i in range(len(line))])
		return done
	for _ in range(2):
		field = pass_over([list(column) for column in zip(*pass_over(field))])
		field = [list(column) for column in zip(*field)]
	return [list(line) for line in field]


def noise(seed: int) -> Any:
	dice = random.Random(seed)
	grid = [[dice.random() for _ in range(64)] for _ in range(64)]

	def at(x: float, y: float) -> float:
		i, j = int(x), int(y)
		u, v = x - i, y - j
		u, v = u * u * (3 - 2 * u), v * v * (3 - 2 * v)
		a, b, c, d = grid[j % 64][i % 64], grid[j % 64][(i + 1) % 64], grid[(j + 1) % 64][i % 64], grid[(j + 1) % 64][(i + 1) % 64]
		return (a * (1 - u) + b * u) * (1 - v) + (c * (1 - u) + d * u) * v
	return at


def signed(value: int) -> int:
	value &= 0xFFFFFFFF
	return value - (1 << 32) if value >> 31 else value


def lattice(seed: int, x: int, y: int) -> float:
	mixed = signed(signed(x * 374761393) + signed(y * 668265263) + signed(seed * 982451653))
	mixed = signed((mixed ^ ((mixed & 0xFFFFFFFF) >> 13)) * 1274126177)
	return ((mixed ^ ((mixed & 0xFFFFFFFF) >> 16)) & 0xFFFFFFFF) / 4294967296


def moisture(seed: int, x: float, y: float, wave: float) -> float:
	"""How wet `add_landmass` makes a map pixel. It depends on the seed and the place alone, not on `look`."""
	total, weight = 0.0, 0.0
	for octave in range(4):
		part, step = 0.5 ** octave, 2 ** octave / wave
		i, j = math.floor(x * step), math.floor(y * step)
		u, v = x * step - i, y * step - j
		u, v = u * u * (3 - 2 * u), v * v * (3 - 2 * v)
		a, b, c, d = (lattice(seed + 7919 + octave * 101, i + di, j + dj) for di, dj in ((0, 0), (1, 0), (0, 1), (1, 1)))
		total += part * ((a * (1 - u) + b * u) * (1 - v) + (c * (1 - u) + d * u) * v)
		weight += part
	return total / weight


def green_seed(rings: Sequence[Sequence[Point]], size: Bitmap) -> int:
	"""The first `seed` of `add_landmass` that gives plains and forests side by side: below 0.42 it makes desert, above 0.5 forest."""
	xs, ys = [x for ring in rings for x, _ in ring], [y for ring in rings for _, y in ring]
	left, top, step = math.floor(min(xs)), math.floor(min(ys)), 6
	columns, rows = math.ceil(max(xs)) - left + 1, math.ceil(max(ys)) - top + 1
	mask = filled(rings, left, top, 1, columns, rows)
	places = [(left + x, top + y) for y in range(0, rows, step) for x in range(0, columns, step) if mask[y][x]] or [(xs[0], ys[0])]
	wave = max(size.width, size.height) / 6 * 0.8

	def distance(seed: int) -> float:
		values = [moisture(seed, x, y, wave) for x, y in places]
		dry, woods = sum(value < 0.43 for value in values) / len(values), sum(value > 0.5 for value in values) / len(values)
		return dry * 10 + abs(woods - 0.45)
	return min(range(1, 41), key=distance)


def shade(colors: Sequence[Tuple[int, int, int]], position: float, light: float) -> bytes:
	position = min(max(position, 0.0), 0.999) * (len(colors) - 1)
	low, part = colors[int(position)], position - int(position)
	high = colors[int(position) + 1]
	return bytes(min(255, max(0, int((a + (b - a) * part) * light))) for a, b in zip(low, high))


def between(field: Sequence[Sequence[float]], x: int, y: int, u: float, v: float) -> float:
	"""The value a part `u`, `v` of the way from one map pixel to the next."""
	return (field[y][x] * (1 - u) + field[y][x + 1] * u) * (1 - v) + (field[y + 1][x] * (1 - u) + field[y + 1][x + 1] * u) * v


def draw(maps: Path, rings: Sequence[Sequence[Point]], area: Tuple[int, int, int, int], scale: int, seed: int) -> List[bytes]:
	"""RGB rows of the picture. `area` is left, top, width and height in map pixels."""
	left, top, width, height = area
	columns = width * scale
	source = Bitmap(maps / "heightmap.bmp")
	ground = [source.row(top + y, left, width + 1) for y in range(height + 1)]
	coarse = filled(rings, left, top, 1, width + 1, height + 1)
	mask = filled(rings, left, top, scale, columns, height * scale)
	hills = noise(seed)
	# The new land rises from its coast to invented hills. The sea is lighter near any coast, as the game draws it.
	rise = [[max(0.0, (value - 0.45) / 0.55) for value in line] for line in blurred(coarse, 5)]
	relief = [[SEA_LEVEL + 4 + 70 * rise[y][x] * hills(x / 11, y / 11) + 10 * hills(x / 3.5, y / 3.5) if rise[y][x] or coarse[y][x] else float(ground[y][x])
		for x in range(width + 1)] for y in range(height + 1)]
	shelf = blurred([[1.0 if coarse[y][x] or ground[y][x] >= SEA_LEVEL else 0.0 for x in range(width + 1)] for y in range(height + 1)], 7)
	lines: List[bytes] = []
	above: List[float] = []
	for row in range(height * scale):
		line, now = bytearray(), []
		y, v = divmod(row, scale)
		v = v / scale
		for column in range(columns):
			x, u = divmod(column, scale)
			u = u / scale
			new = bool(mask[row][column])
			level = between(relief, x, y, u, v)
			now.append(level)
			slope = (level - (now[column - 1] if column else level)) + (level - (above[column] if above else level))
			light = 1 + min(0.4, max(-0.4, slope * 0.045 * scale))
			if new and edge(mask, row, column):
				pixel = bytes(NEW_COAST)
			elif new:
				pixel = shade(NEW_LAND, (level - SEA_LEVEL) / 80, light)
			elif ground[y][x] < SEA_LEVEL:
				pixel = shade(SEA, between(shelf, x, y, u, v) * 2.2, 1.0)
			elif shore(ground, x, y, column % scale, row % scale, scale):
				pixel = bytes(COAST)
			else:
				pixel = shade(LAND, (level - SEA_LEVEL) / 110, light)
			line += pixel
		above = now
		lines.append(bytes(line))
	return lines


def edge(mask: Sequence[bytearray], row: int, column: int) -> bool:
	"""Whether this pixel of the new land touches the sea."""
	return any(not (0 <= row + dy < len(mask) and 0 <= column + dx < len(mask[0]) and mask[row + dy][column + dx])
		for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))


def shore(ground: Sequence[bytes], x: int, y: int, u: int, v: int, scale: int) -> bool:
	"""Whether this picture pixel is the rim of a land pixel that touches the game's sea."""
	return (u == 0 and x > 0 and ground[y][x - 1] < SEA_LEVEL or v == 0 and y > 0 and ground[y - 1][x] < SEA_LEVEL
		or u == scale - 1 and ground[y][x + 1] < SEA_LEVEL or v == scale - 1 and ground[y + 1][x] < SEA_LEVEL)


def png(lines: Sequence[bytes]) -> bytes:
	def chunk(kind: bytes, data: bytes) -> bytes:
		return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
	head = struct.pack(">IIBBBBB", len(lines[0]) // 3, len(lines), 8, 2, 0, 0, 0)
	return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + line for line in lines), 6)) + chunk(b"IEND", b"")


def main(argv: Optional[Sequence[str]] = None) -> int:
	parser = argparse.ArgumentParser(prog="island.py", description=(__doc__ or "").split("\n\n")[0])
	parser.add_argument("geography", type=Path, help="JSON with the `geography` of `add_landmass`")
	parser.add_argument("--out", type=Path, required=True, help="the PNG to write")
	parser.add_argument("--natural", type=Path, metavar="JSON", help="give straight edges a natural coast and save the outline here")
	parser.add_argument("--map", type=Path, help="the map folder the island is drawn on; default: the installed game's")
	parser.add_argument("--margin", type=int, default=100, help="map pixels shown around the island")
	parser.add_argument("--scale", type=int, default=4, help="picture pixels for one map pixel")
	parser.add_argument("--seed", type=int, default=1, help="another number gives another coast")
	arguments = parser.parse_args(argv)
	maps = arguments.map or game.game_dir() / "map"
	if not (maps / "heightmap.bmp").is_file():
		raise SystemExit(f"island: {maps} has no heightmap.bmp")
	size = Bitmap(maps / "heightmap.bmp")
	geography = json.loads(arguments.geography.read_text(encoding="utf-8"))
	rings = polygons(geography, size.width, size.height)
	if arguments.natural:
		for land in geography["lands"]:
			land["polygons"] = [[[round(x / size.width, 6), round(y / size.height, 6)]
				for x, y in ragged(ring, arguments.seed)] for ring in polygons({"lands": [land]}, size.width, size.height)]
		arguments.natural.write_bytes((json.dumps(geography) + "\n").encode("utf-8"))  # write_text takes no newline before Python 3.10
		rings = polygons(geography, size.width, size.height)
	xs, ys = [x for ring in rings for x, _ in ring], [y for ring in rings for _, y in ring]
	left, top = int(min(xs)) - arguments.margin, max(0, int(min(ys)) - arguments.margin)
	area = (left, top, int(max(xs)) + arguments.margin - left, min(size.height, int(max(ys)) + arguments.margin) - top)
	arguments.out.parent.mkdir(parents=True, exist_ok=True)
	arguments.out.write_bytes(png(draw(maps, rings, area, max(1, arguments.scale), arguments.seed)))
	print(f"{arguments.out.as_posix()}: {max(xs) - min(xs):.0f} by {max(ys) - min(ys):.0f} map pixels, {len(rings)} pieces of land. "
		"A sketch of place, size and shape: the hills are invented, provinces and states come from the map call.")
	print(f"For green land with plains and forests here, put \"seed\": {green_seed(rings, size)} into the `add_landmass` operation. "
		"Without it the tool rolls the ground for the place, and a whole island can come out as desert.")
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
