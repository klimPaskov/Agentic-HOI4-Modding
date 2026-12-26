# Agent runtimes

This repository can be opened in more than one coding-agent runtime.
The HOI4 rules themselves are runtime-neutral; only the discovery paths, the subagent registry, and MCP registration differ per runtime.

The package keeps canonical instruction, skill, and subagent sources under `.claude`. Choose any supported coding client; the setup app creates the matching client files.
Every other runtime reads a generated projection of the same instructions, skills, and subagents.
Edit the canonical file, then regenerate the projections with `python .tools/sync/generators.py`, which runs the synchronizers in `.tools/sync/` that the change affects. In Claude Code a hook in `.claude/settings.json` does this after every edit and refuses edits to generated files.

During a whole-mod build or a big request (`hoi4-new-mod`), Claude Code's `Stop`, `SessionStart` and `UserPromptSubmit` hooks in `.claude/settings.json` run the completion gate (`python -B .tools/check.py gate`, see `.tools/README.md`). Every other client gets the same check as that one command: run `gate --next` at the start of a session and `gate` before ending a turn, and keep building while it fails. Without `docs/mod/ledger.json` the hooks do nothing.

The `SessionStart` hook also prints one line when the tools are outdated: the HOI4 Agent Tools that `.mcp.json` starts is not the version the kit pins (often an older copy first on PATH), or the Python the hooks start lacks the kit's packages. It reads the installed files and starts nothing. `python -B .tools/check.py doctor` (and `setup`, which ends with it) starts the server and compares the version it answers itself.

Claude Code takes its permission mode from user or managed settings or from `--permission-mode`, never from a project: since Claude Code 2.1.257 the `defaultMode` values `auto` and `bypassPermissions` have no effect in `.claude/settings.json` or `.claude/settings.local.json`. So this kit sets no mode, and a client that should work without permission questions is started in that mode, for example `claude --permission-mode acceptEdits`, or the user sets it once in their own `~/.claude/settings.json`.

| Canonical source | Projection | Synchronizer |
| --- | --- | --- |
| `CLAUDE.md` | `AGENTS.md` | `python .tools/sync/sync_instructions.py` |
| `.claude/skills/<name>/` | `.agents/skills/<name>/` (Codex, DSH, Gemini CLI, Antigravity, Kilo Code, Devin), `.qoder/skills/`, `.grok/skills/`, `.kiro/skills/`, and `.qwen/skills/` | `python .tools/sync/sync_skills.py` |
| `.claude/agents/<name>.md` | `.codex/agents/<name>.toml` and the `[agents.*]` registry in `.codex/config.toml`, `.cursor/agents/`, `.qoder/agents/`, `.opencode/agent/`, `.gemini/agents/`, `.agents/agents/`, `.kilo/agents/`, `.kiro/agents/`, `.qwen/agents/`, `.devin/agents/`, `.augment/agents/`, and every `agent-map.md` | `python .tools/sync/sync_agents.py` |

Run `python .tools/sync/generators.py --check` during validation; it exits with status 1 when a projection is out of date and 2 when a synchronizer could not run. `.tools/sync/generators.json` lists every synchronizer with its inputs and outputs.
Never hand-edit a projection.

The paths in this reference are the paths in an installed mod. This source repository keeps only Claude Code and Codex at its root. Every other client's files are in `.tools/clients/` at the path they are installed to, for example `.tools/clients/.cursor/agents/`, and `python .tools/sync/sync_agents.py --into .tools/clients` regenerates their agents. HOI4 Agentic Setup installs each file at its real place, and the [manual setup](https://github.com/hoopsmc/Agentic-HOI4-Modding/blob/main/docs/manual-setup.md) lists what to copy for each client.

## Instruction files

Each runtime loads its project instructions from a different file name.

