"""Measured layout faults of a rendered HOI4 window, read from the layout JSON that `hoi4.gui_render` writes.

These are the faults a render can measure, so no reviewer has to notice them:

- content that touches a frame: an icon, bar or button closer than FRAME_INSET pixels to the edge of the nearest panel
  drawn with a framed (cornered-tile) background inside the window
- matching panels that differ: the same icon or button in sibling panels of equal size has another size or position
- ragged columns: the same text in sibling panels runs to a different number of lines
- cut-off text: measured text larger than its fixed box
- unclear button labels: a button whose whole label could mean navigation or a reply, such as Back or OK

Usage: `layout_check.py <window>-layout.json` prints one `fault:` line per finding and exits 1 when there is one.
`preview.py add --layout <file>` runs the same checks and records each finding as a failed item.
"""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

FRAME_INSET = 4
TOLERANCE = 2
# Drawn elements that can cover a frame. Containers and grids are layout regions, often laid edge to edge by design.
DRAWN_TYPES = ("iconType", "buttonType", "progressbarType", "checkboxType")
# Scrollbars and their parts sit on a list's frame by design in the base game's own windows.
SCROLLBAR_TYPES = ("extendedScrollbarType", "scrollbarType")
VARYING_NAME_PARTS = ("fill", "progress")
# A whole button label that reads as navigation or a reply, not as the action (window-quality.md, rule 2).
UNCLEAR_LABELS = ("back", "ok", "okay", "yes", "no", "next", "go", "select", "click", "button", "here")


def visible_elements(layout: Dict[str, Any]) -> List[Dict[str, Any]]:
	scene = layout.get("scene", layout)
	return [element for element in scene.get("elements", []) if element.get("visible", True) and element.get("rect")]


def box(element: Dict[str, Any]) -> List[float]:
	rect = element["rect"]
	return [rect["x"], rect["y"], rect["x"] + rect["width"], rect["y"] + rect["height"]]


def is_frame(element: Dict[str, Any]) -> bool:
	return element.get("elementType") == "background" and element.get("spriteRenderMode") == "cornered-tile"


def framed_ids(elements: List[Dict[str, Any]]) -> Dict[str, str]:
	"""Map each container id that draws a frame to its name."""
	by_id = {element["id"]: element for element in elements}
	return {element["parentId"]: by_id[element["parentId"]]["name"] for element in elements
		if is_frame(element) and element.get("parentId") in by_id}


def frame_ancestor(element: Dict[str, Any], by_id: Dict[str, Dict[str, Any]], framed: Dict[str, str]) -> Optional[Dict[str, Any]]:
	parent = by_id.get(element.get("parentId", ""))
	while parent is not None:
		if parent["id"] in framed:
			return parent
		parent = by_id.get(parent.get("parentId", ""))
	return None


def frame_faults(elements: List[Dict[str, Any]]) -> List[str]:
	by_id = {element["id"]: element for element in elements}
	framed = framed_ids(elements)
	faults, reported = [], set()
	for element in elements:
		rect = element["rect"]
		if element.get("elementType") in SCROLLBAR_TYPES:
			reported.add(element["id"])
			continue
		if element.get("parentId") in reported:
			reported.add(element["id"])
			continue
		if element.get("elementType") not in DRAWN_TYPES or rect["width"] <= 0 or rect["height"] <= 0:
			continue
		frame = frame_ancestor(element, by_id, framed)
		# A root window's own frame often carries full-bleed art by design; panels inside it are judged here.
		if frame is None or not frame.get("parentId"):
			continue
		inner, outer = box(element), box(frame)
		inset = min(inner[0] - outer[0], inner[1] - outer[1], outer[2] - inner[2], outer[3] - inner[3])
		if inset < FRAME_INSET:
			reported.add(element["id"])
			faults.append(f"{element['name']} sits {inset:.0f}px from the frame of {frame['name']}, so it covers the border "
				f"(keep {FRAME_INSET}px or more inside)")
	return faults


