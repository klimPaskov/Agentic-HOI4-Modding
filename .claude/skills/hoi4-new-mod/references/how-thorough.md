# How thorough: the first question, and what "very thorough" holds

Part of the [hoi4-new-mod](../SKILL.md) skill. Read before the first message to the user about a whole new mod, and again before you write the ledger of a very thorough one.

## The first question

A short request ("Make me a highland league mod.") does not say how much mod the user wants. Ask that first and nothing else in that message, and send the four research helpers of [identity.md](identity.md) in the background with it, so that the facts are there when the answer comes:

1. `python -B .tools/check.py plan --depth ask` prints the question with the four levels and records the stop. Send it in the user's language, with one line on what you understood, and end the turn.
2. Record the answer: `python -B .tools/check.py plan --depth quick|live|solid|thorough --user-said "<their words>"`. "Use your suggestions" means `solid`.

Skip the question when the request already answers it ("a quick try", "let us build it together now", "as complete as you can"): record it with those words. At the autonomous level choose it yourself with `--reason`.

| Level | What the user gets |
| --- | --- |
| `quick` | A try of the idea: the country on the map, a leader, a small focus tree, one or two events. Base-game icons, few own pictures. It can grow later |
| `live` | A playable first version early, then one impressive piece after the other, with the user taking part. See "Together, live" |
| `solid` | A complete small mod: the country with its history, a full focus tree, events, decisions, characters, AI and own art for the main things |
| `thorough` | A mod with depth in every part, the package below, in stages the user can play |

A user who takes part and wants it very thorough ("build it live with me, as thorough as you can") gets `live`: the first version stays small, and the pieces after it go through the package below, one after the other.

Name a time only when you have measured one in this mod. Reused icons are fine at every level when the user wants to save pictures: say which ones are reused.

`quick` and `live` run the light planning round. `solid` and `thorough` run the full round.

## Together, live

The user watches and takes part. Two things count: the first playable version comes early, and there is always something to look at or decide.

**First version, one phase.** The land, the tag with its states and the names of its four parties, one leader, the signature mechanic with its window and its spirit, a focus tree of 10 to 15 focuses with one real choice, two events, one division template with a few divisions, enough manpower to train more (`manpower` in the state files, together at least a million: 19,000 people gave a country that could not train one man), an air base where planes are based (one line `air_base = 2` in the `buildings` block of the state file, once the map stands: no map call is needed for a building). Own pictures as the look sheet of [identity.md](identity.md) says, ordered early in the background. Everything else reuses the installed game. Nothing else belongs into this phase.

