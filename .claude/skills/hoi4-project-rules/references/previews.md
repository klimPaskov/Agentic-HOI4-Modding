# Project rules: Previews

Part of the [hoi4-project-rules](../SKILL.md) skill. Read before planning or building anything the player sees, and before showing the user any picture.

A preview is a picture of what the player will see. Make previews without being asked, at the moments below, check each one against what it should show, and only then show it to the user. Every preview goes through `.tools/preview/preview.py`, which labels it, keeps it in the project gallery and refuses to show a preview that was not checked.

Previews check work while it is built. When it is finished and has passed its review, `hoi4-results-panel` shows it beside its reference on one page.

## The four kinds

Every preview has exactly one kind. The tool prints the kind on the picture and in the caption. Never call one kind by another kind's name.

| Kind | What it is | Made by | What it proves |
|---|---|---|---|
| `concept` | A style preview: a picture of the intended look, made before building. The band reads "STYLE PREVIEW, NOT THE IMPLEMENTATION" (a wireframe reads "LAYOUT WIREFRAME") | `hoi4-imagegen` over a real capture or render (`hoi4-feature-assets`, generation and review) | Nothing about the game. It sets the look to build toward. Its layout is never built from, and for a window the render of the real files is what the user confirms (`hoi4-scripted-gui/references/ui-preview-flow.md`). |
| `generated` | A generated or drawn asset before it is seen in place: icon, portrait, event picture, texture | `hoi4-imagegen`, the portrait route | What the asset looks like on its own |
| `rendered` | An offline render of the mod's own files | HOI4 Agent Tools renderers, Blender stills of the 3D route | What the files draw, as far as the renderer models the engine. Read its fidelity notes. |
| `in-game` | A screenshot of the running game | HOI4 Live Tools (`hoi4_screenshot`, `hoi4_screen`), or a screenshot the user sends | What the game showed at that moment |

When no image route is set up, a concept of a window or a mechanic's screen is a wireframe: write its layout as labelled boxes (`panel`, `button`, `text`, `icon`, `meter`, `picture`) in a JSON file, draw it with `preview.py wireframe --spec <file.json> --out <png>`, and add it as `concept` with `--tool wireframe`. Size it at the window's real pixel size. Tell the user it shows the layout, not the final look. The command exits 1 and prints a `fault:` line for a box outside the window, a label that does not fit its box, or a label covered by another box. Fix the spec until it prints none, before you add the concept.

Only a real capture is `in-game`. When no game check is possible, record that honestly with `preview.py not-in-game <subject> --reason "<why>"` and say "not checked in the game" in the report.

## When a preview is due

Scale to the task. Make the previews in the row that matches the task, and none beyond it.

| Task | Before building | After building | At the end |
|---|---|---|---|
| A tiny fix (one icon, one tooltip, a typo, a value) | none | one `rendered` preview of the changed place when it is visible on screen | none |
| A new or changed piece of content (an event, a branch of a focus tree, a decision category, a set of icons) | none | `rendered` previews of each changed surface, checked | in-game answer for big features |
| A new interface, scripted GUI, mechanic with its own window, map look, 3D unit, or a new art direction | one to three `concept` previews (`hoi4-feature-assets`), the user picks one when the look is theirs to choose | `rendered` preview, checked against the chosen concept | `in-game` screenshot or the recorded reason |
| A whole mod or a big request (`hoi4-new-mod`) | concepts for each surface judged by eye as a whole (the style round) | a `rendered` preview per feature that the player sees | `in-game` screenshots as the user's testing answer allows |

Also make a preview whenever the user asks how something will look, when a reviewer or a check reports a visual fault, and before and after a layout fix so the two can be compared.

## Making a preview of each surface

Use the matching tool, then add the picture with `preview.py add`. Pass the `hoi4-agent://` links from a tool result to `--file`, `--layout` and `--reference` exactly as the tool returned them. They are found even when the mod's `.mcp.json` gives Agent Tools its own data folder. A reference that rendered blank is refused, so pick another base-game window. Give one `--subject` slug per thing being built, and use it for every preview of that thing. A render of a new window, mechanic screen, 3D unit or art direction is refused until the subject has a concept. When you change something that already exists, add `--change`.

- **Scripted GUI, custom window, super event:** `hoi4.gui_render` with the window name and a scenario that sets the values the player would see (`hoi4-scripted-gui`). Add the `cropped` image with `--layout <the render's -layout.json>` and a `--reference` (see Quality review). Add one preview per meaningful state, such as empty and full, locked and unlocked.
- **Focus tree:** `hoi4.focus_render` with `view: "game"`. Add the PNG and read the layout verdict (`hoi4-focus-trees`).
- **Event window:** use `hoi4.event_render` with `view: "window"` when the server offers it. Otherwise call `hoi4.gui_render` on the base game's `EventWindow` (`EventWindow_News` for a news event) with `generatedScenarios: {"enabled": false}` and this scenario, filled from the event:

  ```json
  {"id": "<event id>", "values": {"Title.text": "<title key>", "Description.text": "<desc key>", "event_picture.image": "<picture GFX>"},
   "lists": {"options_grid": [{"id": "a", "entryContainer": "event_option_entry", "Name.text": "<option name key>"}]}}
  ```

  Add one list row per option. A `GUI_SPRITE_MISSING` on `event_picture` means the picture is not defined. Fix it, do not caption it. Add the note "The game stretches the text section to fit the text, which this render approximates."