| Runtime | Project instruction file | Discovery |
| --- | --- | --- |
| Claude Code | `CLAUDE.md` (canonical) | Project root. `@path` import lines are interpreted. |
| Codex | `AGENTS.md` | Project root, bounded by the configured project-document byte budget. |
| DSH | `AGENTS.md` and `CLAUDE.md` | Every directory from the project root down to the working directory, broad-to-specific, plus the user-global `$DSH_HOME/AGENTS.md`. |
| Cursor | `AGENTS.md` | Declared in `.cursor/settings.json`. |
| Qoder | `AGENTS.md` | Declared in `.qoder/settings.json`. |
| OpenCode | `AGENTS.md` | Declared in `.opencode/settings.json` and the root `opencode.json`. |
| GitHub Copilot (VS Code) | `AGENTS.md` and `.github/instructions/hoi4-mod-setup.instructions.md` | `AGENTS.md` is read while `chat.useAgentsMdFile` is on (the default); the instructions file applies to every path. |
| Gemini CLI | `GEMINI.md` | Imports `AGENTS.md` with `@./AGENTS.md`; Gemini CLI does not read `AGENTS.md` by default. |
| Antigravity | `AGENTS.md` | Project root. |
| Grok Build | `AGENTS.md` | Project root and nested directories; Grok Build also reads `CLAUDE.md`. |
| Kilo Code | `AGENTS.md` | Project root. |
| Kiro | `AGENTS.md` | Project root and subdirectories, next to `.kiro/steering/`. |
| Qwen Code | `AGENTS.md` | Read next to `QWEN.md`. |
| Cline | `AGENTS.md` and `.clinerules/hoi4-mod-setup.md` | The rule has no path filter, so it always applies. |
| Devin Desktop | `AGENTS.md` | Project root; Devin also reads `CLAUDE.md`. |
| Augment (Auggie CLI) | `AGENTS.md` | Project root; Auggie also reads `CLAUDE.md`. |
| Continue | `.continue/rules/hoi4-mod-setup.md` | An always-applied rule that points to `AGENTS.md` and the skills; Continue does not read `AGENTS.md` itself. |
| Aider | `AGENTS.md` | Loaded as read-only context by the `read` entry in `.aider.conf.yml`. |

`AGENTS.md` is a projection of `CLAUDE.md`. It keeps provider-neutral image guidance until HOI4 Agentic Setup fills the marked section from the selected image-generation provider table.
The source package ships `CLAUDE_template.md` and its projection `AGENTS_template.md`; HOI4 Agentic Setup adapts both for a new mod.

Consequences worth knowing:

- DSH does **not** interpret `@path` import lines.
- DSH collapses sibling files in one directory only when their content is byte-identical after trimming surrounding whitespace. Because `AGENTS.md` differs from `CLAUDE.md` in a few runtime phrases, DSH loads both.
- DSH caps the whole rendered instruction baseline at 65,536 bytes by default, and a single source file above 1 MiB is not loaded at all. It drops broader files whole before it truncates the most specific one and reports the omission in a visible `Workspace instruction budget` notice. Split rarely used detail into skills or `docs/` pages that the agent reads on demand.
- DSH finds the project root by the nearest ancestor containing `.git`. Without a `.git` marker, discovery falls back to the working directory and instructions above it stay invisible.
- Cursor, Qoder, and OpenCode read the file named in their own settings. Renaming the project instructions without updating those settings silently removes all project rules.
- DSH and Claude Code both accept local overlays: `CLAUDE.local.md` and `AGENTS.local.md`. Keep machine-local paths, credentials, and personal preferences there, and keep them out of Git.

## Skills

| Runtime | Skill root it reads |
| --- | --- |
| Claude Code | `.claude/skills/` (canonical) |
| Cursor | `.claude/skills/` as a compatibility root, plus `.cursor/skills/` and `.agents/skills/` |
| OpenCode | `.claude/skills/` as a compatibility root, plus `.opencode/skills/` and `.agents/skills/` |
| Codex | `.agents/skills/` (copy) |
| DSH | `<project_root>/.dsh/skills` and `<project_root>/.agents/skills` (copy), then configured, user, and bundled roots |
| Qoder | `.qoder/skills/` (copy) |
| GitHub Copilot, Cline, Augment | `.claude/skills/` |
| Gemini CLI, Antigravity, Kilo Code, Devin Desktop | `.agents/skills/` (the shared copy) |
| Grok Build | `.grok/skills/` (copy) |
| Kiro | `.kiro/skills/` (copy) |
| Qwen Code | `.qwen/skills/` (copy) |

