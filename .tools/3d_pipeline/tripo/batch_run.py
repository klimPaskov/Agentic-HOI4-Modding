"""Run a set of 3D units from one manifest, sheet the set on one page and check it as a whole. No Blender of its own.

    py -3.13 -B .tools/3d_pipeline/tripo/batch_run.py <manifest.json> [--check-only] [--out DIR] [--gate "<prefix>"]

The manifest is a JSON list of units (or `{"units": [...]}`). Each unit has a `name` and a `unit_type`, and either

- a run (`jobs_config`, `rigged`, `run`, and as in `unit_run.py` the optional `weapon_bone`, `body_plan`, `blender`, `reingest`, `again`,
  `only`): the batch starts `unit_run.py` for it, one unit after another, records its exit and its stage, and carries on past a unit that
  fails. Its finished game files are then `<run>/unit_files`, or
- a `folder` of finished game files (`.mesh`, `.anim`, `.dds`): only the set check reads it. `--check-only` skips every run and reads the
  `folder` of each unit, or `<run>/unit_files` when it has a run.

A unit may also start from its picture: give `picture` (a reference picture) and `unit_type` and no `rigged`. The batch then starts at
generation: it calls the generator (by default only a plan, `mcp_plan.make_plan`, written to `<out>/generation/<unit>_plan.json`, and the
unit waits as `needs generation`, because the Tripo calls are the agent's own and spend credits), and when `<run>/generated/<unit>__rigged.glb`
exists it runs `unit_run.py` from that export. A caller with its own generator passes it to `batch()`.

Recovery (`config/batch_recovery.json`, `--recovery FILE`, `--no-recovery`): a failed stage climbs a ladder with no human: (a) retry up to
`max_retries` times with the next alternative settings of that stage, (b) replace (`replace_tries` times): a picture unit gets a new generation
in a new run folder `<run>_r<N>`, a unit with a rigged export re-runs from the stage before the failed one, (c) report: the unit is `failed`
with the stage, and the other units go on. Every attempt (kind, stage, settings, exit, outcome, reason, credits) is recorded under the unit's
`run.attempts` in `batch_summary.json`. A paid attempt (generation) counts its credits, and the batch's `credit_cap` stops further paid attempts.
`--plant <unit>:<stage>[:<times>|always]` makes that stage fail the first `times` attempts (default 1) without running it: a proof of the ladder.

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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

PIPELINE = Path(__file__).resolve().parents[1]
REPO = PIPELINE.parents[1]
sys.path.insert(0, str(PIPELINE))

from lib import set_check
from lib import set_sheet

UNIT_RUN = PIPELINE / "tripo" / "unit_run.py"
RECOVERY_FILE = PIPELINE / "config" / "batch_recovery.json"
Runner = Callable[[Sequence[str]], int]
# unit_run.py's steps in order (the "previous stage" of a replace); a test keeps this list equal to its build_steps
STAGES = ("inbox", "intake", "pilot", "files", "skin", "motion_base", "tripo_checks", "unit_checks", "review", "preview", "game", "death")
PLANTED_EXIT = 97


def load_manifest(path: Path) -> List[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    units = data["units"] if isinstance(data, dict) else data
    names = [u.get("name") for u in units]
    for unit in units:
        if not unit.get("name") or not unit.get("unit_type"):
            raise ValueError(f"every unit needs a name and a unit_type: {unit}")
        if unit.get("picture") and unit.get("rigged"):
            raise ValueError(f"unit {unit['name']} has both a picture and a rigged export: give one start")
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


@dataclass
class Recovery:
    """The ladder's settings (`config/batch_recovery.json`). `Recovery.none()` is one attempt per unit, as before the ladder."""

    max_retries: int = 2
    replace_tries: int = 1
    credit_cap: Optional[int] = None
    stage_credits: Dict[str, int] = field(default_factory=dict)
    retry_settings: Dict[str, List[dict]] = field(default_factory=dict)

    @classmethod
    def none(cls) -> "Recovery":
        return cls(max_retries=0, replace_tries=0)

    @classmethod
    def load(cls, path: Path = RECOVERY_FILE) -> "Recovery":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(int(data.get("max_retries", 2)), int(data.get("replace_tries", 1)), data.get("credit_cap"),
                   dict(data.get("stage_credits") or {}), dict(data.get("retry_settings") or {}))

    def settings_for(self, stage: Optional[str], index: int) -> dict:
        """The alternative settings of retry `index` (from 0) for a failed stage; the list's last entry serves the later retries."""

        options = self.retry_settings.get(stage or "") or self.retry_settings.get("default") or [{}]
        return dict(options[min(index, len(options) - 1)])