- **Map and states:** `hoi4.map_inspect` with `layer` (`owner`, `state`, `terrain`), `overlays` and `area: {"stateIds": [...]}`. It shows the data, not the game's shading, so add the note "Map data render, not the game's map look."
- **Technology:** `hoi4.tech_render` with `view: "folder"`.
- **Icons, portraits, event pictures:** the processed native-size image from `hoi4-imagegen` as `generated`. Once it is wired, add a `rendered` preview of it in place, such as the focus tree, the decision category or the event window.
- **3D units:** the approval stills and game-size sheet of `hoi4-3d-model-pipeline` as `rendered`, with tool `blender`.
- **A mechanic:** the window, decisions and event windows that the player uses for it, one preview each, under one subject. Add the `hoi4.mechanic_test` result as a note, never as a picture.

### True size for a video or a large picture

A game window has no true size above 1x. Show it at that size inside a composed frame, and never scale it up.

1. Render windows with `hoi4.gui_render` at `{"width": 1920, "height": 1080, "uiScale": 1}` and use the `cropped` PNG. An event window is about 600 px wide.
2. Render a focus tree with `hoi4.focus_render` and `view: "game"`. It is drawn at the game's 1x size, and a whole tree is often wider than 1200 px.
3. For a close-up, crop that PNG at 1:1. Choose each crop so that no focus or element is cut at an edge.
4. Never use `uiScale` above 1, `reviewScale`, or a resize to enlarge. They stretch the same 1x textures and bitmap fonts, so the result looks soft. Of the render tools, only `hoi4.focus_render` has a size option at all, and its `reviewScale` only shrinks.
5. A larger picture of an event's own art may stand beside the window only when the mod has its full-resolution source. A picture that is not defined (`GUI_SPRITE_MISSING`) is a fault to fix first.

## Check before showing

Do this for every preview before the user sees it. Looking at the picture is the check. A passing tool result is not.

1. When adding, write 2 to 6 `--expect` items from the intent: the user's words, the chosen concept, the spec. Each item is a yes or no fact that can be seen, such as "four ring cards in a two by two grid" or "no text runs outside its box". "Looks good" is not an item.
2. Open the shown picture at full size. For a tall render, also open the close-ups.
3. Answer every item with `preview.py check <id> --pass ... --fail "N:<what it shows instead>"`. Add `--extra-fault "<fault>"` for each fault no item covers: clipped or overflowing text, `[X]` or raw keys, missing pictures, misalignment, anatomy, a look that clashes with the approved style.
4. When something fails, fix the source, render again and add the new picture with `--revises <id>`. Change the part that fails. Do not rebuild what passed.
5. After 3 failed rounds on the same picture, stop fixing alone. Show it with `preview.py show <id> --ask-user`, name what still fails as a question, and ask how to go on. Never show a known fault as finished.
6. When every item passes, run `preview.py show <id>`. It prints the file to show and the caption. Show the picture in chat (open the file so the client displays it) with that caption, and give the user the gallery path once per session.

A concept is checked against the user's request and what the engine can build. A render is checked against the chosen concept or the spec. An in-game screenshot is checked against the render.

An item about a state (locked, after backing, at full influence) passes only when that state shows in the picture. Open the picture of the other state beside it and name what differs, such as the button's colour. If the two look the same, the item fails: the render did not draw that state, so say so and check it another way.

Before the final report, run `preview.py gate --final` and fix everything it lists. Every subject needs its latest preview shown to the user and either an in-game screenshot or a `not-in-game` reason.

## Quality review

The items above only say that things are present. A window can have every item and still look plainly worse than the game, so a built window, event window or mechanic screen (`rendered` or `in-game` of surface gui, event or mechanic) gets a quality review before the user sees it. `preview.py` refuses to show it without one.

