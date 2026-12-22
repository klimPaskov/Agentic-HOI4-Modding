---
name: hoi4-results-panel
description: Use when finished visual work of a mod should be shown, such as 3D units, portraits, icon sets, windows or event pictures, each beside its reference on one page.
---

# Results panel

One page per mod shows finished visual work. Every finished result is added to it, never a new page. It shows and asks nothing. Only work that passed a review by somebody else goes in, and work with a known fault stays out until it is repaired. Never write or change page code for a panel.

## 1. Write one file per result

The folder is `.tmp/results-panel/` in the mod. Add `results/<id>.json` with its pictures beside it, or paths from that folder. A filled example is `.tools/results_panel/example/`.

```json
{
  "group": "Portraits", "name": "The lighthouse keeper", "text": "Leader of the harbour town.",
  "state": "in the mod", "finished": "2026-03-02", "reviewed": {"by": "fresh reviewer", "on": "2026-03-02"},
  "views": [
    {"role": "reference", "label": "Original", "src": "keeper-1.png"},
    {"role": "step", "label": "Restored", "src": "keeper-2.png"},
    {"role": "result", "label": "Final", "src": "keeper-3.png"}
  ]
}
```

`count` says how many pieces of a style exist when a few stand for a family. `link` is the live thing, such as a website.

| `role` | What it is |
|---|---|
| `reference`, `before`, `step` | What came before, shown left in this order |
| `result` | The finished thing, shown right. A picture or an MP4. Needed, except for an icon set |
| `icon` | One icon of a small set, at most 24, shown at game size and enlarged |
| `real-size` | A picture at map size, saved at twice that size |
| `model` | A GLB to turn. Its animations become buttons |
| `sheet` | A review sheet that opens on a tap |
| `try` | A working prototype: a web address, or one HTML file that needs no other file |

The first time, write `project.json`:

```json
{
  "title": "Harbour mod, finished work",
  "states": {
    "passed": "Passed review. Not in the mod and not seen in the game yet.",
    "in the mod": "In the mod. Not seen in the game yet.",
    "seen in the game": "In the mod and seen in the game."
  }
}
```

The state is the truth on that day. A render or an offline check is never `seen in the game`.

For a 3D unit, `python -B .tools/results_panel/unit_model.py <folder with the .mesh and .anim files> .tmp/results-panel/results/<id>` makes `model.glb` (to turn, with its movements), `finished.png` and `map.png` from the game files.

## 2. Make and show the page

1. Run `python -B .tools/results_panel/results_panel.py .tmp/results-panel`. If it names faults, correct that result's file. Never edit `out`.
2. Run it with `--serve` in the background, look at the printed address at 390 and 1200 pixels, and compare each new result with its reference.
3. If your client can publish private pages, send the printed files there and run the command again with `--published <slug> <version>`, so the next update goes to the same link and sends only what changed. Otherwise give the user the `--serve` address. A 3D model does not load from a plain file.
4. Never put pictures of an unreleased mod on a public page.

Each result keeps its number. When the user names one as wrong, take it out, repair it, have it reviewed again and put it back under the same file name.
