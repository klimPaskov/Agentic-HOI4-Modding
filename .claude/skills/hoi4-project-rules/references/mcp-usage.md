# Project rules: HOI4 MCP usage

Part of the [hoi4-project-rules](../SKILL.md) skill. `CLAUDE.md` keeps only the short HOI4 MCP rules in section 0. Read before using the HOI4 Agent Tools routes, when a route fails, and before reporting MCP evidence.

### HOI4 MCP

The `hoi4-agent-tools` server (`hoi4_agent_tools`) supports focus trees, event chains, technology trees, weighted logic, scripted GUIs, maps, and local documentation and source lookup. HOI4 Agentic Setup installs and registers it; for a manual setup follow Registration and troubleshooting in `docs/systems/hoi4_agent_tools_mcp_integration.md`. Its route set changes between releases, so use the routes the connected server advertises in its live tool list instead of a remembered inventory, and read each route's live schema before relying on optional parameters.

Use checks that answer a concrete question about the change and reuse results until their relevant inputs change.
For a tool failure or an unsupported or inconclusive analysis, allow the initial read-only request and at most one retry with corrected or narrower inputs; skip the retry when the tool is known to be unavailable or there is no useful correction.
The limit follows the underlying failure across files, scenarios, tools using the same unsupported capability, agents, and resumed turns. A new request name, an unrelated source edit, or another successful status poll does not reset it; retry only after new information or a tool or input change addresses the failure.
Then read local references and code directly and run the useful available checks. This limit does not excuse a confirmed code defect: fix the defect and recheck the affected behavior.
Record the failed check, the attempts already used, and what would justify trying again once in the existing handoff or work note; do not create another report for unchanged results.
Continue implementation instead of polling unchanged status or repairing external tools unless tooling work was requested. Inspect current source or transaction state before retrying an uncertain mutation.
Tool exposure does not prove service health or the availability of a standalone viewer. A successful read-only domain call establishes that a route works without a separate health check.

- Documentation and source: follow the local reference workflow in `docs/systems/hoi4_agent_tools_mcp_integration.md#local-reference-workflow` for context, search, cited reads, nested definitions and continuations; retain path, line span and revision. When `hoi4.script_validate` is exposed, check effect or trigger bodies under their scope; a true result covers only its `checksPerformed`.
- Focus, event, technology, GUI, and map work: inspect the changed surface, render or compare when that answers a real question, and apply reviewed edits directly or through the matching rewrite route. GUI work follows `hoi4-scripted-gui`; without a renderer, review source geometry, assets, text, and state wiring and state the visual-check limitation.
- Weighted logic: prefer `hoi4.probability_inspect` and representative named scenarios. If an analyzer cannot handle the script, calculate a few relevant cases from the actual code and explain what remains uncertain.
- Diagnostics and IDs: read `hoi4.error_log` yourself after every start of the game with the mod (`hoi4-live-playtest/references/load-loop.md`), and use `hoi4.mod_index` for a bounded overview or `mode: "next_id"` before allocating IDs. Run `hoi4.script_validate` with each changed file's `path`; inspect `checksPerformed` and `known_mistakes`. Read the surface's `knownMistakes` from `hoi4.reference_context` and retain rule IDs and cited fixes; a listed rule does not establish a current defect.

MCP supports implementation and review; successful MCP output is not a universal completion gate. When a skill calls an MCP route mandatory and it is unavailable, record the exact blocker and report that evidence as missing: source review and local checks can then support completion, but never describe them as MCP proof or live engine validation, and an auditor marks the missing evidence unresolved, never passed.

The detailed capability, artifact, probability-scenario, rewrite-recovery, and troubleshooting notes are in `docs/systems/hoi4_agent_tools_mcp_integration.md`.

### Route notes

Use a route only when the connected server advertises it, and read its live schema first.

