"""Tests of the prototype picture resolver, against a fake game folder in a temporary directory."""

from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

PREVIEW = Path(__file__).resolve().parents[1] / "preview"
sys.path.insert(0, str(PREVIEW))
import prototype_skin as skin  # noqa: E402

from PIL import Image  # noqa: E402

GFX = """
# a comment with spriteType = { name = "GFX_fake" }
spriteTypes = {
	SpriteType = {
		NAME = "GFX_focus_a"
		texturefile = "gfx/interface/goals/a.dds"
	}
	spriteType = {
		name = GFX_focus_two
		texturefile = gfx/interface/goals/two.png
		noOfFrames = 2
		size = { x = 4 y = 4 }
	}
	frameAnimatedSpriteType = {
		name = "GFX_decision_generic_naval"
		texturefile = "gfx/interface/decisions/naval.png"
		noOfFrames = 3
	}
}
"""


def make_png(path: Path, color, size=(8, 8)) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	Image.new("RGBA", size, color).save(path)


def make_game(root: Path) -> Path:
	game = root / "game"
	(game / "interface").mkdir(parents=True)
	(game / "interface" / "goals.gfx").write_text(GFX, encoding="utf-8")
	(game / "hoi4.exe").write_bytes(b"")
	(game / "gfx/interface/goals").mkdir(parents=True)
	Image.new("RGBA", (8, 8), (255, 0, 0, 255)).save(game / "gfx/interface/goals/a.dds")
	# two frames side by side: red then blue
	two = Image.new("RGBA", (8, 4), (255, 0, 0, 255))
	two.paste(Image.new("RGBA", (4, 4), (0, 0, 255, 255)), (4, 0))
	two.save(game / "gfx/interface/goals/two.png")
	make_png(game / "gfx/interface/decisions/naval.png", (0, 255, 0, 255), (9, 3))
	return game


FOCUS = {"kind": "focus_tree", "focus_tree": {"focuses": [{"id": "a", "icon": "GFX_focus_a"}, {"id": "b", "icon": "GFX_focus_two"},
	{"id": "c", "icon": "GFX_missing"}, {"id": "d", "icon": "A"}]}}
DECISIONS = {"kind": "decisions", "decisions": {"category": {"picture": "generic_naval"}, "items": [{"icon": "generic_naval"}]}}