def descendants(container: Dict[str, Any], children: Dict[str, List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
	found, queue = [], list(children.get(container["id"], []))
	while queue:
		element = queue.pop(0)
		found.append(element)
		queue.extend(children.get(element["id"], []))
	return found


def sibling_panels(elements: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
	groups: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = {}
	for element in elements:
		if element.get("elementType") != "containerWindowType" or not element.get("parentId"):
			continue
		rect = element["rect"]
		groups.setdefault((element["parentId"], round(rect["width"]), round(rect["height"])), []).append(element)
	return [group for group in groups.values() if len(group) > 1]


def panel_tokens(group: List[Dict[str, Any]]) -> List[str]:
	"""The part of each panel's name that differs, in whole `_` words: east_indies in bmt_tc_east_indies_panel."""
	parts = [element["name"].split("_") for element in group]
	prefix = len(os.path.commonprefix(parts))
	suffix = len(os.path.commonprefix([list(reversed(words)) for words in parts]))
	return ["_".join(words[prefix:len(words) - suffix]) for words in parts]


def text_lines(element: Dict[str, Any]) -> Optional[int]:
	text = element.get("text")
	return len(text.get("lines") or []) if isinstance(text, dict) else None


def compare_matches(key: str, matches: List[Tuple[Any, ...]], panels: str) -> List[str]:
	faults = []
	if any(count is not None for _, _, count, _ in matches):
		lines = [count for _, _, count, _ in matches if count is not None]
		if len(set(lines)) > 1:
			faults.append(f"{key} runs to {', '.join(str(count) for count in lines)} lines in the matching panels {panels}, "
				"so the columns look ragged: give each the same number of lines")
		return faults
	if any(kind not in DRAWN_TYPES for _, _, _, kind in matches):
		return faults
	varying = any(part in key.lower() for part in VARYING_NAME_PARTS)
	sizes = {(round(rect["width"]), round(rect["height"])) for _, rect, _, _ in matches}
	widths = sorted({w for w, _ in sizes})
	heights = sorted({h for _, h in sizes})
	if not varying and (widths[-1] - widths[0] > TOLERANCE or heights[-1] - heights[0] > TOLERANCE):
		listed = ", ".join(f"{w}x{h}" for w, h in sorted(sizes))
		faults.append(f"{key} has different sizes in the matching panels {panels}: {listed}")
	offsets = [(rect["x"] - origin[0], rect["y"] - origin[1]) for origin, rect, _, _ in matches]
	if max(abs(dx - offsets[0][0]) + abs(dy - offsets[0][1]) for dx, dy in offsets) > TOLERANCE:
		faults.append(f"{key} sits at a different place in each of the matching panels {panels}")
	return faults


def panel_faults(elements: List[Dict[str, Any]]) -> List[str]:
	children: Dict[str, List[Dict[str, Any]]] = {}
	for element in elements:
		children.setdefault(element.get("parentId", ""), []).append(element)
	faults = []
	for group in sibling_panels(elements):
		tokens = panel_tokens(group)
		if not all(tokens):
			continue
		matched: Dict[str, List[Tuple[Any, ...]]] = {}
		for panel, token in zip(group, tokens):
			origin = (panel["rect"]["x"], panel["rect"]["y"])
			for element in descendants(panel, children):
				key = element["name"].replace(token, "*")
				matched.setdefault(key, []).append((origin, element["rect"], text_lines(element), element.get("elementType")))
		panels = "/".join(tokens)
		for key, matches in matched.items():
			if len(matches) > 1:
				faults.extend(compare_matches(key, matches, panels))
	return faults


def text_faults(elements: List[Dict[str, Any]]) -> List[str]:
	faults = []
	for element in elements:
		text = element.get("text")
		if not isinstance(text, dict) or not text.get("fixedSize"):
			continue
		rect = element["rect"]
		if (text.get("measuredHeight") or 0) > rect["height"] + 1 or (text.get("measuredWidth") or 0) > rect["width"] + 1:
			faults.append(f"the text of {element['name']} ({text.get('measuredWidth')}x{text.get('measuredHeight')}) "
				f"does not fit its {rect['width']:.0f}x{rect['height']:.0f} box")
	return faults


def label_faults(elements: List[Dict[str, Any]]) -> List[str]:
	faults, seen = [], set()
	for element in elements:
		text = element.get("text")
		if element.get("elementType") != "buttonType" or not isinstance(text, dict):
			continue
		label = " ".join(text.get("lines") or []).strip().strip(".!").lower()
		if label in UNCLEAR_LABELS and label not in seen:
			seen.add(label)
			faults.append(f"the button label \"{label.capitalize()}\" ({element['name']}) can mean navigation or a reply: "
				"name what the button does with a verb that has no second meaning")
	return faults


def layout_faults(layout: Dict[str, Any]) -> List[str]:
	elements = visible_elements(layout)
	return frame_faults(elements) + panel_faults(elements) + text_faults(elements) + label_faults(elements)


def read_layout(path: Path) -> Dict[str, Any]:
	try:
		layout: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
	except (OSError, ValueError) as error:
		raise ValueError(f"cannot read the layout JSON {path}: {error}") from error
	if not visible_elements(layout):
		raise ValueError(f"{path} has no laid-out elements; pass the <window>-layout.json that hoi4.gui_render writes")
	return layout


def main(argv: Optional[Sequence[str]] = None) -> int:
	parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
	parser.add_argument("layout", type=Path, help="the <window>-layout.json from hoi4.gui_render")
	args = parser.parse_args(argv)
	try:
		faults = layout_faults(read_layout(args.layout))
	except ValueError as error:
		print(error, file=sys.stderr)
		return 2
	for fault in faults:
		print(f"fault: {fault}")
	print(f"{args.layout.name}: {len(faults)} measured fault(s)")
	return 1 if faults else 0


if __name__ == "__main__":
	sys.exit(main())
