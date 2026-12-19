# UI preview flow

Part of the [hoi4-scripted-gui](../SKILL.md) skill. Read before designing a new or redesigned window, before you show the user any picture of one, and before you call a window ready.

A window is designed in two kinds of picture that prove different things. A prototype page shows how the window is built: what is in it, what each control does and where it leads. A style preview shows how it could look. Neither one is the window. Only a render of the real files shows the window, so that render is the picture the user confirms.

## The order

1. **Prototype page for structure and navigation.** Build a prototype page of the window (`hoi4-feature-planning/references/playable-prototype.md`): its parts, its controls, its states and where each button leads. The user tries it and corrects the structure there. The layout you build comes from this page and the engine's native controls.
2. **Style previews with `hoi4-imagegen`.** Generate one to three pictures of the look, painted over a real render or capture at true size (`hoi4-feature-assets/references/generation-and-review.md`). Add each one with `preview.py add --kind concept`, which labels it "STYLE PREVIEW, NOT THE IMPLEMENTATION". Every time you show one, tell the user in plain words that it is approximate: a generated picture can invent details, drop buttons or put elements in the wrong place, so it shows a look, not the window.
3. **The user picks or corrects, with both in front of them.** Show the prototype page and the style previews together, each labelled, with your recommendation. The user chooses the structure on the page and the look in the previews.
4. **Implementation.** Build the window from the prototype page's structure and the engine's controls, in the chosen look. Make the pieces through the normal asset route.
5. **The render of the real files decides.** Render the built window with `hoi4.gui_render` (and the map render where the window sits on the map) at true size, check it, and show it beside the chosen style preview. The user confirms this render before you call the window ready. Record the answer with `preview.py feedback <id> --verdict accepted`. `preview.py gate --final` holds a window whose last shown picture is a style preview, or whose render the user has not confirmed.

## Rules

- Never implement from a generated layout. Positions, sizes, the number of buttons and what they do come from the prototype page and the engine, never from a style preview. Take only the look from it: colours, materials, ornament, the mood of the frame.
- Never count a generated picture as evidence that something works. A style preview proves nothing about the mod. A ready or done claim about a window needs a render of the real files, and the Stop hook does not accept a style preview or a wireframe as one.
- Where the render cannot show the screen truthfully, say so and name what cannot be seen. Known gaps in `hoi4.gui_render`: grids and fonts the game lays out at run time (hoi4-agent-tools issue 393), tooltips whose font the renderer lacks (issue 396), and flag and portrait slots bound to a country, which render empty (issue 397). Write, for example, "the render leaves the leader portrait slot empty, the game fills it". Never fill the gap with a generated picture.
- A wireframe (`preview.py wireframe`) is a layout drawing for when no image route is set up. It is labelled as a wireframe and proves nothing finished either.
- For a small repair of an existing window, skip steps 1 to 3 when the structure and look stay as they are. Step 5 still applies.
