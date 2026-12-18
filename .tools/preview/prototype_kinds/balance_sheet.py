"""Checks of a balance sheet draft: sections of income and expense rows, totals, warnings and a projection.

A row or total value is a number, "$number", "@resource", or a formula over numbers, resources and other rows:
`$rite_gain * $use / 100 * #period / $cooldown`. `#row_id` names another row or total, and `#period` is the
number of days in the sheet's period. A formula may start with "=" or not. The generic check of prototype.py
reads every string that starts with "=" and does not know `#`, so write a formula that names a row without "=".
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Set

from . import common

PERIODS = ("day", "week", "month")
ROW_KINDS = ("income", "expense", "stat")
LEVELS = ("warn", "bad")
RESERVED = ("period",)
TOKEN = re.compile(r"\s*([0-9]*\.?[0-9]+|\$[a-z0-9_]+|@[a-z0-9_]+|#[a-z0-9_]+|min|max|clamp|round|[-+*/(),])")
REF = re.compile(r"([$@#])([a-z0-9_]+)")


def formula_text(value: Any) -> str:
	text = value.strip()
	return text[1:].strip() if text.startswith("=") else text


def is_formula(value: Any) -> bool:
	if isinstance(value, bool):
		return False
	if isinstance(value, (int, float)):
		return True
	return isinstance(value, str) and bool(formula_text(value))


def row_refs(value: Any) -> Set[str]:
	"""The ids a formula names with `#`."""
	if not isinstance(value, str):
		return set()
	return {name for sigil, name in REF.findall(formula_text(value)) if sigil == "#"}


def check_formula(value: Any, where: str, faults: List[str], numbers: Set[str], resources: Set[str], names: Set[str]) -> None:
	if not is_formula(value):
		faults.append(f"{where}: needs a value (a number, a $number, an @resource or a formula)")
		return
	if not isinstance(value, str):
		return
	body = formula_text(value)
	position = 0
	while position < len(body):
		if body[position:].strip() == "":
			break
		match = TOKEN.match(body, position)
		if not match:
			faults.append(f"{where}: formula '{value}' has an unknown part at '{body[position:].strip()[:20]}'")
			return
		position = match.end()
	if body.count("(") != body.count(")"):
		faults.append(f"{where}: formula '{value}' has unbalanced brackets")
	for sigil, name in REF.findall(body):
		if sigil == "$" and name not in numbers:
			faults.append(f"{where}: ${name} is not a number of the design")
		elif sigil == "@" and name not in resources:
			faults.append(f"{where}: @{name} is not a resource of the design")
		elif sigil == "#" and name not in names and name not in RESERVED:
			faults.append(f"{where}: #{name} is not a row or a total of the sheet (unknown row in the formula)")


def find_cycle(graph: Dict[str, Set[str]]) -> List[str]:
	"""The first cycle of the row graph as a list of ids that starts and ends on the same id, or []."""
	state: Dict[str, int] = {}
	path: List[str] = []

	def visit(node: str) -> List[str]:
		state[node] = 1
		path.append(node)
		for nxt in sorted(graph.get(node, ())):
			if nxt not in graph:
				continue
			if state.get(nxt) == 1:
				return path[path.index(nxt):] + [nxt]
			if state.get(nxt) is None:
				found = visit(nxt)
				if found:
					return found
		path.pop()
		state[node] = 2
		return []

	for node in sorted(graph):
		if state.get(node) is None:
			found = visit(node)
			if found:
				return found
	return []


def numeric_values(cond: Any, where: str, faults: List[str]) -> None:
	"""Every row or total condition needs an operator from the list and a numeric value, also inside all/any/not."""
	if isinstance(cond, list):
		for index, item in enumerate(cond):
			numeric_values(item, f"{where}[{index}]", faults)
	elif isinstance(cond, dict):
		if "row" in cond or "total" in cond:
			if not common.numeric(cond.get("value")):
				faults.append(f"{where}: a row or total condition needs a numeric value")
			if cond.get("op", ">=") not in common.OPS:
				faults.append(f"{where}: op must be one of {' '.join(common.OPS)}")
		for key in ("all", "any"):
			if isinstance(cond.get(key), list):
				numeric_values(cond[key], f"{where}.{key}", faults)
		if "not" in cond:
			numeric_values(cond["not"], f"{where}.not", faults)


def check_decisions(items: Any, faults: List[str], numbers: Set[str], resources: Set[str]) -> Set[str]:
	"""Decisions the clock takes on their cooldown: `cooldown` days, `use` (0 to 1), what it `pays` and `gives`, and an optional `while` rule.

	The clock takes a decision on the day it is ready and only when every cost is in store. A row with a `decision` id is
	the decision's average over the period, for the table, and does not move the store itself."""
	if items is None:
		return set()
	if not isinstance(items, list):
		faults.append("balance_sheet.decisions must be a list")
		return set()
	names = common.ids([d for d in items if isinstance(d, dict)], "balance_sheet.decisions", faults)
	for index, item in enumerate(items):
		where = f"balance_sheet.decisions[{index}]"
		if not isinstance(item, dict):
			faults.append(f"{where}: must be an object")
			continue
		if not isinstance(item.get("label"), str) or not item["label"].strip():
			faults.append(f"{where}: needs a label")
		for key in ("cooldown", "use"):
			check_formula(item.get(key), f"{where}.{key}", faults, numbers, resources, set())
		for key in ("pays", "gives"):
			amounts = item.get(key, {})
			if not isinstance(amounts, dict):
				faults.append(f"{where}.{key}: must map a resource to an amount")
				continue
			for resource, amount in amounts.items():
				if resource not in resources:
					faults.append(f"{where}.{key}: resource '{resource}' is not a resource of the design")
				check_formula(amount, f"{where}.{key}.{resource}", faults, numbers, resources, set())
		if not item.get("pays") and not item.get("gives"):
			faults.append(f"{where}: needs pays or gives")
		if "while" in item:
			common.condition(item["while"], f"{where}.while", faults, {}, resources)
	return names


