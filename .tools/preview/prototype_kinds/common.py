"""Checks shared by the prototype kinds: ids, numeric fields, conditions and effects."""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Set

ID = re.compile(r"^[a-z0-9_]+$")
OPS = (">", ">=", "<", "<=", "=", "!=")
# Condition keys every kind understands, and the extra keys a kind adds (focus, decision, mission, tech, range).
GENERIC_CONDITIONS = ("all", "any", "not", "flag", "resource", "number", "expr", "day", "text")
EFFECT_KEYS = ("add", "set_flag", "clr_flag", "modifier", "remove_modifier", "text")


def numeric(value: Any) -> bool:
	"""A numeric field: a number, "$number", "@resource" or an expression "= ..."."""
	if isinstance(value, bool):
		return False
	if isinstance(value, (int, float)):
		return True
	return isinstance(value, str) and (value.startswith("=") or bool(re.fullmatch(r"[$@][a-z0-9_]+", value)))


def ids(items: Iterable[Any], where: str, faults: List[str]) -> Set[str]:
	seen: Set[str] = set()
	for index, item in enumerate(items):
		item_id = item.get("id") if isinstance(item, dict) else None
		if not isinstance(item_id, str) or not ID.match(item_id):
			faults.append(f"{where}[{index}]: id must be lower case letters, digits and underscores")
			continue
		if item_id in seen:
			faults.append(f"{where}[{index}]: id '{item_id}' is used twice")
		seen.add(item_id)
	return seen


def condition(cond: Any, where: str, faults: List[str], extra: Dict[str, Optional[Set[str]]], resources: Set[str]) -> None:
	"""`extra` maps a kind's own condition keys to the ids they may name (None: any string)."""
	if cond is None:
		return
	if isinstance(cond, list):
		for index, item in enumerate(cond):
			condition(item, f"{where}[{index}]", faults, extra, resources)
		return
	if not isinstance(cond, dict) or not cond:
		faults.append(f"{where}: a condition must be an object")
		return
	keys = [k for k in cond if k in GENERIC_CONDITIONS or k in extra]
	if not keys:
		faults.append(f"{where}: unknown condition {sorted(cond)} (use one of {', '.join(GENERIC_CONDITIONS + tuple(extra))})")
		return
	if "all" in cond or "any" in cond:
		inner = cond.get("all", cond.get("any"))
		if not isinstance(inner, list):
			faults.append(f"{where}: all/any takes a list")
		else:
			condition(inner, where, faults, extra, resources)
	if "not" in cond:
		condition(cond["not"], f"{where}.not", faults, extra, resources)
	if "resource" in cond and cond["resource"] not in resources:
		faults.append(f"{where}: resource '{cond['resource']}' is not a resource of the design")
	if "op" in cond and cond["op"] not in OPS:
		faults.append(f"{where}: op must be one of {' '.join(OPS)}")
	if any(k in cond for k in ("resource", "number", "expr")) and not numeric(cond.get("value")):
		faults.append(f"{where}: needs a numeric value")
	for key, allowed in extra.items():
		if key in cond and allowed is not None and cond[key] not in allowed:
			faults.append(f"{where}: {key} '{cond[key]}' does not exist in the design")


def effects(items: Any, where: str, faults: List[str], resources: Set[str], extra_keys: Iterable[str] = ()) -> None:
	if items is None:
		return
	if not isinstance(items, list):
		faults.append(f"{where}: effects must be a list")
		return
	allowed = set(EFFECT_KEYS) | set(extra_keys)
	for index, effect in enumerate(items):
		here = f"{where}[{index}]"
		if not isinstance(effect, dict) or not effect or not set(effect) <= allowed:
			faults.append(f"{here}: an effect has keys from {', '.join(sorted(allowed))}")
			continue
		for resource, amount in (effect.get("add") or {}).items():
			if resource not in resources:
				faults.append(f"{here}: add names '{resource}', which is not a resource of the design")
			if not numeric(amount):
				faults.append(f"{here}: add amount for '{resource}' must be numeric")
		modifier = effect.get("modifier")
		if modifier is not None:
			if not isinstance(modifier, dict) or not isinstance(modifier.get("name"), str):
				faults.append(f"{here}: a modifier needs a name")
			else:
				for resource, amount in (modifier.get("per_day") or {}).items():
					if resource not in resources:
						faults.append(f"{here}: modifier per_day names '{resource}', which is not a resource")
					if not numeric(amount):
						faults.append(f"{here}: modifier per_day for '{resource}' must be numeric")


def resource_ids(design: Dict[str, Any]) -> Set[str]:
	return {r["id"] for r in design.get("resources") or [] if isinstance(r, dict) and isinstance(r.get("id"), str)}
