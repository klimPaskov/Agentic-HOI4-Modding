#!/usr/bin/env python3
"""Check that a recorded agent run stayed within the task context budget.

The static budget in `check_guidance_size.py` caps what every session loads before it starts. This check caps what a
whole task costs: model requests and input tokens read from a Claude Code `--output-format stream-json` transcript.
The limits for each task are in `read_limits.json` under `task_budgets`, measured on real runs with headroom for the
normal spread between runs.

    python .tools/sync/check_task_budget.py --task T1 path/to/run.jsonl [more.jsonl]
    python .tools/sync/check_task_budget.py --list

Input tokens count every model request of the run: fresh input plus cache creation plus cache reads, one count per
distinct model message. `first_request_tokens` is the context of the first request, which is the static load plus the
task prompt.

Exit codes: 0 within budget, 1 over budget, 2 the budget or a transcript cannot be read.

Standard library only; runs on Python 3.9 or newer.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

LIMITS = Path(__file__).resolve().parent / "read_limits.json"
FIELDS = ("max_requests", "max_first_request_tokens", "max_total_input_tokens")


def load_budgets(path: Path = LIMITS) -> Dict[str, Dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    budgets = data.get("task_budgets")
    if not isinstance(budgets, dict) or not budgets:
        raise ValueError(f"{path} has no task_budgets")
    for name, limits in budgets.items():
        missing = [field for field in FIELDS if not isinstance(limits.get(field), int)]
        if missing:
            raise ValueError(f"task_budgets.{name} lacks {', '.join(missing)}")
    return budgets


def measure(path: Path) -> Dict[str, int]:
    """Requests and input tokens of one stream-json transcript."""
    seen: Dict[str, int] = {}
    order: List[str] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") != "assistant":
            continue
        message = event.get("message") or {}
        usage = message.get("usage") or {}
        tokens = sum(int(usage.get(key) or 0) for key in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        key = str(message.get("id") or f"line{len(order)}")
        if key not in seen:
            order.append(key)
        seen[key] = max(seen.get(key, 0), tokens)
    if not order:
        raise ValueError(f"{path} holds no model request")
    return {"requests": len(order), "first_request_tokens": seen[order[0]], "total_input_tokens": sum(seen.values())}


def check(task: str, measured: Dict[str, int], budgets: Dict[str, Dict[str, Any]]) -> List[str]:
    limits = budgets[task]
    pairs: Tuple[Tuple[str, str], ...] = (
        ("requests", "max_requests"),
        ("first_request_tokens", "max_first_request_tokens"),
        ("total_input_tokens", "max_total_input_tokens"),
    )
    return [f"{task}: {name} {measured[name]:,} is over the budget {limits[limit]:,}" for name, limit in pairs if measured[name] > limits[limit]]


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--task", help="budget name in read_limits.json task_budgets")
    parser.add_argument("--limits", type=Path, default=LIMITS)
    parser.add_argument("--list", action="store_true", help="print the budgets and exit")
    parser.add_argument("transcripts", nargs="*", type=Path)
    args = parser.parse_args(argv)
    try:
        budgets = load_budgets(args.limits)
    except (OSError, ValueError) as error:
        print(f"cannot read the task budgets: {error}", file=sys.stderr)
        return 2
    if args.list:
        for name, limits in sorted(budgets.items()):
            print(name, {field: limits[field] for field in FIELDS})
        return 0
    if not args.task or args.task not in budgets or not args.transcripts:
        print(f"usage: --task <{'|'.join(sorted(budgets))}> <transcript.jsonl>...", file=sys.stderr)
        return 2
    failures: List[str] = []
    for path in args.transcripts:
        try:
            measured = measure(path)
        except (OSError, ValueError) as error:
            print(f"cannot read {path}: {error}", file=sys.stderr)
            return 2
        problems = check(args.task, measured, budgets)
        print(f"{path.name}: {measured['requests']} requests, first {measured['first_request_tokens']:,}, total {measured['total_input_tokens']:,} input tokens")
        failures.extend(problems)
    for problem in failures:
        print(problem)
    if not failures:
        print(f"{args.task}: within the task budget.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
