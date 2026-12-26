#!/usr/bin/env python3
"""Single read-only entry point for the repository checks.

	python -B .tools/check.py quick                      # changed and untracked paths from git
	python -B .tools/check.py quick --paths events/x.txt localisation/english/x.yml
	python -B .tools/check.py changed                    # like quick, plus findings elsewhere that name what you changed
	python -B .tools/check.py full                       # whole repository
	python -B .tools/check.py full --json .tmp/checks/full.json
	python -B .tools/check.py doctor                     # what the checks need on this machine, and how to fix it
	python -B .tools/check.py setup                      # install what is missing, run the synchronizers, then doctor
	python -B .tools/check.py setup --git-hook           # also add an optional pre-commit check of generated files
	python -B .tools/check.py plan                       # the planning round of a big request and the autonomy level (audits/mod_plan.py)
	python -B .tools/check.py game-load record --log <file>   # the mod's error.log lines after a game start (audits/game_load.py)
	python -B .tools/check.py gate                       # may a whole-mod build stop? (docs/mod/ledger.json; see audits/mod_gate.py)
	python -B .tools/check.py model-ceiling              # no agent pins a model above sonnet and the ceiling hooks are registered
	python -B .tools/check.py map-guard                  # a map write passes the baseline of a full map inspect (audits/map_guard.py)
	python -B .tools/check.py tool-writes --record <path>... --tool <name>   # record a write-tool write by hand (clients without hooks)
	python -B .tools/check.py checkpoint-guard           # no write while a checkpoint reply is unrecorded (audits/checkpoint_guard.py)

One run at a time for a mod, at low priority: a second caller waits, and a check whose files did not change
since the last run is answered from that run. What a check read out of one file is kept in
`.hoi4-agent/check-cache/` (`lib/modindex.py`); `HOI4_CHECK_CACHE=0` reads everything again.

`quick` runs only the checks whose inputs the changed paths can affect and reports only
findings located in those paths. `full` runs every check over the whole repository. Both print
errors one per line (`path:line: level RULE message`), then one summary line per check;
`quick` and `--verbose` also print warnings. Review candidates are counted on the console and
listed only in the `--json` report.

A check that did not run has no counts: its line reads `not run` with the reason, and a last
`checks:` line says how many did not run and why. That is never a pass. The `--json` report lists
them under `not_run`.

Exit codes: 0 no errors, 1 errors found, 2 a check could not run or the arguments were invalid.
An `optional` check whose service or tool is unavailable does not change the exit code, unless
`--require-all` (or `HOI4_KIT_REQUIRE_ALL_CHECKS=1`) is given: then it exits 2 like any check that could
not run. The Validate workflow gives it, so a check that cannot run in CI fails the job instead of going quiet.
The command never edits tracked files; the checks it starts write only to temporary folders and
to the `--json` destination.

Checks (rule ids and levels are defined by each tool; see `.tools/lib/report.py`):

- localisation     `audits/audit_localisation_static.py`   localisation integrity and key wiring
- asset-wiring     `audits/audit_asset_wiring_static.py`   sprite, texture and implicit GFX lookups
- script-rules     `audits/audit_script_rules.py`          `<=`/`>=`, unary minus, scripted-localisation format codes
- load-rules       `audits/audit_load_rules.py`            what the game rejects at load and the other checks pass: a byte order
                   mark in a `common/` script file, scripted-effect or trigger arguments (`$NAME$`, `name = { A = 1 }`),
                   `supported_version="1.*"`, `hidden = yes` in an idea, a new country with no name list or bookmark
- compat-rules     `audits/audit_compat_rules.py`          avoidable fragility beside other mods (warnings and review only): a copied
                   base-game file, a tag or state ID named without need, a vanilla ideology outside an adapter, a fixed grant
- gui-rules        `audits/audit_gui_rules.py`             interface engine rules a render does not show: a text box
                   with an extended scrollbar, quoted lower-case words, the event window's Description and
                   picture places, negative sizes read as the parent's size, a script name no
                   window element has (hoi4-scripted-gui)
- previews         `preview/preview.py`                    a window file that is not committed has a render that passed
                   its quality review after the change (the Claude Code Stop hook also covers this session's commits)
- tool-writes      `audits/tool_writes.py`                 a new or changed events, ideas, characters, decisions, technologies, focus,
                   localisation or country-history file was written by an Agent Tools write tool (recorded by the
                   PostToolUse hook in `.hoi4-agent/tool-writes.jsonl`) or is listed with a reason in `docs/mod/hand-edits.md`
- gfx              `gfx/gfx.py audit`                      frame strips, flag ladder, achievement size, runtime binaries,
                   profiled icon families and report-image provenance
- shelf            `audits/audit_shelf.py`                 vanilla reference shelf, its catalog and documents, and the 40
                   hoi4-imagegen family ids in `gfx/profiles.json` (needs no game)
- lessons          `learn/learn.py rules`                  the check rules in `docs/mod/lessons.md` (forbidden or required text in a
                   path glob), which the agent wrote after a mistake; nothing to run without that file
- guidance         `sync/check_guidance_size.py`           single-read ceiling, plus the context budget in the source package
- generators       `sync/generators.py --check`            every generated file listed in `sync/generators.json`
- tests            maintained tests in `.tools/`, the 3D pipeline suite in `.tools/3d_pipeline/tests/` and in skill
                   `tools/tests/` folders (full, or quick when they change)
- quality          `quality.py`                            ruff defects, complexity ratchet and mypy --strict for the
                   tooling (skipped with a notice when uv is not installed)
- script-validate  `audits/validate_scripts_mcp.py`        HOI4 Agent Tools script validation of changed files (quick
                   only; skipped with a notice when the MCP server cannot start)

`gate` is the completion gate of a whole-mod build (`audits/mod_gate.py`, the `hoi4-new-mod` skill): it reads the feature
ledger in `docs/mod/ledger.json`, runs `quick` and, once every feature has passed, the game-reading checks over the
whole mod, and exits 0 when the build may stop, 1 while work is open, 2 when the ledger cannot be read. Without a
ledger it exits 0. `gate --next` prints the session-start routine, and `gate --hook stop|session-start|prompt` are the
Claude Code hook adapters in `.claude/settings.json`.

`model-ceiling` (`audits/model_ceiling.py`) is the model rule of D-170: a helper an agent starts (a subagent, a new session, an
orchestrator) never runs on a higher model than the one the user's chat started on. Its `--hook session-start|pre-tool`
adapters record the chat's model and refuse a higher start; without `--hook` it checks the shipped agents and hooks.

The localisation, asset-wiring and gfx checks read the installed game, found through `HOI4_GAME_DIR`,
`.tools/local_settings.json` or the Steam libraries (`.tools/lib/game.py`); without it they exit 2.
`doctor` reports the game folder with every other requirement.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import ModuleType
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

from lib import doctor, interpreter, modindex, setup
from lib.checkrun import changed_names, lower_priority, one_run, referring, within
from lib.game import game_dir
from lib.report import LEVELS, Finding, format_finding, relative, to_json

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS = REPO_ROOT / ".tools"
TEST_TIMEOUT_SECONDS = 600
AUDIT_TIMEOUT_SECONDS = 900
# These read the whole mod whatever the paths are, so their whole result is kept and filtered here.
WHOLE_CHECKS = {"localisation", "asset-wiring"}
# Their findings depend on the mod's files and the game only, so an unchanged mod gives the same answer.
REUSABLE_CHECKS = WHOLE_CHECKS | {"script-rules", "load-rules", "compat-rules", "gui-rules", "gfx", "shelf", "lessons"}
HEAVY_CHECK = threading.Lock()  # one whole-mod reader at a time in a quick run, for the memory
SNAPSHOT: Dict[str, str] = {}  # the file list of this run, handed to the report tools

# Maintained unittest files; each runs through `unittest discover` in its own folder.
TEST_PATTERNS = (
	".tools/tests/test_*.py",
	".tools/gfx/test_*.py",
	".tools/3d_pipeline/tests/test_*.py",
	".claude/skills/*/tools/tests/test_*.py",
	".claude/skills/*/tests/test_*.py",
)


class Check(NamedTuple):
	name: str
	inputs: Tuple[str, ...]  # path prefixes (folders end in `/`) whose change makes `quick` run the check
	quick: bool
	run: Callable[[Optional[List[str]]], Tuple[List[Finding], Optional[str]]]


Runner = Callable[[Optional[List[str]]], Tuple[List[Finding], Optional[str]]]


class Skipped(str):
	"""Why an optional check did not run. It is reported like any other, but it does not change the exit status."""


def run_report_tool(name: str, script: str, extra: Sequence[str] = (), optional: bool = False) -> Runner:
	"""Run a tool that writes the shared `findings` JSON and return its findings.

	`extra` arguments come first, so a subcommand such as `gfx.py audit` works. An `optional`
	tool that exits 2 (its service is unavailable) is reported as not run instead of failing.
	"""

	def runner(paths: Optional[List[str]]) -> Tuple[List[Finding], Optional[str]]:
		with tempfile.TemporaryDirectory(prefix="hoi4_check_") as folder:
			destination = Path(folder) / "report.json"
			command = [sys.executable, "-B", str(TOOLS / script), *extra, "--json", str(destination), "--fail-on", "none"]
			if paths:
				# A path list can exceed the Windows command-line limit, so it travels in a file.
				listing = Path(folder) / "paths.txt"
				listing.write_text("\n".join(paths), encoding="utf-8")
				command += ["--paths-from", str(listing)]
			try:
				completed = subprocess.run(command, cwd=REPO_ROOT, capture_output=True, text=True,
					encoding="utf-8", errors="replace", timeout=AUDIT_TIMEOUT_SECONDS,
					# A tool prints the mod's names; through a pipe on Windows that stops it at the first letter outside the code page.
					env={**os.environ, "PYTHONIOENCODING": "utf-8", **SNAPSHOT})
			except subprocess.TimeoutExpired:
				return [], f"{script} timed out after {AUDIT_TIMEOUT_SECONDS} s"
			if completed.returncode != 0 or not destination.exists():
				tail = (completed.stderr or completed.stdout).strip().splitlines()[-3:]
				# The tools open their own messages with the check's name, which the report line already has.
				reason = " | ".join(re.sub(rf"^{re.escape(name)}: (could not run: )?", "", line) for line in tail)
				if optional and completed.returncode == 2:
					return [], Skipped(reason)
				return [], f"{script} exited {completed.returncode}: {reason}"
			payload = json.loads(destination.read_text(encoding="utf-8"))
		return [Finding(**row) for row in payload.get("findings", [])], None

	return runner


def run_guidance(paths: Optional[List[str]]) -> Tuple[List[Finding], Optional[str]]:
	"""Map `check_guidance_size.py` output onto findings."""
	completed = subprocess.run([sys.executable, "-B", str(TOOLS / "sync" / "check_guidance_size.py")],
		cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
	findings = []
	for line in completed.stdout.splitlines():
		over = re.match(r"OVER: (.+?) is ([\d,]+) bytes .*the limit is ([\d,]+) bytes", line)
		if over:
			findings.append(Finding("guidance", "GUIDE-SIZE", "error", relative(over.group(1)), 0,
				f"{over.group(2)} bytes exceeds the {over.group(3)}-byte ceiling in .tools/sync/read_limits.json"))
		description = re.match(r"DESCRIPTION: (\S+) (.+)", line)
		if description:
			findings.append(Finding("guidance", "GUIDE-DESC", "error", relative(description.group(1)), 0, description.group(2)))
		unreachable = re.match(r"UNREACHABLE: (\S+) (.+)", line)
		if unreachable:
			findings.append(Finding("guidance", "GUIDE-REACH", "error", relative(unreachable.group(1)), 0, unreachable.group(2)))
	if completed.returncode not in (0, 1) or (completed.returncode == 1 and not findings):
		tail = (completed.stderr or completed.stdout).strip().splitlines()[-3:]
		return findings, f"check_guidance_size.py exited {completed.returncode}: {' | '.join(tail)}"
	# Tripo, RunPod and Meshy links in docs and agent texts carry the referral code (check_referral_links.py).
	referral = subprocess.run([sys.executable, "-B", str(TOOLS / "sync" / "check_referral_links.py")],
		cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
	for line in referral.stdout.splitlines():
		plain = re.match(r"REFERRAL: (\S+?):(\d+) (.+)", line)
		if plain:
			findings.append(Finding("guidance", "GUIDE-REFERRAL", "error", plain.group(1), int(plain.group(2)), plain.group(3)))
	if referral.returncode not in (0, 1):
		return findings, f"check_referral_links.py exited {referral.returncode}"
	return findings, None


def load_runner() -> ModuleType:
	"""Load `.tools/sync/generators.py`, the one runner for every generator listed in `generators.json`."""
	script = TOOLS / "sync" / "generators.py"
	spec = importlib.util.spec_from_file_location("hoi4_generators", script)
	if spec is None or spec.loader is None or not script.is_file():
		raise FileNotFoundError(".tools/sync/generators.py is missing")
	module = importlib.util.module_from_spec(spec)
	sys.modules[spec.name] = module
	spec.loader.exec_module(module)
	return module


def run_previews(paths: Optional[List[str]]) -> Tuple[List[Finding], Optional[str]]:
	"""A changed window file needs a reviewed render (`preview/preview.py`). The same rule as its Claude Code Stop hook,
	here for every client, because Codex and other clients run no hooks."""
	script = TOOLS / "preview" / "preview.py"
	spec = importlib.util.spec_from_file_location("hoi4_preview", script)
	if spec is None or spec.loader is None or not script.is_file():
		return [], ".tools/preview/preview.py is missing"
	module = importlib.util.module_from_spec(spec)
	sys.modules[spec.name] = module
	try:
		spec.loader.exec_module(module)
		found = module.check_findings(REPO_ROOT, paths)
	except Exception as error:  # noqa: BLE001 - report any failure as a check that could not run
		return [], f"previews: {error}"
	return [Finding("previews", "PREVIEW-WINDOW-UNREVIEWED", "error", path, 0, message) for path, message in found], None


def run_tool_writes(paths: Optional[List[str]]) -> Tuple[List[Finding], Optional[str]]:
	"""A mod file of a covered type needs an Agent Tools write tool or a `docs/mod/hand-edits.md` line (`audits/tool_writes.py`)."""
	from audits import tool_writes
	rows, note = tool_writes.check_findings(REPO_ROOT, paths)
	findings = [Finding("tool-writes", rule, level, path, 0, message) for rule, level, path, message in rows]
	if note:
		findings.append(Finding("tool-writes", "WRITE-BYPASS-SKIPPED", "review", ".mcp.json", 0, f"not checked: {note}"))
	return findings, None


def run_mcp_paths(paths: Optional[List[str]]) -> Tuple[List[Finding], Optional[str]]:
	"""Each MCP server in `.mcp.json` points at files that exist (`audits/mcp_paths.py`)."""
	from audits import mcp_paths
	return [Finding("mcp-paths", rule, level, path, 0, message) for rule, level, path, message in mcp_paths.check_findings(REPO_ROOT, paths)], None


def generator_prefixes() -> Tuple[str, ...]:
	"""Path prefixes of every generator input and output, so `quick` knows when to run the generators check."""
	try:
		data = json.loads((TOOLS / "sync" / "generators.json").read_text(encoding="utf-8"))
		patterns = [pattern for row in data["generators"] if row.get("kind", "generate") == "generate"
			for key in ("inputs", "outputs") for pattern in row.get(key, ())]
	except (OSError, ValueError, KeyError, TypeError, AttributeError):
		patterns = []  # the check itself then reports the broken registry
	return tuple(sorted({re.split(r"[*?{]", pattern, maxsplit=1)[0] for pattern in patterns} | {".tools/"}))


def run_generators(paths: Optional[List[str]]) -> Tuple[List[Finding], Optional[str]]:
	"""Check that every generated file equals what its generator writes from the current sources."""
	runner = load_runner()
	entries = [entry for entry in runner.load_registry(REPO_ROOT) if entry.kind == "generate"]
	outcomes = runner.run(REPO_ROOT, paths or None, check=True, entries=entries)
	findings: List[Finding] = []
	failures: List[str] = []
	for outcome in outcomes:
		entry = outcome.entry
		if outcome.status == 1:
			findings += [Finding("generators", "GEN-STALE", "error", (entry.sources or (entry.script,))[0], 0,
				f"{entry.label}: out of date ({detail}); rerun `python .tools/sync/generators.py`") for detail in outcome.problems]
		elif outcome.status != 0:
			failures.append(f"{entry.script} exited {outcome.code}: {' | '.join(outcome.problems)}")
	if not paths and not outcomes:
		failures.append("no generator in .tools/sync/generators.json has its canonical sources in this folder")
	return findings, "; ".join(failures) or None


GIT_HOOK_MARKER = "check.py setup --git-hook"
GIT_HOOK = f"""#!/bin/sh
# Written by `python .tools/{GIT_HOOK_MARKER}`. It stops a commit whose staged canonical files
# have stale generated copies. Delete this file to turn the check off.
sh .tools/py.sh -B .tools/sync/generators.py --check --staged
status=$?
if [ "$status" -eq 127 ]; then
	echo "pre-commit: Python was not found, so generated files were not checked." >&2
	exit 0
