"""The Tripo Studio MCP calls for one job, in order, with their keys and reference prices, and the record of each finished call.

    py -3.13 -B .tools/3d_pipeline/tripo/mcp_plan.py plan --jobs-config <your 3d_jobs.json> <unit>
    py -3.13 -B .tools/3d_pipeline/tripo/mcp_plan.py plan --jobs-config <your 3d_jobs.json> <unit> --candidates 2 --json
    py -3.13 -B .tools/3d_pipeline/tripo/mcp_plan.py record --jobs-config <your 3d_jobs.json> <unit> --step hd_model --tool tripo_image_to_model --task-id <id> --model-id <id>

`plan` prints every call the job's preset needs on the MCP route: the tool, its arguments with every setting of the card, a stable
idempotency key, the reference price and the running total. It ends with the website's total for the same steps, so the user can choose,
and with STOP when the job's credit budget does not cover a call. Exit code 3 on STOP. Nothing is spent here: the agent makes the calls.

`record` appends one finished call to the job's ledger (`provider/credits/ledger.jsonl`, the reference price, since the MCP has no
balance tool) and to `provider/mcp/calls.jsonl` (the tool, the task and model ids). After a unit, read Studio's Usage History once and
note any difference in the job.

The MCP route is described in docs/3d-units.md (Tripo Studio MCP). config/tripo_mcp.json holds the settings and prices.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT))

from lib import tripo_mcp  # noqa: E402
from lib import tripo_card  # noqa: E402
from lib import tripo_presets  # noqa: E402


def job_folder(slug: str) -> Path:
    from lib.paths import resolve_job_root

    return resolve_job_root(slug)


def make_plan(jobs_config: Path, slug: str, attempt: int, candidates: Optional[int]) -> dict:
    spec = tripo_card.job_entry(jobs_config, slug)
    preset = tripo_card.clip_candidates(spec, tripo_card.preset_of(spec))
    polycount = None
    if preset["route"] == "static":
        polycount = int(tripo_presets.polycount(preset)["<polycount>"].replace(",", ""))
    try:
        held = tripo_card.held_by_others(spec)
    except Exception:  # a jobs file outside any mod has no claims
        held = {}
    return tripo_mcp.build_plan(slug, spec, preset, attempt=attempt, per_role=candidates, held=held,
                                never=tripo_presets.never_fitting(preset), polycount=polycount)


def record(slug: str, step: str, tool: str, task_id: str, model_id: Optional[str], clip: Optional[str], outcome: str, root: Optional[Path]) -> dict:
    from lib import credits
    from lib.paths import append_jsonl, utc_now

    job = root or job_folder(slug)
    estimate = tripo_mcp.reference_credits("retarget" if tool == "tripo_retarget_model" else step)
    row = credits.append_entry(
        job,
        stage=f"tripo_mcp_{step}",
        operation=tool,
        model=None,
        fingerprint=task_id,
        scope=f"{slug}:{step}" + (f":{clip}" if clip else ""),
        estimate_credits=estimate,
        consumed_credits=None,
        consumed_source="Tripo reference price; the MCP has no balance tool. Reconcile with Studio's Usage History",
        outcome=outcome,
        reason=f"Tripo MCP {tool}" + (f" for {clip}" if clip else ""),
        provider="tripo_mcp",
        task_id=task_id,
        model_id=model_id,
    )
    append_jsonl(job / "provider" / "mcp" / "calls.jsonl",
                 {"timestamp": utc_now(), "step": step, "tool": tool, "task_id": task_id, "model_id": model_id, "clip": clip,
                  "outcome": outcome, "reference_credits": estimate})
    return row


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan", help="print the MCP calls for a job (spends nothing)")
    plan.add_argument("--jobs-config", required=True, type=Path)
    plan.add_argument("slug")
    plan.add_argument("--attempt", type=int, default=1, help="a deliberately new attempt of the whole unit gets new keys")
    plan.add_argument("--candidates", type=int, help="free preset candidates per role to retarget (default 1, each costs a retarget)")
    plan.add_argument("--json", action="store_true")
    rec = sub.add_parser("record", help="append one finished MCP call to the job's ledger")
    rec.add_argument("--jobs-config", required=True, type=Path)
    rec.add_argument("slug")
    rec.add_argument("--step", required=True)
    rec.add_argument("--tool", required=True)
    rec.add_argument("--task-id", required=True)
    rec.add_argument("--model-id")
    rec.add_argument("--clip", help="the preset or made clip a retarget applied")
    rec.add_argument("--outcome", choices=("success", "failed"), default="success")
    rec.add_argument("--job-root", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.command == "plan":
        try:
            result = make_plan(args.jobs_config, args.slug, args.attempt, args.candidates)
        except (KeyError, ValueError) as error:
            print(f"mcp plan: {error}", file=sys.stderr)
            return 2
        print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else tripo_mcp.render(result))
        return 3 if result["stop_before"] else 0
    tripo_card.job_entry(args.jobs_config, args.slug)  # refuses an unknown job
    row = record(args.slug, args.step, args.tool, args.task_id, args.model_id, args.clip, args.outcome, args.job_root)
    print(f"recorded: {args.step} {args.tool} task {args.task_id}, reference {row['estimate_credits']} credits")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
