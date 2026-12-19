#!/usr/bin/env python3
"""Refuse a plain sign-up or home page link to Tripo, RunPod or Meshy in the docs and agent texts.

The kit sends people to these services with the maintainer's referral links, which give the reader sign-up benefits.
A plain link to a home or sign-up page loses that, so every such link must carry the referral code. Links to a
working page (an MCP endpoint, the API, a workspace page, the docs) are fine.

    python .tools/sync/check_referral_links.py [PATH ...]

Prints one `REFERRAL: <file>:<line> <message>` line per plain link. Exit 0 when there is none, 1 when there is.
Standard library only.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
# Where people and agents read links: docs, instructions, skills, agent prompts and the tools' own text.
SCAN = ("README.md", "CLAUDE_template.md", "AGENTS_template.md", "docs", ".claude", ".codex", ".tools")
SUFFIXES = {".md", ".py", ".json", ".toml", ".txt", ".html"}
SKIP_PARTS = {".git", "node_modules", ".venv", "__pycache__", ".mypy_cache", "tests"}

URL = re.compile(r"https?://[^\s)\]\"'`<>]+", re.IGNORECASE)
TRIPO_HOST = re.compile(r"^https?://(?:(?:www|studio)\.)?tripo3d\.ai(?P<path>/[^?#]*)?(?P<query>\?[^#]*)?", re.IGNORECASE)
RUNPOD_HOST = re.compile(r"^https?://(?:www\.)?runpod\.io(?P<path>/[^?#]*)?(?P<query>\?[^#]*)?", re.IGNORECASE)
MESHY_HOST = re.compile(r"^https?://(?:www\.|app\.)?meshy\.ai(?P<path>/[^?#]*)?(?P<query>\?[^#]*)?", re.IGNORECASE)
SIGN_UP_PATHS = re.compile(r"^/?(?:$|sign-?up|register|login|console/signup|pricing)/?$", re.IGNORECASE)
TRIPO_REFERRAL = "invite_code="
RUNPOD_REFERRAL = "ref="
MESHY_REFERRAL = "utm_content=PDYWQV"
REFERRALS = {"Tripo": "docs/3d-resources.md#tripo-sign-up", "RunPod": "https://runpod.io/?ref=9t44ghaf",
	"Meshy": "https://www.meshy.ai/?utm_source=meshy&utm_medium=referral-program&utm_content=PDYWQV&share_type=invite-friends"}


def plain_link(url: str) -> Optional[str]:
	"""The service whose home or sign-up page this link opens without the referral code, or None."""
	url = url.rstrip(".,;:")
	for name, host, code in (("Tripo", TRIPO_HOST, TRIPO_REFERRAL), ("RunPod", RUNPOD_HOST, RUNPOD_REFERRAL),
			("Meshy", MESHY_HOST, MESHY_REFERRAL)):
		match = host.match(url)
		if not match:
			continue
		path = match.group("path") or ""
		if SIGN_UP_PATHS.match(path) and code not in (match.group("query") or ""):
			return name
	return None


def files(root: Path, paths: Sequence[str]) -> Iterable[Path]:
	for entry in paths or SCAN:
		base = root / entry
		candidates = [base] if base.is_file() else (base.rglob("*") if base.is_dir() else [])
		for path in candidates:
			if path.is_file() and path.suffix.lower() in SUFFIXES and not SKIP_PARTS.intersection(path.relative_to(root).parts):
				yield path


def scan(root: Path, paths: Sequence[str] = ()) -> List[Tuple[str, int, str]]:
	found = []
	for path in files(root, paths):
		try:
			lines = path.read_text(encoding="utf-8").splitlines()
		except (OSError, UnicodeDecodeError):
			continue
		for number, line in enumerate(lines, 1):
			if "referral-ok" in line:
				continue
			for url in URL.findall(line):
				service = plain_link(url)
				if service:
					found.append((path.relative_to(root).as_posix(), number,
						f"plain {service} sign-up or home page link {url}: use the {service} referral link and call it a referral link "
						f"({REFERRALS[service]}). A line that is not a link for people (a host list) carries the comment referral-ok"))
	return found


def main(argv: Optional[List[str]] = None) -> int:
	found = scan(ROOT, (argv if argv is not None else sys.argv[1:]))
	for path, number, message in found:
		print(f"REFERRAL: {path}:{number} {message}")
	if not found:
		print("referral links: no plain Tripo, RunPod or Meshy sign-up link")
	return 1 if found else 0


if __name__ == "__main__":
	sys.exit(main())
