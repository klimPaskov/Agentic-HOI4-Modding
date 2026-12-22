# Kit findings: install

Research results for this area of the kit, with their stage. Not loaded at session start: `learn.py findings <topic>` retrieves them. Written through `python .tools/learn/learn.py --area install`, edited by id, never by hand.

Budget: 1894/8000 characters

- [F-001] A scripted clean install from an empty mod catches faults component tests miss. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: tested-and-verified, source: https://github.com/hoops-mccann-dev/Agentic-HOI4-Modding/pull/245, evidence: Found two blockers. Runs on Ubuntu and macOS. Proof: https://github.com/hoops-mccann-dev/Agentic-HOI4-Modding/pull/245)
- [F-002] Install the package into a scratch mod and run what it installs. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: approved, source: https://github.com/hoops-mccann-dev/Agentic-HOI4-Modding/pull/256, evidence: A script nothing installed broke new mods with green CI. Pending https://github.com/hoops-mccann-dev/Agentic-HOI4-Modding/pull/256)
- [F-003] A long silent step looks like a hang. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: approved, source: https://github.com/hoops-mccann-dev/Agentic-HOI4-Modding/pull/253, evidence: Progress on stderr. Pending https://github.com/hoops-mccann-dev/Agentic-HOI4-Modding/pull/262)
- [F-004] The doctor must run without numpy. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: implemented, source: https://github.com/hoops-mccann-dev/Agentic-HOI4-Modding/pull/251, evidence: Test runs without numpy, Pillow, scipy. Proof: https://github.com/hoops-mccann-dev/Agentic-HOI4-Modding/pull/251)
- [F-005] A check that could not run must say "not run", never "0 error". (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: approved, source: scripts/e2e_clean_install.py, evidence: Seen in a newcomer run)
