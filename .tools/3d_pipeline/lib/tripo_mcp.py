"""Tripo Studio MCP: the calls a job's Tripo steps need, their reference prices, and where the client is set up.

Tripo Studio MCP is Tripo's own hosted MCP server (`config/tripo_mcp.json`). The agent calls its tools itself. This module only
writes the plan of calls from the job and its preset (`tripo/mcp_plan.py`), so a small model never has to work out a setting, a key
or a price on its own:

- Each step keeps the preset's order (`tripo_steps`). A step the MCP cannot do (the 3D-ready picture) says so and names its fallback.
- Each paid call gets a stable idempotency key from the job, the step and the attempt, so a timed-out call is looked up by its key and
  never pressed twice.
- Each call carries its reference price from Tripo's own credit rules. There is no balance tool on the MCP, so the plan adds the prices
  up and stops at the job's credit budget before the step that would pass it.
- Preset clips cost a retarget each on the MCP (free on the website), so the plan shortlists the preset's first candidate per role,
  without clips another unit of the mod holds and without the clips that never fit (`config/tripo_presets.json`).

`configured_clients` reads the client configuration files named in the config, read-only, and reports which hold an entry for the
server's address. It never reads or prints anything else from them. A configured entry is not a connection: the agent confirms the
connection by finding the server's tools in its own tool list and making one free read-only call.
"""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

CONFIG_FILE = Path(__file__).resolve().parents[1] / "config" / "tripo_mcp.json"
# A finished task gives model ids, and tripo_get_model_asset only a preview picture: the file comes from an export (live MCP, December 2026)
EXPORT_FIRST = ('export it first (free): tripo_export_model {"source_model_id": "<model_id of the finished step>", "format": "glb", '
                '"idempotency_key": "<this step\'s key>-export"}')
ROLES = ("idle", "move", "attack", "defend", "retreat", "death")
# The most bytes read from one client configuration file when looking for the server's address.
MAX_CONFIG_BYTES = 64 * 1024 * 1024
# The tools that start a task. Each call of one carries an idempotency key, so a timed-out call is looked up, never repeated.
WRITE_TOOLS = ("tripo_image_to_model", "tripo_multiview_to_model", "tripo_texture_model", "tripo_rig_model", "tripo_retarget_model",
               "tripo_text_to_motion", "tripo_export_model", "tripo_segment_model", "tripo_import_model", "tripo_generate_pbr")


def load(path: Path = CONFIG_FILE) -> Dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def configured_clients(home: Optional[Path] = None, project: Optional[Path] = None, config: Optional[Dict[str, Any]] = None) -> List[str]:
    """The clients whose configuration file holds an entry for the Tripo MCP address. Read-only, only the address is looked for."""

    config = config or load()
    marker = config["server"]["host_marker"].encode("utf-8")
    home = Path(home) if home is not None else Path.home()
    project = Path(project) if project is not None else Path.cwd()
    found: List[str] = []
    for name, client in config["clients"].items():
        for pattern in client.get("config_files", []):
            path = Path(pattern.replace("~", str(home), 1) if pattern.startswith("~") else pattern.replace("<project>", str(project), 1))
            try:
                if path.is_file() and path.stat().st_size <= MAX_CONFIG_BYTES and marker in path.read_bytes():
                    found.append(name)
                    break
            except OSError:
                continue
    return found


