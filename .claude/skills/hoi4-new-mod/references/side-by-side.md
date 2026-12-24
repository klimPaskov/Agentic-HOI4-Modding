# Building the agreed plan side by side

Part of the [hoi4-new-mod](../SKILL.md) skill. Read once the ledger is agreed and before the first feature is built.

A ledger is not worked off in a row. You make what everything stands on alone, then every feature that needs nothing unfinished goes out at the same time, each to its own `hoi4-feature-builder`. The user does not have to watch: each part is clear, checked and yours to join.

## 1. The common base, by you alone

In a live build the order of "Together, live" in [how-thorough.md](how-thorough.md) counts instead: a helper makes the map while you build. For every other mod nothing else starts before this is done:

1. The map: land, states, provinces and cities. Map tools change shared files and need much memory, so one map call runs at a time and nothing runs beside it.
2. The country tag, colours, name list, history file and party names, so that the country loads.
3. The art style: one flag, one portrait, one icon.
4. `docs/mod/common-base.md`, the names every part uses before the other parts exist: file name per feature, id range or prefix for focuses, events, decisions, ideas and characters, every flag and variable with its meaning and who sets it, sprite names, state and province ids, writing style in three lines. A part that needs an event of another part takes its id from here.

Pictures can start as soon as the style is agreed: one process makes them beside the build, from the list of sprite names. Never start a second picture process.

## 2. Hand out everything that can start

`python -B .tools/check.py gate --next` lists every feature that can start now. Start a builder for each of them in one message, as many as the client runs at once, and the next one when a builder returns. Do not wait for a whole group.

Give each builder a brief that stands alone:

- the ledger row with its acceptance lines, and the path of `common-base.md`, the brief, the canon and the feature's spec
- the files it owns (`owns` in the row). Nobody else writes them, and it writes nothing else
- the ids, flags, variables and sprites it may use and those it must create
- what it takes from other parts, by name, also when they do not exist yet
- the owning skill to read, and the one check it runs before it reports: `python -B .tools/check.py quick --paths <its files>`

Two features never own the same file. Split a large file into one per feature: the game reads every file in a folder. For a file that cannot be split (one focus tree, a shared `.gfx`, `on_actions`), the builders return their block, and you join the blocks.

A large focus tree is one feature per branch, with the positions of each branch fixed in the base, or one builder for the skeleton and then one per branch for effects and texts.

## 3. What each row of the very thorough package needs first

| Can start right after the base | Needs first |
| --- | --- |
| `history`, `politics`, `focus-tree`, `mechanic`, `events`, `decisions`, `manpower`, `equipment`, `characters`, `ideas`, `world` | only the base |
| `forces`, `companies` | the names of the own equipment, from the base or from `equipment` |
| `ai`, `achievements` | the finished `focus-tree`, `decisions` and `mechanic` |
| `sound-text` | each builder writes the texts of its own part. The last pass over all texts comes when the parts are joined |
| `units-3d` | `equipment` and `forces` |

A feature of a later phase may start early when nothing it needs is missing. Set its `passes` only after the earlier phase has passed, because the user gets the phases in order.

## 4. Join, check once, review once

- Join shared files yourself, then run the slow checks once for the whole group of finished parts: `check.py quick`, the script validation, renders, `hoi4.mod_health`. They are the real queue. A run per part costs more time than the building.
- Start the specialist audits of the group at the same time, one per part (in a live build not here: they run once, at the end). A second audit of a part only when the first found a serious fault.
- Send a fault back to the builder that made it, with the finding. Fix a one-line fault yourself.
- Set `passes` with the evidence, commit each feature on its own, and go on until the ledger is done.

Without subagents in the client, build the features one after the other in the order `gate --next` gives.
