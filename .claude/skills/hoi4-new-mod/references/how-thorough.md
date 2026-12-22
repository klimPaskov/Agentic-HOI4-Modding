# How thorough: the first question, and what "very thorough" holds

Part of the [hoi4-new-mod](../SKILL.md) skill. Read before the first message to the user about a whole new mod, and again before you write the ledger of a very thorough one.

## The first question

A short request ("Make me a highland league mod.") does not say how much mod the user wants. Ask that first, before research, and ask nothing else in that message:

1. `python -B .tools/check.py plan --depth ask` prints the question with the three levels and records the stop. Send it in the user's language, with one line on what you understood, and end the turn.
2. Record the answer: `python -B .tools/check.py plan --depth quick|solid|thorough --user-said "<their words>"`. "Use your suggestions" means `solid`.

Skip the question when the request already answers it ("a quick try", "as complete as you can"): record it with those words. At the autonomous level choose it yourself with `--reason`.

| Level | What the user gets | Rough time |
| --- | --- | --- |
| `quick` | A try of the idea: the country on the map, a leader, a small focus tree, one or two events. Base-game icons, few own pictures. It can grow later | about an hour |
| `solid` | A complete small mod: the country with its history, a full focus tree, events, decisions, characters, AI and own art for the main things | an afternoon to a day |
| `thorough` | A mod with depth in every part, the package below | several days of work, in stages the user can play |

The times are estimates. Say so, and correct them once you know the ledger. Reused icons are fine at every level when the user wants to save pictures: say which ones are reused.

`quick` runs the light planning round and one phase. `solid` and `thorough` run the full round.

## The package of a very thorough country

Every row needs a feature that names it in `covers` (`"covers": ["land", "cities"]`). The `ledger` checkpoint and the gate refuse a plan that leaves a row out. Drop a row only when the user says so: `python -B .tools/check.py plan --without <row> --user-said "<their words>"`. Write the acceptance line for this mod, as something a player notices in the game, never "exists" or "is implemented".

| Row | What it holds | A player notices |
| --- | --- | --- |
| `land` | The states and provinces it stands on. New land is a group of islands or a varied coast with bays, headlands and small isles, several states, provinces of natural shape | The outline is recognisable, no state is the whole country, no straight or blocky border |
| `cities` | Named cities with victory points, ports, resources, infrastructure and industry where they make sense | Zooming in shows named places, and losing one hurts |
| `history` | Why the country exists in 1936, its past, its place among the powers | The country selection text and the first event tell a story that explains the start |
| `politics` | Parties with names in every ideology, a leader for each, a balance of power, own laws or a council | Every party can come to power and brings its own leader and portrait |
| `focus-tree` | 60 or more focuses. The main routes come from the country's two real conflicts: the two answers to each give four endings. Hidden or wild routes come on top | Two playthroughs end in different countries, and each branch changes something other than numbers |
| `mechanic` | One or two own systems with their own window | A window no other country has, used throughout the game |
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

A very thorough mod is built in phases, each playable: `land`, `cities`, `history`, `politics`, `manpower`, a first part of `focus-tree` and `forces` are the core. `units-3d` is always the last phase.

## The plan is something to look at

At the `ledger` checkpoint the user sees the mod before it is built, not a list of files. For a mod with new land or a focus tree, show:

- **The land:** a `preview: true` call of `hoi4_map_rewrite` draws the new land without writing it. Existing states: a render of them (`hoi4_map_inspect`).
- **The tree:** a draft of the focus tree with real titles, icons and positions, rendered with `hoi4.focus_render`. Effects come with the build.
- **The systems:** one line each, in the player's words, in the order they will be able to play them.

Save the two pictures as `docs/mod/plan/land.png` and `docs/mod/plan/tree.png`. The checkpoint of a very thorough mod asks for them. Look at both yourself first: a plain blob of an island or an empty tree is a fault of the plan, so improve it before you show it.