fi
if [ "$status" -ne 0 ]; then
	echo "pre-commit: regenerate with 'python .tools/sync/generators.py', stage the result and commit again." >&2
fi
exit "$status"
"""


def finish_setup() -> int:
	"""After the shared setup steps: run every registered generator, then confirm nothing is stale."""
	try:
		runner = load_runner()
		entries = runner.load_registry(REPO_ROOT)
		written = runner.run(REPO_ROOT, None, check=False, entries=entries)
		checked = runner.run(REPO_ROOT, None, check=True, entries=entries)
	except Exception as error:  # noqa: BLE001 - every failure is reported on the setup line and in the exit status
		print(f"setup: generators: could not run: {type(error).__name__}: {error}")
		return 2
	for outcome in written + checked:
		if outcome.status != 0:
			print(f"setup: generators: {outcome.entry.id} {outcome.state}: {' | '.join(outcome.problems)}")
	worst = max((outcome.status for outcome in written + checked), default=2)
	if worst == 0:
		print(f"setup: generators: {len(checked)} entries in sync")
		return 0
	if not checked:
		print("setup: generators: no generator in .tools/sync/generators.json has its canonical sources in this folder")
	return 1 if worst == 1 else 2


def install_git_hook() -> int:
	"""Write the optional pre-commit check (never through `core.hooksPath`, which HOI4 Agentic Setup refuses)."""
	hooks_path = subprocess.run(["git", "config", "core.hooksPath"], cwd=REPO_ROOT, capture_output=True, text=True)
	if hooks_path.stdout.strip():
		print("setup: git hook: core.hooksPath is set, so nothing was written; HOI4 Agentic Setup does not support it")
		return 1
	found = subprocess.run(["git", "rev-parse", "--git-path", "hooks/pre-commit"], cwd=REPO_ROOT, capture_output=True, text=True)
	if found.returncode != 0:
		print("setup: git hook: this folder is not a Git repository; nothing was written")
		return 1
	path = (REPO_ROOT / found.stdout.strip()).resolve()
	if path.is_file() and GIT_HOOK_MARKER not in path.read_text(encoding="utf-8", errors="replace"):
		print(f"setup: git hook: {path} exists and was not written by this command, so it was left alone; "
			"add `sh .tools/py.sh -B .tools/sync/generators.py --check --staged` to it yourself")
		return 1
	path.parent.mkdir(parents=True, exist_ok=True)
	with path.open("w", encoding="utf-8", newline="\n") as handle:
		handle.write(GIT_HOOK)
	path.chmod(0o755)
	print(f"setup: git hook: pre-commit check of generated files written to {path}")
	return 0


def discover_tests() -> List[str]:
	found: Set[str] = set()
	for pattern in TEST_PATTERNS:
		found.update(path.relative_to(REPO_ROOT).as_posix() for path in REPO_ROOT.glob(pattern) if path.is_file())
	return sorted(found)


def run_one_test(test: str) -> Optional[Finding]:
	folder, name = test.rsplit("/", 1)
	command = [sys.executable, "-B", "-m", "unittest", "discover", "-s", folder, "-p", name]
	try:
		completed = subprocess.run(command, cwd=REPO_ROOT, capture_output=True, text=True,
			encoding="utf-8", errors="replace", timeout=TEST_TIMEOUT_SECONDS)
	except subprocess.TimeoutExpired:
		return Finding("tests", "TEST-TIMEOUT", "error", test, 0, f"did not finish within {TEST_TIMEOUT_SECONDS} s")
	if completed.returncode == 0:
		return None
	lines = [line for line in (completed.stderr + completed.stdout).strip().splitlines() if line.strip()]
	return Finding("tests", "TEST-FAILED", "error", test, 0, f"exit {completed.returncode}: {lines[-1].strip() if lines else 'no output'}")


def run_tests(paths: Optional[List[str]]) -> Tuple[List[Finding], Optional[str]]:
	tests = discover_tests()
	with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as pool:
		results = list(pool.map(run_one_test, tests))
	return [finding for finding in results if finding], None


CHECKS = (
	Check("localisation", ("localisation/", "events/", "common/", "interface/", "history/", "map/"), True,
		run_report_tool("localisation", "audits/audit_localisation_static.py")),
	Check("asset-wiring", ("gfx/", "interface/", "common/", "events/", "history/", "localisation/"), True,
		run_report_tool("asset-wiring", "audits/audit_asset_wiring_static.py")),
	Check("script-rules", ("common/", "events/", "history/"), True,
		run_report_tool("script-rules", "audits/audit_script_rules.py")),
	Check("load-rules", ("common/", "events/", "history/", "descriptor.mod"), True,
		run_report_tool("load-rules", "audits/audit_load_rules.py")),
	Check("compat-rules", ("common/", "events/", "history/", "interface/", "map/"), True,
		run_report_tool("compat-rules", "audits/audit_compat_rules.py")),
	Check("gui-rules", ("interface/", "common/scripted_guis/"), True,
		run_report_tool("gui-rules", "audits/audit_gui_rules.py")),
	Check("previews", ("interface/",), True, run_previews),
	Check("mcp-paths", (".mcp.json",), True, run_mcp_paths),
	Check("tool-writes", ("common/", "events/", "history/", "localisation/", "docs/mod/hand-edits.md", ".hoi4-agent/"), True,
		run_tool_writes),
	Check("gfx", ("gfx/", "interface/", "sound/", "music/"), True,
		run_report_tool("gfx", "gfx/gfx.py", ("audit",))),
	Check("shelf", (".claude/skills/hoi4-feature-assets/assets/", ".tools/gfx/", ".tools/audits/audit_shelf.py"), True,
		run_report_tool("shelf", "audits/audit_shelf.py")),
	Check("lessons", ("common/", "events/", "history/", "interface/", "localisation/", "gfx/", "map/", "sound/", "music/", "docs/mod/lessons.md"), True,
		run_report_tool("lessons", "learn/learn.py", ("rules",))),
	Check("guidance", ("CLAUDE.md", "AGENTS.md", "CLAUDE_template.md", "AGENTS_template.md", ".claude/", ".tools/sync/", "docs/", "README.md"), True,
		run_guidance),
	Check("generators", generator_prefixes(), True, run_generators),
	Check("tests", (".tools/", ".claude/skills/"), True, run_tests),
	# Ruff and mypy through uvx; skipped with a notice when uv is not installed.
	Check("quality", (".tools/", ".claude/skills/"), True,
		run_report_tool("quality", "quality.py", optional=True)),
	# Changed-file validation through the HOI4 Agent Tools MCP server; quick only, because a
	# whole-repository pass would validate thousands of files one call at a time.
	Check("script-validate", ("common/", "events/", "history/"), True,
		run_report_tool("script-validate", "audits/validate_scripts_mcp.py", optional=True)),
)
QUICK_ONLY = {"script-validate"}


def changed_paths() -> List[str]:
	"""Return changed, staged and untracked paths reported by git."""
	try:
		completed = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all", "-z"], cwd=REPO_ROOT,
			capture_output=True)
	except OSError:
		completed = None
	if completed is None or completed.returncode != 0:
		print("quick: git cannot list the changed files (this folder may not be a Git repository). Run `git init`, "
			"name the files with --paths, or run `check.py full`.", file=sys.stderr)
		raise SystemExit(2)
	paths = []
	entries = completed.stdout.decode("utf-8", errors="replace").split("\0")
	index = 0
	while index < len(entries):
		entry = entries[index]
		index += 1
		if len(entry) < 4:
			continue
		paths.append(entry[3:])
		if entry[0] in "RC":
			index += 1  # the rename source follows as its own entry
	return sorted(set(paths))


def selected_checks(mode: str, paths: Sequence[str], only: Optional[Sequence[str]]) -> List[Check]:
	chosen = []
	for check in CHECKS:
		if only and check.name not in only:
			continue
		if mode == "full":
			if check.name not in QUICK_ONLY:
				chosen.append(check)
		elif check.quick and any(path.startswith(prefix) for path in paths for prefix in check.inputs):
			chosen.append(check)
	return chosen


def run_checks(checks: Sequence[Check], paths: Optional[List[str]], quick: bool) -> Tuple[List[Tuple[List[Finding], Optional[str]]], Dict[str, List[Finding]]]:
	"""Every check's outcome for `paths`, and the whole result of each check that reads the whole mod."""
	lower_priority()
	whole: Dict[str, List[Finding]] = {}
	with one_run(REPO_ROOT), tempfile.TemporaryDirectory(prefix="hoi4_index_") as folder:
		results = modindex.Store(REPO_ROOT, "results", [__file__])
		stamp = ""
		if any(check.name in REUSABLE_CHECKS for check in checks):
			listing = Path(folder) / "files.pickle"
			current = modindex.save_snapshot(REPO_ROOT, listing)
			SNAPSHOT[modindex.SNAPSHOT_VARIABLE] = str(listing)
			stamp = modindex.fingerprint(current) + modindex.game_version(game_dir())
		wanted = None if paths is None else frozenset(paths)

		def run_check(check: Check) -> Tuple[List[Finding], Optional[str]]:
			unfiltered = check.name in WHOLE_CHECKS
			asked = None if unfiltered or wanted is None else wanted
			key = (check.name, "" if asked is None else "\n".join(sorted(asked)))
			found = None
			if results.enabled and check.name in REUSABLE_CHECKS:
				row = results.rows.get(key)
				if row is not None and row[0] == stamp:
					found = [Finding(*item) for item in row[1]]
			if found is None:
				arguments = None if check.name == "tests" or asked is None and unfiltered else paths
				try:
					if quick and unfiltered:
						with HEAVY_CHECK:
							found, reason = check.run(arguments)
					else:
						found, reason = check.run(arguments)
				except Exception as error:  # noqa: BLE001 - a crashing check is reported as "could not run" (exit 2)
					return [], f"{type(error).__name__}: {error}"
				if reason is not None:
					return within(REPO_ROOT, found, paths) if unfiltered else found, reason
				if check.name in REUSABLE_CHECKS:
					results.rows[key] = (stamp, [tuple(item) for item in found])  # a store holds plain values only
					results.changed = True
			if unfiltered:
				whole[check.name] = found
			return (within(REPO_ROOT, found, paths) if unfiltered else found), None

		def run_all(group: Sequence[Check]) -> Dict[str, Tuple[List[Finding], Optional[str]]]:
			with ThreadPoolExecutor(max_workers=min(2 if quick else len(group), len(group)) or 1) as pool:
				return dict(zip((check.name for check in group), pool.map(run_check, group)))

		try:
			done = run_all([check for check in checks if check.name in REUSABLE_CHECKS])
		finally:
			SNAPSHOT.clear()
		results.save(prune=False)
	# Outside the lock: the tests and the other checks that are never reused would only make the next caller wait.
	done.update(run_all([check for check in checks if check.name not in REUSABLE_CHECKS]))
	return [done[check.name] for check in checks], whole


