---
name: hoi4-mod-compatibility
description: Use for submods, compatibility patches, mods that must work beside others or on Kaiserreich and other overhauls, and updating a submod after its parent changes.
---

# HOI4 Mod Compatibility

This skill makes a mod work with other mods: a submod built on a parent mod, a patch that lets two or more mods run together, a mechanic adapted to an overhaul, and the upkeep when a parent updates. The user needs to know nothing about load order or overrides: the agent finds out, decides the routine parts itself and asks only about trade-offs of design, balance or story.

Read [engine-facts.md](references/engine-facts.md) before any step. It says what HOI4 checks when files load, what it checks while the game runs, and which facts are still unverified. Never invent a trigger, a way to detect a mod, or a partial override: HOI4 has neither of the last two.

The rules for writing any content compatible by design are `hoi4-project-rules` coding style rule 16 and the `compat-rules` check. This skill adds the multi-mod work.

## Result classes

Every feature and every pair of mods gets exactly one class, with its evidence. Never call anything compatible from a launch or a static check alone.

| Class | Means | Evidence it needs |
| --- | --- | --- |
| verified | Works in the combination as designed | A game run of the combination that exercised the feature (log lines, screenshot or Live Tools result), plus the static report |
| adapted | Works after a change in the mod itself that keeps its intended effect (dynamic selection, a guard, an adapter) | The static report clean for it, and a game run, or else also `untested` |
| patched | Works through a separate patch mod loaded after both | The patch, its load order, the static report on the patched playset |
| partial | Some parts work, named parts are off or degrade, the rest of the mod is unharmed | The list of parts and why, each with its class |
| incompatible | Cannot work without rebuilding a parent, for a stated reason (for example both replace the map, or the feature is about a country the other mod removes) | The concrete conflict from the static report or the setting |
| untested | Nobody ran it | The exact check to run |

A class without a game run is at best `adapted (untested in game)`. Write versions: game, every mod with its `version` and Workshop id, and the load order.

## Step 1: know the playset

1. List the mods by their real folders: Workshop content (`steamapps/workshop/content/394360/<id>`), the user's `mod/` folder, and the launcher's playset when the user names one. Read only. Never subscribe, unsubscribe or change the launcher's data. A mod the user does not have is a question for the user.
2. Read each `descriptor.mod`: `name` (exactly), `version`, `supported_version`, `dependencies`, `replace_path`.
3. Order: a parent first, then its extensions, then patches. A mod with many `replace_path` lines (an overhaul such as Kaiserreich) must load before anything that adds to the folders it replaces (engine fact 7).
4. Run the playset report (below) for that order. It shows which files win, what `replace_path` removes, which definitions two mods both define, and which references of your mod the playset no longer defines.
5. When both mods are registered Agent Tools workspaces, also run `hoi4.compat_check {"mode":"mod","workspaceId":"<yours>","other":"<theirs>"}`. It compares both load orders: shared files and who wins, duplicate ids, dropped definitions and hooks, `replace_path` losses. Its `no_conflicts` means only that the two mods share no file or definition, not that they work together: references to things the other mod lacks are the playset report's job. A status other than `ok` means not checked: say so, never read it as clean. It cannot read a Workshop mod that is not a registered workspace (`WORKSPACE_NOT_REGISTERED`).

## Step 2: classify what the report found

Go through the report from the top. For each item pick one line:

