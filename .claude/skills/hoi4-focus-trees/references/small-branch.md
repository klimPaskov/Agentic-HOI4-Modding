# A small branch with a real choice

Part of the [hoi4-focus-trees](../SKILL.md) skill. Open this when you write a new branch. Follow its shape with your own story, names and numbers.

## Look at these in the installed game first

Read only the named focus with `hoi4.source_lookup`.

| File | ID | What it does well, and what to take from it |
| --- | --- | --- |
| `common/national_focus/greece.txt` | `GRE_bolster_the_schachtplan` | It improves a spirit the player already has and opens a decision, and two rivals close. Take the `bypass` for a road that history has closed and the AI weight tied to the political path |
| `common/national_focus/indonesia.txt` | `INS_guided_democracy` | One of three roads, which first needs support in the country. Take the flag for later content together with a tooltip that tells the player |
| `common/national_focus/denmark.txt` | `DEN_support_schleswigian_farmers` | A reward for one named state, with a second reward when that state is lost. Take the `if` and `else`, not its empty AI block |

## The example: who guards the passes?

The country starts with a problem, the spirit `KSM_unguarded_passes`. One short focus asks the question. Two roads exclude each other, each has its own second step, and both meet in one last focus that rewards the road taken. Six focuses, 210 days on one road.

`common/national_focus/KSM_passes.txt`

```text
focus_tree = {
	id = KSM_focus_tree
	country = { factor = 0 modifier = { add = 10 original_tag = KSM } }
	default = no
	focus = { # 1. the question, short, and it already gives something
		id = KSM_the_question_of_the_passes
		icon = GFX_goal_generic_territory_or_war
		x = 3
		y = 0
		cost = 5
		search_filters = { FOCUS_FILTER_POLITICAL }
		ai_will_do = { base = 10 }
		completion_reward = {
			add_political_power = 50
			custom_effect_tooltip = KSM_choose_who_guards_tt
		}
	}
	focus = { # 2a. the villages: many men, little industry
		id = KSM_arm_the_villages
		icon = GFX_goal_generic_allies_build_infantry
		prerequisite = { focus = KSM_the_question_of_the_passes }
		mutually_exclusive = { focus = KSM_wall_the_passes }
		x = -2
		y = 1
		relative_position_id = KSM_the_question_of_the_passes
		cost = 5
		search_filters = { FOCUS_FILTER_POLITICAL }
		ai_will_do = {
			base = 1
			modifier = { factor = 3 num_of_civilian_factories < 10 } # too poor for walls
		}
		completion_reward = {
			swap_ideas = { remove_idea = KSM_unguarded_passes add_idea = KSM_village_watch }
			unlock_decision_tooltip = KSM_call_the_village_watch
		}
	}
	focus = { # 2b. the walls: few men, much industry
		id = KSM_wall_the_passes
		icon = GFX_goal_generic_fortify_city
		prerequisite = { focus = KSM_the_question_of_the_passes }
		mutually_exclusive = { focus = KSM_arm_the_villages }
		x = 2
		y = 1
		relative_position_id = KSM_the_question_of_the_passes
		cost = 5
		available = { num_of_civilian_factories > 4 }
		search_filters = { FOCUS_FILTER_INDUSTRY }
		ai_will_do = {
			base = 1
			modifier = { factor = 3 num_of_civilian_factories > 9 }
		}
		completion_reward = {
			swap_ideas = { remove_idea = KSM_unguarded_passes add_idea = KSM_walled_passes }
			capital_scope = {
				add_building_construction = {
					type = bunker
					level = 3
					instant_build = yes
					province = { all_provinces = yes limit_to_border = yes }
				}
			}
		}
	}
	focus = { # 3a. follows only from the villages
		id = KSM_the_winter_drill
		icon = GFX_goal_generic_special_forces
		prerequisite = { focus = KSM_arm_the_villages }
		x = 0
		y = 1
		relative_position_id = KSM_arm_the_villages
		cost = 10
		search_filters = { FOCUS_FILTER_ARMY_XP }
		ai_will_do = { base = 2 }
		completion_reward = {
			army_experience = 25
			custom_effect_tooltip = KSM_watch_in_peace_tt # the decision below, now before a war too
			add_tech_bonus = { name = KSM_the_winter_drill bonus = 1.0 uses = 1 category = mountaineers_tech }
		}
	}
	focus = { # 3b. follows only from the walls
		id = KSM_the_tunnel_companies
		icon = GFX_goal_generic_defence
		prerequisite = { focus = KSM_wall_the_passes }
		x = 0
		y = 1
		relative_position_id = KSM_wall_the_passes
		cost = 10
		search_filters = { FOCUS_FILTER_RESEARCH }
		ai_will_do = { base = 2 }
		completion_reward = {
			add_tech_bonus = { name = KSM_the_tunnel_companies bonus = 1.0 uses = 1 category = engineers_tech }
			unlock_decision_tooltip = KSM_dig_a_pass_tunnel
		}
	}
	focus = { # 4. both roads meet, and the earlier choice decides the reward
		id = KSM_the_passes_hold
		icon = GFX_goal_generic_national_unity
		prerequisite = { focus = KSM_the_winter_drill focus = KSM_the_tunnel_companies } # one block means: one of them
		x = 0
		y = 3
		relative_position_id = KSM_the_question_of_the_passes
		cost = 10
		available = { has_stability > 0.4 }
		search_filters = { FOCUS_FILTER_POLITICAL }
		ai_will_do = { base = 2 }
		completion_reward = {
			if = {
				limit = { has_idea = KSM_village_watch }
				swap_ideas = { remove_idea = KSM_village_watch add_idea = KSM_sworn_watch }
			}
			else = {
				swap_ideas = { remove_idea = KSM_walled_passes add_idea = KSM_mountain_fortress }
			}
			unlock_decision_tooltip = KSM_close_the_passes
		}
	}
}
```

