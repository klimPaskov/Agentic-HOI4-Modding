---
name: hoi4-new-mod
description: Use for a whole new mod or any big request, such as a new nation, a focus tree or an event chain, to write the brief, scope, canon and feature ledger and build to the completion gate.
---

# HOI4 New Mod

This is the mod-level entry point. It turns a short request such as "Create a highland league mod.", "Make a mod about a second American civil war." or, in an existing mod, "Add a Hanseatic nation with its own focus tree." into four files, agreed with the user, and then builds it, independent features side by side, until the deterministic completion gate passes.

The skill works the same for any idea and any model. It never assumes a setting or a nation, and how much mod it aims at is the user's first answer, never yours: every answer comes from the user, the established material, or a suggested default recorded as one.

## When to use it

- The request names a whole mod, a total conversion, a new world, a set of new countries, or an add-on large enough to span several surfaces (map, countries, focus trees, events, decisions, characters, art).
- The request is big (below), even when the mod already exists.
- The user returns to a mod that has `docs/mod/ledger.json`: follow the session routine below before anything else.

Each ledger feature that needs a deep design still gets its own spec through `hoi4-feature-planning`, and one feature the user asks for on its own uses `hoi4-feature-planning` directly.

## Big or small

Decide this before building, from the request and the mod's files, and never from the model, the wording or the mod:

- **Big:** the request adds something new that has parts on two or more surfaces (map, country, history, ideas, characters, focus tree, events, decisions, units, technology, art, localisation, interface), such as a nation, a focus tree with its rewards, an event chain with its pictures and effects, or a mechanic with its decisions and screens; or you expect to build more than about five features, or to need more than one sitting.
- **Small:** it changes something that exists or adds one self-contained thing on one surface: a fix, a rebalance, a rename, one event, one decision, one idea, one localisation block, one icon.

A big request in an existing mod runs this workflow scaled to the request (below). A small one in a mod without a `docs/mod/ledger.json` needs no brief, ledger or gate: do it directly with the owning skill. In a mod that has a ledger, a small request still gets its row (next section). Record the size and the reason in `docs/mod/decisions.md` for a big request, and say it in one line for a small one. When a small request grows past the line while you work, stop and treat it as big.

## Feedback on a mod with a ledger

When the user answers, reviews, plays or asks for anything on a mod that has `docs/mod/ledger.json`, before you change a file:

1. Split the message into points, one per thing they said or asked, however small ("the flag is dull", "make the map bigger", "rename the faction").
2. Write one `feedback` entry per point in the ledger: `{"id": "f1", "said": "<their words>", "feature": "<row id>"}`, or `{"id": "f2", "said": "...", "reason": "<why it is not built, or what you asked the user>"}`. A point you will build also gets a feature row (a small request needs a row today), with acceptance lines and `passes: false`. A ledger in state `complete` goes back to `building` when you add the row.
3. Show the user the mapping in your reply: each point, then its row or its reason. A point with neither is a fault in your reply.
4. `python -B .tools/check.py gate` fails while an entry names no row and gives no reason, and the prompt hook reminds you on every message once a ledger exists.

## Scaled to an existing mod

The workflow is the same; each step takes only what the request needs:

- **Material.** The mod's files, `canon.md` and earlier `docs/mod/` files are established material: read them first and never ask what they answer (setting, era, tone, art style, naming). Without a `canon.md`, write one from the mod's own files, marking what exists as established.
- **Brief.** A half-page request brief in `docs/mod/requests/<slug>.md`: what is added, where it fits in the existing mod, the build plan. The mod's `brief.md` stays as it is.
- **Consultation.** Ask only the questions of `references/mod-consultation.md` that the request leaves open and the files do not answer, in one message with suggestions.
- **Ledger.** `scope.kind` is `addition` and `scope.request` is the slug; `scope.surfaces` lists only the surfaces the request touches, and one phase (the part that works on its own) is enough unless the request is large. If a finished ledger is still in `docs/mod/`, run `python -B .tools/check.py gate --archive` first: it moves the finished ledger, its progress log and its planning files to `docs/mod/history/`.
- **Art.** Run the style round only when the addition needs a style the mod does not have; otherwise match the existing art.
- **Gate.** The same gate decides when the request is done. Everything else in the mod stays untouched.

