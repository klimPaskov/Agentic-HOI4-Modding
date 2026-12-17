#!/usr/bin/env python3
"""Playable prototype pages: a clickable draft of a design, made before any script is written.

A design is one JSON file (schema `hoi4-prototype/1`, described in `docs/prototype-pages.md`). This script
checks it and writes one static page per design into the preview gallery, under the Prototypes tab:

	python -B .tools/preview/prototype.py check <design.json>
	python -B .tools/preview/prototype.py build <design.json> [--open]
	python -B .tools/preview/prototype.py build --sample kessmark-focus-tree
	python -B .tools/preview/prototype.py samples

The page holds state, reacts to clicks, shows tooltips and lets every key number move on a slider. It is a
draft of the design, never the game: the renders of the real source by HOI4 Agent Tools stay the next step.
Exit status: 0 ok, 1 the design has faults, 2 bad input.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import importlib
import json
import re
import sys
import webbrowser
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import frame

SCHEMA = "hoi4-prototype/1"
STORE = ".hoi4-agent/previews"
ASSETS = HERE / "prototype_assets"
SAMPLES = HERE / "prototype_samples"
KINDS: Dict[str, str] = {
	"focus_tree": "Focus tree",
	"decisions": "Decision category",
	"balance_of_power": "Balance of power",
	"tech_tree": "Research tree",
	"balance_sheet": "Balance sheet",
}
KIND_ORDER = list(KINDS)
TREE_KINDS = ("focus_tree", "tech_tree")
SOURCES = ("vanilla", "mod", "design", "estimate")
# The words the page shows for each source, the same in the note and on every slider (runtime.js SOURCE_TEXT).
SOURCE_TEXT: Dict[str, str] = {"vanilla": "base game", "mod": "this mod's files", "design": "design choice",
	"estimate": "estimate, to be tested"}
ID = re.compile(r"^[a-z0-9_]+$")
SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
REF = re.compile(r"([$@])([a-z0-9_]+)")
# `#row` names a row of a balance sheet, checked by that kind.
EXPR_TOKEN = re.compile(r"\s*([0-9]*\.?[0-9]+|\$[a-z0-9_]+|@[a-z0-9_]+|#[a-z0-9_]+|min|max|clamp|round|[-+*/(),])")


# --- checks -----------------------------------------------------------------------------------------

def strings(value: Any, path: str = "") -> Iterable[Tuple[str, str]]:
	"""Every string in the design with its JSON path."""
	if isinstance(value, str):
		yield path, value
	elif isinstance(value, dict):
		for key, item in value.items():
			yield from strings(item, f"{path}.{key}" if path else key)
	elif isinstance(value, list):
		for index, item in enumerate(value):
			yield from strings(item, f"{path}[{index}]")


def expression_faults(text: str, where: str) -> List[str]:
	body = text[1:]
	position, faults = 0, []
	while position < len(body):
		if body[position:].strip() == "":
			break
		match = EXPR_TOKEN.match(body, position)
		if not match:
			faults.append(f"{where}: expression '{text}' has an unknown part at '{body[position:].strip()[:20]}'")
			break
		position = match.end()
	if body.count("(") != body.count(")"):
		faults.append(f"{where}: expression '{text}' has unbalanced brackets")
	return faults


def number_faults(design: Dict[str, Any]) -> List[str]:
	faults: List[str] = []
	seen = set()
	for index, number in enumerate(design.get("numbers") or []):
		where = f"numbers[{index}]"
		if not isinstance(number, dict):
			faults.append(f"{where}: must be an object")
			continue
		nid = number.get("id")
		if not isinstance(nid, str) or not ID.match(nid):
			faults.append(f"{where}: id must be lower case letters, digits and underscores")
		elif nid in seen:
			faults.append(f"{where}: id '{nid}' is used twice")
		seen.add(nid)
		if not isinstance(number.get("label"), str) or not number.get("label").strip():
			faults.append(f"{where}: needs a label")
		values = [number.get(key) for key in ("value", "min", "max")]
		if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
			faults.append(f"{where}: value, min and max must be numbers")
		elif not values[1] <= values[0] <= values[2]:
			faults.append(f"{where}: value {values[0]} is outside {values[1]}..{values[2]}")
		step = number.get("step", 1)
		if not isinstance(step, (int, float)) or step <= 0:
			faults.append(f"{where}: step must be a positive number")
		if "toggle" in number:
			if not isinstance(number["toggle"], bool):
				faults.append(f"{where}: toggle must be true or false")
			elif number["toggle"] and (number.get("min"), number.get("max")) != (0, 1):
				faults.append(f"{where}: a toggle is a yes or no number, so min must be 0 and max 1")
		if number.get("source") not in SOURCES:
			faults.append(f"{where}: source must be one of {', '.join(SOURCES)} (where the number comes from)")
		if not isinstance(number.get("ref"), str) or len(number.get("ref", "").strip()) < 4:
			faults.append(f"{where}: ref must say where the number comes from (a file, a vanilla value, or why it was chosen)")
	return faults


def header_faults(design: Dict[str, Any]) -> List[str]:
	"""Faults of the generic fields: schema, kind, slug, title and loop."""
	faults: List[str] = []
	if design.get("schema") != SCHEMA:
		faults.append(f"schema must be '{SCHEMA}'")
	if design.get("kind") not in KINDS:
		faults.append(f"kind must be one of {', '.join(KINDS)}")
	if not isinstance(design.get("slug"), str) or not SLUG.match(design.get("slug", "")):
		faults.append("slug must be lower case letters, digits, '-' and '_'")
	if not isinstance(design.get("title"), str) or not design["title"].strip():
		faults.append("title is missing")
	loop = design.get("loop")
	if not isinstance(loop, str) or len(loop.strip()) < 40:
		faults.append("loop must state the core loop in one paragraph (what the player does, decides and pays, and what changes)")
	elif "\n\n" in loop.strip():
		faults.append("loop must be one paragraph")
	return faults


def reference_faults(design: Dict[str, Any], resource_ids: set) -> List[str]:
	"""Faults of expressions and of `$number` and `@resource` references anywhere in the design."""
	faults: List[str] = []
	kind = design.get("kind")
	number_ids = {n.get("id") for n in design.get("numbers") or [] if isinstance(n, dict)}
	for path, text in strings({k: v for k, v in design.items() if k not in ("loop", "title")}):
		if text.startswith("="):
			faults += expression_faults(text, path)
			if "#" in text and kind != "balance_sheet":
				faults.append(f"{path}: '#row' names a balance sheet row, which a {kind} design has none of")
		if text.startswith("=") or re.fullmatch(r"[$@][a-z0-9_]+", text):
			for sigil, name in REF.findall(text):
				if sigil == "$" and name not in number_ids:
					faults.append(f"{path}: ${name} is not a number of the design")
				if sigil == "@" and name not in resource_ids:
					faults.append(f"{path}: @{name} is not a resource of the design")
	return faults


def check(design: Any) -> List[str]:
	"""Every fault of a design, generic and of its kind. An empty list means it builds."""
	if not isinstance(design, dict):
		return ["the design must be a JSON object"]
	faults = header_faults(design) + number_faults(design)
	resource_faults, resource_ids = check_resources(design)
	faults += resource_faults + reference_faults(design, resource_ids)
	kind = design.get("kind")
	if kind in KINDS:
		section = design.get(kind)
		if not isinstance(section, dict):
			faults.append(f"the design needs a '{kind}' object")
		else:
			faults += kind_module(kind).validate(design, section)
	return faults


def check_resources(design: Dict[str, Any]) -> Tuple[List[str], set]:
	"""Faults of the resources, and the set of their ids."""
	faults: List[str] = []
	resources = design.get("resources") or []
	resource_ids: set = set()
	for index, resource in enumerate(resources):
		if not isinstance(resource, dict) or not isinstance(resource.get("id"), str) or not ID.match(resource["id"]):
			faults.append(f"resources[{index}]: needs an id of lower case letters, digits and underscores")
			continue
		if resource["id"] in resource_ids:
			faults.append(f"resources[{index}]: id '{resource['id']}' is used twice")
		resource_ids.add(resource["id"])
		if not isinstance(resource.get("label"), str) or not resource["label"].strip():
			faults.append(f"resources[{index}]: needs a label")
	return faults, resource_ids


def kind_module(kind: str) -> Any:
	return importlib.import_module(f"prototype_kinds.{kind}")


# --- page ---------------------------------------------------------------------------------------------

def design_hash(design: Dict[str, Any]) -> str:
	return hashlib.sha256(json.dumps(design, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def embed(value: Any) -> str:
	return json.dumps(value, ensure_ascii=False).replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def asset(name: str) -> str:
	path = ASSETS / name
	return path.read_text(encoding="utf-8") if path.is_file() else ""


def resolve_assets(design: Dict[str, Any], mod_root: Path, out_dir: Path) -> Dict[str, str]:
	"""Pictures the page shows (focus icons, decision pictures), copied next to the page. Empty when no skin can resolve them."""
	try:
		skin = importlib.import_module("prototype_skin")
	except ImportError:
		return {}
	return inline(skin.resolve_assets(design, mod_root, out_dir), out_dir)


def inline(assets: Dict[str, str], out_dir: Path) -> Dict[str, str]:
	"""Each picture as a data URI, so the page is one self-contained file that opens anywhere, even as a snapshot or an attachment."""
	result = {}
	for name, relative in assets.items():
		path = out_dir / relative
		if path.is_file() and path.suffix.lower() == ".png":
			result[name] = "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")
	return result


def skin_style(design: Dict[str, Any], mod_root: Path, out_dir: Path) -> str:
	"""CSS that dresses the page in the game's own interface textures, empty when the game is not found."""
	try:
		skin = importlib.import_module("prototype_skin")
	except ImportError:
		return ""
	return skin.skin_css(design, mod_root, out_dir) if hasattr(skin, "skin_css") else ""