`python .tools/sync/sync_skills.py` refreshes every copy that exists or that an installed runtime needs (`.agents/skills` when `.codex/`, `.gemini/`, `.kilo/`, `.devin/`, or `.agents/agents/` exists; `.qoder/skills`, `.grok/skills`, `.kiro/skills`, or `.qwen/skills` when that client's folder exists); `--target agents`, `qoder`, `grok`, `kiro`, or `qwen` creates one, and `--skill <name>` limits the run to one skill.
HOI4 Agentic Setup installs one `.agents/skills/` copy for every selected client that reads it, so selecting several of those clients never duplicates the library.
Copies are the default because HOI4 Agentic Setup tracks the files it installs; `--mode link` replaces a copy with a junction or symbolic link in a project that does not use the app.
A skill folder that exists only in a copy is reported and left alone.
Cursor and OpenCode would see a skill twice if both `.claude/skills/` and an `.agents/skills/` copy exist; both copies are identical, so the duplicate is harmless.

A skill is `<name>/SKILL.md` or a flat `<name>.md` at the top of a scanned root; nested `SKILL.md` files below the first level are not discovered.
Frontmatter requires `name` and `description`; `name` must be kebab-case and match the bundle or file name.
DSH additionally accepts an optional `whenToUse` string, and reads `metadata`, `disable-model-invocation`, and `user-invocable` as optional keys. It rejects the camel-case spellings of the two invocation keys with an explicit warning instead of ignoring them.
A skill with missing or invalid frontmatter is skipped with a warning rather than surfaced as broken, so a skill that does not appear in the catalog usually has a frontmatter problem.

Every skill, agent prompt, and instruction file must stay within the single-read ceiling in `.tools/sync/read_limits.json`; `python .tools/sync/check_guidance_size.py` reports a file above it. In the kit's source package the stricter context budget also applies: the instruction template holds at most 4,000 tokens, each `SKILL.md` at most 5,000 with its detail in `references/`, and each skill description is one sentence of at most 200 characters.

## Subagents

The canonical definitions are Claude Code subagent files: `.claude/agents/<hyphen-name>.md` with `name`, `description`, `model` (`inherit`, `sonnet`, or `haiku`), `effort` (omitted for `inherit`), and `disallowedTools: Write, Edit, NotebookEdit` for read-only roles.
Prose uses the snake_case routing name (`hoi4_repo_explorer`); the Claude, Cursor, Qoder, and OpenCode files use the hyphen form and the Codex file uses the snake form.

| Runtime | Registry | Source |
| --- | --- | --- |
| Claude Code | `.claude/agents/<hyphen-name>.md` | Canonical. |
| Codex | `.codex/agents/<snake_name>.toml`, registered by `[agents.<snake_name>]` rows in `.codex/config.toml` | Generated by `sync_agents.py`. |
| Cursor | `.cursor/agents/<hyphen-name>.md` | Generated. |
| Qoder | `.qoder/agents/<hyphen-name>.md` | Generated. |
| OpenCode | `.opencode/agent/<hyphen-name>.md` | Generated. |
| Gemini CLI | `.gemini/agents/<hyphen-name>.md` | Generated with `name` and `description`. |
| Antigravity | `.agents/agents/<hyphen-name>.md` | Generated with `name` and `description`. |
| Kilo Code | `.kilo/agents/<hyphen-name>.md` | Generated with `description` and `mode: subagent`. |
| Kiro | `.kiro/agents/<hyphen-name>.md` | Generated with `name` and `description`. |
| Qwen Code | `.qwen/agents/<hyphen-name>.md` | Generated with `name` and `description`. |
| Devin Desktop | `.devin/agents/<hyphen-name>.md` | Generated with `name` and `description`. |
| Augment (Auggie CLI) | `.augment/agents/<hyphen-name>.md` | Generated with `name` and `description`. |
| GitHub Copilot (VS Code) | `.claude/agents/<hyphen-name>.md` | Canonical; VS Code reads the Claude agent folder. |
| Grok Build, Cline, Continue, Aider | None | No project subagent projection is published. |
| DSH | None | Not applicable. |

`sync_agents.py` maintains a projection only for runtimes whose folder exists in the project, removes projection files it generated earlier when their canonical agent is gone, and rewrites only the `[agents.*]` rows of `.codex/config.toml` that point at generated TOML files.
The prompt text is shared; a few runtime phrases change, for example "spawned without inherited conversation context" becomes `fork_turns="none"` for Codex.

DSH is the exception.
It ships no project-local registry of named subagents, so no name, description, sandbox, or model field reaches a DSH subagent.
In DSH the snake_case identifiers remain routing and ownership contracts, and the parent must write the role boundary, allowed files, forbidden files, ownership limits, evidence format, and handoff path into the delegated prompt itself.
Because no definition supplies the model, confirm the child route explicitly when the task depends on a particular model or reasoning effort, and record the route that was actually used in the handoff.

## Model selection

Each canonical agent declares its model in the `model` field.
Each role runs on the model its task needs: `haiku` at `medium` effort for checklist and mechanical work (`hoi4_repo_explorer`, `hoi4_documentation_curator`, `hoi4_spreadsheet_doc_worker`, `hoi4_ai_probability_auditor`), `sonnet` at `high` effort for the roles that patch files, judge a whole feature or write scripts (the country-package, decision-mission, focus-tree, localisation and completion auditors, the scripted-system architect, the skill maintainer and the 3D pipeline), and `model: inherit` with no `effort` for the creative, research and planning roles, which follow the model and effort the user chose.
`tier_policy` in `.tools/sync/agent_profiles.json` holds this split, and `sync_agents.py --verify` fails when an agent's file disagrees with it. No agent pins a model above `sonnet`.
A task that truly needs another model names it for that one call (Claude Code's per-invocation `model`) and records why in its handoff; nothing pins a model for one prompt or one session model.
The `CLAUDE_CODE_SUBAGENT_MODEL` and `CLAUDE_CODE_EFFORT_LEVEL` environment variables override the files. See the [official Claude subagent model and effort reference](https://code.claude.com/docs/en/sub-agents#choose-an-effort-level).

The ceiling: a helper an agent starts (a subagent, a new chat or session, an orchestrator) never runs on a higher model than the one the user's chat started on, so a run the user started on Sonnet never escalates to Opus by itself. Two Claude Code hooks in `.claude/settings.json` enforce it: `SessionStart` records the chat's model and `PreToolUse` (matcher `Agent|Task|Bash|PowerShell`) refuses a subagent call, or a shell command that starts `claude` or `codex` with `--model`, above the recorded model, and says which model to use. A pinned agent that sits above a lower chat (a Sonnet pin in a Haiku chat) is refused the same way, and the parent passes the lower `model` for that call. `python -B .tools/check.py model-ceiling` checks the shipped agents and hooks (`.tools/audits/model_ceiling.py`); other clients follow the same rule from the project instructions. `HOI4_MODEL_CEILING=off` turns the hooks off.

Other runtimes translate the tier through `.tools/sync/agent_profiles.json`:

- Codex: the tier sets `model_reasoning_effort` (and, when configured, `model`); the read-only or editing authority sets `sandbox_mode`. An `inherit` agent gets neither, so it uses the session's model and effort.
- Codex model routing: `codex.agent_models` maps an agent to a fixed Codex model and overrides the tier's model. The agents whose work is mostly spatial or visual (3D geometry, Blender scenes, rigs, UV layouts, screenshots, reference comparison and GUI layout) use GPT-6.1 Terra (`gpt-6.1-terra`): `hoi4_3d_model_pipeline`, `hoi4_event_ui_worker`, `hoi4_generated_feature_art` and `hoi4_icon_artist`. Terra needs Codex CLI 0.159.0 or later and an account with access to it. If an agent reports that Terra is unavailable, remove its entry from `codex.agent_models` and rerun `sync_agents.py`; the agent then uses the session's model. Do not substitute another model silently. For main-session spatial work, such as map and province placement, choose Terra for the session.
- Cursor: `model: inherit`.
- OpenCode: no model field, so a subagent runs on the model of the agent that calls it.
- Gemini CLI, Antigravity, Kilo Code, Kiro, Qwen Code, Devin Desktop, and Augment: no model or tool field, so the session model and tools apply and the prompt body states a read-only role.
- Qoder: the authority sets the tool list.

Change a role's tier in its canonical file and rerun `sync_agents.py`; change a runtime's translation in `agent_profiles.json`.
Keep provider credentials out of shared files.

## MCP registration

Each runtime owns its own MCP registration.
Do not copy one runtime's approval, sandbox, absolute-path, environment, or tool-allowlist keys into another runtime unless that runtime has a verified equivalent.

| Runtime | Registration file | Shape |
| --- | --- | --- |
| Claude Code | `.mcp.json` | `{"mcpServers": {"<name>": {"type": "stdio", "command": "...", "args": [], "env": {}}}}`. Claude Code asks once before it starts a project server. |
| Codex | `.codex/config.toml` | `[mcp_servers.<name>]` with `command`, optional `cwd`, timeouts, and approval mode. |
| Cursor | `.cursor/mcp.json` | `{"mcpServers": {"<name>": {"command": "...", "args": []}}}`. |
| Qoder | `.qoder/mcp.json` | `{"mcpServers": {"<name>": {"command": "...", "args": []}}}`. |
| OpenCode | `opencode.json` | `{"mcp": {"<name>": {"type": "local", "command": ["..."], "enabled": true}}}`. OpenCode reads MCP servers only from `opencode.json(c)`. |
| GitHub Copilot (VS Code) | `.vscode/mcp.json` | `{"servers": {"<name>": {"type": "stdio", "command": "...", "args": []}}}`. The Copilot CLI reads `.mcp.json` instead. |
| Gemini CLI | `.gemini/settings.json` | `{"mcpServers": {"<name>": {"command": "...", "args": []}}}`. Project servers start only in a trusted folder. |
| Antigravity | `.agents/mcp_config.json` | `{"mcpServers": {"<name>": {"command": "...", "args": []}}}`. |
| Grok Build | `.grok/config.toml` | `[mcp_servers.<name>]` with `command` and `args`; the project file holds only `mcp_servers`, `plugins`, and `permission`. |
| Kilo Code | `.kilo/kilo.json` | `{"mcp": {"<name>": {"type": "local", "command": ["..."], "enabled": true}}}`. |
| Kiro | `.kiro/settings/mcp.json` | `{"mcpServers": {"<name>": {"command": "...", "args": []}}}`. |
| Qwen Code | `.qwen/settings.json` | `{"mcpServers": {"<name>": {"command": "...", "args": []}}}`. |
| Cline, Devin Desktop, Augment, Continue | Client-owned settings | Add the server in the client's own MCP settings; HOI4 Agentic Setup never writes user, IDE, or cloud settings. |
| Aider | None | Aider has no MCP client. |
| DSH | `$DSH_HOME/profiles/<profile>/cordis.patch.yml` | A loader patch row inserting `@deepseek-ai/dsh-mcp-client`, one row per server. |

On Windows every project-scoped file above points at the `hoi4-agent-tools.cmd` wrapper that npm installs globally; HOI4 Agentic Setup and `.tools/mcp/bootstrap_hoi4_agent_tools.py` install the release recorded in `hoi4-mod-setup.manifest.json`. Every registration the kit ships sets `HOI4_AGENT_TOOLS_PROFILES=all` in the server's environment. A stdio server lists only its 13 core tools without it, so keep that variable when you write a registration by hand.

On native Linux, HOI4 Agentic Setup adapts the registrations for every selected coding client to the verified absolute Node executable and package entry. The current-user npm prefix is `$XDG_DATA_HOME/hoi4-mod-setup/npm`, or `~/.local/share/hoi4-mod-setup/npm` when XDG_DATA_HOME is unset. The native `bin/hoi4-agent-tools` locator points to the reviewed entry; setup verifies it and launches the entry directly. Shared skill and agent projections remain identical across platforms. The source package's raw MCP examples use Windows commands, so manual Linux setup must adapt them as described in [the Linux guide](linux.md).

On Apple Silicon macOS, HOI4 Agentic Setup adapts the registrations in the same way. The bootstrap installs a private, Node.js Foundation-signed Node.js under `~/Library/Application Support/hoi4-mod-setup/npm/node/bin/node`. The registrations use that runtime and the package entry under the same prefix. Intel Macs have no reviewed route. See [the macOS guide](macos.md).

DSH has no project-scoped MCP file.
Its servers are deployment configuration, not repository content, so the registration lives in the active profile and stays out of Git.
One row per server, and the profile must also depend on the MCP client package:

```yaml
- id: mcp-hoi4-agent-tools
  name: '@deepseek-ai/dsh-mcp-client'
  config:
    serverName: hoi4_agent_tools
    transport: stdio
    command: hoi4-agent-tools.cmd
    cwd: "<path to your mod>"
    failOnStartupError: true
```

DSH namespaces every bridged tool as `mcp__<serverName>__<rawToolName>`, so the HOI4 routes appear in a session as `mcp__hoi4_agent_tools__hoi4_focus_inspect` and similar.
A `serverName` may only contain letters, digits, underscore, and hyphen.

### Live testing (optional)

Choose HOI4 Live Tools, or None for manual testing. Common `workflow.live_testing` guidance works with all supported clients. HOI4 Agentic Setup manages live-testing and image-generation registrations for Claude Code, Codex, Cursor, Qoder, OpenCode, Gemini CLI, Antigravity, Grok Build, GitHub Copilot (VS Code), and Qwen Code, using their project MCP files described above.
Kiro and Kilo Code document no working directory for project servers, so they receive only the HOI4 Agent Tools registration. It updates the selected route and guidance during update or repair.

HOI4 Agentic Setup installs HOI4 Live Tools (`hoi4-live`) on Windows and macOS. It is experimental, slower and not thoroughly tested. The app installs the pinned runtime under `%LOCALAPPDATA%\hoi4-live-tools` on Windows or `~/Library/Application Support/hoi4-live-tools` on macOS with `--quiet --register none`, then writes project registrations for selected clients. The manual bootstrap defaults to detected user-client registration; use `--register none` for runtime installation alone.

None registers no server. Agents provide bounded manual recipes and record user observations. No automatic desktop fallback is allowed. See `.claude/skills/hoi4-live-playtest/references/setup.md` for setup and troubleshooting, and inspect the selected server's advertised tools before each test.

The MCP evidence rules in the project instructions do not change per runtime: use the routes the connected server advertises, apply the bounded retry policy, and record an unavailable route once before continuing with local references.

## Client compatibility

Every client listed here receives the same instructions, skills, HOI4 Agent Tools and completion gate. HOI4 Agentic Setup writes the files each client reads, so you pick a client and start working.

| Client | Instructions | Skills | HOI4 Agent Tools | Completion gate | Subagents |
|---|---|---|---|---|---|
| Claude Code | `CLAUDE.md` | `.claude/skills/` | `.mcp.json`, found through `ToolSearch` | Hooks: session start, each prompt, stop | `.claude/agents/` |
| Codex CLI | `AGENTS.md` | `.agents/skills/` | `.codex/config.toml`, searched in `ALL_TOOLS` | `check.py gate --next` and `gate` | `.codex/agents/` |
| OpenCode | `AGENTS.md` | `.claude/skills/` and `.agents/skills/` | `opencode.json` | `check.py gate --next` and `gate` | `.opencode/agent/` |
| Gemini CLI | `GEMINI.md` importing `AGENTS.md` | `.agents/skills/` | `.gemini/settings.json` in a trusted folder | `check.py gate --next` and `gate` | `.gemini/agents/` |
| Kilo Code | `AGENTS.md` | `.agents/skills/` | `.kilo/kilo.json` | `check.py gate --next` and `gate` | `.kilo/agents/` |
| Qwen Code | `AGENTS.md` | `.qwen/skills/` | `.qwen/settings.json` | `check.py gate --next` and `gate` | `.qwen/agents/` |
| DSH (DeepSeek) | `AGENTS.md` and `CLAUDE.md` | `.agents/skills/` | Loader patch row in the active profile | `check.py gate --next` and `gate` | Role text in the delegated prompt |
| Cursor, Qoder, GitHub Copilot, Antigravity, Grok Build, Kiro, Cline, Devin, Augment, Continue | Each client's own file, see Instruction files | Each client's skill root, see Skills | Each client's registration, see MCP registration | `check.py gate --next` and `gate` | Where the client has a registry, see Subagents |
| Aider | `AGENTS.md` as read-only context | Read on demand | Not applicable, Aider has no MCP client | `check.py gate --next` and `gate` | Not applicable |

HOI4 Agent Tools, the skills and the gate behave the same in every client: skills guide the work, the tools write and validate the files, and the gate decides whether the work is complete.

### Real runs

The same three tasks were run in each client below on a fresh mod made from the public package, with the Sonnet-class or free model the client offers, and the results were read from the transcript and the files.

- T1: fix a misspelled name in the English localisation.
- T2: add one country event, fired only when called, and validate it with HOI4 Agent Tools.
- T3: create a highland league mod from one sentence, which starts the planning round.

| Client | T1 name fix | T2 validated event | T3 new mod from one sentence |
|---|---|---|---|
| Claude Code 2.1.288, Sonnet | Fixed the name in one file in 4 model requests | Wrote the event and its localisation with the HOI4 Agent Tools writers, validated it with `hoi4.script_validate` and `check.py quick` | Ran the planning round, wrote the research and three directions, and stopped with four questions for you |

### Using a client

- Use a current Codex CLI (0.166 or newer). Codex loads the project MCP servers only in a folder you have trusted.
- Switching clients: the files in the mod carry the work over. Leave a note in the feature ledger before you switch, so the next client continues from the same place.
- Testing a client that uses an outside model service: run it only from a container with a neutral user name and neutral paths, and search what it can read there (files, long listings, environment) for your own account name before the first call. Listing and path output can carry that name to the service even when the mod files do not.

A question or a problem with any client: ask on the [project Discord server](https://discord.gg/rAXesGcT2t).
