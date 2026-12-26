# Repository tools

This directory contains maintained tooling that supports multiple HOI4 implementation surfaces, protects a shared contract, or provides a required runtime adapter, bootstrap, or synchronizer.
It is not storage for generated output, temporary experiments, editor state, Python bytecode, logs, provider artifacts, or copied dependencies that can be resolved from a verified lock.

## Retention rules

Keep a tool here when it validates or generates shared source-of-truth artifacts, enforces a repository-wide contract, or is a maintained runtime entry point used by the reusable workflow.
Move or remove one-time migrations, superseded generators, feature-local evidence, temporary reports, caches, and unreferenced presets.
Before retiring a tool, search its filename, module name, generated headers, and output signatures across project instructions, skills, agent definitions, docs, configuration, runtime source, and Git history. Preserve uncertain or recently active tooling until its owner and replacement are clear.

## Supported tools

### Repository checks

`check.py` is the single read-only entry point for mechanical questions about a mod: run `python -B .tools/check.py quick` on the files you changed before review and `python -B .tools/check.py full` at the end of a large task. `quick` takes the changed paths from Git (or `--paths`), runs only the checks those paths can affect and reports only findings in them; `changed` is `quick` plus the errors and warnings elsewhere whose message names something in the changed lines, such as a removed text key that a script still asks for; `full` runs every check over the whole repository. Both print errors as `path:line: level RULE message` and one summary line per check, and `--json <file>` writes every finding, including review candidates. A check that did not run prints `not run` with the reason instead of counts, and a last `checks:` line says how many did not run and why. Exit status: 0 no errors, 1 errors, 2 a check could not run (an unavailable optional check does not change it).

Speed on a large mod: one run lists the mod's files once for all checks, and `lib/modindex.py` keeps what the localisation, asset-wiring and load-rule checks read out of each file in `.hoi4-agent/check-cache/` until its size or time changes. A check of an unchanged mod answers from the last run. One run at a time per mod: a second caller waits. `HOI4_CHECK_CACHE=0` reads everything again; deleting the folder does the same once.

First run on a machine, or whenever `doctor` reports a gap:

```powershell
python -B .tools/check.py setup                                   # install, configure, sync, then report
python -B .tools/check.py setup --save-game-dir "<game folder>"   # also record the game folder if it was not found
python -B .tools/check.py doctor                                  # report only; writes nothing
```

`setup` performs every preparation step and ends with the `doctor` report. It is idempotent:
- **Packages:** installs the packages in `.tools/requirements.txt`. If the system Python refuses packages (PEP 668 "externally managed", as on Debian and Ubuntu), it installs them into a project virtual environment at `.tools/.venv`, and `check.py` relaunches itself inside it.
- **Game folder:** records it in the machine-local `.tools/local_settings.json` when one is given.
- **`.gitignore`:** adds the machine-local paths.
- **Synchronizers:** runs every generator in `sync/generators.json`, so the generated projections match the installed canonical files, then checks them. A generator that fails or leaves a stale output makes `setup` exit non-zero. `--git-hook` also writes an optional pre-commit check (off by default).
- **Quality baseline:** runs `quality.py --adopt`, so a mod's pre-existing Python tools start from a passing run. This needs `uv`.

HOI4 Agentic Setup runs it after an install, update or repair. The game folder comes from `HOI4_GAME_DIR`, `.tools/local_settings.json` (never committed), or the Steam libraries on the machine, in that order.

`doctor` exits 0 when everything a `full` run needs is present. Optional items only cause their own check to be reported as not run:
- `uv`, for the `quality` check;
- the HOI4 Agent Tools server and its workspace registration, for `script-validate`.

The server selects the mod from its folder unless a configuration file lists other mods; then the mod must sit under a `modRoots` entry. `--adopt` records only Python files that have no quality-baseline entries yet. Files already in the baseline stay ratcheted, and new code must meet the limits instead of being adopted.

Every check follows `lib/report.py`: an `error` is an exact rule and fails the run, a `warning` is a heuristic that is printed but never fails, and a `review` item is a candidate list for a person. Each tool also runs alone with `--paths`, `--paths-from`, `--fail-on` and `--json`.

