#!/usr/bin/env python3
"""Lint and type checks for the maintained Python tooling, with a ratchet for older code.

Ruff (rules in `.tools/ruff.toml`) and mypy run through `uvx` at the versions pinned in
`.tools/requirements-dev.txt`, so nothing is installed globally. Findings follow
`.tools/lib/report.py`:

- `QUALITY-RUFF` (error): a ruff defect finding (unused import, undefined name, swallowed
  exception, bugbear pattern and so on) in a strict file, or one that the baseline does not hold.
- `QUALITY-COMPLEXITY` (error): a function whose McCabe complexity or statement count exceeds the
  limit and is new, or has grown past its recorded value.
- `QUALITY-TYPE` (error): a `mypy --strict` error in a strict file.
- `QUALITY-BASELINE` (review): an older finding recorded in `.tools/quality_baseline.json`.

Strict files (`STRICT_FILES`) must stay free of defect and type findings; everything else in
`.tools/` and the skill helpers is held at or below its baseline. `--write-baseline` records
the current findings, and refuses while any error is reported, so it can only record
improvements or the first baseline. A suppression needs a `noqa` comment with its reason.
`--adopt` adds the findings of files that have no baseline entries yet (for example a mod's own
Python tools when this tooling is first installed) and leaves every recorded file's limits alone;
strict defects and type errors still block it. New code is not adopted: fix it instead.

Usage:
	python -B .tools/quality.py                       # whole tooling tree
	python -B .tools/quality.py --paths .tools/check.py .tools/gfx/gfx.py
	python -B .tools/quality.py --write-baseline      # after reducing findings
	python -B .tools/quality.py --adopt               # once, for a mod's pre-existing tool files

Exit status: 0 no errors, 1 errors, 2 when uv, ruff or mypy cannot run.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from lib.report import Finding, PathFilter, add_arguments, exit_code, merge_json, print_findings, relative, requested_paths

REPO_ROOT = Path(__file__).resolve().parents[1]
BASELINE = REPO_ROOT / ".tools" / "quality_baseline.json"
CHECK = "quality"
RUFF = "ruff@0.8.4"
MYPY = "mypy==1.14.1"
RATCHET_CODES = {"C901", "PLR0915"}
STRICT_FILES = (
	".tools/lib/", ".tools/check.py", ".tools/quality.py", ".tools/audits/audit_script_rules.py", ".tools/audits/validate_scripts_mcp.py",
	".tools/audits/audit_shelf.py", ".tools/audits/mod_gate.py", ".tools/audits/model_ceiling.py", ".tools/gfx/gfx.py", ".tools/learn/learn.py", ".claude/skills/hoi4-feature-assets/tools/", ".claude/skills/hoi4-save-inspection/scripts/",
)
# mypy runs from each folder so that local imports (such as `.tools/lib`) resolve.
MYPY_GROUPS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
	(".tools", ("lib", "check.py", "quality.py", "audits/audit_script_rules.py", "audits/validate_scripts_mcp.py", "audits/audit_shelf.py",
		"audits/mod_gate.py", "audits/model_ceiling.py", "gfx/gfx.py", "learn/learn.py")),
	(".claude/skills/hoi4-feature-assets/tools", ("convert_to_dds.py", "create_advisor_icon.py",
		"extract_portrait_source_crop.py", "process_achievement_icons.py", "process_report_event_image.py")),
	(".claude/skills/hoi4-save-inspection/scripts", ("save_inspect.py",)),
)
# `lib/usage_record.py` is a byte-identical copy of the HOI4 Factory library (scripts/shared_tools.json) and is checked there.
MYPY_FLAGS = ("--strict", "--exclude", r"lib/usage_record\.py$", "--explicit-package-bases", "--python-version", "3.9", "--ignore-missing-imports", "--no-error-summary", "--no-color-output")
LEVELS = {"QUALITY-RUFF": "error", "QUALITY-COMPLEXITY": "error", "QUALITY-TYPE": "error", "QUALITY-BASELINE": "review"}
MEASURE = re.compile(r"\((\d+) > \d+\)")
# Ruff messages can name a line ("from line 61"); keys drop those numbers so moving code keeps its entry.
LINE_NUMBER = re.compile(r"\bline \d+")
DEF_NAME = re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)")


class ToolUnavailable(RuntimeError):
	pass


def is_strict(path: str) -> bool:
	return path.startswith(STRICT_FILES)


def run_uvx(package: str, arguments: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
	if shutil.which("uvx") is None:
		raise ToolUnavailable("uvx is not on PATH; install uv (https://docs.astral.sh/uv/) to run the quality checks")
	command = ["uvx", "--from", package, package.split("@")[0].split("==")[0], *arguments]
	return subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def ruff_findings(paths: Optional[List[str]]) -> List[Dict[str, Any]]:
	targets = [p for p in paths if p.endswith(".py")] if paths else []
	if paths and not targets:
		return []
	completed = run_uvx(RUFF, ["check", "--config", ".tools/ruff.toml", "--output-format", "json", "--no-cache", "--force-exclude", "--exit-zero", *targets], REPO_ROOT)
	if completed.returncode != 0:
		raise ToolUnavailable(f"ruff failed: {completed.stderr.strip()[-300:]}")
	rows: List[Dict[str, Any]] = json.loads(completed.stdout or "[]")
	return rows


def normalise_key(key: str) -> str:
	return LINE_NUMBER.sub("line N", key)


def ruff_key(row: Dict[str, Any], path: str) -> Tuple[str, int]:
	"""Return (baseline key, measured value) for one ruff finding."""
	code = str(row["code"])
	if code not in RATCHET_CODES:
		return normalise_key(f"{code} {row['message']}"), 1
	match = MEASURE.search(str(row["message"]))
	value = int(match.group(1)) if match else 0
	lines = (REPO_ROOT / path).read_text(encoding="utf-8", errors="replace").splitlines()
	line = lines[int(row["location"]["row"]) - 1] if lines else ""
	name = DEF_NAME.match(line)
	return f"{code} {name.group(1) if name else 'line ' + str(row['location']['row'])}", value


def mypy_findings(paths: Optional[List[str]]) -> List[Finding]:
	findings = []
	selector = PathFilter(paths)
	for folder, targets in MYPY_GROUPS:
		chosen = [t for t in targets if not paths or selector.matches(f"{folder}/{t}".rstrip("/"))
			or any(p.startswith(f"{folder}/{t}") for p in paths)]
		if not chosen:
			continue
		completed = run_uvx(MYPY, [*MYPY_FLAGS, *chosen], REPO_ROOT / folder)
		if completed.returncode not in (0, 1):
			raise ToolUnavailable(f"mypy failed: {(completed.stderr or completed.stdout).strip()[-300:]}")
		for line in completed.stdout.splitlines():
			match = re.match(r"^(.+?):(\d+): error: (.+)$", line)
			if match:
				path = relative(f"{folder}/{match.group(1)}")
				findings.append(Finding(CHECK, "QUALITY-TYPE", "error", path, int(match.group(2)), f"mypy --strict: {match.group(3)}"))
	return findings


def evaluate(rows: List[Dict[str, Any]], baseline: Dict[str, Dict[str, int]]) -> Tuple[List[Finding], Dict[str, Dict[str, int]]]:
	findings: List[Finding] = []
	measured: Dict[str, Dict[str, int]] = {}
	remaining = {path: dict(entries) for path, entries in baseline.items()}
	for row in sorted(rows, key=lambda r: (str(r["filename"]), int(r["location"]["row"]), str(r["code"]))):
		path = relative(Path(str(row["filename"])))
		line, code = int(row["location"]["row"]), str(row["code"])
		key, value = ruff_key(row, path)
		entries = measured.setdefault(path, {})
		entries[key] = max(entries.get(key, 0), value) if code in RATCHET_CODES else entries.get(key, 0) + 1
		known = remaining.get(path, {})
		message = f"{code} {row['message']}"
		if code in RATCHET_CODES:
			if key in known and value <= known[key]:
				findings.append(Finding(CHECK, "QUALITY-BASELINE", "review", path, line, f"{message} (recorded limit {known[key]})"))
			else:
				grown = f"; recorded {known[key]}" if key in known else "; new"
				findings.append(Finding(CHECK, "QUALITY-COMPLEXITY", "error", path, line, f"{message}{grown}"))
		elif not is_strict(path) and known.get(key, 0) > 0:
			known[key] -= 1
			findings.append(Finding(CHECK, "QUALITY-BASELINE", "review", path, line, message))
		else:
			findings.append(Finding(CHECK, "QUALITY-RUFF", "error", path, line, message))
	return findings, measured


def read_reasons() -> Dict[str, str]:
	"""The one-line reason recorded for each file whose complexity limit was accepted by hand (`--accept-complexity`)."""
	if not BASELINE.is_file():
		return {}
	return {str(path): str(reason) for path, reason in json.loads(BASELINE.read_text(encoding="utf-8")).get("reasons", {}).items()}


def write_baseline(entries: Dict[str, Dict[str, int]], reasons: Optional[Dict[str, str]] = None) -> None:
	"""Write the baseline with LF endings on every platform; `write_text` would write CRLF on Windows."""
	kept = {path: reason for path, reason in sorted((read_reasons() if reasons is None else reasons).items()) if path in entries}
	document: Dict[str, Any] = {"ruff": RUFF, "entries": entries}
	if kept:
		document["reasons"] = kept
	text = json.dumps(document, indent=1, sort_keys=True) + "\n"
	BASELINE.write_bytes(text.encode("utf-8"))


def recordable(measured: Dict[str, Dict[str, int]]) -> Dict[str, Dict[str, int]]:
	"""Keep the baseline entries a file may carry: everything for ordinary files, ratchet codes for strict files."""
	return {path: {k: v for k, v in sorted(entries.items()) if not is_strict(path) or k.split(" ", 1)[0] in RATCHET_CODES}
		for path, entries in sorted(measured.items())
		if not is_strict(path) or any(key.split(" ", 1)[0] in RATCHET_CODES for key in entries)}


def adopt(findings: List[Finding], measured: Dict[str, Dict[str, int]], baseline: Dict[str, Dict[str, int]]) -> int:
	"""Record the findings of files the baseline has never seen; refuse strict defects and type errors."""
	new = {path for path in measured if path not in baseline}
	blocking = [f for f in findings if f.level == "error" and f.path in new
		and (f.rule == "QUALITY-TYPE" or (is_strict(f.path) and f.rule != "QUALITY-COMPLEXITY"))]
	if blocking:
		print_findings(CHECK, blocking)
		print(f"{CHECK}: nothing adopted; fix the errors above first")
		return 1
	added = recordable({path: measured[path] for path in new})
	merged = {**baseline, **added}
	write_baseline(dict(sorted(merged.items())))
	print(f"{CHECK}: adopted {sum(len(v) for v in added.values())} entries from {len(added)} file(s) into {relative(BASELINE)}")
	return 0


def accept_complexity(findings: List[Finding], measured: Dict[str, Dict[str, int]], baseline: Dict[str, Dict[str, int]], reason: str) -> int:
	"""Raise the recorded complexity limits to what the errors measure, each file with a reason; any other error blocks it."""
	errors = [f for f in findings if f.level == "error"]
	other = [f for f in errors if f.rule != "QUALITY-COMPLEXITY"]
	if other:
		print_findings(CHECK, other)
		print(f"{CHECK}: nothing accepted; fix the errors above first")
		return 1
	merged = {path: dict(entries) for path, entries in baseline.items()}
	reasons = read_reasons()
	files = sorted({f.path for f in errors})
	for path in files:
		keys = {key: value for key, value in measured[path].items() if key.split(" ", 1)[0] in RATCHET_CODES}
		merged.setdefault(path, {}).update(keys)
		names = sorted({key.split(" ", 1)[1] for key in keys if key.startswith("C901")})
		reasons[path] = reason + (f" ({', '.join(names)})" if names else "")
	write_baseline(dict(sorted(merged.items())), reasons)
	print(f"{CHECK}: accepted the complexity limits of {len(files)} file(s) into {relative(BASELINE)}")
	return 0


def main() -> int:
	parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
	parser.add_argument("--json", type=Path, help="also write the findings as JSON")
	parser.add_argument("--write-baseline", action="store_true", help="record the current findings; refused while errors remain")
	parser.add_argument("--adopt", action="store_true", help="record the findings of files the baseline has never seen")
	parser.add_argument("--accept-complexity", metavar="REASON", help="record the complexity errors (new or grown) as the limit, with this one-line reason per file; refused while any other error remains")
	add_arguments(parser)
	arguments = parser.parse_args()
	paths = requested_paths(arguments)
	if (arguments.write_baseline or arguments.adopt or arguments.accept_complexity) and paths:
		parser.error("--write-baseline, --adopt and --accept-complexity need the whole tree; omit --paths")
	baseline: Dict[str, Dict[str, int]] = json.loads(BASELINE.read_text(encoding="utf-8"))["entries"] if BASELINE.is_file() else {}
	baseline = {path: {normalise_key(key): value for key, value in entries.items()} for path, entries in baseline.items()}
	try:
		rows = ruff_findings(paths)
		findings, measured = evaluate(rows, baseline)
		findings += mypy_findings(paths)
	except ToolUnavailable as error:
		print(f"{CHECK}: could not run: {error}", file=sys.stderr)
		return 2
	if paths:
		findings = [f for f in findings if PathFilter(paths).matches(f.path)]
	findings.sort(key=lambda f: (f.path, f.line, f.rule, f.message))
	if arguments.adopt:
		return adopt(findings, measured, baseline)
	if arguments.accept_complexity:
		return accept_complexity(findings, measured, baseline, arguments.accept_complexity)
	if arguments.write_baseline:
		# The first baseline records every older finding, including strict files' complex functions;
		# after that, and always for strict defects and type errors, an error blocks the write.
		blocking = [f for f in findings if f.level == "error" and (BASELINE.is_file() or f.rule == "QUALITY-TYPE"
			or (is_strict(f.path) and f.rule != "QUALITY-COMPLEXITY"))]
		if blocking:
			print_findings(CHECK, blocking)
			print(f"{CHECK}: baseline not written; fix the errors above first")
			return 1
		recorded = recordable(measured)
		write_baseline(recorded)
		print(f"{CHECK}: wrote {relative(BASELINE)} with {sum(len(v) for v in recorded.values())} entries")
		return 0
	print_findings(CHECK, findings)
	if arguments.json:
		merge_json(arguments.json, findings, LEVELS)
	return exit_code(findings, arguments.fail_on)


if __name__ == "__main__":
	raise SystemExit(main())
