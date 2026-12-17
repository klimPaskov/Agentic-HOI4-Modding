"""Run a set of 3D units from one manifest, sheet the set on one page and check it as a whole. No Blender of its own.

    py -3.13 -B .tools/3d_pipeline/tripo/batch_run.py <manifest.json> [--check-only] [--out DIR] [--gate "<prefix>"]

The manifest is a JSON list of units (or `{"units": [...]}`). Each unit has a `name` and a `unit_type`, and either

- a run (`jobs_config`, `rigged`, `run`, and as in `unit_run.py` the optional `weapon_bone`, `body_plan`, `blender`, `reingest`, `again`,
  `only`): the batch starts `unit_run.py` for it, one unit after another, records its exit and its stage, and carries on past a unit that
  fails. Its finished game files are then `<run>/unit_files`, or
- a `folder` of finished game files (`.mesh`, `.anim`, `.dds`): only the set check reads it. `--check-only` skips every run and reads the
  `folder` of each unit, or `<run>/unit_files` when it has a run.

Optional per unit: `mesh` (which mesh in the folder), `entity_scale`, `preview` (a picture for the sheet; else the unit's own review sheet
is found beside its files).

It writes into `--out` (default `.tmp/batch_run`): `batch_summary.json` (every unit's run status, facts and findings), `batch_sheet.png`
(one row per unit) and prints the findings, whose rules (`lib/set_check.py`) are SET-SCALE, SET-PALETTE, SET-FACING and SET-UNIT-FILES.
Exit 0 when every run finished and the set has no error finding, 1 otherwise, 2 for a manifest that cannot be read.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

PIPELINE = Path(__file__).resolve().parents[1]
REPO = PIPELINE.parents[1]
sys.path.insert(0, str(PIPELINE))

from lib import set_check
from lib import set_sheet

UNIT_RUN = PIPELINE / "tripo" / "unit_run.py"
Runner = Callable[[Sequence[str]], int]


def load_manifest(path: Path) -> List[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    units = data["units"] if isinstance(data, dict) else data
    names = [u.get("name") for u in units]
    for unit in units:
        if not unit.get("name") or not unit.get("unit_type"):
            raise ValueError(f"every unit needs a name and a unit_type: {unit}")
    if len(set(names)) != len(names):
        raise ValueError("unit names must be different in one manifest")
    return units


def run_files(unit: dict, base: Path) -> Optional[Path]:
    """Where a unit's finished game files are: its `folder`, else its run's `unit_files`."""

    if unit.get("folder"):
        return _resolve(unit["folder"], base)
    return _resolve(unit["run"], base) / "unit_files" if unit.get("run") else None


def _resolve(value: str, base: Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else (base / path).resolve()


def unit_run_command(unit: dict, base: Path, gate: str = "") -> List[str]:
    command = [sys.executable, "-B", str(UNIT_RUN), unit["name"], "--jobs-config", str(_resolve(unit["jobs_config"], base)),
               "--rigged", str(_resolve(unit["rigged"], base)), "--run", str(_resolve(unit["run"], base)), "--unit-type", unit["unit_type"]]
    for flag, key in (("--weapon-bone", "weapon_bone"), ("--body-plan", "body_plan"), ("--blender", "blender")):
        if unit.get(key):
            command += [flag, str(unit[key])]
    if unit.get("reingest"):
        command.append("--reingest")
    for flag, key in (("--again", "again"), ("--only", "only")):
        if unit.get(key):
            command += [flag, *unit[key]]
    if gate:
        command += ["--gate", gate]
    return command


def run_stage(run: Path) -> str:
    """The last step a run finished, and the next one while it is unfinished (from `run_state.json` and `STATUS.md`)."""

    state_path, status_path = run / "run_state.json", run / "STATUS.md"
    done = list(json.loads(state_path.read_text(encoding="utf-8"))) if state_path.is_file() else []
    status = status_path.read_text(encoding="utf-8") if status_path.is_file() else ""
    text = f"finished through {done[-1]}" if done else "no step finished"
    if "State: finished" in status:
        return "finished"
    if "next step `" in status:
        text += f", next `{status.split('next step `')[1].split('`')[0]}`"
    return text


def _subprocess(command: Sequence[str]) -> int:
    return subprocess.run(list(command), env={**os.environ, "PYTHONUTF8": "1"}).returncode


def run_units(units: Sequence[dict], base: Path, gate: str = "", runner: Runner = _subprocess,
              log: Callable[[str], None] = print) -> Dict[str, dict]:
    """Start `unit_run.py` for each unit with a run, in order, and go on past a failure. Returns each unit's status."""

    status: Dict[str, dict] = {}
    for unit in units:
        name = unit["name"]
        if not (unit.get("run") and unit.get("jobs_config") and unit.get("rigged")):
            status[name] = {"state": "not run", "exit": None, "stage": "no run in the manifest"}
            continue
        log(f"batch: {name} starting")
        try:
            code = runner(unit_run_command(unit, base, gate))
        except Exception as error:  # noqa: BLE001 - a unit that cannot even start must not stop the others
            code = 99
            log(f"batch: {name} could not start: {error}")
        stage = run_stage(_resolve(unit["run"], base))
        status[name] = {"state": "finished" if code == 0 else "failed", "exit": code, "stage": stage}
        log(f"batch: {name} {status[name]['state']} (exit {code}, {stage})")
    return status


