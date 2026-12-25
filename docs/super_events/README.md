# Super Events package

This folder documents the optional reusable Super Events runtime installed by HOI4 Agentic Setup. The package stays absent unless the user selects the Super Events workflow.

The installed runtime uses the confirmed project prefix in every runtime filename and scripted identifier. The upstream package keeps `hoi4ms_*` source names for manifest evidence; installation writes `<mod_prefix>_*` destinations and managed updates compare those adapted paths safely.

The base DDS and PSD files were copied, at the maintainer’s direction, from the tracked Chaos Redux versions at commit `41044613ad6711dc39d9b7d0f12ac7100766b752`. No separate license declaration was present in that repository during this update, so this note records lineage without making an unsupported rights claim.

## Included runtime

- `interface/<mod_prefix>_super_events.gui`
- `interface/<mod_prefix>_super_events.gfx`
- `common/scripted_guis/<mod_prefix>_super_events.txt`
- `common/scripted_effects/<mod_prefix>_super_events.txt`
- `common/scripted_localisation/<mod_prefix>_super_events.txt`
- `events/<mod_prefix>_super_event_examples.txt`
- `localisation/english/<mod_prefix>_super_events_l_english.yml`
- `gfx/super_events/` background, default preview, example image, and editable Photoshop templates
- `gfx/interface/super_event_option.dds`
- `.agents/skills/hoi4-super-events/assets/examples/` composition references and contact sheet

## Smoke test

Start HOI4 with `-debug`, load the mod, open the console, and run:

```text
event <mod_prefix>_super_event.1
```

The hidden example event opens the default Super Event. Closing it clears the visibility flag and current registration value.

## Register another Super Event

1. Reserve a new integer ID in the project’s permanent Super Events registry.
2. Add one sprite to `interface/<mod_prefix>_super_events.gfx`.
3. Add matching ID branches to all five `defined_text` blocks in `common/scripted_localisation/<mod_prefix>_super_events.txt`, each with
   `check_variable = { global.<mod_prefix>_super_event_id = <ID> }`.
4. Add title, description, quote, and response localisation.
5. Add a caller that sets the reserved ID and then calls the helper:
   `set_variable = { global.<mod_prefix>_super_event_id = <ID> }` and
   `<mod_prefix>_show_super_event = yes`.
6. Research and document the image, quote, remark, and optional audio with the
   installed `hoi4-super-events` and `hoi4-text-audio-research` skills.
7. Validate the GUI, GFX, scripted localisation, caller, assets, and close
   cleanup as one package.

## From an earlier package

Earlier packages passed the ID in a block (`<mod_prefix>_show_super_event = { SUPER_EVENT_ID = 2 }`) and the localisation read it as the value of the visibility flag. An update replaces only files you have not edited, and keeps an edited file as it is, so check all of them. Change these together: every caller, and the branches in all five `defined_text` blocks of `common/scripted_localisation/<mod_prefix>_super_events.txt`, from `has_global_flag = { flag = <mod_prefix>_super_event_visible value = 2 }` to `check_variable = { global.<mod_prefix>_super_event_id = 2 }`. The helper, the close action and the smoke event must be the new ones as well. One old part beside a new one shows the default texts.

Never reuse an ID for a different moment. Keep audio optional until a track has verified source and usage rights; a missing track must not break the visual Super Event.
