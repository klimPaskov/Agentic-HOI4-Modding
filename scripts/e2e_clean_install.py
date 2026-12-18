"""End-to-end check of a clean install, as a new user does it by hand.

Builds an empty mod in a scratch home, copies the kit in as `docs/manual-setup.md`
says, installs HOI4 Agent Tools with the kit's bootstrap, runs the Claude Code
hooks, then does a small mod task through the MCP server: a focus tree, an
event, their localisation, validation and a render. No model, account, API key
or game is needed.

    python3 -B scripts/e2e_clean_install.py               # Linux or macOS
    python3 -B scripts/e2e_clean_install.py --keep DIR    # keep the mod to inspect

Needs Python 3.10+, Git and Node.js 22.19+ (or 24) with npm. It downloads the
pinned npm toolchain and Agent Tools package. It refuses to run on Windows,
where the bootstrap can add Node.js to the user's PATH; use CI or WSL there.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from refresh_mcp_package_pin import ROUTE_CONTRACT  # noqa: E402

MOD_DESCRIPTOR = 'name="E2E Mod"\nversion="1.0"\nsupported_version="1.*"\n'
# docs/manual-setup.md, "Claude Code", steps 3 and 4.
COPIES = (".claude/skills", ".claude/agents", ".claude/settings.json", ".mcp.json", ".tools", "hoi4_wiki")


class Failed(Exception):
    pass


def step(text: str) -> None:
    print(f"== {text}", flush=True)


def run(command: list[str], cwd: Path, env: dict[str, str], accept=(0,), stdin: str = "") -> subprocess.CompletedProcess:
    completed = subprocess.run(command, cwd=cwd, env=env, input=stdin, capture_output=True, text=True, timeout=900)
    if completed.returncode not in accept:
        raise Failed(f"{' '.join(command)} exited {completed.returncode}:\n{completed.stdout[-3000:]}\n{completed.stderr[-3000:]}")
    return completed


def scratch_environment(home: Path) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key in ("PATH", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT")}
    env.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / ".config"),
        XDG_DATA_HOME=str(home / ".local/share"),
        XDG_STATE_HOME=str(home / ".local/state"),
        XDG_CACHE_HOME=str(home / ".cache"),
        PYTHONDONTWRITEBYTECODE="1",
    )
    return env


def new_mod(mod: Path, env: dict[str, str]) -> None:
    mod.mkdir(parents=True)
    (mod / "descriptor.mod").write_text(MOD_DESCRIPTOR, encoding="utf-8", newline="\n")
    for relative in COPIES:
        source, target = ROOT / relative, mod / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
        else:
            shutil.copy2(source, target)
    shutil.copy2(ROOT / "CLAUDE_template.md", mod / "CLAUDE.md")
    run(["git", "init", "-q"], mod, env)


def register_server(mod: Path, entry: Path) -> None:
    """docs/linux.md, "Manual client registration": native Node and the package entry, not the Windows .cmd."""
    path = mod / ".mcp.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    server = config["mcpServers"]["hoi4_agent_tools"]
    server["command"] = shutil.which("node")
    server["args"] = [str(entry)]
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8", newline="\n")


def run_hooks(mod: Path, env: dict[str, str]) -> None:
    settings = json.loads((mod / ".claude/settings.json").read_text(encoding="utf-8"))
    for event, groups in settings["hooks"].items():
        for group in groups:
            for hook in group["hooks"]:
                payload = {"hook_event_name": event, "tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": str(mod)}
                run(["sh", "-c", hook["command"]], mod, dict(env, CLAUDE_PROJECT_DIR=str(mod)), stdin=json.dumps(payload))
                print(f"   hook {event}: ok")


def learning_task(mod: Path, env: dict[str, str]) -> None:
    """Session one stores a typed commit rule, a preference and a corrected fact; session two starts with all three.
    A fresh install once refused every note (4 to 17 Dec 2026), and no check ran store-then-reuse."""
    hook_env = dict(env, CLAUDE_PROJECT_DIR=str(mod))
    typed = "Before every commit, run `sh .tools/py.sh .tools/check.py gate`."
    event = {"hook_event_name": "UserPromptSubmit", "prompt": typed, "cwd": str(mod)}
    run(["sh", ".tools/learn/hook.sh", "prompt", str(mod)], mod, hook_env, stdin=json.dumps(event))
    learn = [sys.executable, "-B", ".tools/learn/learn.py"]
    run(learn + ["note", "--scope", "user", "Keep event titles to five words or fewer."], mod, env)
    run(learn + ["note", "--scope", "project", "--origin", "user", "The capital of the E2E country is state 42."], mod, env)
    refused = run(learn + ["note", "--scope", "project", "--origin", "user", "The capital of the E2E country is state 64."], mod, env, accept=(1,))
    old = next((word for word in refused.stderr.split() if word.startswith("P-")), "").strip(".,`")
    if not old:
        raise Failed(f"a corrected fact was not matched to the old one:\n{refused.stderr[-1500:]}")
    run(learn + ["supersede", old, "The capital of the E2E country is state 64."], mod, env)
    start = {"hook_event_name": "SessionStart", "source": "startup", "cwd": str(mod)}
    digest = run(["sh", ".tools/py.sh", "-B", ".tools/check.py", "gate", "--hook", "session-start"], mod, hook_env,
        stdin=json.dumps(start)).stdout
    for wanted in ("check.py gate", "five words", "state 64"):
        if wanted not in digest:
            raise Failed(f"the next session does not start with the stored note ({wanted}):\n{digest[-2500:]}")
    if "state 42" in digest:
        raise Failed("the next session still starts with the corrected fact")
    print("   stored a typed rule, a preference and a corrected fact; the next session starts with all three")


class Server:
    """A minimal MCP stdio client: newline-delimited JSON-RPC, one request at a time."""

    def __init__(self, entry: Path, mod: Path, env: dict[str, str]):
        self.process = subprocess.Popen(
            ["node", str(entry)], cwd=mod, env=dict(env, HOI4_AGENT_TOOLS_PROFILES="all"),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        )
        self.next_id = 0
        self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "kit-e2e", "version": "1"}})
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def send(self, message: dict) -> None:
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def request(self, method: str, params: dict) -> dict:
        self.next_id += 1
        self.send({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params})
        while True:
            line = self.process.stdout.readline()
            if not line:
                raise Failed(f"HOI4 Agent Tools stopped during {method}")
            message = json.loads(line)
            if message.get("id") == self.next_id:
                if "error" in message:
                    raise Failed(f"{method}: {message['error']}")
                return message["result"]

    def call(self, name: str, arguments: dict) -> dict:
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        text = "\n".join(part.get("text", "") for part in result.get("content", []) if part.get("type") == "text")
        data = result.get("structuredContent") or {}
        # A guard refusal answers status "blocked" without marking the result an error.
        if result.get("isError") or data.get("status", "ok") not in ("ok", "partial"):
            raise Failed(f"{name} refused: {text[:3000]}")
        print(f"   {name}: {data.get('status', 'ok')}")
        return data

    def close(self) -> None:
        self.process.stdin.close()
        try:
            self.process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.process.kill()


def focus_example(package: Path) -> dict:
    """The first `focus_rewrite` example of the installed docs, so the docs are tested too."""
    text = (package / "docs/focus.md").read_text(encoding="utf-8")
    start = text.index("```json") + len("```json")
    example = json.loads(text[start:text.index("```", start)])
    # Without a game folder the vanilla icon sprites cannot be found.
    for focus in example["plan"]["focuses"]:
        focus["icons"] = []
    return example


def mod_task(server: Server, mod: Path, package: Path) -> None:
    listed = sorted(tool["name"] for tool in server.request("tools/list", {})["tools"])
    if listed != list(ROUTE_CONTRACT):
        raise Failed(f"tools/list differs from the pinned contract: missing {set(ROUTE_CONTRACT) - set(listed)}, extra {set(listed) - set(ROUTE_CONTRACT)}")
    print(f"   tools/list: {len(listed)} tools")
    server.call("hoi4.mod_health", {})

    example = focus_example(package)
    server.call("hoi4.focus_rewrite", example)
    server.call("hoi4.event_write", {
        "operation": "add", "id": "e2e.1", "createNamespace": True, "createFile": True, "file": "events/e2e_events.txt",
        "body": "title = e2e.1.t\ndesc = e2e.1.d\nis_triggered_only = yes\noption = {\n\tname = e2e.1.a\n\tadd_political_power = 25\n}",
        "apply": True,
    })
    server.call("hoi4.localisation_write", {
        "mode": "add", "apply": True,
        "entries": [
            {"key": "e2e.1.t", "text": "A Small Test"},
            {"key": "e2e.1.d", "text": "This event checks the install."},
            {"key": "e2e.1.a", "text": "Good."},
        ],
    })
    for relative in ("events/e2e_events.txt", example["relativePath"]):
        if not (mod / relative).is_file():
            raise Failed(f"{relative} was not written")
    server.call("hoi4.script_validate", {"path": "events/e2e_events.txt"})
    server.call("hoi4.focus_render", {"relativePath": example["relativePath"], "treeId": example["treeId"], "inline": False})
    server.call("hoi4.mod_index", {})


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--keep", type=Path, help="build in this empty folder and keep it")
    arguments = parser.parse_args()
    if os.name == "nt":
        print("Run on Linux or macOS (for example in WSL or CI); the Windows bootstrap can change the user's PATH.", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as temporary:
        work = (arguments.keep or Path(temporary)).resolve()
        home, mod = work / "home", work / "e2e_mod"
        home.mkdir(parents=True, exist_ok=True)
        env = scratch_environment(home)
        try:
            step("empty mod with the kit copied as the manual setup says")
            new_mod(mod, env)
            step("install HOI4 Agent Tools with the kit's bootstrap")
            run([sys.executable, "-I", ".tools/mcp/bootstrap_hoi4_agent_tools.py", "--quiet"], mod, env)
            package = home / ".local/share/hoi4-mod-setup/npm/lib/node_modules/hoi4-agent-tools"
            if sys.platform == "darwin":
                found = list(home.glob("Library/Application Support/**/node_modules/hoi4-agent-tools/dist/bin/stdio.js"))
                package = found[0].parents[2] if found else package
            register_server(mod, package / "dist/bin/stdio.js")
            step("finish the setup as the manual setup says (check.py setup)")
            # Exit 1 or 2 here means the doctor report is missing the game, which a clean machine does not have.
            finished = run([sys.executable, "-B", ".tools/check.py", "setup"], mod, env, accept=(0, 1, 2))
            print(finished.stdout.strip()[-2500:])
            current = run([sys.executable, "-B", ".tools/check.py", "full", "--only", "generators"], mod, env, accept=(0, 1, 2))
            if current.returncode != 0:
                raise Failed(f"generated files are out of date after the manual setup:\n{current.stdout[-2000:]}")
            step("Claude Code hooks")
            run_hooks(mod, env)
            step("learning: store in one session, start the next with it")
            learning_task(mod, env)
            step("a focus tree, an event and their text through the MCP server")
            server = Server(package / "dist/bin/stdio.js", mod, env)
            try:
                mod_task(server, mod, package)
            finally:
                server.close()
            step("the kit's own checks on the new files")
            # Exit 2 means a check needs the game, which a clean machine does not have.
            checked = run([sys.executable, "-B", ".tools/check.py", "quick", "--paths", "events/e2e_events.txt"], mod, env, accept=(0, 2))
            print(checked.stdout.strip()[-1500:])
            if "cannot start" in checked.stdout:
                raise Failed("the registered HOI4 Agent Tools server did not start for the kit's script check")
        except Failed as failure:
            print(f"FAILED: {failure}", file=sys.stderr)
            return 1
    print("PASS: clean install, mod task and checks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
