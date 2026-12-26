# HOI4 Live Tools provider reference

HOI4 Agentic Setup installs it on Windows and macOS. Experimental, slower and not thoroughly tested. The operations below apply only when advertised by `hoi4-live`.

HOI4 Live Tools is an MCP server, registered as `hoi4-live`, that drives a running Hearts of Iron IV on Windows or macOS through the game's own interface and console. Its tools appear as `hoi4_status`, `hoi4_load`, `hoi4_fire_event` and so on (Claude Code lists them as `mcp__hoi4-live__*`). It is how an agent turns a source change into observed game behavior: set up a state, trigger the content, run time, capture every popup, and read the log delta and the save.

Use it instead of scripting the desktop. A feature check that needs the game goes through these tools; screenshots, clicks and keys sent by ad-hoc scripts are not a substitute and can hit the wrong window.

Live testing runs as the user decided. Use this provider when the recorded in-game testing answer calls for a test (`hoi4-live-playtest`), when the user asks for live testing or names this skill or `hoi4-debug-playtest`, or when the task explicitly includes a live check. Never start the game or play beyond that answer.

## Before the first call

1. Confirm the server is connected: the `hoi4_*` tools are listed. If not, the user installs it with HOI4 Agentic Setup or `python install.py` from the release (see `references/setup.md`); tell them and stop the live part. Do not script the desktop yourself.
2. Call `hoi4_status` once. It reports the process, window, playset, session mode (`test` or `campaign`), lock holder, recent saves, screen, date and open popups. Everything that follows starts from it.
3. Check the playset: the mod under test must be enabled. The game reads mods only at launch, so a changed playset needs a restart.
4. Take the desktop lock for a multi-step run: `hoi4_lock action=acquire purpose=<short text>`; release it when you finish or fail. If another holder has it, wait or report; never break a live holder's lock.

## Efficiency rules

Loading a save costs one to three minutes, saving about one, and starting the game several. Spend them only when the question needs them.

- **Reuse the running game and the loaded position.** `hoi4_status` first; launch only when no game runs (`hoi4_launch`), load a save only to start or to change the position, never to repeat a check.
- **Repeat only the step that failed.** When one step of a longer sequence fails, fix the cause and call that step again on the running game. Run the whole sequence again only when the step is about persistence, meaning what a save shows.
- **No needless save or reload.** Read state without a file: `hoi4_screen`, `hoi4_ocr`, `hoi4_hover`, the output of `hoi4_eval_effect` and `hoi4_console`. Save (`hoi4_save`) only when a file answers the question: a `hoi4_save_query`, a diff, a briefing's deep sections, or a persistence check. One save per question; one save, load and diff per feature for persistence.
- **One checkpoint save, used sparingly.** Save a clean checkpoint once after setup and go back to it only when a case contaminated the state (mutually exclusive branches, world-end paths, country creation). Independent checks share the loaded position.
- **Mark the logs, then read the delta once.** `hoi4_logs set_mark=<name>` before the action, `hoi4_logs log=error since=<name>` after it.
- **Short, bounded time.** `hoi4_time action=step days=N` with `popups=stop` (or `choices`) and a small N; never leave open-ended speed running.
- **Script what is repeatable.** `hoi4_scenario` runs a list of tool calls in one request and writes a Markdown and JSON report; keep its report path in the handoff.
- **Text before pictures.** Use screenshots only when the result is visual (a GUI state, a map mode, layout); read values through the text tools.
- **Delete your own saves at the end.** Test saves are named `hoi4live_<name>`; with a large mod each is about 100 MB and every save pushes older ones further down the load list.
- **A test mod that replaces a start OOB replaces its DLC files too.** The country history picks the OOB by DLC: vanilla `history/countries/GER - Germany.txt` sets `GER_1936`, then `GER_1936_nsb` when No Step Back is active. A scenario mod that writes only `history/units/GER_1936.txt` has no divisions on a game with that DLC. Replace every file the history can pick (`GER_1936` and `GER_1936_nsb`, and each `set_naval_oob` and `set_air_oob` choice in the same history file when the test needs ships or planes), or set the OOB yourself in the mod's own history file.
- **A slow call is not a failed call.** On a busy machine the tools wait and re-read. Repeat a failed call once before changing the plan.

