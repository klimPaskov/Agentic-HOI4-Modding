# Playable prototype

A playable prototype is a web page where the user can play a design before any script exists. The page lets them click, watch time pass, read tooltips and move the key numbers on sliders. It shows whether a mechanic is a real decision before hours go into script.

The page is for seeing a design and its numbers before the script: its layout, its tooltips, its effects and how the numbers play over time. It also gives the agent a checked design file to build from. It is not a full editor. A tree page can pan, zoom, move a node to another grid cell, undo a move, reset the layout and export the design with the new places. Other changes go back into the design file, and the page is built again. `docs/prototype-pages.md` holds the full file format and `.tools/preview/prototype.py` builds the page.

## When to offer it

Offer a prototype when the design has a layout, a state or choices:

- a new window, resource or institution
- a decision category with missions
- a balance of power
- a balance sheet whose result depends on numbers
- a focus tree or research tree, as a clickable draft before the tree is written

Do not offer one for routine content. Routine content means a single event, a few ideas, a name list, a character, or a change to existing numbers. Offer it once, in the same message as the plan, in one line. For example: "This adds a resource with six decisions. Shall I make a playable prototype first, so you can try the numbers before I write the script?" The user can always say "prototype first" or "just build it". Record the answer in `decisions.md` like any other choice.

## How to make it

1. Write the design as `docs/prototypes/<slug>.json`. Start from the closest kit sample (`python -B .tools/preview/prototype.py samples`). For example, `kessmark-passes` is a decision category and `kessmark-focus-tree` is a focus tree.
2. Put every key number in `numbers`, and state where each comes from:
   - `vanilla`: a base-game value, named in `ref`
   - `mod`: a value in this mod, with the file and constant in `ref`
   - `design`: a choice, with its reason in `ref`
   - `estimate`: a guess still to test
   Never leave a number without its source. The check refuses it.
   For a focus tree, the places come from HOI4 Agent Tools, never from the page or from typed coordinates. Write the focus plan with auto positions, call `hoi4.focus_rewrite` and then `hoi4.focus_inspect`, and copy the inspect artifact's `plans[0]` and `layouts[0].layout` into `focus_tree.agent_tools` (see `docs/prototype-pages.md`).
3. Write `loop`: the core loop in one paragraph. Say what the player does, decides and pays, and what changes as a result.
4. Run `python -B .tools/preview/prototype.py build docs/prototypes/<slug>.json`. Fix every fault it lists.
5. Play it yourself before you show it. Check these three ways of playing:
   - ignoring the mechanic
   - using it normally
   - optimising it
   They must play differently. If optimising is free, or ignoring costs nothing, the design has no real decision yet. Change the design, not the page.
6. Show the page to the user with its path and one line on what to try. Their changes go into the design file, and you rebuild the page.

## What comes next

The prototype is a draft. Once the user approves it, write the script from the design file, with the same ids and numbers. For a focus tree whose nodes the user moved, pass the export's `focus_tree.agent_tools.focus_rewrite` to `hoi4.focus_rewrite` as it is, then render with `hoi4.focus_render` and read the layout verdict. The render of the real files is the check that counts. Then render the real files with HOI4 Agent Tools (`hoi4.focus_render`, `hoi4.gui_render`, `hoi4.tech_render`) as the second step, and preview them as the previews rules say. Never present the prototype as the game. The page says itself that it is a draft. For a window, the prototype is step 1 of the [UI preview flow](../../hoi4-scripted-gui/references/ui-preview-flow.md): style previews of the look follow, the build takes its structure from the page, and the user confirms the render of the real files.
