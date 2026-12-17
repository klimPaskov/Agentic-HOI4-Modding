"""Checks of a focus tree draft."""

from __future__ import annotations

from typing import Any, Dict, List

from . import common


def find_focus(focuses: List[Any], focus_id: Any) -> Dict[str, Any]:
	return next(f for f in focuses if isinstance(f, dict) and f.get("id") == focus_id)


def place_faults(focus: Dict[str, Any], where: str, places: Dict[Any, Any], faults: List[str]) -> None:
	x, y = focus.get("x"), focus.get("y")
	if not isinstance(x, int) or not isinstance(y, int) or isinstance(x, bool) or isinstance(y, bool) or y < 0:
		faults.append(f"{where}: x and y must be whole numbers, y from 0")
	elif (x, y) in places:
		faults.append(f"{where}: sits on the same place as {places[(x, y)]}")
	else:
		places[(x, y)] = focus.get("id")


def prerequisite_faults(focus: Dict[str, Any], where: str, focuses: List[Any], focus_ids: set, faults: List[str]) -> None:
	y = focus.get("y")
	groups = focus.get("prerequisites") or []
	if not isinstance(groups, list) or not all(isinstance(g, list) and g for g in groups):
		faults.append(f"{where}: prerequisites is a list of OR groups, each a non-empty list of focus ids")
		return
	for group in groups:
		for pid in group:
			if pid not in focus_ids:
				faults.append(f"{where}: prerequisite '{pid}' is not a focus")
			elif isinstance(y, int):
				parent = find_focus(focuses, pid)
				if isinstance(parent.get("y"), int) and parent["y"] >= y:
					faults.append(f"{where}: prerequisite '{pid}' must sit above it (smaller y)")


def exclusive_faults(focus: Dict[str, Any], where: str, focuses: List[Any], focus_ids: set, faults: List[str]) -> None:
	for other in focus.get("mutually_exclusive") or []:
		if other not in focus_ids:
			faults.append(f"{where}: mutually exclusive '{other}' is not a focus")
		else:
			partner = find_focus(focuses, other)
			if focus.get("id") not in (partner.get("mutually_exclusive") or []):
				faults.append(f"{where}: '{other}' must list '{focus.get('id')}' as mutually exclusive too")


def validate(design: Dict[str, Any], section: Dict[str, Any]) -> List[str]:
	faults: List[str] = []
	focuses = section.get("focuses")
	if not isinstance(focuses, list) or not focuses:
		return ["focus_tree.focuses must list the focuses"]
	focus_ids = common.ids(focuses, "focus_tree.focuses", faults)
	resources = common.resource_ids(design)
	extra = {"focus": focus_ids}
	places: Dict[Any, Any] = {}
	for index, focus in enumerate(focuses):
		where = f"focus_tree.focuses[{index}]"
		if not isinstance(focus, dict):
			continue
		if not isinstance(focus.get("name"), str) or not focus["name"].strip():
			faults.append(f"{where}: needs a name")
		place_faults(focus, where, places, faults)
		if not common.numeric(focus.get("days")):
			faults.append(f"{where}: days must be numeric (a number or a $number)")
		prerequisite_faults(focus, where, focuses, focus_ids, faults)
		exclusive_faults(focus, where, focuses, focus_ids, faults)
		common.condition(focus.get("available"), f"{where}.available", faults, extra, resources)
		common.effects(focus.get("effects"), f"{where}.effects", faults, resources)
	roots = [f for f in focuses if isinstance(f, dict) and not f.get("prerequisites")]
	if not roots:
		faults.append("focus_tree: no focus is open at the start (every focus has prerequisites)")
	return faults