## Hands-off run (Windows, Linux and the default on macOS)

The `hoi4-live-playtest` Run form applies: the AI plays, the agent observes.

1. `hoi4_new_game` on the mod's start date (or `hoi4_load` of a known save), then `hoi4_console` `observe`.
2. `hoi4_logs set_mark=<run>`.
3. Set up any state with `hoi4_eval_effect` or `hoi4_fire_event`, recording every command.
4. `hoi4_time action=step days=N` to the stop date. As observer no popup waits for the player.
5. `hoi4_logs log=error since=<run>`, then `hoi4_save` and `hoi4_save_query` (or `hoi4-save-inspection`) for the state the run should show.

## Feature test recipe (macOS live form only)

Live play by the agent: only on macOS, and only when the user wants it (`hoi4-live-playtest`, Run form). On Windows and Linux use the hands-off run above.

1. `hoi4_load save=<known save>` (or `hoi4_new_game`); the tool checks the date. Skip when the right position is already loaded.
2. `hoi4_logs set_mark=<case>`.
3. Set up the state with `hoi4_eval_effect effect=... [scope=TAG]` or `hoi4_console`; record every command, since a setup shortcut must never be used to prove the condition it bypasses.
4. Trigger the content with `hoi4_fire_event event=<id> [tag=TAG]`, a decision through `hoi4_decisions action=take`, or the mod's own control.
5. Read and answer the popups with `hoi4_popups` (`read`, then `answer` by index or option text), or let `hoi4_time action=step days=N popups=first|choices|stop` answer them while time runs.
6. Check the outcome:
   - `hoi4_save` then `hoi4_save_query query=get|variables|flags|find` for variables, flags and arrays, and `query=diff` against the checkpoint for what the change did; the diff is the authoritative list.
   - `hoi4_logs log=error since=<case>` for new error-log lines. A new error that points at your files is a defect.
   - `hoi4_screen`, `hoi4_hover`, `hoi4_ocr` or `hoi4_screenshot` when the result is visual.
7. When the feature persists, `hoi4_save`, `hoi4_load` and diff the two saves once.
8. Release the lock; leave the game paused on the map with no window open.

For a deep read of runtime state, use `hoi4-save-inspection` on the saves this loop writes: `footprint` shows script state that grows without cleanup, `flatten` tallies AI outcomes across countries, and `diff` compares two points in time. `hoi4_save_query` is the quick in-session version of the same questions. Both need plain-text saves (`save_as_binary=no` in `settings.txt`); when saves are binary, say so and ask the user to change it, because the server never edits that file.

## Restarts and reloading

The game loads script content (events, decisions, effects, scripted triggers, localisation, ideas, focus trees) only at launch. After editing those, restart with `hoi4_launch restart=true`, then `hoi4_load`. A few things reload in place through `hoi4_console` in test mode, per the installed `documentation/console_commands_documentation.md`: `reloadinterface` (interface), `reload_textures` (textures), `reloadtechnologies` (technologies), `reloadoob` (orders of battle). Use them for a GUI or texture iteration instead of a restart; confirm the fix on screen afterwards.

A changed playset (including `hoi4_telemetry enable`) edits `dlc_load.json`, backed up first, and needs a restart that the user has agreed to.

## Reading the situation

- `hoi4_briefing` is a one-page report of the player's country: what needs a decision, government, wars and fronts, economy, military, focus and research, and the changes since the last briefing.
- `hoi4_state` is the structured country model with the source and age of every field (telemetry, newest save, top bar). The optional telemetry companion mod (`hoi4_telemetry`) makes both current to the last in-game day; enabling it edits the playset, so ask first.

