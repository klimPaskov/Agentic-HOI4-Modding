# A window of its own, from the picture to the working window

Part of the [hoi4-scripted-gui](../SKILL.md) skill. Open this when you build a new window. It is the shape to follow: change names, texts, icons and numbers, keep the structure.

## Look at these in the installed game first

Read only the named block with `hoi4.source_lookup`, and render the window with `hoi4.gui_render` when you copy its look.

| File | ID | What it does well, and what to take from it |
| --- | --- | --- |
| `interface/international_market/addequipmenttomarketwindow.gui` | `add_equipment_to_international_market_window` | A free window as the player knows it: title on top, content in the middle, close on the left and the action on the right. Take the order and the buttons with `clicksound` and `shortcut` |
| `common/scripted_guis/ROM_diplomacy_scripted_gui.txt` | `ROM_diplomacy_ui_container` | A list with one entry per country, clicks that are refused with a reason, active and inactive twins of one element. Take the `triggers` and `effects` |
| `common/scripted_guis/SOV_paranoia_system_scripted_gui.txt` | `sov_paranoia_system_ui` | A meter: one variable picks the picture of a strip. Take the `frame` property |
| `common/scripted_guis/MTG_naval_treaty_scripted_gui.txt` | `MTG_naval_treaties_ui` | A row of flags, redrawn only when a counter changes. Take `dirty` |

The base game has no window that stands free of the decision screen, only its `_documentation.md` describes one (`player_context`). The example below fills that gap.

## The example: a council of three clans

A button in the decision category opens the window. Each clan has a bar. Supporting one costs political power and weakens the others, and the council sits once in 30 days. At 60 a clan opens its focus branch.

Before the first line of code there was a target picture (one `hoi4-imagegen` concept or a drawing on paper) with these parts: title, one sentence that says what it is about, three equal panels with icon, name, bar, number and one button, a line on the consequence, close.

`common/scripted_guis/KSM_council.txt`

```text
scripted_gui = {
	KSM_council_opener = { # a strip in the decision category, the way in
		context_type = decision_category
		window_name = "KSM_council_opener_window"
		ai_enabled = { always = no }
		effects = {
			open_council_click = { set_country_flag = KSM_council_open }
		}
	}
	KSM_council = { # the free window
		context_type = player_context
		window_name = "KSM_council_window"
		visible = { has_country_flag = KSM_council_open }
		dirty = KSM_council_version # redrawn only when this variable changes
		ai_enabled = { always = no } # the AI uses the decisions of the same effects
		properties = {
			clan_1_bar = { frame = KSM_bar_1 } # the variable picks the picture of the strip
			clan_2_bar = { frame = KSM_bar_2 }
			clan_3_bar = { frame = KSM_bar_3 }
		}
		triggers = { # an open and a locked button lie on the same place, one of them shows
			support_1_visible = { KSM_can_support_clan = yes }
			support_2_visible = { KSM_can_support_clan = yes }
			support_3_visible = { KSM_can_support_clan = yes }
			locked_1_visible = { KSM_can_support_clan = no }
			locked_2_visible = { KSM_can_support_clan = no }
			locked_3_visible = { KSM_can_support_clan = no }
			locked_1_click_enabled = { always = no }
			locked_2_click_enabled = { always = no }
			locked_3_click_enabled = { always = no }
		}
		effects = {
			support_1_click = { KSM_support_clan_1 = yes }
			support_2_click = { KSM_support_clan_2 = yes }
			support_3_click = { KSM_support_clan_3 = yes }
			close_council_click = { clr_country_flag = KSM_council_open }
		}
	}
}
```

`interface/KSM_council.gui`

