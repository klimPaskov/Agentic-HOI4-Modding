"""Checks of a focus tree draft."""

from __future__ import annotations

from typing import Any, Dict, List

from . import common


def find_focus(focuses: List[Any], focus_id: Any) -> Dict[str, Any]:
	return next(f for f in focuses if isinstance(f, dict) and f.get("id") == focus_id)


def place_faults(focus: Dict[str, Any], where: str, places: Dict[Any, Any], faults: List[str]) -> None:
	if "x" in focus or "y" in focus:
		faults.append(f"{where}: has x or y. Positions come only from focus_tree.agent_tools.layout, which HOI4 Agent Tools made")
		return
	x, y = focus.get("_x"), focus.get("_y")
	if not isinstance(x, int) or not isinstance(y, int) or isinstance(x, bool) or isinstance(y, bool) or y < 0:
		return
	if (x, y) in places:
		faults.append(f"{where}: Agent Tools put it on the same place as {places[(x, y)]}")
	else:
		places[(x, y)] = focus.get("id")


LAYOUT_HELP = ("lay the draft out with HOI4 Agent Tools (hoi4.focus_rewrite with auto positions, then hoi4.focus_inspect) "
	"and copy plans[0] into focus_tree.agent_tools.plan and layouts[0].layout into focus_tree.agent_tools.layout")


def plan_faults(design: Dict[str, Any], plan: Dict[str, Any], drafted: Dict[Any, Any]) -> List[str]:
	"""What the plan says about each focus must be what the design says: the export hands the plan to hoi4.focus_rewrite as it is."""
	faults: List[str] = []
	numbers = {n["id"]: n["value"] for n in design.get("numbers") or [] if isinstance(n, dict) and "id" in n and "value" in n}
	resources = {r["id"]: r.get("start", 0) for r in design.get("resources") or [] if isinstance(r, dict) and "id" in r}
	for plan_focus in plan["focuses"]:
		if not isinstance(plan_focus, dict) or plan_focus.get("id") not in drafted:
			continue
		fid, focus = plan_focus["id"], drafted[plan_focus["id"]]
		days = common.evaluate(focus.get("days"), numbers, resources)
		cost = plan_focus.get("cost")
		if days is not None:
			# A focus costs one unit per week: 70 days is a cost of 10.
			if not isinstance(cost, (int, float)) or isinstance(cost, bool) or abs(cost - days / 7) > 0.01:
				faults.append(f"focus '{fid}': the Agent Tools plan has cost {cost}, the design takes {days:g} days, so its cost is {days / 7:g}. Set the plan's cost to days / 7")
		icon = focus.get("icon")
		if isinstance(icon, str) and icon:
			sprites = [i.get("sprite") for i in plan_focus.get("icons") or [] if isinstance(i, dict)]
			if icon not in sprites:
				faults.append(f"focus '{fid}': the Agent Tools plan has icon {sprites or 'none'}, the design says {icon}. Set the plan's icon to the design's")
	palettes = plan.get("continuousFocusPaletteIds") or []
	wanted = [p for p in (design.get("focus_tree") or {}).get("continuous_palette_ids") or [] if isinstance(p, str)]
	if sorted(palettes) != sorted(wanted):
		faults.append(f"focus_tree.agent_tools.plan.continuousFocusPaletteIds is {palettes}, the design names {wanted} (focus_tree.continuous_palette_ids). The base game's palette is not the mod's: empty it, hoi4.focus_rewrite accepts an empty list")
	continuous = plan.get("continuousFocusIds")
	if continuous:
		faults.append(f"focus_tree.agent_tools.plan.continuousFocusIds lists {len(continuous)} continuous focuses ({', '.join(str(c) for c in continuous[:3])}...) that are not the draft's own: empty it, the draft has none")
	return faults


def agent_tools_faults(design: Dict[str, Any], section: Dict[str, Any], focuses: List[Any]) -> List[str]:
	"""The draft's places come from Agent Tools, the one layout logic. Its tree must be the plan Agent Tools laid out."""
	tools = section.get("agent_tools")
	if not isinstance(tools, dict):
		return [f"focus_tree.agent_tools is missing: {LAYOUT_HELP}"]
	plan, layout = tools.get("plan"), tools.get("layout")
	if not isinstance(plan, dict) or not isinstance(plan.get("focuses"), list):
		return [f"focus_tree.agent_tools.plan is missing or has no focuses: {LAYOUT_HELP}"]
	if not isinstance(layout, dict) or not isinstance(layout.get("nodes"), list):
		return [f"focus_tree.agent_tools.layout is missing or has no nodes: {LAYOUT_HELP}"]
	faults: List[str] = []
	nodes = {n.get("id"): n for n in layout["nodes"] if isinstance(n, dict)}
	planned = {f.get("id"): f for f in plan["focuses"] if isinstance(f, dict)}
	drafted = {f.get("id"): f for f in focuses if isinstance(f, dict)}
	for name, other in (("agent_tools.plan", planned), ("agent_tools.layout", nodes)):
		for fid in sorted(set(drafted) - set(other), key=str):
			faults.append(f"focus '{fid}' is not in focus_tree.{name}: lay the tree out again after adding it")
		for fid in sorted(set(other) - set(drafted), key=str):
			faults.append(f"focus_tree.{name} has '{fid}', which the draft does not: lay the tree out again after removing it")
	for fid, focus in drafted.items():
		node, plan_focus = nodes.get(fid), planned.get(fid)
		if node is not None:
			focus["_x"], focus["_y"] = node.get("x"), node.get("y")
		if plan_focus is None:
			continue
		groups = plan_focus.get("prerequisites", {}).get("groups") or []
		plan_pre = sorted(sorted(g.get("focusIds") or []) for g in groups)
		draft_pre = sorted(sorted(g) for g in focus.get("prerequisites") or [] if isinstance(g, list))
		if plan_pre != draft_pre:
			faults.append(f"focus '{fid}': prerequisites differ from the Agent Tools plan. Change the plan and lay it out again")
		if sorted(plan_focus.get("mutuallyExclusive") or []) != sorted(focus.get("mutually_exclusive") or []):
			faults.append(f"focus '{fid}': mutually exclusive focuses differ from the Agent Tools plan. Change the plan and lay it out again")
	return faults + plan_faults(design, plan, drafted)


def prerequisite_faults(focus: Dict[str, Any], where: str, focuses: List[Any], focus_ids: set, faults: List[str]) -> None:
	y = focus.get("_y")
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
				if isinstance(parent.get("_y"), int) and parent["_y"] >= y:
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
	focuses = [dict(f) if isinstance(f, dict) else f for f in focuses]
	faults += agent_tools_faults(design, section, focuses)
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