def page_html(design: Dict[str, Any], store: Path, assets: Dict[str, str], skin: str = "") -> str:
	data = dict(design)
	data["_hash"] = design_hash(design)
	data["_assets"] = assets
	data["_skinned"] = bool(skin)
	kind = design["kind"]
	style = asset("runtime.css") + asset(f"{kind}.css") + skin
	# The tree view (pan, zoom, moving nodes, export) is shared by the kinds whose content is a tree.
	tree = asset("treeview.js") + "\n" if kind in TREE_KINDS else ""
	script = f"const DESIGN = {embed(data)};\n" + asset("runtime.js") + "\n" + tree + asset(f"{kind}.js") + "\nPROTO.start();\n"
	used = {n["source"] for n in design.get("numbers") or []}
	sources = [text for key, text in SOURCE_TEXT.items() if key in used]
	note = (f"<p class='proto-note'><b>Prototype.</b> A playable draft of the design, not the game. "
		f"Every key number names where it comes from ({', '.join(html.escape(s) for s in sources) or 'no numbers'}). "
		"Hover a number or a control for details. The real files come next, and their render with HOI4 Agent Tools is the check that counts.</p>")
	body = f"{note}<div id='proto'></div>"
	return frame.page(f"{design['title']} (prototype)", "prototypes.html", body, store=store, prefix="../",
		heading=f"{KINDS[kind]}: {design['title']}", extra_style=style, script=script)