| Check | Tool | Question it answers | Needs the game |
| --- | --- | --- | --- |
| `localisation` | `audits/audit_localisation_static.py` | Are localisation files encoded, parsed and unique, and does every key the engine or script reads exist here or in vanilla? `--calibrate` measures each implicit-key rule on vanilla. | yes |
| `asset-wiring` | `audits/audit_asset_wiring_static.py` | Does every `GFX_` name, texture, mesh and implicit engine lookup (idea, decision, focus shine, flag, achievement art) resolve? Is every custom 3D model registered: `.mesh` and `.anim` files present, `pdxmesh` animations defined, each `entity` on a defined `pdxmesh`, each sub-unit `sprite` backed by `<sprite>_entity`, `meshsettings` names matching the objects read from the `.mesh`, and model textures present (`GFX-3D-*`)? Unreferenced sprites are review items. | yes |
| `script-rules` | `audits/audit_script_rules.py` | Does script use `<=` or `>=`, unary minus on a variable token, or `§`/`£` written into scripted localisation? Lexical only; fixtures in `tests/fixtures/script_rules/`. | no |
| `gui-rules` | `audits/audit_gui_rules.py` | Does a text box name an extended scrollbar, a `.gui` file quote a lower-case `format` or `orientation` word, the event window put `Description` or its picture where the engine does not look, or a negative size exceed its element's offset (review)? Structural only; fixtures in `tests/test_gui_rules.py`. | no |
| `gfx` | `gfx/gfx.py audit` | Frame-strip widths, the flag size ladder and TGA origin, achievement art size, LFS pointers and truncated runtime binaries, profiled icon families and report-image provenance (`gfx/README.md`). | for vanilla textures |
| `shelf` | `audits/audit_shelf.py` | Does every PNG of the vanilla reference shelf match `gfx/shelf/catalog.json` (hash, count, contact sheet), do `CATALOG.md` and `REFERENCE_MANIFEST.md` still render from it, do the documents name only folders that exist, and do `gfx/profiles.json`, the catalog and the shelf builder input name exactly the 40 hoi4-imagegen families of `gfx/family_ids.json`? `--write-docs` rewrites the two documents after a shelf rebuild. | no |
| `guidance` | `sync/check_guidance_size.py` | Are instructions, skills and agent prompts within the single-read ceiling, and in the source package within the context budget (template 4,000 tokens, each `SKILL.md` 5,000, each skill description one sentence of at most 200 characters)? | no |
| `generators` | `sync/generators.py --check` | Does every generated file in `sync/generators.json` (`AGENTS.md`, the generated agents, the skill copies) match its canonical source? A generator that is missing or crashes cannot run, which is never a pass. | no |
| `tests` | `unittest` over `tests/`, `gfx/` and skill `tools/tests/` folders | Do the maintained tests pass? | no |
| `quality` | `quality.py` | Ruff defect rules, the complexity ratchet in `quality_baseline.json` and `mypy --strict` for the strict tooling files; reported as not run without `uv`. | no |
| `script-validate` | `audits/validate_scripts_mcp.py` | Does `hoi4.script_validate` accept each changed script file? Quick only; reported as not run when the HOI4 Agent Tools server cannot start. Unresolved commands are warnings and unchecked argument blocks review items, never passes. | no |

Tools that read vanilla files take the game folder from `HOI4_GAME_DIR` and fall back to the default Steam path (`lib/game.py`); without the game they exit 2 and name the variable. `lib/` holds the one shared implementation of the finding contract, the script and localisation readers, the game-folder lookup, the `doctor` report, the `setup` steps and the MCP client; tools import it instead of copying it.

A passing check proves only the properties it checks: a size or alpha check does not establish visual quality, and a reference check does not establish gameplay behaviour. Never weaken a check, add a suppression, lower a threshold or edit a baseline to make validation pass. `quality.py --write-baseline` records the first baseline or improvements only and refuses while errors remain.