- `hoi4.reference_context`, `hoi4.reference_search`, `hoi4.reference_read`: the wiki and installed documentation, instead of reading those files. Follow `nextLine` only for the relevant section. A result with `omittedSources` needs a higher limit or targeted search and read calls before coverage is claimed. `missing` means absent files.
- `hoi4.source_lookup`: exact vanilla and mod definitions, overrides and indexed usages. Read the underlying source when more context is needed.
- `hoi4.script_validate`: file mode (`path`) for changed files. Inspect `known_mistakes`, each `KNOWN_MISTAKE_<RULE>` finding with its cited fix, unresolved commands, `valid = null`, unchecked argument blocks and omitted findings.
- `hoi4.probability_inspect`: weights found and evaluated in one call (`evaluate: false` returns the inventory). `hoi4.probability_analyze` takes an explicit `analysis` of `compare`, `sweep`, `simulate`, `sequence` or `render`.
- `hoi4.event_inspect`, `hoi4.tech_inspect`: graph inspection, with `mode = compare` for comparisons. Verify the server version, live schemas and task negotiation before `mode = helper_expansion`, `hoi4.job_inspect`, `hoi4.job_cancel` or asynchronous tasks, and otherwise record the missing capability.
- `hoi4.focus_render`, `hoi4.map_inspect`: renders and map layers. Keep viewer and inspector use read-only, and check a standalone viewer only when the task needs it.
- False internal error (HOI4 Agent Tools 4.23.1): a tool that writes (`hoi4_map_rewrite`, `hoi4_focus_rewrite` and others) can do its work and still answer `INTERNAL_ERROR` with `ZodError` and the path `data`. The answer is wrong then, not the work. Look at the file before you repeat the call or note a fault: `git diff --stat` and `git status --short` on the path you wrote, then the matching inspect or render tool. When the change is there, the write is done, so go on. Only when nothing changed, repeat it once.
- `hoi4.script_guard`: after writing script, pass the files you wrote in `paths`. It lists every effect, trigger and modifier the game documentation and the loaded files do not define, with file, line and context; a mistyped command is found in about 10 s, where `check.py quick` and the game's `error.log` find it later or not at all. `status: ok` only means the call ran: read `validation.passed` and `data.verdict` (`invented` is a fault to fix before you go on).
- `hoi4.mod_health`: one call over the whole mod (`error.log`, engine check, script validation, localisation and asset audits), the ten problems that matter most with a fix and the next tool. Run it once before you report a feature, a phase or the mod as done, never per change: the full run takes minutes on a large mod. Use `checks` to run only some audits. Read `validation.passed` and `data.verdict`, not `status`.
- `hoi4.package_check`: before you set `passes` on a feature, declare the pieces it needs (definitions, calls, registrations, localisation keys, assets, required cases) in a `manifest`. The report lists present, absent, shadowed and unresolved pieces; any absent piece is open work. `PACKAGE_CHECK_INCOMPLETE` is a result, not an error.
- `hoi4.mechanic_test`: for a scripted effect, event option, decision or focus reward that changes numbers or flags, declare a start state, the step and at least one assertion (`equals`, `conservation`, `single_payment` and others, `docs/mechanics.md` of the tools) and read what it does to the state. It interprets source; it is not a game run. An empty `assertions` list is refused.
- `hoi4.scenario_test`: keep such tests in a suite file in the mod (`tests/<name>.json`, `suitePath`) and rerun the whole suite after a later change; failed and unresolved cases are reported apart, and a `continuation` resumes a long suite. A malformed suite can come back as `INTERNAL_ERROR`: fix the suite from the message and retry once.
- `hoi4.unit_inspect`: `kind` `oob`, `sub_unit`, `equipment` or `variant`; with `audit: true` it checks every one the mod makes (templates, divisions, fleets, air wings, slots, names). Run it before you claim a units change works.
- `hoi4.compat_check`: `mode: "mod"` with `other` compares two registered mods in both load orders, `mode: "patch"` records the vanilla files the mod overrides and lists those a game update changed (`hoi4-mod-compatibility`).
- `hoi4.skill`: lists the skills installed in the mod, or loads one by `name` (and `file`) at the kit version Setup pinned, with its hash. Use it in a client with no native skill loader; a skill edited since the install is refused unless `acceptLocalEdits`.
- `hoi4.explain_error`: error.log lines (`line` or `lines`) explained from a reviewed catalogue: the rule, file and line, the fix and the closest documented names. See `hoi4-investigate`.
- `hoi4.localisation_inspect`, `hoi4.localisation_write`: see `hoi4-localisation`.
- `hoi4.mod_index`: `mode = overview`, or `mode = next_id` before allocating an ID. It does not reserve the ID.
- `hoi4.error_log`: with `scope: "mod"` after every start of the game with the mod, also when the user started it. Not for a pure code review without a start.
- Scope every Agent Tools call to one file (`relativePath`) or one tree. A call with no scope covers the whole workspace, and with the game folder loaded that is every base-game tree.
- A write or rewrite whose `status` is not `ok`, or whose target file is unchanged, is a refusal. Write nothing that depends on it (localisation for a focus that was never written), fix what the refusal code names and call the tool again.
- A tool that refuses or fails something that should work, after you checked your own input, is a fault to report upstream. Run `python -B .tools/report_fault.py ... --file` (tool, version, what was asked, what happened, one sentence of what a working tool would have done, a reproduction with invented names). It finds the repository and an open duplicate, then files the issue or a comment. Tell the user what it filed, with the link. When it prints NOT FILED (the user turned the setting off, a cap, or private text), show the user the draft and do what it says. Word `--happened` the same way each time the fault returns (status and error code, no counts or dates), because one fault is filed once.
- A render or inspect tool can answer `ok` on broken input (no file scope, a window with no view). Look at what it returned and check it shows the thing you changed.
- Keep continuation URIs, source revisions, coverage and unresolved findings from final results.

### The tools cannot see this mod

A user who already configured `hoi4-agent-tools` with `modRoots` for other mods gets no automatic workspace for a mod outside those folders. A call then fails with `WORKSPACE_CONTEXT_REQUIRED` or `WORKSPACE_CONTEXT_NOT_FOUND`, and `modFolders` lists the other mods but not this one. Do this, once, before anything else depends on the tools:

1. If this project's folder name is in `modFolders`, pass it as `workspaceId` and carry on.
2. If it is not, the mod is not registered. Never pass another mod's `workspaceId`: its answers describe the wrong mod.
3. Tell the user in one message: the tools cannot see this mod because their configuration lists only other folders, and the fix is to add this mod's parent folder to the `modRoots` list in their `hoi4-agent-tools` configuration file (`hoi4-agent-tools-setup --diagnose` prints its path; on Windows it is `%APPDATA%/hoi4-agent-tools/config.json`). Add one path by hand so their other roots stay: `--init` writes a new file. The file is theirs and shared by every project, so edit it only when they say so.
4. Meanwhile continue with direct file work and `python -B .tools/check.py quick`, and record under the blockers that tool checks are `unavailable` for this reason. A blocker of `needs: user`, `tool` or `access` in the feature ledger is the right place for work that needs the map tools.