class Resolve(unittest.TestCase):
	def setUp(self) -> None:
		self._tmp = tempfile.TemporaryDirectory()
		self.addCleanup(self._tmp.cleanup)
		self.root = Path(self._tmp.name)
		self.game = make_game(self.root)
		self.mod = self.root / "mod"
		self.mod.mkdir()
		self.out = self.root / "out"

	def resolve(self, design, **kw):
		kw.setdefault("env", {})
		kw.setdefault("steam_dirs", [])
		return skin.resolve_assets(design, self.mod, self.out, **kw)

	def test_env_variable(self) -> None:
		result = self.resolve(FOCUS, env={"HOI4_GAME_DIR": str(self.game)})
		self.assertEqual(result, {"GFX_focus_a": "assets/GFX_focus_a.png", "GFX_focus_two": "assets/GFX_focus_two.png"})
		self.assertEqual(Image.open(self.out / "assets/GFX_focus_a.png").size, (8, 8))

	def test_no_game_gives_empty(self) -> None:
		self.assertEqual(self.resolve(FOCUS), {})
		self.assertFalse((self.out / "assets").exists())

	def test_mcp_json(self) -> None:
		(self.mod / ".mcp.json").write_text(json.dumps({"mcpServers": {"x": {"env": {"A": "nothing", "GAME": str(self.game)}}}}), encoding="utf-8")
		self.assertIn("GFX_focus_a", self.resolve(FOCUS))

	def test_steam_library_folders(self) -> None:
		steamapps = self.root / "steam" / "steamapps"
		steamapps.mkdir(parents=True)
		library = self.root / "lib"
		(library / "steamapps/common").mkdir(parents=True)
		self.game.rename(library / "steamapps/common/Hearts of Iron IV")
		vdf = '"libraryfolders"\n{\n\t"1"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}\n' % str(library).replace("\\", "\\\\")
		(steamapps / "libraryfolders.vdf").write_text(vdf, encoding="utf-8")
		self.assertIn("GFX_focus_a", self.resolve(FOCUS, steam_dirs=[steamapps]))

	def test_mod_overrides_game(self) -> None:
		(self.mod / "interface").mkdir()
		(self.mod / "interface" / "mod.gfx").write_text('spriteTypes = { spriteType = { name = "GFX_focus_a" texturefile = "gfx/mod/a.png" } }', encoding="utf-8")
		make_png(self.mod / "gfx/mod/a.png", (1, 2, 3, 255), (5, 5))
		self.resolve(FOCUS, env={"HOI4_GAME_DIR": str(self.game)})
		image = Image.open(self.out / "assets/GFX_focus_a.png")
		self.assertEqual(image.size, (5, 5))
		self.assertEqual(image.getpixel((0, 0)), (1, 2, 3, 255))

	def test_frames_take_the_first(self) -> None:
		self.resolve(FOCUS, env={"HOI4_GAME_DIR": str(self.game)})
		image = Image.open(self.out / "assets/GFX_focus_two.png")
		self.assertEqual(image.size, (4, 4))
		self.assertEqual(image.getpixel((0, 0)), (255, 0, 0, 255))

	def test_decision_prefix(self) -> None:
		result = self.resolve(DECISIONS, env={"HOI4_GAME_DIR": str(self.game)})
		self.assertEqual(result, {"GFX_decision_generic_naval": "assets/GFX_decision_generic_naval.png"})
		self.assertEqual(Image.open(self.out / "assets/GFX_decision_generic_naval.png").size, (3, 3))

	def test_cache_skips_unchanged_source(self) -> None:
		env = {"HOI4_GAME_DIR": str(self.game)}
		self.resolve(FOCUS, env=env)
		target = self.out / "assets/GFX_focus_a.png"
		first = target.stat().st_mtime_ns
		target.write_bytes(target.read_bytes())  # same bytes, new mtime
		touched = target.stat().st_mtime_ns
		self.resolve(FOCUS, env=env)
		self.assertEqual(target.stat().st_mtime_ns, touched)
		self.assertGreaterEqual(touched, first)
		self.assertTrue((self.out / "assets/index.json").is_file())

	def test_oversize_and_broken_textures_are_left_out(self) -> None:
		(self.game / "gfx/interface/goals/a.dds").write_bytes(b"not an image")
		two = self.game / "gfx/interface/goals/two.png"
		two.write_bytes(b"\0" * (skin.MAX_TEXTURE_BYTES + 1))
		self.assertEqual(self.resolve(FOCUS, env={"HOI4_GAME_DIR": str(self.game)}), {})

	def test_texture_path_cannot_leave_the_game_folder(self) -> None:
		make_png(self.root / "secret.png", (9, 9, 9, 255))
		(self.game / "interface" / "goals.gfx").write_text('spriteTypes = { spriteType = { name = "GFX_focus_a" texturefile = "../secret.png" } }', encoding="utf-8")
		self.assertEqual(self.resolve(FOCUS, env={"HOI4_GAME_DIR": str(self.game)}), {})


SKIN_GFX = """
spriteTypes = {
	corneredTileSpriteType = { name = "GFX_tiled_window_thin_border2" texturefile = "gfx/t/panel.png" borderSize = { x=64 y=64 } }
	corneredTileSpriteType = { name = "GFX_tiled_header_1" texturefile = "gfx/t/header.png" borderSize = { x=8 y=8 } }
	textSpriteType = { name = "GFX_button_148x34" texturefile = "gfx/t/button.png" }
	spriteType = { name = "GFX_focus_unavailable" texturefile = "gfx/t/plate1.png" }
	spriteType = { name = "GFX_focus_can_start" texturefile = "gfx/t/plate2.png" }
	spriteType = { name = "GFX_focus_completed" texturefile = "gfx/t/plate3.png" }
	spriteType = { name = "GFX_tiled_focus_bg" texturefile = "gfx/t/bg.png" }
	spriteType = { name = "GFX_focus_link_exclusive" texturefile = "gfx/t/excl.png" noOfFrames = 3 }
}
"""