`lib/`, `audits/audit_script_rules.py`, `audits/validate_scripts_mcp.py`, `gfx/gfx.py` with its tests, the asset tools in `hoi4-feature-assets/tools/` and `save_inspect.py` are byte-identical copies of upstream tools, listed in the source package's `scripts/shared_tools.json`; repository values live in their settings files (`gfx/settings.json`, `gfx/profiles.json`, the asset tools' `project_settings.json`), which are not shared. `check.py`, `quality.py` and the localisation and asset-wiring audits are this package's own editions.

### Load rules

`audits/audit_load_rules.py` (`check.py` check `load-rules`) catches what the game rejects at load and the other script checks pass. `LOAD-SCRIPT-BOM`: a `.gfx` or `.gui` file under `interface/`, or a `.txt` file under `common/` (outside `characters`, `national_focus` and `units`, where the base game's own files carry one), that starts with a UTF-8 byte order mark. In `common/` the game reads the mark as part of the first key (a country tag file with one left the mod's own tag unknown); in `interface/` it drops the whole sprite file (every focus icon went missing). `LOAD-SCRIPT-ARGUMENTS`: a `$NAME$` placeholder in a scripted effect or trigger, or a call of a mod-defined one with a block (`name = { A = 1 }`). Files named `hoi4ms_*` are Setup components and are skipped. Found by loading two agent-built benchmark mods in the game (150 to 500 errors each). The gate's final scan runs it.

`audits/audit_compat_rules.py` (`check.py` check `compat-rules`) reports avoidable fragility beside other mods and never fails a run (D-206). `COMPAT-WHOLE-FILE-OVERRIDE` (warning): a script file at a base-game path, which also replaces that file in every mod loaded earlier (Chaos Redux's copy of `common/ideologies/00_ideologies.txt` removes Kaiserreich's ideologies). `COMPAT-NAMED-FILE-OVERRIDE` (review): the same for a file the game reads by name (`map/`, `history/`, country colours, a vanilla window), which is unavoidable but is an overlap to report. `COMPAT-HARDCODED-TAG` and `COMPAT-HARDCODED-STATE` (warning): a tag or state ID used as a scope or target without an existence check, outside country-bound files, adapter or registry files and definitions that check which country runs them. `COMPAT-EXTERNAL-IDEOLOGY` and `COMPAT-FIXED-GRANT` (review): a vanilla ideology named outside an adapter file, and a large literal grant. One finding per rule per definition, with the count. `# compat: needed (<reason>)` on a line or a definition's first line, and `# compat: intended override (<reason>)` in a file's first five lines, mark a reference the design needs. Tested for false positives on Chaos Redux, an Ireland focus mod and a new-map mod (a highland league mod).

`audits/playset_report.py` is run on demand, not by `check.py`, because it needs the whole playset: the game folder and every mod in load order. It applies the load order (last file of a path wins, `replace_path` removes earlier files of a folder) and reports the files with several providers and their winner, the files each `replace_path` removed, definitions two mods both define, and the references of one mod (`--subject`) the playset no longer defines. With `--baseline` it lists the subject's own gaps on the base game apart. Read only. Fixtures in `tests/test_playset_report.py`. Used by the `hoi4-mod-compatibility` skill.

### Mod completion gate

`audits/mod_gate.py`, run as `python -B .tools/check.py gate`, decides from files whether a whole-mod build may stop. It reads the feature ledger `docs/mod/ledger.json` (schema `hoi4-mod-ledger/1`, written by the `hoi4-new-mod` skill) and, while its `state` is `building`, fails on an open feature without a recorded blocker, a feature marked as passed without existing evidence, a passed dependency missing, a failing machine check (`exists`, `contains`, `count`), a placeholder marker left in mod text, an error from `check.py quick`, the user's in-game testing answer missing from `live_testing`, an in-game smoke test the answer requires but that is not recorded with evidence covering the passed features (`hoi4-live-playtest`), and, once every feature has passed, an error from `check.py full --only localisation asset-wiring script-rules gui-rules`. A check that cannot run on the machine is reported as a limit, never as a pass or a failure. Exit status: 0 the build may stop (or there is no ledger), 1 work is open, 2 the ledger cannot be read.

