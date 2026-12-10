"""Checks of a research tree draft."""

from __future__ import annotations

from typing import Any, Dict, List

from . import common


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
		x, y = tech.get("x"), tech.get("y")
		if not whole(x) or not whole(y) or x < 0 or y < 0:
			faults.append(f"{where}: x and y must be whole numbers from 0")
		else:
			place = (tech.get("folder"), x, y)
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
