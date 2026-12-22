# Kit findings: context

Research results for this area of the kit, with their stage. Not loaded at session start: `learn.py findings <topic>` retrieves them. Written through `python .tools/learn/learn.py --area context`, edited by id, never by hand.

Budget: 2029/8000 characters

- [F-001] Progressive disclosure: only skill names and descriptions always load. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: approved, source: https://agentskills.io, evidence: Total listing budget and description cap in the kit's checks. Pending https://github.com/hoops-mccann-dev/Agentic-HOI4-Modding/pull/257)
- [F-002] Deferred tool loading keeps a large MCP server cheap in clients that support it. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: validated, source: https://code.claude.com/docs/en/mcp, evidence: Measured: about 1.4k input tokens for 45 tools. Measured, no code change)
- [F-003] Clients without deferral carry every tool definition each turn (about 70k characters for the full Agent Tools profile). (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: needs-verification, source: Agent Tools tools/list, evidence: Per-client measurement pending)
- [F-004] Dynamic tool enabling through list_changed. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: deferred, source: https://modelcontextprotocol.io/specification, evidence: Only if a client without deferral supports it)
- [F-005] A slow MCP start can drop the server and the agent reads raw files instead. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: selected-for-experiment, source: .mcp.json, evidence: Startup timeout setting under test)
- [F-006] Guidance points at registers, never at research reports. (origin: agent, date: 2026-12-04, last: 2026-12-04, kind: finding, skill: -, used: 0, contradicted: 0, status: active, stage: approved, source: check.py, evidence: Report-loading check. Pending https://github.com/hoops-mccann-dev/Agentic-HOI4-Modding/pull/257)