## Campaign actions (macOS live form only)

Campaign mode refuses console cheats, so everything the agent does is something a player could do: `hoi4_focus`, `hoi4_research`, `hoi4_production`, `hoi4_construction`, `hoi4_politics`, `hoi4_decisions`, `hoi4_diplomacy`, `hoi4_army`, `hoi4_orders`, `hoi4_navy_air`, each verified on screen after acting. Use them when a test must show that a player can reach the content without the console, for example taking a decision whose `allow` block depends on the mod's state. Switch with `hoi4_lock action=set_mode mode=campaign` only when the case needs it.

For a longer campaign (advance, brief, act, journal), `hoi4_advance` and `hoi4_journal` run the loop, and the playbook is installed with the server at `app/skills/hoi4-live-campaign/SKILL.md` in the install folder (`%LOCALAPPDATA%\hoi4-live-tools` on Windows, `~/Library/Application Support/hoi4-live-tools` on macOS).

## Safety

- Input goes to the game window only. Never send keys or clicks to other windows or steal focus.
- The server writes only `hoi4live_*` saves, never deletes anything and never edits `settings.txt`. It changes the playset only through `hoi4_telemetry enable|disable|restore`.
- Do not quit the game unless the task calls for it (`hoi4_shutdown confirm=true`).
- `test` mode allows console commands, events and effects; `campaign` mode refuses them.

## Failures

Apply the project's bounded retry rule: one corrected retry for a failed call, then stop that line of testing and report what was attempted, the tool error or screen state, the save and log mark, and what would justify another attempt. A tool failure is not a mod defect; a new error-log line or a wrong save value after your change is. Fix confirmed defects in source, restart only when the changed content needs it, and rerun only the affected case.

## Reporting

State which cases ran live, the saves and marks used, the observed popups, values and error-log lines, and which claims rest on source review instead of live evidence. Live evidence from this skill is agent-observed; it does not replace the user's own play session unless the user says so.

## Reference map

- `references/setup.md`: install, register, upgrade and troubleshoot the server (the HOI4 Agentic Setup app does this for you).


## Installation

HOI4 Live Tools is an MCP server that lets an agent drive a running Hearts of Iron IV on Windows or macOS: launch and load games, read the screen (date, popups, text, the top bar, tooltips, open panels, the map), run time while answering events, fire events and effects through the console, save, query the plain-text save, read the error log, and summarise the player's country.
This page belongs to the `hoi4-live-playtest` skill and covers installation, registration and troubleshooting; the skill itself describes how agents use the server.

It is separate from HOI4 Agent Tools (`hoi4_agent_tools`), which works on source files and never touches the running game.

## Requirements