def add_referring(checks: Sequence[Check], outcomes: List[Tuple[List[Finding], Optional[str]]],
		whole: Dict[str, List[Finding]], paths: Sequence[str]) -> None:
	"""`changed`: add the findings elsewhere that name something the changed files hold or held."""
	names = changed_names(REPO_ROOT, paths)
	for index, check in enumerate(checks):
		findings, reason = outcomes[index]
		elsewhere = [finding for finding in referring(whole.get(check.name, []), names) if finding not in findings]
		outcomes[index] = (findings + elsewhere, reason)


def requested(arguments: argparse.Namespace) -> List[str]:
	"""Return the paths a quick run checks (given or changed in git); a full run checks everything."""
	if arguments.mode != "quick":
		return []
	return [relative(path) for path in arguments.paths] if arguments.paths else changed_paths()


def short_reason(reason: str) -> str:
	"""One clause of a reason, so that checks with the same cause read as one on the total line."""
	parts = reason.split(" | ")
	crashed = re.match(r"(\S+ exited (?!2:)-?\d+): ", parts[0])
	if crashed and len(parts) > 1:
		return f"{crashed.group(1)}: {parts[-1]}"  # a traceback's last line names the error
	return re.sub(r"^\S+ exited 2: ", "", parts[0]).split(". ")[0]