def add_skin(game: Path) -> None:
	(game / "interface" / "skin.gfx").write_text(SKIN_GFX, encoding="utf-8")
	for name, size in (("panel", (40, 40)), ("header", (30, 20)), ("button", (40, 12)), ("plate1", (30, 10)), ("plate2", (30, 10)),
			("plate3", (30, 10)), ("bg", (20, 20)), ("excl", (9, 3))):
		make_png(game / f"gfx/t/{name}.png", (10, 20, 30, 255), size)


class SkinCss(unittest.TestCase):
	def setUp(self) -> None:
		self._tmp = tempfile.TemporaryDirectory()
		self.addCleanup(self._tmp.cleanup)
		self.root = Path(self._tmp.name)
		self.game = make_game(self.root)
		add_skin(self.game)
		self.mod = self.root / "mod"
		self.mod.mkdir()
		self.out = self.root / "out"

	def css(self, design=FOCUS, game=True):
		env = {"HOI4_GAME_DIR": str(self.game)} if game else {}
		return skin.skin_css(design, self.mod, self.out, env=env, steam_dirs=[])

	def test_no_game_gives_empty(self) -> None:
		self.assertEqual(self.css(game=False), "")

	def test_css_is_one_self_contained_string(self) -> None:
		css = self.css()
		for selector in (".hoi-panel{", ".hoi-panel h3{", ".hoi-btn{", ".focus .plate{", ".focus.done .plate{", ".tree-scroll{"):
			self.assertIn(selector, css)
		urls = re.findall(r"url\(([^)]*)\)", css)
		self.assertTrue(urls)
		for url in urls:
			self.assertTrue(url.startswith("data:image/png;base64,"), url[:40])
		self.assertNotIn(str(self.root), css)

	def test_slice_is_capped_and_plates_keep_texture_size(self) -> None:
		css = self.css()
		self.assertIn(" 8 fill/8px", css)
		self.assertIn("width:30px;height:10px", css)

	def test_png_cache_is_kept_and_reused(self) -> None:
		self.css()
		cached = self.out / "skin" / "GFX_focus_can_start.png"
		self.assertTrue(cached.is_file())
		cached.write_bytes(cached.read_bytes())
		stamp = cached.stat().st_mtime_ns
		self.css()
		self.assertEqual(cached.stat().st_mtime_ns, stamp)

	def test_missing_sprites_are_left_out(self) -> None:
		(self.game / "gfx/t/plate2.png").unlink()
		css = self.css()
		self.assertNotIn(".focus .plate", css)
		self.assertIn(".hoi-panel{", css)

	def test_other_kinds_only_get_the_shared_frames(self) -> None:
		css = self.css({"kind": "decisions"})
		self.assertIn(".hoi-btn{", css)
		self.assertNotIn(".focus", css)


