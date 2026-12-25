#!/usr/bin/env python3
"""Previews for a mod: labelled records, a self-check against the intent, and one gallery page.

Every preview has one kind, and the kind is printed on the picture the user sees:

- concept: a picture of what a surface should look like, made before building. A target, never the game.
- generated: a generated or drawn asset (icon, portrait, event picture, texture) before it is seen in place.
- rendered: an offline render of the mod's own files (focus, GUI, event window, map, technology, Blender still).
- in-game: a screenshot taken from the running game by HOI4 Live Tools or supplied by the user.

The store lives in `.hoi4-agent/previews/` at the mod root and ignores itself in Git. `index.html` there is the gallery.
Commands, all run from the mod root (see `.claude/skills/hoi4-project-rules/references/previews.md`):

	python -B .tools/preview/preview.py add --subject <slug> --surface gui --kind rendered --file <png> \
		--title "Council window" --expect "four ring cards in a 2x2 grid" --expect "no text overflow"
	python -B .tools/preview/preview.py check <id> --pass 1 --fail "2:summary line overflows"
	python -B .tools/preview/preview.py review <id> --by fresh-reviewer --clear 1 2 3 ... --worse "..."
	python -B .tools/preview/preview.py show <id>

A built window, event or mechanic screen (`rendered` or `in-game` of surface gui, event or mechanic) also needs
`--reference` (a base-game or accepted window of the same kind at the same size) and, for a `hoi4.gui_render`
render, `--layout` (its layout JSON, measured by `layout_check.py`). Its items only say that things are present.
Before the user sees it, a reviewer who did not build it compares it with the reference and answers the defect
checklist (`review`). `show` refuses until that review passes.
	python -B .tools/preview/preview.py status
	python -B .tools/preview/preview.py gate

`--file` also takes an HOI4 Agent Tools link (`hoi4-agent://workspace/...`), resolved to the stored file and
checked against the hash in the link. Exit status: 0 ok, 1 refused or gate failure, 2 bad input.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import layout_check
import frame

SCHEMA = "hoi4-previews/1"
STORE = ".hoi4-agent/previews"
KINDS: Dict[str, Tuple[str, str]] = {
	"concept": ("CONCEPT", "a target drawn before building, not the game"),
	"generated": ("GENERATED ASSET", "made by a generator, not yet seen in the game"),
	"rendered": ("OFFLINE RENDER", "drawn from the mod files without the game, the game may differ"),
	"in-game": ("IN-GAME SCREENSHOT", "captured from the running game"),
}
KIND_COLOURS = {"concept": (150, 90, 200), "generated": (40, 130, 160), "rendered": (200, 140, 30), "in-game": (40, 150, 70)}
SURFACES = ("gui", "focus", "event", "map", "tech", "icon", "portrait", "3d", "mechanic", "art", "other")
# Surfaces whose look is judged as a whole: a concept comes before the first build (previews.md, "When").
CONCEPT_FIRST = ("gui", "mechanic", "art", "3d")
IN_GAME_TOOLS = ("hoi4_screenshot", "hoi4_screen", "user")
# A generated concept is a style preview: it shows a look, never the built screen (scripted GUI skill, ui-preview-flow.md).
STYLE_PREVIEW = ("STYLE PREVIEW, NOT THE IMPLEMENTATION",
	"approximate: a generated picture can invent details, drop buttons or misplace elements. The render of the real files decides")
WIREFRAME = ("LAYOUT WIREFRAME", "the layout only, not the final look")
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")
MAX_SELF_ROUNDS = 3
# Built results judged for quality beside a reference before the user sees them (previews.md, "Quality review").
QUALITY_SURFACES = ("gui", "event", "mechanic")
QUALITY_KINDS = ("rendered", "in-game")
DEFECTS = (
	"nothing overlaps or touches a frame, a border or another element",
	"icons of one role share one style and one size",
	"every button label says what it does (never a bare Back or OK that can mean go back)",
	"every control shows its real state (an action that is not available looks locked)",
	"columns and rows line up, and matching text blocks have the same height",
	"no texture seams, stretched sprites or cut edges",
	"typefaces and the title style match the reference",
	"no dead space or crowding that the reference does not have",
	"every colour difference has a meaning the player can read",
	"nothing looks worse than the reference at the same size",
)
BUILDER_NAMES = ("self", "builder", "agent")
# The Stop hook: a changed window file needs a render of a window that passed its quality review after the change.
COVERING_STATUSES = ("reviewed", "minor", "shown", "asked")
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
# A window path inside a tool call's input, with backslashes already turned into slashes.
WINDOW_PATH = re.compile(r"""(?:^|(?<=[/"\s]))(interface/[^"'\s<>|]*?\.gui)\b""")
HOOK_MAX_BLOCKS = 4
HOOK_MAX_IDLE = 2
HOOK_STATE = "hook-state.json"
AGENT_LINK = re.compile(r"^hoi4-agent://workspace/(?P<ws>[^/]+)/artifact/(?P<sha>[0-9a-f]{64})/[^/]+/(?P<name>[^/]+)$")


class Refused(Exception):
	"""A request the rules do not allow; the message says what to do instead."""


def now() -> str:
	return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def store_root(root: Path) -> Path:
	return root / STORE


def load(root: Path) -> Dict[str, Any]:
	path = store_root(root) / "manifest.json"
	if not path.is_file():
		return {"schema": SCHEMA, "subjects": {}, "previews": []}
	data: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
	if data.get("schema") != SCHEMA:
		raise Refused(f"{path} is not a {SCHEMA} manifest")
	return data


def ensure_store(root: Path) -> Path:
	"""The store folder, made on first use with a `.gitignore` that keeps it out of Git."""
	folder = store_root(root)
	folder.mkdir(parents=True, exist_ok=True)
	ignore = folder / ".gitignore"
	if not ignore.exists():
		ignore.write_bytes(("# Previews are local working pictures. Remove this file to commit them.\n*\n").encode("utf-8"))
	return folder


def save(root: Path, data: Dict[str, Any]) -> None:
	folder = ensure_store(root)
	text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
	temporary = folder / "manifest.json.tmp"
	temporary.write_bytes((text).encode("utf-8"))
	os.replace(temporary, folder / "manifest.json")
	write_gallery(root, data)


def find(data: Dict[str, Any], preview_id: str) -> Dict[str, Any]:
	for record in data["previews"]:
		if record["id"] == preview_id:
			return dict(record)
	raise Refused(f"no preview {preview_id}; run `preview.py status` to list them")


def replace(data: Dict[str, Any], record: Dict[str, Any]) -> None:
	data["previews"] = [record if item["id"] == record["id"] else item for item in data["previews"]]


def sha256(path: Path) -> str:
	digest = hashlib.sha256()
	with path.open("rb") as handle:
		for block in iter(lambda: handle.read(1 << 20), b""):
			digest.update(block)
	return digest.hexdigest()


# --- HOI4 Agent Tools links -------------------------------------------------------------------------

def agent_tools_config() -> Optional[Path]:
	explicit = os.environ.get("HOI4_AGENT_CONFIG")
	if explicit:
		return Path(explicit)
	if os.environ.get("APPDATA"):
		return Path(os.environ["APPDATA"]) / "hoi4-agent-tools" / "config.json"
	base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
	return Path(base) / "hoi4-agent-tools" / "config.json"


def storage_roots(mod_root: Path) -> List[Path]:
	roots: List[Path] = []
	config = agent_tools_config()
	if config and config.is_file():
		try:
			value = json.loads(config.read_text(encoding="utf-8")).get("workspaceStorageRoot")
		except (OSError, ValueError):
			value = None
		if value:
			roots.append(Path(value))
	for variable, tail in (("XDG_DATA_HOME", ""), ("LOCALAPPDATA", "")):
		if os.environ.get(variable):
			roots.append(Path(os.environ[variable]) / "hoi4-agent-tools" / "workspaces" / tail)
	roots.extend(mcp_storage_roots(mod_root))
	roots.append(Path.home() / ".local" / "share" / "hoi4-agent-tools" / "workspaces")
	roots.append(mod_root / ".hoi4-agent")
	return roots


def mcp_storage_roots(mod_root: Path) -> List[Path]:
	"""The data folders the mod's `.mcp.json` gives an Agent Tools server, which can differ from this process's."""
	try:
		servers = json.loads((mod_root / ".mcp.json").read_text(encoding="utf-8")).get("mcpServers", {})
	except (OSError, ValueError, AttributeError):
		return []
	roots: List[Path] = []
	for server in servers.values() if isinstance(servers, dict) else []:
		env = server.get("env") if isinstance(server, dict) else None
		if not isinstance(env, dict):
			continue
		for variable in ("XDG_DATA_HOME", "LOCALAPPDATA"):
			if isinstance(env.get(variable), str):
				roots.append(Path(env[variable]) / "hoi4-agent-tools" / "workspaces")
		if isinstance(env.get("APPDATA"), str):
			try:
				value = json.loads((Path(env["APPDATA"]) / "hoi4-agent-tools" / "config.json").read_text(encoding="utf-8"))
			except (OSError, ValueError):
				value = {}
			if isinstance(value, dict) and isinstance(value.get("workspaceStorageRoot"), str):
				roots.append(Path(value["workspaceStorageRoot"]))
	return roots


def resolve_link(link: str, mod_root: Path) -> Path:
	match = AGENT_LINK.match(link)
	if not match:
		raise Refused(f"not an HOI4 Agent Tools artifact link: {link}")
	sha, name = match.group("sha"), match.group("name")
	for root in storage_roots(mod_root):
		folders = [root / match.group("ws") / "artifacts", root / "artifacts"]
		for folder in folders:
			for candidate in folder.glob(f"*/{sha}/{name}") if folder.is_dir() else []:
				if sha256(candidate) == sha:
					return candidate
	raise Refused(f"cannot find {name} from {link} on this machine. Pass the link exactly as the tool returned it, "
		"or save the file and pass its path")


def source_file(value: str, mod_root: Path, extensions: Sequence[str] = IMAGE_EXTENSIONS) -> Path:
	if value.startswith("hoi4-agent://"):
		return resolve_link(value, mod_root)
	path = Path(value)
	if not path.is_absolute():
		path = (mod_root / path).resolve()
	if not path.is_file():
		raise Refused(f"no file at {path}. Pass the hoi4-agent:// link the render returned, or a path that exists")
	if path.suffix.lower() not in extensions:
		if extensions == IMAGE_EXTENSIONS:
			raise Refused(f"{path.name} is not a picture file ({', '.join(IMAGE_EXTENSIONS)}); use the PNG a renderer writes beside its SVG")
		raise Refused(f"{path.name} is not a {' or '.join(extensions)} file")
	return path


def source_label(value: str, source: Path, mod_root: Path) -> str:
	if value.startswith("hoi4-agent://"):
		return value
	try:
		return source.resolve().relative_to(mod_root.resolve()).as_posix()
	except ValueError:
		return source.name


# --- labelled copy ----------------------------------------------------------------------------------

def kind_label(kind: str, tool: Optional[str]) -> Tuple[str, str]:
	"""The band text and meaning for a preview: a concept is a style preview, or a wireframe when drawn from boxes."""
	if kind == "concept":
		return WIREFRAME if tool == "wireframe" else STYLE_PREVIEW
	return KINDS[kind]


def labelled_copy(source: Path, target: Path, kind: str, title: str, tool: Optional[str] = None) -> bool:
	"""Write the picture with a band that names its kind. Returns False when Pillow is missing."""
	try:
		from PIL import Image, ImageDraw, ImageFont
	except ImportError:
		shutil.copyfile(source, target.with_suffix(source.suffix))
		return False
	with Image.open(source) as opened:
		image = opened.convert("RGBA")
	label, meaning = kind_label(kind, tool)
	size = max(14, min(26, image.width // 40))
	try:
		font: Any = ImageFont.load_default(size=size)
	except TypeError:
		font = ImageFont.load_default()
	measure = ImageDraw.Draw(Image.new("RGB", (1, 1)))
	lines = wrap(f"{label}: {meaning}. {title}", lambda text: measure.textlength(text, font=font), image.width - 16)
	line_height = int(size * 1.3)
	band = line_height * len(lines) + 10
	canvas = Image.new("RGBA", (image.width, image.height + band), KIND_COLOURS[kind] + (255,))
	canvas.paste(image, (0, band), image)
	draw = ImageDraw.Draw(canvas)
	for index, line in enumerate(lines):
		draw.text((8, 5 + index * line_height), line, fill=(255, 255, 255, 255), font=font)
	canvas.convert("RGB").save(target.with_suffix(".png"))
	return True


def wrap(text: str, width_of: Any, limit: int) -> List[str]:
	"""Break text into lines no wider than limit pixels; a single long word keeps its own line."""
	lines: List[str] = []
	current = ""
	for word in text.split():
		trial = f"{current} {word}".strip()
		if current and width_of(trial) > limit:
			lines.append(current)
			current = word
		else:
			current = trial
	return lines + ([current] if current else [])


# --- commands ---------------------------------------------------------------------------------------

def next_id(data: Dict[str, Any]) -> str:
	return f"p{len(data['previews']) + 1:03d}"


def concept_reference(data: Dict[str, Any], subject: str) -> List[str]:
	"""The subject's newest generated concept: what a built window is compared with first (25 Dec 2026: a window passed its
	review beside a base-game window and looked nothing like its own concept). A wireframe shows no look, so it does not count."""
	found = [r["file"] for r in data["previews"] if r["subject"] == subject and r["kind"] == "concept" and r["tool"] != "wireframe"]
	return found[-1:]


def validate_add(args: argparse.Namespace, data: Dict[str, Any]) -> None:
	if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", args.subject):
		raise Refused("--subject is a short slug such as ring-council (lower case, digits, - and _)")
	if args.kind == "in-game" and args.tool not in IN_GAME_TOOLS:
		raise Refused("an in-game preview needs --tool hoi4_screenshot, hoi4_screen or user; an offline render is --kind rendered")
	if args.kind != "in-game" and args.tool in IN_GAME_TOOLS:
		raise Refused(f"{args.tool} captures the game; use --kind in-game")
	if not args.expect and args.kind != "in-game":
		raise Refused("say what the picture must show: one --expect per item of the intent (2 to 6 short yes/no items)")
	if args.revises:
		earlier = find(data, args.revises)
		if earlier["subject"] != args.subject:
			raise Refused(f"{args.revises} belongs to {earlier['subject']}, not {args.subject}")
	subject = data["subjects"].get(args.subject, {})
	surface = args.surface or subject.get("surface")
	has_concept = any(r["kind"] == "concept" for r in data["previews"] if r["subject"] == args.subject)
	if args.kind == "rendered" and surface in CONCEPT_FIRST and not has_concept and not (args.change or subject.get("change")):
		raise Refused(f"no concept for {args.subject}. A new {surface} gets a concept before it is built (previews.md): "
			"make one and add it with --kind concept. If this window was already in the mod before this task, it is a change: "
			"run the same command again with --change added, and keep every other argument.")
	if args.kind in QUALITY_KINDS and surface in QUALITY_SURFACES:
		if not args.reference and not concept_reference(data, args.subject):
			raise Refused(f"a built {surface} is judged beside a reference: render a base-game window of the same kind "
				"(or an accepted window of this mod) at the same size, then run the same command again with --reference <its "
				"-cropped.png link> added, and keep every other argument (previews.md, Quality review)")
		if args.tool == "hoi4.gui_render" and not args.layout:
			raise Refused("pass the render's <window>-layout.json with --layout, so its measured faults are checked")


def lineage_rounds(data: Dict[str, Any], preview_id: Optional[str]) -> int:
	rounds = 0
	while preview_id:
		rounds += 1
		preview_id = find(data, preview_id).get("revises")
	return rounds


def blank_picture(path: Path) -> bool:
	"""True for a picture of nearly one colour. Without Pillow nothing is judged blank."""
	try:
		from PIL import Image
	except ImportError:
		return False
	with Image.open(path) as image:
		bands = image.convert("RGB").getextrema()
	return all(high - low < 8 for low, high in bands)


def store_references(references: Sequence[str], files: Path, preview_id: str, root: Path) -> List[str]:
	stored = []
	for number, value in enumerate(references, 1):
		source = source_file(value, root)
		if blank_picture(source):
			raise Refused(f"the reference {source.name} is blank (one colour), so nothing can be compared. Some windows "
				"render blank on their own (focus-tree inlays, panels sized by their parent). Render another base-game window "
				"of the same kind, such as a faction or market window, and pass its -cropped.png")
		target = files / f"{preview_id}-ref{number}{source.suffix.lower()}"
		shutil.copyfile(source, target)
		stored.append(f"files/{target.name}")
	return stored


def needs_quality(record: Dict[str, Any], subject: Dict[str, Any]) -> bool:
	return record["kind"] in QUALITY_KINDS and subject.get("surface") in QUALITY_SURFACES


def command_add(args: argparse.Namespace, root: Path) -> int:
	data = load(root)
	validate_add(args, data)
	source = source_file(args.file, root)
	preview_id = next_id(data)
	concept = concept_reference(data, args.subject) if args.kind in QUALITY_KINDS else []
	references = [str(store_root(root) / path) for path in concept] + args.reference
	files = store_root(root) / "files"
	shown = store_root(root) / "shown"
	files.mkdir(parents=True, exist_ok=True)
	shown.mkdir(parents=True, exist_ok=True)
	original = files / f"{preview_id}{source.suffix.lower()}"
	shutil.copyfile(source, original)
	labelled = labelled_copy(source, shown / preview_id, args.kind, args.title, args.tool)
	shown_name = next(path.name for path in shown.glob(f"{preview_id}.*"))
	subjects = data["subjects"]
	subject = subjects.setdefault(args.subject, {"surface": args.surface, "title": args.subject, "inGame": None})
	if args.surface:
		subject["surface"] = args.surface
	if args.change:
		subject["change"] = True
	record = {
		"id": preview_id, "subject": args.subject, "kind": args.kind, "title": args.title, "stage": args.stage,
		"tool": args.tool, "source": source_label(args.file, source, root), "sha256": sha256(original), "file": f"files/{original.name}",
		"shown": f"shown/{shown_name}", "labelled": labelled, "expect": [{"text": text, "ok": None, "note": ""} for text in args.expect],
		"notes": args.note, "revises": args.revises, "status": "unchecked", "created": now(), "feedback": [],
		"builtBy": args.built_by, "references": store_references(references, files, preview_id, root), "review": None,
	}
	if args.layout:
		measured = layout_check.layout_faults(layout_check.read_layout(source_file(args.layout, root, (".json",))))
		record["expect"].extend({"text": f"(measured) {fault}", "ok": False, "note": "measured by layout_check"} for fault in measured)
		record["measured"] = len(measured)
	if args.kind == "in-game":
		record["status"] = "checked" if not args.expect else "unchecked"
		subject["inGame"] = {"state": "captured", "preview": preview_id, "at": now()}
	data["previews"].append(record)
	save(root, data)
	print(f"{preview_id} {kind_label(args.kind, args.tool)[0]} {args.subject}: {store_root(root) / record['shown']}")
	if not labelled:
		print("Pillow is missing, so the picture carries no kind band: name the kind in the caption when you show it.")
	if record["status"] == "unchecked":
		print(f"Next: open the picture, answer each item, then `preview.py check {preview_id} --pass ... --fail ...`.")
	return 0


def parse_answers(values: Sequence[str], count: int, failing: bool) -> List[Tuple[int, str]]:
	answers = []
	for value in values:
		number, _, note = value.partition(":")
		if not number.isdigit() or not 1 <= int(number) <= count:
			raise Refused(f"item {number!r} is not between 1 and {count}")
		if failing and not note.strip():
			raise Refused(f"say what is wrong: --fail \"{number}:<what the picture shows instead>\"")
		answers.append((int(number), note.strip()))
	return answers


def command_check(args: argparse.Namespace, root: Path) -> int:
	data = load(root)
	record = find(data, args.id)
	items = record["expect"]
	for number, note in parse_answers(args.passed, len(items), False):
		items[number - 1].update(ok=True, note=note)
	for number, note in parse_answers(args.failed, len(items), True):
		items[number - 1].update(ok=False, note=note)
	for text in args.extra_fault:
		items.append({"text": f"(found while looking) {text}", "ok": False, "note": text})
	open_items = [str(index + 1) for index, item in enumerate(items) if item["ok"] is None]
	if open_items:
		raise Refused(f"answer every item by looking at the picture; still open: {', '.join(open_items)}")
	failed = [item for item in items if item["ok"] is False]
	record["status"] = "needs-fix" if failed else "checked"
	record["checked"] = {"at": now(), "by": args.by}
	replace(data, record)
	save(root, data)
	if not failed:
		if needs_quality(record, data["subjects"][record["subject"]]):
			print(f"{args.id}: every item is present. That is not a quality verdict. Next, a reviewer who did not build it "
				f"compares it with its reference and answers the defect checklist: `preview.py review {args.id} --by <reviewer> ...`.")
		else:
			print(f"{args.id} checked: every item holds. Show it with `preview.py show {args.id}`.")
		return 0
	rounds = lineage_rounds(data, args.id)
	print(f"{args.id} needs a fix:")
	for item in failed:
		print(f"- {item['text'] if item['text'].startswith('(measured)') else item['note']}")
	if rounds >= MAX_SELF_ROUNDS:
		print(f"This is round {rounds}. Stop fixing alone: show the user the target and what still fails, and ask how to go on.")
	else:
		print(f"Fix the source, render again and add it with --revises {args.id}.")
	return 0


def earlier_reviews(data: Dict[str, Any], record: Dict[str, Any]) -> List[Dict[str, Any]]:
	"""Reviews of the earlier builds this preview revises, newest first."""
	found, preview_id = [], record.get("revises")
	while preview_id:
		earlier = find(data, preview_id)
		if earlier.get("review"):
			found.append(earlier["review"])
		preview_id = earlier.get("revises")
	return found


def severity(value: str, flag: str) -> bool:
	if value not in ("blocking", "minor"):
		raise Refused(f"{flag} takes blocking or minor, not {value!r}")
	return value == "blocking"


COMPARED_POINTS = 5


def compared_points(rows: Sequence[str]) -> List[Dict[str, str]]:
	"""What `--none-worse` rests on: at least five points, each with what the reference and the preview show (22 Dec 2026: the
	flag alone passed a review that had compared nothing)."""
	points: List[Dict[str, str]] = []
	for row in rows:
		parts = [part.strip() for part in row.split("|")]
		if len(parts) != 3 or not all(parts):
			raise Refused(f"--compare needs \"<point> | <what the reference shows> | <what ours shows>\", got: {row}")
		if parts[0].lower() not in {point["point"].lower() for point in points}:
			points.append({"point": parts[0], "reference": parts[1], "ours": parts[2]})
	if len(points) < COMPARED_POINTS:
		raise Refused(f"--none-worse needs {COMPARED_POINTS} different compared points, got {len(points)}: --compare \"<point> | <what the "
			"reference shows> | <what ours shows>\" for each. They are comparisons, not faults: describe what you see in both pictures")
	return points


def review_findings(args: argparse.Namespace, previous: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
	cleared = [number for number, _ in parse_answers(args.clear, len(DEFECTS), False)]
	blocking = parse_answers(args.defect, len(DEFECTS), True)
	minor = parse_answers(args.minor, len(DEFECTS), True)
	answered = set(cleared) | {n for n, _ in blocking} | {n for n, _ in minor}
	open_items = [str(n) for n in range(1, len(DEFECTS) + 1) if n not in answered]
	if open_items:
		raise Refused("answer every item of the defect checklist with the reference in view; still open: " + ", ".join(open_items))
	if not args.worse and not args.worse_minor and not args.none_worse:
		raise Refused("list every way the preview is worse than the reference with --worse (blocking) or --worse-minor, or say --none-worse")
	if args.none_worse:
		compared_points(args.compare)
	findings = [{"text": f"{DEFECTS[n - 1]}: {what}", "blocking": True} for n, what in blocking]
	findings += [{"text": f"{DEFECTS[n - 1]}: {what}", "blocking": False} for n, what in minor]
	findings += [{"text": f"worse than the reference: {what}", "blocking": True} for what in args.worse]
	findings += [{"text": f"worse than the reference: {what}", "blocking": False} for what in args.worse_minor]
	earlier = (previous or {}).get("findings", [])
	if not earlier:
		if args.fixed or args.still_open:
			raise Refused("--fixed and --still-open answer an earlier review's findings, and this build has none")
		return findings
	fixed = [number for number, _ in parse_answers(args.fixed, len(earlier), False)]
	still = parse_answers(args.still_open, len(earlier), True)
	unanswered = [str(n) for n in range(1, len(earlier) + 1) if n not in fixed and n not in {k for k, _ in still}]
	if unanswered:
		raise Refused("a re-review confirms each earlier finding with --fixed K or --still-open \"K:blocking\" (or minor); "
			"unanswered: " + ", ".join(f"{n}. {earlier[n - 1]['text']}" for n in map(int, unanswered)))
	findings += [{"text": f"(still open) {earlier[k - 1]['text']}", "blocking": severity(level, "--still-open")} for k, level in still]
	return findings


def command_review(args: argparse.Namespace, root: Path) -> int:
	data = load(root)
	record = find(data, args.id)
	if args.by.lower() in BUILDER_NAMES or args.by == record.get("builtBy"):
		raise Refused("the agent that built it does not grade it: give the picture, the reference and the defect checklist "
			"to a fresh reviewer, and record its answer with its own --by name")
	earlier = earlier_reviews(data, record)
	if any(review["by"] == args.by for review in earlier):
		raise Refused(f"{args.by} reviewed an earlier build: a re-review is done by a new reviewer, who gets the earlier findings")
	if not record.get("references"):
		raise Refused(f"{args.id} has no reference; add the preview again with --reference")
	if record["status"] != "checked":
		raise Refused(f"{args.id} is {record['status']}: its items must all hold before the quality review")
	findings = review_findings(args, earlier[0] if earlier else None)
	blocking = [f for f in findings if f["blocking"]]
	minor = [f for f in findings if not f["blocking"]]
	record["review"] = {"by": args.by, "at": now(), "round": len(earlier) + 1, "findings": findings, "passed": not blocking}
	if args.none_worse:
		record["review"]["compared"] = compared_points(args.compare)
	record["status"] = "needs-fix" if blocking else ("minor" if minor else "reviewed")
	replace(data, record)
	save(root, data)
	if blocking:
		print(f"{args.id} needs a fix: {len(blocking)} blocking finding(s), {len(minor)} minor.")
		print(f"Fix the source, render again and add it with --revises {args.id}, then check it, and a new reviewer re-reviews it "
			"with this list (`preview.py review <new id> --fixed ... --still-open ...`).")
	elif minor:
		print(f"{args.id}: no blocking finding, {len(minor)} minor. `preview.py show {args.id}` puts the minor points to the user as a question.")
	else:
		print(f"{args.id} quality reviewed by {args.by}: no finding. Show it with `preview.py show {args.id}`.")
	print("Findings for the next reviewer:" if findings else "", end="\n" if findings else "")
	for number, finding in enumerate(findings, 1):
		print(f"  {number}. [{'blocking' if finding['blocking'] else 'minor'}] {finding['text']}")
	return 0


def command_show(args: argparse.Namespace, root: Path) -> int:
	data = load(root)
	record = find(data, args.id)
	if record["status"] == "unchecked" or (record["status"] == "needs-fix" and not args.ask_user):
		raise Refused(f"{args.id} is {record['status']}: check it against its intent and fix it before the user sees it")
	quality = needs_quality(record, data["subjects"][record["subject"]])
	if quality and record["status"] == "checked":
		# --ask-user is for faults still open after the fix rounds, never a way around the review.
		raise Refused(f"{args.id} has its items but no quality review: run `preview.py review {args.id}` with a fresh reviewer first")
	if args.ask_user and record["status"] == "needs-fix":
		if lineage_rounds(data, args.id) < MAX_SELF_ROUNDS:
			raise Refused(f"fix {args.id} first; asking the user with open faults is for after {MAX_SELF_ROUNDS} rounds")
		record["status"] = "asked"
	elif record["status"] == "minor":
		# Minor points never go into the caption and never pass in silence: they go to the user as a question.
		record["status"] = "asked"
	else:
		record["status"] = "shown"
	record["shownAt"] = now()
	replace(data, record)
	save(root, data)
	label, meaning = kind_label(record["kind"], record.get("tool"))
	print(f"Show this file in chat: {store_root(root) / record['shown']}")
	print(f"Caption: {label} ({meaning}). {record['title']}. {verdict_line(record, quality)}")
	if record["notes"]:
		print("Say also: " + " ".join(record["notes"]))
	if record["status"] == "asked":
		review = record.get("review") or {}
		faults = [i["text"] if i["text"].startswith("(measured)") else i["note"] for i in record["expect"] if i["ok"] is False]
		faults += [f["text"] for f in review.get("findings", [])]
		print("Ask the user, with the picture, whether to fix these or accept them: " + "; ".join(faults))
	print(f"Gallery: {store_root(root) / 'index.html'}")
	return 0


def verdict_line(record: Dict[str, Any], quality: bool) -> str:
	items = [item for item in record["expect"] if not item["text"].startswith("(measured)")]
	present = f"Items present: {sum(1 for item in items if item['ok'])} of {len(items)}."
	review = record.get("review")
	if review and review["passed"]:
		return f"{present} Quality reviewed by {review['by']} beside {len(record.get('references', []))} reference(s), no blocking finding."
	if quality:
		return f"{present} Quality not reviewed."
	return f"{present} No quality review for this kind of preview."


def command_feedback(args: argparse.Namespace, root: Path) -> int:
	data = load(root)
	record = find(data, args.id)
	record["feedback"].append({"at": now(), "text": args.text})
	if args.verdict:
		record["status"] = args.verdict
	replace(data, record)
	save(root, data)
	print(f"{args.id}: feedback recorded" + (f", {args.verdict}" if args.verdict else ""))
	return 0


def command_not_in_game(args: argparse.Namespace, root: Path) -> int:
	data = load(root)
	if args.subject not in data["subjects"]:
		raise Refused(f"no subject {args.subject}")
	data["subjects"][args.subject]["inGame"] = {"state": "not-checked", "reason": args.reason, "at": now()}
	save(root, data)
	print(f"{args.subject}: not checked in the game ({args.reason}). Say so in the report.")
	return 0


def subject_findings(slug: str, subject: Dict[str, Any], records: List[Dict[str, Any]], final: bool) -> List[str]:
	findings = []
	kinds = {record["kind"] for record in records}
	latest = {record["id"]: record for record in records}
	revised = {record.get("revises") for record in records}
	current = [record for record in latest.values() if record["id"] not in revised]
	if subject.get("surface") in CONCEPT_FIRST and "rendered" in kinds and "concept" not in kinds and not subject.get("change"):
		findings.append(f"{slug}: built without a concept preview (surface {subject.get('surface')} needs one before the build)")
	for record in current:
		if record["status"] in ("unchecked", "needs-fix"):
			findings.append(f"{slug}: {record['id']} is {record['status']}")
		elif record["status"] == "checked" and needs_quality(record, subject):
			findings.append(f"{slug}: {record['id']} has its items but no quality review beside a reference (`preview.py review {record['id']}`)")
		if final and record["status"] in ("checked", "reviewed", "minor"):
			findings.append(f"{slug}: {record['id']} was checked but never shown to the user (`preview.py show {record['id']}`)")
	if final and "rendered" not in kinds and "in-game" not in kinds and subject.get("surface") not in ("art",):
		findings.append(f"{slug}: no rendered or in-game preview of the built result")
	if final and not subject.get("inGame"):
		findings.append(f"{slug}: no in-game screenshot and no `not-in-game` reason")
	if final and subject.get("surface") in ("gui", "mechanic"):
		findings.extend(style_preview_findings(slug, records))
	return findings


def style_preview_findings(slug: str, records: List[Dict[str, Any]]) -> List[str]:
	"""After the user saw a style preview, the render of the real files is what they confirm before the screen is ready."""
	concepts = [record["shownAt"] for record in records if record["kind"] == "concept" and record.get("shownAt")]
	if not concepts:
		return []
	built = [record for record in records if record["kind"] in QUALITY_KINDS and (record.get("shownAt") or "") >= max(concepts)]
	if not built:
		return [f"{slug}: the user last saw a style preview, not the implementation. Show the render of the real files "
			"(`hoi4.gui_render`) and let the user confirm it before you call the screen ready"]
	if not any(record["status"] == "accepted" for record in built):
		return [f"{slug}: the user has not confirmed the render of the real files. Ask them, and record the answer with "
			f"`preview.py feedback {built[-1]['id']} --verdict accepted` (or rejected, then fix it)"]
	return []


def all_findings(data: Dict[str, Any], final: bool) -> List[str]:
	findings: List[str] = []
	for slug, subject in sorted(data["subjects"].items()):
		records = [record for record in data["previews"] if record["subject"] == slug]
		findings.extend(subject_findings(slug, subject, records, final))
	return findings


def command_status(args: argparse.Namespace, root: Path) -> int:
	data = load(root)
	if not data["previews"]:
		print("No previews yet.")
		return 0
	for slug, subject in sorted(data["subjects"].items()):
		if args.subject and slug != args.subject:
			continue
		in_game = subject.get("inGame") or {}
		print(f"{slug} ({subject.get('surface')}), in game: {in_game.get('state', 'open')}")
		for record in (item for item in data["previews"] if item["subject"] == slug):
			print(f"  {record['id']} {record['kind']:9} {record['status']:9} {record['title']}")
	for finding in all_findings(data, final=False):
		print(f"due: {finding}")
	print(f"Gallery: {store_root(root) / 'index.html'}")
	return 0


def git_paths(root: Path, *args: str) -> List[str]:
	"""Paths a git command prints, relative to the mod root. Empty outside a repository or when git fails."""
	try:
		result = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=root, capture_output=True,
			text=True, encoding="utf-8", errors="replace", timeout=60)
	except (OSError, subprocess.TimeoutExpired):
		return []
	return [line.strip() for line in result.stdout.splitlines() if line.strip()] if result.returncode == 0 else []


def session_windows(root: Path, transcript: Optional[str]) -> List[str]:
	"""Window files this session edited, read from its transcript: file edits and Agent Tools GUI rewrites."""
	if not transcript:
		return []
	found = set()
	try:
		with open(transcript, encoding="utf-8", errors="replace") as lines:
			for line in lines:
				if '"tool_use"' not in line or ".gui" not in line:
					continue
				try:
					content = (json.loads(line).get("message") or {}).get("content")
				except ValueError:
					continue
				for item in content if isinstance(content, list) else []:
					if not isinstance(item, dict) or item.get("type") != "tool_use":
						continue
					name = str(item.get("name", ""))
					if name in EDIT_TOOLS or "gui_rewrite" in name:
						found.update(WINDOW_PATH.findall(json.dumps(item.get("input"), ensure_ascii=False).replace("\\\\", "/")))
	except OSError:
		return []
	return [path for path in found if (root / path).is_file()]


def changed_windows(root: Path, transcript: Optional[str] = None) -> List[str]:
	"""Window files (`interface/**/*.gui`) not yet committed, or edited in this session (committed or not)."""
	paths = set(git_paths(root, "ls-files", "--modified", "--others", "--exclude-standard", "--", "interface"))
	paths.update(git_paths(root, "diff", "--cached", "--name-only", "--relative", "--", "interface"))
	paths.update(session_windows(root, transcript))
	return sorted(path for path in paths if path.endswith(".gui") and (root / path).is_file())


def stamp(text: Optional[str]) -> float:
	try:
		return _dt.datetime.fromisoformat(str(text)).timestamp()
	except ValueError:
		return 0.0


def built_in_another_chat(root: Path, payload: Dict[str, Any]) -> bool:
	"""Whether another chat builds this mod now, so its unfinished windows are not this chat's to preview."""
	sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
	try:
		from audits import mod_plan
	except ImportError:
		return False
	finally:
		sys.path.pop(0)
	return mod_plan.other_chat(root, str(payload.get("session_id") or ""))


def unreviewed_windows(root: Path, data: Dict[str, Any], transcript: Optional[str] = None, own_only: bool = False) -> List[str]:
	"""Changed window files with no reviewed render of a window made after the file's last change."""
	gui_subjects = {slug for slug, subject in data["subjects"].items() if subject.get("surface") == "gui"}
	covered = [max(stamp(record.get("created")), stamp((record.get("review") or {}).get("at")))
		for record in data["previews"] if record["subject"] in gui_subjects and record["kind"] in QUALITY_KINDS
		and record["status"] in COVERING_STATUSES]
	newest = max(covered, default=0.0)
	changed = sorted(set(session_windows(root, transcript))) if own_only else changed_windows(root, transcript)
	return [path for path in changed if (root / path).is_file() and int((root / path).stat().st_mtime) > newest]


def window_steps(files: Sequence[str]) -> List[str]:
	"""The exact next commands for an unreviewed window, one line per step, for a small model to follow."""
	tool = "python -B .tools/preview/preview.py"
	return [
		f"1. Render: call hoi4.gui_render on the window in {files[0]} (one call per state). Its concept is the "
		"reference. Only without one render a base-game window of the same kind too. Each result lists hoi4-agent:// links: use them as they are.",
		f"2. Add: {tool} add --subject <slug> --surface gui --kind rendered --change --tool hoi4.gui_render "
		"--file <link ending -cropped.png> --layout <link ending -layout.json> [--reference <base-game link ending -cropped.png>] "
		"--title \"<window name>\" --expect \"<what it must show>\" (keep --change when the window was in the mod "
		"before this task. A new window needs a concept preview first)",
		f"3. Check: open the picture, then {tool} check <id> --pass <item numbers> --fail \"<number>:<what is wrong>\"",
		"4. Review: give the picture, the reference and the checklist from `preview.py review --help` to a fresh reviewer "
		f"(a subagent that did not build it), then {tool} review <id> --by <reviewer> --clear <numbers> "
		"--defect \"<number>:<what>\" --none-worse --compare \"<point> | <reference> | <ours>\" (five times)",
		f"5. Show: {tool} show <id>, and show the user that picture before you ask about the window.",
	]


def not_previewed_line(files: Sequence[str]) -> str:
	shown = ", ".join(files[:6]) + (f" and {len(files) - 6} more" if len(files) > 6 else "")
	return f"The window in {shown} was not previewed and reviewed."


def hook_reason(files: Sequence[str], blocks: int) -> str:
	lines = [f"A window file changed and has no reviewed render (stop blocked {blocks} time(s)). A gui_render call alone "
		"is not a preview. Do these steps now:"]
	lines += window_steps(files)
	lines.append(f"If you cannot do them now, end your reply with this sentence: \"{not_previewed_line(files)}\"")
	return "\n".join(lines)


def hook_mark(root: Path, files: Sequence[str]) -> str:
	"""What counts as progress between two stops: the preview records and the window files' contents."""
	digest = hashlib.sha256()
	for path in [store_root(root) / "manifest.json", *(root / name for name in files)]:
		digest.update(str(path).encode("utf-8"))
		digest.update(path.read_bytes() if path.is_file() else b"-")
	return digest.hexdigest()


def hook_stop(root: Path, payload: Dict[str, Any]) -> int:
	"""Claude Code `Stop` hook: block while a changed window has no reviewed render.

	It only reads state (git, the session transcript, the preview records), so a stop stays fast. It never traps the agent:
	after HOOK_MAX_IDLE blocks in a row with no progress, or HOOK_MAX_BLOCKS in all, it lets the stop through and says
	in plain words that the window was not previewed and reviewed.
	"""
	if os.environ.get("HOI4_PREVIEW_GATE", "").strip().lower() in ("off", "0", "false", "no"):
		return 0
	files = unreviewed_windows(root, load(root), payload.get("transcript_path"), built_in_another_chat(root, payload))
	state_path = store_root(root) / HOOK_STATE
	try:
		state = json.loads(state_path.read_text(encoding="utf-8"))
	except (OSError, ValueError):
		state = {}
	sessions = state.setdefault("sessions", {})
	session = str(payload.get("session_id") or "unknown")
	record = sessions.get(session) if isinstance(sessions.get(session), dict) else {}
	if not files:
		record = {"blocks": 0, "idle": 0, "mark": ""}
	else:
		mark = hook_mark(root, files)
		idle = int(record.get("idle", 0)) + 1 if mark == record.get("mark") else 0
		blocks = int(record.get("blocks", 0))
		if idle >= HOOK_MAX_IDLE or blocks >= HOOK_MAX_BLOCKS:
			why = f"{idle} blocks in a row with no progress" if idle >= HOOK_MAX_IDLE else f"{blocks} blocks"
			print(json.dumps({"systemMessage": f"Preview gate: let the stop through after {why}. {not_previewed_line(files)}"}))
		else:
			blocks += 1
			print(json.dumps({"decision": "block", "reason": hook_reason(files, blocks)}))
		record = {"blocks": blocks, "idle": idle, "mark": mark}
	sessions[session] = record
	if files or state_path.is_file():
		ensure_store(root)
		state_path.write_text(json.dumps(state, indent=1) + "\n", encoding="utf-8")
	return 0


def check_findings(root: Path, paths: Optional[Sequence[str]] = None) -> List[Tuple[str, str]]:
	"""For `check.py`, which every client runs (Codex runs no hooks): (path, message) per unreviewed window file."""
	files = [path for path in unreviewed_windows(root, load(root)) if not paths or path in paths]
	return [(path, "changed window with no reviewed render. " + " ".join(window_steps([path]))) for path in files]


def command_gate(args: argparse.Namespace, root: Path) -> int:
	if args.hook == "stop":
		try:
			payload = json.loads(sys.stdin.read() or "{}")
		except ValueError:
			payload = {}
		return hook_stop(root, payload if isinstance(payload, dict) else {})
	findings = all_findings(load(root), final=args.final)
	for finding in findings:
		print(f"PREVIEW {finding}")
	print(f"previews: {len(findings)} open")
	return 1 if findings else 0


WIRE_STYLE = {
	"panel": ((34, 38, 46), (120, 110, 80)), "button": ((70, 64, 50), (200, 180, 120)), "text": (None, (90, 90, 90)),
	"icon": ((50, 70, 90), (140, 170, 200)), "meter": ((30, 50, 30), (110, 170, 110)), "picture": ((60, 55, 50), (150, 140, 120)),
}


def wire_boxes(spec: Dict[str, Any]) -> List[Tuple[str, Tuple[int, int, int, int], Dict[str, Any]]]:
	boxes = []
	for box in spec["boxes"]:
		kind = box.get("kind", "panel")
		if kind not in WIRE_STYLE:
			raise Refused(f"box kind {kind!r} is not one of {', '.join(WIRE_STYLE)}")
		left, top = int(box["x"]), int(box["y"])
		boxes.append((kind, (left, top, left + int(box["w"]), top + int(box["h"])), box))
	return boxes


def overlaps(a: Tuple[int, int, int, int], b: Tuple[int, int, int, int]) -> bool:
	return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def inside(inner: Tuple[int, int, int, int], outer: Tuple[int, int, int, int]) -> bool:
	return outer[0] <= inner[0] and outer[1] <= inner[1] and inner[2] <= outer[2] and inner[3] <= outer[3]


def wire_faults(boxes: List[Tuple[str, Tuple[int, int, int, int], Dict[str, Any]]], labels: List[Tuple[int, int, int, int]],
		size: Tuple[int, int]) -> List[str]:
	"""Layout faults a person would see: text outside its box, text under another box, a box off the window."""
	faults = []
	canvas = (0, 0, size[0], size[1])
	for index, (_, rect, box) in enumerate(boxes):
		name = box.get("label") or f"box {index + 1}"
		if not inside(rect, canvas):
			faults.append(f"{name!r} runs outside the {size[0]}x{size[1]} window")
		label = labels[index]
		if label[2] > label[0] and not inside(label, rect):
			faults.append(f"the text {name!r} does not fit its box ({rect[2] - rect[0]}x{rect[3] - rect[1]})")
		for other_index, (_, other, other_box) in enumerate(boxes):
			if other_index != index and label[2] > label[0] and not inside(rect, other) and overlaps(label, other):
				faults.append(f"the text {name!r} is covered by {other_box.get('label') or f'box {other_index + 1}'!r}")
	return faults


def command_wireframe(args: argparse.Namespace, root: Path) -> int:
	"""Draw a layout concept from a JSON list of labelled boxes, for when no image generator is set up."""
	try:
		from PIL import Image, ImageDraw, ImageFont
	except ImportError as missing:
		raise Refused("the wireframe needs Pillow: python -m pip install -r .tools/requirements.txt") from missing
	spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
	size = (int(spec["size"][0]), int(spec["size"][1]))
	image = Image.new("RGB", size, (18, 20, 24))
	draw = ImageDraw.Draw(image)
	try:
		font: Any = ImageFont.load_default(size=14)
	except TypeError:
		font = ImageFont.load_default()
	boxes = wire_boxes(spec)
	labels = []
	for kind, (left, top, right, bottom), box in boxes:
		fill, outline = WIRE_STYLE[kind]
		draw.rectangle((left, top, right, bottom), fill=fill, outline=outline, width=2)
		if kind == "meter":
			share = max(0.0, min(1.0, float(box.get("value", 0.5))))
			draw.rectangle((left + 3, top + 3, left + 3 + int((right - left - 6) * share), bottom - 3), fill=outline)
	for _kind, (left, top, right, _bottom), box in boxes:
		lines = wrap(str(box.get("label", "")), lambda text: draw.textlength(text, font=font), max(20, right - left - 8))
		widest = max((draw.textlength(line, font=font) for line in lines), default=0)
		labels.append((left + 4, top + 3, left + 4 + int(widest), top + 3 + 16 * len(lines)))
		for index, line in enumerate(lines):
			draw.text((left + 4, top + 3 + index * 16), line, fill=(235, 230, 220), font=font)
	output = Path(args.out)
	output.parent.mkdir(parents=True, exist_ok=True)
	image.save(output)
	faults = wire_faults(boxes, labels, size)
	for fault in faults:
		print(f"fault: {fault}")
	if faults:
		print(f"{output}: fix these in the layout and draw it again before you add it")
		return 1
	print(f"{output}: add it with --kind concept --tool wireframe and say it is a wireframe, not the final look")
	return 0


def command_build(args: argparse.Namespace, root: Path) -> int:
	data = load(root)
	save(root, data)
	print(store_root(root) / "index.html")
	return 0


# --- gallery ----------------------------------------------------------------------------------------

STYLE = frame.STYLE
SCRIPT = frame.SCRIPT


def card(record: Dict[str, Any], earlier: Optional[Dict[str, Any]] = None, later: Optional[str] = None) -> str:
	escape = html.escape
	items = "".join(
		f"<li class='{MARKS[item['ok']][0]}'><span class='mark'>{MARKS[item['ok']][1]}</span>{escape(item['text'])}"
		+ (f" <span class='note'>({escape(item['note'])})</span>" if item["note"] else "") + "</li>"
		for item in record["expect"]
	)
	feedback = "".join(f"<div class='fb'>{escape(entry['text'])}</div>" for entry in record["feedback"])
	compare = ""
	if earlier:
		compare = (f"<div class='compare'>Revises <a href='#{escape(earlier['id'])}'>{escape(earlier['id'])}</a>. The earlier version:"
			f"<img class='before' loading='lazy' src='{escape(earlier['shown'])}' alt='before: {escape(earlier['title'])}'></div>")
	if later:
		compare += f"<div class='fixed'>Replaced by <a href='#{escape(later)}'>{escape(later)}</a>.</div>"
	notes = "".join(f"<div class='meta'>{escape(note)}</div>" for note in record["notes"])
	label = kind_label(record["kind"], record.get("tool"))[0]
	classes = "card superseded" if later else "card"
	status = STATUS_TEXT.get(record["status"], record["status"])
	return (
		f"<div class='{classes}' data-kind='{record['kind']}' id='{record['id']}'><img loading='lazy' src='{escape(record['shown'])}' alt='{escape(record['title'])}'>"
		f"<div class='body'><span class='kind {record['kind']}'>{label}</span><span class='status'>{escape(status)}</span>"
		f"<div><b>{escape(record['id'])}</b> {escape(record['title'])}</div>"
		f"<div class='meta'>Items present (not a quality verdict):</div><ul class='expect'>{items}</ul>{review_block(record)}{notes}{compare}{feedback}"
		f"<div class='meta'>{escape(record['stage'])} · {escape(record['tool'] or '')} · {escape(record['created'])} · <a href='{escape(record['file'])}'>original</a></div></div></div>"
	)


MARKS = {True: ("ok", "✓"), False: ("no", "✗"), None: ("open", "?")}
STATUS_TEXT = {"unchecked": "not checked yet", "checked": "items present", "reviewed": "quality reviewed",
	"minor": "minor points to ask the user",
	"needs-fix": "needs a fix", "shown": "shown to the user", "asked": "put to the user as a question"}


def review_block(record: Dict[str, Any]) -> str:
	escape = html.escape
	references = record.get("references") or []
	if not references and not record.get("review"):
		return ""
	thumbs = "".join(f"<img class='before' loading='lazy' src='{escape(path)}' alt='reference'>" for path in references)
	review = record.get("review")
	if not review:
		verdict = "<div class='review'>Quality review beside the reference: not done yet.</div>"
	elif not review.get("findings"):
		verdict = f"<div class='review'>Quality review by {escape(review['by'])}: no finding beside the reference.</div>"
	else:
		state = "no blocking finding" if review["passed"] else "failed"
		verdict = (f"<div class='review'>Quality review by {escape(review['by'])} (round {review.get('round', 1)}): {state}</div><ul class='expect'>"
			+ "".join(f"<li class='{'no' if f['blocking'] else 'open'}'><span class='mark'>{MARKS[False if f['blocking'] else None][1]}</span>"
				f"{'blocking' if f['blocking'] else 'minor'}: {escape(f['text'])}</li>" for f in review["findings"]) + "</ul>")
	return f"{verdict}<div class='compare'>Reference:{thumbs}</div>"


def in_game_line(subject: Dict[str, Any]) -> str:
	state = subject.get("inGame") or {}
	if state.get("state") == "captured":
		return f"Seen in the game: {html.escape(state.get('preview', ''))}"
	if state.get("state") == "not-checked":
		return "Not checked in the game: " + html.escape(state.get("reason", ""))
	return "Not checked in the game yet."


def write_gallery(root: Path, data: Dict[str, Any]) -> None:
	sections = []
	for slug, subject in sorted(data["subjects"].items()):
		records = [record for record in data["previews"] if record["subject"] == slug]
		by_id = {record["id"]: record for record in records}
		later = {record["revises"]: record["id"] for record in records if record.get("revises")}
		cards = "".join(card(record, by_id.get(record.get("revises") or ""), later.get(record["id"])) for record in reversed(records))
		sections.append(f"<section class='subject'><h2>{html.escape(slug)} <small>({html.escape(str(subject.get('surface')))})</small></h2>"
			f"<p class='ingame'>{in_game_line(subject)}</p><div class='grid'>{cards}</div></section>")
	legend = "".join(f"<span><span class='kind {kind}'>{label}</span> {html.escape(meaning)}</span>" for kind, (label, meaning) in KINDS.items())
	filters = "<button class='on' data-kind='all'>All</button>" + "".join(
		f"<button data-kind='{kind}'>{label.title()}</button>" for kind, (label, _) in KINDS.items())
	body = (f"{''.join(sections) or '<p class=ingame>No previews yet.</p>'}"
		"<p id='empty'>No previews of this kind yet.</p><div id='zoom'><img alt=''></div>")
	page = frame.page("Mod previews", "index.html", body, store=store_root(root), heading="Previews",
		header=f"<div class='filters'>{filters}</div><div class='legend'>{legend}</div>")
	(store_root(root) / "index.html").write_bytes((page).encode("utf-8"))


# --- arguments --------------------------------------------------------------------------------------

def review_arguments(review: argparse.ArgumentParser) -> None:
	review.add_argument("id")
	review.add_argument("--by", required=True, help="the reviewer, never the builder")
	review.add_argument("--clear", nargs="*", default=[], metavar="N", help="defect checklist items that do not occur")
	review.add_argument("--defect", nargs="*", default=[], metavar="N:WHAT",
		help="blocking checklist items: a player would find it plainly worse than the reference at game size")
	review.add_argument("--minor", nargs="*", default=[], metavar="N:WHAT", help="checklist items that occur but are minor")
	review.add_argument("--worse", action="append", default=[], help="a blocking way it is worse than the reference; repeat")
	review.add_argument("--worse-minor", action="append", default=[], help="a minor way it is worse than the reference; repeat")
	review.add_argument("--fixed", nargs="*", default=[], metavar="K", help="re-review: earlier findings now fixed")
	review.add_argument("--still-open", nargs="*", default=[], metavar="K:blocking|minor", help="re-review: earlier findings still open")
	review.add_argument("--none-worse", action="store_true", help="nothing is worse than the reference; needs five --compare")
	review.add_argument("--compare", action="append", default=[], metavar="POINT|REFERENCE|OURS",
		help="with --none-worse, five times: a point and what the reference and the preview show")


def parser() -> argparse.ArgumentParser:
	main = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	main.add_argument("--root", default=".", help="mod root (default: current folder)")
	sub = main.add_subparsers(dest="command", required=True)
	add = sub.add_parser("add", help="record a preview")
	add.add_argument("--subject", required=True)
	add.add_argument("--surface", choices=SURFACES)
	add.add_argument("--kind", required=True, choices=tuple(KINDS))
	add.add_argument("--file", required=True, help="image path or hoi4-agent:// link")
	add.add_argument("--title", required=True)
	add.add_argument("--expect", action="append", default=[], help="one yes/no item of the intent; repeat")
	add.add_argument("--tool", default="", help="tool that made it, such as hoi4.gui_render, hoi4.image_generate, blender")
	add.add_argument("--stage", default="build", choices=("plan", "build", "review"))
	add.add_argument("--note", action="append", default=[], help="what the picture cannot show, such as approximations")
	add.add_argument("--revises", help="id of the preview this one fixes")
	add.add_argument("--change", action="store_true", help="the subject changes something that exists, so it needs no concept")
	add.add_argument("--reference", action="append", default=[], help="a same-kind base-game or accepted window at the same size; repeat")
	add.add_argument("--layout", help="the <window>-layout.json of a hoi4.gui_render render, measured for faults")
	add.add_argument("--built-by", default="builder", help="who built the subject (the reviewer must be someone else)")
	check = sub.add_parser("check", help="answer a preview's items by looking at it")
	check.add_argument("id")
	check.add_argument("--pass", dest="passed", nargs="*", default=[], metavar="N")
	check.add_argument("--fail", dest="failed", nargs="*", default=[], metavar="N:WHAT")
	check.add_argument("--extra-fault", action="append", default=[], help="a fault seen that no item covers")
	check.add_argument("--by", default="self", choices=("self", "reviewer"))
	review_arguments(sub.add_parser("review", help="a fresh reviewer's quality verdict beside the reference"))
	show = sub.add_parser("show", help="mark a checked preview as shown and print what to show")
	show.add_argument("id")
	show.add_argument("--ask-user", action="store_true", help=f"after {MAX_SELF_ROUNDS} failed rounds, show it to ask the user")
	feedback = sub.add_parser("feedback", help="record the user's answer")
	feedback.add_argument("id")
	feedback.add_argument("--text", required=True)
	feedback.add_argument("--verdict", choices=("accepted", "rejected"))
	not_in_game = sub.add_parser("not-in-game", help="record why a subject was not checked in the game")
	not_in_game.add_argument("subject")
	not_in_game.add_argument("--reason", required=True)
	status = sub.add_parser("status", help="list previews and what is due")
	status.add_argument("--subject")
	gate = sub.add_parser("gate", help="fail while a preview is unchecked or a step is missing")
	gate.add_argument("--final", action="store_true", help="also require a built-result preview and an in-game answer")
	gate.add_argument("--hook", choices=("stop",), help="run as the Claude Code Stop hook: block while a changed window has no reviewed render")
	sub.add_parser("build", help="rewrite the gallery page")
	wireframe = sub.add_parser("wireframe", help="draw a layout concept from labelled boxes")
	wireframe.add_argument("--spec", required=True, help='JSON: {"size": [w, h], "boxes": [{"x", "y", "w", "h", "label", "kind"}]}')
	wireframe.add_argument("--out", required=True)
	return main


COMMANDS = {
	"wireframe": command_wireframe,
	"add": command_add, "check": command_check, "review": command_review, "show": command_show, "feedback": command_feedback,
	"not-in-game": command_not_in_game, "status": command_status, "gate": command_gate, "build": command_build,
}


def main(argv: Optional[Sequence[str]] = None) -> int:
	args = parser().parse_args(argv)
	root = Path(args.root).resolve()
	try:
		return COMMANDS[args.command](args, root)
	except Refused as refusal:
		print(f"refused: {refusal}", file=sys.stderr)
		return 1
	except (OSError, ValueError) as error:
		print(f"error: {error}", file=sys.stderr)
		return 2


if __name__ == "__main__":
	sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
	from lib.interpreter import restart
	restart(__file__)
	sys.exit(main())