def summary_line(name: str, findings: Sequence[Finding], reason: Optional[str]) -> str:
	"""Counts for a check that ran. A check that did not run gets no counts, so it cannot read as clean."""
	counts = ", ".join(f"{sum(1 for f in findings if f.level == level)} {level}" for level in LEVELS)
	if reason is None:
		return f"{name}: {counts}"
	if findings:
		return f"{name}: {counts} (incomplete: {reason})"
	return f"{name}: not run{' (optional)' if isinstance(reason, Skipped) else ''}: {reason}"


def total_line(total: int, not_run: Dict[str, str]) -> str:
	causes: Dict[str, List[str]] = {}
	for name, reason in not_run.items():
		causes.setdefault(short_reason(reason), []).append(name)
	listed = " | ".join(f"{', '.join(names)}: {cause}" for cause, names in causes.items())
	return f"checks: {total - len(not_run)} of {total} ran, {len(not_run)} did not run (not a pass): {listed}"


def print_report(checks: Sequence[Check], outcomes: Sequence[Tuple[List[Finding], Optional[str]]],
		all_findings: List[Finding], shown: Tuple[str, ...]) -> Dict[str, str]:
	"""Print the shown findings, one summary line per check, and how many did not run and why; return those."""
	for finding in sorted(all_findings, key=lambda f: (f.path, f.line, f.rule, f.message)):
		if finding.level in shown:
			print(format_finding(finding))
	not_run: Dict[str, str] = {}
	for check, (findings, reason) in zip(checks, outcomes):
		print(summary_line(check.name, findings, reason))
		if reason is not None:
			not_run[check.name] = reason
	if not_run:
		print(total_line(len(checks), not_run))
	if any(not isinstance(reason, Skipped) for reason in not_run.values()):
		print("Run `python -B .tools/check.py setup` to install and configure what this machine is missing (`doctor` only reports it).")
	return not_run


