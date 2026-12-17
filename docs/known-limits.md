# Known limits

What this package does not do yet, or has not been tested on. Each line says what is true today, so you do not find out by running into it.

## Tools

- **Map writes on the vanilla map.** `hoi4.map_rewrite` with `add_landmass` on the unmodified vanilla map is refused with `REWRITE_STRUCTURE_LIMIT`, even with a matching baseline from a full map inspect. This is [HOI4 Agent Tools issue 357](https://github.com/klimPaskov/hoi4-agent-tools/issues/357). Other map writes are not affected.
- **HOI4 Live Tools 1.4.2** has not been tested on game version 1.20.1. It is experimental, so treat its results as a second opinion and check the error log. In 1.4.2 mod testing needs `HOI4_LIVE_MODE=test`. The 1.5.0-beta.2 pre-release (testing mode by default; on Apple silicon the native runtime for HOI4 1.20.1.0) is not pinned yet; install it by hand from the [provider reference](../.claude/skills/hoi4-live-playtest/references/hoi4-live-tools.md).
- **Intel Macs.** HOI4 Agent Tools 4.22.1 ships an Intel Mac engine, but the kit's bootstrap still refuses Intel Macs and the engine has not been run on one. Intel Macs stay unsupported.

## 3D

- **Platforms.** The 3D workflow is tested on Windows. The install steps for macOS and Linux are checked by CI, and making units there has not been tested.
- **Unit sounds.** Every animated unit gets a base-game sound effect wired to move, attack and death. Nobody has listened to them in the game, so the timing against the animation and the move and death sounds are not proven. One sound effect (a 4.4 second rumble) serves attack, defend and death.

## The benchmark proof mod

One prompt on Sonnet built a mod that passed the kit's gate. What it left partial:

- **No new landmass.** The map tool refuses a write on the vanilla map ([issue 357](https://github.com/klimPaskov/hoi4-agent-tools/issues/357)), so the proof mod uses an existing state as a stand-in.
- **Not run in the game by the agent.** It writes an in-game checklist for you to run. A later game load of the proof mod found two errors in character roles, which the kit now checks for.
- **Art is placeholder** (flag and portraits) unless you set up an image route, and scripted windows are text on a vanilla frame.
- **Balance is untuned.** Relic gain is slow, the AI strategy is thin, and some event text conditions may never show.
