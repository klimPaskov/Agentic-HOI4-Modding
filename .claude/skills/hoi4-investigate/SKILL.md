---
name: hoi4-investigate
description: Use when something in a HOI4 mod is broken (bug, regression, crash, error) or a "done" report needs checking, not for adding or changing content, with a static root-cause protocol.
---

# HOI4 Investigate

Find the real cause of a defect from source before changing anything. This skill is static: it reads the mod, vanilla, the game's documentation and the reference tools, and it never launches the game. Live testing stays with `hoi4-live-playtest`, which runs as the recorded in-game testing answer says, and `hoi4-debug-playtest`, which runs only when the user names it.

Evidence tags: `[game-tested 1.19.3]` (observed in the running game), `[vanilla-confirmed 1.19.3]` (the installed vanilla script shows it), `[docs]` (the game's own documentation states it) and `[unverified]` (plausible, not confirmed).

## 1. Root cause before any edit

- Make no edit until you can name the exact file, line, identifier and mechanism that fails. If you notice that you are proposing a change before that, go back to the cause.
- Fix only what is proven. When only part of the cause is proven, fix that part and report the rest as open.
- Never edit only to silence a validator, a warning or an error line. Do not fix warnings by suppressing, deleting, or renaming content without understanding the gameplay consequence.
- Do not dismiss a new error introduced after the agent's own patch as pre-existing. Treat it as part of the current change set until disproven with evidence.
- Do not blame vanilla or another mod before you have checked vanilla source for the same pattern and found the defect there.

## 2. Premise tripwires

Facts from memory, plans, handoffs, earlier audits, status reports and your own earlier messages describe a past state. These phrases mean you are about to rely on one, whether you read them or write them:

- "the plan says", "the handoff says", "a previous pass found", "as before", "it was already fixed"
- "should work", "probably", "presumably", "it must be"
- "the checks pass", "the validator is green", "the tool accepted it"

When one appears, re-read the current files before you scope or report anything.

## 3. Evidence ladder

Each rung proves more than the one below it. Report the highest rung you reached, and never describe a lower rung as a higher one.

1. A tool or agent accepted the change.
2. A static check or validator passes.
3. You re-read the changed source and traced the identifier through every file that reads it.
4. Vanilla precedent, the game's documentation or the reference tools confirm the mechanism.
5. A game log the user supplied, or one from an in-game test the recorded answer ran, is clean for the mod's own identifiers.
6. The user observed the behaviour in game.

Static work normally ends at rung 4. Never ask the user for rungs 5 and 6: the project instructions forbid asking for logs or for in-game testing beyond the recorded answer. Use them when the user supplies them, or reach rung 5 through `hoi4-live-playtest` when the recorded in-game testing answer runs a test.

## 4. Red flags in a fix

- A fix that works through a path you did not expect is an alarm, not cleverness. Retrace it. Typical cases: a key added to a file the game never loads, a check relaxed or skipped, an identifier moved to a new file while the old definition still exists.
- Measure before fixing a "many" or a "drop": count the real occurrences in the source or the log first. The real number is sometimes small, or zero.

## 5. Parser cascades

- One malformed block (an unbalanced brace, a stray quote, a missing `=`) can produce many later errors in the same file, or hide errors that come after it. Fix the first error in a file first, then check again. [unverified]
- A parsed-object key recovered from a crash dump is an investigative lead, not proof that the named entry alone caused the crash. Shortening or removing it does not establish a cause without a successful controlled retest.
- Resolving an early parse crash can expose a large downstream error batch that earlier launches never reached, so distinguish newly observable errors from demonstrated patch regressions.

## 6. Reading the logs

After a start of the game with the mod, or when the report is about something seen in the game, read the newest log yourself and never ask the user to copy lines ([load loop](../hoi4-live-playtest/references/load-loop.md) holds the rule). A review of code without a start needs no log. Read in this order, also for a log or a crash folder the user supplies, and use `hoi4.error_log` for the error log and `hoi4.explain_error` (`line`, or up to 10 `lines`) for a line you cannot place: it names the rule the line breaks, the file and line, the fix and the closest documented command names, from a catalogue, not from the game:

1. The last lines of `logs/game.log`: the in-game date and subsystem the game reached. Its start-date line shows which start actually ran, which can differ from the one the mod intends. [unverified] (observed in game output)
2. For a crash to desktop, `exception.txt` in the crash folder under `crashes/`. An access violation (`C0000005`) is an engine fault that `error.log` does not show, so look at what the engine was loading at that date before reading event text. The crash folder, `crashes/hoi4_<date>_<time>/`, also holds `meta.yml` and `minidump.dmp`; there is no `exceptions.log`. [unverified] (observed in game output)
3. The active mod list in `dlc_load.json`. The launcher reads the outer `mod/<name>.mod` file it lists, so compare that file's `path` and `replace_path` lines with the mod's own descriptor. A stale outer file can bring back vanilla folders the mod replaces. [unverified] (layout observed, which file wins is not tested)
4. `error.log` filtered by the mod's own identifiers: tag, event namespaces, focus, decision and idea ids, scripted effect and trigger names. Lines from other mods or vanilla are not yours to fix.
5. `text.log` for duplicate localisation keys. A pair can be an intended `localisation/replace/` override. [unverified]

A crash whose `error.log` names no cause is isolated by variants: copies of the mod that each drop one content group (ideas, focus tree, events, history, AI strategy, the map change), each run the same way, with crash or no crash recorded per variant. Then split the guilty file by block. Change nothing before a variant result names the group.

To learn what condition an engine error message checks, search the game executable for its exact text and read the strings around it; the condition is often narrower than the message suggests.

## 7. Report

A cause that no isolating run has confirmed is an assumption. Call it a suspect in the report, never the cause. State the root cause with file and line evidence, the rung reached, what remains unproven, the fix (applied or proposed), and the regression check that covers it. If an indispensable input is missing, finish the independent work and list the question for the next batch (Upfront consultation in `CLAUDE.md`).
