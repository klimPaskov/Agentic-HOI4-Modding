#!/usr/bin/env python3
"""Contract checks for provider-neutral runtime projections and templates."""

import importlib.util
import json
import re
import subprocess
import sys
from dataclasses import replace
from unittest.mock import patch
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10 and older
    tomllib = None


ROOT = Path(__file__).resolve().parents[1]
SYNC = ROOT / ".tools" / "sync"
# The source package keeps Claude Code and Codex at the root and every other client here.
CLIENTS = ROOT / ".tools" / "clients"

# Each role runs on the model its task needs (D-170); no role pins a model above sonnet, the rest follow the session.
EXPECTED_TIERS = {
    "hoi4-ai-probability-auditor": "haiku",
    "hoi4-documentation-curator": "haiku",
    "hoi4-repo-explorer": "haiku",
    "hoi4-spreadsheet-doc-worker": "haiku",
    "hoi4-3d-model-pipeline": "sonnet",
    "hoi4-country-package-auditor": "sonnet",
    "hoi4-decision-mission-auditor": "sonnet",
    "hoi4-feature-completion-auditor": "sonnet",
    "hoi4-focus-tree-auditor": "sonnet",
    "hoi4-localisation-auditor": "sonnet",
    "hoi4-scripted-system-architect": "sonnet",
    "hoi4-skill-maintainer": "sonnet",
}
READ_ONLY = {
    "hoi4-repo-explorer",
    "hoi4-feature-completion-auditor",
    "hoi4-ai-probability-auditor",
    "hoi4-improvement-loop-planner",
}