- `gate --next` prints the session-start routine: progress, the next ready feature and the baseline check.
- `gate --wait "<question>"` lets the next stop through while the agent waits for the user; the user's next message in that chat clears it.
- `gate --take-over` continues in this chat the build another chat started. One chat builds a mod: a message in another chat never answers the open question, only the building chat is held by the Stop hook, and `--wait`, `--amend`, `--pause` and `--resume` are refused elsewhere. A finished or archived build belongs to no chat. Clients that give no session id work as one chat.
- `gate --amend <feature|scope> --reason "<why>"` asks the user to change the plan they agreed: from the first gate run while `building`, `docs/mod/ledger.lock.json` holds every feature's acceptance lines and machine checks, the surfaces and the phases, and the gate fails when one is removed, reworded or (for a `count` check) lowered. Adding is free. `--amend ... --approve --user-said "<words>"` records the yes, after checking that the words are in a user message recorded by the prompt hook after the question, and logs it under `amendments` in the lock file.
- `gate --pause "<reason>"` records the user's stop, and `gate --resume` makes the gate active again.
- `gate --archive` moves a `complete` ledger, its progress log and its planning files (research, directions, vision) to `docs/mod/history/` so the next big request starts clean. A ledger covers a whole mod (`scope.kind` `mod`, the default) or one big request on an existing mod (`scope.kind` `addition` with a `scope.request` slug); the same gate checks both (D-171).
- `gate --hook stop|session-start|prompt` are the adapters for the `Stop`, `SessionStart` and `UserPromptSubmit` hooks in `.claude/settings.json`. The Stop hook blocks with the list of problems, and lets the stop through after `gate.max_idle_blocks` blocks with no change to the files (default 3) or `gate.max_blocks` in one session (default 30). `HOI4_MOD_GATE=off` turns the hooks off.

### Planning round and autonomy level

`audits/mod_plan.py`, run as `python -B .tools/check.py plan`, checks the planning round of a big request before it is built (D-201): `docs/mod/research.md` (real sources, one `[vanilla]` precedent), `docs/mod/directions.md` (several complete, really different creative directions and a recommendation), the chosen direction, and `docs/mod/vision.md` (testable pillars). A whole mod gets the full round and an addition the light one, and a small request none. `plan --start mod|addition` writes the files and a ledger in `planning`. The gate runs the same checks: while the ledger is `planning` a stop is blocked until the round is done or the agent waits for the user, and while it is `building` every feature must name the pillars it serves (`vision`), every pillar needs a feature, and the phase reviews the level asks for must be recorded. A passed feature of a focus tree, decisions, a country, AI or localisation also needs the matching specialist subagent's audit report in `docs/mod/audits/<feature id>.md` (`Auditor: <agent>` lines and `Verdict: pass`).

The autonomy level (interactive by default, balanced, autonomous) comes from the user's words in the mod (`plan --autonomy <level> --user-said "<words>"`), then their standing preference in the learning system's user file (an active `Autonomy: <level>.` item), then the default. It decides who picks the direction (`plan --choose ... --user-said` or `--reason`), which questions are asked and which finished phases the user sees (`plan --review <phase> --user-said`). Every `--user-said` must appear in a message the prompt hook recorded. The prompt hook also notices when a message states a level and prints the command, and the session-start hook prints the level in force.

Without a ledger the Stop and SessionStart hooks exit at once and print nothing, and the prompt hook prints one routing line (`ROUTING_HINT`) per user message while no build is active, so each request is sized (big: follow `hoi4-new-mod`; small: do it directly); `HOI4_MOD_GATE=off` silences it. A mod that has no build is otherwise unaffected. Other clients run the same command: before ending a turn during a build, and at the start of every session (`gate --next`). Its state lives in the ignored `.tmp/mod-gate/`.

### Model ceiling

