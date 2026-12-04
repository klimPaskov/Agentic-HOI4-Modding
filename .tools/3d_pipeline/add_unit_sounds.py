#!/usr/bin/env python3
"""Give a finished unit job its sound events: write them into the entity block of `runtime/registration.md` (D-233: no unit is silent).

The events come from the job's `sound_plan`, the effects plan's sounds and, for every other role, the kit's base-game defaults
(`config/unit_sounds.json`, timed by `lib/unit_sounds.py`). run_pilot.py does this itself when it writes the registration. Use this
for a job finished before that, then rewire it (`wire_unit.py <job> --mod-root <mod>`) or paste the new entity block.

    scripts/py.sh .tools/3d_pipeline/add_unit_sounds.py <job folder or id> [...] [--json]

Exit 0 when every job's entity sounds on move, attack and death, 1 when one does not, 2 for a bad input.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

PIPELINE = Path(__file__).resolve().parent
sys.path.insert(0, str(PIPELINE))

import wire_unit  # noqa: E402
from lib import unit_wiring as wiring  # noqa: E402


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("jobs", nargs="+", help="job folders (the folder holding runtime/) or job ids")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)
    results, code = {}, 0
    for value in args.jobs:
        try:
            job = wire_unit.resolve_job(value)
            results[value] = wire_unit.sound_registration(job)
        except wiring.WiringError as error:
            results[value] = {"error": str(error)}
            code = max(code, 2 if "does not exist" in str(error) or "cannot read" in str(error) else 1)
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for value, result in results.items():
            if "error" in result:
                print(f"FAIL {value}: {result['error']}")
                continue
            events = ", ".join(f"{e['role']}@{e['frame']} {e['soundeffect']}" for e in result["events"]) or "nothing new"
            if result["already"]:
                events += " (already sounding: " + ", ".join(f"{role} {' '.join(effects)}" for role, effects in sorted(result["already"].items())) + ")"
            print(f"{'WROTE' if result['changed'] else 'KEPT '} {value}: {events}")
            for line in result["warnings"]:
                print(f"  note: {line}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
