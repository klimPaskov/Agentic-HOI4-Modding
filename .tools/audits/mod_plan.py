#!/usr/bin/env python3
"""Planning round and autonomy level of a big request: research, creative directions, the agreed vision.

	python -B .tools/check.py plan                                   # what the plan still needs; exit 0 ready, 1 open
	python -B .tools/check.py plan --start mod|addition --name "<mod>" [--request <slug>]   # write the planning files
	python -B .tools/check.py plan --level                           # the autonomy level in force and what it changes
	python -B .tools/check.py plan --autonomy checkpoints|interactive|autonomous --user-said "<their words>" [--everywhere]
	python -B .tools/check.py plan --choose "<direction or blend>" --user-said "<their words>"
	python -B .tools/check.py plan --choose "<direction>" --reason "<why>"        # the agent picks (autonomous level)
	python -B .tools/check.py plan --review <phase> --user-said "<their words>"   # the user looked at a finished phase
	python -B .tools/check.py plan --checkpoint concept|ledger|playable|release --shown "<shown>" | --user-said "<reply>"
	python -B .tools/check.py plan --check-skill                     # the skill defines exactly the four checkpoints and three levels

Effort follows the request. A small request has no ledger and no plan. A big request on an existing mod (`scope.kind`
`addition`) gets the light round, a whole mod (`mod`) the full one:

| Step | Full (a whole mod) | Light (an addition) |
| --- | --- | --- |
| `docs/mod/research.md` | 6 sources of 3 kinds, one `vanilla` | 3 sources, one `vanilla` |
| `docs/mod/directions.md` | 3 directions, each with Gameplay, Look, Lore, Mechanics, Build | 2 directions |
| choice | recorded with `--choose` | recorded with `--choose` |
| `docs/mod/vision.md` | 3 to 6 pillars and a `Not this mod` list | 1 to 4 pillars |
| ledger | every feature names the pillars it serves (`vision`), every pillar has a feature | the same |

The autonomy level decides who settles what. It comes from the user's words in this mod (`--autonomy`, stored in the
ledger's `planning.autonomy`), then the user's standing preference (an active `Autonomy: <level>.` item in the learning
system's user file, `~/.hoi4-agent/user.md` or `$HOI4_AGENT_HOME/user.md`), then the default, checkpoints:

- checkpoints (the default, D-309): the user decides at exactly four stops (`concept`, `ledger`, `playable`, `release`), each
  recorded with `plan --checkpoint <name> --shown "<what was shown>"` and, after the user's reply, `--user-said "<words>"`;
  the agent decides every reversible detail and lists them under `## Decided alone` in `docs/mod/decisions.md`;
- interactive: the user picks the direction, answers every design choice and looks at each finished phase;
- autonomous: the agent picks and records its reasons, runs to the end and reports; the user can overrule any default later.

Whenever the user must decide, the gate checks that the words passed with `--user-said` appear in a message the user
sent (the prompt hook records them), so a decision cannot be claimed without the user. The gate (`mod_gate.py`) runs
these checks while the ledger is `planning` (a stop is allowed only while waiting for the user) and again while it is
`building` (the vision coverage and the phase reviews).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
LEDGER = Path("docs/mod/ledger.json")
RESEARCH = Path("docs/mod/research.md")
DIRECTIONS = Path("docs/mod/directions.md")
VISION = Path("docs/mod/vision.md")
IDENTITY = Path("docs/mod/identity.md")
STATE = Path(".tmp/mod-gate/state.json")
LEARN = Path(".tools/learn/learn.py")
LEVELS = ("checkpoints", "interactive", "autonomous")
DEFAULT_LEVEL = "checkpoints"
# D-309: the default level stops at exactly these four checkpoints, in this order. `check.py plan --check-skill` and
# `tests/test_autonomy_skill.py` fail when the skill's text names anything else. A legacy level name keeps working.
CHECKPOINTS = ("concept", "ledger", "playable", "release")
LEGACY_LEVELS = {"balanced": "checkpoints"}
TIERS: Dict[str, Dict[str, Any]] = {
	"full": {"sources": 6, "kinds": 3, "directions": 3, "pillars": (3, 6), "not_this": True},
	"light": {"sources": 3, "kinds": 1, "directions": 2, "pillars": (1, 4), "not_this": False},
}
# How much mod the user wants, asked before anything else (`references/how-thorough.md` of the hoi4-new-mod skill).
DEPTHS = ("quick", "live", "solid", "thorough")
DEPTH_QUESTION = """How thorough should this mod be?
1. Quick try: the country on the map, a leader, a small focus tree, one or two events. Mostly icons of the base game. It can grow later.
2. Together, live: something playable first (land, country, leader, its own mechanic with a window, a short focus tree), then the impressive pieces one by one, such as its history, named divisions and equipment. You stay here, see a picture of each step and choose.
3. Solid mod: a complete small mod with history, a full focus tree, events, decisions, characters, AI and its own art for the main things.
4. Very thorough, in stages you can play: depth in every part, such as varied land with cities, parties and leaders in every direction, 60 or more focuses with different endings, its own mechanic with a window, its own army, fleet and equipment, advisors, reactions of other countries.
My suggestion is 3, or 2 when you have time to take part now."""
TAKES_PART = re.compile(r"\b(live|together|with (me|you)|i('m| am|'ll| will) (be )?(here|stay))\b", re.IGNORECASE)
# The rows a very thorough country covers: a feature names them in `covers`, or the user dropped them in their own words.
PACKAGE = ("land", "cities", "history", "politics", "focus-tree", "mechanic", "events", "decisions", "forces", "manpower", "equipment",
	"companies", "characters", "ideas", "ai", "world", "achievements", "sound-text", "units-3d")
PLAN_PICTURES = (("map", Path("docs/mod/plan/land.png")), ("focus_tree", Path("docs/mod/plan/tree.png")))
SOURCE_KINDS = ("vanilla", "mod", "docs", "history", "myth", "fiction", "art", "game")
SOURCE_LINE = re.compile(r"^\s*-\s*\[(" + "|".join(SOURCE_KINDS) + r")\]\s+(.{12,})$", re.IGNORECASE)
DIRECTION_HEAD = re.compile(r"^##\s+Direction\s+([A-Z0-9]+)\s*:\s*(\S.*)$")
ASPECTS = ("Gameplay", "Look", "Lore", "Mechanics", "Build")
# What makes a whole mod its own (`references/identity.md`): asked of every mod started with this kit, except a quick try.
IDENTITY_RESEARCH = {"sources": 16, "kinds": 4, "art": 3}
IDENTITY_LINES = {"The country": ("In 1936 it is", "Only here the player", "Its danger"),
	"Signature mechanic": ("Source", "State", "Choices", "Win big", "Lose the country", "Window", "Ties"),
	"Look": ("Shapes", "Metals", "Colours", "Motifs", "Script", "People")}
SWAP_PIECES = ("flag", "leader", "mechanic", "event")
PILLAR_LINE = re.compile(r"^\s*-\s*\[(V-\d+)\]\s+(.{8,})$")
TEMPLATE_MARK = re.compile(r"<[a-z][^<>]{2,}>")
USER_ITEM = re.compile(r"^- \[U-\d+\] Autonomy:\s*(checkpoints|interactive|balanced|autonomous)\b(.*)$", re.IGNORECASE)
# What the user may say about how much to be asked. Matched on each message by the prompt hook.
AUTONOMY_WORDS = (
	("autonomous", re.compile(r"\b(autonomous(ly)?|on your own|without (asking|questions)|don'?t ask( me)?|no questions|"
		r"just (build|do) it|decide (everything )?yourself|full autonomy)\b", re.IGNORECASE)),
	("checkpoints", re.compile(r"\b(balanced|checkpoints?|only ask( me)?( about| for)? (the )?(big|important|major|key)|ask (me )?only "
		r"(about |for )?(the )?(big|important|major|key))\b", re.IGNORECASE)),
	("interactive", re.compile(r"\b(interactive(ly)?|ask me (about )?(everything|more)|check (in )?with me|"
		r"let me (decide|choose|pick)|step by step with me)\b", re.IGNORECASE)),
)

RULES: Dict[str, Dict[str, Any]] = {
	"checkpoints": {"ask_direction": ("full", "light"), "reviews": "playable",
		"questions": "only at the four checkpoints (" + ", ".join(CHECKPOINTS) + "); reversible details you decide alone and list in the report"},
	"interactive": {"ask_direction": ("full", "light"), "reviews": "each", "questions": "every genuine question, grouped, each with a suggestion"},
	"autonomous": {"ask_direction": (), "reviews": "none", "questions": "none; record each default with its reason and list them in the report"},
}

RESEARCH_TEMPLATE = """# Research

