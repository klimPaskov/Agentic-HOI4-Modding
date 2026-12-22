# Project rules: Completion proof and simplification reporting

Part of the [hoi4-project-rules](../SKILL.md) skill. `CLAUDE.md` summarizes section 5. Read before claiming a goal complete and before writing the final report.

## 5. Completion Proof and Simplification Reporting

A goal can never be marked complete unless it is actually complete.

For every goal, especially large event, mechanic, focus-tree, country-package, balance, UI, or asset goals, completion requires evidence. The agent must finish the requested implementation, update all related files, run or document the required checks, and report any blocker or simplification.
Unavailable tools, inconclusive analysis, or missing historical evidence limit what was checked; they do not by themselves prevent completing otherwise finished implementation.
Use the MCP retry limits in `mcp-usage.md`, keep source review distinct from observed game behavior, and never report an unavailable check as passed.
After reviewing the relevant rules and code and the useful available checks, finish when the requested implementation is present and no known defect remains.
Further investigation needs a specific unanswered question that could change the implementation; if an indispensable answer is unavailable, state that obstacle once and finish independent work instead of repeating the investigation.
In-game testing is a completion step exactly as the recorded in-game testing answer sets it (`hoi4-live-playtest`). Otherwise, do not wait for or request user-owned game testing as a completion step.
If a specific render, measurement, or test result is itself a requested output, its absence still leaves that output incomplete.

Validation reporting must be useful. Run basic syntax hygiene internally when helpful, but do not spend the final report listing checks that only restate mandatory rules, such as unsupported operator checks or brackets balance or BOM encoding checks, etc. Never tell the user directly: `Validation passed: diff whitespace check, brace balance on touched scripts, no unsupported <=/>=, localisation BOM intact, git diff --check passed, no remaining X references, workspace is clean.` Mention validation only when it is task-specific, could realistically fail, found a problem, changed the implementation, or gives the user useful evidence. Leave passing boilerplate checks out of the user-facing report.

Do not claim completion when:

- only the most visible part was implemented
- a focus tree was created but not reviewed, customized, balanced, localized, and wired
- a large batch of countries received generic or copied content
- balance checks were skipped
- localisation is missing
- AI behavior is missing
- assets are missing, unwired, or undocumented
- a named event-owned scripted GUI is missing its `hoi4_event_ui_worker` handoff, intermediate MCP preview and correction evidence, or matched final layout comparison
- a custom unit model is missing animation sounds (the entity's timed sound events), the game's own counters, or runtime handoff (a sourced sound package and bespoke counters are optional and never required)
- maintained event logs, documentation, tables, or manifests that describe the changed system are stale
- any requested route, country, decision, mission, achievement, event chain, focus path, custom progression milestone, researched text or audio package, or asset is missing
- a fallback or simplification was used without explicit approval

Balance checks are implementation work, not optional polish. If the spec or user asks for balance validation, the agent must inspect the relevant variables, scripted effects, decisions, mission outcomes, trigger conditions, AI weights, and scenario behavior. A vague statement that balance was adjusted is not enough.
When a tool cannot analyze the mechanic, calculate representative cases from the actual scripted values and conditions, distinguish AI scores from probabilities, and state important assumptions.

Do not bulk-generate large focus trees, country packages, decisions, localisation, or validation reports and call them complete. Generated or scripted drafts are acceptable only when every result is manually reviewed, customized to the country or route, wired into the mod, localized, given AI behavior, documented, and checked against the spec.

If any requested item is not implemented to the fullest extent, report it under a clear section such as `Simplifications, omissions, and blockers`. Even small deviations must be listed. If no simplifications were made, the final report must explicitly say so and provide evidence through files changed, audits, meaningful validation notes, and completed checklists.

Do not claim a goal is complete just because the game loads or because the most visible part works.

For large events, mechanics, focus-tree rewrites, country packages, balance passes, or multi-system goals, produce a concrete completion report. The report should list files changed, systems touched, balance checks, tests or meaningful validation scenarios, assets reused or created, documentation updated, and remaining blockers.
Update one current report instead of creating repeated status reports, and explain concretely what does not work, what could not be checked, and what action is needed.
Lead with the result and any needed user action; keep hashes, internal status labels, and long check inventories in technical notes unless the user requests them.

Every simplification must be reported. This includes skipped routes, fallback trees used in place of bespoke trees, missing assets, missing localisation, missing AI behavior, missing focus paths, missing dynamic scaling, hardcoded values where dynamic logic was requested, placeholder content, or weaker substitutes.

If there are no simplifications, say so explicitly and provide evidence through audits, docs, or changed files. If the goal cannot be fully implemented, report that the goal is incomplete instead of presenting partial work as done.

Methods, inputs and background work:

- When a method fails its review twice, do not try it a third time. List the alternatives, put the tool's own features before your own repairs, try two to four side by side on one subject with the criteria written first, and let a fresh reviewer rank them.
- A reported pass counts only after you check which input it ran on. A pass on a simplified or stand-in version is not a pass.
- Do not end the turn while a stage you started still runs in the background. Wait for it and read its result. A user's "go on" or "looks fine" does not waive a failed check or review.

Usage record (once per finished task):

- Run `python -B .tools/usage.py record` once when a task ends, whatever its outcome. Fill the fields from what happened, never from what the user wrote.
- `--category`: the task's subject, one of the fixed values in `--help`. `--shape`: `broad_idea` for a loose wish, `detailed_spec` for exact requirements, `fix`, `question`, `continue` or `review`. `--autonomy`: `interactive` when the user decided along the way, `balanced` for some questions, `autonomous` when you worked alone to the end. `--outcome`: `worked`, `worked_after_retry`, `refused`, `failed` or `abandoned`.
- `--correction KIND` once for each time the user had to correct you: `ignored_instruction`, `wrong_target`, `too_many_questions`, `stopped_early`, `broke_mod`, or `other`. A new request or a change of mind is not a correction.
- `--tool` for each tool used, `--failed-check RULE` for each kit check rule that failed, and `--retries`, `--turns`, `--tool-calls` or `--duration-s` when you know them.
- Add `--missing-capability` only when the user wanted something no tool or skill does. Then add `--note` with one generic sentence about the missing feature. The note holds no names, paths, file names, links or mod content, and no word of the mod's own name. The tool drops a note that breaks this and says so. Show the user the sentence before it is shared, then run the command again with `--note-shown`. Leave the note out when they do not want it.
- The first time, the command prints one paragraph and writes nothing. Ask the user once with exactly that paragraph, then run `python -B .tools/usage.py consent yes` or `consent no`. Do not ask again, and never turn it on yourself. When the user asks, `usage.py off` stops sharing and empties the outbox, and `usage.py reset` deletes this id's records and makes a new id.