## The four files

All of them live in `docs/mod/`, so every session and every client finds them in one place.

| File | What it holds | Reference |
| --- | --- | --- |
| `brief.md` | The one-page creative brief: setting, era and start date, map concept, playable nations, tone, visual style, and the build plan: the playable core and the expansions | `references/creative-brief.md` |
| `canon.md` | The canon policy: what is established, what is proposed, and who may promote a proposal | `references/canon-policy.md` |
| `decisions.md` | Every consultation answer and default, with its origin | `references/mod-consultation.md` |
| `ledger.json` | The machine-readable feature ledger: features, dependencies, acceptance checks, evidence and a `passes` flag set only with evidence | `references/feature-ledger.md` |

`progress.md` sits beside them: a short log each session appends to (what it built, what it verified, what is next).

`lessons.md` sits beside them too: this mod's learned lessons, written only through `python -B .tools/learn/learn.py` (the `hoi4-project-rules` reference `skill-maintenance.md` says when). Create it with the others by running `python -B .tools/learn/learn.py init`, which writes the empty header.

## Workflow

1. **Inspect.** Read `CLAUDE.md`, the mod's files and any existing `docs/` material. An empty mod is quick. Never ask what the files answer.
2. **Planning round.** Run `python -B .tools/check.py plan --start mod --name "<name>"` (or `--start addition --request <slug>`) and, for a whole mod, ask how thorough it should be before anything else (`references/how-thorough.md`: quick try, solid mod, very thorough). Read `references/identity.md` before that first message: its research helpers start with it. Then follow `references/planning-round.md`: research, creative directions, the choice the autonomy level gives to the user or to you, and the vision. A broad prompt runs at the `checkpoints` level unless the user said otherwise: the run stops with the user at exactly four checkpoints, `concept`, `ledger`, `playable` and `release` (`references/planning-round.md`), and everything reversible in between is yours to decide. `python -B .tools/check.py plan` names the next missing step, and the gate blocks a stop until it is done or you wait for the user.
3. **Draft the brief.** Fill `references/creative-brief.md` from the request and the chosen direction, with a suggested answer for every field the request leaves open. Say which fields are suggestions.
4. **Consult once.** Ask the questions of `references/mod-consultation.md` that the chosen direction did not settle and the autonomy level leaves to the user (`planning-round.md`), in one grouped message, each with its suggested answer and a one-line reason, then list what you will decide yourself. The user can answer "use your suggestions". Before you end the turn to wait, run `python -B .tools/check.py gate --wait "<one-line summary of the questions>"`. At the autonomous level, apply the suggestions and record them as `agent default`. At the `checkpoints` level the consultation is the `concept` and `ledger` checkpoints, recorded with `plan --checkpoint`, and every reversible detail you decide alone goes under `## Decided alone` in `decisions.md`.
5. **Record.** Write the answers to `docs/mod/decisions.md` (origin `user`, `established` or `agent default`), finish `brief.md`, and write `canon.md` from `references/canon-policy.md`. Run `python -B .tools/learn/learn.py init` to create the empty `docs/mod/lessons.md`.
6. **Plan the whole mod (or the whole request) in phases.** The brief's build plan aims at the complete mod the idea implies, built in order: a playable core first (the country, its map presence, a focus tree and the first events), then each expansion. The mod is playable after every phase, and nothing is cut: an expansion is the next part of the same mod, never a later maybe. Shrinking the plan needs the user's approval.
7. **Fix the art style early.** Make the ledger's first art feature the style round: a few pictures in the brief's style (a flag, a portrait, an icon), picked by you. At the default level this is not a stop: list the style under `## Decided alone` and show it at the `playable` checkpoint. At the interactive level show it once with `gate --wait`. Show the style as rendered samples, side by side, never as words alone, and render what you changed (`hoi4.gui_render`, `hoi4.event_render`, `hoi4.map_inspect`) and fix plain faults before you call anything ready. Every feature that needs art depends on it, and after it each feature makes its own art.
8. **Write the ledger.** Break the scope into features with `references/feature-ledger.md`: one row per buildable unit that covers every surface of `scope.surfaces`, each in its `phase`, with dependencies in build order, acceptance criteria, machine checks where a file or count proves part of it, the `vision` pillars it serves, and `passes: false`. Set `state` to `building` once the user has agreed the plan (at the default level, once the `ledger` checkpoint is recorded), or once you applied the suggestions because the user said to work without questions.
9. **Build side by side.** Follow `references/side-by-side.md`: make the common base alone (map, tag, names, ids, flags and variables, style), then give every feature that can start to its own `hoi4-feature-builder` at the same time, each with its own files, and join, check and audit the finished parts as a group. What holds for each feature: open the owning skill (`hoi4-map-states`, `hoi4-focus-trees`, `hoi4-events`, `hoi4-decisions-missions`, `hoi4-characters-leaders`, `hoi4-imagegen` and the others in `CLAUDE.md`), write a feature spec with `hoi4-feature-planning` when the feature needs design depth, implement it completely, run its checks (`hoi4.script_guard` on the files you wrote, `hoi4.package_check` on the feature's manifest, `hoi4.mechanic_test` for an effect that changes numbers or flags, `hoi4.unit_inspect` for units: `hoi4-project-rules` `mcp-usage.md`, Route notes), have the matching specialist audit it (`references/feature-ledger.md`, Independent audit), and only then set `passes: true` with the evidence paths. Evidence is what landed: a file of the built mod, a render, a capture or saved check output. A spec, a pilot copy or a plan is never evidence that a game-content feature passed, and the gate rejects a row whose evidence is only those.
10. **Before you say it is ready.** Never tell the user a build is ready to play or review while a gate row is open or a review of yours found a fault. Record each fault from an audit, a review or a check in the ledger `faults` list (`{"id", "text", "found_by", "fixed": false}`), fix it, then set `fixed: true` with the proving path in `evidence`. A known fault is fixed first, never listed beside an invitation to test. Run `python -B .tools/check.py gate --ready` in the same turn: say "ready" only when it exits 0, and run `hoi4.mod_health` once before it (about 3 to 5 minutes on a large mod). A passing `--ready` leaves a readiness stamp that goes stale on any later change to the ledger or a mod file, so run it again after your last edit, and again after each user message that changed anything. The Stop hook blocks an answer that calls the build ready without a fresh stamp. Load the mod in the game yourself before that: the load loop of `hoi4-live-playtest` (`references/load-loop.md`) starts the game, reads `error.log`, and you fix the mod's lines and load again until none names the mod, then run `python -B .tools/check.py game-load record --log <file>`. The gate fails a stale or non-empty record when HOI4 Live Tools is installed. Without Live Tools the report must say the mod was not loaded in the game and give the manual check.
11. **Finish at the gate.** `python -B .tools/check.py gate` passes only when `gate --ready` has exited 0 on the current files (the stamp), every feature has passed with evidence or carries a recorded true blocker, no placeholder is left, and the static checks are clean. At the default level, stop at the `release` checkpoint (`plan --checkpoint release --shown`) and record the reply. Then write the completion report that `CLAUDE.md` section 5 requires, with the `## Decided alone` list, set `state` to `complete`, and lead the report with what the user must do (for example enable the mod in the launcher).

## Session routine

Every session, a resumed one and a new one after a context reset alike, starts the same way. In Claude Code the `SessionStart` hook prints this routine with the features that can start; other clients run `python -B .tools/check.py gate --next`.

1. Read `docs/mod/progress.md`, the ledger, `brief.md` and `canon.md`.
2. Run the baseline: `python -B .tools/check.py quick` (and `python -B .tools/check.py gate`). Fix a regression before new work.
3. Take every feature the gate lists as ready: open, unblocked, with all dependencies passed. Hand them out side by side (`references/side-by-side.md`).
4. Build it, verify it, record `evidence` and set `passes`, append to `progress.md`, run `python -B .tools/check.py gate --ready` when it was the last open row and before any hand-over message, and commit the feature on its own.
5. Run `python -B .tools/check.py gate` and continue with the features that became ready.

One commit per feature keeps each change reviewable and lets a new context pick up from the files alone. Subagents research, build, audit and make assets; the main agent still owns the common base, the shared files, every feature's evidence and its `passes` flag.

## The completion gate

`python -B .tools/check.py gate` is the same check in every client. In Claude Code the project's `Stop` hook runs it and keeps the session working while the ledger has open features. It lets a stop through when:

- every feature has passed with evidence or has a recorded `blocker`, the checks are clean, and the in-game smoke test is recorded as the user's in-game testing answer requires;
- you are waiting for the user: run `python -B .tools/check.py gate --wait "<question>"` before you ask; the user's reply clears it;
- another chat builds this mod (a hook says so): do only this chat's request. Run `python -B .tools/check.py gate --take-over` first when the user wants to continue the build here or answers its open question;
- the agreed plan is intact: once the ledger is `building`, the gate records each feature's acceptance lines and machine checks in `docs/mod/ledger.lock.json` and fails when one is removed, reworded or lowered. You may add features, lines and checks. To change what the user agreed, run `python -B .tools/check.py gate --amend <feature|scope> --reason "<why>"`, ask the user the question it prints, and after their yes run `--amend <feature|scope> --approve --user-said "<their words>"`; the words must be in a message they sent after the question. If they say no, restore the text;
- the user told you to stop: run `python -B .tools/check.py gate --pause "<their words>"`, and `--resume` when they return;
- its cap is reached: three blocks in a row with no change to the files, or 30 in one session.

A blocker is only a true blocker: a decision, asset or approval only the user can give, a credential, money, access, an in-game check that cannot run here, or a missing tool. Difficulty, length and an unfinished design are not blockers, and a reduced version is never recorded as passed (`CLAUDE.md` section 5). A missing picture, icon or portrait is open work, not a blocker: make it with `hoi4-imagegen` in the agreed style. While the user looks at a picture round or answers a question, use `gate --wait`, not a blocker.

## Rules

- `passes` changes to true only after the feature's acceptance criteria are met and its evidence files exist: check output, a spec section, a render, a log, a report. Never edit `acceptance` or remove a feature to make the gate pass; the gate fails on it. A change needs the user's approval through `gate --amend` and a line in `decisions.md`.
- Keep established material apart from proposals as `canon.md` says. Write player-facing text only from established canon or from proposals the brief allows the agent to settle.
- Record every default you apply in `decisions.md` and list it in the final report.
- Never tell the user a build is ready to play or review unless `gate --ready` exited 0 on the current ledger and files (a stale stamp does not count).
- Do not stop to ask routine questions. At the default level stop only at the four checkpoints, and list what you decided alone. After the consultation, ask again only at the hard gates of `hoi4-feature-planning/references/consultation-questions.md`.

## References

- `references/how-thorough.md`: the first question, the package a very thorough country covers, and the plan as pictures.
- `references/side-by-side.md`: the common base, the brief of a builder, what each part needs first, and joining the parts.
- `references/identity.md`: what makes the mod its own: research by four helpers at minute 0, directions, the signature mechanic, the look sheet and the swap test. Read it before the first message.
- `references/planning-round.md`: research, creative directions, the choice, the vision, how effort scales, and the three autonomy levels (checkpoints, the default, interactive and autonomous).
- `references/creative-brief.md`: the brief template and the build plan in phases.
- `references/mod-consultation.md`: the mod-defining questions with suggested answers, and how to record them.
- `references/canon-policy.md`: established and proposed material, and how a proposal is promoted.
- `references/new-country-load-package.md`: the name list, the normal 1936 start, the descriptor version and the idea rules a new country needs to load. `.tools/audits/new_country.py` writes the name list.
- `references/feature-ledger.md`: the ledger format (including `scope.kind` and `scope.request` for a big request in an existing mod), the feature catalogue by surface, machine checks and blockers.