`audits/model_ceiling.py`, run as `python -B .tools/check.py model-ceiling`, is the model rule of D-170: a helper an agent starts (a subagent, a new session, an orchestrator) never runs on a higher model than the one the user's chat started on. Its `--hook session-start` adapter records the chat's model once per session in `.tmp/model-ceiling/state.json`, and `--hook pre-tool` (`PreToolUse`, matcher `Agent|Task|Bash|PowerShell`) refuses a subagent call whose `model`, or whose definition's pinned `model`, is above it, and a shell command that starts `claude` or `codex` with `--model` or `-m` above it; the refusal names the model to use. Nothing is refused when the chat's model is unknown, and `HOI4_MODEL_CEILING=off` turns the hooks off. Without `--hook` the command checks that no agent in `.claude/agents/` pins a model above `sonnet` and that both hooks are registered in `.claude/settings.json`; it exits 1 on a problem. `scripts/test_agent_sync_contract.py` runs the registration check in CI.

`audits/disk_search.py` is asked by the same hook: a `find` or a recursive listing that starts at the root of a disk is refused, because it can run for half an hour beside a build. A search with `-maxdepth` or in a named folder goes through.

`report_fault.py` reports a fault of a tool upstream. Give it the tool, its version, what was asked, what happened, what a working tool would have done (`--expected`) and a reproduction file. The draft adds an Environment line from fixed values only: the OS, the agent client and the kit release or revision Setup installed. It maps the tool to its repository (this kit, HOI4 Agent Tools, hoi4-imagegen, HOI4 Live Tools or HOI4 Agentic Setup), searches the open issues through `gh` for a duplicate by error code and key words, and prints the existing issue with a comment, or a new issue draft. With `--file` it posts that through the user's `gh` sign-in, or prints a prefilled `issues/new` link without one, and then says what it filed with the link. Filing without asking is the setting `report_tool_faults_automatically` in `.hoi4-agent/settings.json`, on unless set to `false` (HOI4 Agentic Setup shows it as a ticked box). Off, filing needs `--user-said` with the user's yes. No flag bypasses its guards: a report that holds an absolute path, a token-shaped string, the mod's name or its own tags and event namespaces is refused and never filed, and `.hoi4-agent/fault-reports.jsonl` limits filing to one per fault signature and three a day per workspace. Tests in `tests/test_report_fault.py` stand in for `gh` and never call GitHub.

`usage.py` records one anonymous usage record per finished task for the improvement loop, only when the user agreed. The key `share_usage_data` in `~/.hoi4-agent/settings.json` is missing, `false` or `true`. Missing, `record` prints the one paragraph to ask the user with and writes nothing. Then `python -B .tools/usage.py consent yes|no` stores the answer. The record holds fixed values (task category, request shape, autonomy, outcome), counts, tool names from the published lists, failed check ids and user corrections by kind. A free `--note` is one generic sentence, and the filter in `lib/usage_record.py` drops it when it holds the mod's names, paths, file names, links or token shapes, while the record still goes. `status` shows the setting and the pending count. `completion-proof.md` says how to fill the fields. Tests in `tests/test_usage.py` use a temporary home folder and never touch the network. After a record it posts the queued records at most once a day, with a three-second timeout, and a failure keeps them for the next day without a message. HOI4 Agentic Setup uses the same switch and the same queue, so its box "Help improve these tools" is the answer too, and either program sends what is queued. A `--note` is written only with `--note-shown`, after the user has seen it. An empty `HOI4_USAGE_ENDPOINT` switches sending from the kit off. `usage.py send` posts them now and prints only the counts. `usage.py off` stops sharing and empties the queue, and `usage.py reset` asks the store to delete this id's records and makes a new id.

`audits/silence.py` reminds a live build when the user has read nothing for five minutes. `model_ceiling.py` asks it before a command, and it never refuses anything.

`audits/picture_guard.py`, run as `python -B .tools/check.py picture-guard`, keeps a live build moving: the first try to generate a picture in the main chat is refused with the name of the helper that makes it in the background. A helper's own call and a repeated call pass, and no other depth is touched.