@dataclass
class Budget:
    """Credits the batch's paid attempts have used, against an optional cap."""

    cap: Optional[int] = None
    spent: int = 0

    def allows(self, cost: int) -> bool:
        return self.cap is None or self.spent + cost <= self.cap


@dataclass
class GenRequest:
    unit: str
    picture: Path
    unit_type: str
    attempt: int  # 1 for the first generation of a unit, higher for each fresh one (a new idempotency key)
    settings: dict  # alternative settings of this attempt (config/batch_recovery.json), empty on the first
    out: Path  # the folder the export must appear in: `<out>/<unit>__rigged.glb`
    plan_dir: Path
    jobs_config: Optional[Path] = None


@dataclass
class GenResult:
    rigged: Optional[Path] = None  # the finished export, or None
    credits: Optional[int] = None  # credits the call used (None: unknown, the stage's estimate is counted)
    pending: bool = False  # nothing was made, the plan waits for the agent's own calls
    note: str = ""


Generator = Callable[[GenRequest], GenResult]


def plan_only_generator(request: GenRequest) -> GenResult:
    """The default generator. Spends nothing: it writes the job's Tripo MCP plan (`mcp_plan.make_plan`) with this attempt's settings and
    leaves the unit pending, because the calls are the agent's own. The agent makes them, saves the export as `request.out/<unit>__rigged.glb`
    and starts the batch again."""

    import mcp_plan

    if request.jobs_config is None:
        raise ValueError("a picture unit needs a jobs_config to plan its generation")
    plan = mcp_plan.make_plan(request.jobs_config, request.unit, request.attempt, None)
    plan["settings_override"] = request.settings
    plan["picture"] = str(request.picture)
    request.plan_dir.mkdir(parents=True, exist_ok=True)
    path = request.plan_dir / f"{request.unit}_plan.json"
    path.write_text(json.dumps(plan, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return GenResult(credits=0, pending=True, note=f"plan written to {path}: make its calls, save the export as {request.out / (request.unit + '__rigged.glb')}")


class Plant:
    """Planted failures for a proof of the ladder: `unit:stage[:times|always]` fails that stage on the first `times` attempts (default 1)."""

    def __init__(self, specs: Sequence[str] = ()):
        self.left: Dict[tuple, int] = {}
        for spec in specs:
            parts = spec.split(":")
            if len(parts) not in (2, 3) or not parts[0] or not parts[1]:
                raise ValueError(f"--plant takes unit:stage[:times|always], not {spec!r}")
            times = 10 ** 9 if len(parts) == 3 and parts[2] == "always" else int(parts[2]) if len(parts) == 3 else 1
            self.left[(parts[0], parts[1])] = times

    def hit(self, unit: str, stage: str) -> bool:
        if self.left.get((unit, stage), 0) > 0:
            self.left[(unit, stage)] -= 1
            return True
        return False

    def stage_of(self, unit: str) -> Optional[str]:
        """A planted stage of the unit that is still due (other than generation, which asks `hit` itself). Uses one planted failure."""

        for (name, stage), count in self.left.items():
            if name == unit and stage != "generate" and count > 0 and self.hit(name, stage):
                return stage
        return None


UNIT_KEYS = ("reingest", "body_plan", "blender")  # settings that go to unit_run.py; the others go to the generator


def failed_stage(run: Path) -> str:
    """The step a failed run stopped at (the `next step` of its STATUS.md), else `unknown`."""

    status = run / "STATUS.md"
    text = status.read_text(encoding="utf-8") if status.is_file() else ""
    return text.split("next step `")[1].split("`")[0] if "next step `" in text else "unknown"


class Ladder:
    """One unit through the ladder: first attempt, retries with changed settings, replacements, then the report. Sets `unit["run"]` to the
    run folder of the last attempt, and returns the unit's status (with every attempt recorded) from `climb()`."""

    def __init__(self, unit: dict, base: Path, gate: str, runner: Runner, generator: Generator, recovery: Recovery, plant: Plant,
                 budget: Budget, plan_dir: Path, log: Callable[[str], None]):
        self.unit, self.base, self.gate, self.runner, self.generator = unit, base, gate, runner, generator
        self.recovery, self.plant, self.budget, self.plan_dir, self.log = recovery, plant, budget, plan_dir, log
        self.name = unit["name"]
        self.picture = bool(unit.get("picture")) and not unit.get("rigged")
        self.attempts: List[dict] = []
        self.source = unit.get("rigged")
        self.generations = 0
        self.replaces = 0
        self.again: List[str] = list(unit.get("again") or [])
        existing = self.run_folder() / "generated" / f"{self.name}__rigged.glb"
        if self.picture and existing.is_file():
            self.source = str(existing)

    def run_folder(self) -> Path:
        return _resolve(self.unit["run"], self.base)

    def record(self, kind: str, stage: str, outcome: str, code: Optional[int], reason: str, settings: dict, credits: int = 0) -> dict:
        row = {"n": len(self.attempts) + 1, "kind": kind, "stage": stage, "settings": settings, "exit": code, "outcome": outcome,
               "reason": reason, "credits": credits, "run": str(self.run_folder())}
        self.attempts.append(row)
        self.log(f"batch: {self.name} attempt {row['n']} ({kind}, {stage}): {outcome}" + (f", {reason}" if reason else ""))
        return row

    def generate(self, kind: str, settings: dict) -> Optional[dict]:
        """Make the unit's export from its picture. Returns the attempt row of a failure, a skip or a pending plan, None on success."""

        cost = int(self.recovery.stage_credits.get("generate", 0))
        if self.plant.hit(self.name, "generate"):
            return self.record(kind, "generate", "failed", PLANTED_EXIT, "planted failure", settings)
        if not self.budget.allows(cost):
            return self.record(kind, "generate", "skipped", None, f"credit cap {self.budget.cap} reached ({self.budget.spent} used, "
                               f"this attempt needs about {cost})", settings)
        self.generations += 1
        unit = self.unit
        request = GenRequest(self.name, _resolve(unit["picture"], self.base), unit["unit_type"], self.generations, settings,
                             self.run_folder() / "generated", self.plan_dir, _resolve(unit["jobs_config"], self.base))
        try:
            result = self.generator(request)
        except Exception as error:  # noqa: BLE001 - a generator that breaks is a failed attempt, not a crash
            return self.record(kind, "generate", "failed", PLANTED_EXIT + 1, f"generator raised: {error}", settings)
        paid = int(result.credits if result.credits is not None else cost)
        self.budget.spent += paid
        if result.pending:
            return self.record(kind, "generate", "pending", None, result.note, settings, paid)
        if result.rigged is None or not Path(result.rigged).is_file():
            return self.record(kind, "generate", "failed", PLANTED_EXIT + 2, result.note or "the generator made no export", settings, paid)
        self.source = str(result.rigged)
        self.record(kind, "generate", "ok", 0, result.note, settings, paid)
        return None

    def new_source_folder(self) -> dict:
        """Replace for a picture unit: a new run folder (its inputs are locked by hash), with the export made again."""

        self.replaces += 1
        self.unit["run"] = self.unit["run"].rstrip("/\\") + f"_r{self.replaces}"
        self.source, self.again = None, []
        return {"reingest": True}

    def rerun_point(self, kind: str, settings: dict, failed: Optional[str]) -> None:
        """Which steps `unit_run.py` forgets: a retry that asks for it forgets the failed one, a replace of an export re-runs from the one before."""

        if kind == "retry" and settings.get("again") and failed in STAGES:
            self.again = [failed]
        elif kind == "replace" and not self.picture:
            self.again = [STAGES[max(STAGES.index(failed) - 1, 0)]] if failed in STAGES else []

    def attempt(self, kind: str, settings: dict, failed: Optional[str]) -> dict:
        if kind == "replace" and self.picture:
            settings = self.new_source_folder()
        if self.picture and (self.source is None or (kind == "retry" and failed == "generate")):
            blocked = self.generate(kind, {k: v for k, v in settings.items() if k not in UNIT_KEYS and k != "again"})
            if blocked:
                return blocked
        view = {**self.unit, "rigged": self.source, **{key: settings[key] for key in UNIT_KEYS if key in settings}}
        self.rerun_point(kind, settings, failed)
        view["again"], self.again = self.again, []  # the unit's own `again` is for the first start only
        planted = self.plant.stage_of(self.name)
        if planted:
            return self.record(kind, planted, "failed", PLANTED_EXIT, "planted failure", settings)
        try:
            code, reason = self.runner(unit_run_command(view, self.base, self.gate)), ""
        except Exception as error:  # noqa: BLE001 - a unit that cannot even start must not stop the others
            code, reason = 99, f"could not start: {error}"
        if code == 0:
            return self.record(kind, "unit_run", "ok", 0, "", settings)
        return self.record(kind, failed_stage(self.run_folder()), "failed", code, reason or f"unit_run exited {code}", settings)

    def climb(self) -> dict:
        kinds = ["first"] + ["retry"] * self.recovery.max_retries + ["replace"] * self.recovery.replace_tries
        failed: Optional[str] = None
        last: dict = {}
        retries = 0
        for kind in kinds:
            settings = self.recovery.settings_for(failed, retries) if kind == "retry" else {}
            retries += kind == "retry"
            last = self.attempt(kind, settings, failed)
            if last["outcome"] in ("ok", "pending", "skipped"):
                break
            failed = last["stage"]
        return self.report(last)

    def report(self, last: dict) -> dict:
        final = self.run_folder()
        common = {"attempts": self.attempts, "credits": sum(a["credits"] for a in self.attempts), "run": str(final)}
        if last["outcome"] == "ok":
            return {"state": "finished", "exit": 0, "stage": run_stage(final), **common}
        if last["outcome"] == "pending":
            return {"state": "needs generation", "exit": None, "stage": last["reason"], **common}
        return {"state": "failed", "exit": last["exit"], "failed_stage": last["stage"],
                "stage": f"failed at {last['stage']}: {last['reason']}", **common}


def run_units(units: Sequence[dict], base: Path, gate: str = "", runner: Runner = _subprocess, log: Callable[[str], None] = print,
              recovery: Optional[Recovery] = None, generator: Optional[Generator] = None, plant: Optional[Plant] = None,
              budget: Optional[Budget] = None, plan_dir: Optional[Path] = None) -> Dict[str, dict]:
    """Run each unit with a run in order, climbing the recovery ladder on a failed stage, and go on past a unit that is reported failed.
    Returns each unit's status. A unit's `run` is updated when a replacement moved it to a new folder."""

    recovery = recovery if recovery is not None else Recovery.load()
    budget = budget if budget is not None else Budget(recovery.credit_cap)
    status: Dict[str, dict] = {}
    for unit in units:
        name = unit["name"]
        if not (unit.get("run") and unit.get("jobs_config") and (unit.get("rigged") or unit.get("picture"))):
            status[name] = {"state": "not run", "exit": None, "stage": "no run in the manifest"}
            continue
        log(f"batch: {name} starting")
        status[name] = Ladder(unit, base, gate, runner, generator or plan_only_generator, recovery, plant or Plant(), budget,
                              plan_dir or REPO / ".tmp" / "batch_run" / "generation", log).climb()
        log(f"batch: {name} {status[name]['state']} (exit {status[name]['exit']}, {status[name]['stage']})")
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
          log: Callable[[str], None] = print, recovery: Optional[Recovery] = None, generator: Optional[Generator] = None,
          plant: Optional[Plant] = None) -> dict:
    """Run (unless `check_only`), check and sheet a set. Returns the summary that is also written to `batch_summary.json`."""

    units = [dict(u) for u in units]  # a replacement moves a unit's run folder, and the caller's manifest stays as it was
    recovery = recovery if recovery is not None else Recovery.load()
    budget = Budget(recovery.credit_cap)
    status = ({u["name"]: {"state": "not run", "exit": None, "stage": "check only"} for u in units} if check_only else
              run_units(units, base, gate, runner, log, recovery, generator, plant, budget, out / "generation"))
    facts = check_units(units, base)
    findings = set_check.check_set(facts)
    out.mkdir(parents=True, exist_ok=True)
    previews = {u["name"]: _resolve(u["preview"], base) if u.get("preview") else None for u in units}
    rows = [set_sheet.Row(f, [x for x in findings if x["unit"] == f.name], status[f.name], previews[f.name]) for f in facts]
    set_sheet.write_sheet(rows, out / "batch_sheet.png")
    summary = {"units": [{"facts": f.to_json(), "run": status[f.name], "findings": [x for x in findings if x["unit"] == f.name]} for f in facts],
               "findings": findings, "errors": sum(x["severity"] == "error" for x in findings),
               "run_failures": sum(s["state"] == "failed" for s in status.values()),
               "pending": sum(s["state"] == "needs generation" for s in status.values()), "credits": budget.spent, "credit_cap": budget.cap,
               "sheet": str(out / "batch_sheet.png")}
    (out / "batch_summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8", newline="\n")
    return summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--check-only", action="store_true", help="start no run, only read each unit's finished game files")
    parser.add_argument("--out", type=Path, default=REPO / ".tmp" / "batch_run")
    parser.add_argument("--gate", default=os.environ.get("HOI4_KIT_GATE", ""), help="a command prefix for the heavy steps, passed to unit_run.py")
    parser.add_argument("--recovery", type=Path, default=RECOVERY_FILE, help="the recovery ladder's settings (default config/batch_recovery.json)")
    parser.add_argument("--no-recovery", action="store_true", help="one attempt per unit, no retry and no replacement")
    parser.add_argument("--credit-cap", type=int, help="stop further paid attempts (generation) when the batch has used this many credits")
    parser.add_argument("--plant", action="append", default=[], metavar="UNIT:STAGE[:TIMES|always]",
                        help="make that stage fail (default once) without running it, to prove the ladder")
    args = parser.parse_args(argv)
    try:
        units = load_manifest(args.manifest)
        recovery = Recovery.none() if args.no_recovery else Recovery.load(args.recovery)
        if args.credit_cap is not None:
            recovery.credit_cap = args.credit_cap
        plant = Plant(args.plant)
    except (OSError, ValueError, KeyError) as error:
        print(f"batch: refused: {error}")
        return 2
    summary = batch(units, args.manifest.resolve().parent, args.out.resolve(), args.check_only, args.gate, recovery=recovery, plant=plant)
    for item in summary["findings"]:
        print(f"{item['rule']} ({item['severity']}) {item['unit']}: {item['message']}. Next: {item['next']}")
    print(f"batch: {len(units)} unit(s), {summary['errors']} error finding(s), {summary['run_failures']} failed run(s), {summary['pending']} waiting for generation, {summary['credits']} credit(s) used. Sheet: {summary['sheet']}")
    return 1 if summary["errors"] or summary["run_failures"] or summary["pending"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
