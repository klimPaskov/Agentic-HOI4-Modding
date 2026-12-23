# Planning round and autonomy

Part of the [hoi4-new-mod](../SKILL.md) skill. Read after you judged a request big and before you write the brief.

A broad request such as "Make me a highland league mod." can become many different mods. The planning round finds out which one the user wants before anything is built: research first, then a few coherent creative directions, the user's choice, and a vision that every feature is checked against. `python -B .tools/check.py plan` checks each step from the files, and the gate will not let a build start, or a turn end, while a step is missing.

## Effort follows the request

| Request | Round | What the files need |
| --- | --- | --- |
| Small: a fix, a tweak, one event, one icon | none | Nothing. No ledger, no plan. Do it directly |
| Big addition to an existing mod | light (`--start addition`) | 3 sources (one `vanilla`), 2 directions, 1 to 4 pillars |
| A whole mod as a quick try (`plan --depth quick`) | light | As the row above |
| A whole mod, live, solid or very thorough | as the rows beside it, and [identity.md](identity.md) | 16 facts of 4 kinds (3 of them `art`), `identity.md` filled, the swap test passed |
| A whole mod or total conversion | full (`--start mod`) | 6 sources of 3 kinds (one `vanilla`), 3 directions, 3 to 6 pillars and a `Not this mod` list |

An addition that changes what the mod is about (a new continent, a second protagonist) may take the full round: record `"tier": "full"` in the ledger's `planning`. The round is never made lighter than the table.

## Steps

1. **Start.** `python -B .tools/check.py plan --start mod --name "<mod name>"` (or `--start addition --request <slug>`). It writes `docs/mod/research.md`, `directions.md`, `vision.md` and a ledger in `planning`, and prints the autonomy level. It also prints what HOI4 Agentic Setup did not install: with no image-generation route, put the choice to the user in your first message (add one with Setup, or vanilla art and their own pictures later) and record it as the `Art route` row of `decisions.md`, which the gate checks. With no in-game testing route, the in-game test becomes a checklist for the user.
   For a whole mod the next message asks one thing only, how thorough it should be ([how-thorough.md](how-thorough.md)). It is not one of the four checkpoints. The research helpers of [identity.md](identity.md) start with that message and work while the user answers.
2. **Research.** Fill `research.md` with real sources, one line each: `- [kind] what it shows and how this mod uses it (where)`. Use the HOI4 MCP for every `vanilla` precedent (`hoi4.reference_search`, `hoi4.source_lookup`), the approved reference mods for `mod`, and real books, myths and history for the rest. Never invent a source. Then write what the sources settle and the questions they leave open. The user's other mods in the game's `mod` folder are not a source: open one only when the user names it, so that a new mod never copies an older one by accident.
3. **Directions.** Write each direction in `directions.md` as a whole mod the request could become, with five lines: Gameplay (the core loop), Look (art direction), Lore (premise, people, conflict), Mechanics (the new systems and screens) and Build (the surfaces, the risky parts, what the tools cannot do yet). Directions must really differ: a different core loop, story or look, never one idea in three sizes. For a highland league, for example, a mountain republic defending its passes in 1936, a confederation of valley towns merging through decisions, and a pulp race between the powers to claim a lost mine. Add a `## Recommendation` with the direction or blend you suggest and why.
4. **Ask, or choose.** Record the checkpoint before you end the turn, or the stop is lost. What the level says (below); at the default level this is the `concept` checkpoint. To ask, send one message: each direction in three or four lines, your recommendation, and only the questions that matter for the choice, each with a suggested answer. Offer a concept picture when a direction's look is hard to imagine, and label it a concept. Before you end the turn, at the default level, record the checkpoint with `python -B .tools/check.py plan --checkpoint concept --shown "<what you showed>"` (it records the stop and the wait; `gate --wait` is refused until it is recorded); at the interactive level run `python -B .tools/check.py gate --wait "<one-line question>"`. Then end the turn. When the user answers, record their words as sent: `python -B .tools/check.py plan --choose "<choice or blend>" --user-said "<their words>"`. If they want changes, revise `directions.md` and ask again: refining is normal, and each `--choose` keeps the earlier choices. At the default level record both: the stop with `plan --checkpoint concept` (see Autonomy levels) and the pick with `--choose`.
5. **Vision.** Turn the choice into `vision.md`: pillars, each one testable sentence about what the player feels or can do, and what the mod deliberately is not. The brief, the canon and every feature follow it.
6. **Brief, consultation and ledger.** Continue with the skill's workflow (brief, the mod-defining questions the level allows, ledger). Every ledger feature lists the pillars it serves in `"vision": ["V-1"]`, and every pillar needs a feature. Set `state` to `building` once the level's agreement is in.
7. **While building.** At the interactive level, when a phase is finished show it to the user (renders, previews labelled by kind, what to try in game), run `gate --wait`, and record their reply with `python -B .tools/check.py plan --review <phase> --user-said "<their words>"`. The gate refuses a later phase's passed feature until then. At the default level the `playable` and `release` checkpoints do this. Before setting a feature's `passes`, reread its pillars and check the work serves them.