```text
guiTypes = {
	containerWindowType = {
		name = "KSM_council_opener_window"
		position = { x = 0 y = 0 }
		size = { width = 100%% height = 46 }
		buttonType = { name = "open_council" position = { x = 130 y = 6 } quadTextureSprite = "GFX_button_221x34" buttonFont = "hoi_16mbs" buttonText = "KSM_council_open" pdx_tooltip = "KSM_council_open_tt" clicksound = click_default }
	}
	containerWindowType = {
		name = "KSM_council_window"
		position = { x = -280 y = -195 }
		size = { width = 560 height = 390 }
		orientation = center
		moveable = yes
		click_to_front = yes
		background = { name = "Background" quadTextureSprite = "GFX_tiled_window_2b_border" }
		instantTextBoxType = { name = "council_title" position = { x = 0 y = 18 } maxWidth = 560 maxHeight = 24 font = "hoi_24header" text = "KSM_council_title" format = center }
		instantTextBoxType = { name = "council_line" position = { x = 30 y = 48 } maxWidth = 500 maxHeight = 20 font = "hoi_16mbs" text = "KSM_council_line" format = center }
		# clan 1
		containerWindowType = { name = "clan_1_panel" position = { x = 24 y = 80 } size = { width = 168 height = 206 } background = { name = "panel" quadTextureSprite = "GFX_tiled_window_thin_border" } }
		iconType = { name = "clan_1_icon" position = { x = 89 y = 96 } spriteType = "GFX_decision_faction_bul_zveno" pdx_tooltip = "KSM_clan_1_tt" }
		instantTextBoxType = { name = "clan_1_name" position = { x = 32 y = 140 } maxWidth = 152 maxHeight = 20 font = "hoi_18mbs" text = "KSM_clan_1" format = center }
		iconType = { name = "clan_1_bar" position = { x = 50 y = 170 } spriteType = "GFX_KSM_clan_bar" pdx_tooltip = "KSM_clan_1_tt" }
		instantTextBoxType = { name = "clan_1_value" position = { x = 32 y = 188 } maxWidth = 152 maxHeight = 20 font = "hoi_16mbs" text = "KSM_clan_1_value" format = center }
		buttonType = { name = "support_1" position = { x = 46 y = 234 } quadTextureSprite = "GFX_button_123x34" buttonFont = "hoi_16mbs" buttonText = "KSM_support" pdx_tooltip = "KSM_support_tt" clicksound = click_default }
		buttonType = { name = "locked_1" position = { x = 46 y = 234 } quadTextureSprite = "GFX_button_123x34_gray" buttonFont = "hoi_16mbs" buttonText = "KSM_support" pdx_tooltip = "KSM_support_locked_tt" }
		# clan 2 and clan 3: the same eight elements with their own number, every x 172 and 344 further right
		instantTextBoxType = { name = "council_footer" position = { x = 30 y = 304 } maxWidth = 500 maxHeight = 20 font = "hoi_16mbs" text = "KSM_council_footer" format = center }
		buttonType = { name = "close_council" position = { x = 218 y = 334 } quadTextureSprite = "GFX_button_123x34" buttonFont = "hoi_16mbs" buttonText = "KSM_council_close" pdx_tooltip = "KSM_council_close" shortcut = "ESCAPE" clicksound = click_close }
	}
}
```

`interface/KSM_council.gfx`

```text
spriteTypes = {
	spriteType = { # one strip, 21 pictures side by side: 0, 5, 10 ... 100 percent
		name = "GFX_KSM_clan_bar"
		texturefile = "gfx/interface/KSM_council/clan_bar.dds"
		noOfFrames = 21
	}
}
```

The strip, 21 bars side by side with a mark at 60, drawn once and converted with `convert_to_dds.py` of `hoi4-feature-assets`:

```python
import sys
from PIL import Image, ImageDraw
W, H, N = 116, 14, 21
strip = Image.new("RGBA", (W * N, H))
for i in range(N):
    d = ImageDraw.Draw(strip); x = i * W
    d.rectangle((x, 0, x + W - 1, H - 1), fill=(12, 12, 11, 255), outline=(92, 88, 78, 255))
    full = round((W - 6) * i / (N - 1))
    for y in range(3, H - 3):
        if full: d.line((x + 3, y, x + 2 + full, y), fill=(196 - 9 * (y - 3), 160 - 8 * (y - 3), 92 - 5 * (y - 3), 255))
    for t in (0.6,): d.line((x + 3 + round((W - 6) * t), 1, x + 3 + round((W - 6) * t), H - 2), fill=(225, 220, 205, 255))
strip.save(sys.argv[1])
```

`common/scripted_effects/KSM_council_effects.txt`, with `KSM_council_setup = yes` in the country's history file:

