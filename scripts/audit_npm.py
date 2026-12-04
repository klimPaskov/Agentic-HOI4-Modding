"""Audit every tracked npm lockfile and fail on a high or critical advisory that is not a reviewed exception."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def blocking(report: dict[str, Any], allowed: set[str]) -> list[str]:
    """The high and critical advisories in an `npm audit --json` report whose ID is not allowed."""
    found = set()
    for name, entry in report["vulnerabilities"].items():
        for via in entry["via"]:
            if isinstance(via, dict) and via["severity"] in ("high", "critical"):
                advisory = via["url"].rsplit("/", 1)[-1]
                if advisory not in allowed:
                    found.add(f"{advisory} {via['severity']} {name}: {via['title']}")
    return sorted(found)


def main() -> int:
    exceptions = json.loads((ROOT / "scripts" / "audit-exceptions.json").read_text(encoding="utf-8"))
    allowed = {item["advisory"] for item in exceptions["npm"]}
    listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "*package-lock.json"], check=True,
                            capture_output=True, text=True).stdout.split()
    npm = shutil.which("npm")
    if not npm or not listed:
        print("npm or a tracked package-lock.json was not found")
        return 1
    failures = 0
    for lock in listed:
        result = subprocess.run([npm, "audit", "--package-lock-only", "--json"], cwd=(ROOT / lock).parent,
                                capture_output=True, text=True, encoding="utf-8")
        report = json.loads(result.stdout)
        if "vulnerabilities" not in report:
            print(f"{lock}: npm audit gave no report\n{result.stdout[:1000]}")
            return 1
        found = blocking(report, allowed)
        failures += len(found)
        print(f"{lock}: {len(found)} unreviewed high or critical advisories")
        for line in found:
            print("  " + line)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
