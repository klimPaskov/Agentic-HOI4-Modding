---
name: hoi4-live-playtest
description: Use for in-game Hearts of Iron IV tests through the selected live-testing provider when the recorded in-game testing answer or the user asks for them, or for the manual test recipe.
---

# HOI4 live playtest

In-game testing is a normal step of the workflow, run as the user decided. The upfront consultation asks once whether to run in-game tests, how and when (`hoi4-feature-planning/references/consultation-questions.md`), and the answer is recorded in the feature's or the mod's `decisions.md` and, for a whole-mod build, in the ledger's `live_testing` (`hoi4-new-mod`). Launch the game only as that answer allows, or when the user asks for a live check. Without a recorded answer, ask the question at the next consultation; never launch on a guess.

Live-testing provider: HOI4 Live Tools when HOI4 Agentic Setup installed it (Windows and macOS), otherwise manual testing.

## Run form: hands-off

An agent never plays the game itself on Windows or Linux. A game run there is hands-off:

1. Start the game and a new game on the mod's start date. Only the windows right behind the main menu are used for that (single player, the scenario, the country, start).
2. Switch to observer, so the AI plays every country: the console command `observe`, or the `-hands_off` launch option where the game has it (Windows).
3. Run to a stop date at full speed with monthly plain-text autosaves (`autosave="MONTHLY"`, `save_as_binary=no`).
4. Read the finished run: the new `error.log` lines, the saves (`hoi4-save-inspection`), and the provider's records.