Request, in the user's own words, oldest first:

{request}

Sources first, then the design. One line per source: `- [kind] what it shows and how this mod uses it (where: path, id or title)`.
Kinds: vanilla (a precedent in the installed game, through the HOI4 MCP), mod (an approved reference mod), docs, history,
myth, fiction, art, game. Real sources only; never invent a book, a drawing or a quote.

## Sources

## What the sources settle

## Open questions the research leaves
"""

DIRECTIONS_TEMPLATE = """# Creative directions

Each direction is a whole, coherent mod the request could become, drawn from `research.md`. Give each the same five lines,
and make them really differ (a different core loop, look or story, not one idea in three sizes).

## Direction A: <name>
- Gameplay: <what the player does, the core loop and the main mechanics>
- Look: <art direction: palette, period, references>
- Lore: <the premise, the people, the conflict>
- Mechanics: <the new systems, interfaces or map work it needs>
- Build: <what it costs: the surfaces, the risky parts, what the tools cannot do yet>

## Recommendation
<which direction or blend you suggest, and why, in two sentences>

## Chosen
<filled by `check.py plan --choose`>
"""

IDENTITY_TEMPLATE = """# What makes it its own

Filled from `research.md`, each line with the fact it grows from (`references/identity.md` of hoi4-new-mod). No line here fits
another country as well.

## The country
- In 1936 it is: <what the country is, in one sentence>
- Only here the player: <what the player does that no other country can>
- Its danger: <what can destroy it>

## Signature mechanic
- Source: <the fact it comes from, and where it is written>
- State: <the value or values, and what moves them every month>
- Choices: <at least three, each with its price>
- Win big: <what the player can reach>
- Lose the country: <how it ends>
- Window: <what the player sees and presses>
- Ties: <map, focus tree, events and AI, one each>

## Look
- Shapes: <buildings, outlines, ornament>
- Metals: <materials>
- Colours: <two or three as hex, and why these>
- Motifs: <at least five signs and objects>
- Script: <letters, numbers or marks>
- People: <faces, hair, dress and headgear of 1936>
"""

VISION_TEMPLATE = """# Vision

The agreed direction in a form every feature is checked against. Each pillar is one testable sentence: what the player
must feel or be able to do. Every ledger feature names the pillars it serves in its `vision` list.

## Pillars
- [V-1] <one testable sentence>

## Not this mod
- <what this mod deliberately does not do>
"""


def now() -> str:
	return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def load_json(path: Path) -> Optional[Dict[str, Any]]:
	try:
		data = json.loads(path.read_text(encoding="utf-8-sig"))
	except (OSError, ValueError):
		return None
	return data if isinstance(data, dict) else None


def save_json(path: Path, data: Dict[str, Any]) -> None:
	"""Write beside the file and swap it in, so a hook that reads at the same moment never sees half a file."""
	path.parent.mkdir(parents=True, exist_ok=True)
	part = path.with_name(f"{path.name}.{os.getpid()}.part")
	part.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
	for attempt in range(40):
		try:
			os.replace(part, path)
			return
		except PermissionError:  # Windows refuses the swap while another process reads the file
			if attempt == 39:
				part.unlink(missing_ok=True)
				raise
			time.sleep(0.05)


@contextmanager
def state_lock(root: Path) -> Iterator[None]:
	"""One writer of the gate's machine-local state at a time. A lock left by a killed process is dropped after 10 seconds."""
	path = root / STATE.parent / "lock"
	path.parent.mkdir(parents=True, exist_ok=True)
	held = False
	for _ in range(300):
		try:
			os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
			held = True
			break
		except (FileExistsError, PermissionError):
			try:
				if time.time() - path.stat().st_mtime > 10:
					path.unlink()
					continue
			except OSError:
				pass
			time.sleep(0.05)
	try:
		yield
	finally:
		if held:
			try:
				path.unlink()
			except OSError:
				pass


def read(path: Path) -> str:
	try:
		return path.read_text(encoding="utf-8-sig")
	except OSError:
		return ""


def normal(text: str) -> str:
	return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def planning_of(ledger: Optional[Dict[str, Any]]) -> Dict[str, Any]:
	value = ledger.get("planning") if ledger else None
	return value if isinstance(value, dict) else {}


def depth_of(ledger: Optional[Dict[str, Any]]) -> str:
	"""The recorded answer to "how thorough", or an empty string."""
	value = planning_of(ledger).get("depth")
	return str(value.get("choice", "")) if isinstance(value, dict) else ""


def depth_problems(ledger: Dict[str, Any]) -> List[str]:
	"""A whole mod started with this question in the kit needs its answer. An older ledger goes on without it."""
	if not isinstance(planning_of(ledger).get("depth"), dict) or depth_of(ledger) in DEPTHS:
		return []
	return ["planning: ask first how thorough the mod should be: run `check.py plan --depth ask`, send the question it prints and end the turn, "
		"then record the answer with `check.py plan --depth quick|live|solid|thorough --user-said \"<words>\"` (skip the question when the request "
		"already says it, and give `--reason` at the autonomous level)"]


def package_problems(root: Path, ledger: Dict[str, Any]) -> List[str]:
	"""The rows of the very thorough country package that no feature covers and the user did not drop."""
	scope = ledger.get("scope")
	surfaces = scope.get("surfaces") if isinstance(scope, dict) else None
	if depth_of(ledger) != "thorough" or not isinstance(surfaces, list) or "country" not in surfaces:
		return []
	features = ledger.get("features")
	covered = {str(row) for item in (features if isinstance(features, list) else []) if isinstance(item, dict) and isinstance(item.get("covers"), list)
		for row in item["covers"]}
	dropped = planning_of(ledger).get("without")
	without = {name for name, words in (dropped if isinstance(dropped, dict) else {}).items() if said_by_user(root, str(words))}
	missing = [row for row in PACKAGE if row not in covered | without]
	unknown = sorted(covered - set(PACKAGE))
	problems = [f"ledger: `covers` names unknown rows: {', '.join(unknown)}; the rows are {', '.join(PACKAGE)}"] if unknown else []
	if missing:
		problems.append(f"ledger: a very thorough country also covers {', '.join(missing)}; give each a feature that names it in `covers` "
			"(`hoi4-new-mod/references/how-thorough.md`), or record that the user does not want it: `check.py plan --without <row> --user-said \"<words>\"`")
	return problems


def needs_identity(ledger: Optional[Dict[str, Any]]) -> bool:
	return planning_of(ledger).get("identity") is True and depth_of(ledger) not in ("", "quick")


def identity_research_problems(root: Path, ledger: Dict[str, Any]) -> List[str]:
	"""The facts a mod's own idea grows from: enough of them, of several kinds, with its look among them."""
	if not needs_identity(ledger):
		return []
	kinds = [row.group(1).lower() for row in map(SOURCE_LINE.match, read(root / RESEARCH).splitlines()) if row]
	need = IDENTITY_RESEARCH
	if len(kinds) >= need["sources"] and len(set(kinds)) >= need["kinds"] and kinds.count("art") >= need["art"]:
		return []
	return [f"{RESEARCH.as_posix()}: {len(kinds)} fact(s) of {len(set(kinds))} kind(s), {kinds.count('art')} about the look; this mod needs {need['sources']} "
		f"of {need['kinds']} kinds with {need['art']} `[art]` lines. Let the four helpers of `hoi4-new-mod/references/identity.md` find them side by side"]


