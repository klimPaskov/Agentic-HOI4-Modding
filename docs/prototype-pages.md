# Prototype pages

A prototype page is a playable draft of a design, made before any script is written. It runs in the browser from the preview gallery, under its Prototypes tab. It holds state, reacts to clicks, shows tooltips and lets every key number move on a slider. It is a draft of the design, never the game. The render of the real files by HOI4 Agent Tools stays the next step.

The page is for two things. The modder sees a design and its numbers before the script: its layout, its tooltips, its effects and how the numbers play over time. The agent gets a checked design file to build the real files from. The page is not a full editor. A tree page has basic handling: drag the background to pan, zoom with the wheel or the buttons, fit the tree to the view, drag a node to another grid cell (the lines follow), undo a move, reset the layout and export the design file with the new places. Every other change goes into the design file, and the page is built again.

## When to make one

Offer a page for a design with a layout, a state or choices. That covers:

- a new window, resource or institution
- a decision category with missions
- a balance of power
- a balance sheet that depends on numbers
- a focus tree or research tree, as a clickable draft before the tree is written

Never make one for routine content. The modder can always say "prototype first" or "just build it". The feature planning skill says where the offer comes in the plan.

## Commands

Run from the mod root:

```
python -B .tools/preview/prototype.py samples
python -B .tools/preview/prototype.py check docs/prototypes/<slug>.json
python -B .tools/preview/prototype.py build docs/prototypes/<slug>.json --open
python -B .tools/preview/prototype.py build --sample kessmark-focus-tree
```

Keep the design file in `docs/prototypes/`. It is part of the design and is committed. The page is written to `.hoi4-agent/previews/prototypes/<slug>.html`, which Git ignores. `check` and `build` refuse a design with faults and list each one. Exit status: 0 ok, 1 the design has faults, 2 bad input.

## The design file

One JSON object, schema `hoi4-prototype/1`:

| Field | Meaning |
| --- | --- |
| `schema` | `hoi4-prototype/1` |
| `kind` | `focus_tree`, `decisions`, `balance_of_power`, `tech_tree` or `balance_sheet` |
| `slug`, `title` | the file name and the heading |
| `loop` | the core loop in one paragraph: what the player does, decides and pays, and what changes |
| `start_date` | optional, `YYYY-MM-DD`, the date the clock starts from (default 1 January 1936) |
| `end_date` | optional, `YYYY-MM-DD`, the date the clock stops at (default ten years after the start) |
| `numbers` | the key numbers, each on a slider |
| `resources` | the stores the page tracks (political power, a custom resource) |
| `<kind>` | the object of the kind, described below |

### Numbers

Every number says where it comes from:

```
{"id": "focus_weeks", "label": "Focus length", "value": 7, "min": 3, "max": 14, "step": 1, "unit": "weeks",
 "source": "mod", "ref": "common/national_focus/KSM_focus_tree.txt, @KSM_focus_cost = 7"}
```

`source` is one of four values:

- `vanilla`: a value from the base game
- `mod`: a value from this mod's files
- `design`: a choice made for the design, with its reason in `ref`
- `estimate`: a guess still to test

`slider: false` keeps a number fixed. `toggle: true` shows a yes or no number (`min` 0, `max` 1) as a checkbox. The page marks every number whose control has moved from its design value.

### Numeric fields

Any numeric field takes one of these forms:

- a plain number
- `"$number_id"`
- `"@resource_id"`
- an expression `"= <expr>"` with numbers, `$number`, `@resource`, `+ - * / ( )` and `min max clamp round`

For example, `"days": "= $focus_weeks * 7"`.

### Resources

```
{"id": "pass_tolls", "label": "Pass Tolls", "icon": "▲", "start": 25, "min": 0, "max": 100, "per_day": "$toll_daily", "description": "..."}
```

`per_day` is added every day. `min` and `max` clamp the value.

### Conditions

A condition is an object, or a list that means all of them. A condition takes one of these keys:

- `{"resource": id, "op": ">=", "value": n}`
- `{"number": id, ...}`
- `{"expr": "...", "label": "...", ...}`
- `{"day": n}`
- `{"flag": name}`
- `{"all": [...]}`, `{"any": [...]}`, `{"not": {...}}`
- `{"text": "..."}` for a condition the draft only states and does not test

The operators are `> >= < <= = !=`. Each kind adds its own keys: `focus`, `decision`, `mission`, `tech` or `range`.

### Effects

Effects are a list. Each item is one of these:

- `{"add": {resource: amount}}`
- `{"set_flag": name}` and `{"clr_flag": name}`
- `{"modifier": {"name": ..., "text": ..., "days": n, "per_day": {resource: amount}}}`
- `{"remove_modifier": name}`
- `{"text": "..."}` for an effect the draft only states

## Kinds

### focus_tree

`focus_tree.focuses` lists the focuses:

```
{"id", "name", "icon", "days", "prerequisites": [[a], [b, c]], "mutually_exclusive": [...],
 "available": condition, "effects": [...], "description"}
```

