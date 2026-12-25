"""Take a window's reference picture apart, and lay the render beside it.

One JSON file is the list of parts. Every box is x0, y0, x1, y1 in the pixels of its picture:

	{"reference": "reference.png", "window": [724, 543], "parts": [
		{"name": "ground", "box": [0, 0, 1448, 1086], "patch": [{"box": [590, 30, 866, 100], "with": [290, 30, 590, 100]}]},
		{"name": "lift", "box": [37, 750, 488, 862], "patch": [{"box": [80, 765, 450, 842], "with": [130, 844, 400, 852]}], "locked": true},
		{"name": "sign_lift", "box": [84, 768, 168, 840], "from": "src/signs.png", "crop": [0, 0, 512, 512], "key": true},
		{"name": "bar", "box": [827, 274, 1286, 316], "meter": {"inner": [833, 281, 1283, 310], "full": [840, 281, 1190, 310],
			"empty": [1206, 281, 1280, 310], "frames": 21}},
		{"name": "title", "box": [602, 38, 853, 90], "text": "HYB_veil_title"}]}

- `measure <picture> [--box x0,y0,x1,y1] [--ink]` prints the long straight edges in a box (frames, rails, rows), or with
  `--ink` the bounds of the light text in it, so places and letter heights are read off and not guessed.
- `cut <parts.json> --out <folder>` writes one PNG per part that is no `text`, in its exact window size. It is cut from the
  reference, or `from` another picture (`crop`: which box of it). `patch` first covers what lies on the part, such as text,
  `with` clean ground of the same band. `key` makes a flat magenta ground (#FF00FF) transparent and trims to the rest. `locked` adds the
  dark plate for a button that cannot be used, to lie over its text (hover and press need no picture,
  `gfx/FX/buttonstate.lua` makes them). `meter` makes a strip of
  `frames` pictures from empty to full.
- `compare <parts.json> <render.png> --out <picture>` draws reference, render and their difference at the window's size (the
  even rim of a `-cropped.png` is taken off) and prints how far each part is from the reference, worst first. It ranks where to look, it does not judge.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps

Box = Tuple[int, int, int, int]
KEY = (255, 0, 255)
FEATHER = 3  # soft rim of a patch, in reference pixels
EDGE = 12  # brightness step that counts as an edge, median along the box


def to_box(values: Sequence[float]) -> Box:
	x0, y0, x1, y1 = (int(round(float(value))) for value in values)
	if x1 <= x0 or y1 <= y0:
		raise ValueError(f"empty box {x0},{y0},{x1},{y1}")
	return x0, y0, x1, y1


def edges(grey: Any, axis: int, start: int) -> List[int]:
	"""Places of the straight edges that run through the whole box, neighbours joined to one."""
	steps = np.median(np.abs(np.diff(grey, axis=axis)), axis=1 - axis)
	found: List[int] = []
	for place in np.flatnonzero(steps >= EDGE):
		if not found or start + int(place) + 1 - found[-1] > 2:
			found.append(start + int(place) + 1)
	return found


def ink(grey: Any, box: Box) -> Optional[Box]:
	light = grey > grey.max() - (grey.max() - np.median(grey)) * 0.5
	rows, columns = np.flatnonzero(light.any(axis=1)), np.flatnonzero(light.any(axis=0))
	if not len(rows):
		return None
	return box[0] + int(columns[0]), box[1] + int(rows[0]), box[0] + int(columns[-1]) + 1, box[1] + int(rows[-1]) + 1


def key_out(picture: Image.Image) -> Image.Image:
	"""Transparent where the magenta ground is, without its tint in the soft edge, trimmed to the rest."""
	pixels = np.asarray(picture.convert("RGB")).astype(float)
	alpha = np.clip((np.abs(pixels - KEY).max(axis=2) - 40) / 120, 0, 1)
	spill = np.clip(np.minimum(pixels[..., 0], pixels[..., 2]) - pixels[..., 1], 0, None)
	pixels[..., 0] -= spill
	pixels[..., 2] -= spill
	result = Image.fromarray(np.dstack([pixels, alpha * 255]).astype(np.uint8), "RGBA")
	bounds = result.getchannel("A").point(lambda value: 255 if value > 127 else 0).getbbox()
	if bounds is None:
		raise ValueError("nothing is left after taking out the magenta ground")
	return result.crop(bounds)


def locked(face: Image.Image) -> Image.Image:
	"""A dark plate in the button's shape. Laid over face, sign and text it dims all three when the button cannot be used."""
	plate = Image.new("RGBA", face.size, (22, 22, 22, 255))
	plate.putalpha(face.getchannel("A").point(lambda value: value * 4 // 10))
	return plate


def read_parts(path: Path) -> Tuple[Dict[str, Any], Image.Image, float, float]:
	data = json.loads(path.read_text(encoding="utf-8"))
	reference = Image.open(path.parent / data["reference"]).convert("RGB")
	width, height = data["window"]
	return data, reference, width / reference.width, height / reference.height


def in_window(part: Dict[str, Any], across: float, down: float) -> Box:
	x0, y0, x1, y1 = part["box"]
	return to_box((x0 * across, y0 * down, x1 * across, y1 * down))


def tile(picture: Image.Image, size: Tuple[int, int]) -> Image.Image:
	"""Fill a size with one piece of ground, every second copy mirrored so that no seam shows."""
	result = Image.new("RGBA", size)
	for row in range(-(-size[1] // picture.height)):
		for column in range(-(-size[0] // picture.width)):
			piece = ImageOps.mirror(picture) if column % 2 else picture
			result.paste(ImageOps.flip(piece) if row % 2 else piece, (column * picture.width, row * picture.height))
	return result


def patch(picture: Image.Image, box: Box, clean: Image.Image) -> None:
	"""Lay clean ground over a box, as bright as the picture is at the box's left and right end."""
	size = (box[2] - box[0], box[3] - box[1])
	ground = np.asarray(tile(clean, size).convert("RGB")).astype(float)
	around = np.asarray(picture.convert("RGB").crop(box)).astype(float)
	left, right = (np.median(around[:, columns], axis=(0, 1)) for columns in (slice(0, 10), slice(-10, None)))
	along = np.linspace(0, 1, size[0])[None, :, None]
	ground += left * (1 - along) + right * along - np.median(ground, axis=(0, 1))
	filled = Image.fromarray(np.clip(ground, 0, 255).astype(np.uint8), "RGB")
	soft = Image.new("L", size, 0)
	soft.paste(255, (FEATHER, FEATHER, size[0] - FEATHER, size[1] - FEATHER))
	picture.paste(filled, box[:2], soft.filter(ImageFilter.GaussianBlur(FEATHER / 2)))


def meter(picture: Image.Image, spec: Dict[str, Any], corner: Tuple[int, int], size: Tuple[int, int]) -> Image.Image:
	"""A strip of bars, the first empty, the last full."""
	x0, y0, x1, y1 = to_box(spec["inner"])
	inner = (x1 - x0, y1 - y0)
	full, empty = (tile(picture.crop(to_box(spec[name])), inner) for name in ("full", "empty"))
	strip = Image.new("RGBA", (size[0] * spec["frames"], size[1]))
	for index in range(spec["frames"]):
		bar = picture.crop((*corner, corner[0] + spec["width"], corner[1] + spec["height"]))
		bar.paste(empty, (x0 - corner[0], y0 - corner[1]))
		filled = round(inner[0] * index / (spec["frames"] - 1))
		if filled:
			bar.paste(full.crop((0, 0, filled, inner[1])), (x0 - corner[0], y0 - corner[1]))
		strip.paste(bar.resize(size, Image.LANCZOS), (index * size[0], 0))
	return strip


def texture(part: Dict[str, Any], folder: Path, reference: Image.Image, size: Tuple[int, int]) -> Image.Image:
	source = Image.open(folder / part["from"]).convert("RGBA") if "from" in part else reference.convert("RGBA")
	whole = (0, 0, source.width, source.height) if "from" in part else part["box"]
	x0, y0, x1, y1 = to_box(part.get("crop", whole))
	clean = [(to_box(spot["box"]), source.crop(to_box(spot["with"]))) for spot in part.get("patch", [])]
	for box, ground in clean:
		patch(source, box, ground)
	if "meter" in part:
		return meter(source, {**part["meter"], "width": x1 - x0, "height": y1 - y0}, (x0, y0), size)
	face = source.crop((x0, y0, x1, y1))
	return (key_out(face) if part.get("key") else face).resize(size, Image.LANCZOS)


def cut(path: Path, out: Path) -> List[str]:
	data, reference, across, down = read_parts(path)
	out.mkdir(parents=True, exist_ok=True)
	lines = []
	for part in data["parts"]:
		x0, y0, x1, y1 = in_window(part, across, down)
		note = "text"
		if "text" not in part:
			face = texture(part, path.parent, reference, (x1 - x0, y1 - y0))
			face.save(out / f"{part['name']}.png")
			if part.get("locked"):
				locked(face).save(out / f"{part['name']}_locked.png")
			note = f"{part['name']}.png {face.width}x{face.height}"
		lines.append(f"{part['name']}: x {x0} y {y0}, {x1 - x0}x{y1 - y0}, {note}")
	return lines


def compare(path: Path, render: Path, out: Path) -> List[str]:
	data, reference, across, down = read_parts(path)
	size = tuple(data["window"])
	drawn = Image.open(render).convert("RGB")
	margin = (drawn.width - size[0]) // 2, (drawn.height - size[1]) // 2
	if margin[0] == margin[1] and 0 < margin[0] <= 40:  # the even rim of a `-cropped.png`
		drawn = drawn.crop((margin[0], margin[1], margin[0] + size[0], margin[1] + size[1]))
	if drawn.size != size:
		raise ValueError(f"the render is {drawn.width}x{drawn.height}, the window {size[0]}x{size[1]}: crop it to the window at scale 1")
	wanted = reference.resize(size, Image.LANCZOS)
	# a soft copy, so a letter one pixel aside does not count like a missing part
	difference = ImageChops.difference(wanted.filter(ImageFilter.GaussianBlur(2)), drawn.filter(ImageFilter.GaussianBlur(2)))
	sheet = Image.new("RGB", (size[0] * 3 + 40, size[1]), (110, 110, 110))
	for index, picture in enumerate((wanted, drawn, difference.point(lambda value: min(255, value * 3)))):
		sheet.paste(picture, (index * (size[0] + 20), 0))
	sheet.save(out)
	values = np.asarray(difference).astype(float).mean(axis=2)
	rows = []
	for part in data["parts"]:
		x0, y0, x1, y1 = in_window(part, across, down)
		rows.append((float(values[y0:y1, x0:x1].mean()) / 2.55, part["name"]))
	return [f"{share:5.1f} %  {name}" for share, name in sorted(rows, reverse=True)]


def main(argv: Optional[Sequence[str]] = None) -> int:
	parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	commands = parser.add_subparsers(dest="command", required=True)
	measure = commands.add_parser("measure", help="edges or text bounds in the reference")
	measure.add_argument("picture", type=Path)
	measure.add_argument("--box", help="x0,y0,x1,y1, default the whole picture")
	measure.add_argument("--ink", action="store_true", help="bounds of the light text in the box")
	cutter = commands.add_parser("cut", help="one texture per part, in its exact size")
	cutter.add_argument("parts", type=Path)
	cutter.add_argument("--out", type=Path, required=True)
	beside = commands.add_parser("compare", help="reference, render and difference in one picture")
	beside.add_argument("parts", type=Path)
	beside.add_argument("render", type=Path)
	beside.add_argument("--out", type=Path, required=True)
	arguments = parser.parse_args(argv)
	try:
		if arguments.command == "cut":
			print("\n".join(cut(arguments.parts, arguments.out)))
		elif arguments.command == "compare":
			print("\n".join(compare(arguments.parts, arguments.render, arguments.out)))
		else:
			picture = Image.open(arguments.picture).convert("L")
			box = to_box(arguments.box.split(",")) if arguments.box else (0, 0, picture.width, picture.height)
			grey = np.asarray(picture.crop(box)).astype(float)
			if arguments.ink:
				print("text", ink(grey, box))
			else:
				print("rows", edges(grey, 0, box[1]))
				print("columns", edges(grey, 1, box[0]))
	except (OSError, ValueError, KeyError) as error:
		print(f"error: {error}", file=sys.stderr)
		return 2
	return 0


if __name__ == "__main__":
	sys.exit(main())
