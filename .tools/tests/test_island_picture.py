"""The fast picture of a new island: the coast it draws is the coast it saves."""

import json
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "preview"))

import island

WIDTH, HEIGHT = 240, 160
RING = [[0.4, 0.35], [0.6, 0.35], [0.62, 0.65], [0.38, 0.65]]


def bitmap(path, bits, value):
	stride = (WIDTH * bits // 8 + 3) & ~3
	rows = b"".join(b"".join(value(x, y) for x in range(WIDTH)).ljust(stride, b"\0") for y in range(HEIGHT - 1, -1, -1))
	path.write_bytes(b"BM" + struct.pack("<IIIIiiHHIIiiII", 0, 0, 54, 40, WIDTH, HEIGHT, 1, bits, 0, len(rows), 0, 0, 0, 0) + rows)


class IslandPicture(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		bitmap(self.root / "heightmap.bmp", 8, lambda x, y: bytes([120 if x > 200 else 89]))
		bitmap(self.root / "provinces.bmp", 24, lambda x, y: bytes([x // 20, y // 20, 7]))
		self.shape = self.root / "isle.json"
		self.shape.write_text(json.dumps({"version": 1, "lands": [{"id": "isle", "name": "Isle", "polygons": [RING]}]}), encoding="utf-8")

	def picture(self, *arguments):
		out = self.root / "land.png"
		self.assertEqual(island.main([*map(str, arguments), "--map", str(self.root), "--out", str(out), "--margin", "30", "--scale", "2"]), 0)
		data = out.read_bytes()
		width, height = struct.unpack(">II", data[16:24])
		start = data.index(b"IDAT")
		pixels = zlib.decompress(data[start + 4:start + 4 + struct.unpack(">I", data[start - 4:start])[0]])
		return width, height, lambda x, y: tuple(pixels[y * (width * 3 + 1) + 1 + x * 3:][:3])

	def test_the_island_stands_in_the_sea_at_its_place(self):
		width, height, at = self.picture(self.shape)
		self.assertEqual((width, height), (234, 216))
		self.assertGreater(at(width // 2, height // 2)[1], at(width // 2, height // 2)[2], "land in the middle")
		self.assertGreater(at(4, 4)[2], at(4, 4)[0], "sea at the corner")

	def test_a_natural_coast_is_saved_repeats_and_never_crosses_itself(self):
		first, second = self.root / "a.json", self.root / "b.json"
		self.picture(self.shape, "--natural", first)
		self.picture(self.shape, "--natural", second)
		self.assertEqual(first.read_bytes(), second.read_bytes(), "the user gets the coast that was shown")
		ring = json.loads(first.read_text(encoding="utf-8"))["lands"][0]["polygons"][0]
		self.assertGreater(len(ring), 30)
		self.assertFalse(island.tangled(ring))
		self.assertTrue(all(0.3 < x < 0.7 and 0.25 < y < 0.75 for x, y in ring))

	def test_the_written_map_is_drawn_without_an_outline(self):
		width, height, at = self.picture("--at", "205,80", "--built", self.root)
		self.assertEqual((width, height), (120, 120))
		self.assertGreater(at(width - 5, height // 2)[1], at(width - 5, height // 2)[2])
		middle = self.picture(self.shape, "--built", self.root)
		red, _green, blue = middle[2](middle[0] // 2, middle[1] // 2)
		self.assertGreater(blue, red, "only what the files hold, not the outline")


if __name__ == "__main__":
	unittest.main()
