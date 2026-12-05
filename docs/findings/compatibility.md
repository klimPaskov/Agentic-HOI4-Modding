# Kit findings: compatibility

Research results for this area of the kit, with their stage. Not loaded at session start: `learn.py findings <topic>` retrieves them. Written through `python .tools/learn/learn.py --area compatibility`, edited by id, never by hand.

Budget: 2340/8000 characters

- [F-001] Per-definition conflict classes, above all "identical to base" (a copied vanilla file that silently reverts other mods). (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: approved, source: https://github.com/TES5Edit/TES5Edit, evidence: Vocabulary taken, no code)
- [F-002] Relation vocabulary with severities in a submod manifest. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: approved, source: https://fabricmc.net/wiki/documentation:fabric_mod_json, evidence: depends, recommends, conflicts, breaks)
- [F-003] Stale-patch check from recorded parent hashes. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: approved, source: https://github.com/loot/loot, evidence: Idea only)
- [F-004] A patch as a regenerable generator, not a hand-edited copy. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: approved, source: https://github.com/Mutagen-Modding/Synthesis, evidence: Idea only)
- [F-005] Line merge first, per-definition merge by id second, a person third. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: approved, source: https://mergiraf.org, evidence: Order only)
- [F-006] Existence guards, dynamic selectors and game-rule switches instead of detecting mods. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: approved, source: popular Workshop event mods, read, evidence: No mod detects another)
- [F-007] HOI4 has no INJECT or REPLACE partial overrides. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: rejected, source: HOI4 1.20.1 documentation and common, grep, evidence: Absent in this game)
- [F-008] Irony, tiger, CWTools, Pdx-Unlimiter as runtime dependencies. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: rejected, source: project repositories, evidence: GPL, partial HOI4 support or wrong problem)
