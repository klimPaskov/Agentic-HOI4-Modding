"""Tests for `.tools/preview/reference_parts.py`: a drawn window is measured, cut into parts and compared."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "preview"))

try:
	import reference_parts
	from PIL import Image, ImageDraw
except ImportError:  # Pillow or NumPy is missing on this machine
	reference_parts = None


@unittest.skipIf(reference_parts is None, "needs Pillow and NumPy")
class ReferencePartsTest(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		picture = Image.new("RGB", (400, 200), (30, 30, 30))
		draw = ImageDraw.Draw(picture)
		draw.rectangle((40, 40, 239, 99), fill=(80, 60, 40))  # a plate
		draw.rectangle((100, 60, 139, 79), fill=(230, 230, 230))  # the text on it
		draw.rectangle((40, 140, 239, 159), fill=(10, 10, 10))
		draw.rectangle((40, 140, 139, 159), fill=(60, 140, 80))  # a bar, half full
		picture.save(self.root / "reference.png")
		sign = Image.new("RGB", (60, 60), (255, 0, 255))
		ImageDraw.Draw(sign).rectangle((20, 10, 39, 49), fill=(180, 120, 60))
		sign.save(self.root / "sign.png")
		self.parts = self.root / "parts.json"
		self.parts.write_text(json.dumps({"reference": "reference.png", "window": [200, 100], "parts": [
			{"name": "plate", "box": [40, 40, 240, 100], "patch": [{"box": [90, 50, 150, 90], "with": [170, 50, 230, 90]}], "locked": True},
			{"name": "bar", "box": [40, 140, 240, 160], "meter": {"inner": [40, 140, 240, 160], "full": [50, 140, 90, 160],
				"empty": [180, 140, 230, 160], "frames": 5}},
			{"name": "sign", "box": [300, 40, 340, 120], "from": "sign.png", "key": True},
			{"name": "label", "box": [100, 60, 140, 80], "text": "KEY"}]}), encoding="utf-8")

	def run_tool(self, *words):
		return reference_parts.main([str(word) for word in words])

	def test_parts_come_out_in_window_size_without_the_text(self):
		self.assertEqual(self.run_tool("cut", self.parts, "--out", self.root / "out"), 0)
		plate = Image.open(self.root / "out/plate.png")
		self.assertEqual(plate.size, (100, 30))
		self.assertEqual(plate.getpixel((40, 15))[:3], (80, 60, 40))
		self.assertTrue((self.root / "out/plate_locked.png").is_file())
		self.assertFalse((self.root / "out/label.png").exists())
		bar = Image.open(self.root / "out/bar.png")
		self.assertEqual(bar.size, (500, 10))
		self.assertEqual(bar.getpixel((50, 5))[:3], (10, 10, 10))
		self.assertEqual(bar.getpixel((450, 5))[:3], (60, 140, 80))
		sign = Image.open(self.root / "out/sign.png")
		self.assertEqual((sign.size, sign.getpixel((10, 20))), ((20, 40), (180, 120, 60, 255)))

	def test_a_missing_part_is_ranked_first(self):
		render = Image.open(self.root / "reference.png").resize((200, 100))
		render.paste((30, 30, 30), (20, 70, 120, 80))
		render.save(self.root / "render.png")
		rows = reference_parts.compare(self.parts, self.root / "render.png", self.root / "sheet.png")
		self.assertTrue(rows[0].endswith("bar"), rows)
		self.assertEqual(Image.open(self.root / "sheet.png").size, (640, 100))

	def test_text_bounds_are_measured(self):
		grey = reference_parts.np.asarray(Image.open(self.root / "reference.png").convert("L").crop((60, 50, 200, 90))).astype(float)
		self.assertEqual(reference_parts.ink(grey, (60, 50, 200, 90)), (100, 60, 140, 80))

	def test_a_render_of_another_size_is_refused(self):
		self.assertEqual(self.run_tool("compare", self.parts, self.root / "reference.png", "--out", self.root / "sheet.png"), 2)


if __name__ == "__main__":
	unittest.main()