`audits/map_guard.py`, run as `python -B .tools/check.py map-guard`, guards map writes. A new mod starts on the vanilla map, which already has many map errors, and HOI4 Agent Tools refuses a write on it (`REWRITE_STRUCTURE_LIMIT`) unless the call passes the `baselineFingerprint` of a full `hoi4_map_inspect` of the untouched map. Its `--hook pre-tool` adapter (`PreToolUse`, matcher `mcp__.*__hoi4_map_rewrite`) refuses a write without one before it is sent and names the inspect step. A preview and a call made only of `create_world` operations pass. Without `--hook` it checks that the hook is registered and exits 1 when it is not, and `.tools/tests/test_map_guard.py` runs that check.

`audits/tool_writes.py`, run as `python -B .tools/check.py tool-writes` and part of `quick` and `full`, makes the HOI4 Agent Tools write tool the default for events, ideas, characters, decisions, technologies, focus trees, localisation and country history. A new or changed file of those types (against the commit that first added `.tools/check.py`, plus untracked files) must be recorded as written by a write tool or listed with a reason in `docs/mod/hand-edits.md` (`- <path>: <reason>`), or the check reports `WRITE-BYPASS` and names the tool. The `PostToolUse` hook (matcher `mcp__.*__hoi4_.*_(write|rewrite)`, `tool-writes --hook post-tool`) appends `{tool, paths, time}` to `.hoi4-agent/tool-writes.jsonl` for each call that answered `ok` and was not a preview, and never fails the call. Clients without hooks record a write with `check.py tool-writes --record <path>... --tool <name>`. A mod without a `hoi4_agent_tools` server in `.mcp.json` is not checked. Tests in `.tools/tests/test_tool_writes.py`.

### Previews

`preview/island.py` draws a new island on the installed game's sea and land in seconds, from the `geography` JSON of `add_landmass`, gives straight edges a natural coast with `--natural`. It needs no extra package.

`preview/reference_parts.py` takes a window's reference picture apart: `measure` reads edges and letter bounds, `cut` writes every part of a `parts.json` as its own texture in the exact window size, `compare` lays reference, render and difference side by side and ranks the parts. It needs Pillow and NumPy.