- The idea comes before speed. Follow [identity.md](identity.md): facts from four helpers side by side, three directions that differ in idea with your suggestion first, one signature mechanic, the look sheet and the swap test. One message holds all questions of the start. After it choose what can be changed later (outline, names, colours) yourself and show it.
- The map comes first, because it takes longest. Draw two or three outlines with `.tools/preview/island.py` (seconds each, `hoi4-map-states/references/island-from-a-picture.md`), let the user pick or change one, and give it ranges of hills and three to six states. Then write it without a `preview: true` before it: the write runs the same checks, and a refused one changes no file. That call takes minutes, so give it to a `hoi4-feature-builder` in the background and stay free yourself: ask for the flag and the leader picture, show each when it stands, and write the characters, ideas, events and focus tree. Until the map builder reports, nobody changes a file under `map/`, `history/states/`, `localisation/`, `common/bookmarks/`, `common/terrain/` or `common/buildings/`, nor `descriptor.mod`: one changed line there stops the map call with `MAP_SOURCE_STALE`, after minutes of work. Write the names and texts right after its report, then show the tree with its titles.
- The user never waits longer than about four minutes without a new picture or a choice to make. When a piece takes longer, put it in the background and show or ask something else. Every finished picture (the island, a flag, a portrait, a window, the tree) goes to the user the moment you have looked at it: one sentence with the link to the file, then go on without waiting for an answer. Only looking at it yourself is not showing it.
- Ask only what changes what the user sees or plays. File formats, tool messages, audit findings and spellings in code are yours to decide.
- Use the write tools of HOI4 Agent Tools from the first file on (`hoi4_country_write`, `hoi4_character_write`, `hoi4_idea_write`, `hoi4_event_write`, `hoi4_focus_rewrite`, `hoi4_localisation_write`). The check refuses the same files written by hand, and doing them twice costs minutes.
- Pictures through the ChatGPT sign-in cost nothing extra, so never ask before you make one. Only a provider with its own bill needs the user's yes, once, with an amount. "The portraits on RunPod, at most one dollar" is that yes: read `hoi4-comfyui-runpod`, "Invented characters", and start the list in the background.
- Never wait for a picture. A picture takes one to three minutes, so `hoi4-icon-artist` or `hoi4-portrait-creator` makes it while you go on with the files, and a reused picture of the game stands in until it is there. The first pictures set the style, without a stop of their own.
- Never wait in a loop (`until ... sleep`) for a helper or a reviewer. Its report wakes you by itself. Take the next piece of the list or show what is finished.
- No specialist audits while pieces are open. The checks, the load rules and your own look at each picture decide, and the audits run once at the end, when the user no longer waits for a piece.
- Build in this order: land and tag, the mechanic with its window, then the focus tree and the events that speak about it.
- The mechanic runs from the first day and its main value changes every month, also when the player does nothing: `on_startup` starts it inside `TAG = { ... }`, never behind `limit = { tag = TAG }`, and the start divisions leave at least a third of the men free. The `playable` stop checks both.
- At the `playable` stop show the map, the window, the tree and one event as pictures, say how to start the country and at most five things to try there (on Windows and Linux the user plays, you check the error log and how the windows look), and ask which piece comes next.

**Then one piece at a time, in the order the user picks.** Suggest this one: the history with its first event, named divisions and ships, own equipment with pictures, a wider focus tree. Each piece is one phase: finished, checked and shown before the next one starts.

The window of the mechanic is the piece people remember, so make it a real one: about 600 by 450 pixels or larger, opened by a button, with a painted scene or the leader in it, the values of the mechanic, and three actions that each show their cost and their effect. A strip with one bar and two buttons is not this piece. The mockup is a generated picture that the user sees and changes before any window file is written (`hoi4-scripted-gui/references/own-window.md`).

**What the user sees.** After every step a picture that looks like the game, made without starting it:

| Piece | Call |
| --- | --- |
| Planned land | `.tools/preview/island.py`, seconds |
| Written map | `hoi4_map_inspect` with `layer: "look"`, `look: {"mode": "terrain", "width": 1600}` |
| Focus tree | `hoi4_focus_render` with `view: "game"`, 10 to 30 seconds. The default view is a grey diagram with internal names, for your own layout check. Titles come from the localisation, so write it first. A frame without a picture is a wrong icon name: fix it before you show the tree |
| Event | `hoi4_event_render` with `view: "window"` and the event file as the selector (`{"kind": "file", "sourcePath": "events/<file>.txt"}`). One single event takes longer than the list |
| Window | `hoi4_gui_render` with one state and one size, seconds. All states take three times as long, so draw them once at the end. An open and a locked button on one spot are both drawn until the scenario decides (`GUI_UNRESOLVED_VISIBILITY_OVERLAP`): name the hidden ones in the scenario, `"visibility": {"ring_locked": false, "state_2_drowned": false}`, before you show the picture. This also decides conditions on a state, which flags cannot |

Open it yourself, name it in one sentence, and give its path as a link. Before a step that takes minutes, say what is being made and how long the last one like it took. A wish the user throws in goes into the current piece when it is small, otherwise into the list of next pieces.

## The package of a very thorough country

