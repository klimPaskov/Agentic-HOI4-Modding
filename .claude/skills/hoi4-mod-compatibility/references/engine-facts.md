# Engine facts for compatibility work

Part of [hoi4-mod-compatibility](../SKILL.md). Every fact names its evidence. `[wiki]` is the kit's wiki snapshot, `[docs]` the installed game's `documentation/`, `[vanilla]` the installed game files (1.20.1), `[game-tested]` a run of the game with the log named, and `[unverified]` still needs the check written after it. Never build on an `[unverified]` fact without saying so in the report.

## Loading and load order

1. The base game loads first, then the DLC folders, then the user folder, then the mods. Mods load in the order of their `.mod` file names unless `dependencies = { "Exact name" }` places a mod after the ones it names. [wiki] [modding.md, Loading files](../../../../hoi4_wiki/modding.md#loading-files)
2. `dependencies` only orders mods. It does not make a mod required, and a misspelt name silently does nothing. Copy the parent's `name` from its `descriptor.mod` exactly. [wiki] [modding.md, Common mistakes](../../../../hoi4_wiki/modding.md#common-mistakes)
3. The launcher keeps playsets in `launcher-v2.sqlite` (`playsets`, `playsets_mods` with `position`), and `dlc_load.json` lists the enabled mods for the next start. Neither format is documented, so read them only, never write them. [unverified: local observation of launcher-v2.sqlite]
4. Of several files with the same relative path, only the last-loaded one is read, whole. A mod file at a base-game path therefore also replaces that file in every mod loaded before it. [wiki] [modding.md, Loading files](../../../../hoi4_wiki/modding.md#loading-files)
5. HOI4 has no partial override. `INJECT:`, `REPLACE:` and `TRY_INJECT:` of other Jomini games appear nowhere in the 1.20.1 `documentation/` or `common/`. Changing one definition means adding a definition of the same name in another file, which then counts as a duplicate (fact 8). [vanilla] grep of `documentation/` and `common/`, 1.20.1
6. `replace_path = "a/b"` unloads every file directly in `a/b`, not in its sub-folders, from the base game and from every mod loaded before the mod that says it. Mods loaded after it keep their files there. It does not change the order. The game reads it from the user-side `mod/<name>.mod` file. [wiki] [modding.md, replace_path](../../../../hoi4_wiki/modding.md#replace_path)
7. A mod that loads before a `replace_path` mod loses its files in those folders. Kaiserreich 1.7.2 replaces 70 folders, among them `events`, `common/on_actions`, `common/scripted_effects`, `common/scripted_triggers`, `common/ideas`, `common/ideologies`, `common/technologies`, `common/decisions` and `history/states`. So a mod meant to run with Kaiserreich must load after it, and then its own same-path files replace Kaiserreich's. [vanilla] Kaiserreich `descriptor.mod`, Workshop 1521695605
8. Inside the loaded files, definitions are read in ASCII order of file names across all sources. What a duplicate name does depends on the file type: two states with one ID keep the first, two sprites of one name keep the later one, duplicate national focuses break prerequisite lines. [wiki] [modding.md, Loading files](../../../../hoi4_wiki/modding.md#loading-files). Duplicate scripted triggers: the later-evaluated one wins [docs] `hoi4-scripted-triggers-effects` rule 21. [unverified for scripted triggers in a second mod: probe 21 below]
9. Hooks of the same `on_actions` name in several files all run. [vanilla] 14 vanilla files define `on_startup` (`hoi4-on-actions` rule 3)
10. Only `common/`, `events/`, `history/` and most of `map/` change the checksum. A mod that only changes `localisation/`, `interface/`, `gfx/`, `music/` or `sound/` keeps multiplayer and achievements. [wiki] [modding.md, checksum](../../../../hoi4_wiki/modding.md#loading-files)

## Detecting what is loaded

11. No trigger tells which mods are loaded. The 615 triggers in `triggers_documentation.md` have none (`has_dlc` is for DLC). [docs] `triggers_documentation.md`, 1.20.1
12. What a running game can tell: whether a country exists (`country_exists`, `exists`), a global flag another mod sets (`has_global_flag`), a game rule option (`has_game_rule`), a DLC (`has_dlc`), and every runtime fact of countries and states. A mod can be detected only through a flag or a definition that mod documents. [docs] `triggers_documentation.md`
13. Optional integration pattern: your mod defines `PREFIX_has_<other> = { always = no }` in `common/scripted_triggers/PREFIX_compat_triggers.txt`. A compatibility patch, loaded after both mods, ships a file of the same path with `always = yes` and the integration. Same path means the patch's file replaces yours whole (fact 4), so the result does not depend on fact 8. [wiki] fact 4

## What must exist when files are parsed

The checks below are the compatibility probe (`probe` in the kit-compat lane): one hidden event per case, fired by `on_startup` for Germany, logging `start`, the branch taken and `end` to `game.log`, and its parse errors in `error.log`. Each line gives the case and its result.

14. A tag no `common/country_tags` file defines, used as a scope (`ZZQ = { ... }`) or in `tag = ZZQ`, `country_exists = ZZQ`. [unverified: probe 1 to 3]
15. An ideology the playset does not define, in `has_government` or `set_politics`. [unverified: probe 4, 12]
16. A technology, focus or idea the playset does not define, in `has_tech`, `has_completed_focus`, `has_idea` or `add_ideas`. [unverified: probe 5 to 7, 11]
17. A call of a scripted effect or trigger nobody defines. [unverified: probe 8, 9]
18. A state ID the map does not define, used as a scope. [unverified: probe 10]
19. A tag that is defined but has no country at the moment (a releasable): `country_exists` is false, and effects inside its scope. [unverified: probe 14]
20. An unset variable used as a country target, and a `meta_effect` that builds a scope from an undefined tag at runtime (`meta_effect` text is parsed when it runs, so it is the one way to name something that may not exist without a load error). [unverified: probe 15 to 17]

Until a fact above is game-tested, treat every reference to something the playset may lack as a load error that can drop the whole event, decision or effect holding it, as unknown scripted effect arguments do ([load-rules](../../../../.tools/README.md), game-tested on 1.20.1). That is the safe assumption, and it is why the adapter file exists.

## Runtime selection that needs nothing to exist

21. These pick countries and states at runtime and need no fixed name: `every_country`, `random_country`, `any_country`, `every_neighbor_country`, `every_owned_state`, `random_owned_controlled_state`, `capital_scope`, `every_state` with a `limit`, saved event targets and variables holding a scope. [docs] `effects_documentation.md`, `triggers_documentation.md`
22. Scale values from runtime numbers: `num_of_factories`, `num_of_military_factories`, `manpower_k`, `max_manpower_k`, `num_of_controlled_states`, `stability`, `has_war_support`, `threat`. The plain `manpower` variables overflow near 2.1 million. [docs] `dynamic_variables_documentation.md` and `hoi4-project-rules` coding style rule 15

## What no static check can tell

23. Whether two mods' content plays well together: balance, pacing, AI behaviour, whether a chain of events still makes sense in another setting. Report these as untested until a run of the combination shows them.
24. Whether a launch or a clean `error.log` means compatible. It does not: it only means nothing failed to parse. Say "loads without errors" and nothing more.