`preview/preview.py` keeps the pictures that show the user what the player will see. Each one has one kind, printed on the picture and in its caption: `concept` (drawn before building, a target), `generated` (an asset from a generator), `rendered` (an offline render of the mod's files) or `in-game` (a screenshot from HOI4 Live Tools or the user, the only kind that shows the game). `add` copies the image into `.hoi4-agent/previews/` at the mod root (the folder ignores itself in Git), resolves an HOI4 Agent Tools `hoi4-agent://` link to its stored file after checking the hash, and writes a copy with the kind band when Pillow is installed. Each preview carries 2 to 6 yes/no items of its intent. `check` answers them after looking, `show` refuses a preview that is unchecked or failing and prints the file and caption to show, and after three failed rounds `show --ask-user` puts the open faults to the user as a question. `wireframe` draws a layout concept from labelled boxes when no image route is set up, `feedback` records the user's answer and `not-in-game` records why a subject was not checked in the game. `status` lists what is due, `add` refuses a render of a new window, mechanic screen, art direction or 3D unit until its subject has a concept (`--change` marks a change to something that exists), `gate` fails on unchecked previews and on such a build without a concept, and `gate --final` also needs a built-result preview and an in-game answer per subject. `.hoi4-agent/previews/index.html` is the gallery: grouped by subject, filterable by kind, with each item's checks, notes and feedback. A built window, event window or mechanic screen also needs `--reference` (a base-game or accepted window of the same kind at the same size) and, for a `hoi4.gui_render` render, `--layout` (its layout JSON). `preview/layout_check.py` measures that layout: icons, bars or buttons that touch a panel frame, matching icons with different sizes or places in sibling panels, matching text that runs to a different number of lines, and text that does not fit its box. Each fault is a failed item. Its items only say that things are present, so `show` also needs `review`: a reviewer who did not build it compares it with the reference, answers a 10-item defect checklist and lists every way it is worse. Any defect or worse line sends it back to a fix. `gate --hook stop` is the Claude Code Stop hook: it blocks a stop while an `interface/*.gui` file that is uncommitted or edited in this session has no rendered window preview that passed its review after the change, and names the next command for each step. It only reads git, the session transcript and the preview records. After two blocks in a row with no progress, or four in all, it lets the stop through with a plain sentence that the window was not previewed and reviewed (`HOI4_PREVIEW_GATE=off` turns it off). The `previews` check of `check.py` runs the same rule on uncommitted window files for clients without hooks. The rules for when a preview is due are in `hoi4-project-rules/references/previews.md`.

### Learning store

`learn/learn.py` (standard library only) keeps what the agent learns in small plain files, edited by id and never rewritten whole: the user's preferences in `~/.hoi4-agent/user.md` (folder overridden by `HOI4_AGENT_HOME`, cap 1,500 characters), the mod's lessons in `docs/mod/lessons.md` (cap 2,500 characters, archive `docs/mod/lessons-archive.md`) and de-identified kit candidates in `.hoi4-agent/learning/kit-candidates.md`. Commands: `note`, `digest [--skill S]`, `used`, `contradicted`, `patch`, `supersede`, `archive`, `revert`, `list`, `curate` (at most weekly), `check`, `rules`, `init` and `private on|off`. Every note is scanned and refused when it holds a secret, an email address, a path into a user's home folder, invisible Unicode or an instruction aimed at the model; a lesson that can be a check is saved with `--check forbid:<regex>@<glob>` or `require:<regex>@<glob>` plus `--bad` and `--good` text it must flag and pass, and `check.py quick` and `full` run those rules (the `lessons` check, `learn.py rules`). `check.py gate --next` and the SessionStart hook print the digest. Tests: `tests/test_learn.py`. The workflow is in `CLAUDE.md` section 9 and `hoi4-project-rules` `references/skill-maintenance.md`.

### ChatGPT source packaging

`package_chatgpt_project_sources.py` builds a curated flat source folder with
`all-project-sources.zip` and, when agents exist, `subagents.zip`. The installed
project root is discovered from the script location, independently of the
working directory. Python 3.10 or newer is required; no extra packages or
credentials are used. Windows users can double-click
`package_chatgpt_project_sources.bat`, which opens the completed folder.

```sh
python .tools/package_chatgpt_project_sources.py --dry-run
python .tools/package_chatgpt_project_sources.py
python .tools/package_chatgpt_project_sources.py --output /path/outside/mod/new-bundle
python .tools/package_chatgpt_project_sources.py --include 'AGENTS.md' --include 'events/**/*.txt' --exclude 'events/private/**'
```

Defaults include instructions, README, descriptors, canonical skills/subagents,
Markdown/CSV documentation, and HOI4 common, events, history, localisation,
interface, and map text. Missing optional directories are allowed. Nested paths
are encoded into flat filenames (`/` becomes `%2F`, `%` becomes `%25`), avoiding
ambiguous basename collisions. `--include` replaces the include defaults;
`--exclude` adds exclusions. `--config` accepts a JSON object with `include` and
`exclude` arrays of project-relative slash-separated globs. `*` matches one
path segment; `**` matches zero or more. Matching is case-insensitive.

Default exclusions always apply to secret-shaped filenames, .env files, Git,
virtual environments, dependency folders, logs, backups, and old flattened
exports. Links and junction directories are not followed; selected linked
files, binary/non-UTF-8 sources, files over 8 MiB, bundles over 128 MiB or
10,000 files, and destination collisions are rejected. Review the dry run and
file contents before sharing: filename filtering cannot identify every secret.

Output defaults to Downloads/<project-folder>-chatgpt-project-sources, must be
outside the project, and must not exist. Choose a new `--output` for another
export. The verified archives and loose files are staged together before the
folder is published; failure removes staging and leaves project files intact.
The tool performs no upload and does not launch a conversation. It is the
optional, all-platform `runtime.chatgpt_sources` manifest component: no profile
selects it, and the setup app installs it only when the user checks it. Setup
never runs it. Modified installed tools retain normal manifest conflict review.

### HOI4 Agent Tools bootstrap

`mcp/bootstrap_hoi4_agent_tools.py` installs and verifies the manifest-pinned HOI4 Agent Tools package and advertised MCP routes.
Its package version, integrity, runtime-entry evidence, manifest declaration, and documentation must move together.

### Runtime synchronization

Claude Code files are canonical. The tools under `sync/` regenerate `AGENTS.md` from `CLAUDE.md`, every other client's agents from `.claude/agents/`, and the skill copies from `.claude/skills/`. In this source repository the other clients' files live in `clients/`, at the paths HOI4 Agentic Setup installs them to. `check_guidance_size.py` keeps instruction files, skills, and agent prompts within the single-read ceiling. `sync/generators.json` lists them all, and `sync/generators.py` runs the ones a change affects. In Claude Code the hook in `.claude/settings.json` runs it after every edit. Elsewhere, run it after a canonical change and again with `--check`:

```powershell
python -B .tools/sync/generators.py
python -B .tools/sync/generators.py --check
```

`py.sh` starts the first Python 3.9 or newer that has the kit's packages for the hooks (the mod's `.tools/.venv` first, the bare `py -3` last), and names what is missing when none has them. Generated instructions and agents are tracked so a checkout works immediately. The skill copies are built at install, because the source package tracks only `.claude/skills/`. Never hand-edit generated files or copy project-specific MCP paths between runtimes. `sync/README.md` documents each tool and its configuration file, and `docs/runtimes.md` documents what every runtime reads, including DeepSeek Harness, which has no agent registry.