1. **Reference.** Render a base-game window of the same kind with `hoi4.gui_render` at the same resolution: a panel window for a panel window, an event window for an event. `bul_internal_factions_decision_ui_window` (faction rows with icons) and `add_equipment_to_international_market_window` (a titled panel window with buttons) are good defaults. An accepted window of this mod also counts. Fill the reference with scenario values so it shows content like yours (rows with a value, a bar and a button when yours has them): an empty list is a weak reference, because density and row height cannot be compared. Pass every text of the reference's rows in the scenario's `values` (`<element>.text`), so no `[dynamic_loc]` placeholder is left. A focus-tree inlay window (Japan's imperial influence, Australia's election campaign) renders blank on its own, so pick a decision-category or standalone window. Pass its `cropped` PNG with `--reference`.
2. **Measured faults.** Pass the render's layout JSON with `--layout`. `layout_check.py` measures icons, bars and buttons that touch a panel frame, matching icons with different sizes or places, matching text that runs to a different number of lines, and text that does not fit its box. Each one is a failed item. Fix the `.gui` file and render again. It never passes by explanation.
3. **A fresh reviewer.** The agent that built the window does not grade it. Start a subagent with no build context and give it only the shown picture, the reference pictures and this task: "List every way the first picture is worse than the reference at the same size, then answer each item of the defect checklist with yes or no." Paste the checklist from `preview.py review --help` or the list below. Ask it to mark each finding blocking (a player would find it plainly worse than the reference at game size) or minor. When the window has several states, give it every state's picture, and check first that their example data tell one story (a value that moves in one state moves the way the window says it does).
4. **Record its answer** with `preview.py review <id> --by <reviewer name> --clear <numbers> --defect "N:<what>" --minor "N:<what>" --worse "<blocking way it is worse>" --worse-minor "<minor way>"`, or `--none-worse` with five `--compare "<point> | <what the reference shows> | <what ours shows>"`. These are comparisons, not faults. Any blocking finding sends the preview back to a fix. The tool prints the numbered findings for the next reviewer.
5. **Re-review after a fix.** A new reviewer does it, never the builder and never an earlier reviewer (`preview.py` refuses both). Give it the pictures, the references and the earlier numbered findings. It confirms each as `--fixed K` or `--still-open "K:blocking"` (or minor), still looks at the whole picture, and marks every new finding blocking or minor. Any blocking finding, old or new, fails the build. Without this, each fresh reviewer raises new, smaller points and the window never converges.
6. **Minor points go to the user.** A build with only minor findings is `minor`. `preview.py show` then prints the picture with the minor points as a question for the user: fix them or accept them. They never go into a caption and never pass in silence. After three fix rounds with a blocking finding still open, `show --ask-user` puts it to the user the same way.

The defect checklist, which blocks:

1. Nothing overlaps or touches a frame, a border or another element.
2. Icons of one role share one style and one size. Borrowed icons in mixed styles fail.
3. Every button label says what it does. A bare "Back" or "OK" that can mean "go back" fails.
4. Every control shows its real state. An action that is not available now looks locked.
5. Columns and rows line up, and matching text blocks have the same height.
6. No texture seams, stretched sprites or cut edges.
7. Typefaces and the title style match the reference.
8. No dead space or crowding that the reference does not have.
9. Every colour difference has a meaning the player can read.
10. Nothing looks worse than the reference at the same size.

The caption `show` prints keeps the two apart: "Items present: 4 of 4. Quality reviewed by ... beside 1 reference(s), no blocking finding." Never call a preview accepted or finished because its items hold.

## Feedback and the gallery

Record what the user says about a preview with `preview.py feedback <id> --text "<their words>" [--verdict accepted|rejected]`, and act on it before the next preview. `.hoi4-agent/previews/index.html` at the mod root is the gallery. It groups previews by subject, shows each kind's label and lets the user filter by kind. Its tab bar also leads to the Prototypes tab, where the playable drafts of designs live (`hoi4-feature-planning/references/playable-prototype.md`). A prototype is a draft. It never counts as a preview of the built result. `preview.py status` lists what is due. `preview.py gate` fails while a preview is unchecked or a built surface had no concept. `preview.py gate --final` also needs a built-result preview and an in-game answer for every subject, so run it before the final report of a feature the player sees. The Claude Code Stop hook runs `preview.py gate --hook stop`: while a window file under `interface/` changed (uncommitted, or edited in this session by a file edit or `hoi4.gui_rewrite`, read from the session transcript) and no rendered window preview passed its quality review after that change, it blocks the stop and lists the next command for each step (render, add, check, review, show). A `hoi4.gui_render` call alone does not count. After two blocks in a row with no progress, or four in all, it lets the stop through, and your final message must then say plainly that the window was not previewed and reviewed. `check.py quick` and `full` run the same rule for uncommitted window files (`PREVIEW-WINDOW-UNREVIEWED`), so clients without hooks meet it too. `HOI4_PREVIEW_GATE=off` turns the hook off.

Image batches have their own tab. `python -B .tools/preview/imagegen_page.py --batch <name>` (or `--all`), run from the mod root, reads `.hoi4-imagegen/batches/<batch>.json` and writes `.hoi4-agent/previews/imagegen.html`: per asset every generated candidate beside the vanilla references at native size and enlarged, with status, findings, a Pick button, and a Regenerate button with a required reason. The user types their name once, and the page builds the picks JSON with Copy and Download. Nothing serves the page and it cannot write files, so the agent saves the file as `.hoi4-imagegen/batches/<batch>.picks.json` and calls `hoi4.image_batch {batch, apply_picks: true}`. Refresh the page after each batch step. Vanilla pictures from outside the mod are copied into the store.
