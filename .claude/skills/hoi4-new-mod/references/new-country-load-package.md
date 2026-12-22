# New country: the files the game needs beyond the tag

Part of the [hoi4-new-mod](../SKILL.md) skill. Read before the country-package feature of a mod that adds a tag. Found by loading a benchmark proof mod in game 1.20.1: the kit passed it, and the game logged errors. `check.py` check `load-rules` reports each item below except the scenario (`.tools/audits/country_rules.py`).

A new playable country needs all of these, in addition to the tag file, the country file, the colours and the history file.

Do not hand-write item 1. Once the tag and history files exist, run this once per new tag. It writes the names you take from the mod's setting, and it never overwrites a file:

```text
python -B .tools/audits/new_country.py <TAG> --male "A,B" --female "C,D" --surnames "E,F"
```

1. **A name list.** `common/names/<TAG>_names.txt` with a block named by the tag, male names and surnames at least (surnames at the block's top or inside `male`). Without it the game logs `Failed to generate a name for a character of origins <country>` whenever it makes an officer or a leader. Rule `LOAD-COUNTRY-NAMES`.

```text
KSM = {
	male = { names = { Brannoc Hale Torvin Edric } }
	female = { names = { Ilsa Marenka } }
	surnames = { Karrowick Halloran Brandt }
	callsigns = { }
}
```

2. **The normal 1936 start.** A new country stands in the base game's own start beside all others: its history file and states are enough. The player opens 1936, chooses "Other Countries" and picks it on the map. Do not make a scenario of its own, and never copy a base-game bookmark file: that replaces it for every other mod (`COMPAT-WHOLE-FILE-OVERRIDE`). Only when the user asks for a separate scenario, add `--scenario --title "..." --desc "..." --country-desc "..." [--ideas id,id] [--focuses id,id] [--minor] [--date 1936.1.1.12]` to the command above. It writes `common/bookmarks/<TAG>_bookmark.txt` and its texts in this vanilla shape, which adds a card beside the base game's cards. A minor country there also needs `minor = yes` and a focus tree that is not `default = yes` (the wiki, Bookmark modding).

```text
bookmarks = {
	bookmark = {
		name = "KSM_BOOKMARK_NAME"
		desc = "KSM_BOOKMARK_DESC"
		date = 1936.1.1.12
		picture = "GFX_select_date_1936"
		default_country = "KSM"
		"KSM" = {
			history = "KSM_BOOKMARK_COUNTRY_DESC"
			ideology = neutrality
			ideas = { KSM_children_of_the_hills }
			focuses = { KSM_the_secession }
			minor = yes # only for a minor country, delete for a major
		}
		"---" = {
			history = "OTHER_GATHERING_STORM_DESC" # the base game's "other countries" entry
		}
		effect = { randomize_weather = 32345 }
	}
}
```

3. **A descriptor version with a minor.** `supported_version="1.20.*"`: the installed build's `rawVersion` in `launcher-settings.json`, minor kept, last part `*`. `1.*` is rejected (`Invalid supported_version`). Rule `LOAD-DESCRIPTOR-VERSION`.

4. **No `hidden` key on an idea.** A hidden spirit goes in the `hidden_ideas` block, or takes `ledger = hidden`. Rule `LOAD-IDEA-HIDDEN-KEY`.

`load-rules` also checks the starting states: every new tag needs at least one civilian factory (`industrial_complex`) and one military factory (`arms_factory`) in the `buildings` of the states it owns at game start, as an error. A country that owns no state, or whose states have no `resources` block, is a warning. Give a small country about 2 to 5 civilian and 1 to 3 military factories.

Run `python -B .tools/check.py full --only load-rules` after the country-package feature, and put `{"kind": "exists", "path": "common/names/<TAG>_names.txt"}` among its ledger checks.