def identity_problems(root: Path, ledger: Dict[str, Any]) -> List[str]:
	"""The idea, the signature mechanic and the look sheet, each line filled, and the mechanic planned into the first phase."""
	if not needs_identity(ledger):
		return []
	text = read(root / IDENTITY)
	open_lines = []
	for section, names in IDENTITY_LINES.items():
		part = re.search(rf"^## {section}\s*$(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
		for name in names:
			line = re.search(rf"^\s*-\s*{name}:[ \t]*(\S.*)$", part.group(1), re.MULTILINE) if part else None
			if not line or len(line.group(1)) < 12 or unfilled(line.group(1)):
				open_lines.append(f"{section}: {name}")
	problems = [f"{IDENTITY.as_posix()}: fill {', '.join(open_lines)} (`hoi4-new-mod/references/identity.md`)"] if open_lines else []
	scope: Dict[str, Any] = ledger.get("scope") or {}
	phases = [row["id"] for row in scope.get("phases") or [] if isinstance(row, dict) and row.get("id")]
	features = [row for row in ledger.get("features") or [] if isinstance(row, dict)]
	first = [row for row in features if not phases or row.get("phase") == phases[0]]
	if features and not any(isinstance(row.get("covers"), list) and "mechanic" in row["covers"] for row in first):
		problems.append("ledger: the signature mechanic belongs into the first phase; give its feature `\"covers\": [\"mechanic\"]`")
	return problems


def swap_problems(root: Path, ledger: Dict[str, Any]) -> List[str]:
	"""The answer of a fresh helper who saw the pieces without the country's name."""
	if not needs_identity(ledger):
		return []
	text = read(root / AUDITS / "identity.md")
	own = {match.lower() for match in re.findall(r"^\s*-\s*(\w+):\s*own\b", text, re.MULTILINE | re.IGNORECASE)}
	taken = {piece.lower() for piece, words in re.findall(r"^\s*-\s*(\w+):\s*accepted\b[^\"\n]*\"([^\"\n]+)\"", text, re.MULTILINE | re.IGNORECASE)
		if said_by_user(root, words)}  # the user looked at it and keeps it, which no judge overrules
	missing = [piece for piece in SWAP_PIECES if piece not in own | taken]
	if not missing and re.search(r"^\s*Judge:\s*\S", text, re.MULTILINE) and re.search(r"^\s*Verdict:\s*pass\b", text, re.MULTILINE | re.IGNORECASE):
		return []
	return [f"{(AUDITS / 'identity.md').as_posix()}: the swap test has not passed" + (f" for {', '.join(missing)}" if missing else "")
		+ "; a fresh helper judges the pieces without the country's name (`hoi4-new-mod/references/identity.md`, part 5)"]


def picture_problems(root: Path, ledger: Dict[str, Any]) -> List[str]:
	"""The pictures the user sees at the `ledger` checkpoint of a live or a very thorough mod."""
	scope = ledger.get("scope")
	surfaces = scope.get("surfaces") if isinstance(scope, dict) else None
	if depth_of(ledger) not in ("live", "thorough") or not isinstance(surfaces, list):
		return []
	problems = [f"plan: show the user the plan as a picture: save it as {path.as_posix()} (`hoi4-new-mod/references/how-thorough.md`)"
		for surface, path in PLAN_PICTURES if surface in surfaces and not (root / path).is_file()]
	if "focus_tree" in surfaces and not any((root / "common/national_focus").glob("*.txt")):
		problems.append("plan: draw the tree with the game's own look, not as boxes: write the opening focuses with icons and titles into "
			"common/national_focus, render them with `hoi4.focus_render` and `view: \"game\"`, and save that picture as docs/mod/plan/tree.png")
	return problems


def start_problems(root: Path, ledger: Dict[str, Any], name: str) -> List[str]:
	"""What the user would start in vain: a mechanic, event or flag that nothing in the game switches on, or a country without men.
	Only for a whole new mod: an older one may hold leftovers that are not part of this build."""
	if not isinstance(planning_of(ledger).get("depth"), dict):
		return []
	tools = str(Path(__file__).resolve().parents[1])
	for folder in (tools, str(Path(tools) / "audits")):
		if folder not in sys.path:
			sys.path.insert(0, folder)
	import start_rules
	import wiring_rules
	from lib.report import PathFilter
	everything = PathFilter([])
	found = start_rules.scan(root, None, everything) + wiring_rules.scan(root, None, everything)
	# A flag of a feature that comes later may still be open at the first version.
	return [f"{item.rule} {item.path}:{item.line}: {item.message}" for item in found if name == "release" or item.rule != "LOAD-FLAG-NEVER-SET"]


def depth(root: Path, choice: str, said: str, reason: str) -> int:
	path = root / LEDGER
	ledger = load_json(path)
	if ledger is None:
		print(f"{LEDGER.as_posix()} does not exist; run `plan --start` first")
		return 2
	planning = ledger.setdefault("planning", {})
	if choice == "ask":
		claim_build(root)
		planning["depth"] = {"asked": now()}
		ledger["awaiting_user"] = {"question": "depth: how thorough should this mod be?", "since": now()}
		save_json(path, ledger)
		print(f"The stop is recorded. Send this in the user's language, ask nothing else, and end the turn:\n\n{DEPTH_QUESTION}")
		return 0
	level, _ = resolve_level(ledger, load_json(root / STATE))
	before = planning.get("depth")
	asked = str(before.get("asked", "")) if isinstance(before, dict) else ""
	if said and not said_here(root, said, asked):
		print("plan: the --user-said words are not in a message the user sent; quote a whole sentence of it")
		return 1
	if not said and not (level == "autonomous" and reason):
		print("plan: --depth needs --user-said with the user's words (or --reason at the autonomous level)")
		return 1
	if choice == "thorough" and TAKES_PART.search(said):
		print("plan: these words also say that the user takes part. Record `--depth live` with them: the first version comes early, and the pieces after it "
			"go through the package of a very thorough country")
		return 1
	planning["depth"] = {"choice": choice, "at": now(), **({"user_said": said} if said else {"reason": reason}), **({"asked": asked} if asked else {})}
	save_json(path, ledger)
	print(f"How thorough: {choice}. " + ("Read `references/how-thorough.md` of hoi4-new-mod again before you write the ledger: every row of the package needs a feature."
		if choice == "thorough" else "Read the section \"Together, live\" in `references/how-thorough.md` of hoi4-new-mod now: it says what comes first and what the user sees."
		if choice == "live" else "`python -B .tools/check.py plan` names the next step."))
	return 0


def leave_out(root: Path, row: str, said: str) -> int:
	path = root / LEDGER
	ledger = load_json(path)
	if ledger is None or row not in PACKAGE:
		print(f"plan: the rows are {', '.join(PACKAGE)}" if ledger else f"{LEDGER.as_posix()} does not exist")
		return 2
	if not said_here(root, said):
		print("plan: the --user-said words are not in a message the user sent; quote a whole sentence of it")
		return 1
	ledger.setdefault("planning", {}).setdefault("without", {})[row] = said
	save_json(path, ledger)
	print(f"`{row}` is left out, as the user said.")
	return 0


def tier_of(ledger: Dict[str, Any]) -> str:
	"""The tier follows the scope: a whole mod gets the full round. A recorded tier can raise it, never lower it."""
	scope = ledger.get("scope")
	kind = scope.get("kind", "mod") if isinstance(scope, dict) else "mod"
	if depth_of(ledger) in ("quick", "live"):
		return "light"
	tier = "light" if kind == "addition" else "full"
	if planning_of(ledger).get("tier") == "full":
		tier = "full"
	return tier


# Autonomy -------------------------------------------------------------------------------------------------------------


def agent_home() -> Path:
	override = os.environ.get("HOI4_AGENT_HOME", "").strip()
	return Path(override) if override else Path.home() / ".hoi4-agent"


def user_level() -> Optional[str]:
	"""The first active `Autonomy: <level>.` item of the user file the learning system keeps."""
	for line in read(agent_home() / "user.md").splitlines():
		match = USER_ITEM.match(line.strip())
		if match and not re.search(r"status:\s*(archived|stale)", match.group(2)):
			return match.group(1).lower()
	return None


def resolve_level(ledger: Optional[Dict[str, Any]], state: Optional[Dict[str, Any]] = None) -> Tuple[str, str]:
	"""The level in force and where it came from."""
	stated = planning_of(ledger).get("autonomy")
	raw_stated = stated.get("level") if isinstance(stated, dict) else None
	if isinstance(raw_stated, str) and LEGACY_LEVELS.get(raw_stated, raw_stated) in LEVELS:
		return LEGACY_LEVELS.get(raw_stated, raw_stated), "the user's words in this mod"
	pending = (state or {}).get("autonomy")
	raw_pending = pending.get("level") if isinstance(pending, dict) else None
	if isinstance(raw_pending, str) and LEGACY_LEVELS.get(raw_pending, raw_pending) in LEVELS:
		return LEGACY_LEVELS.get(raw_pending, raw_pending), "the user's words in this mod"
	level = user_level()
	if level:
		return LEGACY_LEVELS.get(level, level), "the user's standing preference"
	return DEFAULT_LEVEL, "the default"


def detect_level(text: str) -> Optional[str]:
	for level, pattern in AUTONOMY_WORDS:
		if pattern.search(text):
			return level
	return None


def level_line(level: str, origin: str) -> str:
	rules = RULES[level]
	direction = {("full", "light"): "the user picks the creative direction", ("full",): "the user picks the direction of a whole mod",
		(): "you pick the direction and record why"}[rules["ask_direction"]]
	reviews = {"each": "show the user each finished phase", "playable": "stop at each of the four checkpoints",
		"none": "no phase reviews"}[rules["reviews"]]
	return (f"Autonomy: {level} ({origin}). {direction}; questions: {rules['questions']}; {reviews}. The user can change it "
		"at any time; record their words with `python -B .tools/check.py plan --autonomy <level> --user-said \"<words>\"`.")


# Checks ---------------------------------------------------------------------------------------------------------------


def unfilled(text: str) -> bool:
	return bool(TEMPLATE_MARK.search(text))


def research_problems(root: Path, tier: str) -> List[str]:
	text = read(root / RESEARCH)
	if not text:
		return [f"{RESEARCH.as_posix()}: missing; research before design (`check.py plan --start` writes the file)"]
	rows = [SOURCE_LINE.match(line) for line in text.splitlines()]
	found = [row for row in rows if row]
	kinds = {row.group(1).lower() for row in found}
	need = TIERS[tier]
	problems = []
	if len(found) < need["sources"]:
		problems.append(f"{RESEARCH.as_posix()}: {len(found)} source line(s), the {tier} round needs {need['sources']} "
			"(`- [kind] what it shows and how the mod uses it (where)`)")
	if "vanilla" not in kinds:
		problems.append(f"{RESEARCH.as_posix()}: no `[vanilla]` precedent; find one with the HOI4 MCP")
	if len(kinds) < need["kinds"]:
		problems.append(f"{RESEARCH.as_posix()}: sources of {len(kinds)} kind(s), the {tier} round needs {need['kinds']}")
	return problems


def directions(text: str) -> List[Tuple[str, str, Dict[str, str]]]:
	found: List[Tuple[str, str, Dict[str, str]]] = []
	for line in text.splitlines():
		head = DIRECTION_HEAD.match(line.strip())
		if head:
			found.append((head.group(1), head.group(2).strip(), {}))
			continue
		if line.startswith("## "):
			found.append(("", "", {}))
			continue
		aspect = re.match(r"^\s*-\s*(" + "|".join(ASPECTS) + r")\s*:\s*(\S.*)$", line)
		if aspect and found and found[-1][0]:
			found[-1][2][aspect.group(1)] = aspect.group(2).strip()
	return [row for row in found if row[0]]


def direction_problems(root: Path, tier: str) -> List[str]:
	text = read(root / DIRECTIONS)
	if not text:
		return [f"{DIRECTIONS.as_posix()}: missing; write the creative directions from the research"]
	rows = directions(text)
	need = TIERS[tier]["directions"]
	problems = []
	complete = [row for row in rows if all(row[2].get(aspect) and not unfilled(row[2][aspect]) for aspect in ASPECTS)
		and not unfilled(row[1])]
	if len(complete) < need:
		problems.append(f"{DIRECTIONS.as_posix()}: {len(complete)} complete direction(s), the {tier} round needs {need}, "
			f"each `## Direction <letter>: <name>` with the lines {', '.join(ASPECTS)}")
	for aspect in ("Gameplay", "Lore"):
		texts = [normal(row[2].get(aspect, "")) for row in complete]
		if len(texts) != len(set(texts)):
			problems.append(f"{DIRECTIONS.as_posix()}: two directions share the same {aspect} line; make them really differ")
	recommendation = re.search(r"^## Recommendation\s*$(.*?)(^## |\Z)", text, re.MULTILINE | re.DOTALL)
	if not recommendation or len(recommendation.group(1).strip()) < 20 or unfilled(recommendation.group(1)):
		problems.append(f"{DIRECTIONS.as_posix()}: write the `## Recommendation` (which direction or blend, and why)")
	return problems


# Two chats on one mod (22 Dec 2026): a second chat's unrelated message cleared the first chat's waiting question and was
# accepted as its answer. One chat builds a mod; the machine-local gate state names it. A client that gives no session id,
# and state without one, work as if there were a single chat.
# Whether the building chat is in the middle of a turn: the prompt hook and each write or command mark it open, the Stop hook
# marks it ended. An open turn nothing was seen from for ACTIVE_MINUTES (a crash) counts as ended.
TURN = Path(".tmp/mod-gate/turn")
# The building chat and the user's messages have their own file: a slow Stop hook that saves the gate state must not undo them.
CHATS = Path(".tmp/mod-gate/chats.json")
PROMPT_LIMIT = 40
MESSAGE_LIMIT = 8000
ACTIVE_MINUTES = 30
MACHINE_BLOCK = re.compile(r"(?is)^\s*<(system-reminder|task-notification|local-command[\w-]*)\b[^>]*>.*?</\1>")


# A message another session or agent sent: the tag opens the message, after at most one line of introduction. A user who
# quotes such a tag inside an answer still answers.
RELAYED = re.compile(r"(?i)^\s*(?:[^\n<]{0,200}\n\s*)?<(?:cross-session|teammate|agent)-message\b")


def chat_id() -> str:
	"""The chat that runs this command, as the client names it, or an empty string."""
	return os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip()


def read_chats(root: Path) -> Dict[str, Any]:
	"""The building chat and the user's messages. An older kit kept the messages in the gate state."""
	path = root / CHATS
	for _ in range(20):
		if not path.exists():
			return {"prompts": (load_json(root / STATE) or {}).get("prompts")}
		data = load_json(path)
		if data is not None:
			return data
		time.sleep(0.05)
	return {}


def change_chats(root: Path, change: Callable[[Dict[str, Any]], None]) -> None:
	with state_lock(root):
		chats = read_chats(root)
		chats["prompts"] = rows_of(chats)
		change(chats)
		save_json(root / CHATS, chats)


def rows_of(chats: Dict[str, Any]) -> List[Dict[str, Any]]:
	prompts = chats.get("prompts")
	return [item for item in prompts if isinstance(item, dict)] if isinstance(prompts, list) else []


def builder_of(chats: Dict[str, Any]) -> Dict[str, Any]:
	found = chats.get("builder")
	return found if isinstance(found, dict) and found.get("session") else {}


def build_active(ledger: Optional[Dict[str, Any]]) -> bool:
	return ledger is not None and ledger.get("state") in ("planning", "building", "paused")


def other_chat(root: Path, chat: str) -> bool:
	"""True when another chat than this one plans or builds the mod. A finished or archived build belongs to no chat."""
	builder = builder_of(read_chats(root))
	return bool(builder and chat and builder["session"] != chat and build_active(load_json(root / LEDGER)))


def set_builder(root: Path, chat: str) -> None:
	"""Name the building chat. Without a chat id no chat is named, so nothing is held for another one."""
	if builder_of(read_chats(root)).get("session", "") == chat:
		return

	def change(chats: Dict[str, Any]) -> None:
		before = builder_of(chats)
		chats.pop("builder", None)
		if not chat:
			return
		chats["builder"] = {"session": chat, "started": now()}
		own = [row for row in chats["prompts"] if row.get("session") == chat]
		for row in own[-1:] if before else own:  # after a takeover only the message that led to it belongs to the build
			row["build"] = True

	change_chats(root, change)
	mark_turn(root, chat, "open")


def claim_build(root: Path) -> None:
	"""A build from an older kit names no chat: the chat that asks the user its question becomes the building one."""
	if chat_id() and not builder_of(read_chats(root)):
		set_builder(root, chat_id())


def record_prompt(root: Path, text: str, chat: str, finished: bool = False) -> None:
	"""Keep a user message: checkpoints, choices and amendments quote it. Each chat has its own limit, and a quoted message stays."""
	def change(chats: Dict[str, Any]) -> None:
		entry: Dict[str, Any] = {"at": now(), "text": text[:MESSAGE_LIMIT]}
		if finished:  # the next build's request starts with the first message after this build was finished
			chats.setdefault("finished", entry["at"])
		else:
			chats.pop("finished", None)
		if chat:
			entry["session"] = chat
			if builder_of(chats).get("session") == chat:
				entry["build"] = True
		rows = chats["prompts"] + [entry]
		loose = [row for row in rows if row.get("session") == entry.get("session") and not row.get("quoted")]
		dropped = {id(row) for row in loose[:-PROMPT_LIMIT]}
		rows = [row for row in rows if id(row) not in dropped]
		others = [row for row in rows if not row.get("build") and not row.get("quoted")]
		dropped = {id(row) for row in others[:-5 * PROMPT_LIMIT]}
		chats["prompts"] = [row for row in rows if id(row) not in dropped]

	change_chats(root, change)


def mark_turn(root: Path, chat: str, word: str) -> None:
	"""Note that the building chat works (`open`) or ended its turn (`ended`); another chat changes nothing."""
	if not chat or builder_of(read_chats(root)).get("session") != chat:
		return
	try:
		(root / TURN).write_text(word, encoding="utf-8")
	except OSError:
		pass  # a missed mark only means the other chat is not asked first


def builder_turn(root: Path) -> Tuple[bool, str]:
	"""Whether the building chat is in the middle of a turn, and when it was last seen."""
	try:
		seen = datetime.fromtimestamp((root / TURN).stat().st_mtime, timezone.utc)
		working = (root / TURN).read_text(encoding="utf-8").strip() == "open"
	except (OSError, ValueError):
		return False, "unknown"
	recent = (datetime.now(timezone.utc) - seen).total_seconds() < ACTIVE_MINUTES * 60
	return working and recent, seen.replace(microsecond=0).isoformat()


def user_text(text: str) -> str:
	"""What the user typed: blocks the client adds are removed, and a message from another session is not the user's."""
	while True:
		rest = MACHINE_BLOCK.sub("", text, count=1)
		if rest == text:
			return "" if RELAYED.match(text) else text.strip()
		text = rest


def other_chat_line(root: Path, ledger: Dict[str, Any]) -> str:
	working, seen = builder_turn(root)
	waiting = ledger.get("awaiting_user")
	question = f" It waits for the user's answer to: {waiting.get('question', '')}" if isinstance(waiting, dict) else ""
	ask = (" That chat is working right now, so first ask the user whether to move the build here, or two chats build at once."
		if working else "")
	return (f"Another chat is building this mod (last active {seen}).{question} Answer this chat's own request and do not continue "
		"that build here. Only if the user's message clearly continues the build or answers that question, run "
		f"`python -B .tools/check.py gate --take-over` first.{ask}")


def refuse_other_chat(root: Path, what: str) -> bool:
	"""Print why a command that belongs to the building chat is refused here."""
	if not other_chat(root, chat_id()):
		return False
	print(f"{what}: refused, nothing changed. Another chat is building this mod. If the user wants to continue the build here, run "
		"`python -B .tools/check.py gate --take-over` first.")
	return True


def own_prompts(rows: List[Dict[str, Any]], chat: str = "") -> List[Dict[str, Any]]:
	"""The messages that can answer the build: sent in this chat, or in the building chat of that time (it may have been
	taken over since). A message or a command without a chat id counts for every chat."""
	chat = chat or chat_id()
	return [row for row in rows if not chat or row.get("build") or row.get("session", chat) == chat]


def clauses(text: str) -> List[str]:
	"""The text's sentences and clauses in lower case: runs of letters, digits, spaces and apostrophes, in any script."""
	kept = "".join(char if char.isalnum() or char.isspace() or char in "'\u2019" or unicodedata.category(char).startswith("M") else "\n"
		for char in text.lower())
	return [part for part in (" ".join(line.split()) for line in kept.split("\n")) if part]


def quotes(words: str, text: str) -> bool:
	"""Whether the words quote the message: all of it, one of its sentences or clauses, or at least three words in a row. A
	single word out of the middle ("time" from "what time is it?") is no answer. A reply without letters, such as an emoji,
	is quoted whole."""
	wanted, said = clauses(words), clauses(text)
	if not wanted:
		return bool(words.strip()) and words.strip() == text.strip()
	flat, message = " ".join(wanted), " ".join(said)
	if len(flat.split()) >= 3:
		return f" {flat} " in f" {message} "
	return any(said[start:start + len(wanted)] == wanted for start in range(len(said)))


def holds(words: str, text: str) -> bool:
	"""Whether a recorded answer is still in the message. It is the looser check, so records of an older kit stay valid."""
	wanted = normal(words)
	return wanted in normal(text) if wanted else bool(words.strip()) and words.strip() == text.strip()


def recorded_prompts(root: Path) -> List[str]:
	return [str(row.get("text", "")) for row in rows_of(read_chats(root))]


def said_by_user(root: Path, words: str) -> bool:
	return any(holds(words, text) for text in recorded_prompts(root))


def said_here(root: Path, words: str, since: str = "") -> bool:
	"""Check the words of a new record against the messages that can answer the build, and keep the quoted message for good."""
	def matches(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
		return [row for row in own_prompts(rows) if quotes(words, str(row.get("text", ""))) and str(row.get("at", "")) >= since]

	if not matches(rows_of(read_chats(root))):
		return False

	def change(chats: Dict[str, Any]) -> None:
		for row in matches(chats["prompts"])[-1:]:
			row["quoted"] = True

	change_chats(root, change)
	return True


def choice_problems(root: Path, ledger: Dict[str, Any], tier: str, level: str) -> List[str]:
	choice = planning_of(ledger).get("choice")
	if not isinstance(choice, dict) or not str(choice.get("text", "")).strip():
		if tier in RULES[level]["ask_direction"]:
			return ["planning: no direction chosen; show the user the directions with your recommendation, run "
				"`check.py gate --wait \"<question>\"`, end the turn, then record their answer with `check.py plan --choose`"]
		return ["planning: no direction chosen; pick one (or a blend) and record it with `check.py plan --choose \"<choice>\" --reason \"<why>\"`"]
	if tier in RULES[level]["ask_direction"]:
		if choice.get("origin") != "user":
			return [f"planning: at the {level} level the user picks the direction of this request; ask them (`gate --wait`), "
				"then record their words with `check.py plan --choose \"<choice>\" --user-said \"<words>\"`"]
		if not said_by_user(root, str(choice.get("user_said", ""))):
			return ["planning: the direction's `user_said` words are not in any message the user sent; quote their reply exactly"]
	return []


def pillars(root: Path) -> List[str]:
	return [match.group(1) for match in (PILLAR_LINE.match(line) for line in read(root / VISION).splitlines())
		if match and not unfilled(match.group(2))]


def vision_problems(root: Path, tier: str) -> List[str]:
	text = read(root / VISION)
	if not text:
		return [f"{VISION.as_posix()}: missing; turn the chosen direction into pillars"]
	low, high = TIERS[tier]["pillars"]
	found = pillars(root)
	problems = []
	if not low <= len(found) <= high:
		problems.append(f"{VISION.as_posix()}: {len(found)} pillar(s), the {tier} round needs {low} to {high} (`- [V-1] <testable sentence>`)")
	if len(found) != len(set(found)):
		problems.append(f"{VISION.as_posix()}: a pillar id is used twice")
	if TIERS[tier]["not_this"]:
		section = re.search(r"^## Not this mod\s*$(.*?)(^## |\Z)", text, re.MULTILINE | re.DOTALL)
		if not section or not re.search(r"^\s*-\s*\S", section.group(1), re.MULTILINE) or unfilled(section.group(1)):
			problems.append(f"{VISION.as_posix()}: list at least one item under `## Not this mod`")
	return problems


def feature_vision_problems(root: Path, ledger: Dict[str, Any]) -> List[str]:
	ids = pillars(root)
	rows = [row for row in ledger.get("features", []) if isinstance(row, dict)] if isinstance(ledger.get("features"), list) else []
	problems: List[str] = []
	served: Set[str] = set()
	for row in rows:
		named = row.get("vision")
		if not isinstance(named, list) or not named:
			problems.append(f"{row.get('id')}: `vision` must name the pillars of {VISION.as_posix()} it serves")
			continue
		for item in named:
			if str(item) not in ids:
				problems.append(f"{row.get('id')}: `vision` names `{item}`, which is not a pillar")
			served.add(str(item))
	if rows:
		problems += [f"{VISION.as_posix()}: pillar {item} has no feature; add one or change the vision with the user" for item in ids if item not in served]
	return problems


# The four checkpoints of the default level (D-309). A checkpoint is passed only by a recorded stop and the user's reply
# after it: `plan --checkpoint <name> --shown "<what you showed>"` records the stop (and the wait), and
# `plan --checkpoint <name> --user-said "<words>"` records the reply, which must be in a message sent after the stop.


def checkpoint_entry(ledger: Dict[str, Any], name: str) -> Dict[str, Any]:
	entries = planning_of(ledger).get("checkpoints")
	entry = entries.get(name) if isinstance(entries, dict) else None
	return entry if isinstance(entry, dict) else {}


def said_after(root: Path, words: str, since: str) -> bool:
	return any(holds(words, str(row.get("text", ""))) and str(row.get("at", "")) >= since
		for row in rows_of(read_chats(root)))


def unanswered_checkpoint(root: Path, ledger: Dict[str, Any], chat: str = "") -> Optional[Dict[str, str]]:
	"""The checkpoint whose stop is recorded and whose reply is not, with the first message of the build since that stop."""
	for name in CHECKPOINTS:
		entry = checkpoint_entry(ledger, name)
		stop = entry.get("stop")
		if isinstance(stop, dict) and not isinstance(entry.get("reply"), dict):
			since = str(stop.get("at", ""))
			rows = [row for row in own_prompts(rows_of(read_chats(root)), chat) if str(row.get("at", "")) >= since]
			rows = [row for row in rows if row.get("build")] or rows
			return {"name": name, "answered": "yes" if rows else "no", "reply": str(rows[0].get("text", ""))[:200] if rows else ""}
	return None


def checkpoint_done(root: Path, ledger: Dict[str, Any], name: str) -> bool:
	entry = checkpoint_entry(ledger, name)
	stop, reply = entry.get("stop"), entry.get("reply")
	return (isinstance(stop, dict) and isinstance(reply, dict) and bool(stop.get("shown"))
		and said_after(root, str(reply.get("user_said", "")), str(stop.get("at", "9999"))))


def checkpoint_hint(name: str) -> str:
	return (f"show the user what the `{name}` checkpoint covers, run `check.py plan --checkpoint {name} --shown \"<what you showed>\"` "
		f"(it records the stop and the wait), end the turn, then record their reply with `check.py plan --checkpoint {name} --user-said \"<words>\"`")


def checkpoint_problems(root: Path, ledger: Dict[str, Any], level: str, phases_passed: bool = False) -> List[str]:
	"""Checkpoints still owed while building: `concept` and `ledger` before the first feature, `playable` before a later phase."""
	if level != "checkpoints":
		return []
	problems = [f"checkpoint `{name}` has no recorded stop and reply: {checkpoint_hint(name)}" for name in CHECKPOINTS[:2]
		if not checkpoint_done(root, ledger, name)]
	scope = ledger.get("scope")
	phases = [str(row.get("id")) for row in scope.get("phases", []) if isinstance(row, dict)] if isinstance(scope, dict) else []
	rows = [row for row in ledger.get("features", []) if isinstance(row, dict)] if isinstance(ledger.get("features"), list) else []
	later = [str(row.get("id")) for row in rows if len(phases) > 1 and row.get("phase") in phases[1:] and row.get("passes") is True]
	if later and not checkpoint_done(root, ledger, "playable"):
		problems.append(f"checkpoint `playable`: feature {later[0]} of a later phase has passed but the user has not played the first "
			f"phase: {checkpoint_hint('playable')}")
	return problems


def final_problems(root: Path, ledger: Dict[str, Any]) -> List[str]:
	"""What the last gate still needs once every feature has passed: the `playable` and `release` stops, the decided-alone list."""
	if planning_of(ledger).get("tier") == "legacy":
		return []
	level, _ = resolve_level(ledger, load_json(root / STATE))
	problems = []
	if level == "checkpoints":
		problems += [f"checkpoint `{name}` has no recorded stop and reply: {checkpoint_hint(name)}" for name in CHECKPOINTS[2:]
			if not checkpoint_done(root, ledger, name)]
	if level in ("checkpoints", "autonomous"):
		text = read(root / DECISIONS)
		match = re.search(r"^##\s+Decided alone\s*$(.*?)(?=^##\s|\Z)", text, re.MULTILINE | re.DOTALL)
		if not match or not re.search(r"\w{3}", match.group(1)):
			problems.append("report: `docs/mod/decisions.md` needs a `## Decided alone` section listing every reversible detail you "
				"settled without asking (each with its reason, or `none`); the final report repeats it")
	return problems + swap_problems(root, ledger)


def checkpoint(root: Path, name: str, shown: str, said: str) -> int:
	path = root / LEDGER
	ledger = load_json(path)
	if ledger is None:
		print(f"{LEDGER.as_posix()} does not exist; run `plan --start` first")
		return 2
	if name not in CHECKPOINTS:
		print(f"plan: the checkpoints are {', '.join(CHECKPOINTS)}")
		return 2
	entries = ledger.setdefault("planning", {}).setdefault("checkpoints", {})
	if shown:
		missing: List[str] = []
		if name == "ledger":
			missing = package_problems(root, ledger) + identity_problems(root, ledger) + picture_problems(root, ledger)
		elif name == "playable":
			missing = swap_problems(root, ledger) + start_problems(root, ledger, name)
		elif name == "release":
			missing = start_problems(root, ledger, name)
		if missing:
			print("Not ready to show:\n- " + "\n- ".join(missing))
			return 1
		claim_build(root)
		entries[name] = {"stop": {"shown": shown[:600], "at": now()}}
		ledger["awaiting_user"] = {"question": f"checkpoint {name}: {shown[:200]}", "since": now()}
		save_json(path, ledger)
		print(f"Checkpoint `{name}`: stop recorded and the wait set. End the turn now; the user's next message is the reply.")
		return 0
	stop = entries.get(name, {}).get("stop") if isinstance(entries.get(name), dict) else None
	if not isinstance(stop, dict):
		print(f"plan: checkpoint `{name}` has no recorded stop; run `plan --checkpoint {name} --shown \"<what you showed>\"` and end the turn first")
		return 1
	if not said_here(root, said, str(stop.get("at", ""))):
		print("plan: the --user-said words are not in a message the user sent after the stop; quote their reply exactly, a whole sentence of it")
		return 1
	entries[name]["reply"] = {"user_said": said, "at": now()}
	save_json(path, ledger)
	print(f"Checkpoint `{name}` passed.")
	return 0


def review_problems(root: Path, ledger: Dict[str, Any], level: str) -> List[str]:
	"""A phase the level wants reviewed is shown to the user before a later phase's feature passes."""
	mode = RULES[level]["reviews"]
	scope = ledger.get("scope")
	phases = [str(row.get("id")) for row in scope.get("phases", []) if isinstance(row, dict)] if isinstance(scope, dict) else []
	if mode in ("none", "playable") or len(phases) < 2:
		return []
	reviewed = planning_of(ledger).get("reviews")
	reviewed = reviewed if isinstance(reviewed, list) else []
	done = {str(row.get("phase")) for row in reviewed if isinstance(row, dict) and said_by_user(root, str(row.get("user_said", "")))}
	rows = [row for row in ledger.get("features", []) if isinstance(row, dict)] if isinstance(ledger.get("features"), list) else []
	problems = []
	for index, phase in enumerate(phases[1:], start=1):
		earlier = phases[index - 1]
		if earlier in done:
			continue
		later = [str(row.get("id")) for row in rows if row.get("phase") == phase and row.get("passes") is True]
		if later:
			problems.append(f"planning: phase `{phase}` has passed features ({', '.join(later[:3])}) but the user has not seen the "
				f"finished `{earlier}` phase; show it (previews, what to try in game), run `gate --wait`, then record their reply "
				f"with `check.py plan --review {earlier} --user-said \"<words>\"`")
	return problems


# An independent review by the named specialist before a feature of that surface passes. The parent saves the auditor's
# report to `docs/mod/audits/<feature id>.md`, with a line `Auditor: <agent>` per auditor and a `Verdict: pass` line once
# every finding is fixed or answered.
AUDITORS = {
	"focus_tree": "hoi4-focus-tree-auditor",
	"decisions": "hoi4-decision-mission-auditor",
	"country": "hoi4-country-package-auditor",
	"ai": "hoi4-ai-probability-auditor",
	"localisation": "hoi4-localisation-auditor",
}
AUDITS = Path("docs/mod/audits")


def audit_problems(root: Path, ledger: Dict[str, Any]) -> List[str]:
	rows = [row for row in ledger.get("features", []) if isinstance(row, dict)] if isinstance(ledger.get("features"), list) else []
	if depth_of(ledger) in ("quick", "live") and any(row.get("passes") is not True for row in rows):
		return []  # the user waits beside a live build, so its audits run together, once, when nothing else is open
	problems = []
	for row in rows:
		if row.get("passes") is not True or not isinstance(row.get("surfaces"), list):
			continue
		wanted = sorted({AUDITORS[str(item)] for item in row["surfaces"] if str(item) in AUDITORS})
		if not wanted:
			continue
		report = AUDITS / f"{row.get('id')}.md"
		text = read(root / report)
		named = {match.lower() for match in re.findall(r"^\s*Auditor:\s*(\S+)", text, re.MULTILINE)}
		missing = [agent for agent in wanted if agent not in named]
		if missing:
			problems.append(f"{row.get('id')}: passes without an independent audit; run the subagent(s) {', '.join(missing)} on it "
				f"(hoi4-subagents), fix what they find, and save their report to {report.as_posix()} with a line `Auditor: <agent>` each")
		elif not re.search(r"^\s*Verdict:\s*pass\b", text, re.MULTILINE | re.IGNORECASE):
			problems.append(f"{row.get('id')}: {report.as_posix()} has no `Verdict: pass` line; fix the findings, rerun the audit, then record the verdict")
	return problems


SETUP_STATE = Path(".hoi4-mod-setup/state.json")
DECISIONS = Path("docs/mod/decisions.md")
ART_ROW = re.compile(r"^\|[^|\n]*\|\s*[^|\n]*\bart route\b", re.IGNORECASE | re.MULTILINE)


def setup_facts(root: Path) -> Dict[str, str]:
	"""What HOI4 Agentic Setup installed for routes the build depends on: image generation and in-game testing."""
	state: Dict[str, Any] = load_json(root / SETUP_STATE) or {}
	image_raw, live_raw = state.get("image_generation"), state.get("live_testing")
	image: Dict[str, Any] = image_raw if isinstance(image_raw, dict) else {}
	live: Dict[str, Any] = live_raw if isinstance(live_raw, dict) else {}
	facts: Dict[str, str] = {}
	if state:
		facts["image"] = str(image.get("primary_provider") or "none")
		facts["live"] = str(live.get("provider") or "none")
	return facts


def facts_lines(root: Path) -> List[str]:
	facts = setup_facts(root)
	lines = []
	if facts.get("image") == "none":
		lines.append("Setup: no image-generation route is installed, so flags, portraits, icons and event pictures cannot be "
			"generated yet. Put this to the user in the first message, with the choice: add one with HOI4 Agentic Setup (the "
			"hoi4-imagegen route signs in with their ChatGPT account), or build with vanilla art and their own pictures later. "
			"Record the answer in docs/mod/decisions.md as a row named `Art route`.")
	if facts.get("live") == "none":
		lines.append("Setup: no in-game testing route is installed, so the in-game test is a checklist for the user "
			"(`hoi4-live-playtest`, Manual recipe). Say so when you ask the in-game testing question.")
	return lines


def setup_problems(root: Path) -> List[str]:
	if setup_facts(root).get("image") != "none":
		return []
	if ART_ROW.search(read(root / DECISIONS)):
		return []
	return [f"{DECISIONS.as_posix()}: no image-generation route is installed; ask the user how art is made (add a route with "
		"HOI4 Agentic Setup, or vanilla art and their own pictures later) and record the answer as a row named `Art route`"]


def plan_problems(root: Path, ledger: Dict[str, Any], building: bool) -> List[str]:
	"""Everything the planning round still needs, in order. While building, also the vision coverage and reviews."""
	if planning_of(ledger).get("tier") == "legacy":
		return []
	tier = tier_of(ledger)
	level, _ = resolve_level(ledger, load_json(root / STATE))
	problems = depth_problems(ledger)
	if problems and not building:
		return problems
	problems += research_problems(root, tier) + identity_research_problems(root, ledger)
	if problems and not building:
		return problems
	steps = direction_problems(root, tier)
	if steps and not building:
		return problems + steps
	problems += steps
	steps = choice_problems(root, ledger, tier, level)
	if steps and not building:
		return problems + steps
	problems += steps + vision_problems(root, tier)
	if building:
		problems += (feature_vision_problems(root, ledger) + review_problems(root, ledger, level) + setup_problems(root)
			+ identity_problems(root, ledger) + audit_problems(root, ledger) + checkpoint_problems(root, ledger, level) + package_problems(root, ledger))
	elif not problems:
		problems.append("planning: research, directions, the choice and the vision are done; write the feature ledger "
			"(each feature names its `vision` pillars), agree it as the level requires (at the default level that is the `concept` "
			"and `ledger` checkpoints), and set `state` to `building`")
	return problems


# The kit check of D-309: the skill's own text must define the default and the two other levels, and the four checkpoints.
SKILL_DIR = Path(".claude/skills/hoi4-new-mod")


def skill_problems(root: Path) -> List[str]:
	"""Problems in the hoi4-new-mod skill's definition of the autonomy levels and checkpoints (empty when it is right)."""
	rounds = read(root / SKILL_DIR / "references" / "planning-round.md")
	skill = read(root / SKILL_DIR / "SKILL.md")
	if not rounds or not skill:
		return [f"{SKILL_DIR.as_posix()}: SKILL.md or references/planning-round.md is missing"]
	problems = []
	header = next((line for line in rounds.splitlines() if line.startswith("|") and "Interactive" in line and "Autonomous" in line), "")
	cells = [cell.strip() for cell in header.strip("|").split("|") if cell.strip()]
	names = [re.sub(r"\s*\(default\)", "", cell).strip().lower() for cell in cells]
	if sorted(names) != sorted(LEVELS):
		problems.append(f"planning-round.md: the levels table must have exactly the columns {', '.join(LEVELS)}, found {names}")
	defaults = [re.sub(r"\s*\(default\)", "", cell).strip().lower() for cell in cells if "(default)" in cell.lower()]
	if defaults != [DEFAULT_LEVEL]:
		problems.append(f"planning-round.md: only `{DEFAULT_LEVEL}` may be marked `(default)` in the levels table, found {defaults}")
	section = re.search(r"^## Checkpoints\s*$(.*?)(?=^## |\Z)", rounds, re.MULTILINE | re.DOTALL)
	listed = re.findall(r"^\d+\.\s+\*\*`?([a-z]+)`?\*\*", section.group(1), re.MULTILINE) if section else []
	if tuple(listed) != CHECKPOINTS:
		problems.append(f"planning-round.md: the `## Checkpoints` list must name exactly {', '.join(CHECKPOINTS)} in that order, found {listed}")
	if "Decided alone" not in rounds or "Decided alone" not in skill:
		problems.append("the skill and planning-round.md must tell the agent to list the reversible details it decided alone (`## Decided alone`)")
	for name in CHECKPOINTS:
		if f"`{name}`" not in skill:
			problems.append(f"SKILL.md does not name the `{name}` checkpoint")
	if re.search(r"Interactive\s*\(default\)", rounds + skill, re.IGNORECASE):
		problems.append("the skill still names Interactive as the default level")
	if "plan --checkpoint" not in rounds:
		problems.append("planning-round.md does not give the `plan --checkpoint` command that records a stop")
	return problems


# Commands -------------------------------------------------------------------------------------------------------------


def write_if_missing(path: Path, text: str) -> bool:
	if path.exists():
		return False
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")
	return True


def request_text(root: Path) -> str:
	"""What the user asked for since the last build was finished, as quoted lines: the first message in full, because the last
	one may be only "use your suggestions", then the newest ones."""
	chats = read_chats(root)
	rows = [row for row in own_prompts(rows_of(chats)) if str(row.get("at", "")) >= str(chats.get("request_from", ""))]
	rows = rows if len(rows) <= 9 else [rows[0], *rows[-8:]]
	texts = [str(row.get("text", "")).strip() for row in rows]
	return "\n\n".join("\n".join(f"> {line}".rstrip() for line in text.splitlines()) for text in texts if text) or "> the user's request"


def start(root: Path, kind: str, name: str, request: str) -> int:
	path = root / LEDGER
	ledger = load_json(path)
	if ledger is None and path.exists():
		print(f"{LEDGER.as_posix()} cannot be read; fix it first")
		return 2
	if ledger is not None and ledger.get("state") not in ("planning", None):
		print(f"{LEDGER.as_posix()} is `{ledger.get('state')}`; archive a finished ledger first (`check.py gate --archive`)")
		return 1
	state = load_json(root / STATE) or {}
	ledger = ledger or {"schema": "hoi4-mod-ledger/1", "mod": name, "state": "planning", "features": []}
	scope = ledger.setdefault("scope", {})
	scope["kind"] = kind
	if kind == "addition":
		scope["request"] = request
	planning = ledger.setdefault("planning", {})
	planning.setdefault("tier", "light" if kind == "addition" else "full")
	if kind == "mod":
		planning.setdefault("depth", {})
		planning.setdefault("identity", True)
	pending = state.get("autonomy")
	if isinstance(pending, dict) and "autonomy" not in planning:
		planning["autonomy"] = pending
	save_json(path, ledger)
	set_builder(root, chat_id())
	made = [str(item.as_posix()) for item, text in ((RESEARCH, RESEARCH_TEMPLATE.format(request=request_text(root))),
		(DIRECTIONS, DIRECTIONS_TEMPLATE), (VISION, VISION_TEMPLATE), *(((IDENTITY, IDENTITY_TEMPLATE),) if kind == "mod" else ())) if write_if_missing(root / item, text)]
	level, origin = resolve_level(ledger, state)
	print(f"Planning started ({tier_of(ledger)} round). Wrote: {', '.join(made) or 'nothing new'}.")
	print(level_line(level, origin))
	for line in facts_lines(root):
		print(line)
	if kind == "mod":
		print("In the message that asks this first question, also send the four research helpers of `references/identity.md` (hoi4-new-mod) in the background.")
	for line in depth_problems(ledger):
		print(line)
	print("Next: research (`docs/mod/research.md`), then the directions, then the choice, then the vision. "
		"`python -B .tools/check.py plan` names the next missing step.")
	return 0


def record_level(root: Path, level: str, said: str, everywhere: bool) -> int:
	if not said_here(root, said):
		print("plan: the --user-said words are not in any message the user sent; quote them exactly")
		return 1
	entry = {"level": level, "user_said": said, "at": now()}
	path = root / LEDGER
	ledger = load_json(path)
	if ledger is not None:
		ledger.setdefault("planning", {})["autonomy"] = entry
		save_json(path, ledger)
	else:
		with state_lock(root):
			state = load_json(root / STATE) or {}
			state["autonomy"] = entry
			save_json(root / STATE, state)
	print(f"Autonomy for this mod: {level}.")
	if everywhere:
		script = root / LEARN
		if script.is_file():
			command = [sys.executable, "-B", str(script), "note", "--scope", "user", "--kind", "preference", "--origin", "user",
				"--skill", "hoi4-new-mod", "--evidence", f"The user said: {said[:300]}", f"Autonomy: {level}."]
			result = subprocess.run(command, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
			print(result.stdout.strip() or result.stderr.strip())
			if result.returncode != 0 and user_level():
				print("plan: an older Autonomy item exists; replace it with `learn.py supersede <U-id> \"Autonomy: "
					f"{level}.\"` (`learn.py list --scope user` shows the id)")
		else:
			print("plan: the learning system is not installed here, so the level is kept for this mod only")
	print(level_line(level, "the user's words in this mod"))
	return 0


def choose(root: Path, text: str, said: str, reason: str) -> int:
	path = root / LEDGER
	ledger = load_json(path)
	if ledger is None:
		print(f"{LEDGER.as_posix()} does not exist; run `check.py plan --start` first")
		return 2
	if said:
		if not said_here(root, said):
			print("plan: the --user-said words are not in any message the user sent; quote them exactly")
			return 1
		entry = {"text": text, "origin": "user", "user_said": said, "at": now()}
	elif reason:
		entry = {"text": text, "origin": "agent default", "reason": reason, "at": now()}
	else:
		print("plan: --choose needs --user-said (the user's reply) or --reason (your pick at a level that lets you choose)")
		return 2
	planning = ledger.setdefault("planning", {})
	history = planning.setdefault("choices", [])
	if isinstance(planning.get("choice"), dict):
		history.append(planning["choice"])
	planning["choice"] = entry
	save_json(path, ledger)
	directions_path = root / DIRECTIONS
	body = read(directions_path)
	origin = f"the user said \"{said}\"" if said else f"agent default: {reason}"
	line = f"- {text} ({origin}, {entry['at'][:10]})"
	if "## Chosen" in body:
		head, _, tail = body.partition("## Chosen")
		rest = re.sub(r"^\s*<filled by[^>]*>\s*$", "", tail, count=1, flags=re.MULTILINE).rstrip()
		directions_path.write_text(head + "## Chosen" + rest + "\n" + line + "\n", encoding="utf-8")
	print(f"Direction recorded: {text}. Next: {VISION.as_posix()}.")
	return 0


def review(root: Path, phase: str, said: str) -> int:
	path = root / LEDGER
	ledger = load_json(path)
	if ledger is None:
		print(f"{LEDGER.as_posix()} does not exist")
		return 2
	if not said_here(root, said):
		print("plan: the --user-said words are not in any message the user sent; quote them exactly")
		return 1
	ledger.setdefault("planning", {}).setdefault("reviews", []).append({"phase": phase, "user_said": said, "at": now()})
	save_json(path, ledger)
	print(f"Review of phase `{phase}` recorded.")
	return 0


def report(root: Path) -> int:
	ledger = load_json(root / LEDGER)
	state = load_json(root / STATE)
	level, origin = resolve_level(ledger, state)
	if ledger is None:
		print("No ledger: a small request needs no plan. For a big one run `python -B .tools/check.py plan --start mod|addition --name \"<name>\"`.")
		print(level_line(level, origin))
		return 0
	problems = plan_problems(root, ledger, ledger.get("state") == "building")
	print(f"Plan ({tier_of(ledger)} round, ledger `{ledger.get('state')}`).")
	print(level_line(level, origin))
	for problem in problems:
		print(f"- {problem}")
	if not problems:
		print("The plan is complete.")
	ready = not problems or (len(problems) == 1 and problems[0].startswith("planning: research, directions"))
	return 0 if ready else 1


def main(argv: Optional[Sequence[str]] = None, root: Path = REPO_ROOT) -> int:
	parser = argparse.ArgumentParser(prog="check.py plan", description=__doc__.splitlines()[0])
	group = parser.add_mutually_exclusive_group()
	group.add_argument("--start", choices=("mod", "addition"), help="write the planning files and a ledger in `planning`")
	group.add_argument("--level", action="store_true", help="print the autonomy level in force")
	group.add_argument("--autonomy", choices=LEVELS, help="record the level the user stated (needs --user-said)")
	group.add_argument("--depth", choices=("ask", *DEPTHS), help="the first question of a whole mod: ask, then the answer (with --user-said)")
	group.add_argument("--without", metavar="ROW", help="a row of the very thorough package the user does not want (with --user-said)")
	group.add_argument("--choose", metavar="CHOICE", help="record the chosen direction or blend")
	group.add_argument("--review", metavar="PHASE", help="record that the user looked at a finished phase")
	group.add_argument("--checkpoint", metavar="NAME", help="the default level's stop: concept, ledger, playable or release (with --shown, then with --user-said)")
	group.add_argument("--check-skill", action="store_true", help="fail unless the hoi4-new-mod skill defines exactly the four checkpoints and the three levels")
	parser.add_argument("--name", default="", help="with --start: the mod's name")
	parser.add_argument("--request", default="", help="with --start addition: the request's slug")
	parser.add_argument("--user-said", default="", help="the user's own words, as sent")
	parser.add_argument("--shown", default="", help="with --checkpoint: what you showed the user at the stop")
	parser.add_argument("--reason", default="", help="with --choose: why you picked it, when the level lets you")
	parser.add_argument("--everywhere", action="store_true", help="with --autonomy: also store it as the user's standing preference")
	parser.add_argument("--root", type=Path, default=root, help=argparse.SUPPRESS)
	args = parser.parse_args(argv)
	base = args.root
	if (args.start or args.autonomy or args.depth or args.without or args.choose or args.checkpoint or args.review) and refuse_other_chat(base, "plan"):
		return 1
	if args.start:
		if args.start == "addition" and not re.match(r"^[a-z0-9][a-z0-9_-]*$", args.request):
			parser.error("--start addition needs --request <slug>")
		return start(base, args.start, args.name or "this mod", args.request)
	if args.level:
		level, origin = resolve_level(load_json(base / LEDGER), load_json(base / STATE))
		print(level_line(level, origin))
		return 0
	if args.autonomy:
		if not args.user_said:
			parser.error("--autonomy needs --user-said")
		return record_level(base, args.autonomy, args.user_said, args.everywhere)
	if args.depth or args.without:
		return depth(base, args.depth, args.user_said, args.reason) if args.depth else leave_out(base, args.without, args.user_said)
	if args.choose:
		return choose(base, args.choose, args.user_said, args.reason)
	if args.check_skill:
		found = skill_problems(base)
		for line in found:
			print(f"- {line}")
		print("The skill defines the checkpoints and levels." if not found else f"{len(found)} problem(s).")
		return 1 if found else 0
	if args.checkpoint:
		if bool(args.shown) == bool(args.user_said):
			parser.error("--checkpoint needs exactly one of --shown (the stop) or --user-said (the reply)")
		return checkpoint(base, args.checkpoint, args.shown, args.user_said)
	if args.review:
		if not args.user_said:
			parser.error("--review needs --user-said")
		return review(base, args.review, args.user_said)
	return report(base)


if __name__ == "__main__":
	shutil.get_terminal_size()
	sys.exit(main())
