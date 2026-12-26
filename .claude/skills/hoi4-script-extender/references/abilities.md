# HOI4 Script Extender: abilities

Part of the [hoi4-script-extender](../SKILL.md) skill. Read the row of an ability before you use it. These tables are for extender version 0.1.1 on game build 1.20.3.0.bb4c (9926), taken from the extender's own [ability list](https://github.com/hoopsmc/hoi4-script-extender/blob/main/docs/ABILITIES.md).

"Seen in the game" means that an earlier run used the ability. It does not cover every combination of mods. "Tested without the game" means that nobody has seen it in a running game yet.

An ending in `<angle brackets>` is yours to fill in, such as `hse_on_focus_finished_VRN_rearm`. The stub trigger is the one to ask before you use the ability.

## Moments

On_actions that the extender runs. "Time only" means: not for changes made by script while the game is paused.

| What it does | Line of script | Stub trigger | What to know | State |
|---|---|---|---|---|
| A province changes controller | `hse_on_province_captured` | `hse_feature_province_captured` | ROOT new controller, FROM old, FROM.FROM state. Advancing troops, not decisions, events, console or peace. Not in closed states. Time only | seen in the game |
| Land battle starts, is won, is lost | `hse_on_battle_started`, `_won`, `_lost` | `hse_feature_battles` | Once per country of a side. ROOT country, FROM first enemy, FROM.FROM state. Time only | seen in the game |
| Technology finished | `hse_on_technology_finished`, `..._finished_<technology>` | `hse_feature_technology` | ROOT country. Time only | tested without the game |
| Focus chosen | `hse_on_focus_started`, `..._started_<focus>` | `hse_feature_focus_start` | ROOT country. A choice made in pause arrives after the next hour | seen in the game |
| Focus finished | `hse_on_focus_finished`, `..._finished_<focus>` | `hse_feature_focus` | ROOT country, after the reward. Time only | tested without the game |
| Building level finished | `hse_on_building_finished`, `..._finished_<building>` | `hse_feature_construction` | ROOT builder, FROM state, once per level. Time only | tested without the game |
| Building destroyed | `hse_on_building_destroyed`, `..._destroyed_<building>` | `hse_feature_construction` | ROOT country holding the location (for a building in a province its controller, not the state's owner), FROM state. Damage left no working level. Whether bombing counts is open. Time only | tested without the game |
| Division removed or deployed | `hse_on_division_destroyed`, `hse_on_division_deployed` | `hse_feature_divisions` | ROOT is the owning country. Reports battle losses, surrender, disbanding, scripted destruction or deletion, training and scripted creation. Transfers, ships, intel decoys and loading a save stay silent. Bulk template removal and other unrecognized routes are excluded | tested without the game |
| Ship sunk | `hse_on_ship_sunk` | `hse_feature_naval` | ROOT owner of the ship, FROM the sinker. Time only | seen in the game |
| Naval battle won or lost | `hse_on_naval_battle_won`, `_lost` | `hse_feature_naval` | Once per country of a side, FROM first enemy. Time only | seen in the game |
| Decision taken | `hse_on_decision_taken`, `..._taken_<decision>` | `hse_feature_decisions` | ROOT country. Player, AI and script activation | seen in the game |
| Trade ordered | `hse_on_trade_made` | `hse_feature_trade` | ROOT buyer, FROM seller. A changed amount is reported again. Not for trade made by script | seen in the game |
| States of a war goal | `set_country_flag = hse_read_war_goals`, then for each enemy `hse_on_war_goal_state` and `..._state_<type>` per state, and after them `hse_on_war_goals_read` | `hse_feature_war_goals` | ROOT country, FROM enemy, FROM.FROM state (not in `hse_on_war_goals_read`). `hse_on_war_goals_read` comes once for EACH enemy that a war goal is aimed at, after its states. A goal can name no state. A country without goals in its wars gets none of these. The extender clears the flag. Ask in `on_declare_war` | seen in the game |

## World

The map follows the flags. Clearing a flag brings the old state back (a way closes instead).

| What it does | Line of script | Stub trigger | What to know | State |
|---|---|---|---|---|
| Close or open a state | `set_state_flag = hse_closed` or `hse_open` (state scope) | `hse_feature_map` | Closed wins. The rule changes at once. The drawn border line follows when the game next redraws it. | seen in the game |
| Change a state's terrain | `set_state_flag = hse_terrain_<category>` (state scope) | `hse_feature_map` | Use a land terrain such as `marsh`. A campaign log confirmed the change and restoration in all seven provinces of Iceland. Competing terrain requests for one state cancel each other | seen in the game |
| Change one province's terrain | `set_global_flag = hse_terrain_<province>_<category>` | `hse_feature_province_terrain` | Overrides the state's terrain. Different requests for one province cancel each other | seen in the game |
| Close a border | `set_global_flag = hse_border_closed_<a>_<b>` | `hse_feature_border` | Neighbouring land provinces. Closed takes priority. The change was logged in a campaign. Unit routing still needs a game check. The rule changes at once. The drawn border line follows when the game next redraws it. | seen in the game |
| Open an impassable border | `set_global_flag = hse_border_open_<a>_<b>` | `hse_feature_border` | Only for neighbouring land provinces. Straits keep their own rules. A campaign log confirmed that the border opened and closed again. Unit movement through it remains unverified. The rule changes at once. The drawn border line follows when the game next redraws it. | seen in the game |
| Colour the ground of a state | `set_state_flag = { flag = hse_ground_burned value = 60 }` in state scope. Also `hse_ground_frost` or `hse_ground_dark` | `hse_feature_ground` | Cosmetic. Set tint strength with `value` (20% to 90% in steps of 10 percentage points). Without a value it is nearly full. Burned takes priority over frost, then dark. Near the coast, shallow water can show stepped edges | seen in the game |
| Pulse a red or blue glow at the edge of a state | `set_state_flag = hse_ground_glow_red` or `hse_ground_glow_blue` (state scope) | `hse_feature_ground` | One strength. Red takes priority over blue. Both override ground tints. Both colours were visible near and far over Brandenburg and Saxony. The pulse is subtle | seen in the game |
| Way between far provinces (experimental) | `set_global_flag = hse_way_<a>_<b>` | `hse_feature_tunnel` | Unknown whether AI, pathfinding and supply use it. A closed border wins. Clearing the way leaves an impassable border | tested without the game |

## Rules and screen

| What it does | Line of script | Stub trigger | What to know | State |
|---|---|---|---|---|
| Lock the game speed | `set_global_flag = { flag = hse_speed value = 3 }` | `hse_feature_time` | Value 1 to 5, set each hour. Conflicting speeds leave the current speed alone | tested without the game |
| Pause once | `set_global_flag = hse_pause` | `hse_feature_time` | The flag is cleared | tested without the game |
| Hide or replace the date | `set_global_flag = hse_date_hidden` or `hse_date_text_<loc key>` | `hse_feature_time` | Hidden wins. Two different text keys leave the normal date. Refreshes with the top bar | tested without the game |
| Retreat from all land battles | `set_country_flag = hse_battle_retreat` (country scope) | `hse_feature_battle_orders` | Organisation to 0 once. Simultaneous win and retreat requests clear both flags without acting | tested without the game |
| Win all land battles | `set_country_flag = hse_battle_win` (country scope) | `hse_feature_battle_orders` | Enemy organisation to 0 once, reserves included. A simultaneous retreat cancels both | tested without the game |
| Plan a parachute landing | `set_country_flag = hse_drop_<province>` (country scope) | `hse_feature_drop` | Paratroopers of one army that stand on an air base get the target. The lowest target number is considered first. Failures are logged | tested without the game |
| Change strength or organisation in battle | `set_country_flag = { flag = hse_battle_strength value = 20 }` or `hse_battle_organisation` | `hse_feature_battle_orders` | Percent of each fighting division's maximum, may be negative. Once | tested without the game |
| Hide messages | `set_global_flag = hse_messages_hidden` or `hse_diplomatic_messages_hidden`, also with your own ending such as `_mymod`. Set it before an effect and clear it after. Not in `on_startup` | `hse_feature_messages` | After the first game hour since launch, the extender checks the flags as messages arrive. Event windows, including `news_event`, stay visible. A hidden request may time out unseen | tested without the game |
| Production lines down to 0 factories | `set_global_flag = hse_lines_can_stop` | `hse_feature_lines` | Lets the "-" button reach 0 | tested without the game |
| Change a window or other text file of the game without replacing it | a file in `hse/insertions/` of your mod, see [insertions](insertions.md) | `hse_feature_insertions` | Several mods can change the same file. A piece without its place is named in the log. Not for zipped mods | seen in the game |