INDEX_STYLE = """
.protos{display:grid;grid-template-columns:repeat(auto-fill,minmax(380px,1fr));gap:14px;padding:4px 24px 24px}
a.proto-card{display:flex;flex-direction:column;gap:6px;padding:12px 14px;text-decoration:none;color:#dcd8cc;
background:linear-gradient(180deg,#1a232b,#121920);border:1px solid #05080a;border-radius:3px;
box-shadow:inset 0 0 0 1px #4f5d66,inset 0 1px 0 1px #ffffff14,0 2px 6px #0009}
a.proto-card:hover,a.proto-card:focus-visible{box-shadow:inset 0 0 0 1px #e3c77a,0 2px 10px #000c;outline:none}
.proto-card .pk{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:#8f969a}
.proto-card .pt{font-size:17px;font-weight:700;color:#e3c77a;text-shadow:0 1px 1px #000}
.proto-card .pl{font-size:13.5px;line-height:1.45;flex:1}
.proto-card .pm{font-size:12px;color:#8f969a;border-top:1px solid #ffffff12;padding-top:6px}
.proto-card .open{color:#e3c77a;font-size:13px}
"""


def index_html(store: Path, entries: List[Dict[str, Any]]) -> str:
	cards = []
	for entry in sorted(entries, key=lambda e: (KIND_ORDER.index(e["kind"]) if e["kind"] in KIND_ORDER else 99, e["title"])):
		cards.append(
			f"<a class='proto-card' href='prototypes/{html.escape(entry['slug'])}.html'>"
			f"<span class='pk'>{html.escape(KINDS.get(entry['kind'], entry['kind']))}</span>"
			f"<span class='pt'>{html.escape(entry['title'])}</span>"
			f"<span class='pl'>{html.escape(entry['loop'])}</span>"
			f"<span class='pm'>Built {html.escape(entry['built'])} from {html.escape(entry['design'])}"
			f"<span class='open' style='float:right'>Play ›</span></span></a>")
	body = (f"<p class='ingame'>Playable drafts of designs, made before the script. Each is a draft, never the game. "
		"Open one, click its controls and run the clock to feel how the mechanic plays. "
		"The render of the real files with HOI4 Agent Tools is the check that counts, not a page here.</p>"
		f"<div class='protos' style='margin-top:12px'>{''.join(cards) or '<p>No prototypes yet.</p>'}</div>")
	return frame.page("Prototypes", "prototypes.html", body, store=store, script="", extra_style=INDEX_STYLE)


