# Compatibility report template

Part of [hoi4-mod-compatibility](../SKILL.md). Save it as `docs/mod/compatibility/<other mod or parent>.md`. Write for a reader who never opened the script: short sentences, one row per feature, evidence named. Label every result by kind: proposed change, static analysis, rendered preview, or verified in game.

```markdown
# <Your mod> with <other mods>

Kind of document: static analysis | after a game run (say which)
Date: <YYYY-MM-DD>

## Playset
| Position | Mod | Version | Source |
| 1 | <parent> | <version> | Workshop <id>, folder date <date> |
| 2 | <your mod> | <version> | local |
Game <version>. Load order reason: <for example, the parent replaces events and on_actions, so this mod loads after it>.

## Summary
<Two or three sentences: what works, what does not, what needs a decision.>

## Features
| Feature | Class | Evidence | Note |
| <name> | verified / adapted / patched / partial / incompatible / untested | <report line, log line, screenshot> | <what changed or what to check> |

## File and definition conflicts
| Item | Kind | Winner | What it means | Resolution |

## References the playset does not define
| Id | Kind | Uses | Feature | Resolution |

## Decisions for the user
1. <question with two or three alternatives and what each costs>

## Untested, and the check to run
- <feature>: <exact in-game step, what to look for>
```