`common/ideas/KSM_passes.txt`, with `add_ideas = KSM_unguarded_passes` in the country's history file:

```text
ideas = {
	country = {
		KSM_unguarded_passes = { # the problem the branch solves, given in the history file
			picture = generic_manpower_bonus
			allowed = { always = no }
			removal_cost = -1
			modifier = { army_core_defence_factor = -0.10 }
		}
		KSM_village_watch = {
			picture = generic_manpower_bonus
			allowed = { always = no }
			removal_cost = -1
			modifier = { conscription_factor = 0.15 army_core_defence_factor = 0.05 production_speed_buildings_factor = -0.05 }
		}
		KSM_walled_passes = {
			picture = generic_production_bonus
			allowed = { always = no }
			removal_cost = -1
			modifier = { max_dig_in = 5 production_speed_bunker_factor = 0.20 consumer_goods_factor = 0.03 }
		}
		# KSM_sworn_watch and KSM_mountain_fortress: the stronger form of each, without its price
	}
}
```

`common/decisions/KSM_passes.txt`, what the roads and the last focus open for the rest of the game:

```text
KSM_passes_category = {
	KSM_call_the_village_watch = { # the villages
		icon = generic_prepare_civil_war
		visible = { has_completed_focus = KSM_arm_the_villages }
		available = { OR = { has_war = yes has_completed_focus = KSM_the_winter_drill } }
		cost = 50
		days_re_enable = 180
		complete_effect = { add_manpower = 5000 add_war_support = 0.02 }
		ai_will_do = { factor = 5 }
	}
	KSM_dig_a_pass_tunnel = { # the walls
		icon = generic_construction
		visible = { has_completed_focus = KSM_the_tunnel_companies }
		available = { has_war = no }
		cost = 50
		days_remove = 60
		days_re_enable = 180
		modifier = { consumer_goods_factor = 0.05 }
		remove_effect = {
			capital_scope = {
				add_building_construction = {
					type = bunker
					level = 1
					instant_build = yes
					province = { all_provinces = yes limit_to_border = yes }
				}
			}
		}
		ai_will_do = { factor = 5 }
	}
	KSM_close_the_passes = { # both roads: safety for 60 days, paid with trade
		icon = generic_prepare_civil_war
		visible = { has_completed_focus = KSM_the_passes_hold }
		available = { has_war = yes }
		cost = 50
		days_remove = 60
		days_re_enable = 180
		modifier = { army_core_defence_factor = 0.15 consumer_goods_factor = 0.10 }
		ai_will_do = { factor = 5 modifier = { factor = 0 surrender_progress < 0.05 } }
	}
}
```

`common/decisions/categories/KSM_passes_categories.txt`

```text
KSM_passes_category = {
	icon = generic_mountain_fortification
	allowed = { original_tag = KSM }
}
```

`localisation/english/KSM_passes_l_english.yml` (UTF-8 with BOM)

```text
l_english:
 KSM_the_question_of_the_passes: "The Question of the Passes"
 KSM_the_question_of_the_passes_desc: "Four roads cross our mountains, and nobody guards them in winter. The council wants an answer before the snow melts."
 KSM_choose_who_guards_tt: "Afterwards you decide §Yonce§! who guards the passes: the §Yvillages§! give more recruits, the §Ywalls§! give forts and cost consumer goods."
 KSM_watch_in_peace_tt: "The decision §YCall the Village Watch§! can also be taken before a war."
 KSM_arm_the_villages: "Arm the Villages"
 KSM_arm_the_villages_desc: "Every house on the pass road keeps a rifle and a bell. Whoever hears the bell comes."
 KSM_wall_the_passes: "Wall the Passes"
 KSM_wall_the_passes_desc: "Concrete does not sleep, does not eat and does not go home for the harvest."
 # and so on: a name and a _desc for each focus, each spirit and each decision
```

## Why it is good

- The roads play differently: one gives men and a decision for wartime, the other gives forts and costs consumer goods. Neither is simply better.
- The branch solves a problem the player has seen since the first day, and the last focus remembers the choice.
- Every focus answers the [focus question](rewards-and-ideas.md#the-focus-question). The drill lets the player call the watch before a war, the tunnel companies let them dig in peacetime, and the last focus lets them close the passes and pay for it.
- The AI chooses by its own situation, here its number of factories, and not by chance.

## Typical mistakes

- `prerequisite = { focus = A focus = B }` means one of them, two `prerequisite` blocks mean both. After two roads that exclude each other, two blocks make the last focus impossible.
- `add_idea` alone does nothing. Outside `swap_ideas` the effect is `add_ideas = X`. When the second step of a road improves a spirit, swap it again, so that spirits do not pile up.
- A last focus that only takes something. Each road ends better than it began, in its own way, and opens something the player can do.
- Two roads with the same reward under different names. If you can exchange the rewards and nobody notices, it is no choice.

## Check it

Render the tree with `hoi4.focus_render` and look: a dotted line stands for "one of them". Then run `hoi4.script_validate` with `closure: true`.