def build(design_path: Path, mod_root: Path, design: Dict[str, Any]) -> Path:
	import datetime as _dt
	import preview
	store = preview.ensure_store(mod_root)
	out_dir = store / "prototypes"
	out_dir.mkdir(parents=True, exist_ok=True)
	assets = resolve_assets(design, mod_root, out_dir)
	target = out_dir / f"{design['slug']}.html"
	target.write_text(page_html(design, store, assets, skin_style(design, mod_root, out_dir)), encoding="utf-8", newline="\n")
	manifest_path = out_dir / "index.json"
	try:
		entries = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else []
	except json.JSONDecodeError:
		entries = []
	entries = [e for e in entries if e.get("slug") != design["slug"]]
	try:
		shown = design_path.resolve().relative_to(mod_root.resolve()).as_posix()
	except ValueError:
		shown = design_path.name
	entries.append({"slug": design["slug"], "title": design["title"], "kind": design["kind"], "loop": design["loop"],
		"design": shown, "built": _dt.datetime.now().strftime("%Y-%m-%d %H:%M")})
	manifest_path.write_text(json.dumps(entries, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
	(store / "prototypes.html").write_text(index_html(store, entries), encoding="utf-8", newline="\n")
	return target


# --- commands -----------------------------------------------------------------------------------------

def load_design(args: argparse.Namespace) -> Tuple[Path, Any]:
	if getattr(args, "sample", None):
		path = SAMPLES / f"{args.sample}.json"
		if not path.is_file():
			raise SystemExit(f"No sample '{args.sample}'. Run: prototype.py samples")
	elif args.design:
		path = Path(args.design)
	else:
		raise SystemExit("Give a design file or --sample <name>.")
	try:
		return path, json.loads(path.read_text(encoding="utf-8"))
	except (OSError, json.JSONDecodeError) as error:
		print(f"Cannot read {path}: {error}", file=sys.stderr)
		raise SystemExit(2) from None


def command_check(args: argparse.Namespace) -> int:
	path, design = load_design(args)
	faults = check(design)
	for fault in faults:
		print(f"FAULT {fault}")
	print(f"{path}: {'ok' if not faults else f'{len(faults)} fault(s)'}")
	return 1 if faults else 0


def command_build(args: argparse.Namespace) -> int:
	path, design = load_design(args)
	faults = check(design)
	if faults:
		for fault in faults:
			print(f"FAULT {fault}")
		print("Not built: fix the design first.")
		return 1
	target = build(path, Path(args.root), design)
	print(f"Prototype: {target}")
	print(f"Gallery tab: {Path(args.root) / STORE / 'prototypes.html'}")
	if args.open:
		webbrowser.open(target.resolve().as_uri())
	return 0


def command_samples(args: argparse.Namespace) -> int:
	for path in sorted(SAMPLES.glob("*.json")):
		design = json.loads(path.read_text(encoding="utf-8"))
		print(f"{path.stem}: {KINDS.get(design.get('kind'), design.get('kind'))}, {design.get('title')}")
	return 0


def main(argv: Optional[List[str]] = None) -> int:
	parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
	parser.add_argument("--root", default=".", help="the mod root (default: the current folder)")
	commands = parser.add_subparsers(dest="command", required=True)
	for name, handler in (("check", command_check), ("build", command_build)):
		sub = commands.add_parser(name)
		sub.add_argument("design", nargs="?")
		sub.add_argument("--sample", help="a kit sample design (see: samples)")
		if name == "build":
			sub.add_argument("--open", action="store_true", help="open the page in the browser")
		sub.set_defaults(handler=handler)
	commands.add_parser("samples").set_defaults(handler=command_samples)
	args = parser.parse_args(argv)
	return args.handler(args)


if __name__ == "__main__":
	sys.exit(main())
