"""Tests for the preview store, its labels, the self-check rules and the gallery (`.tools/preview/preview.py`)."""

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "preview"))

import preview

try:
	from PIL import Image
except ImportError:  # the labelled copy falls back to a plain copy without Pillow
	Image = None


def element(element_id, name, kind, x, y, w, h, parent=None, **extra):
	found = {"id": element_id, "name": name, "elementType": kind, "rect": {"x": x, "y": y, "width": w, "height": h}, "visible": True}
	if parent:
		found["parentId"] = parent
	found.update(extra)
	return found


def frame(element_id, parent, x, y, w, h):
	return element(element_id, f"{parent}_bg", "background", x, y, w, h, parent, spriteRenderMode="cornered-tile")


def text(lines):
	return {"text": {"fixedSize": True, "lines": ["word"] * lines, "measuredWidth": 50, "measuredHeight": 16 * lines}}


def faulty_layout():
	"""A window with two framed panels: bars on the frame, mismatched icons, ragged text and cut-off text."""
	elements = [element("w", "win", "containerWindowType", 0, 0, 400, 300), frame("wb", "w", 0, 0, 400, 300),
		# Full-bleed art on the root window's own frame is allowed, as in the base game's windows.
		element("art", "header_art", "iconType", 0, 0, 400, 40, "w")]
	for index, (token, icon, lines) in enumerate((("east", (60, 60), 2), ("west", (74, 56), 3))):
		x = 20 + index * 190
		panel = f"p{index}"
		elements += [
			element(panel, f"tc_{token}_panel", "containerWindowType", x, 50, 180, 200, "w"), frame(f"{panel}b", panel, x, 50, 180, 200),
			element(f"{panel}i", f"tc_{token}_icon", "iconType", x + 60, 60, *icon, panel),
			element(f"{panel}r", f"tc_{token}_bar", "iconType", x + 1, 130, 178, 16, panel),
			element(f"{panel}t", f"tc_{token}_tier", "instantTextboxType", x + 10, 150, 160, 60, panel, **text(lines)),
		]
	elements.append(element("cut", "summary", "instantTextboxType", 20, 260, 360, 10, "w", **text(1)))
	return {"scene": {"elements": elements}}