### HOI4 Live Tools

HOI4 Live Tools is a separate, optional MCP server that drives a running game. `mcp/bootstrap_hoi4_live_tools.py` installs the release pinned in it (version, URL, SHA-256, size) for the current user and registers it in the user-level configuration of the coding clients found; it is the `mcp.hoi4_live.bootstrap` manifest component and `scripts/test_live_bootstrap_contract.py` keeps it equal to the manifest. `.claude/skills/hoi4-live-playtest/references/setup.md` documents setup and troubleshooting, and the optional `hoi4-live-playtest` skill explains how agents use it.

### 3D model pipeline

`3d_pipeline/` contains the reusable Tripo route, Blender, `io_pdx_mesh`, material, verification, and adapter infrastructure, plus the Meshy provider, fully supported, which only Meshy jobs use.
Follow `3d_pipeline/README.md` and `hoi4-3d-model-pipeline` for dependency gates, job containment, provider evidence, test commands, and runtime ownership boundaries.
Do not commit secrets, provider outputs, job artifacts, virtual environments, vendor caches, generated environment reports, or transient process state.

### HOI4 wiki

`wiki/sync_wiki_snapshot.py` regenerates `hoi4_wiki/` from the live Hearts of Iron IV wiki and puts the kit's local additions back from their sidecars in `wiki/kit/`, `wiki/render_wiki.py` rebuilds the pages after a sidecar edit, `wiki/verify_wiki_snapshot.py` is the read-only acceptance check for the result, and `wiki/wiki_status.py` reports which pages are current for the installed game build and which to re-check after a game update.
The snapshot ships as the `wiki.snapshot` manifest component and is named by the project instructions as the required modding reference, so the commands run together whenever the wiki or the game moves:

```powershell
python -B .tools/wiki/sync_wiki_snapshot.py
python -B .tools/wiki/verify_wiki_snapshot.py
python -B .tools/wiki/wiki_status.py
```

After a refresh, regenerate `hoi4-mod-setup.manifest.json` with `scripts/generate_manifest_evidence.py --revision <new commit>` so `wiki.snapshot` pins the refreshed hashes.
The page format, evidence tags, refresh workflow and options are in `wiki/README.md`.

## Generated and local-only data

Run Python tools with `python -B` when practical.
Track a generated report only when a maintained consumer or durable handoff requires it and its provenance remains current.
Feature-local receipts and implementation handoffs belong under the matching `docs/plans/<feature_slug>/` hierarchy, not in `.tools`.

## Adding or removing a tool

When adding a tool, confirm that an existing tool or skill-local utility does not already cover the need, give it a narrow command-line contract and safe defaults, add a read-only check or dry-run when practical, document inputs and outputs, and keep caches out of Git.
When removing a tool, verify direct references, imports, generated headers, docs, skills, agents, configuration, and historical handoffs, then update the authoritative replacement in the same change.
