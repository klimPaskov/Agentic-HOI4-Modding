"""Checks of a decision category draft: decisions with costs and cooldowns, and missions with a timer."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set

from . import common

MISSION_STATES = ("success", "failed", "active")


def _text(value: Any) -> bool:
	return isinstance(value, str) and bool(value.strip())


def _literal_negative(value: Any) -> bool:
	return isinstance(value, (int, float)) and not isinstance(value, bool) and value < 0


def _condition_keys(cond: Any, where: str, faults: List[str]) -> None:
	"""Faults of the keys this kind adds: `decision` and `mission` take an id, `mission` also a state."""
	if isinstance(cond, list):
		for index, item in enumerate(cond):
			_condition_keys(item, f"{where}[{index}]", faults)
		return
	if not isinstance(cond, dict):
		return
	for key in ("all", "any"):
		if isinstance(cond.get(key), list):
			_condition_keys(cond[key], f"{where}.{key}", faults)
	if "not" in cond:
		_condition_keys(cond["not"], f"{where}.not", faults)
	for key in ("decision", "mission"):
		if key in cond and not isinstance(cond[key], str):
			faults.append(f"{where}: {key} must name one {key} by its id")
	if "mission" in cond and cond.get("state") not in MISSION_STATES:
		faults.append(f"{where}: a mission condition needs state, one of {', '.join(MISSION_STATES)}")
	if "decision" in cond and "state" in cond:
		faults.append(f"{where}: a decision condition has no state (it means taken at least once)")


def _typed(cond: Any) -> bool:
	"""True when every decision and mission key of the condition holds a string, so the shared check cannot trip on it."""
	if isinstance(cond, list):
		return all(_typed(item) for item in cond)
	if not isinstance(cond, dict):
		return True
	for key in ("all", "any"):
		if isinstance(cond.get(key), list) and not _typed(cond[key]):
			return False
	if "not" in cond and not _typed(cond["not"]):
		return False
	return all(isinstance(cond[key], str) for key in ("decision", "mission") if key in cond)


def _condition(cond: Any, where: str, faults: List[str], extra: Dict[str, Optional[Set[str]]], resources: Set[str]) -> None:
	_condition_keys(cond, where, faults)
	if _typed(cond):
		common.condition(cond, where, faults, extra, resources)


def _effects(items: Any, where: str, faults: List[str], resources: Set[str], missions: Set[str]) -> None:
	common.effects(items, where, faults, resources, extra_keys=("start_mission",))
	if isinstance(items, list):
		for index, effect in enumerate(items):
			if isinstance(effect, dict) and "start_mission" in effect:
				target = effect["start_mission"]
				if not isinstance(target, str) or target not in missions:
					faults.append(f"{where}[{index}]: start_mission '{target}' is not a mission of the category")


def _numeric(item: Dict[str, Any], key: str, where: str, faults: List[str], positive: bool = False, required: bool = False) -> None:
	if key not in item:
		if required:
			faults.append(f"{where}: needs {key}" + (" (how many days it runs)" if key == "days" else ""))
		return
	value = item[key]
	if not common.numeric(value):
		faults.append(f"{where}: {key} must be numeric (a number, a $number, an @resource or an = expression)")
	elif _literal_negative(value) or (positive and isinstance(value, (int, float)) and value <= 0):
		faults.append(f"{where}: {key} must be {'above' if positive else 'at least'} zero")


def _decision(item: Dict[str, Any], where: str, faults: List[str], extra: Dict[str, Optional[Set[str]]], resources: Set[str], missions: Set[str]) -> None:
	if not _text(item.get("name")):
		faults.append(f"{where}: needs a name")
	if not _text(item.get("description")):
		faults.append(f"{where}: needs a description")
	if "icon" in item and not _text(item["icon"]):
		faults.append(f"{where}: icon must be a decision icon name such as generic_naval")
	cost = item.get("cost", {})
	if not isinstance(cost, dict):
		faults.append(f"{where}: cost must be an object of resource and amount")
	else:
		for resource, amount in cost.items():
			if resource not in resources:
				faults.append(f"{where}: cost names '{resource}', which is not a resource of the design")
			if not common.numeric(amount):
				faults.append(f"{where}: cost of '{resource}' must be numeric")
			elif _literal_negative(amount):
				faults.append(f"{where}: cost of '{resource}' must not be negative")
	_numeric(item, "days", where, faults)
	_numeric(item, "cooldown", where, faults)
	if "fire_once" in item and not isinstance(item["fire_once"], bool):
		faults.append(f"{where}: fire_once must be true or false")
	for key in ("visible", "available"):
		_condition(item.get(key), f"{where}.{key}", faults, extra, resources)
	for key in ("effects", "complete_effects"):
		_effects(item.get(key), f"{where}.{key}", faults, resources, missions)
	if not item.get("effects") and not item.get("complete_effects"):
		faults.append(f"{where}: does nothing, give it effects or complete_effects")


def _mission(item: Dict[str, Any], where: str, faults: List[str], extra: Dict[str, Optional[Set[str]]], resources: Set[str], missions: Set[str]) -> None:
	if not _text(item.get("name")):
		faults.append(f"{where}: needs a name")
	if not _text(item.get("description")):
		faults.append(f"{where}: needs a description")
	if "icon" in item and not _text(item["icon"]):
		faults.append(f"{where}: icon must be a decision icon name such as generic_naval")
	_numeric(item, "days", where, faults, positive=True, required=True)
	_numeric(item, "hold_days", where, faults)
	if "hold_days" in item and "complete" not in item:
		faults.append(f"{where}: hold_days needs a complete condition to hold")
	if "auto_start" in item and not isinstance(item["auto_start"], bool):
		faults.append(f"{where}: auto_start must be true or false")
	for key in ("visible", "available", "complete"):
		_condition(item.get(key), f"{where}.{key}", faults, extra, resources)
	for key in ("success_effects", "timeout_effects"):
		_effects(item.get(key), f"{where}.{key}", faults, resources, missions)


def validate(design: Dict[str, Any], section: Dict[str, Any]) -> List[str]:
	faults: List[str] = []
	if not _text(section.get("title")):
		faults.append("decisions.title must name the category")
	if not _text(section.get("description")):
		faults.append("decisions.description must say what the category is for")
	if "picture" in section and not _text(section["picture"]):
		faults.append("decisions.picture must be a picture name")
	decisions = section.get("decisions", [])
	missions = section.get("missions", [])
	if not isinstance(decisions, list) or not isinstance(missions, list):
		return faults + ["decisions.decisions and decisions.missions must be lists"]
	if not decisions and not missions:
		return faults + ["decisions.decisions must list the decisions (or decisions.missions the missions)"]
	decision_ids = common.ids(decisions, "decisions.decisions", faults)
	mission_ids = common.ids(missions, "decisions.missions", faults)
	resources = common.resource_ids(design)
	extra: Dict[str, Optional[Set[str]]] = {"decision": decision_ids, "mission": mission_ids}
	for index, item in enumerate(decisions):
		if isinstance(item, dict):
			_decision(item, f"decisions.decisions[{index}]", faults, extra, resources, mission_ids)
		else:
			faults.append(f"decisions.decisions[{index}]: must be an object")
	for index, item in enumerate(missions):
		if isinstance(item, dict):
			_mission(item, f"decisions.missions[{index}]", faults, extra, resources, mission_ids)
		else:
			faults.append(f"decisions.missions[{index}]: must be an object")
	return faults
