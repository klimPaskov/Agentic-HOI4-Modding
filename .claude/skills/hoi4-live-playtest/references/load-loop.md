# Load loop

The game reads mod files only at start, and it writes what is wrong with them to `error.log`. An agent that built a mod loads it in the game, reads that log, fixes the mod's lines and loads again. The mod is not ready until a load shows no line that names it. The completion gate checks the record (`.tools/audits/game_load.py`).

## After every start, read the log yourself

This holds for every start of the game with the mod, also when the user started it and only says "I played it":

1. Call `hoi4.error_log` with `scope: "mod"`. It names the files that changed since the log was written. If the mod changed after it, the log is old: say so in one sentence and do not use it.
2. Explain the lines that name the mod (`hoi4.explain_error`) and fix them.
3. Tell the user in one sentence what you found, also when it was nothing.

Never ask the user to copy or paste log lines, unless the user folder is not reachable from here. Only a pure review of code without a start leaves the log out.

## Before the first load

1. Run only as the recorded in-game testing answer allows. Never start the game on a guess.
2. HOI4 Live Tools must be connected (`hoi4_*` tools listed). It needs Steam closed, the English Windows OCR component and UI scale 1. If one is missing, tell the user the one step and use the manual check below.
3. The mod must be enabled in the playset. The game starts with the playset in the user folder's `dlc_load.json`. With the user's normal playset, tell the user to enable the mod, and record a `blocker` (`needs: user`) if they do not.
4. With a separate user folder, write `mod/<name>.mod` (the descriptor lines plus `path=` the mod folder) and `dlc_load.json` with `{"enabled_mods": ["mod/<name>.mod"], "disabled_dlcs": []}` in that folder. Start the game with `-userdir=<folder>` in the Live Tools launch args and set `HOI4_LIVE_USER_DIR=<folder>` for the server. If they differ, `hoi4_launch` refuses with `user_dir_mismatch`.
5. Optional: record a baseline once, a start without the mod, and save its log lines. `check.py game-load record --baseline --log <file>` stores them, so engine lines that are not the mod's are counted apart.

## The loop

1. `hoi4_logs {"set_mark": "before"}`, then `hoi4_launch {"debug": true, "prepare_dlc": true, "restart": true}`. It waits for the main menu and returns `map_errors`, `main_menu_unrecognised` and `game_failed_during_launch`.
2. `hoi4_logs {"log": "error", "since": "all"}`. The game starts a new log at every start, and only `all` holds the lines written before its window opened, where most load errors stand. Save the returned lines to a file in `.tmp/`. `error.log` itself is at `<user folder>/logs/error.log`. The tool has only a regex filter and many engine lines do not name a file, so save all new lines and let the record tool pick.
3. `python -B .tools/check.py game-load record --log <file> --source live-tools`. It keeps the lines that name a mod file, the mod folder or descriptor name, a mod country tag or an event namespace, and counts the others.
4. If the count is not zero, fix those lines in the mod (`hoi4_script_validate`, `hoi4_explain_error`) and go to step 1. A change needs a restart, so never skip it.
5. Stop when the count is zero on the current files. Any later edit makes the record stale, so load again after the last edit. Close the game with `hoi4_shutdown {}` when you are done, unless the user wants it open.
6. Add `docs/mod/evidence/game-load.json` to `live_testing.smoke.evidence`.

Two rounds that fix nothing mean the line is not understood. Stop and tell the user the line, instead of a third guess.

## Failure answers

| Answer | What to do |
| --- | --- |
| `existing_process` | A game already runs. Reuse it only if it started with the current files, otherwise `restart: true`. Never close a game the user is playing without asking. |
| `user_dir_mismatch` | The game's `-userdir` and `HOI4_LIVE_USER_DIR` differ. Set both to the same folder (step 4 above) and restart the server. |
| `game_failed_during_launch` | The game died at start. Read `error.log` and `crash` files in the user folder, fix a mod line that names the cause, record, and launch again. If nothing names the mod, report it as a tool or machine fault. |
| `main_menu_unrecognised` | The menu was not seen by OCR. Check Steam is closed, UI scale 1 and the OCR component. Try one corrected retry, then use the manual check. |
| `MAP_ERROR` in debug mode | A map fault. Its lines go in the log: record them. It counts when the line names a mod file or the map folder of the mod. |
| `timeout` | The game is slow to start on a large mod. Repeat the call once, then read the log as it is. Do not record a log from a start that did not finish. |

## Linux, and no Live Tools

On Linux x64, HOI4 Live Tools 1.6.0 and newer read the running game. The user closes Steam and runs `hoi4-live start --test` in a terminal, which starts the game with the mods of their `dlc_load.json` and stays open. Then `hoi4_overview`, `hoi4_events`, `hoi4_flags` and the other `hoi4-live` tools answer from that game. They only read: they do not press a key or fire an event.

Without Live Tools, start the game by whatever route the user has, read `<userdir>/logs/error.log` yourself, copy it to a file and record it with `--source manual`. If the agent cannot start the game, the completion report says the mod was not loaded in the game and gives the user the manual recipe of `SKILL.md` (enable the mod, start it, and say when it is done, then read the log yourself as above). The gate then does not block, and it prints that the mod was not loaded.