- Windows 10 or 11, or macOS, and Hearts of Iron IV, windowed or borderless, with the interface scale at 1.
- Python 3.9 or newer for the installer (on macOS, Apple's command-line tools Python or python.org). The installer creates a private environment with `numpy`, `Pillow` and `opencv-python-headless`, plus the PyObjC frameworks on macOS; nothing else is installed globally.
- Windows: the Windows OCR English language component (installed with an English Windows display language). macOS: OCR uses the built-in Vision framework.
- macOS: the app that starts the server (the terminal or coding client) needs Screen Recording and Accessibility permission in System Settings. A tool that lacks one returns an error that names it.
- Optional: `ffmpeg` on `PATH` for the fallback screen capture.
- Plain-text saves for save queries: `save_as_binary=no` in `Documents/Paradox Interactive/Hearts of Iron IV/settings.txt`. The server never edits that file; it reports binary saves instead.

## Install

**With HOI4 Agentic Setup.** Select **HOI4 Live Tools** under the optional workflows. The app installs the common skill and this provider reference, then runs the pinned bootstrap with `--register none`, verifies the release SHA-256 and installs the runtime for the current user. The app manages project registrations for the selected clients. The project readiness page shows **ready**, or **incomplete** with the reason.

HOI4 Agentic Setup installs the release this package pins, 1.5.2. It reads one game build, the open beta 1.20.3.0.bb4c (9926), and its native reader refuses every other build with a message. On macOS (Apple silicon) it installs the native runtime (over 200 tools) and the Python server. Some windows and fields are not available on macOS with this build, and the release's [list of limits](https://github.com/hoopsmc/HOI4-Live-Tools/blob/master/docs/STATUS.md#limits-on-macos) names them. On Windows it installs the Python server with screen controls and, on x86_64, a native reader beside it that reads the running game. When the native reader refuses, the clock and state tools use their other sources. The release also comes for Linux x86_64, which this kit and HOI4 Agentic Setup do not install. The bootstrap puts `"mode": "test"` into `config.json` of the install folder, so every session starts in testing mode. Without it Live Tools starts in play mode and the test tools (`hoi4_fire_event`, `hoi4_eval_effect`, `hoi4_console`) refuse. A mode the user wrote there stays. A campaign is started by its own tools.

**By hand.** One line installs 1.5.2:

```bash
curl -fsSL https://github.com/hoopsmc/HOI4-Live-Tools/releases/download/v1.5.2/install.sh | sh
```

```powershell
irm https://github.com/hoopsmc/HOI4-Live-Tools/releases/download/v1.5.2/install.ps1 | iex
```

Or download `hoi4-live-tools-<version>.zip` from <https://github.com/hoopsmc/HOI4-Live-Tools/releases>, unpack it anywhere and run `python install.py` on Windows or `python3 install.py` on macOS. The release's [Install guide](https://github.com/hoopsmc/HOI4-Live-Tools/blob/master/docs/INSTALL.md) lists the one-time macOS steps (memory access, Accessibility, Screen Recording). The installer downloads the native files for your computer and checks them against the release checksums. When you upgrade an earlier install on Windows, run the install command again, because the old updater can miss the native reader.

It installs to `%LOCALAPPDATA%\hoi4-live-tools` on Windows or `~/Library/Application Support/hoi4-live-tools` on macOS (`app`, `venv`, `native`, `artifacts`, and an optional `config.json` for settings), starts the server once to confirm it lists its tools, and registers it for the user in every client it finds: Claude Code (`~/.claude.json`), Codex (`~/.codex/config.toml`, with a 1800 second tool timeout), Cursor and OpenCode. On macOS it also registers `hoi4-live-play`, the server of the native runtime. Options: `--register claude,codex` (or `all`, `none`) and `--prefix <folder>`. `python install.py status` shows what is installed and registered; running it again upgrades in place and keeps the registrations. From 1.5.0 the installer also writes the `hoi4-live` command (`doctor`, `status`, `register`, `update`, `uninstall`) into the install folder and links it into `~/.local/bin` or `%LOCALAPPDATA%\Microsoft\WindowsApps` when that folder is on the `PATH`.

Then restart the client and check that the server is listed (`/mcp` in Claude Code) and that `hoi4_status` answers. Check the environment without touching the game:

```powershell
& "$env:LOCALAPPDATA\hoi4-live-tools\app\hoi4-live-tools.cmd" selftest
```

```bash
"$HOME/Library/Application Support/hoi4-live-tools/app/hoi4-live-tools" selftest
```

It finds the game and user folders (Steam libraries and redirected Documents folders are detected), ffmpeg and the text-save setting, and runs one OCR request. From 1.5.0 the check is `hoi4-live doctor` on every system: it also lists the macOS permissions and the memory-access step the native runtime needs, and names the fix for each line that fails.

## Register by hand

The registration lives in the user's own client configuration, not in the mod's shared files, because the install folder can differ per machine.

Claude Code:

```powershell
claude mcp add --scope user hoi4-live -e HOI4_TEST_MODE=1 -- "$env:LOCALAPPDATA\hoi4-live-tools\app\hoi4-live-tools.cmd"
```

```bash
claude mcp add --scope user hoi4-live -e HOI4_TEST_MODE=1 -- "$HOME/Library/Application Support/hoi4-live-tools/app/hoi4-live-tools"
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.hoi4-live]
command = '<absolute install folder>\app\hoi4-live-tools.cmd'
args = []
startup_timeout_sec = 30
tool_timeout_sec = 1800
env = { HOI4_TEST_MODE = "1" }
```

`HOI4_TEST_MODE=1` switches on the test tools. Replace `<absolute install folder>` with the expanded value of `%LOCALAPPDATA%\hoi4-live-tools`; TOML does not expand environment variables. On macOS the command is `'/Users/<you>/Library/Application Support/hoi4-live-tools/app/hoi4-live-tools'` (one string, space included).

Codex's default tool timeout (60 seconds) is too short for loading a save or stepping weeks of game time; keep `tool_timeout_sec`. Claude Code's default is long enough.

## How agents use it

- Live testing stays user-owned unless the user asks for it; the `hoi4-live-playtest` skill enforces that.
- All agents on one desktop share a lock (`hoi4_live_desktop.lock` in the system temporary folder). A run holds it with `hoi4_lock`, and every acting tool refuses to type outside the game window.
- The server writes only `hoi4live_*` saves, never deletes anything, and changes the playset only through `hoi4_telemetry enable|disable|restore`, which backs up `dlc_load.json` first.
- With test mode on, as set up above, every session is a testing session unless a campaign is started: console commands, events and effects are open, and in a campaign a test tool marks the run instead of being refused. In 1.4.2, `test` mode allows them and `campaign` mode, the default, refuses them.

## Settings

Defaults need no file. To change something (game folder, console key, OCR language, capture method), create `config.json` in the install folder with only the keys to override; the launcher passes it to the server when it exists. Keys are listed in the server's README under Configuration.

## Remove

`hoi4-live uninstall` (1.5.0 and newer) or `python install.py uninstall` (from the release folder or the installed `app/install.py`) removes the program, its environment, the native runtime, the `hoi4-live` command and the registrations it wrote; `--purge` also removes `config.json` and `artifacts\`. `hoi4-live update` moves to a newer release; on a pre-release it keeps the installed version unless the newest release is newer, and `--version X.Y.Z` names one. An entry named `hoi4-live` that belongs to another program is left alone.

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| The client does not list `hoi4-live` | Restart the client. Run `python install.py status` to see the registrations; `python install.py register` writes them again. |
| `install.py` stops with exit code 3 | The installed server did not answer. Run `hoi4-live doctor` (1.4.2: `app/hoi4-live-tools.cmd selftest`, macOS `app/hoi4-live-tools selftest`, from the install folder) and read the first line that fails. |
| `install.py` stops with exit code 4 | The server is installed, but a client entry could not be written or a `hoi4-live` entry of another program exists. The message names the file; fix or remove that entry and run `python install.py register`. |
| `install.py` stops with exit code 5 | The native files could not be downloaded, checked against `SHA256SUMS.txt` or started, and no package was replaced. Run the install again. `hoi4-live doctor` names the cause on an existing install. |
| The pip step fails | The machine could not reach PyPI, or a proxy blocks it. Retry on a network that allows `pip install numpy`. |
| macOS: a tool reports that Screen Recording or Accessibility is unavailable | Grant that permission to the app that starts the server in System Settings, Privacy & Security, then restart that app. |
| `selftest` reports a failing OCR line | Windows: install the English (United States) language pack with its OCR component, or set `ocr.language` in `config.json` to an installed OCR language. |
| A tool times out while loading or stepping time | Raise the client's tool timeout as shown above. |
| Save queries report binary saves | Set `save_as_binary=no` in `settings.txt` yourself and save again. |
| A tool reports the desktop lock is held | Another agent is using the game. Wait for it to release the lock; a holder that stopped refreshing it for ten minutes is treated as stale. |
| Screenshots are black | Install `ffmpeg`, or set `capture.method` to `ddagrab` in `config.json`. |