def write_png(path, size=(120, 80)):
	if Image is None:
		# A valid 1x1 PNG, enough for the store when Pillow is missing.
		path.write_bytes(bytes.fromhex(
			"89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"))
	else:
		image = Image.new("RGB", size, (30, 60, 90))
		# A light block, so the picture is not blank (a blank reference is refused).
		image.paste((200, 180, 120), (size[0] // 4, size[1] // 4, size[0] // 2, size[1] // 2))
		image.save(path)
	return path


COMPARED = tuple(part for row in ("Title | centred, 18 px | centred, 18 px", "Frame | brass border | brass border",
	"Icons | one painted set | one painted set", "Text contrast | light on dark | light on dark",
	"Spacing | even gaps | even gaps") for part in ("--compare", row))


class PreviewTestCase(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory()
		self.root = Path(self.temp.name)
		self.image = write_png(self.root / "render.png")

	def tearDown(self):
		self.temp.cleanup()

	def run_tool(self, *arguments):
		out, err = io.StringIO(), io.StringIO()
		with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
			code = preview.main(["--root", str(self.root), *arguments])
		return code, out.getvalue() + err.getvalue()

	def add(self, *extra, kind="rendered", subject="council", surface="focus"):
		return self.run_tool("add", "--subject", subject, "--surface", surface, "--kind", kind, "--file", str(self.image),
			"--title", "Council window", *extra)

	def review(self, preview_id, *extra, by="fresh-reviewer"):
		clear = [str(n) for n in range(1, len(preview.DEFECTS) + 1)]
		return self.run_tool("review", preview_id, "--by", by, "--clear", *clear, *(extra or ("--none-worse",)), *(COMPARED if not extra or "--none-worse" in extra else ()))

	def manifest(self):
		return json.loads((self.root / ".hoi4-agent" / "previews" / "manifest.json").read_text(encoding="utf-8"))


class AddTests(PreviewTestCase):
	def test_add_records_kind_intent_and_ignores_itself(self):
		code, output = self.add("--expect", "four cards", "--expect", "no overflow", "--tool", "hoi4.gui_render")
		self.assertEqual(code, 0, output)
		record = self.manifest()["previews"][0]
		self.assertEqual((record["id"], record["kind"], record["status"]), ("p001", "rendered", "unchecked"))
		self.assertEqual([item["text"] for item in record["expect"]], ["four cards", "no overflow"])
		self.assertTrue((self.root / ".hoi4-agent" / "previews" / record["shown"]).is_file())
		self.assertEqual((self.root / ".hoi4-agent" / "previews" / ".gitignore").read_text(encoding="utf-8").splitlines()[-1], "*")
		self.assertIn("OFFLINE RENDER", (self.root / ".hoi4-agent" / "previews" / "index.html").read_text(encoding="utf-8"))

	@unittest.skipIf(Image is None, "Pillow is not installed")
	def test_shown_copy_carries_a_kind_band_above_the_unchanged_picture(self):
		self.add("--expect", "x")
		shown = Image.open(self.root / ".hoi4-agent" / "previews" / "shown" / "p001.png")
		self.assertEqual(shown.width, 120)
		self.assertGreater(shown.height, 80)
		self.assertEqual(shown.getpixel((2, 2))[:3], preview.KIND_COLOURS["rendered"])
		self.assertEqual(shown.getpixel((60, shown.height - 40))[:3], (30, 60, 90))

	def test_intent_is_required_except_for_in_game_captures(self):
		code, output = self.add()
		self.assertEqual(code, 1)
		self.assertIn("--expect", output)

	def test_in_game_kind_needs_a_capture_tool_and_a_capture_tool_needs_in_game(self):
		code, output = self.add("--tool", "hoi4.gui_render", kind="in-game")
		self.assertEqual(code, 1)
		self.assertIn("in-game preview needs", output)
		code, output = self.add("--expect", "x", "--tool", "hoi4_screenshot", kind="rendered")
		self.assertEqual(code, 1)
		self.assertIn("use --kind in-game", output)
		code, output = self.add("--tool", "hoi4_screenshot", kind="in-game")
		self.assertEqual(code, 0, output)
		self.assertEqual(self.manifest()["subjects"]["council"]["inGame"]["state"], "captured")

	def test_bad_subject_and_missing_file_are_refused(self):
		code, _ = self.run_tool("add", "--subject", "Bad Name", "--kind", "concept", "--file", str(self.image), "--title", "t", "--expect", "x")
		self.assertEqual(code, 1)
		code, output = self.run_tool("add", "--subject", "s", "--kind", "concept", "--file", "missing.png", "--title", "t", "--expect", "x")
		self.assertEqual(code, 1)
		self.assertIn("no file", output)


class AgentToolsLinkTests(PreviewTestCase):
	def test_link_resolves_to_the_stored_file_with_the_matching_hash(self):
		sha = hashlib.sha256(self.image.read_bytes()).hexdigest()
		storage = self.root / "storage"
		stored = storage / "mod_x" / "artifacts" / sha[:2] / sha / "window.png"
		stored.parent.mkdir(parents=True)
		stored.write_bytes(self.image.read_bytes())
		config = self.root / "config.json"
		config.write_text(json.dumps({"workspaceStorageRoot": str(storage)}), encoding="utf-8")
		link = f"hoi4-agent://workspace/mod_x/artifact/{sha}/{'0' * 64}/window.png"
		with unittest.mock.patch.dict(os.environ, {"HOI4_AGENT_CONFIG": str(config)}):
			self.assertEqual(preview.resolve_link(link, self.root), stored)
			stored.write_bytes(b"changed")
			with self.assertRaises(preview.Refused):
				preview.resolve_link(link, self.root)

	def store_artifact(self, data_home, name, content):
		sha = hashlib.sha256(content).hexdigest()
		stored = data_home / "hoi4-agent-tools" / "workspaces" / "auto_mod" / "artifacts" / sha[:2] / sha / name
		stored.parent.mkdir(parents=True, exist_ok=True)
		stored.write_bytes(content)
		return f"hoi4-agent://workspace/auto_mod/artifact/{sha}/{'0' * 64}/{name}"

	def test_links_resolve_in_the_data_folder_the_mods_mcp_json_gives_agent_tools(self):
		# A harness or Setup can start Agent Tools with its own data folder, which this process does not share.
		data_home = self.root / "server-data"
		(self.root / ".mcp.json").write_text(json.dumps({"mcpServers": {"hoi4_agent_tools": {
			"command": "hoi4-agent-tools", "env": {"XDG_DATA_HOME": str(data_home)}}}}), encoding="utf-8")
		window = self.store_artifact(data_home, "win-cropped.png", self.image.read_bytes())
		reference = self.store_artifact(data_home, "ref-cropped.png", write_png(self.root / "ref.png", (90, 60)).read_bytes())
		layout = self.store_artifact(data_home, "win-layout.json", json.dumps(faulty_layout()).encode("utf-8"))
		with unittest.mock.patch.dict(os.environ, {"HOI4_AGENT_CONFIG": str(self.root / "none.json"), "XDG_DATA_HOME": "",
				"LOCALAPPDATA": ""}):
			code, output = self.run_tool("add", "--subject", "council", "--surface", "gui", "--kind", "rendered", "--change",
				"--tool", "hoi4.gui_render", "--file", window, "--layout", layout, "--reference", reference,
				"--title", "Council", "--expect", "three cards")
		self.assertEqual(code, 0, output)
		self.assertGreater(self.manifest()["previews"][0]["measured"], 0)

	def test_a_blank_reference_is_refused(self):
		blank = self.root / "blank.png"
		if Image is None:
			self.skipTest("Pillow is not installed")
		Image.new("RGB", (200, 100), (26, 30, 42)).save(blank)
		code, output = self.add("--expect", "x", "--reference", str(blank), "--change", surface="gui")
		self.assertEqual(code, 1)
		self.assertIn("is blank", output)

	def test_refusals_say_to_keep_every_other_argument(self):
		code, output = self.add("--expect", "x", "--change", surface="gui")
		self.assertIn("--reference", output)
		self.assertIn("keep every other argument", output)
		code, output = self.add("--expect", "x", "--reference", str(self.image), surface="gui")
		self.assertIn("--change added", output)
		self.assertIn("keep every other argument", output)

	def test_malformed_link_is_refused(self):
		with self.assertRaises(preview.Refused):
			preview.resolve_link("hoi4-agent://workspace/x/other", self.root)


class CheckAndShowTests(PreviewTestCase):
	def test_unchecked_and_failing_previews_cannot_be_shown(self):
		self.add("--expect", "four cards", "--expect", "no overflow", "--change")
		code, output = self.run_tool("show", "p001")
		self.assertEqual(code, 1)
		self.assertIn("unchecked", output)
		code, output = self.run_tool("check", "p001", "--pass", "1")
		self.assertEqual(code, 1)
		self.assertIn("still open: 2", output)
		code, output = self.run_tool("check", "p001", "--pass", "1", "--fail", "2")
		self.assertEqual(code, 1)
		self.assertIn("say what is wrong", output)
		code, output = self.run_tool("check", "p001", "--pass", "1", "--fail", "2:summary overflows")
		self.assertEqual(code, 0, output)
		self.assertEqual(self.manifest()["previews"][0]["status"], "needs-fix")
		self.assertEqual(self.run_tool("show", "p001")[0], 1)

	def test_fixed_revision_is_checked_shown_and_captioned_with_its_kind(self):
		self.add("--expect", "no overflow")
		self.run_tool("check", "p001", "--fail", "1:overflow")
		self.add("--expect", "no overflow", "--revises", "p001", "--note", "Description stretch approximated.")
		self.run_tool("check", "p002", "--pass", "1")
		code, output = self.run_tool("show", "p002")
		self.assertEqual(code, 0, output)
		self.assertIn("Caption: OFFLINE RENDER", output)
		self.assertIn("Description stretch approximated.", output)
		self.assertEqual(self.manifest()["previews"][1]["status"], "shown")
		page = (self.root / ".hoi4-agent" / "previews" / "index.html").read_text(encoding="utf-8")
		self.assertIn("alt='before: Council window'", page)

	def test_extra_fault_seen_while_looking_fails_the_check(self):
		self.add("--expect", "four cards")
		self.run_tool("check", "p001", "--pass", "1", "--extra-fault", "title clipped")
		self.assertEqual(self.manifest()["previews"][0]["status"], "needs-fix")

	def test_asking_the_user_with_open_faults_only_after_the_round_limit(self):
		self.add("--expect", "x")
		self.run_tool("check", "p001", "--fail", "1:wrong")
		self.assertEqual(self.run_tool("show", "p001", "--ask-user")[0], 1)
		self.add("--expect", "x", "--revises", "p001")
		self.run_tool("check", "p002", "--fail", "1:wrong")
		self.add("--expect", "x", "--revises", "p002")
		code, output = self.run_tool("check", "p003", "--fail", "1:still wrong")
		self.assertIn("Stop fixing alone", output)
		code, output = self.run_tool("show", "p003", "--ask-user")
		self.assertEqual(code, 0, output)
		self.assertIn("Ask the user, with the picture", output)
		self.assertEqual(self.manifest()["previews"][2]["status"], "asked")

	def test_revision_must_stay_in_its_subject(self):
		self.add("--expect", "x")
		code, output = self.add("--expect", "x", "--revises", "p001", subject="other")
		self.assertEqual(code, 1)
		self.assertIn("belongs to council", output)


class GateTests(PreviewTestCase):
	def test_new_window_render_without_concept_is_refused_unless_it_is_a_change(self):
		code, output = self.add("--expect", "x", surface="gui")
		self.assertEqual(code, 1)
		self.assertIn("--change", output)
		code, output = self.add("--expect", "x", "--change", "--reference", str(self.image), surface="gui")
		self.assertEqual(code, 0, output)
		self.assertEqual(self.add("--expect", "y", "--reference", str(self.image), surface="gui")[0], 0)
		code, output = self.run_tool("gate")
		self.assertEqual(code, 1)
		self.assertNotIn("concept", output)
		self.assertIn("p001 is unchecked", output)

	def test_map_and_event_renders_need_no_concept(self):
		self.assertEqual(self.add("--expect", "x", surface="map")[0], 0)
		self.assertEqual(self.add("--expect", "x", "--reference", str(self.image), subject="ev", surface="event")[0], 0)

	def test_gate_passes_concept_then_checked_render_and_final_needs_in_game_answer(self):
		self.add("--expect", "x", kind="concept", surface="gui")
		self.run_tool("check", "p001", "--pass", "1")
		self.add("--expect", "x", "--reference", str(self.image), surface="gui")
		self.run_tool("check", "p002", "--pass", "1")
		code, output = self.run_tool("gate")
		self.assertEqual(code, 1)
		self.assertIn("p002 has its items but no quality review", output)
		self.review("p002")
		self.assertEqual(self.run_tool("gate")[0], 0)
		code, output = self.run_tool("gate", "--final")
		self.assertEqual(code, 1)
		self.assertIn("no in-game screenshot", output)
		self.run_tool("not-in-game", "council", "--reason", "the user chose no in-game tests")
		code, output = self.run_tool("gate", "--final")
		self.assertEqual(code, 1)
		self.assertIn("p002 was checked but never shown to the user", output)
		self.run_tool("show", "p001")
		self.run_tool("show", "p002")
		code, output = self.run_tool("gate", "--final")
		self.assertEqual(code, 1)
		self.assertIn("has not confirmed the render of the real files", output)
		self.run_tool("feedback", "p002", "--text", "looks right", "--verdict", "accepted")
		self.assertEqual(self.run_tool("gate", "--final")[0], 0)
		self.assertIn("Not checked in the game: the user chose no in-game tests", (self.root / ".hoi4-agent" / "previews" / "index.html").read_text(encoding="utf-8"))

	def test_a_style_preview_is_labelled_and_never_the_last_picture_of_a_window(self):
		self.add("--expect", "x", "--tool", "hoi4-imagegen", kind="concept", surface="gui")
		self.run_tool("check", "p001", "--pass", "1")
		code, output = self.run_tool("show", "p001")
		self.assertIn("STYLE PREVIEW, NOT THE IMPLEMENTATION", output)
		self.assertIn("drop buttons", output)
		self.run_tool("not-in-game", "council", "--reason", "no game test")
		code, output = self.run_tool("gate", "--final")
		self.assertEqual(code, 1)
		self.assertIn("last saw a style preview, not the implementation", output)
		self.assertIn("LAYOUT WIREFRAME", self.add("--expect", "x", "--tool", "wireframe", kind="concept", subject="boxes", surface="gui")[1])

	def test_superseded_failures_do_not_hold_the_gate(self):
		self.add("--expect", "x", surface="focus")
		self.run_tool("check", "p001", "--fail", "1:gap")
		self.add("--expect", "x", "--revises", "p001", surface="focus")
		self.run_tool("check", "p002", "--pass", "1")
		code, output = self.run_tool("gate")
		self.assertEqual(code, 0, output)

	def test_feedback_records_the_users_verdict(self):
		self.add("--expect", "x", surface="focus")
		self.run_tool("check", "p001", "--pass", "1")
		self.run_tool("feedback", "p001", "--text", "make the navy lane longer", "--verdict", "rejected")
		record = self.manifest()["previews"][0]
		self.assertEqual((record["status"], record["feedback"][0]["text"]), ("rejected", "make the navy lane longer"))

	@unittest.skipIf(Image is None, "Pillow is not installed")
	def test_wireframe_draws_labelled_boxes_that_can_be_added_as_a_concept(self):
		spec = self.root / "layout.json"
		spec.write_text(json.dumps({"size": [300, 200], "boxes": [
			{"x": 10, "y": 10, "w": 280, "h": 180, "kind": "panel", "label": "Trade council"},
			{"x": 20, "y": 150, "w": 160, "h": 30, "kind": "button", "label": "Back the company"},
			{"x": 20, "y": 40, "w": 200, "h": 16, "kind": "meter", "value": 0.25, "label": ""}]}), encoding="utf-8")
		out = self.root / "wire.png"
		code, output = self.run_tool("wireframe", "--spec", str(spec), "--out", str(out))
		self.assertEqual(code, 0, output)
		image = Image.open(out)
		self.assertEqual(image.size, (300, 200))
		self.assertEqual(image.getpixel((40, 48)), preview.WIRE_STYLE["meter"][1])
		self.assertEqual(image.getpixel((200, 48)), preview.WIRE_STYLE["meter"][0])
		self.image = out
		self.assertEqual(self.add("--expect", "x", "--tool", "wireframe", kind="concept")[0], 0)

	@unittest.skipIf(Image is None, "Pillow is not installed")
	def test_wireframe_reports_covered_and_overflowing_text_and_boxes_off_the_window(self):
		spec = self.root / "layout.json"
		spec.write_text(json.dumps({"size": [300, 200], "boxes": [
			{"x": 10, "y": 10, "w": 200, "h": 150, "kind": "panel", "label": "East Indies"},
			{"x": 15, "y": 12, "w": 60, "h": 60, "kind": "icon", "label": ""},
			{"x": 250, "y": 10, "w": 40, "h": 20, "kind": "button", "label": "Close the window"},
			{"x": 280, "y": 180, "w": 40, "h": 40, "kind": "button", "label": "x"}]}), encoding="utf-8")
		code, output = self.run_tool("wireframe", "--spec", str(spec), "--out", str(self.root / "w.png"))
		self.assertEqual(code, 1)
		self.assertIn("'East Indies' is covered by 'box 2'", output)
		self.assertIn("'Close the window' does not fit its box", output)
		self.assertIn("'x' runs outside the 300x200 window", output)
		self.assertTrue((self.root / "w.png").is_file())

	def test_wireframe_rejects_unknown_box_kind(self):
		spec = self.root / "layout.json"
		spec.write_text(json.dumps({"size": [50, 50], "boxes": [{"x": 0, "y": 0, "w": 5, "h": 5, "kind": "blob"}]}), encoding="utf-8")
		code, output = self.run_tool("wireframe", "--spec", str(spec), "--out", str(self.root / "w.png"))
		self.assertEqual(code, 1)
		self.assertIn("blob", output)

	def test_vector_files_are_refused_so_every_shown_picture_carries_its_band(self):
		vector = self.root / "tree.svg"
		vector.write_text("<svg/>", encoding="utf-8")
		self.image = vector
		code, output = self.add("--expect", "x")
		self.assertEqual(code, 1)
		self.assertIn("PNG", output)

	def test_source_is_kept_relative_to_the_mod_and_never_as_an_outside_path(self):
		self.add("--expect", "x")
		self.assertEqual(self.manifest()["previews"][0]["source"], "render.png")
		with tempfile.TemporaryDirectory() as outside:
			self.image = write_png(Path(outside) / "elsewhere.png")
			self.add("--expect", "x")
		self.assertEqual(self.manifest()["previews"][1]["source"], "elsewhere.png")

	def test_gallery_marks_replaced_cards_and_hides_empty_subjects_under_a_filter(self):
		self.add("--expect", "readable")
		self.run_tool("check", "p001", "--fail", "1:cut off")
		self.add("--expect", "readable", "--revises", "p001")
		page = (self.root / ".hoi4-agent" / "previews" / "index.html").read_text(encoding="utf-8")
		self.assertIn("class='card superseded'", page)
		self.assertIn("Replaced by <a href='#p002'>p002</a>", page)
		self.assertIn("<section class='subject'>", page)
		self.assertIn("No previews of this kind yet.", page)
		self.assertIn("<span class='mark'>✗</span>readable", page)

	def test_built_window_needs_a_reference_and_a_gui_render_needs_its_layout(self):
		code, output = self.add("--expect", "x", "--change", surface="gui")
		self.assertEqual(code, 1)
		self.assertIn("--reference", output)
		code, output = self.add("--expect", "x", "--change", "--reference", str(self.image), "--tool", "hoi4.gui_render", surface="gui")
		self.assertEqual(code, 1)
		self.assertIn("--layout", output)

	def test_a_window_with_a_concept_is_judged_beside_that_concept(self):
		self.assertEqual(self.add("--expect", "x", kind="concept", surface="gui")[0], 0)
		code, output = self.add("--expect", "x", surface="gui")
		self.assertEqual(code, 0, output)
		built = preview.load(self.root)["previews"][-1]
		self.assertEqual(built["references"], [f"files/{built['id']}-ref1.png"])

	def test_measured_faults_fail_the_preview_even_when_every_item_holds(self):
		layout = self.root / "w-layout.json"
		layout.write_text(json.dumps(faulty_layout()), encoding="utf-8")
		code, output = self.add("--expect", "three panels", "--change", "--reference", str(self.image), "--tool", "hoi4.gui_render",
			"--layout", str(layout), surface="gui")
		self.assertEqual(code, 0, output)
		_code, output = self.run_tool("check", "p001", "--pass", "1")
		self.assertIn("covers the border", output)
		record = self.manifest()["previews"][0]
		self.assertEqual(record["status"], "needs-fix")
		self.assertTrue(any("covers the border" in item["text"] for item in record["expect"]))

	def test_ask_user_never_skips_the_check_or_the_quality_review(self):
		# A proof agent showed an unreviewed window with --ask-user (2026-12-04).
		self.add("--expect", "x", "--change", "--reference", str(self.image), surface="gui")
		code, output = self.run_tool("show", "p001", "--ask-user")
		self.assertEqual(code, 1)
		self.assertIn("unchecked", output)
		self.run_tool("check", "p001", "--pass", "1")
		code, output = self.run_tool("show", "p001", "--ask-user")
		self.assertEqual(code, 1)
		self.assertIn("no quality review", output)
		self.assertEqual(self.manifest()["previews"][0]["status"], "checked")

	def test_the_builder_cannot_grade_and_the_checklist_must_be_answered(self):
		self.add("--expect", "x", "--change", "--reference", str(self.image), surface="gui")
		self.run_tool("check", "p001", "--pass", "1")
		code, output = self.run_tool("show", "p001")
		self.assertEqual(code, 1)
		self.assertIn("no quality review", output)
		self.assertEqual(self.review("p001", by="self")[0], 1)
		code, output = self.run_tool("review", "p001", "--by", "fresh-reviewer", "--clear", "1", "--none-worse")
		self.assertEqual(code, 1)
		self.assertIn("still open", output)
		code, output = self.run_tool("review", "p001", "--by", "fresh-reviewer", "--clear", *[str(n) for n in range(1, len(preview.DEFECTS) + 1)])
		self.assertEqual(code, 1)
		self.assertIn("--worse", output)

	def test_none_worse_needs_five_compared_points(self):
		self.add("--expect", "x", "--change", "--reference", str(self.image), surface="gui")
		self.run_tool("check", "p001", "--pass", "1")
		clear = [str(n) for n in range(1, len(preview.DEFECTS) + 1)]
		call = ("review", "p001", "--by", "fresh-reviewer", "--clear", *clear, "--none-worse")
		for rows in ((), COMPARED[:8], COMPARED[:8] + ("--compare", "Title | large"), COMPARED[:8] + COMPARED[:2]):
			code, output = self.run_tool(*call, *rows)
			self.assertEqual(code, 1, output)
			self.assertIn("--compare", output)
		self.assertEqual(self.manifest()["previews"][0]["status"], "checked")
		code, output = self.run_tool(*call, *COMPARED)
		self.assertEqual(code, 0, output)
		review = self.manifest()["previews"][0]["review"]
		self.assertEqual(review["compared"][0], {"point": "Title", "reference": "centred, 18 px", "ours": "centred, 18 px"})

	def test_a_defect_or_anything_worse_than_the_reference_fails_the_review(self):
		self.add("--expect", "x", "--change", "--reference", str(self.image), surface="gui")
		self.run_tool("check", "p001", "--pass", "1")
		code, output = self.review("p001", "--worse", "the title is pushed into the corner")
		self.assertEqual(code, 0, output)
		self.assertEqual(self.manifest()["previews"][0]["status"], "needs-fix")
		self.add("--expect", "x", "--revises", "p001", "--reference", str(self.image), surface="gui")
		self.run_tool("check", "p002", "--pass", "1")
		code, output = self.review("p002", "--none-worse", "--fixed", "1")
		self.assertEqual(code, 1)
		self.assertIn("new reviewer", output)
		code, output = self.review("p002", "--none-worse", by="second-reviewer")
		self.assertEqual(code, 1)
		self.assertIn("the title is pushed into the corner", output)
		self.assertEqual(self.review("p002", "--none-worse", "--fixed", "1", by="second-reviewer")[0], 0)
		code, output = self.run_tool("show", "p002")
		self.assertEqual(code, 0, output)
		self.assertIn("Items present: 1 of 1. Quality reviewed by second-reviewer beside 1 reference(s), no blocking finding.", output)

	def build_round(self, revises=None):
		extra = ("--revises", revises) if revises else ("--change",)
		code, output = self.add("--expect", "x", "--reference", str(self.image), *extra, surface="gui")
		preview_id = self.manifest()["previews"][-1]["id"]
		self.run_tool("check", preview_id, "--pass", "1")
		return preview_id

	def test_drift_converges_when_a_re_review_raises_only_smaller_points(self):
		first = self.build_round()
		self.review(first, "--worse", "three icons from three sets")
		second = self.build_round(first)
		code, output = self.review(second, "--fixed", "1", "--worse-minor", "footer text a little small", by="reviewer-2")
		self.assertEqual(code, 0, output)
		self.assertEqual(self.manifest()["previews"][-1]["status"], "minor")
		code, output = self.run_tool("show", second)
		self.assertEqual(code, 0, output)
		self.assertIn("Ask the user, with the picture, whether to fix these or accept them", output)
		self.assertIn("footer text a little small", output)
		caption = [line for line in output.splitlines() if line.startswith("Caption:")][0]
		self.assertNotIn("footer", caption)
		self.assertEqual(self.manifest()["previews"][-1]["status"], "asked")

	def test_one_blocking_fault_still_fails_on_round_three(self):
		first = self.build_round()
		self.review(first, "--worse", "icons from mixed sets", "--worse-minor", "footer tight")
		second = self.build_round(first)
		self.review(second, "--none-worse", "--fixed", "2", "--still-open", "1:blocking", by="reviewer-2")
		self.assertEqual(self.manifest()["previews"][-1]["status"], "needs-fix")
		third = self.build_round(second)
		code, output = self.review(third, "--none-worse", "--still-open", "1:minor", "--defect", "2:West Indies icon flatter",
			by="reviewer-3")
		self.assertEqual(code, 0, output)
		self.assertEqual(self.manifest()["previews"][-1]["status"], "needs-fix")
		self.assertIn("1 blocking finding", output)
		self.assertEqual(self.run_tool("show", third)[0], 1)
		self.assertEqual(self.review(third, "--none-worse", by="reviewer-2")[0], 1)

	def test_a_focus_tree_caption_says_it_had_no_quality_review(self):
		self.add("--expect", "x")
		self.run_tool("check", "p001", "--pass", "1")
		self.assertIn("No quality review for this kind of preview.", self.run_tool("show", "p001")[1])

	def test_gallery_escapes_text(self):
		self.add("--expect", "<script>alert(1)</script>")
		page = (self.root / ".hoi4-agent" / "previews" / "index.html").read_text(encoding="utf-8")
		self.assertNotIn("<script>alert(1)", page)
		self.assertIn("&lt;script&gt;", page)


@unittest.skipIf(shutil.which("git") is None, "git is not installed")
class StopHookTests(PreviewTestCase):
	"""The Stop hook holds an agent that changed a window but never recorded a reviewed render of it."""

	def setUp(self):
		super().setUp()
		self.git("init", "-q")
		(self.root / "interface").mkdir()
		self.window = self.root / "interface" / "trade_council.gui"

	def git(self, *arguments, env=None):
		subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "user.name=t", "-c", "user.email=t@t", *arguments],
			cwd=self.root, check=True, capture_output=True, env=env)

	def stop(self, session="s1", transcript=None):
		payload = {"session_id": session, "transcript_path": str(transcript) if transcript else None}
		with unittest.mock.patch("sys.stdin", io.StringIO(json.dumps(payload))):
			code, output = self.run_tool("gate", "--hook", "stop")
		self.assertEqual(code, 0, output)
		return json.loads(output) if output.strip() else {}

	def reviewed_render(self):
		self.add("--expect", "x", "--reference", str(self.image), "--change", surface="gui")
		preview_id = self.manifest()["previews"][-1]["id"]
		self.run_tool("check", preview_id, "--pass", "1")
		self.review(preview_id)
		return preview_id

	def age(self, path, seconds):
		stamp = time.time() + seconds
		os.utime(path, (stamp, stamp))

	def test_the_block_names_the_next_command_for_each_step(self):
		self.window.write_text("guiTypes = {}\n", encoding="utf-8")
		reason = self.stop()["reason"]
		steps = [line for line in reason.splitlines() if line[:2] in ("1.", "2.", "3.", "4.", "5.")]
		self.assertEqual([line.split(":")[0] for line in steps], ["1. Render", "2. Add", "3. Check", "4. Review", "5. Show"])
		self.assertIn("interface/trade_council.gui", steps[0])
		for step, command in zip(steps[1:4], ("add", "check", "review")):
			self.assertIn(f"python -B .tools/preview/preview.py {command} ", step)
		self.assertIn('"The window in interface/trade_council.gui was not previewed and reviewed."', reason)

	def test_another_chats_unfinished_window_does_not_hold_this_chat(self):
		self.window.write_text("guiTypes = {}\n", encoding="utf-8")
		for name, data in ((".tmp/mod-gate/chats.json", {"builder": {"session": "s1"}, "prompts": []}), ("docs/mod/ledger.json", {"state": "building"})):
			(self.root / name).parent.mkdir(parents=True, exist_ok=True)
			(self.root / name).write_text(json.dumps(data), encoding="utf-8")
		self.assertEqual(self.stop(session="s2"), {})
		edited = self.transcript(("Edit", {"file_path": str(self.window), "old_string": "a", "new_string": "b"}))
		self.assertEqual(self.stop(session="s2", transcript=edited).get("decision"), "block", "its own window still counts")
		self.assertEqual(self.stop(session="s1").get("decision"), "block")

	def test_two_blocks_with_no_progress_let_the_stop_through_with_a_plain_sentence(self):
		self.window.write_text("guiTypes = {}\n", encoding="utf-8")
		self.assertIn("blocked 1 time", self.stop()["reason"])
		self.assertIn("blocked 2 time", self.stop()["reason"])
		answer = self.stop()
		self.assertNotIn("decision", answer)
		self.assertIn("The window in interface/trade_council.gui was not previewed and reviewed.", answer["systemMessage"])
		self.assertNotIn("decision", self.stop())
		# The hook's own state stays out of Git like the rest of the store.
		self.assertTrue((self.root / ".hoi4-agent" / "previews" / ".gitignore").is_file())
		self.assertEqual(self.stop(session="s2").get("decision"), "block")

	def test_progress_keeps_blocking_up_to_the_total_cap(self):
		for blocks in range(1, preview.HOOK_MAX_BLOCKS + 1):
			self.window.write_text(f"guiTypes = {{}} # {blocks}\n", encoding="utf-8")
			self.assertIn(f"blocked {blocks} time", self.stop()["reason"])
		self.window.write_text("guiTypes = {} # more\n", encoding="utf-8")
		self.assertIn("was not previewed and reviewed", self.stop()["systemMessage"])

	def test_the_shared_check_reports_each_uncommitted_window_with_its_steps(self):
		self.window.write_text("guiTypes = {}\n", encoding="utf-8")
		(self.root / "interface" / "other.gui").write_text("guiTypes = {}\n", encoding="utf-8")
		found = preview.check_findings(self.root)
		self.assertEqual([path for path, _ in found], ["interface/other.gui", "interface/trade_council.gui"])
		self.assertIn("4. Review:", found[0][1])
		self.assertEqual([path for path, _ in preview.check_findings(self.root, ["interface/other.gui"])], ["interface/other.gui"])
		self.git("add", "-A")
		self.git("commit", "-q", "-m", "windows")
		self.assertEqual(preview.check_findings(self.root), [])

	def test_a_checked_render_without_its_quality_review_still_blocks(self):
		self.window.write_text("guiTypes = {}\n", encoding="utf-8")
		self.age(self.window, -60)
		self.add("--expect", "x", "--reference", str(self.image), "--change", surface="gui")
		self.run_tool("check", "p001", "--pass", "1")
		self.assertEqual(self.stop().get("decision"), "block")
		self.review("p001")
		self.assertEqual(self.stop(), {})

	def test_a_change_after_the_review_blocks_again(self):
		self.window.write_text("guiTypes = {}\n", encoding="utf-8")
		self.age(self.window, -60)
		self.reviewed_render()
		self.assertEqual(self.stop(), {})
		self.age(self.window, 60)
		self.assertEqual(self.stop().get("decision"), "block")

	def test_a_focus_render_does_not_cover_a_window_and_earlier_commits_and_other_files_are_ignored(self):
		(self.root / "common").mkdir()
		(self.root / "common" / "ideas.txt").write_text("ideas = {}\n", encoding="utf-8")
		self.assertEqual(self.stop(), {})
		self.window.write_text("guiTypes = {}\n", encoding="utf-8")
		self.age(self.window, -60)
		self.add("--expect", "x")
		self.run_tool("check", "p001", "--pass", "1")
		self.assertEqual(self.stop().get("decision"), "block")
		# A window committed before this session, even today, is not this session's change.
		self.git("add", "-A")
		self.git("commit", "-q", "-m", "earlier session")
		self.assertEqual(self.stop(), {})

	def transcript(self, *calls):
		path = self.root / "transcript.jsonl"
		lines = [json.dumps({"type": "user", "message": {"content": "build the window"}})]
		lines += [json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": data}]}})
			for name, data in calls]
		path.write_text("\n".join(lines) + "\n", encoding="utf-8")
		return path

	def test_a_window_this_session_edited_and_committed_still_needs_its_preview(self):
		self.window.write_text("guiTypes = {}\n", encoding="utf-8")
		self.git("add", "-A")
		self.git("commit", "-q", "-m", "window")
		edited = self.transcript(("Edit", {"file_path": str(self.window), "old_string": "a", "new_string": "b"}))
		self.assertIn("interface/trade_council.gui", self.stop(transcript=edited)["reason"])
		rewrite = self.transcript(("mcp__hoi4_agent_tools__hoi4_gui_rewrite", {"relativePath": "interface/trade_council.gui"}))
		self.assertEqual(self.stop(transcript=rewrite).get("decision"), "block")
		read_only = self.transcript(("Read", {"file_path": str(self.window)}),
			("mcp__hoi4_agent_tools__hoi4_gui_render", {"relativePath": "interface/trade_council.gui"}))
		self.assertEqual(self.stop(transcript=read_only), {})
		self.assertEqual(self.stop(transcript=self.root / "missing.jsonl"), {})

	def test_the_gate_can_be_turned_off(self):
		self.window.write_text("guiTypes = {}\n", encoding="utf-8")
		with unittest.mock.patch.dict(os.environ, {"HOI4_PREVIEW_GATE": "off"}):
			self.assertEqual(self.stop(), {})


class LayoutCheckTests(unittest.TestCase):
	def test_measures_frame_contact_mismatched_icons_ragged_and_cut_text(self):
		import layout_check
		faults = layout_check.layout_faults(faulty_layout())
		joined = "\n".join(faults)
		self.assertIn("tc_east_bar sits 1px from the frame of tc_east_panel", joined)
		self.assertIn("tc_*_icon has different sizes in the matching panels east/west: 60x60, 74x56", joined)
		self.assertIn("tc_*_tier runs to 2, 3 lines", joined)
		self.assertIn("the text of summary", joined)
		self.assertNotIn("header_art", joined)

	def test_a_clean_layout_has_no_faults(self):
		import layout_check
		layout = faulty_layout()
		for item in layout["scene"]["elements"]:
			if item["name"].endswith("_bar"):
				item["rect"]["x"] += 9
				item["rect"]["width"] -= 18
			if item["name"].endswith("_icon"):
				item["rect"].update(width=60, height=60)
			if item["name"].endswith("_tier"):
				item.update(text(3))
			if item["name"] == "summary":
				item["rect"]["height"] = 20
		self.assertEqual(layout_check.layout_faults(layout), [])

	def test_a_bare_back_label_fails_and_an_action_verb_passes(self):
		import layout_check
		def button(label):
			return {"scene": {"elements": [element("b", "tc_back", "buttonType", 0, 0, 120, 30,
				text={"fixedSize": False, "lines": [label], "measuredWidth": 40, "measuredHeight": 16})]}}
		self.assertIn('"Back"', "\n".join(layout_check.layout_faults(button("Back"))))
		self.assertIn('"Ok"', "\n".join(layout_check.layout_faults(button("OK"))))
		self.assertEqual(layout_check.layout_faults(button("Support")), [])
		self.assertEqual(layout_check.layout_faults(button("Back the company")), [])


if __name__ == "__main__":
	unittest.main()