# Modes that need no packages and run as hooks (the Stop hook at every turn's end, the tool hooks at every call), so they
# skip the virtual-environment relaunch: the completion gate, the planning round and autonomy level, the model ceiling,
# and the map write guard (a map write hands back the baseline of a full map inspect).
HOOK_MODES = {"gate": "mod_gate", "plan": "mod_plan", "model-ceiling": "model_ceiling", "map-guard": "map_guard",
	"game-load": "game_load", "checkpoint-guard": "checkpoint_guard", "tool-writes": "tool_writes",
	"picture-guard": "picture_guard"}


def main() -> int:
	module_name = HOOK_MODES.get(sys.argv[1] if len(sys.argv) > 1 else "")
	if module_name:
		import importlib
		module = importlib.import_module(f"audits.{module_name}")
		return int(module.main(sys.argv[2:]))
	for stream in (sys.stdout, sys.stderr):  # a finding can name a letter the console's code page lacks
		if hasattr(stream, "reconfigure"):
			stream.reconfigure(errors="replace")
	relaunched = setup.relaunch_in_project_venv(REPO_ROOT, sys.argv)
	if relaunched is not None:
		return relaunched
	parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
	parser.add_argument("mode", choices=("quick", "changed", "full", "doctor", "setup", "gate", "plan", "model-ceiling", "map-guard", "game-load", "checkpoint-guard", "tool-writes", "picture-guard"))
	parser.add_argument("--paths", nargs="+", metavar="PATH", help="quick: check these paths instead of the git changes")
	parser.add_argument("--only", nargs="+", choices=[check.name for check in CHECKS], help="run only these checks")
	parser.add_argument("--json", type=Path, help="write every finding, including review candidates, to this file")
	parser.add_argument("--verbose", action="store_true", help="also print warnings in full mode")
	parser.add_argument("--require-all", action="store_true", help="a check that cannot run fails, optional ones included (CI)")
	parser.add_argument("--save-game-dir", type=Path, metavar="FOLDER", help="doctor, setup: record this machine's game folder")
	parser.add_argument("--no-install", action="store_true", help="setup: report missing Python packages instead of installing them")
	parser.add_argument("--git-hook", action="store_true", help="setup: also write an optional pre-commit check of generated files")
	arguments = parser.parse_args()
	changed, arguments.mode = arguments.mode == "changed", arguments.mode.replace("changed", "quick")

	if arguments.mode == "doctor":
		from audits import mod_gate  # the Agent Tools that really starts, asked for its version (kit-only, not shared)
		return doctor.run(REPO_ROOT, (mod_gate.agent_tools_version_item(REPO_ROOT),), arguments.save_game_dir)
	if arguments.mode == "setup":
		status = setup.run(REPO_ROOT, arguments.save_game_dir, not arguments.no_install)
		synced = finish_setup()
		hooked = install_git_hook() if arguments.git_hook else 0
		return status or synced or hooked

	if arguments.mode == "full" and arguments.paths:
		parser.error("--paths applies to quick mode only")
	paths = requested(arguments)
	if arguments.mode == "quick" and not paths:
		print("quick: no changed paths")
		return 0
	checks = selected_checks(arguments.mode, paths, arguments.only)
	if not checks:
		print(f"quick: no check reads the {len(paths)} changed path(s)")
		return 0

	outcomes, whole = run_checks(checks, paths or None, arguments.mode == "quick")
	if changed:
		add_referring(checks, outcomes, whole, paths)

	all_findings: List[Finding] = []
	failures: List[str] = []
	require_all = arguments.require_all or os.environ.get("HOI4_KIT_REQUIRE_ALL_CHECKS") == "1"
	# Tests, guidance limits and projections are repository-wide contracts, so their findings are never path-filtered.
	for check, (findings, failure) in zip(checks, outcomes):
		all_findings.extend(findings)
		if failure is not None and (require_all or not isinstance(failure, Skipped)):
			failures.append(f"{check.name}: could not run: {failure}")

	shown = ("error", "warning") if arguments.mode == "quick" or arguments.verbose else ("error",)
	not_run = print_report(checks, outcomes, all_findings, shown)

	if arguments.json:
		arguments.json.parent.mkdir(parents=True, exist_ok=True)
		arguments.json.write_text(json.dumps({
			"mode": arguments.mode,
			"paths": paths,
			"checks": [check.name for check in checks],
			"failures": failures,
			"not_run": not_run,
			"findings": to_json(sorted(all_findings, key=lambda f: (f.check, f.path, f.line, f.rule, f.message))),
		}, indent=2, sort_keys=True), encoding="utf-8")
	return finish(arguments.mode, failures, all_findings, not_run)