Cheap console commands are allowed during the run (`observe`, firing one of the mod's events, setting a flag or variable to reach a state), and each one is recorded. Taking decisions, answering popups, picking focuses and reading the screen through clicks and hovers are live play. Live play by the agent is the macOS form only, where HOI4 Live Tools' live control is proven, and only when the user wants it. On Windows and Linux the agent never asks for it and never offers it. The manual recipe below is for the user, who may play as they like.

On Windows and Linux, where the agent has no live play, what needs real play belongs to the user: the mouse on the map, playing a mechanic through, a war. Check the rest yourself: the mod loads, the error log, how the windows of the mod look (one picture each), and conditions through a console command. Give the user at most five things to play, each with where to click and what should happen, and ask what they saw.

## Previews

A screenshot taken for a visual claim is recorded as an `in-game` preview (`--tool hoi4_screenshot`), and a feature that could not be checked in the game gets `preview.py not-in-game <subject> --reason`: `hoi4-project-rules/references/previews.md`.

## Capability gate

Read the selected provider guidance above and inspect that server's advertised tool list. Use qualified tool names belonging to that server. Do not infer tool names from another provider or assume identical capabilities. If the selected server is unavailable, the platform is not supported, or the answer is "manual", use the manual recipe below and record the in-game part as not run by the agent. Do not automatically fall back to desktop control or another provider.

HOI4 Live Tools is experimental, slower and not thoroughly tested. HOI4 Agentic Setup installs it on Windows and macOS. See references/hoi4-live-tools.md only for this provider's interface, console, save, log and campaign operations.

## When to run

The recorded answer names one of these, and the agent follows it without asking again:

| Answer | What the agent does |
| --- | --- |
| After each feature | A feature test (below) before the feature's `passes` is set, plus the smoke test at the end |
| After each phase | The smoke test when a phase of the build plan is finished, before the next phase builds on it, and at the end. This is the suggested answer when the selected provider supports this platform |
| At the end | The smoke test once every other feature has passed |
| Manual | The short manual recipe at the same points; the user's observations are the evidence. This is the suggested answer when no provider is installed or the platform is not supported |
| No | No in-game step; the completion report says the mod was not checked in game |

The answer may also limit how: for example only while the user is away from the computer, only one game instance, or never on this machine. Follow it as written.

## Load loop

Before the smoke test, and again before a new-mod build is called ready, run the load loop in `references/load-loop.md`. It needs no save and no new game, only a start to the main menu, and it records its result with `python -B .tools/check.py game-load record --log <file>`. Add that record to the smoke test's `evidence`.

## Smoke test

The smoke test is the in-game check of a whole build. With a provider that supports it:

1. Confirm the mod is enabled in the launcher's playset. The tools never change the playset on their own; if it is not enabled, tell the user the one step to take and record a `blocker` (`needs: user`).
2. Launch to the main menu (or reuse the running game), and fail on a crash or a fatal dialog.
3. Mark the logs, start a new game on the mod's start date with one of the mod's own countries as the player's country (some faults crash only then), and run it hands-off (Run form above) to the stop date: 30 in-game days by default, or the date the brief names. Then read the new `error.log` lines. Every new error that points at the mod's files is a defect to fix.
4. Fire each of the mod's event namespaces where the provider has a smoke tool (Live Tools `hoi4_smoke_namespace`, a console command). In the macOS live form only, also sweep the visible screens for raw localisation keys (Live Tools `hoi4_sweep_loc`). On Windows and Linux check localisation offline instead (`check.py`, `hoi4_localisation_inspect`).
5. Read the last save for what the run should show (the mod's country exists, its flags and variables, focus progress by the AI): `hoi4-save-inspection`.
6. Write the result to `docs/mod/evidence/smoke-<date>.md`: provider, game version, run form (hands-off or macOS live), stop date reached, console commands used, new errors with their files, raw keys found, and what the run could not check.
7. Fix every defect, rerun only the affected step, and record the final run. In the ledger set `live_testing.smoke` to `{"passes": true, "evidence": [<the report>], "covers": [<every feature id that has passed>], "played": [<the tag you started as>]}`.

The completion gate requires this record whenever the answer is not "no", and again after a later feature passes, because `covers` must name every passed feature. While the user runs a manual recipe, record the wait with `python -B .tools/check.py gate --wait "<what they are checking>"`.

## Feature test recipe

1. Define the feature, starting conditions and observable expected result.
2. Inspect the selected server's status and state capabilities. Reuse the running session when possible. Confirm the mod and game version before acting.
3. Map each required operation to an advertised tool. Report unsupported operations as a coverage limitation; never invent an equivalent.
4. Obtain a baseline through direct state reads or supported logs. Use screenshots for visual claims only. Save or reload only for persistence claims or when required by the selected provider.
5. Trigger the case with a console command (fire the event, set the flag or variable), record every setup shortcut, and run bounded time hands-off. Do not treat a condition bypassed during setup as proven. Taking a decision or answering a popup through the interface is the macOS live form only (Run form above).
6. Compare observed state and fresh errors against expectations. Fix confirmed source defects and rerun only the affected case. Restart only when changed content requires it and the route supports it.
7. Release any provider lock acquired and leave the session paused when supported. Do not close the game without authorization.

## Manual recipe

When no provider can run the test, write one short, bounded recipe as a checklist file (`docs/mod/in-game-checklist.md`, one `- [ ] <step and what to look for>` line per step), name it in the ledger's `live_testing.checklist`, give it to the user at the agreed point and record what they report:

1. Enable the mod in the launcher's playset, and start the game with the `-debug` launch option if they agree.
2. Start a new game as <nation> on <date>, unpause and let 30 days pass.
3. Look for: <the two to five visible results of the features under test, such as the focus tree opening, an event firing on a date, a decision appearing>.
4. Close the game and say "done". The agent then reads the log itself ([load loop](references/load-loop.md)). Ask for lines of the log only when the user folder is not reachable.

Record their observations as the evidence file and set the ledger as in step 7 of the smoke test, with `"provider": "manual"`. If the user does not answer, record an `in_game` blocker: the gate accepts it only with the checklist file, and the completion report then opens with "Not tested in game" and the checklist.

## Failures and reporting

Use one corrected retry for a failed call, then stop that test path. A completion report never says the mod was seen or loaded in the game unless this run holds the `error.log` or the provider record of that load. A user's word that it works is recorded as the user's, not as a load. Distinguish tool failures from mod defects. Report provider, game version, cases, qualified tools, state/log/screenshot evidence, source-only conclusions and unsupported checks. Agent observations do not replace the user's play session unless the user says so.

## References

- references/setup.md: provider choice, setup and update/repair.
- references/hoi4-live-tools.md: provider-specific operations, installed with that runtime.
- references/load-loop.md: load the mod in the game, read `error.log`, fix and load again, then `check.py game-load record`. Run it before any "ready" for a new mod.