## Autonomy levels

A broad prompt gets the `checkpoints` level unless the user said otherwise. The level comes from what the user said in this mod, then their standing preference, then the default. `python -B .tools/check.py plan --level` prints it, and the session-start hook prints it in Claude Code.

| | Checkpoints (default) | Interactive | Autonomous |
| --- | --- | --- | --- |
| Creative direction | the user picks, at the `concept` checkpoint | the user picks | you pick, `--choose ... --reason "<why>"` |
| Questions | only at the four checkpoints below | every design choice, grouped, with suggestions | none; record each default with its reason |
| Stops | `concept`, `ledger`, `playable`, `release` | the checkpoints and after every phase | none; run to the end and report |
| Always | research, directions, vision, `## Decided alone` in `decisions.md`, the gate | the same | the same |

## Checkpoints

The default level stops the run at exactly these four points and nowhere else. Between them decide every reversible detail yourself (ids, file layout, names, order, balance numbers, art details) and list each one under `## Decided alone` in `docs/mod/decisions.md` with its reason. The final report repeats that list.

1. **`concept`**: the directions with your recommendation and the vision. Needs the user's pick.
2. **`ledger`**: the feature ledger and the phases, shown as pictures of the land and the tree and a list of systems ([how-thorough.md](how-thorough.md)), before any build. Needs the user's agreement, which the gate then locks.
3. **`playable`**: the finished first phase, shown with previews and what to try in game.
4. **`release`**: the finished mod, `gate --ready` green, with the Decided alone list and what the user must do.

A checkpoint counts only when it has a recorded stop and the user's reply after it. Show the user what the checkpoint covers, run `python -B .tools/check.py plan --checkpoint <name> --shown "<what you showed>"` (it records the stop and the wait), and end the turn. After the reply run `python -B .tools/check.py plan --checkpoint <name> --user-said "<their words>"`. The gate refuses to build before `concept` and `ledger`, refuses a later phase's passed feature before `playable`, and refuses to finish before `release`. The words must be in a message sent after the stop. Until the reply is recorded, a hook refuses every file write and names the command. The kit check `python -B .tools/check.py plan --check-skill` fails when this section or the levels table drifts.

At the default level an amendment of agreed checks (`gate --amend`) that is not about money, a credential, deleting the user's work or reducing what they asked for is not a stop of its own: keep building on the agreed text, collect it, and ask it in the next checkpoint message (`gate --amend --reason` says so).

The weight of a decision decides more than the level. At any level, ask before anything that needs money, a credential, deletes the user's work or reduces what they asked for. At every level, decide trivial things yourself.

**Changing the level.** The user can say it at any time ("just build it", "check with me", "only ask at the checkpoints"). The prompt hook notices such words and prints the command. Record it with `python -B .tools/check.py plan --autonomy <level> --user-said "<their words>"`, add `--everywhere` when they mean every mod (it is then stored in the learning system's user file), say the new level in one line and follow it from the next step on.

## When nobody answers

A benchmark or an unattended run may answer only "Use your suggestions." That is the user's answer: record it as their words with your recommendation as the choice. It never approves a smaller mod than the one agreed.
