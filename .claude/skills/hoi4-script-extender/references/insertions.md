# HOI4 Script Extender: insertions

Part of the [hoi4-script-extender](../SKILL.md) skill. Read this before you write a file in `hse/insertions/`.

An insertion changes a window or another text file of the game, or of another mod, while the game reads it. No file is replaced on disk, so several mods can change the same window. Without the extender the file stays as it is. The stub trigger is `hse_feature_insertions`.

Prefer naming an element (below) over quoting lines: it also fits a mod that rebuilt the window. Copy quoted lines from the installed file, never from memory. An insertion does not work in a zipped mod.

Put your changes in `hse/insertions/<any name>.txt` in your mod. Use a relative path to a game data file such as `interface/alerts.gui`, `common/ideas/my_ideas.txt` or `gfx/FX/pdxmap.shader`. The extender reads the file from the game or an active mod. It rejects absolute paths, parent folders, saves and its own `hse_` trigger files.

An optional `in` line tells the extender where to start searching. Use `before` or `after` instead of `replace` to keep the lines you found. Use `append` without `find` to add lines at the end of the file.

```
file interface/alerts.gui
in name = "global_alerticon_window"
find
	spriteType = "GFX_global_alert_icons"
replace
	spriteType = "GFX_global_alert_icons_no_backgrounds"
end
```

`in` and `find` compare whole lines, not parts of a line. Spaces do not matter, a comment on the same line does. `in` lines count for one piece only.

**One wrong line leaves out the whole insertion file.** The log then says `insertions: left out, <file> line <n>: <reason>`. Write no comment behind a command, and never mix `in` and `of` before one piece.

## Changing a window by the name of an element

In interface files name the element instead of quoting lines. Such a change also fits a mod that rebuilt the window, as long as the element is still there.

```
file interface/alerts.gui
of global_alerticon_window
of red_alert_glow
move 4 3
of global_alerticon_window
of red_alert_glow
set scale = 0.8
of global_alerticon_window
add
	iconType = {
		name = "vrn_signal_stack"
		spriteType = "GFX_global_alert_stack"
		position = { x = -3 y = -2 }
		alwaystransparent = yes
	}
end
```

| Line | What it does | When the element is not there |
|---|---|---|
| `of name` | Names the element for the ONE `set`, `move` or `add` that follows. Repeat all `of` lines before the next one, also for the same element. Several lines lead from an element to one inside it. A part without a name, such as `background = { ... }`, is the last step by its key | |
| `set key = value` | Gives it a value, new or changed | nothing to change, not missing |
| `move x y` | Moves it from where it is now | nothing to change, not missing |
| `add` to `end` | Puts new elements inside. An identical group of named elements goes in once. If some names are taken or a definition differs, the group counts as missing | counts as missing |

- When two mods set the same property or move the same element, the first change stays. A different request counts as missing. See [tell the player what is missing](#tell-the-player-what-is-missing).
- The extender takes the first element with the name. Name the window first when a name such as `icon` occurs often. `move` needs whole numbers that fit in a signed 32-bit integer before and after the move. New elements come last in the window, so they are drawn on top.
- **Without the extender:** the window of the game or of the other mod stays as it is.

## Pieces that belong together

- Put `optional` before `find` if another mod may have made the same change.
- Put `together` after `file` when a file is only right with all of its pieces. If one fails, the extender leaves the whole group out. Use it for shaders, so that none refers to a missing function.

## Tell the player what is missing

Beside another mod a piece may find no place. The mod stays on, and it can say so.

1. Write `part vrn_window` before the pieces that belong together, in lower case and with your mod's prefix, because all mods share these names. It holds for every piece after it until the next `part` line.
2. Ship `common/scripted_triggers/hse_missing_vrn_window.txt` with `hse_missing_vrn_window = { hidden_trigger = { always = no } }`.
3. When a piece of that part is lost, the trigger says yes. Show one short event at the start of a campaign that names the part in plain words. Without the extender this trigger says no although the whole change is missing, so ask `NOT = { hse_feature_insertions = yes }` as well.
