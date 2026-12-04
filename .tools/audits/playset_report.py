#!/usr/bin/env python3
"""What a HOI4 playset really loads, and what a mod in it references that no longer exists.

On-demand tool of the `hoi4-mod-compatibility` skill (D-206). Read only: it never writes a mod or the launcher. It is also the
reference for a planned Agent Tools route (`hoi4.compat_check` playset mode). Parsing large mods takes minutes (Kaiserreich
and Chaos Redux on the base game: about 11 minutes on one core).

Load-order model (HOI4 wiki `modding.md` "Loading files" and "replace_path", same as tiger's file-set model):
- Sources load in order: the base game, then the mods in playset order. For each relative path the last source wins
  (whole file). `replace_path = "a/b"` in a mod removes every file directly in `a/b` (not sub-folders) from all sources
  before it. Files of the same path that differ only in letter case are not merged (wiki: loaded twice); ignored here.
- Definitions are read from the winning files only, so a definition in a lost file is gone.

Report:
1. files: every path two or more sources provide, the winner, the losers, whether a loser is byte-identical to the
   winner, and every file a `replace_path` removed from an earlier source (per source).
2. definitions: ids defined in two or more winning files of different sources, per kind.
3. unresolved: for each `--subject` mod, references of a definition kind whose id the effective playset does not
   define (`ideology`, `tag`, `technology`, `idea`, `focus`, `scripted_effect`, `scripted_trigger`, `event`,
   `dynamic_modifier`, `state`). With `--baseline`, ids already unresolved with the subject on the base game and the parents its
   `dependencies` name are listed apart, because those are the subject's own gaps, not the playset's.

usage: python -B .tools/audits/playset_report.py --game <dir> --mod <dir> [--mod <dir> ...] --subject <mod name> [--baseline] --json out.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import clausewitz  # noqa: E402

FOLDERS = ("common", "events", "history", "interface", "map", "localisation", "gfx")
SCRIPT = ("common", "events", "history")
TAG = re.compile(r"^[A-Z][A-Z0-9]{2}$")
STATE = re.compile(r"^[1-9][0-9]{0,4}$")
EVENT_KEYS = {"country_event", "news_event", "state_event", "unit_leader_event", "operative_leader_event"}


class Source:
	def __init__(self, name: str, root: Path, replace: List[str], depends: Optional[List[str]] = None):
		self.name, self.root, self.replace, self.depends = name, root, replace, depends or []


def descriptor(root: Path) -> Tuple[str, List[str], List[str]]:
	text = (root / "descriptor.mod").read_text(encoding="utf-8", errors="replace") if (root / "descriptor.mod").is_file() else ""
	name = re.search(r'^\s*name\s*=\s*"([^"]*)"', text, re.M)
	block = re.search(r"dependencies\s*=\s*\{([^}]*)\}", text)
	depends = re.findall(r'"([^"]+)"', block.group(1)) if block else []
	return (name.group(1) if name else root.name), re.findall(r'replace_path\s*=\s*"([^"]+)"', text), depends


def files_of(root: Path) -> Dict[str, Path]:
	found: Dict[str, Path] = {}
	for folder in FOLDERS:
		base = root / folder
		if base.is_dir():
			for path in base.rglob("*"):
				if path.is_file():
					found[path.relative_to(root).as_posix()] = path
	return found


def effective(sources: List[Source]) -> Tuple[Dict[str, Tuple[str, Path]], Dict[str, List[Tuple[str, Path]]], Dict[str, List[str]]]:
	"""Winner per path, every provider per path (in order), and per source the paths its replace_path removed."""
	winner: Dict[str, Tuple[str, Path]] = {}
	providers: Dict[str, List[Tuple[str, Path]]] = defaultdict(list)
	removed: Dict[str, List[str]] = defaultdict(list)
	for source in sources:
		for folder in source.replace:
			folder = folder.strip("/")
			for rel in [r for r in winner if r.rsplit("/", 1)[0] == folder]:
				removed[source.name].append(f"{rel} (from {winner[rel][0]})")
				del winner[rel]
				providers[rel] = [p for p in providers[rel] if False]
		for rel, path in files_of(source.root).items():
			providers[rel].append((source.name, path))
			winner[rel] = (source.name, path)
	return winner, providers, removed


def read(path: Path) -> str:
	return path.read_bytes().decode("utf-8-sig", errors="replace")


_PARSED: Dict[Path, List[clausewitz.Node]] = {}


def nodes(path: Path, keep: bool = False) -> List[clausewitz.Node]:
	"""Parse a file. Definition files are kept, because the report reads them up to four times."""
	if path in _PARSED:
		return _PARSED[path]
	parsed = clausewitz.parse(read(path))
	if keep:
		_PARSED[path] = parsed
	return parsed


DEF_FOLDERS = ("common/country_tags", "common/country_tag_aliases", "common/ideologies", "common/technologies", "common/ideas", "common/scripted_effects",
	"common/scripted_triggers", "common/dynamic_modifiers", "common/national_focus", "events", "history/states")


def defines(rel: str) -> bool:
	folder = rel.rsplit("/", 1)[0]
	return rel.endswith(".txt") and (folder in DEF_FOLDERS or folder.startswith(("common/technologies", "events")))


def children(value: object) -> List[clausewitz.Node]:
	return value if isinstance(value, list) else []


def definitions(winner: Dict[str, Tuple[str, Path]]) -> Dict[str, Dict[str, List[Tuple[str, str]]]]:
	"""kind -> id -> [(source, path)] over the winning files."""
	out: Dict[str, Dict[str, List[Tuple[str, str]]]] = defaultdict(lambda: defaultdict(list))

	def add(kind: str, ident: str, source: str, rel: str) -> None:
		out[kind][ident].append((source, rel))

	for rel, (source, path) in winner.items():
		if not defines(rel):
			continue
		folder = rel.rsplit("/", 1)[0]
		try:
			top = nodes(path, keep=not rel.startswith("events/"))
		except RecursionError:
			continue
		if folder in ("common/country_tags", "common/country_tag_aliases"):
			for key, _, _, _ in top:
				if key and TAG.match(key):
					add("tag", key, source, rel)
		elif folder == "common/ideologies":
			for key, _, value, _ in top:
				if key == "ideologies":
					for name, _, body, _ in children(value):
						if name:
							add("ideology", name, source, rel)
							for k, _, v, _ in children(body):
								if k == "types":
									for sub, _, _, _ in children(v):
										if sub:
											add("sub_ideology", sub, source, rel)
		elif folder.startswith("common/technologies"):
			for key, _, value, _ in top:
				if key == "technologies":
					for name, _, body, _ in children(value):
						if name and isinstance(body, list):
							add("technology", name, source, rel)
		elif folder == "common/ideas":
			for key, _, value, _ in top:
				if key == "ideas":
					for _, _, cat, _ in children(value):
						for name, _, body, _ in children(cat):
							if name and isinstance(body, list) and name != "law":
								add("idea", name, source, rel)
		elif folder in ("common/scripted_effects", "common/scripted_triggers", "common/dynamic_modifiers"):
			kind = {"common/scripted_effects": "scripted_effect", "common/scripted_triggers": "scripted_trigger",
				"common/dynamic_modifiers": "dynamic_modifier"}[folder]
			for key, _, value, _ in top:
				if key and isinstance(value, list):
					add(kind, key, source, rel)
		elif folder == "common/national_focus":
			for key, _, value, _ in top:
				if key in ("focus_tree", "shared_focus"):
					items = children(value) if key == "focus_tree" else [(None, None, value, 0)]
					for k, _, v, _ in items:
						if k == "focus" or key == "shared_focus":
							ident = next((x for kk, _, x, _ in children(v) if kk == "id"), None)
							if isinstance(ident, str):
								add("focus", ident, source, rel)
		elif rel.startswith("events/"):
			for key, _, value, _ in top:
				if key in EVENT_KEYS:
					ident = next((x for kk, _, x, _ in children(value) if kk == "id"), None)
					if isinstance(ident, str):
						add("event", ident, source, rel)
		elif folder == "history/states":
			for key, _, value, _ in top:
				if key == "state":
					ident = next((x for kk, _, x, _ in children(value) if kk == "id"), None)
					if isinstance(ident, str):
						add("state", ident, source, rel)
	return out


REF_VALUE_KEYS = {
	"ideology": {"has_government", "ruling_party", "ideology"},
	"technology": {"has_tech", "technology"},
	"idea": {"has_idea", "add_ideas", "remove_ideas", "add_timed_idea", "idea"},
	"focus": {"has_completed_focus", "complete_national_focus", "unlock_national_focus", "focus_progress"},
	"event": EVENT_KEYS,
	"dynamic_modifier": {"has_dynamic_modifier", "modifier"},
	"state": {"owns_state", "controls_state", "add_state_core", "transfer_state", "set_capital", "add_state_claim",
		"has_full_control_of_state", "state"},
}
# blocks whose numeric keys are weights, province ids or dates, not states
NUMBERED_BLOCKS = {"random_list", "random_events", "ai_chance", "victory_points", "buildings", "provinces", "weight"}
TAG_TARGET_KEYS = {"target", "declare_war_on", "add_to_faction", "puppet", "release", "annex_country", "give_guarantee",
	"give_military_access", "transfer_state_to", "country_exists", "tag", "original_tag"}


# keys written `= yes` that are neither documented effects or triggers nor scripted calls. The call test is a heuristic:
# measured on Chaos Redux alone and with Kaiserreich, it leaves no false call after this list (2026-12-04)
STRUCTURAL = {"is_triggered_only", "hidden", "fire_only_once", "major", "fire_for_sender", "show_major", "cancel_if_invalid",
	"is_good", "selectable_mission", "fire_on_action", "allow_branch", "cancel_if_not_visible", "timeout_effect",
	"available_if_capitulated", "ai_hint_pp_cost", "bypass_if_unavailable", "continue_if_invalid", "search_filters",
	"state_target", "is_unit_template_reserves", "all_provinces", "change_scope", "destroy_unit"}


# folders whose script runs effects and triggers. Elsewhere (ideologies, units, buildings) `x = yes` is a field
CALL_FOLDERS = ("events/", "common/decisions/", "common/national_focus/", "common/scripted_effects/", "common/scripted_triggers/",
	"common/on_actions/", "common/scripted_guis/", "history/countries/")


# documented effects and triggers whose block holds further calls, not arguments
FLOW = {"if", "else_if", "else", "limit", "AND", "OR", "NOT", "hidden_trigger", "hidden_effect", "custom_trigger_tooltip",
	"custom_effect_tooltip", "effect_tooltip", "count_triggers", "while_loop_effect", "for_loop_effect", "for_each_loop",
	"for_each_scope_loop", "random_list", "capital_scope", "owner", "controller", "overlord", "faction_leader"}


def builtins(game: Path) -> Set[str]:
	"""Effect and trigger names the installed game documents (`documentation/*_documentation.md` lists)."""
	names: Set[str] = set()
	for doc in ("effects_documentation.md", "triggers_documentation.md", "modifiers_documentation.md"):
		path = game / "documentation" / doc
		if path.is_file():
			names |= set(re.findall(r"^\* \[([a-z_0-9]+)\]", read(path), re.M))
	return names


def references(root: Path, known: Dict[str, Set[str]], documented: Optional[Set[str]] = None) -> Dict[str, Dict[str, List[str]]]:
	"""kind -> id -> ['path:line', ...] for every reference the subject mod makes. `known` gives the id universe per kind
	(base game plus every source) so that bare scope keys can be recognised as tags, states and scripted calls."""
	out: Dict[str, Dict[str, List[str]]] = defaultdict(lambda: defaultdict(list))
	scripted = known.get("scripted_effect", set()) | known.get("scripted_trigger", set())
	# a call of a scripted effect or trigger nobody in the playset defines (a parent removed it) is still a call:
	# an undocumented `name = yes` whose prefix some scripted definition shares
	prefixes = {name.split("_", 1)[0] for name in scripted if "_" in name}
	documented = documented or set()

	def is_call(key: str, rel: str, parent: Optional[str]) -> bool:
		if key in scripted:
			return True
		# inside a built-in effect or trigger (`set_rule = { can_send_volunteers = yes }`) a key is its argument
		argument = parent in documented and parent not in FLOW and not parent.startswith(("every_", "random_", "any_", "all_"))
		return (bool(documented) and not argument and rel.startswith(CALL_FOLDERS) and "_" in key and key.islower() and key not in documented and key not in STRUCTURAL
			and key.split("_", 1)[0] in prefixes)

	def walk(items: List[clausewitz.Node], rel: str, parent: Optional[str]) -> None:
		for key, op, value, line in items:
			site = f"{rel}:{line}"
			if key is not None:
				if TAG.match(key) and key in known["tag"] and isinstance(value, list):
					out["tag"][key].append(site)
				if STATE.match(key) and isinstance(value, list) and parent not in NUMBERED_BLOCKS and not rel.startswith("history/states/"):
					out["state"][key].append(site)
				if value == "yes" and is_call(key, rel, parent):
					out["scripted_call"][key].append(site)
				if isinstance(value, str):
					v = value.strip('"')
					for kind, keys in REF_VALUE_KEYS.items():
						if key in keys and re.match(r"^[A-Za-z0-9_.]+$", v) and not v.startswith(("var:", "event_target:")):
							if kind == "state" and not STATE.match(v):
								continue
							if kind == "dynamic_modifier" and key == "modifier" and parent not in ("add_dynamic_modifier", "remove_dynamic_modifier"):
								continue
							if kind == "ideology" and not re.match(r"^[a-z][a-z0-9_]*$", v):
								continue
							if kind == "ideology" and key == "ideology" and parent not in ("add_popularity", "set_party_name", "create_country_leader", "set_politics"):
								continue
							if kind == "idea" and key == "idea" and parent not in ("add_timed_idea", "swap_ideas"):
								continue
							if kind == "technology" and key == "technology" and parent not in ("add_technology_bonus",):
								continue
							out[kind][v].append(site)
					if key in TAG_TARGET_KEYS and TAG.match(v) and v in known["tag"]:
						out["tag"][v].append(site)
				if key == "set_technology" and isinstance(value, list):
					for k, _, _, l in value:
						if k and k != "popup" and ":" not in k:
							out["technology"][k].append(f"{rel}:{l}")
				if key in ("set_popularities", "popularities") and isinstance(value, list):
					for k, _, _, l in value:
						if k:
							out["ideology"][k].append(f"{rel}:{l}")
				if key in EVENT_KEYS and isinstance(value, list) and parent is not None:
					ident = next((x for kk, _, x, _ in value if kk == "id"), None)
					if isinstance(ident, str):
						out["event"][ident].append(site)
			if isinstance(value, list):
				walk(value, rel, key)

	for folder in SCRIPT:
		base = root / folder
		if not base.is_dir():
			continue
		for path in sorted(base.rglob("*.txt")):
			rel = path.relative_to(root).as_posix()
			try:
				walk(nodes(path), rel, None if not rel.startswith("events/") else "__events__")
			except RecursionError:
				continue
	return out


def main() -> int:
	ap = argparse.ArgumentParser()
	ap.add_argument("--game", type=Path, required=True)
	ap.add_argument("--mod", type=Path, action="append", default=[])
	ap.add_argument("--subject", action="append", default=[])
	ap.add_argument("--baseline", action="store_true")
	ap.add_argument("--json", type=Path, required=True)
	a = ap.parse_args()
	sources = [Source("base game", a.game, [])]
	for root in a.mod:
		name, replace, depends = descriptor(root)
		sources.append(Source(name, root, replace, depends))
	winner, providers, removed = effective(sources)
	defs = definitions(winner)
	files = []
	for rel, provs in sorted(providers.items()):
		if len(provs) < 2 or rel not in winner:
			continue
		win_source, win_path = winner[rel]
		digest = hashlib.sha256(win_path.read_bytes()).hexdigest()
		losers = [{"source": s, "identical": hashlib.sha256(p.read_bytes()).hexdigest() == digest} for s, p in provs[:-1]]
		files.append({"path": rel, "winner": win_source, "losers": losers})
	overlaps = {kind: {i: srcs for i, srcs in ids.items() if len({s for s, _ in srcs}) > 1}
		for kind, ids in defs.items()}
	overlaps = {k: v for k, v in overlaps.items() if v}
	known: Dict[str, Set[str]] = defaultdict(set)
	base_defs = definitions({rel: ("base game", p) for rel, p in files_of(a.game).items()})
	for kind in set(defs) | set(base_defs):
		known[kind] = set(defs.get(kind, {})) | set(base_defs.get(kind, {}))
	for root in a.mod:
		for kind, ids in definitions({rel: ("x", p) for rel, p in files_of(root).items()}).items():
			known[kind] |= set(ids)
	report = {"order": [s.name for s in sources], "files": files,
		"replace_path_removed": {k: v for k, v in removed.items()}, "definition_overlaps": overlaps, "unresolved": {}}
	effective_ids = {kind: set(ids) for kind, ids in defs.items()}
	effective_ids["scripted_call"] = effective_ids.get("scripted_effect", set()) | effective_ids.get("scripted_trigger", set())
	for subject in a.subject:
		root = next(s.root for s in sources if s.name == subject)
		refs = references(root, known, builtins(a.game))
		base_ids: Dict[str, Set[str]] = {}
		if a.baseline:
			# the subject on the base game plus the parents its descriptor names in `dependencies`
			me = next(s for s in sources if s.name == subject)
			bw, _, _ = effective([s for s in sources if s is sources[0] or s is me or s.name in me.depends])
			bd = definitions(bw)
			base_ids = {kind: set(ids) for kind, ids in bd.items()}
			base_ids["scripted_call"] = base_ids.get("scripted_effect", set()) | base_ids.get("scripted_trigger", set())
		miss: Dict[str, Dict[str, object]] = {}
		for kind, ids in refs.items():
			gone = {i: sites for i, sites in ids.items() if i not in effective_ids.get(kind, set())}
			if not gone:
				continue
			own_gap = {i for i in gone if a.baseline and i not in base_ids.get(kind, set())}
			miss[kind] = {
				"playset_breaks": {i: {"uses": len(s), "first": s[:3]} for i, s in sorted(gone.items()) if i not in own_gap},
				"already_missing_on_base_game": sorted(own_gap),
			}
		report["unresolved"][subject] = miss
	a.json.parent.mkdir(parents=True, exist_ok=True)
	a.json.write_text(json.dumps(report, indent=1, sort_keys=True), encoding="utf-8", newline="\n")
	summary = {k: len(v) for k, v in report.items() if isinstance(v, (list, dict)) and k not in ("unresolved", "order")}
	print("order:", " > ".join(report["order"]))
	print("summary:", summary, "removed:", {k: len(v) for k, v in removed.items()})
	for subject, miss in report["unresolved"].items():
		print(subject, {k: (len(v["playset_breaks"]), sum(x["uses"] for x in v["playset_breaks"].values()), len(v["already_missing_on_base_game"])) for k, v in miss.items()})
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