def label_missing(item: Dict[str, Any]) -> bool:
	return not isinstance(item.get("label"), str) or not item["label"].strip()


def collect_rows(sections: List[Any], faults: List[str]) -> List[Dict[str, Any]]:
	rows: List[Dict[str, Any]] = []
	for s_index, sec in enumerate(sections):
		where = f"balance_sheet.sections[{s_index}]"
		if not isinstance(sec, dict):
			faults.append(f"{where}: must be an object")
			continue
		if not isinstance(sec.get("name"), str) or not sec["name"].strip():
			faults.append(f"{where}: needs a name")
		items = sec.get("rows")
		if not isinstance(items, list) or not items:
			faults.append(f"{where}: needs rows")
			continue
		rows.extend(row for row in items if isinstance(row, dict))
	return rows


def row_extras(row: Dict[str, Any], where: str, faults: List[str], decision_ids: Set[str], resources: Set[str]) -> None:
	"""The decision, tooltip and resource of a row."""
	if "decision" in row:
		if row["decision"] not in decision_ids:
			faults.append(f"{where}: decision '{row['decision']}' is not a decision of balance_sheet.decisions")
		elif row.get("kind") == "stat":
			faults.append(f"{where}: a stat row has no decision")
	if "tooltip" in row and not isinstance(row["tooltip"], str):
		faults.append(f"{where}: tooltip must be text")
	resource = row.get("resource")
	if resource is None:
		return
	if resource not in resources:
		faults.append(f"{where}: resource '{resource}' is not a resource of the design")
	elif row.get("kind") == "stat":
		faults.append(f"{where}: a stat row does not feed a resource (use income or expense)")


def check_row(row: Dict[str, Any], where: str, faults: List[str], numbers: Set[str], resources: Set[str], names: Set[str], decision_ids: Set[str]) -> None:
	if label_missing(row):
		faults.append(f"{where}: needs a label")
	if row.get("kind") not in ROW_KINDS:
		faults.append(f"{where}: kind must be one of {', '.join(ROW_KINDS)}")
	check_formula(row.get("value"), f"{where}.value", faults, numbers, resources, names)
	row_extras(row, where, faults, decision_ids, resources)


def row_faults(sections: List[Any], faults: List[str], graph: Dict[str, Set[str]], numbers: Set[str], resources: Set[str], names: Set[str], decision_ids: Set[str]) -> None:
	for s_index, sec in enumerate(sections):
		if not isinstance(sec, dict) or not isinstance(sec.get("rows"), list):
			continue
		for index, row in enumerate(sec["rows"]):
			where = f"balance_sheet.sections[{s_index}].rows[{index}]"
			if not isinstance(row, dict):
				faults.append(f"{where}: must be an object")
				continue
			check_row(row, where, faults, numbers, resources, names, decision_ids)
			if isinstance(row.get("id"), str):
				graph[row["id"]] = row_refs(row.get("value"))


def total_faults(totals: List[Any], faults: List[str], graph: Dict[str, Set[str]], numbers: Set[str], resources: Set[str], names: Set[str]) -> None:
	for index, total in enumerate(totals):
		where = f"balance_sheet.totals[{index}]"
		if not isinstance(total, dict):
			faults.append(f"{where}: must be an object")
			continue
		if label_missing(total):
			faults.append(f"{where}: needs a label")
		check_formula(total.get("value"), f"{where}.value", faults, numbers, resources, names)
		if isinstance(total.get("id"), str):
			graph[total["id"]] = row_refs(total.get("value"))


