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
8. Inside the loaded files, definitions are read in ASCII order of file names across all sources. What a duplicate name does depends on the file type: two states with one ID keep the first, two sprites of one name keep the later one, duplicate national focuses break prerequisite lines. [wiki] [modding.md, Loading files](../../../../hoi4_wiki/modding.md#loading-files). Duplicate scripted triggers: the later-evaluated one wins [docs] `hoi4-scripted-triggers-effects` rule 21. Two files of one mod defining one scripted trigger: the file later in ASCII order wins (`zz_` over `aa_`). [game-tested: probe 21]
9. Hooks of the same `on_actions` name in several files all run. [vanilla] 14 vanilla files define `on_startup` (`hoi4-on-actions` rule 3)
10. Only `common/`, `events/`, `history/` and most of `map/` change the checksum. A mod that only changes `localisation/`, `interface/`, `gfx/`, `music/` or `sound/` keeps multiplayer and achievements. [wiki] [modding.md, checksum](../../../../hoi4_wiki/modding.md#loading-files)

## Detecting what is loaded

11. No trigger tells which mods are loaded. The 615 triggers in `triggers_documentation.md` have none (`has_dlc` is for DLC). [docs] `triggers_documentation.md`, 1.20.1
12. What a running game can tell: whether a country exists (`country_exists`, `exists`), a global flag another mod sets (`has_global_flag`), a game rule option (`has_game_rule`), a DLC (`has_dlc`), and every runtime fact of countries and states. A mod can be detected only through a flag or a definition that mod documents. [docs] `triggers_documentation.md`
13. Optional integration pattern: your mod defines `PREFIX_has_<other> = { always = no }` in `common/scripted_triggers/PREFIX_compat_triggers.txt`. A compatibility patch, loaded after both mods, ships a file of the same path with `always = yes` and the integration. Same path means the patch's file replaces yours whole (fact 4), so the result does not depend on fact 8. [wiki] fact 4

## What must exist when files are parsed

The checks below come from the compatibility probe: one hidden event per case, fired by `on_startup` for Germany, logging `start`, the branch taken and `end` to `game.log`, with parse errors in `error.log`. Run on HOI4 1.20.1 (Linux build), 2026-12-04. "Load error" means an `error.log` line before the game starts. "Runtime error" means a line with a game date.

In every case the event still ran to its end. The engine drops the one invalid line or block, logs it, and runs the rest. [game-tested]

14. A tag no `common/country_tags` file defines. As a scope (`ZZQ = { ... }`) it is a load error ("Unknown effect-type: ZZQ") and the block is dropped. In `tag = ZZQ` and `country_exists = ZZQ` it is false with no error. So a guard does not save a scope on an undefined tag: name such a tag only in the compatibility patch, or build the scope with `meta_effect` (fact 20). [game-tested: probe 1 to 3]
15. An ideology the playset does not define. `has_government = totalist` is a load error and false. `set_politics = { ruling_party = totalist }` is a load error, then a runtime error, and changes nothing. [game-tested: probe 4, 12]
16. A technology, focus or idea the playset does not define. `has_tech` (load and runtime error), `has_completed_focus` (load error) and `has_idea` (runtime error) are false. `add_ideas` is a runtime error and adds nothing. [game-tested: probe 5 to 7, 11]
17. A scripted effect nobody defines is a load error and the call is dropped. **A scripted trigger nobody defines is a load error, and the `limit` holding it then counts as true**, so the guarded effect runs. Never let a scripted trigger from another mod guard anything: define it in your adapter file (fact 13). [game-tested: probe 8, 9]
18. A state ID the map does not define, as a trigger scope (`99999 = { is_owned_by = ROOT }`): no load error, a runtime error, and false. [game-tested: probe 10]
19. A tag that is defined but has no country at the moment (a releasable): `country_exists` is false with no error, and a scope on it still runs its block (its `log` printed). Guard such scopes with `country_exists`. [game-tested: probe 14]
20. An unset variable used as a country target (`var:x = { ... }`) also ran its block with no error. A `meta_effect` or `meta_trigger` naming an undefined tag or ideology gives no load error, a runtime error ("in memfile"), and the effect does nothing or the trigger is false. Unknown `has_dlc` names and unknown `has_game_rule` rules are load errors and false. [game-tested: probe 15 to 18]

So a reference to something the playset may lack never crashed the game or stopped an event on 1.20.1, but it fills `error.log` and, for a scripted trigger, flips the logic. Keep such references in the adapter file, where a patch can replace them. Unknown scripted effect arguments are a separate case that can drop more than one line ([load-rules](../../../../.tools/README.md), game-tested on 1.20.1).

## Runtime selection that needs nothing to exist

21. These pick countries and states at runtime and need no fixed name: `every_country`, `random_country`, `any_country`, `every_neighbor_country`, `every_owned_state`, `random_owned_controlled_state`, `capital_scope`, `every_state` with a `limit`, saved event targets and variables holding a scope. [docs] `effects_documentation.md`, `triggers_documentation.md`
22. Scale values from runtime numbers: `num_of_factories`, `num_of_military_factories`, `manpower_k`, `max_manpower_k`, `num_of_controlled_states`, `stability`, `has_war_support`, `threat`. The plain `manpower` variables overflow near 2.1 million. [docs] `dynamic_variables_documentation.md` and `hoi4-project-rules` coding style rule 15

## What no static check can tell

23. Whether two mods' content plays well together: balance, pacing, AI behaviour, whether a chain of events still makes sense in another setting. Report these as untested until a run of the combination shows them.
24. Whether a launch or a clean `error.log` means compatible. It does not: it only means nothing failed to parse. Say "loads without errors" and nothing more.