def load_module():
    sys.path.insert(0, str(SYNC))
    spec = importlib.util.spec_from_file_location("agent_sync_common", SYNC / "agent_sync_common.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


COMPONENT_MARKER = re.compile(r"(?m)^[ \t]*<!-- HOI4_MOD_SETUP:COMPONENT:([a-z0-9][a-z0-9._-]{0,127}):(START|END) -->[ \t]*\n?")
PAIRED_MARKERS = (
    ("Super Events", "<!-- HOI4_MOD_SETUP_SUPER_EVENTS_START -->", "<!-- HOI4_MOD_SETUP_SUPER_EVENTS_END -->"),
    ("portrait", "<!-- HOI4_MOD_SETUP_PORTRAITS_START -->", "<!-- HOI4_MOD_SETUP_PORTRAITS_END -->"),
    ("image provider", "<!-- HOI4_MOD_SETUP:IMAGE_GENERATION_PROVIDER:START -->", "<!-- HOI4_MOD_SETUP:IMAGE_GENERATION_PROVIDER:END -->"),
    ("live testing provider", "<!-- HOI4_MOD_SETUP:LIVE_TESTING_PROVIDER:START -->", "<!-- HOI4_MOD_SETUP:LIVE_TESTING_PROVIDER:END -->"),
)


def setup_marker_problems(name, text):
    """Mirror what HOI4 Agentic Setup does with the optional-block markers of each file it installs (adapt.rs).

    Setup reads every file on its own. An unbalanced component block, or a Super Events or portrait marker whose end
    is missing or comes first, fails the whole install with "a source file has an unterminated optional block".
    Moving text between files, as when a skill is split into references, must keep each pair inside one file.
    """
    problems = []
    text = text.replace("\r\n", "\n")
    open_block = None
    for match in COMPONENT_MARKER.finditer(text):
        component, kind = match.group(1), match.group(2)
        if kind == "START" and open_block is None:
            open_block = component
        elif kind == "END" and open_block == component:
            open_block = None
        else:
            problems.append(f"{name}: unbalanced component block for {component}")
            open_block = None
    if open_block:
        problems.append(f"{name}: unterminated component block for {open_block}")
    for label, start, end in PAIRED_MARKERS:
        starts, ends = text.count(start), text.count(end)
        if starts != ends or starts > 1 or (starts and text.index(start) > text.index(end)):
            problems.append(f"{name}: {label} markers need one start before one end, found {starts} start and {ends} end")
    return problems


def hard_wraps(text):
    """Report markdown lines that continue one prose sentence on the next line."""
    in_fence = False
    previous = ""
    previous_hard_break = False
    findings = []
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            previous = ""
            previous_hard_break = False
            continue
        if in_fence:
            previous = ""
            previous_hard_break = False
            continue
        if previous and stripped and not previous_hard_break:
            ends_sentence = previous.endswith((".", ":", ";", "!", "?", "|", "-->"))
            starts_new_block = stripped[0] in "#-*+>0123456789|<"
            if not ends_sentence and not starts_new_block:
                findings.append(f"line {number}: {stripped[:70]}")
        previous = stripped
        previous_hard_break = line.endswith("  ") and not line.endswith("   ")
    return findings


def run_tool(name, *args):
    return subprocess.run([sys.executable, "-B", str(SYNC / name), *args], cwd=ROOT, capture_output=True, text=True)


def check_projections(module, agents, profiles, runtime_keys):
    """Each runtime's committed projection is in sync and carries its runtime's wording and settings."""
    for runtime_key in runtime_keys:
        assert module.synchronize([runtime_key], check=True) == 0, runtime_key
        outputs = module.expected_outputs(runtime_key, agents, profiles)
        for agent in agents:
            if runtime_key == "codex":
                path = ROOT / ".codex" / "agents" / f"{agent.snake_name}.toml"
                content = outputs[path]
                assert 'fork_turns="none"' in content and "fork_context=false" in content, agent.name
                assert "CLAUDE.md" not in content, agent.name
                if tomllib is not None:
                    data = tomllib.loads(content)
                    assert data["name"] == agent.snake_name
                    assert data["sandbox_mode"] == ("read-only" if agent.read_only else "workspace-write")
                    assert data.get("model_reasoning_effort") == profiles["codex"]["tiers"][agent.model].get("model_reasoning_effort")
                    if agent.model == "inherit" and agent.name not in profiles["codex"].get("agent_models", {}):
                        assert "model" not in data, agent.name
            elif runtime_key == "claude":
                continue
            else:
                content = outputs[module.RUNTIMES[runtime_key].agent_dir / f"{agent.name}.md"]
                assert agent.description in content
                assert "by .tools/sync/sync_agents.py" in content
                assert "image-generation MCP workflow" not in content
                frontmatter = content.split("\n---\n", 1)[0].splitlines()
                if runtime_key in module.NAMED_MARKDOWN_RUNTIMES:
                    assert f"name: {agent.name}" in frontmatter, (runtime_key, agent.name)
                    assert not any(line.startswith(("model:", "tools:")) for line in frontmatter), runtime_key
                if runtime_key == "kilo":
                    assert "mode: subagent" in frontmatter, agent.name


def main():
    module = load_module()
    agents = module.load_agents()
    names = {agent.name for agent in agents}
    # The agent count comes from the folder: adding a haiku agent that can edit needs no script change.
    assert agents and names == {path.stem for path in (ROOT / ".claude" / "agents").glob("*.md")}, names
    for agent in agents:
        assert agent.model == EXPECTED_TIERS.get(agent.name, "inherit"), (agent.name, agent.model)
        assert agent.effort == {"inherit": "", "sonnet": "high", "haiku": "medium"}[agent.model], agent.name
        assert agent.read_only == (agent.name in READ_ONLY), agent.name
        for forbidden in ("fork_turns", "fork_context", "$imagegen", "ImageGen", "AGENTS.md", ".codex/agents/*.toml"):
            assert forbidden not in agent.body, (agent.name, forbidden)
        assert "native ImageGen" not in agent.body, agent.name
    assert not any("state_ledger" in agent.name for agent in agents)

    provider_markers = (
        "<!-- HOI4_MOD_SETUP:IMAGE_GENERATION_PROVIDER:START -->",
        "<!-- HOI4_MOD_SETUP:IMAGE_GENERATION_PROVIDER:END -->",
    )
    provider_sources = [
        ROOT / "CLAUDE_template.md",
        ROOT / ".claude" / "skills" / "hoi4-feature-assets" / "SKILL.md",
        ROOT / ".claude" / "skills" / "hoi4-feature-assets" / "references" / "asset-source-rules.md",
        ROOT / ".claude" / "agents" / "hoi4-generated-feature-art.md",
        ROOT / ".claude" / "agents" / "hoi4-icon-artist.md",
        ROOT / ".claude" / "agents" / "hoi4-portrait-creator.md",
        ROOT / ".claude" / "agents" / "hoi4-3d-model-pipeline.md",
    ]
    for source in provider_sources:
        body = source.read_text(encoding="utf-8")
        assert all(marker in body for marker in provider_markers), source
        assert "image-generation MCP workflow" not in body, source

    profiles = module.load_profiles()
    projected = ["codex", "cursor", "qoder", "opencode", "gemini", "antigravity", "kilo", "kiro", "qwen", "devin", "augment"]
    assert sorted(module.RUNTIMES) == sorted(projected + ["claude"])
    at_root = ["codex", "claude"]
    assert module.verify(at_root) == 0
    altered = [replace(agents[0], model="sonnet" if agents[0].model != "sonnet" else "haiku"), *agents[1:]]
    with patch.object(module, "load_agents", return_value=altered):
        assert module.verify(["claude"]) == 1, "role tier drift must fail verification"
    altered = [replace(agents[0], effort="low"), *agents[1:]]
    with patch.object(module, "load_agents", return_value=altered):
        assert module.verify(["claude"]) == 1, "role effort drift must fail verification"
    check_projections(module, agents, profiles, at_root)
    module.use_into(CLIENTS)
    in_clients = [key for key in projected if key not in at_root]
    assert sorted(module.RUNTIMES) == sorted(in_clients)
    assert module.verify(in_clients) == 0
    check_projections(module, agents, profiles, in_clients)
    # OpenCode names models as provider/model: "model: inherit" resolves to a provider that does not exist.
    for path in sorted((CLIENTS / ".opencode" / "agent").glob("*.md")):
        frontmatter = path.read_text(encoding="utf-8").split("\n---", 1)[0]
        assert "\nmodel:" not in frontmatter, path.name
    if tomllib is not None:
        config = tomllib.loads((ROOT / ".codex" / "config.toml").read_text(encoding="utf-8"))
        registered = {name for name in config["agents"] if isinstance(config["agents"][name], dict)}
        assert registered == {name.replace("-", "_") for name in names}, registered ^ {name.replace("-", "_") for name in names}

    for tool in ("sync_instructions.py", "check_guidance_size.py"):
        result = run_tool(tool, "--check") if tool.startswith("sync") else run_tool(tool)
        assert result.returncode == 0, (tool, result.stdout, result.stderr)
    result = run_tool("sync_skills.py", "--check")
    assert result.returncode == 0, result.stdout
    result = run_tool("generators.py", "--check")
    assert result.returncode == 0, result.stdout + result.stderr

    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    mcp = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))
    assert settings["$schema"] == "https://json.schemastore.org/claude-code-settings.json"
    # The shipped Claude Code settings regenerate projections after an edit and refuse edits to generated files.
    hooks = [hook["command"] for group in settings["hooks"]["PostToolUse"] for hook in group["hooks"]]
    assert any(".tools/py.sh" in command and ".tools/sync/generators.py\" --hook" in command for command in hooks), hooks
    # The completion gate runs at every stop, session start and user message; without docs/mod/ledger.json it does nothing.
    for event, mode in (("Stop", "stop"), ("SessionStart", "session-start"), ("UserPromptSubmit", "prompt")):
        commands = [hook["command"] for group in settings["hooks"][event] for hook in group["hooks"]]
        assert any(".tools/check.py\" gate --hook " + mode in command for command in commands), (event, commands)
    # A helper never starts on a higher model than the user's chat (D-170): one hook records the chat's model, one refuses a higher start.
    for event, mode in (("SessionStart", "session-start"), ("PreToolUse", "pre-tool")):
        commands = [hook["command"] for group in settings["hooks"][event] for hook in group["hooks"]]
        assert any(".tools/check.py\" model-ceiling --hook " + mode in command for command in commands), (event, commands)
    assert settings["hooks"]["PreToolUse"][0]["matcher"] == "Agent|Task|Bash"
    for denied in ("Edit(/AGENTS.md)", "Edit(/.agents/skills/**)", "Edit(/.codex/agents/**)", "Edit(/.claude/agent-map.md)"):
        assert denied in settings["permissions"]["deny"], denied
    assert mcp["mcpServers"]["hoi4_agent_tools"]["command"] == "hoi4-agent-tools.cmd"
    for runtime in ("cursor", "qoder", "opencode"):
        runtime_settings = json.loads((CLIENTS / f".{runtime}" / "settings.json").read_text(encoding="utf-8"))
        assert runtime_settings["agents"]["source"] == ".claude/agents"

    template = (ROOT / "CLAUDE_template.md").read_text(encoding="utf-8")
    # The template keeps the rules every task needs and the Setup placeholders. The full text of each section lives
    # in the hoi4-project-rules skill (maintainer decision R-1: a template of at most 4,000 tokens).
    rules_dir = ROOT / ".claude" / "skills" / "hoi4-project-rules" / "references"
    rules = {path.name: path.read_text(encoding="utf-8") for path in sorted(rules_dir.glob("*.md"))}
    assert len(rules) == 15, sorted(rules)
    for required in ("[MOD_NAME]", "[MOD_PREFIX]", "[HOI4_GAME_DIR]", "[STEAM_WORKSHOP_DIR]", "## Placeholder Guide", "## 0. Required Reading", "## 1. Coding Style", "## 5. Completion", "## 10. Git", "### Agent runtimes", "docs/runtimes.md", "sync_agents.py", "hoi4-project-rules"):
        assert required in template, required
    for name, required in (("agent-runtimes.md", "#### Claude Code runtime"), ("agent-runtimes.md", "#### DeepSeek Harness (DSH) runtime"), ("subagents.md", "| The session's model and effort (`inherit`) |")):
        assert required in rules[name], (name, required)
    # Every reference the template names exists, so no summary points at a missing file.
    for name in set(re.findall(r"`([a-z0-9-]+\.md)`", template)):
        assert name in rules, f"CLAUDE_template.md names {name}, which is not a hoi4-project-rules reference"
    for forbidden in ("ImageGen", "$imagegen", "Program Files (x86)/Steam/steamapps/common/Hearts of Iron IV/", "sync_claude_agents", "OneDrive", "klimp", "Chaos Redux", "chaosx"):
        assert forbidden not in template.replace("for example `C:/Program Files (x86)/Steam/steamapps/common/Hearts of Iron IV`", ""), forbidden
        for name, text in rules.items():
            assert forbidden not in text, (name, forbidden)
    for name, text in rules.items():
        assert not re.search(r"\[(?:MOD|HOI4|STEAM)_[A-Z_]+\]", text), f"{name} holds a Setup placeholder that is only filled in CLAUDE.md"
    markers = re.findall(r"<!-- HOI4_MOD_SETUP:COMPONENT:([a-z0-9._]+):(START|END) -->", template)
    stack = []
    for component, kind in markers:
        if kind == "START":
            assert not stack, f"nested component block {component}"
            stack.append(component)
        else:
            assert stack and stack.pop() == component, f"unbalanced component block {component}"
    assert not stack and markers, "component blocks must be balanced"
    # Setup processes the optional-block markers of each installed file separately, so every skill, reference,
    # agent and template file keeps its pairs balanced inside itself.
    shipped = [ROOT / "CLAUDE_template.md", ROOT / "AGENTS_template.md", *sorted((ROOT / ".claude" / "skills").rglob("*.md")), *sorted((ROOT / ".claude" / "agents").glob("*.md"))]
    marker_problems = [problem for path in shipped for problem in setup_marker_problems(path.relative_to(ROOT).as_posix(), path.read_text(encoding="utf-8"))]
    assert not marker_problems, marker_problems
    assert setup_marker_problems("fixture", "text\n<!-- HOI4_MOD_SETUP:COMPONENT:workflow.live_tools:START -->\nmore\n"), "an unterminated block must be reported"
    assert not setup_marker_problems("fixture", "<!-- HOI4_MOD_SETUP:COMPONENT:a.b:START -->\nx\n<!-- HOI4_MOD_SETUP:COMPONENT:a.b:END -->\n")
    agents_template = (ROOT / "AGENTS_template.md").read_text(encoding="utf-8")
    assert all(marker in agents_template for marker in provider_markers)
    assert "native ImageGen" not in agents_template

    runtimes_doc = (ROOT / "docs" / "runtimes.md").read_text(encoding="utf-8")
    assert "@path" in runtimes_doc and "mcp__" in runtimes_doc and "sync_skills.py" in runtimes_doc

    rule_files = [f".claude/skills/hoi4-project-rules/references/{name}" for name in rules]
    for path in ("CLAUDE_template.md", "AGENTS_template.md", "docs/runtimes.md", ".tools/sync/README.md", *rule_files):
        wraps = hard_wraps((ROOT / path).read_text(encoding="utf-8"))
        assert not wraps, f"{path} has mid-sentence hard wraps: {wraps[:3]}"

    print(f"Runtime synchronization contract passed for {len(agents)} canonical agents and {len(projected)} projected runtimes.")


if __name__ == "__main__":
    main()
