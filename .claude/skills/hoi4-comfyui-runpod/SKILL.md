---
name: hoi4-comfyui-runpod
description: Use when HOI4 portraits are made on RunPod, real people from a photo or invented characters from text.
---

# RunPod ComfyUI portrait route

Read `hoi4-portrait-production` and `.codex/portrait_pipeline.toml` first. Use this route for portraits in the HOI4 style when `provider = "runpod"`, or when the user asks for RunPod in the chat. The agent runs it itself through `hoi4-imagegen comfy batch`, which makes a whole list on one Pod, terminates the Pod at the end and reads back that it is gone.

RunPod costs the user money, so:

- Start a paid run only after the user agreed to an amount in this conversation. Name the price of the check first. One yes covers one list up to that amount, never a second run. "Make them on RunPod, at most one dollar" is that yes: name the price of the check in one line and start, without asking again.
- The key comes from the user (`RUNPOD_API_KEY`, or HOI4 Agentic Setup keeps it). Never ask for it in the chat, print it or write it to a file. Without a key say how to add it and leave the portraits pending.
- Never open or change anything else on the RunPod account. Other programs may use it.

## One list, one session

1. Prepare everything on this computer first: sources with their provenance, crops, names, roles, output folders. A Pod bills every second, so nothing is decided while it runs.
2. Write the list (`schema` 1, workflow `comfyui-hoi4-portraits@v1.0.4`, items with `mode` `source` or `text_to_image`). `hoi4-imagegen`'s how-to, "Portraits for a whole list", has a complete one.
3. `hoi4-imagegen comfy batch check <list>.json` reads every item and prices the run. It costs nothing. Show the user the number of portraits and the price, and wait for their yes.
4. `hoi4-imagegen comfy batch run <list>.json --max-usd <agreed amount> --max-minutes 60`. The tool compares `--max-usd` with everything it has ever spent on this computer, not with this run. So after earlier runs it answers `spend_cap_reached` and names the sum already spent, before anything is started: run it once more with that sum plus the agreed amount, which keeps this run inside what the user agreed to. Do not change the lasting cap (`comfy cap`). `comfy progress` shows the stage and the dollars so far, `comfy cancel` ends the Pod early.
5. When it ends, read in its answer that the Pod is terminated and what it cost. After a crash run `hoi4-imagegen comfy status`, then `comfy stop`, which ends every Pod this tool recorded. Say the real cost.
6. Show the contact sheet (`.hoi4-imagegen/batch/contact-sheet.png`) to the user, who judges the pictures. Do not score them or make them again by yourself. Then install and wire the chosen ones through `hoi4_portrait_creator`.

## Invented characters

An invented person needs no photo: an item with `"mode": "text_to_image"`, a `prompt` and a `seed`. This is the fast way to a whole cast in one style, about half a minute for each portrait. The start before that mostly takes one to four minutes, the slowest one measured took nine.

- Begin every prompt with `hoi4_portrait style,`, then age, face, hair, clothes and what the person wears that belongs to this country and to nobody else. One sentence each, all with the same words for the country's dress, so that the cast belongs together and no two look alike.
- In a live build write the list as soon as the leaders and advisors have names, give the run to `hoi4-portrait-creator` in the background with the agreed amount in its brief, and go on with the mod. Pictures of the game stand in until the portraits are there. Do not make the same portraits with the image generator beside it.
- Never a real person from text. They need a sourced photo.

A failure is reported with its reason, not repeated blindly, and never answered by switching to another provider. The pictures are made with FLUX.2 Klein under the FLUX Non-Commercial License: say so before the user publishes a mod with them.