KIND_GFX = """
spriteTypes = {
	corneredTileSpriteType = { name = "GFX_tiled_window2_1b_border" texturefile = "gfx/t/panel.png" borderSize = { x=64 y=64 } }
	corneredTileSpriteType = { name = "GFX_tiled_decisions_bg_small" texturefile = "gfx/t/panel.png" borderSize = { x=16 y=16 } }
	corneredTileSpriteType = { name = "GFX_tiled_window_2b_border" texturefile = "gfx/t/panel.png" borderSize = { x=64 y=64 } }
	corneredTileSpriteType = { name = "GFX_tiled_plain_bg2" texturefile = "gfx/t/panel.png" borderSize = { x=64 y=64 } }
	spriteType = { name = "GFX_header_bg" texturefile = "gfx/t/header.png" }
	spriteType = { name = "GFX_category_header_bg" texturefile = "gfx/t/header.png" }
	spriteType = { name = "GFX_decision_item_bg" texturefile = "gfx/t/items.png" noOfFrames = 3 }
	spriteType = { name = "GFX_bop_background" texturefile = "gfx/t/bg.png" }
	spriteType = { name = "GFX_bop_bar_frame" texturefile = "gfx/t/button.png" }
	spriteType = { name = "GFX_bop_splitter" texturefile = "gfx/t/excl.png" }
	spriteType = { name = "GFX_bop_needle" texturefile = "gfx/t/excl.png" }
	spriteType = { name = "GFX_technology_available_item_bg" texturefile = "gfx/t/plate1.png" }
	spriteType = { name = "GFX_technology_unavailable_item_bg" texturefile = "gfx/t/plate2.png" }
	spriteType = { name = "GFX_technology_researched_item_bg" texturefile = "gfx/t/plate3.png" }
	spriteType = { name = "GFX_research_line_bg" texturefile = "gfx/t/plate1.png" }
	spriteType = { name = "GFX_techtree_tabs" texturefile = "gfx/t/items.png" noOfFrames = 2 }
}
"""

KINDS = {
	"decisions": (".dec-window{", ".sec-head{", ".dec-row,.mis-row{", ".dec-row.done,.mis-row.failed{"),
	"balance_of_power": (".bop-row{", ".bop-frame{", ".bop-bar{", ".bop-bar .marker .diamond{", ".bop-action{"),
	"tech_tree": (".tech-window{", ".tech{", ".tech.done{", ".tech-window .slot{", ".tech-window .tab{", ".tech-window .tab.on{"),
	"balance_sheet": (".ledger,.sheet-chart{", ".ledger tr.head th,.sheet-chart h4{"),
}


class KindSkins(unittest.TestCase):
	def setUp(self) -> None:
		self._tmp = tempfile.TemporaryDirectory()
		self.addCleanup(self._tmp.cleanup)
		self.root = Path(self._tmp.name)
		self.game = make_game(self.root)
		add_skin(self.game)
		(self.game / "interface" / "kinds.gfx").write_text(KIND_GFX, encoding="utf-8")
		make_png(self.game / "gfx/t/items.png", (5, 6, 7, 255), (90, 10))
		self.mod = self.root / "mod"
		self.mod.mkdir()

	def css(self, kind: str) -> str:
		out = self.root / ("out_" + kind)
		return skin.skin_css({"kind": kind}, self.mod, out, env={"HOI4_GAME_DIR": str(self.game)}, steam_dirs=[])

	def test_each_kind_gets_its_rules_and_only_data_urls(self) -> None:
		for kind, selectors in KINDS.items():
			css = self.css(kind)
			for selector in selectors:
				self.assertIn(selector, css, kind)
			for url in re.findall(r"url\(([^)]*)\)", css):
				self.assertTrue(url.startswith("data:image/png;base64,"), kind)

	def test_a_kind_gets_no_rules_of_another_kind(self) -> None:
		for kind, selectors in KINDS.items():
			css = self.css(kind)
			for other, others in KINDS.items():
				if other != kind:
					for selector in others:
						self.assertNotIn(selector, css, f"{kind} has {selector}")

	def test_item_frames_are_separate_pictures(self) -> None:
		self.css("decisions")
		out = self.root / "out_decisions" / "skin"
		for name in ("GFX_decision_item_bg.png", "GFX_decision_item_bg_f2.png", "GFX_decision_item_bg_f3.png"):
			self.assertTrue((out / name).is_file(), name)
		self.assertEqual(Image.open(out / "GFX_decision_item_bg_f2.png").size, (30, 10))

	def test_missing_kind_sprites_leave_the_kind_unskinned(self) -> None:
		(self.game / "gfx/t/plate1.png").unlink()
		css = self.css("tech_tree")
		self.assertNotIn(".tech{", css)
		self.assertIn(".hoi-panel{", css)


if __name__ == "__main__":
	unittest.main()
