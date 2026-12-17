"""Real game pictures for the prototype pages.

`resolve_assets(design, mod_root, out_dir)` finds every sprite the design names (focus icons, decision pictures),
looks each up in the `interface/*.gfx` files of the mod and then of the game, converts the texture to a PNG under
`out_dir/assets/` and returns `{sprite: "assets/<sprite>.png"}`. With no game folder it returns `{}` and the page
keeps its drawn emblems. Only the textures the design names are copied, and only into `out_dir/assets/`.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

MAX_TEXTURE_BYTES = 4 * 1024 * 1024
GAME_MARKERS = ("hoi4.exe", "hoi4", "hoi4.app")
SPRITE_KINDS = ("spritetype", "frameanimatedspritetype", "corneredtilespritetype")
BLOCK_START = re.compile(r"(?i)\b(\w*spriteType)\s*=\s*\{")
SAFE_NAME = re.compile(r"[^A-Za-z0-9_.-]")


# --- sprite names ----------------------------------------------------------------------------------------

def wanted_sprites(design: Dict[str, Any]) -> Dict[str, str]:
	"""Map the key the page looks up to the sprite name to resolve."""
	found: Dict[str, str] = {}
	decisions = design.get("kind") == "decisions"

	def sprite_for(value: str, plain: bool) -> Tuple[str, str]:
		if plain or value.startswith("GFX_"):
			return value, value
		key = f"GFX_decision_{value}"
		return key, key

	def walk(node: Any) -> None:
		if isinstance(node, dict):
			for name, value in node.items():
				if isinstance(value, str) and value and name in ("icon", "picture"):
					if name == "picture" and not decisions:
						continue
					if len(value) <= 1 or any(ord(c) > 127 for c in value) or " " in value:
						continue  # a drawn glyph, not a sprite name
					key, sprite = sprite_for(value, not decisions)
					found[key] = sprite
				else:
					walk(value)
		elif isinstance(node, list):
			for item in node:
				walk(item)

	walk({k: v for k, v in design.items() if not k.startswith("_")})
	return found


# --- the game folder -------------------------------------------------------------------------------------

def holds_game(folder: Path) -> bool:
	try:
		return folder.is_dir() and any((folder / m).exists() for m in GAME_MARKERS)
	except OSError:
		return False


def _strings(node: Any) -> Iterable[str]:
	if isinstance(node, str):
		yield node
	elif isinstance(node, dict):
		for value in node.values():
			yield from _strings(value)
	elif isinstance(node, list):
		for value in node:
			yield from _strings(value)


def game_from_mcp_json(mod_root: Path) -> Optional[Path]:
	try:
		data = json.loads((mod_root / ".mcp.json").read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return None
	servers = data.get("mcpServers", data) if isinstance(data, dict) else {}
	if not isinstance(servers, dict):
		return None
	for server in servers.values():
		env = server.get("env") if isinstance(server, dict) else None
		for text in _strings(env):
			candidate = Path(text)
			if holds_game(candidate):
				return candidate
	return None


def steamapps_dirs(home: Optional[Path] = None) -> List[Path]:
	if home is not None:
		return [home / "Library/Application Support/Steam/steamapps", home / ".local/share/Steam/steamapps"]
	if sys.platform.startswith("win"):
		roots = [os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), os.environ.get("ProgramFiles", r"C:\Program Files")]
		return [Path(r) / "Steam" / "steamapps" for r in roots]
	if sys.platform == "darwin":
		return [Path.home() / "Library/Application Support/Steam/steamapps"]
	return [Path.home() / ".local/share/Steam/steamapps", Path.home() / ".steam/steam/steamapps"]


def game_from_steam(steam_dirs: Iterable[Path]) -> Optional[Path]:
	for steamapps in steam_dirs:
		libraries = [steamapps]
		try:
			text = (steamapps / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
		except OSError:
			text = ""
		for match in re.finditer(r'(?i)"path"\s+"([^"]+)"', text):
			libraries.append(Path(match.group(1).replace("\\\\", "\\")) / "steamapps")
		for library in libraries:
			game = library / "common" / "Hearts of Iron IV"
			if game.is_dir():
				return game
	return None


def find_game(mod_root: Path, env: Optional[Dict[str, str]] = None, steam_dirs: Optional[Iterable[Path]] = None) -> Optional[Path]:
	env = os.environ if env is None else env
	explicit = env.get("HOI4_GAME_DIR")
	if explicit and Path(explicit).is_dir():
		return Path(explicit)
	found = game_from_mcp_json(mod_root)
	if found:
		return found
	return game_from_steam(steamapps_dirs() if steam_dirs is None else steam_dirs)


# --- gfx parsing -----------------------------------------------------------------------------------------

def strip_comments(text: str) -> str:
	return re.sub(r"#[^\n]*", "", text)


def block_body(text: str, start: int) -> Tuple[str, int]:
	depth, i = 1, start
	while i < len(text) and depth:
		if text[i] == "{":
			depth += 1
		elif text[i] == "}":
			depth -= 1
		i += 1
	return text[start:i - 1], i


def field(body: str, key: str) -> Optional[str]:
	match = re.search(rf'(?i)(?<![A-Za-z0-9_]){key}\s*=\s*(?:"([^"]*)"|([^\s{{}}"]+))', body)
	if not match:
		return None
	return match.group(1) if match.group(1) is not None else match.group(2)


def parse_gfx(text: str, wanted: Set[str]) -> Dict[str, Tuple[str, int, int]]:
	"""`{sprite: (texturefile, frames, border)}` for the wanted sprite names defined in one .gfx text."""
	out: Dict[str, Tuple[str, int, int]] = {}
	text = strip_comments(text)
	for match in BLOCK_START.finditer(text):
		body, _ = block_body(text, match.end())
		name, texture = field(body, "name"), field(body, "texturefile")
		if not name or not texture or name not in wanted:
			continue
		try:
			frames = max(1, int(field(body, "noOfFrames") or 1))
		except ValueError:
			frames = 1
		corner = re.search(r"(?i)\bborderSize\s*=\s*\{[^}]*?\bx\s*=\s*(\d+)", body)
		out.setdefault(name, (texture, frames, int(corner.group(1)) if corner else 0))
	return out


def find_sprites(roots: List[Path], wanted: Set[str]) -> Dict[str, Tuple[Path, str, int, int]]:
	"""First definition wins, mod root first. Returns `{sprite: (root of its gfx file, texturefile, frames)}`."""
	found: Dict[str, Tuple[Path, str, int, int]] = {}
	for root in roots:
		interface = root / "interface"
		if not interface.is_dir():
			continue
		for gfx in sorted(interface.glob("*.gfx"), key=lambda p: p.name.lower()):
			missing = wanted - set(found)
			if not missing:
				return found
			try:
				text = gfx.read_text(encoding="utf-8-sig", errors="replace")
			except OSError:
				continue
			if not any(name in text for name in missing):
				continue
			for name, (texture, frames, border) in parse_gfx(text, missing).items():
				found.setdefault(name, (root, texture, frames, border))
	return found


# --- conversion ------------------------------------------------------------------------------------------

def inside(path: Path, root: Path) -> bool:
	try:
		path.resolve().relative_to(root.resolve())
		return True
	except (ValueError, OSError):
		return False


def locate_texture(texture: str, roots: List[Path]) -> Optional[Path]:
	relative = texture.replace("\\", "/").lstrip("/")
	for root in roots:
		path = root / relative
		if path.is_file() and inside(path, root):
			return path
	return None


def convert(source: Path, target: Path, frames: int, frame: int = 0) -> bool:
	try:
		from PIL import Image
	except ImportError:
		return False
	try:
		with Image.open(source) as image:
			image.load()
			image = image.convert("RGBA")
			if frames > 1:
				width = image.width // frames
				image = image.crop((frame * width, 0, (frame + 1) * width, image.height))
			target.parent.mkdir(parents=True, exist_ok=True)
			image.save(target, "PNG")
		return True
	except (OSError, ValueError, EOFError, SyntaxError, Image.DecompressionBombError):  # an undecodable texture is left out, never an error
		return False


def load_cache(path: Path) -> Dict[str, Any]:
	try:
		data = json.loads(path.read_text(encoding="utf-8"))
		return data if isinstance(data, dict) else {}
	except (OSError, ValueError):
		return {}


def resolve_assets(design: Dict[str, Any], mod_root: Path, out_dir: Path, *,
		env: Optional[Dict[str, str]] = None, steam_dirs: Optional[Iterable[Path]] = None) -> Dict[str, str]:
	mod_root, out_dir = Path(mod_root), Path(out_dir)
	wanted = wanted_sprites(design)
	if not wanted:
		return {}
	game = find_game(mod_root, env, steam_dirs)
	if game is None:
		return {}
	roots = [mod_root, game]
	sprites = find_sprites(roots, set(wanted.values()))
	assets_dir = out_dir / "assets"
	cache_path = assets_dir / "index.json"
	cache = load_cache(cache_path)
	result: Dict[str, str] = {}
	for key, sprite in sorted(wanted.items()):
		if sprite not in sprites:
			continue
		_, texture, frames, _border = sprites[sprite]
		source = locate_texture(texture, roots)
		if source is None:
			continue
		try:
			stat = source.stat()
		except OSError:
			continue
		if stat.st_size > MAX_TEXTURE_BYTES:
			continue
		file_name = SAFE_NAME.sub("_", sprite) + ".png"
		target = assets_dir / file_name
		stamp = {"src": source.name, "mtime": stat.st_mtime_ns, "size": stat.st_size, "frames": frames}
		if not (target.is_file() and cache.get(sprite) == stamp):
			if not convert(source, target, frames):
				continue
			cache[sprite] = stamp
		result[key] = f"assets/{file_name}"
	if result:
		assets_dir.mkdir(parents=True, exist_ok=True)
		cache_path.write_text(json.dumps(cache, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
	return result


# --- skin: the game's own window textures as CSS ---------------------------------------------------------

# Sprite names read from the vanilla interface files: the focus plates and the focus window background from
# nationalfocusview.gfx, the exclusive marker from nationalfocusview.gui, the shared frames and buttons from core.gfx.
PANEL = "GFX_tiled_window_thin_border2"
HEADER = "GFX_tiled_header_1"
BUTTON = "GFX_button_148x34"
FOCUS_BG = "GFX_tiled_focus_bg"
FOCUS_BG_BASE = "GFX_tiled_bg"
PLATES = {"unavailable": "GFX_focus_unavailable", "can_start": "GFX_focus_can_start", "completed": "GFX_focus_completed"}
EXCLUSIVE = "GFX_focus_link_exclusive"
PROGRESS_BAR = "gfx/interface/prod_progress_bar2.dds"
PROGRESS_BG = "gfx/interface/prod_progress_bar2_bg.dds"
SLICE_CAP = 8  # the metal rim of the frame textures is a few pixels; the rest of a 64 pixel corner is empty


class Skin:
	"""Converts the textures CSS needs, keeps the PNG cache in `out_dir/skin/`, hands out data URIs."""

	def __init__(self, roots: List[Path], out_dir: Path, wanted: Set[str]) -> None:
		self.roots = roots
		self.dir = out_dir / "skin"
		self.sprites = find_sprites(roots, wanted)
		self.cache = load_cache(self.dir / "index.json")
		self.used: List[str] = []
		self.dirty = False

	def _png(self, label: str, source: Path, frames: int, frame: int) -> Optional[Tuple[bytes, Tuple[int, int]]]:
		try:
			stat = source.stat()
		except OSError:
			return None
		if stat.st_size > MAX_TEXTURE_BYTES:
			return None
		target = self.dir / (SAFE_NAME.sub("_", label) + ".png")
		stamp = {"src": source.name, "mtime": stat.st_mtime_ns, "size": stat.st_size, "frames": frames, "frame": frame}
		if not (target.is_file() and self.cache.get(label) == stamp):
			if not convert(source, target, frames, frame):
				return None
			self.cache[label] = stamp
			self.dirty = True
		try:
			from PIL import Image
			data = target.read_bytes()
			with Image.open(io.BytesIO(data)) as image:
				return data, image.size
		except (OSError, ValueError, EOFError, SyntaxError, Image.DecompressionBombError):
			return None

	def image(self, sprite: str, frame: int = 0) -> Optional[Tuple[str, Tuple[int, int], int]]:
		"""`(data URI, (width, height), border)` of one frame of a sprite, or None."""
		if sprite not in self.sprites:
			return None
		_, texture, frames, border = self.sprites[sprite]
		source = locate_texture(texture, self.roots)
		if source is None or frame >= frames:
			return None
		label = sprite if frame == 0 else f"{sprite}_f{frame + 1}"
		return self._finish(label, self._png(label, source, frames, frame), border)

	def file(self, texture: str) -> Optional[Tuple[str, Tuple[int, int], int]]:
		source = locate_texture(texture, self.roots)
		if source is None:
			return None
		label = Path(texture).stem
		return self._finish(label, self._png(label, source, 1, 0), 0)

	def _finish(self, label: str, made: Optional[Tuple[bytes, Tuple[int, int]]], border: int) -> Optional[Tuple[str, Tuple[int, int], int]]:
		if made is None:
			return None
		self.used.append(label)
		return "data:image/png;base64," + base64.b64encode(made[0]).decode("ascii"), made[1], border

	def save(self) -> None:
		if self.dirty:
			self.dir.mkdir(parents=True, exist_ok=True)
			(self.dir / "index.json").write_text(json.dumps(self.cache, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def _frame_rule(selector: str, image: Optional[Tuple[str, Tuple[int, int], int]], slice_: int, extra: str = "") -> str:
	"""A rule that draws a cornered texture as a CSS border image with the given slice."""
	if image is None:
		return ""
	uri = image[0]
	width = min(slice_ or SLICE_CAP, SLICE_CAP)
	return (f"{selector}{{border:{width}px solid transparent;border-image:url({uri}) {width} fill/{width}px stretch;"
		f"border-radius:0;{extra}}}\n")


# Per-kind sprite names. Decisions: countrydecisionview.gfx/.gui. Balance of power: powerbalanceview.gfx/.gui.
# Research tree: countrytechtreeview.gfx, countrytechnologyview.gfx/.gui. Frames of an item background follow the
# order of the texture (grey, green, stamped), which the game picks in code.
DECISION = {"window": "GFX_tiled_window2_1b_border", "title": "GFX_header_bg", "desc": "GFX_tiled_decisions_bg_small",
	"category": "GFX_category_header_bg", "item": "GFX_decision_item_bg"}
DECISION_BARS = {"good": "gfx/interface/decisionview/decision_progress_good.dds", "bad": "gfx/interface/decisionview/decision_progress_bad.dds",
	"bg": "gfx/interface/decisionview/decision_progress_bg.dds"}
POWER = {"background": "GFX_bop_background", "frame": "GFX_bop_bar_frame", "splitter": "GFX_bop_splitter", "needle": "GFX_bop_needle",
	"item": "GFX_decision_item_bg"}
TECH = {"window": "GFX_tiled_window_2b_border", "field": "GFX_tiled_plain_bg2", "available": "GFX_technology_available_item_bg",
	"unavailable": "GFX_technology_unavailable_item_bg", "researched": "GFX_technology_researched_item_bg", "slot": "GFX_research_line_bg",
	"tabs": "GFX_techtree_tabs"}
TECH_BARS = {"fill": "gfx/interface/research_progressbar.dds", "bg": "gfx/interface/research_progressbar_bg.dds"}
LEDGER = {"box": "GFX_tiled_decisions_bg_small", "band": "GFX_header_bg"}
KIND_SPRITES = {"decisions": DECISION, "balance_of_power": POWER, "tech_tree": TECH, "balance_sheet": LEDGER}


def _u(image: Tuple[str, Tuple[int, int], int]) -> str:
	return f"url({image[0]})"


def _stretch(image: Tuple[str, Tuple[int, int], int], extra: str = "") -> str:
	return f"background:{_u(image)} 0 0/100% 100% no-repeat;{extra}"


def _decisions_css(skin: "Skin", css: List[str]) -> None:
	img = {key: skin.image(name) for key, name in DECISION.items()}
	frames = [skin.image(DECISION["item"], i) for i in range(3)]
	if img["window"]:
		css.append(_frame_rule(".dec-window", img["window"], skin.sprites[DECISION["window"]][3], "background:#151410;"))
	if img["title"]:
		css.append(f".dec-window h3{{border:0;border-image:none;{_stretch(img['title'], 'margin:-8px -8px 0;padding:10px 14px;')}}}\n")
	if img["desc"]:
		css.append(_frame_rule(".dec-head", img["desc"], skin.sprites[DECISION["desc"]][3], "background:none;"))
	if img["category"]:
		css.append(f".sec-head{{display:flex;align-items:center;min-height:40px;padding:0 14px 0 58px;border:0;color:#f0e6c4;{_stretch(img['category'])}}}\n"
			".sec-head .count{color:#b9d58a}\n")
	if all(frames):
		row = "border:0;box-shadow:none;border-radius:0;padding:2px 14px;min-height:42px;"
		css.append(f".dec-row,.mis-row{{{_stretch(frames[0], row)}}}\n"
			f".dec-row.active,.mis-row.active,.mis-row.success{{{_stretch(frames[1], 'box-shadow:none;')}}}\n"
			f".dec-row.done,.mis-row.failed{{{_stretch(frames[2], 'box-shadow:none;opacity:1;')}}}\n"
			".dec-row.open:hover,.dec-row.open:focus-visible{box-shadow:none;filter:brightness(1.3)}\n"
			".dec-list,.mis-list{background:#0f0f0d}\n"
			".dec-name{font-size:14px;color:#fff}\n")
	good, bad, back = (skin.file(DECISION_BARS[k]) for k in ("good", "bad", "bg"))
	if good and bad and back:
		css.append(f".dec-bar,.mis-bar{{height:8px;border:0;{_stretch(back)}}}\n"
			f".dec-bar i,.mis-bar i{{{_stretch(good)}}}\n.dec-bar.cd i{{{_stretch(bad)}}}\n")


def _power_css(skin: "Skin", css: List[str]) -> None:
	img = {key: skin.image(name) for key, name in POWER.items()}
	if img["background"]:
		# The art is 540x160 and already holds the plate for the range name. The bar goes in the frame, as in the game's window.
		w, h = img["background"][1]
		css.append(f".bop-row{{width:{w}px;height:{h}px;border:0;background:{_u(img['background'])} 0 0/{w}px {h}px no-repeat,#0b0b0b}}\n"
			".bop-plate{border:0;background:none;border-radius:0}\n")
	if img["frame"]:
		w, h = img["frame"][1]
		css.append(f".bop-frame{{width:{w}px;height:{h}px;border:0;border-radius:0;background:{_u(img['frame'])} 0 0/{w}px {h}px no-repeat}}\n"
			f".bop-frame .bop-bar{{left:4px;top:4px;width:{w - 8}px;height:{h - 8}px;border:0;box-shadow:none;background:#05080a}}\n"
			f".bop-bar{{border:0;box-shadow:none;background:#05080a}}\n")
	if img["splitter"]:
		w, h = img["splitter"][1]  # the splitter is taller than the bar and sits across the frame
		css.append(".bop-bar .seg{border-left:0}\n"
			f".bop-bar .seg:not(:first-of-type)::after{{content:\"\";position:absolute;left:-{w // 2}px;top:-{(h - 16) // 2}px;width:{w}px;height:{h}px;"
			f"background:{_u(img['splitter'])} 0 0/{w}px {h}px no-repeat;z-index:2;pointer-events:none}}\n")
	if img["needle"]:
		w, h = img["needle"][1]
		css.append(f".bop-bar .marker .diamond{{left:-{w // 2}px;margin-top:-{h // 2}px;width:{w}px;height:{h}px;transform:none;border:0;box-shadow:none;"
			f"background:{_u(img['needle'])} center/{w}px {h}px no-repeat}}\n"
			".bop-bar .marker .line{display:none}\n"
			".bop-bar .marker:hover .diamond,.bop-bar .marker:focus-visible .diamond{box-shadow:none;filter:brightness(1.4)}\n")
	item = img["item"]
	if item:
		css.append(f".bop-action{{border:0;box-shadow:none;border-radius:0;padding:5px 14px;background:{_u(item)} 0 0/100% 100% no-repeat}}\n"
			".bop-action:hover{filter:brightness(1.3)}\n.bop-actions .body{background:#0f0f0d}\n")


def _tech_css(skin: "Skin", css: List[str]) -> None:
	img = {key: skin.image(name) for key, name in TECH.items()}
	if img["window"]:
		css.append(_frame_rule(".tech-window", img["window"], skin.sprites[TECH["window"]][3], "background:#151410;"))
	if img["field"]:
		css.append(_frame_rule(".tech-window .tree-scroll", img["field"], skin.sprites[TECH["field"]][3], "background:#1b1812;"))
	if img["available"] and img["unavailable"] and img["researched"]:
		base = "border:0;border-radius:0;box-shadow:none;padding:7px 8px 14px 10px;"
		css.append(f".tech{{{_stretch(img['available'], base)}}}\n"
			f".tech.researching{{{_stretch(img['available'], 'box-shadow:0 0 9px 1px #b9d58a;')}}}\n"
			f".tech.done{{{_stretch(img['researched'], 'box-shadow:none;')}}}\n"
			f".tech.locked,.tech.unavailable,.tech.excluded{{{_stretch(img['unavailable'], 'box-shadow:none;')}}}\n"
			".tech.excluded{opacity:.6}\n"
			".tech .nm{color:#241a0a;text-shadow:0 1px 0 #ffffff40}.tech .meta{color:#4a3b1c}.tech .yr{color:#5a3c06}\n"
			".tech.done .nm{color:#f4f6e8;text-shadow:0 1px 1px #000}.tech.done .meta{color:#c9d7bb}.tech.done .yr{color:#e8e0a0}\n"
			".tech.locked .nm,.tech.unavailable .nm,.tech.excluded .nm{color:#f2f2f2;text-shadow:0 1px 2px #000,0 0 3px #000}.tech.locked .meta,.tech.unavailable .meta,.tech.excluded .meta,.tech.locked .yr,.tech.unavailable .yr,.tech.excluded .yr{color:#dcdcdc;text-shadow:0 1px 2px #000}\n"
			".tech.open:hover,.tech.open:focus-visible,.tech.researching:hover{box-shadow:0 0 8px #e3c77a;filter:brightness(1.1)}\n"
			".tech.open .nm,.tech.researching .nm{color:#120c02;font-weight:600;text-shadow:0 1px 0 #ffffff55}\n"
			".tech.open .meta,.tech.researching .meta,.tech.open .yr,.tech.researching .yr,.tech.ahead.open .yr,.tech.ahead.researching .note,.tech.open .note,.tech.researching .note{color:#120c02;font-weight:700;text-shadow:0 1px 0 #ffffff66}\n"
			".tech.ahead.open .yr{color:#5a1d00}\n")
	if img["slot"]:
		css.append(f".tech-window .slot{{border:0;box-shadow:none;border-radius:0;padding:4px 18px 4px 14px;{_stretch(img['slot'])}}}\n"
			f".tech-window .slot.free{{border:0;background:linear-gradient(#000a,#000a),{_u(img['slot'])} 0 0/100% 100% no-repeat}}\n"
			".tech-window .slot b{color:#f0e6c4}.tech-window .slot .sleft{color:#c9d2c0}\n")
	tabs = [skin.image(TECH["tabs"], i) for i in range(2)]
	if all(tabs):
		css.append(f".tech-window .tab{{border:0;border-radius:0;padding:8px 18px 6px;opacity:1;box-shadow:none;color:#d6d2c2;{_stretch(tabs[1])}}}\n"
			f".tech-window .tab.on{{color:#f0e6c4;{_stretch(tabs[0])}}}\n.tech-window .tab:hover:not(.on){{filter:brightness(1.3)}}\n")
	fill, back = skin.file(TECH_BARS["fill"]), skin.file(TECH_BARS["bg"])
	if fill and back:
		css.append(f".tech-window .pbar,.tech .bar{{border:0;height:6px;{_stretch(back)}}}\n.tech-window .pbar i,.tech .bar i{{{_stretch(fill)}}}\n")


def _ledger_css(skin: "Skin", css: List[str]) -> None:
	box, band = skin.image(LEDGER["box"]), skin.image(LEDGER["band"])
	if box:
		width = min(skin.sprites[LEDGER["box"]][3] or SLICE_CAP, SLICE_CAP)
		frame = f"border:{width}px solid transparent;border-image:{_u(box)} {width} fill/{width}px stretch;border-radius:0;box-shadow:none;"
		css.append(f".ledger,.sheet-chart{{{frame}background:none}}\n.ledger table{{border:0;box-shadow:none;background:none}}\n"
			".sheet-chart{padding:0}\n.sheet-chart svg{background:none}\n")
	if band:
		# The header texture ends in a square plate for a button. A ledger band has no button, so the texture is
		# drawn wider than the band and the plate lies outside it.
		css.append(f".ledger tr.head th,.sheet-chart h4{{border:0;background:{_u(band)} 0 0/125% 100% no-repeat;padding:9px 12px;color:#f0e6c4;}}\n")


_KIND_BUILDERS = {"decisions": _decisions_css, "balance_of_power": _power_css, "tech_tree": _tech_css, "balance_sheet": _ledger_css}


def skin_css(design: Dict[str, Any], mod_root: Path, out_dir: Path, *,
		env: Optional[Dict[str, str]] = None, steam_dirs: Optional[Iterable[Path]] = None) -> str:
	"""CSS that dresses the page in the game's own interface textures. Empty when no game is found."""
	mod_root, out_dir = Path(mod_root), Path(out_dir)
	game = find_game(mod_root, env, steam_dirs)
	if game is None:
		return ""
	names = {PANEL, HEADER, BUTTON, EXCLUSIVE, FOCUS_BG, FOCUS_BG_BASE, *PLATES.values(), *KIND_SPRITES.get(str(design.get("kind")), {}).values()}
	skin = Skin([mod_root, game], out_dir, names)
	css: List[str] = ["/* skin: the game's own interface textures */\n"]

	panel, header, button = skin.image(PANEL), skin.image(HEADER), skin.image(BUTTON)
	slice_of = lambda image, sprite: skin.sprites[sprite][3] if image else 0
	css.append(_frame_rule(".hoi-panel", panel, slice_of(panel, PANEL), "background:#151410;box-shadow:0 2px 6px #0009;"))
	width = min(slice_of(header, HEADER) or SLICE_CAP, SLICE_CAP)
	css.append(_frame_rule(".hoi-panel h3", header, slice_of(header, HEADER),
		f"margin:-{SLICE_CAP}px -{SLICE_CAP}px 0;padding:2px 10px;background:none;color:#f0e6c4;text-shadow:0 1px 1px #000;"))
	if button:
		css.append(_frame_rule(".hoi-btn", button, 8, "background:none;box-shadow:none;padding:1px 8px;color:#ece6d2;"))
		css.append(".hoi-btn:hover:not(:disabled){filter:brightness(1.3)}\n.hoi-btn:active:not(:disabled){filter:brightness(.85)}\n")
	del width

	if design.get("kind") == "focus_tree":
		plates = {key: skin.image(sprite) for key, sprite in PLATES.items()}
		if all(plates.values()):
			def plate(selector: str, key: str, extra: str = "") -> None:
				image = plates[key]
				w, h = image[1]  # type: ignore[index]
				css.append(f"{selector}{{background:url({image[0]}) 0 0/100% 100% no-repeat;"  # type: ignore[index]
					f"width:{w}px;height:{h}px;margin-top:-14px;padding:5px 12px 0;border:0;box-shadow:none;border-radius:0;zoom:.74;{extra}}}\n")
			plate(".focus .plate", "unavailable")
			plate(".focus.open .plate", "can_start")
			plate(".focus.current .plate", "can_start", "box-shadow:none;")
			plate(".focus.done .plate", "completed")
			plate(".focus.locked .plate,.focus.unavailable .plate,.focus.excluded .plate", "unavailable")
			css.append(".focus .plate span{font-size:15px;color:#fff;text-shadow:0 1px 1px #000}\n"
				".focus.current .plate span{color:#d8f0b8}\n"
				".focus.locked .plate span,.focus.unavailable .plate span,.focus.excluded .plate span{color:#a9a496}\n"
				".focus.open:hover .plate,.focus.open:focus-visible .plate{box-shadow:none;filter:brightness(1.3)}\n")
		focus_bg, base = skin.image(FOCUS_BG), skin.image(FOCUS_BG_BASE)
		if focus_bg:
			css.append(f".tree-scroll{{background:url({focus_bg[0]}) center top/100% 100% no-repeat,#16171c}}\n")
		elif base:
			css.append(f".tree-scroll{{background:url({base[0]}) 0 0/auto repeat,#16171c}}\n")
		bar, back = skin.file(PROGRESS_BAR), skin.file(PROGRESS_BG)
		if bar and back:
			css.append(f".focus .bar,.focus-window .pbar{{background:url({back[0]}) 0 0/100% 100% no-repeat;border:0;height:8px}}\n"
				f".focus .bar i,.focus-window .pbar i{{background:url({bar[0]}) 0 0/110px 100% no-repeat}}\n")
		marker = skin.image(EXCLUSIVE)
		if marker:  # the marker is an SVG group, which a background cannot reach: expose the texture for a script hook
			css.append(f".tree{{--skin-exclusive:url({marker[0]})}}\n")
	builder = _KIND_BUILDERS.get(str(design.get("kind")))
	if builder:
		builder(skin, css)
	skin.save()
	return "".join(c for c in css if c)
