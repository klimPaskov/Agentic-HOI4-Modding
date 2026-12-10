"""Tests for the image batch review page (`.tools/preview/imagegen_page.py`)."""

import contextlib
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "preview"))

import imagegen_page
import preview

PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc000000301010018dd8db00000000049454e44ae426082")


def manifest(batch, items, schema=1):
	return {"schema": schema, "batch": batch, "updated": "2026-12-10T10:00:00Z", "items": items}


def item(asset, statuses, references, picked=None, regenerations=()):
	candidates = [{"candidate_id": f"{asset}-c{number}", "processed_id": None if status == "generated" else f"{asset}-p{number}",
		"png": f"docs/assets/zz/{asset}-c{number}.png", "status": status, "findings": ["ALPHA_EDGE"] if status == "failed_validation" else [],
		"made_at": "2026-12-10T09:00:00Z"} for number, status in enumerate(statuses, 1)]
	return {"asset_id": asset, "family": "focus_icon", "canvas": "64x64", "brief": f"Brief for {asset}", "candidates": candidates,
		"vanilla_references": list(references), "picked": picked, "regenerations": list(regenerations)}


class ImagegenPageTest(unittest.TestCase):
	def setUp(self):
		self.root = Path(tempfile.mkdtemp(prefix="pvi"))
		self.outside = Path(tempfile.mkdtemp(prefix="pvo"))
		self.addCleanup(shutil.rmtree, self.root, True)
		self.addCleanup(shutil.rmtree, self.outside, True)
		for number in (1, 2):
			for asset in ("lamp", "gate"):
				path = self.root / "docs" / "assets" / "zz" / f"{asset}-c{number}.png"
				path.parent.mkdir(parents=True, exist_ok=True)
				path.write_bytes(PNG)
		(self.outside / "vanilla one.png").write_bytes(PNG)
		(self.root / "gfx").mkdir()
		(self.root / "gfx" / "inside_ref.png").write_bytes(PNG)
		self.batches = self.root / ".hoi4-imagegen" / "batches"
		self.batches.mkdir(parents=True)
		self.store = self.root / preview.STORE

	def write(self, name, data):
		(self.batches / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")

	def two_batches(self):
		self.write("alpha", manifest("alpha", [
			item("lamp", ["generated", "failed_validation"], [str(self.outside / "vanilla one.png"), "gfx/inside_ref.png"]),
			item("gate", ["approved", "installed"], [str(self.outside / "vanilla one.png")], picked="gate-c2",
				regenerations=[{"replaced": "gate-c1", "reason": "too dark", "at": "2026-12-09"}])]))
		self.write("beta", manifest("beta", [item("moon", ["validated"], [])]))
		(self.batches / "alpha.picks.json").write_text("[]", encoding="utf-8")  # a picks file is not a batch

	def run_page(self, *argv):
		with contextlib.redirect_stdout(io.StringIO()):
			return imagegen_page.main(["--root", str(self.root), *argv])

	def page(self):
		return (self.store / "imagegen.html").read_text(encoding="utf-8")

	def test_all_writes_a_section_per_batch_with_every_status(self):
		self.two_batches()
		self.assertEqual(self.run_page("--all"), 0)
		page = self.page()
		self.assertEqual(imagegen_page.batch_names(self.root), ["alpha", "beta"])
		for name in ("alpha", "beta"):
			self.assertIn(f"data-batch='{name}'", page)
		self.assertNotIn("alpha.picks'", page.replace("alpha.picks.json", ""))
		for status in ("generated", "failed_validation", "approved", "installed", "validated"):
			self.assertIn(f"data-kind='{status}'", page)
			self.assertIn(f"<button data-kind='{status}'>", page)
		self.assertIn("GENERATED ASSET", page)
		self.assertIn("ALPHA_EDGE", page)
		self.assertIn("Regenerated earlier: replaced gate-c1, too dark", page)
		self.assertIn("picked in the manifest", page)
		self.assertIn(".hoi4-imagegen/batches/alpha.picks.json", page)
		self.assertIn("apply_picks", page)
		self.assertIn("a.download=name+'.picks.json'", page)
		self.assertIn("lists no base game picture", page)  # beta's moon lists none

	def test_every_img_src_is_relative_to_the_store_and_exists(self):
		self.two_batches()
		self.run_page("--all")
		sources = re.findall(r"<img[^>]* src='([^']*)'", self.page())
		self.assertGreaterEqual(len(sources), 9)
		for src in sources:
			self.assertFalse(src.startswith(("/", "\\", "file:")) or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", src), src)
			self.assertTrue((self.store / src.replace("%20", " ")).resolve().is_file(), src)
		# The vanilla picture outside the mod was copied into the store, the one inside the mod was linked.
		self.assertTrue(any(src.startswith("imagegen/alpha/") for src in sources))
		self.assertIn("../../gfx/inside_ref.png", sources)
		self.assertIn("../../docs/assets/zz/lamp-c1.png", sources)
		self.assertNotIn(str(self.outside).replace("\\", "/"), self.page().replace("\\", "/"))

	def test_unknown_schema_is_an_error_on_the_page_not_a_crash(self):
		self.write("old", manifest("old", [], schema=7))
		self.write("good", manifest("good", [item("lamp", ["generated"], [])]))
		(self.batches / "broken.json").write_text("{not json", encoding="utf-8")
		self.assertEqual(self.run_page("--all"), 0)
		page = self.page()
		self.assertIn("has schema 7", page)
		self.assertIn("is not valid JSON", page)
		self.assertIn("class='batch error'", page)
		self.assertIn("data-batch='good'", page)
		self.assertNotIn("data-batch='old'", page)

	def test_one_batch_keeps_the_others_on_the_page(self):
		self.two_batches()
		self.assertEqual(self.run_page("--batch", "alpha"), 0)
		self.assertNotIn("data-batch='beta'", self.page())
		self.assertEqual(self.run_page("--batch", "beta"), 0)
		self.assertIn("data-batch='alpha'", self.page())
		self.assertIn("data-batch='beta'", self.page())
		(self.batches / "alpha.json").unlink()
		self.assertEqual(self.run_page("--batch", "beta"), 0)
		self.assertNotIn("data-batch='alpha'", self.page())

	def test_bad_input_is_refused(self):
		with unittest.mock.patch("sys.stderr"):
			self.assertEqual(self.run_page("--batch", "nope"), 1)
			self.assertEqual(self.run_page("--batch", "../x"), 1)
		self.assertFalse((self.store / "imagegen.html").exists())

	def test_text_is_escaped(self):
		data = manifest("alpha", [item("lamp", ["generated"], [])])
		data["items"][0]["brief"] = "<script>alert(1)</script>"
		self.write("alpha", data)
		self.run_page("--all")
		self.assertNotIn("<script>alert(1)", self.page())

	def test_tabs_link_each_other_once_both_pages_exist(self):
		self.two_batches()
		self.run_page("--all")
		self.assertNotIn("<nav", self.page())  # a single page has no tab bar
		preview.write_gallery(self.root, {"schema": preview.SCHEMA, "previews": [], "subjects": {}})
		self.run_page("--all")
		self.assertIn("href='index.html'", self.page())
		self.assertIn("href='imagegen.html' class='on'", self.page())
		self.assertNotIn("prototypes.html", self.page())  # listed only when that page exists
		self.assertIn("href='imagegen.html'", (self.store / "index.html").read_text(encoding="utf-8"))

	def test_zoom_overlay_and_shared_script_are_present(self):
		self.two_batches()
		self.run_page("--all")
		self.assertIn("<div id='zoom'>", self.page())
		self.assertIn("const buttons=", self.page())

	def test_readable_times_counts_findings_and_pick_anyway(self):
		self.two_batches()
		self.run_page("--all")
		page = self.page()
		self.assertIn("made 10 Dec 2026 09:00 UTC", page)
		self.assertIn("updated 10 Dec 2026 10:00 UTC", page)
		self.assertEqual(imagegen_page.when("2026-12-10T20:00:00+02:00"), "10 Dec 2026 18:00 UTC")
		self.assertEqual(imagegen_page.when("soon"), "soon")
		self.assertIn("All (5)", page)
		self.assertIn("Failed Validation (1)", page)
		self.assertIn("the edge is not cleanly transparent", page)
		self.assertIn("Pick anyway", page)
		self.assertIn("Your name (saved with the picks)", page)
		self.assertIn("Base game, for comparison", page)
		self.assertIn("Not happy with these? Ask for new candidates", page)
		self.assertIn("<li>Save the file as <code>.hoi4-imagegen/batches/alpha.picks.json</code>", page)
		self.assertLess(page.index("data-asset='lamp'"), page.index("<div class='picks'>"))  # the picks box follows the assets

	def test_finding_text_uses_the_manifest_message_then_the_kit_wording_then_the_code(self):
		self.assertIn("custom words", imagegen_page.finding_line({"code": "X1", "message": "custom words"}))
		self.assertIn("cut off", imagegen_page.finding_line("GFX-TRUNCATED"))
		self.assertEqual(imagegen_page.finding_line("SOMETHING_NEW"), "SOMETHING_NEW")


if __name__ == "__main__":
	unittest.main()
