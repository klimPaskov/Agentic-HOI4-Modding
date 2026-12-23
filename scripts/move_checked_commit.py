"""Move a branch to a commit that the pin workflows checked, without losing or skipping anything.

Usage: python scripts/move_checked_commit.py --target main --base <commit the run started from> --sha <checked commit>

The branch moves when it still stands at the base. After every push the publish workflow commits one more line to main, the
manifest's `generated_for_revision`. When that line is all that came in, the checked commit is joined to it with exactly the
checked files. Anything else that came in was not part of the checks, so nothing moves and the run has to start again.
"""
from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

MANIFEST = "hoi4-mod-setup.manifest.json"
MARKER = re.compile(r'^[+-]\s*"generated_for_revision": "[0-9a-f]{40}",?$')


def git(root: Path, *arguments: str) -> str:
    return subprocess.run(["git", *arguments], cwd=root, check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def only_the_marker(root: Path, base: str, now: str) -> bool:
    if git(root, "diff", "--name-only", base, now).splitlines() != [MANIFEST]:
        return False
    lines = git(root, "diff", "--unified=0", base, now, "--", MANIFEST).splitlines()
    changed = [line for line in lines if line[:1] in "+-" and not line.startswith(("+++", "---"))]
    return all(MARKER.match(line) for line in changed)


def move(root: Path, target: str, base: str, sha: str) -> int:
    git(root, "fetch", "--quiet", "origin", f"refs/heads/{target}", sha)
    now = git(root, "ls-remote", "origin", f"refs/heads/{target}").split()[0]
    git(root, "merge-base", "--is-ancestor", base, sha)
    if now != base:
        if not only_the_marker(root, base, now):
            print(f"{target} moved from {base} to {now} during the run. Nothing changed. Start the workflow again.")
            return 1
        tree = git(root, "rev-parse", f"{sha}^{{tree}}")
        sha = git(root, "commit-tree", tree, "-p", now, "-p", sha, "-m", "Join the checked pin and the refreshed manifest marker")
    git(root, "push", "origin", f"{sha}:refs/heads/{target}")
    print(f"{target} is at {sha}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    for name in ("--target", "--base", "--sha"):
        parser.add_argument(name, required=True)
    arguments = parser.parse_args(argv)
    return move(Path.cwd(), arguments.target, arguments.base, arguments.sha)


if __name__ == "__main__":
    raise SystemExit(main())