- `prerequisites` is a list of OR groups that must all be met, as in the game.
- A focus has no `x` or `y`. Its place comes from HOI4 Agent Tools, the one layout logic of the kit. Write the tree as a focus plan with auto positions, call `hoi4.focus_rewrite`, then `hoi4.focus_inspect`. Copy `plans[0]` of the inspect artifact into `focus_tree.agent_tools.plan` and `layouts[0].layout` into `focus_tree.agent_tools.layout`, with `relative_path` set to the focus file. The check refuses a focus with `x` or `y`, a focus the layout does not place, and prerequisites or exclusive focuses that differ from the plan. The plan must also agree with the design on what the export hands to `hoi4.focus_rewrite`: each focus's `cost` is its days divided by 7 (a cost is in weeks) and its first icon sprite is the focus's `icon`, and `continuousFocusIds` and `continuousFocusPaletteIds` are empty, because the draft has no continuous focuses and the game's own (and its `generic_focus` palette) are not the mod's. A design that has its own palette names it in `focus_tree.continuous_palette_ids`. `hoi4.focus_rewrite` takes the plan with an empty palette list, as the sample generator passed it, and the inspect artifact reports the base game's palette back on its own.
- After nodes are moved on the page, the export holds `focus_tree.agent_tools.focus_rewrite`: the arguments of `hoi4.focus_rewrite`, with each moved focus fixed and pinned in the plan. Pass them as they are. Then render the real tree with `hoi4.focus_render` and read its layout verdict. That render of the real files is the check that counts, not the page.
- A partner listed in `mutually_exclusive` must list this focus back.
- `icon` is a sprite name such as `GFX_focus_generic_large_navy`. When the game folder is found, the page shows the real icon.
- Click an open focus to start it. The clock completes it, applies its effects and opens the next focuses. Enter starts a focused focus. Space only pauses and resumes the clock.
- Each required parent has its own line into the focus. A line from an OR group is dashed. The hover tooltip is short, and a click pins the full details in the side panel.
- The tree keys (arrows, + and -, F or 0, Ctrl+Z) work while the pointer is over the tree and after any click on its toolbar. They leave sliders and fields alone. Reset layout asks a second click, because it clears the undo history.

### decisions

A decision category with decisions and missions. Each decision has a cost in resources, an `available` condition, `days` to complete, a cooldown and effects. A mission runs a timer and ends with its success or timeout effects. Condition keys: `decision`, `mission`.

### balance_of_power

Two sides, a value from -1 to 1, named ranges with their effects, a daily drift and the actions that push it. Condition key: `range`. The range changes exactly at its boundary, as in the game, so the page shows a real oscillation. The log folds repeated crossings of one boundary within a week into one line ("crossed 60 four times this week"), and the page says so beside the ranges.

### tech_tree

Folders and technologies with their years, research slots and cost, and a penalty for researching ahead of time. Condition key: `tech`. A technology can be moved only inside its own year column. Lowering the research slots below the number of technologies running takes the last ones out of their slots, progress kept, and says so in the log.

### balance_sheet

Rows of income and expense, each an expression over numbers and resources, with totals, warnings and a projection over the coming weeks.

`balance_sheet.season` is an optional gauge that follows the calendar: `{"resource": "snowline", "label": "Snowline", "closed_months": [11, 12, 1, 2, 3], "closure": "$snowline_closure"}`. The resource reads `closure` (0 to 100) in the closed months and 0 in the others, on the page and on every day of the projection. A row that names it, such as `$toll_daily * #period * (100 - @snowline) / 100`, stalls in the closed months. The closure number is the gauge's slider. A decision the clock takes stays under Active effects while its cooldown runs. A decision that cannot be paid is dated the day before the clock reaches the date the stores were short.

Every kind's fields are listed with a sample in `.tools/preview/prototype_samples/`, and each kind's check is in `.tools/preview/prototype_kinds/<kind>.py`.

## How the page is built

`prototype.py` checks the design and writes one static page. It inlines these parts:

- the shared runtime (`prototype_assets/runtime.js` and `runtime.css`)
- the kind's script and style (`prototype_assets/<kind>.js` and `.css`)
- the design itself, as `const DESIGN = {...}`

The page needs no server and no network. It keeps its state in the browser's local storage, and Reset starts again from the design. All gallery pages share the frame in `.tools/preview/frame.py`.

A kind's script registers itself with `PROTO.register("<kind>", {mount(root), tick(), reset(), test(cond), describe(cond), apply(effect)})`. The runtime provides these:

- the clock (`advance`, `pause`) and the state (`PROTO.S.kind`)
- `num`, `test`, `met`, `apply`, `describeCond` and `describeEffects`
- tooltips (`setTip(el, () => html)`) and the log (`log(html)`)
- `refuse(el, html)`, which answers a click the game would refuse beside the control, with the reason, and logs it
- `whole(v)` for a stored amount shown as the game shows it, and `fmt(v)` and `signed(v)` for rates and costs
- `changed()`, which redraws the page after a state change

Every page shows its stage as the game would: a refused click always says why, a tooltip always shows live values, and a stored amount never shows decimals. `.tools/tests/test_prototype_dom.py` plays every sample in a headless browser: it clicks every control, moves every slider, runs the clock and checks that Reset returns the page to its first state.