def finish(mode: str, failures: List[str], findings: List[Finding], not_run: Dict[str, str]) -> int:
	"""Print the result line and return the exit code: 2 when a required check could not run, 1 on an error, else 0."""
	errors = sum(1 for finding in findings if finding.level == "error")
	code = 2 if failures else 1 if errors else 0
	print(result_line(mode, code, errors, len(not_run)))
	return code


def result_line(mode: str, code: int, errors: int, not_run: int) -> str:
	"""The last line of a run: the result and the exit code, so output cut to its tail (`| tail`) still shows them,
	because a pipe reports the exit code of its last command, not this one."""
	# No error count when nothing was found and a check did not run: "0 errors" would read as a pass.
	parts = [f"{errors} error{'s' if errors != 1 else ''}"] if errors or not not_run else []
	if not_run:
		parts.append(f"{not_run} check{'s' if not_run != 1 else ''} did not run")
	verdict = "FAILED" if code else "INCOMPLETE (a check that did not run is not a pass)" if not_run else "PASSED"
	return f"check.py {mode}: {verdict}, exit {code}: " + ", ".join(parts)


if __name__ == "__main__":
	handed_over = interpreter.hand_over(__file__, sys.argv[1:])
	raise SystemExit(main() if handed_over is None else handed_over)