def setup_lines(config: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
    """{client: {"label", "setup", "after"}} for the setup page and access_route.py."""

    config = config or load()
    return {name: {key: client[key] for key in ("label", "setup", "after")} for name, client in config["clients"].items()}


def idempotency_key(slug: str, step: str, attempt: int = 1, index: Optional[int] = None) -> str:
    """A stable key per job, step and attempt (and candidate). The same inputs always give the same key."""

    clean = re.sub(r"[^A-Za-z0-9_-]+", "-", slug).strip("-") or "job"
    tail = f"-{index}" if index is not None else ""
    return f"hoi4kit-{clean}-{step}-a{int(attempt)}{tail}"[:128]


def price(config: Dict[str, Any], name: Optional[str]) -> int:
    if not name:
        return 0
    return int(config["prices"][name]["credits"])


def _clip_names(entries: Iterable[str]) -> List[str]:
    """The library clip names in a preset's candidate list: plain names and names in backticks. Sentences are skipped."""

    names: List[str] = []
    for entry in entries:
        found = re.findall(r"`([^`]+)`", entry) or ([entry] if " " not in entry.strip() else [])
        names += [name.strip() for name in found if name.strip()]
    return names


def shortlist(clips: Dict[str, List[str]], per_role: int = 1, held: Optional[Dict[str, str]] = None,
              never: Optional[List[str]] = None) -> List[Dict[str, str]]:
    """The candidates to retarget: the first `per_role` free clips of each role, without held or never-fitting ones, each clip once."""

    from lib import anim_claims

    held = held or {}
    never = [pattern.lower() for pattern in (never or [])]
    chosen: List[Dict[str, str]] = []
    seen = set()
    for role in ROLES:
        picked = 0
        for name in _clip_names(clips.get(role) or []):
            if picked >= per_role:
                break
            # held names are export names (lib/anim_claims), the candidates are tile names
            if anim_claims.export_name(name) in held or any(pattern in name.lower() for pattern in never):
                continue
            if name not in seen:
                chosen.append({"role": role, "clip": name})
                seen.add(name)
            picked += 1
    return chosen


def preset_motion_id(title: str, config: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """The retarget motion_id of a biped preset from the kit's candidate name, or None when the live list did not hold it. The candidates
    are the website's tile names, and the MCP's preset ids are the names the clips export under (lib/anim_claims.export_name): the
    tile `defeat_02` is the preset `defeat_03`, a fall, while the preset `defeat_02` (the tile `defeat`) slumps and stands again
    (live test, December 2026)."""

    from lib import anim_claims

    table = (config or load()).get("preset_motion_ids") or {}
    name = anim_claims.export_name(title)
    if name not in (table.get("biped_ids") or []):
        return None
    return f"{table.get('prefix', 'preset:biped:')}{name}"


def _fill(arguments: Dict[str, Any], config: Dict[str, Any], polycount: Optional[int]) -> Dict[str, Any]:
    filled = copy.deepcopy(arguments)
    settings = filled.pop("@settings", None)
    if settings:
        filled = {**{k: v for k, v in filled.items() if k in ("image_key", "source_model_id")}, **config["settings"][settings],
                  **{k: v for k, v in filled.items() if k not in ("image_key", "source_model_id")}}
    if filled.get("face_limit") == "@polycount":
        filled["face_limit"] = polycount
    return filled


def fetch_target(step: str, route: str, slug: str, armed: bool) -> Optional[str]:
    """Where `tripo/mcp_fetch.py` saves a step's download, relative to the job folder. The names are the card's."""

    if step == "hd_model":
        return f"inbox/{slug}__model.glb" if route == "kit_rig" else f"provider/mcp/{slug}__model.glb"
    if step == "weapon_model":
        return f"armed/{slug}_weapon__model.glb"
    if step == "smart_mesh":
        return f"provider/mcp/{slug}__variant_<n>.glb"
    if step in ("hd_static", "hd_picture", "smart_mesh_texture", "export_model"):
        return f"inbox/{slug}__model.glb"
    if step == "export_rigged":
        return f"armed/{slug}__body.glb" if armed else f"inbox/{slug}__rigged.glb"
    return None


def build_plan(slug: str, spec: Dict[str, Any], preset: Dict[str, Any], *, attempt: int = 1, per_role: Optional[int] = None,
               held: Optional[Dict[str, str]] = None, never: Optional[List[str]] = None, polycount: Optional[int] = None,
               config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The ordered MCP calls for one job, with keys, reference prices, the running total and the stop at the budget."""

    config = config or load()
    armed = bool((spec.get("tripo") or {}).get("weapon"))
    route = preset["route"]
    per_role = config.get("candidates_per_role", 1) if per_role is None else per_role
    steps = [step for step in preset["tripo_steps"] if armed or step not in ("weapon_picture", "weapon_model")]
    for after, extra in config.get("insert_after", {}).items():
        if after in steps:
            steps.insert(steps.index(after) + 1, extra)
    budget = int(spec.get("credit_budget") or preset.get("cap") or 0)
    candidates = shortlist(preset.get("clips") or {}, per_role, held, never) if "preset_clips" in steps else []
    plan_steps: List[Dict[str, Any]] = []
    total = 0
    stop_before: Optional[str] = None
    for step in steps:
        entry = config["steps"][step]
        item: Dict[str, Any] = {"step": step, "mcp": entry.get("mcp", True)}
        if not item["mcp"]:
            item["fallback"] = entry["fallback"]
            plan_steps.append(item)
            continue
        calls: List[Dict[str, Any]] = []
        # Two paid calls of one step (texture then PBR, a made motion then its retarget) must not share a key: a lookup by the
        # second call's key would find the first call's task.
        writes = [call["tool"] for call in entry["calls"] if call["tool"] in WRITE_TOOLS]
        for call in entry["calls"]:
            repeat = candidates if call.get("per_candidate") else [None]
            for index, candidate in enumerate(repeat, start=1):
                credits = price(config, call.get("price"))
                made = {"tool": call["tool"], "credits": credits}
                if call.get("arguments") is not None:
                    made["arguments"] = _fill(call["arguments"], config, polycount)
                if call["tool"] in WRITE_TOOLS:
                    keyed = step if len(writes) < 2 else f"{step}-{call['tool'].removeprefix('tripo_')}"
                    made["arguments"]["idempotency_key"] = idempotency_key(slug, keyed, attempt, index if candidate else None)
                if candidate:
                    made["candidate"] = candidate
                    motion_id = preset_motion_id(candidate["clip"], config)
                    made["arguments"]["motion_id"] = motion_id or f"<look up: motion_id of the preset titled {candidate['clip']}>"
                if call.get("note"):
                    made["note"] = call["note"]
                total += credits
                made["total"] = total
                if budget and total > budget and stop_before is None:
                    stop_before = f"{step} ({call['tool']})"
                calls.append(made)
        item["calls"] = calls
        target = fetch_target(step, route, slug, armed)
        if target and any(call.get("fetch") for call in entry["calls"]):
            item["fetch_to"] = target
        if entry.get("after") and target:
            from lib import anim_claims

            # The death falls, so tripo/mcp_in_place.py judges it against the wider death limit.
            deaths = [anim_claims.export_name(c["clip"]) for c in candidates if c.get("role") == "death"]
            item["then"] = entry["after"].replace("<the saved rigged GLB>", f"<job folder>/{target}") + "".join(
                f' --death "{clip}"' for clip in deaths)
        plan_steps.append(item)
    website = preset.get("expected_credits", [0])[0]
    return {
        "slug": slug,
        "preset": preset.get("name"),
        "route": route,
        "attempt": attempt,
        "budget": budget,
        "total": total,
        "website_total": website,
        "candidates": candidates,
        "stop_before": stop_before,
        "made_clip": {"credits": price(config, "text_to_motion") + price(config, "preset_clip"),
                      "when": (preset.get("paid_clip") or {}).get("when") or "only if the attack check finds no free candidate (card step 6)"}
        if route == "tripo_rig" else None,
        "verified_live": bool(config.get("verified_live")),
        "rules": config["rules"],
        "steps": plan_steps,
    }


def render(plan: Dict[str, Any]) -> str:
    """The plan as numbered lines a small model follows in order."""

    lines = [f"Tripo MCP plan for {plan['slug']} (preset {plan['preset']}, route {plan['route']}, attempt {plan['attempt']})"]
    if not plan["verified_live"]:
        lines.append("The arguments come from Tripo's published skill. Read each tool's input schema first: where it differs, the schema wins.")
    lines.append("Rules:")
    lines += [f"- {rule}" for rule in plan["rules"]]
    number = 0
    for item in plan["steps"]:
        number += 1
        if not item["mcp"]:
            lines.append(f"{number}. {item['step']}: not on the MCP. {item['fallback']}")
            continue
        lines.append(f"{number}. {item['step']}:")
        for call in item["calls"]:
            tail = f" ({call['credits']} credits, {call['total']} so far)" if call["credits"] else ""
            label = f" [{call['candidate']['role']}: {call['candidate']['clip']}]" if call.get("candidate") else ""
            arguments = f" {json.dumps(call['arguments'], ensure_ascii=False)}" if "arguments" in call else ""
            lines.append(f"   - {call['tool']}{label}{arguments}{tail}")
            if call.get("note"):
                lines.append(f"     {call['note']}")
        if item.get("fetch_to"):
            if not any(call["tool"] == "tripo_export_model" for call in item["calls"]):
                lines.append(f"   - {EXPORT_FIRST}")
            lines.append(f"   - save the result: read task.export_id with tripo_get_model_export and pass its download_url to "
                         f"py -3.13 -B .tools/3d_pipeline/tripo/mcp_fetch.py <job folder>/{item['fetch_to']} (the link on standard input)")
        if item.get("then"):
            lines.append(f"   - then: {item['then']}")
    lines.append(f"Reference total {plan['total']} credits on the MCP. The same steps on the website: {plan['website_total']} "
                 "(its preset clips are free). Show both to the user before the first paid call.")
    measured = load().get("measured_charge") or {}
    if measured.get("share_of_reference"):
        share = float(measured["share_of_reference"])
        lines.append(f"Measured on {measured.get('date')}: the MCP charged about {round(share * 100)} % of the reference prices, so about "
                     f"{round(plan['total'] * share)} credits for this plan. Compare the ledger with Usage History once after the unit.")
    if plan.get("made_clip"):
        lines.append(f"A made clip adds {plan['made_clip']['credits']} credits, {plan['made_clip']['when']}.")
    if plan["stop_before"]:
        lines.append(f"STOP: the budget of {plan['budget']} credits does not cover {plan['stop_before']}. Ask the user for a larger budget "
                     "or fewer candidates (--candidates 0 lists none), or use the website route.")
    return "\n".join(lines)


def reference_credits(step: str, config: Optional[Dict[str, Any]] = None, tool: Optional[str] = None) -> int:
    """The reference price of one finished paid call of a step, for the ledger row `mcp_plan.py record` writes. A step of
    two paid calls is priced by the call's tool: the texture step's PBR call costs the PBR price, not the texture's."""

    config = config or load()
    by_tool = {"tripo_generate_pbr": "pbr", "tripo_retarget_model": "preset_clip"}
    if tool in by_tool:
        return price(config, by_tool[tool])
    names = {"hd_model": "hd_model", "weapon_model": "hd_model", "smart_mesh": "smart_mesh", "hd_static": "hd_static", "hd_picture": "hd_picture", "multiview_images": "multiview_images", "smart_mesh_texture": "smart_mesh_texture",
             "auto_rig": "auto_rig", "preset_clips": "preset_clip", "made_clip": "text_to_motion", "retarget": "preset_clip",
             "segment": "segment"}
    return price(config, names.get(step))


def environment_choice(environ: Optional[Dict[str, str]] = None) -> Optional[str]:
    """HOI4_TRIPO_MCP set by the agent or the user: connected, missing, or None when unset."""

    value = (environ if environ is not None else os.environ).get("HOI4_TRIPO_MCP", "").strip().lower()
    return value if value in ("connected", "missing") else None
