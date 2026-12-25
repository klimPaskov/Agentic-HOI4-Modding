"""Canonical live-testing component declarations (HOI4 Live Tools and the provider-neutral workflow)."""
from __future__ import annotations
import sys
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coding_environment_data import MCP_ROUTE_CLIENTS  # noqa: E402

ALL_CLIENTS = list(MCP_ROUTE_CLIENTS)
# Never "linux" here: every HOI4 Agentic Setup takes the newest kit, and up to 1.0.4 it would offer the tools on Linux and then refuse
# the plan. Newer versions read LINUX_CAPABILITY on the installer component instead.
LIVE_TOOLS_PLATFORMS = ("windows", "macos")
LINUX_CAPABILITY = "linux x64"
MACOS_NETWORK_ACCESS = ("Required to download the pinned HOI4 Live Tools release archive from https://github.com (checked "
    "against the pinned SHA-256 and size) and its Python dependencies (numpy, Pillow, opencv-python-headless and the "
    "PyObjC frameworks Cocoa, Quartz, ApplicationServices, ScreenCaptureKit and Vision) from https://pypi.org.")

def build_live_testing_components(components):
    by_id={c["id"]:deepcopy(c) for c in components}
    live=by_id["workflow.live_tools"]
    common=deepcopy(live)
    common.update(id="workflow.live_testing", display_name="Live testing guidance", description="Provider-neutral live playtest workflow and common references.", platforms=["windows", "macos", "linux"], dependencies=["core.skills"], validation=[], capabilities=["provider-neutral live testing"], notes=[], conflicts=["existing live-playtest skill with the same path"])
    common.pop("required_tools", None)
    common["source"]["include"]=["hoi4-live-playtest/**"]
    common["source"]["exclude"]=["**/.DS_Store", "hoi4-live-playtest/references/hoi4-live-tools.md"]
    live["description"]="Install the experimental HOI4 Live Tools runtime on Windows or macOS; project client registrations are managed by HOI4 Agentic Setup."
    live["platforms"]=list(LIVE_TOOLS_PLATFORMS)
    live["dependencies"]=["workflow.live_testing", "mcp.hoi4_live.bootstrap"]
    live["source"]["include"]=["hoi4-live-playtest/references/hoi4-live-tools.md"]
    live["notes"]=["Windows and macOS. Experimental, slower and not thoroughly tested."]
    parameters=live["validation"][0]["parameters"]
    parameters["arguments"]=["--quiet", "--register", "none"]
    parameters["expected_writes"]=["%LOCALAPPDATA%/hoi4-live-tools/**"]
    parameters["platform_pins"]={"macos":{
        "expected_writes":["~/Library/Application Support/hoi4-live-tools/**"],
        "network_access":MACOS_NETWORK_ACCESS}}
    parameters["rollback_boundary"]="Managed project registrations roll back transactionally. The per-user runtime and Python environment are external state; the bootstrap does not register global clients with --register none."
    script=by_id["mcp.hoi4_live.bootstrap"]
    script["platforms"]=list(LIVE_TOOLS_PLATFORMS)
    script["capabilities"]=[*(c for c in script["capabilities"] if c != LINUX_CAPABILITY), LINUX_CAPABILITY]
    skills=[]
    for client in ("codex", "grok", "kiro", "qwen"):
        skill=by_id[f"runtime.{client}.live_tools_skill"]
        skill["platforms"]=list(LIVE_TOOLS_PLATFORMS)
        skill["dependencies"]=[f"runtime.{client}.skills", "workflow.live_tools"]
        skills.append(skill)
    return [common, live, script, *skills]