Every row needs a feature that names it in `covers` (`"covers": ["land", "cities"]`). The `ledger` checkpoint and the gate refuse a plan that leaves a row out. Drop a row only when the user says so: `python -B .tools/check.py plan --without <row> --user-said "<their words>"`. Write the acceptance line for this mod, as something a player notices in the game, never "exists" or "is implemented".

| Row | What it holds | A player notices |
| --- | --- | --- |
| `land` | The states and provinces it stands on. New land is a group of islands or a varied coast with bays, headlands and small isles, several states, provinces of natural shape | The outline is recognisable, no state is the whole country, no straight or blocky border |
| `cities` | Named cities with victory points, ports, resources, infrastructure and industry where they make sense | Zooming in shows named places, and losing one hurts |
| `history` | Why the country exists in 1936, its past, its place among the powers | The country selection text and the first event tell a story that explains the start |
| `politics` | Parties with names in every ideology, a leader for each, a balance of power, own laws or a council | Every party can come to power and brings its own leader and portrait |
| `focus-tree` | 60 or more focuses. The main routes come from the country's two real conflicts: the two answers to each give four endings. Hidden or wild routes come on top | Two playthroughs end in different countries, and each branch changes something other than numbers |
| `mechanic` | The signature mechanic of [identity.md](identity.md) with its own window, and at most one more | A window no other country has, used throughout the game |
| `events` | Chains with choices whose consequences come back later | A choice of 1936 shows its result years later |
| `decisions` | Categories tied to the mechanic, the routes and the war | Something to decide in every year |
| `forces` | Named divisions with templates that fit the country, marines or its own elite, a home fleet with named ships, air wings, own rank and unit names | The starting army and fleet read as this country's, not as random units |
| `manpower` | Conscription, stockpile and training that let the player act on the first day | A new division can be trained in the first month |
| `equipment` | An own line of rifles, guns, tanks, ships and aircraft with names and pictures, as a major has it | The production screen shows its own names and pictures in every category |
| `companies` | Design companies, industrial organisations or bureaus with their own traits | The choice of a company fits the route |
| `characters` | Advisors, theorists, commanders and admirals with fitting traits and portraits | Every advisor slot has a choice between people with names |
| `ideas` | National spirits that change with the story | A spirit grows or falls away because of what the player did |
| `ai` | Strategies and weights for each route | Played by the AI it builds, picks a route and fights in a sensible way |
| `world` | Reactions of the neighbours and powers: events, opinions, claims, guarantees | At least three other countries react to what it does |
| `achievements` | A few goals for special ways to play | The list shows them with icons |
| `sound-text` | Names, tooltips and descriptions for everything, a news event for the great moments | No raw key, no empty tooltip |
| `units-3d` | Own 3D models, last, only with an installed 3D route | Its soldiers, a tank or a ship look like nobody else's on the map |

What the player sees of a value: the exact number for what they control ("Legitimacy 45 of 100"), a word for what others hide ("Influence: entrenched"), points for evidence they collected.

A very thorough mod is built in phases, each playable: `land`, `cities`, `history`, `politics`, `manpower`, a first part of `focus-tree` and `forces` are the core. `units-3d` is always the last phase. [side-by-side.md](side-by-side.md) says which rows can be built at the same time.

## The plan is something to look at

At the `ledger` checkpoint the user sees the mod before it is built, not a list of files. For a mod with new land or a focus tree, show:

- **The land:** `.tools/preview/island.py` draws the new land in seconds without writing it. Existing states: a render of them (`hoi4_map_inspect`).
- **The tree:** the opening branch as a real focus file with titles, icons and positions, rendered with `hoi4.focus_render` and `view: "game"`. Never boxes you draw yourself. Effects come with the build.
- **The systems:** one line each, in the player's words, in the order they will be able to play them.

Save the two pictures as `docs/mod/plan/land.png` and `docs/mod/plan/tree.png`. The checkpoint of a live and of a very thorough mod asks for them. Look at both yourself first: a plain blob of an island or an empty tree is a fault of the plan, so improve it before you show it.
