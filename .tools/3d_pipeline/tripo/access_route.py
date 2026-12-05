"""Which way this user reaches Tripo, and what to set up when none is ready.

    py -3.13 -B .tools/3d_pipeline/tripo/access_route.py              plain report
    py -3.13 -B .tools/3d_pipeline/tripo/access_route.py --json       for the agent
    py -3.13 -B .tools/3d_pipeline/tripo/access_route.py --probe-api  also check the key against Tripo's free balance endpoint

Four routes reach Tripo. The user picks one, and the agent uses the first that is ready unless the user names another:

- `mcp`: Tripo Studio MCP, Tripo's own hosted MCP server, connected in the user's coding client with the user's own Tripo sign-in
  (OAuth in the browser, no key). It needs no browser automation and is the first choice when connected. This script cannot see a
  client's live connections: the agent looks for the `tripo_get_model_task` tool in its own tool list, makes one free read-only call
  (`tripo_list_model_tasks`), and passes the answer as `--mcp connected` or `--mcp missing` (or HOI4_TRIPO_MCP). Without it the script
  only reports which client configuration files name the server's address, read-only.
- `chrome`: the agent drives the Tripo website in the user's own Chrome through the Claude in Chrome extension, under the
  user's own sign-in. This script can only see whether Chrome is installed. The agent checks that the extension is
  connected with its own browser tools before the first Tripo step.
- `by_hand`: the user clicks through the Tripo website with the card the kit writes, and the agent guides each step. It needs
  only a browser and a Tripo account, so it is always available.
- `api`: Tripo's API with the user's own key in `TRIPO_API_KEY` (Tripo's API platform bills separately from the website).
  The key is found and, with `--probe-api`, checked for free. The client is `tripo/tripo_api.py`. It is NOT RECOMMENDED
  (the API costs more credits than the website) and untested against the live API, so it is offered beside the other two
  but never picked on its own: the user names it with HOI4_TRIPO_ROUTE=api.

Meshy is a fully supported provider for every kind of model. Tripo is recommended: better, more reliable results, tested more. Nothing here spends credits. The key is never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib import tripo_mcp  # noqa: E402

TRIPO_KEY_ENV = "TRIPO_API_KEY"
TRIPO_BALANCE_URL = "https://api.tripo3d.ai/v2/openapi/user/balance"
API_CLIENT_AVAILABLE = True  # tripo/tripo_api.py
SETUP_PAGE = "docs/3d-setup.md#reaching-tripo"


def chrome_executable() -> Optional[Path]:
    """Google Chrome on this machine, or None."""
    candidates: List[Path] = []
    if os.name == "nt":
        for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(variable, "").strip()
            if base:
                candidates.append(Path(base) / "Google/Chrome/Application/chrome.exe")
    elif sys.platform == "darwin":
        candidates += [Path("/Applications/Google Chrome.app"), Path.home() / "Applications/Google Chrome.app"]
    else:
        for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
            located = shutil.which(name)
            if located:
                candidates.append(Path(located))
    return next((path for path in candidates if path.exists()), None)


def probe_api_key(key: str, timeout: int = 20) -> Dict[str, Any]:
    """Ask Tripo's free balance endpoint whether the key works. Returns {"ok": bool, "detail": str}, never the key."""
    request = urllib.request.Request(
        TRIPO_BALANCE_URL, headers={"Authorization": f"Bearer {key}", "User-Agent": "hoi4-3d-model-pipeline"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read(64 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return {"ok": False, "detail": f"Tripo refused the key (HTTP {exc.code})"}
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {"ok": False, "detail": f"Tripo could not be reached ({type(exc).__name__})"}
    data = payload.get("data") if isinstance(payload, dict) else None
    if payload.get("code") == 0 and isinstance(data, dict) and "balance" in data:
        return {"ok": True, "detail": f"key works, API balance {data['balance']} credits"}
    return {"ok": False, "detail": "Tripo answered without a balance"}


def mcp_route(state: Optional[str], configured: List[str]) -> Dict[str, Any]:
    """The MCP route from the agent's own check (`connected`, `missing` or None) and the configured clients."""

    config = tripo_mcp.load()
    url = config["server"]["url"]
    lines = tripo_mcp.setup_lines(config)
    setup = (
        f"Connect Tripo Studio MCP ({url}) in your coding client, then sign in to Tripo in the browser page it opens and press Allow "
        "access. Claude Code: " + " then ".join(lines["claude_code"]["setup"]) + ". Codex: " + " then ".join(lines["codex"]["setup"])
        + ". Other clients and the full steps: " + SETUP_PAGE + ". No Tripo account yet: the invite link in docs/3d-resources.md#tripo-sign-up."
    )
    where = f" (named in the configuration of {', '.join(configured)})" if configured else ""
    if state == "connected":
        return {"ready": True, "detail": f"Tripo Studio MCP is connected{where}: the agent's free read-only call answered", "setup": setup}
    if state == "missing":
        return {"ready": False, "detail": f"Tripo Studio MCP is not connected in this client{where}", "setup": setup}
    return {
        "ready": False,
        "needs_agent_check": True,
        "detail": f"not checked{where}: the agent looks for the tripo_get_model_task tool, calls tripo_list_model_tasks once (free), "
        "then runs this again with --mcp connected or --mcp missing",
        "setup": setup,
    }


def detect(probe_api: bool = False, environ: Optional[Dict[str, str]] = None, mcp: Optional[str] = None,
           configured: Optional[List[str]] = None) -> Dict[str, Any]:
    environ = dict(os.environ if environ is None else environ)
    routes: Dict[str, Dict[str, Any]] = {}
    state = mcp if mcp in ("connected", "missing") else tripo_mcp.environment_choice(environ)
    routes["mcp"] = mcp_route(state, tripo_mcp.configured_clients() if configured is None else configured)

    key = environ.get(TRIPO_KEY_ENV, "").strip()
    if not key:
        routes["api"] = {
            "ready": False,
            "detail": f"no {TRIPO_KEY_ENV} set",
            "setup": f"Optional, not recommended (costs more than the website). Create a key on Tripo's API platform (platform.tripo3d.ai, billed separately from the website) and set {TRIPO_KEY_ENV}.",
        }
    else:
        probe = probe_api_key(key) if probe_api else {"ok": None, "detail": "key found (not checked, use --probe-api)"}
        routes["api"] = {
            "ready": False if not API_CLIENT_AVAILABLE else probe["ok"] is not False,
            "detail": probe["detail"] + ". Not recommended: the API costs more credits than the website, and the client is untested against the live API",
            "setup": "Run it with tripo/tripo_api.py after the user agrees to a credit cap. Set HOI4_TRIPO_ROUTE=api to choose it.",
        }
    del key

    chrome = chrome_executable()
    routes["chrome"] = {
        "ready": chrome is not None,
        "needs_agent_check": True,
        "detail": f"Chrome app found at {chrome}. The Claude in Chrome extension is not checked here: the agent checks it is connected before the first Tripo step"
        if chrome
        else "Google Chrome is not installed",
        "setup": "Install Google Chrome and the Claude in Chrome extension, sign in to studio.tripo3d.ai in that Chrome, and in Chrome's "
        "settings turn off 'Ask where to save each file before downloading'.",
    }
    routes["by_hand"] = {
        "ready": True,
        "detail": "always available: you click through studio.tripo3d.ai with the kit's card, and the agent guides each step",
        "setup": "Make a Tripo account at studio.tripo3d.ai (the invite link in docs/3d-resources.md#tripo-sign-up gives sign-up benefits) and sign in in any browser.",
    }
    # The MCP route is first: Tripo's own interface for agents, no browser to drive. The API route is last: it is never picked unless
    # the user names it, because of its cost.
    order = [name for name in ("mcp", "chrome", "by_hand", "api") if routes[name]["ready"]]
    preferred = environ.get("HOI4_TRIPO_ROUTE", "").strip()
    warnings = []
    if preferred and preferred not in routes:
        warnings.append(f"HOI4_TRIPO_ROUTE={preferred} is not a route. Use mcp, chrome, by_hand or api.")
    elif preferred and not routes[preferred]["ready"]:
        warnings.append(f"HOI4_TRIPO_ROUTE={preferred} is not ready, so the first ready route is used.")
    if routes["mcp"].get("needs_agent_check"):
        warnings.append("The MCP route is not checked yet: the agent checks its own tools first (see the mcp line).")
    if probe_api and not environ.get(TRIPO_KEY_ENV, "").strip():
        warnings.append(f"--probe-api: there is no {TRIPO_KEY_ENV} to check.")
    chosen = preferred if preferred in routes and routes[preferred]["ready"] else order[0]
    return {
        "warnings": warnings,
        "chosen": chosen,
        "preferred": preferred or None,
        "routes": routes,
        "meshy": "a fully supported provider for every kind of model; Tripo is recommended for better, more reliable results",
        "setup_page": SETUP_PAGE,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--probe-api", action="store_true", help="check TRIPO_API_KEY against Tripo's free balance endpoint")
    parser.add_argument("--mcp", choices=("connected", "missing"), help="the agent's own check of the Tripo Studio MCP tools")
    args = parser.parse_args(argv)
    result = detect(probe_api=args.probe_api, mcp=args.mcp)
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print("Ways this computer can reach Tripo (READY = usable now, NOT SET UP = see its set-up line):")
    for name, route in result["routes"].items():
        mark = "READY" if route["ready"] else "NOT SET UP"
        print(f"{mark:10}  {name}: {route['detail']}")
        if not route["ready"] and route.get("setup"):
            print(f"            set up: {route['setup']}")
    for warning in result["warnings"]:
        print(f"WARNING: {warning}")
    print(f"Route used: {result['chosen']} (set HOI4_TRIPO_ROUTE to mcp, chrome, by_hand or api to choose).")
    print(f"Meshy: {result['meshy']}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
