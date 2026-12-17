"""Checks of a balance of power draft: two sides, ranges that tile -1..1, sources and actions."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from . import common

SIDES = ("left", "right", "center")
COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
EPS = 1e-9


def plain(value: Any) -> bool:
	return isinstance(value, (int, float)) and not isinstance(value, bool)


def side_faults(side: Any, name: str, faults: List[str]) -> None:
	where = f"balance_of_power.{name}"
	if not isinstance(side, dict):
		faults.append(f"{where}: needs id, name and color")
		return
	if not isinstance(side.get("id"), str) or not common.ID.match(side["id"]):
		faults.append(f"{where}: id must be lower case letters, digits and underscores")
	if not isinstance(side.get("name"), str) or not side["name"].strip():
		faults.append(f"{where}: needs a name")
	if not isinstance(side.get("color"), str) or not COLOR.match(side["color"]):
		faults.append(f"{where}: color must be a hex colour such as #3a7ca5")
	if "icon" in side and not isinstance(side["icon"], str):
		faults.append(f"{where}: icon must be text (a sprite name or a short glyph)")


def bop_conditions(cond: Any, where: str, faults: List[str]) -> None:
	"""The `bop` condition: {"bop": ">=", "value": n}, where the key holds the operator."""
	if isinstance(cond, list):
		for index, item in enumerate(cond):
			bop_conditions(item, f"{where}[{index}]", faults)
		return
	if not isinstance(cond, dict):
		return
	if "bop" in cond:
		if cond["bop"] not in common.OPS:
			faults.append(f"{where}: bop takes an operator, one of {' '.join(common.OPS)}")
		if not common.numeric(cond.get("value")):
			faults.append(f"{where}: bop needs a numeric value")
		elif plain(cond["value"]) and not -1 <= cond["value"] <= 1:
			faults.append(f"{where}: bop value {cond['value']} is outside -1..1")
	for key in ("all", "any"):
		if isinstance(cond.get(key), list):
			bop_conditions(cond[key], f"{where}.{key}", faults)
	if "not" in cond:
		bop_conditions(cond["not"], f"{where}.not", faults)


def named(item: Dict[str, Any], key: str = "name") -> bool:
	return isinstance(item.get(key), str) and bool(item[key].strip())


def range_basics(item: Dict[str, Any], where: str, faults: List[str]) -> None:
	if not named(item):
		faults.append(f"{where}: needs a name")
	if item.get("side") not in SIDES:
		faults.append(f"{where}: side must be one of {', '.join(SIDES)}")
	if not named(item, "description"):
		faults.append(f"{where}: needs a description")
	if "effects_text" in item and not isinstance(item["effects_text"], str):
		faults.append(f"{where}: effects_text must be text")


def range_bounds(item: Dict[str, Any], where: str, faults: List[str]) -> bool:
	"""Check min and max and the side. True when the range is sound enough to tile."""
	low, high = item.get("min"), item.get("max")
	if not plain(low) or not plain(high):
		faults.append(f"{where}: min and max must be plain numbers")
		return False
	if not -1 <= low < high <= 1:
		faults.append(f"{where}: needs -1 <= min < max <= 1 (min {low}, max {high})")
		return False
	if item.get("side") == "left" and high > EPS:
		faults.append(f"{where}: a left range must end at 0 or below (max {high})")
	if item.get("side") == "right" and low < -EPS:
		faults.append(f"{where}: a right range must begin at 0 or above (min {low})")
	return True


def per_day_faults(modifier: Dict[str, Any], where: str, resources: set, faults: List[str]) -> None:
	per_day = modifier.get("per_day") or {}
	if not isinstance(per_day, dict):
		faults.append(f"{where}.modifier: per_day must map resources to amounts")
		return
	for resource, amount in per_day.items():
		if resource not in resources:
			faults.append(f"{where}.modifier: per_day names '{resource}', which is not a resource of the design")
		if not common.numeric(amount):
			faults.append(f"{where}.modifier: per_day for '{resource}' must be numeric")


def range_modifier(item: Dict[str, Any], where: str, resources: set, faults: List[str]) -> None:
	modifier = item.get("modifier")
	if modifier is None:
		return
	if not isinstance(modifier, dict) or not named(modifier):
		faults.append(f"{where}.modifier: needs a name")
		return
	if not named(modifier, "text"):
		faults.append(f"{where}.modifier: needs a text that says what it does")
	per_day_faults(modifier, where, resources, faults)


def tiling_faults(ordered: List[Dict[str, Any]], faults: List[str]) -> None:
	if ordered and abs(ordered[0]["min"] + 1) > EPS:
		faults.append(f"balance_of_power.ranges: the first range begins at {ordered[0]['min']}, not at -1 (gap)")
	if ordered and abs(ordered[-1]["max"] - 1) > EPS:
		faults.append(f"balance_of_power.ranges: the last range ends at {ordered[-1]['max']}, not at 1 (gap)")
	for before, after in zip(ordered, ordered[1:]):
		if after["min"] > before["max"] + EPS:
			faults.append(f"balance_of_power.ranges: gap between '{before.get('id')}' (ends {before['max']}) and '{after.get('id')}' (begins {after['min']})")
		elif after["min"] < before["max"] - EPS:
			faults.append(f"balance_of_power.ranges: '{before.get('id')}' and '{after.get('id')}' overlap ({after['min']} to {before['max']})")


def range_faults(ranges: Any, resources: set, faults: List[str]) -> set:
	if not isinstance(ranges, list) or not ranges:
		faults.append("balance_of_power.ranges must list the ranges")
		return set()
	range_ids = common.ids(ranges, "balance_of_power.ranges", faults)
	good = []
	for index, item in enumerate(ranges):
		where = f"balance_of_power.ranges[{index}]"
		if not isinstance(item, dict):
			continue
		range_basics(item, where, faults)
		if range_bounds(item, where, faults):
			good.append(item)
		range_modifier(item, where, resources, faults)
	# The ranges must tile -1..1 with no gap and no overlap.
	if len(good) == len([r for r in ranges if isinstance(r, dict)]):
		tiling_faults(sorted(good, key=lambda r: (r["min"], r["max"])), faults)
	return range_ids


def header_faults(section: Dict[str, Any], faults: List[str]) -> None:
	if "title" in section and not isinstance(section["title"], str):
		faults.append("balance_of_power.title must be text")
	side_faults(section.get("left"), "left", faults)
	side_faults(section.get("right"), "right", faults)
	left, right = section.get("left"), section.get("right")
	if isinstance(left, dict) and isinstance(right, dict) and left.get("id") == right.get("id"):
		faults.append("balance_of_power: the two sides need different ids")
	start = section.get("start")
	if not common.numeric(start):
		faults.append("balance_of_power.start must be numeric, from -1 (left) to 1 (right)")
	elif plain(start) and not -1 <= start <= 1:
		faults.append(f"balance_of_power.start {start} is outside -1..1")
	if not common.numeric(section.get("drift_per_day")):
		faults.append("balance_of_power.drift_per_day must be numeric")


def source_faults(section: Dict[str, Any], extra: Dict[str, Any], resources: set, faults: List[str]) -> None:
	sources = section.get("sources")
	if not isinstance(sources, list):
		faults.append("balance_of_power.sources must be a list (it may be empty)")
		sources = []
	common.ids(sources, "balance_of_power.sources", faults)
	for index, source in enumerate(sources):
		where = f"balance_of_power.sources[{index}]"
		if not isinstance(source, dict):
			continue
		if not named(source):
			faults.append(f"{where}: needs a name")
		if not common.numeric(source.get("per_day")):
			faults.append(f"{where}: per_day must be numeric")
		common.condition(source.get("active"), f"{where}.active", faults, extra, resources)
		bop_conditions(source.get("active"), f"{where}.active", faults)


def action_delta_faults(action: Dict[str, Any], where: str, faults: List[str]) -> None:
	delta = action.get("delta")
	if not common.numeric(delta):
		faults.append(f"{where}: delta must be numeric (the push on the -1..1 value)")
	elif plain(delta) and not -2 <= delta <= 2:
		faults.append(f"{where}: delta {delta} is larger than the whole bar")


def action_cost_faults(action: Dict[str, Any], where: str, resources: set, faults: List[str]) -> None:
	cost = action.get("cost", {})
	if not isinstance(cost, dict):
		faults.append(f"{where}: cost must map resources to amounts")
		return
	for resource, amount in cost.items():
		if resource not in resources:
			faults.append(f"{where}: cost names '{resource}', which is not a resource of the design")
		if not common.numeric(amount):
			faults.append(f"{where}: cost for '{resource}' must be numeric")
		elif plain(amount) and amount < 0:
			faults.append(f"{where}: cost for '{resource}' is negative ({amount})")


def action_cooldown_faults(action: Dict[str, Any], where: str, faults: List[str]) -> None:
	cooldown = action.get("cooldown")
	if cooldown is None:
		return
	if not common.numeric(cooldown):
		faults.append(f"{where}: cooldown must be numeric (days)")
	elif plain(cooldown) and cooldown < 0:
		faults.append(f"{where}: cooldown is negative ({cooldown})")


def action_faults(section: Dict[str, Any], extra: Dict[str, Any], resources: set, faults: List[str]) -> None:
	actions = section.get("actions")
	if not isinstance(actions, list) or not actions:
		faults.append("balance_of_power.actions must list the actions")
		actions = []
	common.ids(actions, "balance_of_power.actions", faults)
	for index, action in enumerate(actions):
		where = f"balance_of_power.actions[{index}]"
		if not isinstance(action, dict):
			continue
		if not named(action):
			faults.append(f"{where}: needs a name")
		if not named(action, "description"):
			faults.append(f"{where}: needs a description")
		action_delta_faults(action, where, faults)
		action_cost_faults(action, where, resources, faults)
		action_cooldown_faults(action, where, faults)
		common.condition(action.get("available"), f"{where}.available", faults, extra, resources)
		bop_conditions(action.get("available"), f"{where}.available", faults)
		common.effects(action.get("effects"), f"{where}.effects", faults, resources)


def validate(design: Dict[str, Any], section: Dict[str, Any]) -> List[str]:
	faults: List[str] = []
	resources = common.resource_ids(design)
	header_faults(section, faults)
	range_ids = range_faults(section.get("ranges"), resources, faults)
	extra = {"range": range_ids, "bop": None}
	source_faults(section, extra, resources, faults)
	action_faults(section, extra, resources, faults)
	return faults
