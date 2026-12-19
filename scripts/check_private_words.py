#!/usr/bin/env python3
"""Fail when a tracked file names a private, unreleased mod.

The kit is public. Notes about a fault found in a mod that is not released say "a total conversion mod", never its name,
its units or its tags. The names are kept here only as SHA-256 hashes of the lowercase word, so this check and its
output never print them. Each tracked text file and each tracked path is split into runs of letters, and every run whose
hash is listed fails with its file and line.

A git-ignored `scripts/private_words.local.txt` (one plain word per line) adds words on the machine that has it. CI has no
such file and prints that it checked the hashes only.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
HASHES = Path(__file__).with_name("private_words.sha256")
LOCAL = Path(__file__).with_name("private_words.local.txt")
# A word is a run of letters with no letter or digit beside it, so base64 data and hashes do not count.
LETTERS = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]+(?![A-Za-z0-9])")
MAX_BYTES = 64 * 1024 * 1024


def word_hash(word: str) -> str:
    return hashlib.sha256(word.lower().encode("utf-8")).hexdigest()


def load_hashes(hash_file: Path, local_file: Optional[Path]) -> Tuple[Set[str], bool]:
    """The listed hashes, plus the hashes of the local plain words. The flag says whether a local file was read."""
    hashes = {line.split()[0].lower() for line in hash_file.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")}
    if local_file is None or not local_file.is_file():
        return hashes, False
    hashes |= {word_hash(line.strip()) for line in local_file.read_text(encoding="utf-8").splitlines() if line.strip()}
    return hashes, True


def tracked_files(root: Path) -> List[str]:
    output = subprocess.run(["git", "-c", "core.quotepath=off", "ls-files", "-z"], cwd=root, capture_output=True, check=True).stdout
    return [name for name in output.decode("utf-8").split("\0") if name]


def private_hits(text: str, hashes: Set[str], cache: Dict[str, bool]) -> Iterable[Tuple[int, str]]:
    """(line number, short hash) for each line that holds a listed word."""
    for number, line in enumerate(text.splitlines(), 1):
        for word in LETTERS.findall(line):
            key = word.lower()
            if key not in cache:
                cache[key] = word_hash(key) in hashes
            if cache[key]:
                yield number, word_hash(key)[:8]
                break


def scan(root: Path, names: Iterable[str], hashes: Set[str]) -> List[str]:
    cache: Dict[str, bool] = {}
    findings = []
    for name in names:
        for _, short in private_hits(name, hashes, cache):
            findings.append(f"{name}: the path names a private mod (word {short})")
        path = root / name
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue
        for number, short in private_hits(data.decode("utf-8", errors="replace"), hashes, cache):
            findings.append(f"{name}:{number}: names a private mod (word {short}). Write \"a total conversion mod\" instead")
    return findings


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--hashes", type=Path, default=HASHES)
    parser.add_argument("--local", type=Path, default=LOCAL)
    args = parser.parse_args(argv)
    hashes, local_read = load_hashes(args.hashes, args.local)
    findings = scan(args.root, tracked_files(args.root), hashes)
    for finding in findings:
        print(finding)
    scope = "the listed hashes and the local word list" if local_read else "the listed hashes only (no local word list on this machine)"
    print(f"private words: {len(findings)} finding(s), checked against {scope}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