def warning_faults(section: Dict[str, Any], faults: List[str], extra: Dict[str, Any], resources: Set[str]) -> None:
	warnings = section.get("warnings") or []
	if not isinstance(warnings, list):
		faults.append("balance_sheet.warnings must be a list")
		warnings = []
	for index, warning in enumerate(warnings):
		where = f"balance_sheet.warnings[{index}]"
		if not isinstance(warning, dict):
			faults.append(f"{where}: must be an object")
			continue
		if not isinstance(warning.get("text"), str) or not warning["text"].strip():
			faults.append(f"{where}: needs text")
		if warning.get("level", "warn") not in LEVELS:
			faults.append(f"{where}: level must be one of {', '.join(LEVELS)}")
		if "when" not in warning:
			faults.append(f"{where}: needs a when condition")
			continue
		common.condition(warning["when"], f"{where}.when", faults, extra, resources)
		numeric_values(warning["when"], f"{where}.when", faults)


def projection_faults(projection: Any, faults: List[str], resources: Set[str]) -> None:
	if projection is None:
		return
	where = "balance_sheet.projection"
	if not isinstance(projection, dict):
		faults.append(f"{where}: must be an object")
		return
	if projection.get("resource") not in resources:
		faults.append(f"{where}: resource '{projection.get('resource')}' is not a resource of the design")
	weeks = projection.get("weeks")
	if not isinstance(weeks, int) or isinstance(weeks, bool) or not 1 <= weeks <= 260:
		faults.append(f"{where}: weeks must be a whole number from 1 to 260")
	if "label" in projection and not isinstance(projection["label"], str):
		faults.append(f"{where}: label must be text")


def season_faults(season: Any, faults: List[str], numbers: Set[str], resources: Set[str]) -> None:
	"""An optional gauge that follows the calendar: a resource that reads `closure` in the closed months and 0 in the others."""
	if season is None:
		return
	where = "balance_sheet.season"
	if not isinstance(season, dict):
		faults.append(f"{where}: must be an object")
		return
	if season.get("resource") not in resources:
		faults.append(f"{where}: resource '{season.get('resource')}' is not a resource of the design")
	months = season.get("closed_months")
	if not isinstance(months, list) or not months or not all(isinstance(m, int) and not isinstance(m, bool) and 1 <= m <= 12 for m in months):
		faults.append(f"{where}: closed_months must list month numbers from 1 to 12")
	check_formula(season.get("closure"), f"{where}.closure", faults, numbers, resources, set())
	if "label" in season and not isinstance(season["label"], str):
		faults.append(f"{where}: label must be text")


def validate(design: Dict[str, Any], section: Dict[str, Any]) -> List[str]:
	faults: List[str] = []
	if section.get("period") not in PERIODS:
		faults.append(f"balance_sheet.period must be one of {', '.join(PERIODS)}")
	sections = section.get("sections")
	if not isinstance(sections, list) or not sections:
		return faults + ["balance_sheet.sections must list the sections of rows"]
	resources = common.resource_ids(design)
	numbers = {n.get("id") for n in design.get("numbers") or [] if isinstance(n, dict)}
	common.ids(sections, "balance_sheet.sections", faults)
	decision_ids = check_decisions(section.get("decisions"), faults, numbers, resources)
	rows = collect_rows(sections, faults)
	totals = section.get("totals") or []
	if not isinstance(totals, list):
		faults.append("balance_sheet.totals must be a list")
		totals = []
	all_items = rows + [t for t in totals if isinstance(t, dict)]
	names = common.ids(all_items, "balance_sheet rows and totals", faults)
	for name in names & set(RESERVED):
		faults.append(f"balance_sheet: '{name}' is reserved ('#period' is the days in the period)")
	row_ids = {r.get("id") for r in rows if isinstance(r.get("id"), str)}
	total_ids = {t.get("id") for t in totals if isinstance(t, dict) and isinstance(t.get("id"), str)}
	graph: Dict[str, Set[str]] = {}
	row_faults(sections, faults, graph, numbers, resources, names, decision_ids)
	total_faults(totals, faults, graph, numbers, resources, names)
	cycle = find_cycle(graph)
	if cycle:
		faults.append(f"balance_sheet: rows form a cycle ({' -> '.join(cycle)}), a row cannot depend on itself")
	warning_faults(section, faults, {"row": row_ids, "total": total_ids}, resources)
	projection_faults(section.get("projection"), faults, resources)
	season_faults(section.get("season"), faults, numbers, resources)
	return faults