```text
KSM_council_setup = { # called once from the history file
	set_variable = { KSM_clan_1 = 45 }
	set_variable = { KSM_clan_2 = 30 }
	set_variable = { KSM_clan_3 = 25 }
	KSM_council_redraw = yes
}
KSM_support_clan_1 = {
	add_to_variable = { KSM_clan_1 = 10 }
	subtract_from_variable = { KSM_clan_2 = 5 }
	subtract_from_variable = { KSM_clan_3 = 5 }
	KSM_council_sits = yes
}
# KSM_support_clan_2 and _3: the same with the numbers exchanged
KSM_council_sits = { # the shared part: the cost, the pause, the limits
	add_political_power = -25
	set_country_flag = { flag = KSM_council_sat days = 30 value = 1 }
	clamp_variable = { var = KSM_clan_1 min = 0 max = 100 }
	clamp_variable = { var = KSM_clan_2 min = 0 max = 100 }
	clamp_variable = { var = KSM_clan_3 min = 0 max = 100 }
	KSM_council_redraw = yes
}
KSM_council_redraw = { # frame 1 is an empty bar, frame 21 a full one
	set_variable = { KSM_bar_1 = KSM_clan_1 }
	divide_variable = { KSM_bar_1 = 5 }
	add_to_variable = { KSM_bar_1 = 1 }
	round_variable = KSM_bar_1
	# the same four lines for clan 2 and 3
	add_to_variable = { KSM_council_version = 1 }
}
```

`common/scripted_triggers/KSM_council_triggers.txt`

```text
KSM_can_support_clan = {
	has_political_power > 24
	NOT = { has_country_flag = KSM_council_sat }
}
```

`common/decisions/categories/KSM_council_categories.txt`

```text
KSM_council_category = {
	icon = generic_political_actions
	allowed = { original_tag = KSM }
	priority = 100
	scripted_gui = KSM_council_opener
}
```

`localisation/english/KSM_council_l_english.yml` (UTF-8 with BOM)

```text
l_english:
 KSM_council_category: "The Council of the Clans"
 KSM_council_category_desc: "Three clans share the high seat of Kessmark."
 KSM_council_open: "Open the council"
 KSM_council_open_tt: "See how strong each clan is, and support one of them."
 KSM_council_title: "Council of the Clans"
 KSM_council_line: "Whoever holds 60 leads the council and opens its focus branch."
 KSM_clan_1: "Clan Karrow"
 KSM_support: "Support"
 KSM_support_tt: "§G+10§! influence for this clan\n§R-5§! for each of the others\nCosts §Y25§! political power"
 KSM_support_locked_tt: "You need §Y25§! political power, and the council sits only once every 30 days."
 KSM_council_footer: "Supporting one clan weakens the other two."
 KSM_council_close: "Close"
 KSM_clan_1_value: "[?KSM_clan_1|0] of 100"
 KSM_clan_1_tt: "The pass wardens. At 60 they open the mountain defence branch."
```

A focus of the first clan's branch then has `available = { check_variable = { KSM_clan_1 > 59 } }`.

With more or fewer panels, change the width of the window, not the gaps: keep 24 free on both sides, because the frame is thicker on the right, and 20 beside each button in its panel.

## Why it is good

- The player sees state, goal and next action without reading: a bar with a mark, a number, one button per clan.
- Every click has a price and a consequence that both stand in the tooltip, and the result changes play, because a branch opens.
- What cannot be done now looks different and says why.

## Typical mistakes

- A click name that does not match: the button `support_1` needs the effect `support_1_click` and the triggers `support_1_visible` or `support_1_click_enabled`. A property needs the exact name of its element too. With a wrong name nothing happens and no log says so, but `python -B .tools/check.py quick` finds it (`GUI-NO-ELEMENT`).
- A `progressbartype` as the bar: the preview cannot show how full it is, so nobody sees a fault before the game. Use a strip.

## Check it

Render both states with `hoi4.gui_render`: flag `KSM_council_open` set, once with `KSM_council_sat` unset and once set, and the variables of the bars filled in. Name what is hidden in the scenario (`"visibility": {"locked_1": false}`), also for a condition on a state, which the preview cannot read. Look at both pictures.