- A file of your mod at the same path as a parent's file, where your change is small: move your additions into a new file. That is the most common fix and needs no question.
- A file both mods must change (a map file, a country history, a vanilla window): the patch carries one merged copy. Write it from the parent's current file plus your change, never from vanilla.
- Your files removed by a parent's `replace_path`: load after the parent. If your mod must load first for another reason, the parent's folder wins and the content is `incompatible` until a patch re-adds it.
- A definition both mods define (same idea, event, scripted effect): rename yours with your prefix when you own it. When the duplicate is on purpose (an override of the parent's definition), keep it in the patch only, and test which copy the game keeps (engine fact 8).
- A reference the playset no longer defines (a vanilla ideology, tag, focus, technology or idea the parent removed): replace it with runtime selection where the intent allows (engine facts 21 and 22), or route it through the adapter file and give the patch a version for that parent. When the feature is about something the parent does not have (a Soviet collapse in a world without the Soviet Union), it is `incompatible` or needs a design decision: ask the user, with the alternatives.
- Unclear what it means for play: it is `untested`, with the check.

Routine technical fixes (renames, moves, guards, load order, dependency names) are yours to make. A change of balance, story or design goes to the user with two or three alternatives and what each costs, at the autonomy level the user chose.

## Step 3: build it

- **Compatibility patch.** A new mod, `dependencies` naming every mod it patches exactly, loaded last. It holds only what it changes: merged copies of named files, adapter files with the other mod's version of each trigger, renamed duplicates. Never copy a parent's content wholesale, keep the parents' licences and credit them, and write in its description which versions it was made for.
- **Submod.** Make the mod with HOI4 Agentic Setup (as `hoi4-new-mod` says), then add `dependencies = { "<parent name>" }` to `descriptor.mod` and the user's `mod/<name>.mod`. Learn the parent's conventions first (its prefix, folder layout, event namespaces, how it writes focus trees and decisions, its look) from its files, and build in them. Add, never copy: new files with your prefix, overrides only where the design needs them, each marked `# compat: intended override (<reason>)`.
- **Mod compatible by design.** Coding style rule 16: runtime selection, guards, one adapter file for outside references, scaled grants. Optional integrations follow engine fact 13.

## Step 4: check and report

1. `python -B .tools/check.py quick`, which runs `compat-rules` on the changed files. Fix every warning you can, mark the rest with their reason.
2. The playset report again, on the final order. Nothing your mod needs may be left in `unresolved` without a class.
3. In-game: load the combination as `hoi4-live-playtest` allows, read `error.log` for your files, and run the features that touch the other mod. Without a run, the class says `untested` and the report gives the exact check.
4. Write the report from [report-template.md](references/report-template.md): playset and versions, one row per feature with its class and evidence, what was changed and why, what a person must decide, and what is untested.

## When the parent updates

For a game update, `hoi4.compat_check {"mode":"patch","workspaceId":"<yours>"}` records the vanilla files your mod overrides for the installed build, and after the update lists which of them the update changed. Run it once now so a baseline exists.

1. Keep the parent version you built against in the report (version string and, for a Workshop mod, the date of the folder).
2. Compare the old and the new parent folders: files added, removed or changed, and in the changed files the definitions added, removed or renamed. Only definitions your mod overrides or references matter. Keep a copy of the old parent folder before the update replaces it (a Workshop update overwrites it in place), then run the playset report once with the old parent and once with the new one, with the same `--subject` and `--baseline`. Every id in the new report's `unresolved` that the old report lacks is a reference the update broke.
3. For each one: an override of a changed parent file must be re-merged from the new file, a reference to a removed id must move (rename map from the diff, or a design question), and a new parent definition that clashes with yours needs a rename.
4. Run Step 4 again and write what changed in the report and in the mod's changelog.

## Tools

- `.tools/check.py quick` and `full` run `compat-rules` (see `.tools/README.md`).
- HOI4 Agent Tools: `hoi4.source_lookup` finds where a symbol is defined and used, `hoi4.mod_index` summarises a mod, and `hoi4.compat_check` compares two registered mod workspaces (mode `mod`) or lists base-game files a game update changed under your overrides (mode `patch`). `compat_check` does not yet read Workshop mods or a whole playset: use the playset report for those.
- The playset report: `python -B .tools/audits/playset_report.py --game <game dir> --mod <first mod> --mod <next mod> --subject "<your mod's descriptor name>" --baseline --json <out.json>`, with the mods in load order. It reads only. Large mods take minutes (Kaiserreich plus a large event mod: about 11), so run it in the background. Its `unresolved` lists use `playset_breaks` for what the playset took away and `already_missing_on_base_game` for your mod's own gaps.
