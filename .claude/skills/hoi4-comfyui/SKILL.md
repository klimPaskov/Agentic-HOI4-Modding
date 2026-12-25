---
name: hoi4-comfyui
description: Pick the ComfyUI route for HOI4 portraits, local or RunPod, as the user selected.
---

# HOI4 ComfyUI provider router

Use this router when `hoi4_portrait_creator` has a grounded portrait that needs its HOI4-style replacement, or when the user wants the portraits of invented characters made on RunPod. Read `hoi4-portrait-production` first, then select exactly one provider skill: `hoi4-comfyui-local` or `hoi4-comfyui-runpod`.

Provider selection is explicit and recorded in the portrait handoff. Do not infer a provider from availability, silently switch providers, or treat a queued job as a final portrait. The user supplies the styled result of the Local route, and the agent makes it on RunPod. The portrait owner validates identity, framing, dimensions, provenance, DDS processing, stable runtime names, and final-versus-source-placeholder state.

On RunPod the agent runs the list itself after the user agreed to an amount (`hoi4-comfyui-runpod`). For the Local route, agents still use only the configured endpoint and credentials boundary named by the parent; they do not discover arbitrary installations, expose credentials, or substitute another workflow. If authorization, endpoint, models, custom nodes, hardware, or user-supplied output is missing, leave the portrait pending and report the exact blocker.

Fictional or impossible portraits use the image generator, unless the user asks for RunPod: then they are text items of its list. It also does not own generic non-portrait art, final gameplay wiring, or live in-game validation.
