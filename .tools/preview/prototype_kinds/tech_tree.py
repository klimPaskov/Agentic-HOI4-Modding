"""Checks of a research tree draft."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Set

from . import common

TEMPLATE = re.compile(r"\{\$([A-Za-z0-9_]+)\}")
ID_WORD = re.compile(r"\b[a-z0-9]+(?:_[a-z0-9]+)+\b")


def whole(value: Any) -> bool:
	return isinstance(value, int) and not isinstance(value, bool)


def validate(design: Dict[str, Any], section: Dict[str, Any]) -> List[str]:
	faults: List[str] = []
	for key in ("slots", "base_days", "ahead_penalty_per_year"):
		if not common.numeric(section.get(key)):
			faults.append(f"tech_tree.{key} must be numeric (a number or a $number)")
	folders = section.get("folders")
	techs = section.get("techs")
	if not isinstance(folders, list) or not folders:
		faults.append("tech_tree.folders must list the folders (each with an id and a name)")
		folders = []
	if not isinstance(techs, list) or not techs:
		return faults + ["tech_tree.techs must list the technologies"]
	folder_ids = common.ids(folders, "tech_tree.folders", faults)
	for index, folder in enumerate(folders):
		if isinstance(folder, dict) and (not isinstance(folder.get("name"), str) or not folder["name"].strip()):
			faults.append(f"tech_tree.folders[{index}]: needs a name")
	tech_ids = common.ids(techs, "tech_tree.techs", faults)
	resources = common.resource_ids(design)
	extra = {"tech": tech_ids}
	by_id = {t["id"]: t for t in techs if isinstance(t, dict) and isinstance(t.get("id"), str)}
	places: Dict[Any, Any] = {}
	columns = layout([t for t in techs if isinstance(t, dict) and isinstance(t.get("id"), str) and whole(t.get("year"))])
	# An explicit `x` (a column, for example from a layout arranged on the page and exported) wins over the year's column.
	for index, tech in enumerate(techs):
		if isinstance(tech, dict) and "x" in tech:
			if whole(tech["x"]) and tech["x"] >= 0:
				columns[tech.get("id")] = tech["x"]
			else:
				faults.append(f"tech_tree.techs[{index}]: x must be a whole column number from 0, or left out")
	number_ids = {n["id"] for n in design.get("numbers") or [] if isinstance(n, dict) and isinstance(n.get("id"), str)}
	known_ids = number_ids | resources | tech_ids | folder_ids
	for index, folder in enumerate(folders):
		if isinstance(folder, dict):
			check_text(folder.get("name"), f"tech_tree.folders[{index}].name", number_ids, known_ids, faults)
	for index, tech in enumerate(techs):
		where = f"tech_tree.techs[{index}]"
		if not isinstance(tech, dict):
			continue
		tid = tech.get("id")
		if not isinstance(tech.get("name"), str) or not tech["name"].strip():
			faults.append(f"{where}: needs a name")
		if tech.get("folder") not in folder_ids:
			faults.append(f"{where}: folder '{tech.get('folder')}' is not a folder of the tree")
		year = tech.get("year")
		if not whole(year) or not 1800 <= year <= 2100:
			faults.append(f"{where}: year must be a whole year such as 1936")
		y = tech.get("y")
		if not whole(y) or y < 0:
			faults.append(f"{where}: y must be a whole number from 0 (the row; the column follows from the year)")
		elif tid in columns:
			place = (tech.get("folder"), columns[tid], y)
			if place in places:
				faults.append(f"{where}: sits on the same place as {places[place]} in folder '{tech.get('folder')}'")
			else:
				places[place] = tid
		if not common.numeric(tech.get("cost")):
			faults.append(f"{where}: cost must be numeric (the multiplier of the base days)")
		prereqs = tech.get("prerequisites") or []
		if not isinstance(prereqs, list) or not all(isinstance(p, str) for p in prereqs):
			faults.append(f"{where}: prerequisites is a list of technology ids")
			prereqs = []
		for pid in prereqs:
			if pid == tid:
				faults.append(f"{where}: requires itself")
			elif pid not in tech_ids:
				faults.append(f"{where}: prerequisite '{pid}' is not a technology")
			else:
				parent = by_id[pid]
				if whole(parent.get("year")) and whole(year) and parent["year"] > year:
					faults.append(f"{where}: prerequisite '{pid}' is from {parent['year']}, later than {year}")
		xor = tech.get("xor") or []
		if not isinstance(xor, list) or not all(isinstance(p, str) for p in xor):
			faults.append(f"{where}: xor is a list of technology ids")
			xor = []
		for other in xor:
			if other == tid:
				faults.append(f"{where}: excludes itself")
			elif other not in tech_ids:
				faults.append(f"{where}: xor '{other}' is not a technology")
			else:
				if tid not in (by_id[other].get("xor") or []):
					faults.append(f"{where}: '{other}' must list '{tid}' in xor too")
				if other in prereqs:
					faults.append(f"{where}: requires '{other}', which excludes it")
		for field in ("name", "description"):
			check_text(tech.get(field), f"{where}.{field}", number_ids, known_ids, faults)
		for effect in tech.get("effects") or []:
			if not isinstance(effect, dict):
				continue
			check_text(effect.get("text"), f"{where}.effects text", number_ids, known_ids, faults)
			modifier = effect.get("modifier")
			if isinstance(modifier, dict):
				check_text(modifier.get("name"), f"{where}.effects modifier name", number_ids, known_ids, faults)
				check_text(modifier.get("text"), f"{where}.effects modifier text", number_ids, known_ids, faults)
		common.condition(tech.get("available"), f"{where}.available", faults, extra, resources)
		common.effects(tech.get("effects"), f"{where}.effects", faults, resources, extra_keys=("add_slot",))
		for effect in tech.get("effects") or []:
			if isinstance(effect, dict) and "add_slot" in effect:
				if not common.numeric(effect["add_slot"]):
					faults.append(f"{where}.effects: add_slot must be numeric")
	faults += cycles(by_id)
	if not any(isinstance(t, dict) and not t.get("prerequisites") for t in techs):
		faults.append("tech_tree: no technology is open at the start (every one has prerequisites)")
	return faults


def cycles(by_id: Dict[str, Dict[str, Any]]) -> List[str]:
	faults: List[str] = []
	state: Dict[str, int] = {}

	def visit(tid: str, path: List[str]) -> None:
		state[tid] = 1
		for pid in by_id[tid].get("prerequisites") or []:
			if not isinstance(pid, str) or pid not in by_id:
				continue
			if state.get(pid) == 1:
				faults.append("tech_tree: prerequisites loop through " + " > ".join(path + [tid, pid]))
			elif pid not in state:
				visit(pid, path + [tid])
		state[tid] = 2

	for tid in by_id:
		if tid not in state:
			visit(tid, [])
	return faults


def check_text(text: Any, where: str, number_ids: Set[str], known_ids: Set[str], faults: List[str]) -> None:
	"""Player text shows live values through {$number} and never an unresolved $, @ or id."""
	if text is None:
		return
	if not isinstance(text, str):
		faults.append(f"{where}: must be text")
		return
	for match in TEMPLATE.finditer(text):
		if match.group(1) not in number_ids:
			faults.append(f"{where}: {{${match.group(1)}}} is not a number of the design")
	rest = TEMPLATE.sub("", text)
	if re.search(r"[$@{}]", rest):
		faults.append(f"{where}: shows a raw $, @ or brace, so a value would reach the player unresolved (write {{$number_id}} for a live value): {text!r}")
	for word in ID_WORD.findall(rest):
		if word in known_ids:
			faults.append(f"{where}: shows the id '{word}' instead of its name: {text!r}")


def layout(techs: List[Dict[str, Any]]) -> Dict[str, int]:
	"""Column of each technology: the year decides the block, a prerequisite of the same year and folder pushes it right."""
	by_id = {t["id"]: t for t in techs}
	sub: Dict[str, int] = {}

	def depth(tid: str, seen: Set[str]) -> int:
		if tid in sub:
			return sub[tid]
		tech, best = by_id[tid], 0
		if tid not in seen:
			for pid in tech.get("prerequisites") or []:
				parent = by_id.get(pid)
				if parent and parent.get("folder") == tech.get("folder") and parent.get("year") == tech.get("year"):
					best = max(best, depth(pid, seen | {tid}) + 1)
		sub[tid] = best
		return best

	for tid in by_id:
		depth(tid, set())
	years = [t["year"] for t in techs]
	if not years:
		return {}
	width = {y: 1 for y in range(min(years), max(years) + 1)}
	for tid, d in sub.items():
		width[by_id[tid]["year"]] = max(width[by_id[tid]["year"]], d + 1)
	start, at = {}, 0
	for y in sorted(width):
		start[y] = at
		at += width[y]
	return {tid: start[by_id[tid]["year"]] + d for tid, d in sub.items()}