def check_units(units: Sequence[dict], base: Path) -> List[set_check.UnitFacts]:
    facts = []
    for unit in units:
        folder = run_files(unit, base)
        if folder is None or not folder.is_dir():
            item = set_check.UnitFacts(unit["name"], unit["unit_type"], kind=set_check.kind_of(unit["unit_type"]))
            item.error = f"no game files folder for the unit ({folder or 'no folder or run in the manifest'})"
        else:
            item = set_check.read_unit(unit["name"], unit["unit_type"], folder, unit.get("mesh", ""), unit.get("entity_scale"))
        item.extra["folder"] = str(folder) if folder else ""
        facts.append(item)
    return facts


def batch(units: Sequence[dict], base: Path, out: Path, check_only: bool = False, gate: str = "", runner: Runner = _subprocess,
          log: Callable[[str], None] = print) -> dict:
    """Run (unless `check_only`), check and sheet a set. Returns the summary that is also written to `batch_summary.json`."""

    status = {u["name"]: {"state": "not run", "exit": None, "stage": "check only"} for u in units} if check_only else run_units(units, base, gate, runner, log)
    facts = check_units(units, base)
    findings = set_check.check_set(facts)
    out.mkdir(parents=True, exist_ok=True)
    previews = {u["name"]: _resolve(u["preview"], base) if u.get("preview") else None for u in units}
    rows = [set_sheet.Row(f, [x for x in findings if x["unit"] == f.name], status[f.name], previews[f.name]) for f in facts]
    set_sheet.write_sheet(rows, out / "batch_sheet.png")
    summary = {"units": [{"facts": f.to_json(), "run": status[f.name], "findings": [x for x in findings if x["unit"] == f.name]} for f in facts],
               "findings": findings, "errors": sum(x["severity"] == "error" for x in findings),
               "run_failures": sum(s["state"] == "failed" for s in status.values()), "sheet": str(out / "batch_sheet.png")}
    (out / "batch_summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8", newline="\n")
    return summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--check-only", action="store_true", help="start no run, only read each unit's finished game files")
    parser.add_argument("--out", type=Path, default=REPO / ".tmp" / "batch_run")
    parser.add_argument("--gate", default=os.environ.get("HOI4_KIT_GATE", ""), help="a command prefix for the heavy steps, passed to unit_run.py")
    args = parser.parse_args(argv)
    try:
        units = load_manifest(args.manifest)
    except (OSError, ValueError, KeyError) as error:
        print(f"batch: refused: {error}")
        return 2
    summary = batch(units, args.manifest.resolve().parent, args.out.resolve(), args.check_only, args.gate)
    for item in summary["findings"]:
        print(f"{item['rule']} ({item['severity']}) {item['unit']}: {item['message']}. Next: {item['next']}")
    print(f"batch: {len(units)} unit(s), {summary['errors']} error finding(s), {summary['run_failures']} failed run(s). Sheet: {summary['sheet']}")
    return 1 if summary["errors"] or summary["run_failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
