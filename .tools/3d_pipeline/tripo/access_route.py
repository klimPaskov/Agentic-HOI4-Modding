"""Which way this user reaches Tripo, and what to set up when none is ready.

    py -3.13 -B .tools/3d_pipeline/tripo/access_route.py              plain report
    py -3.13 -B .tools/3d_pipeline/tripo/access_route.py --json       for the agent
    py -3.13 -B .tools/3d_pipeline/tripo/access_route.py --probe-api  also check the key against Tripo's free balance endpoint

Three routes reach Tripo. The user picks one, and the agent uses the first that is ready unless the user names another:

- `chrome`: the agent drives the Tripo website in the user's own Chrome through the Claude in Chrome extension, under the
  user's own sign-in. This script can only see whether Chrome is installed. The agent checks that the extension is
  connected with its own browser tools before the first Tripo step.
- `by_hand`: the user clicks through the Tripo website with the card the kit writes, and the agent guides each step. It needs
  only a browser and a Tripo account, so it is always available.
- `api`: Tripo's API with the user's own key in `TRIPO_API_KEY` (Tripo's API platform bills separately from the website).
  The key is found and, with `--probe-api`, checked for free. The kit has no Tripo API client yet, so this route is reported
  as found but not usable, and the agent falls back to `chrome` or `by_hand`.

Meshy is still a supported provider for old Meshy jobs, but it is not recommended: the kit's checks and presets are tuned on
Tripo models. Nothing here spends credits. The key is never printed.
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

TRIPO_KEY_ENV = "TRIPO_API_KEY"
TRIPO_BALANCE_URL = "https://api.tripo3d.ai/v2/openapi/user/balance"
API_CLIENT_AVAILABLE = False  # set when the kit ships a reviewed Tripo API client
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
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https URL
            payload = json.loads(response.read(64 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return {"ok": False, "detail": f"Tripo refused the key (HTTP {exc.code})"}
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {"ok": False, "detail": f"Tripo could not be reached ({type(exc).__name__})"}
    data = payload.get("data") if isinstance(payload, dict) else None
    if payload.get("code") == 0 and isinstance(data, dict) and "balance" in data:
        return {"ok": True, "detail": f"key works, API balance {data['balance']} credits"}
    return {"ok": False, "detail": "Tripo answered without a balance"}


def detect(probe_api: bool = False, environ: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    environ = dict(os.environ if environ is None else environ)
    routes: Dict[str, Dict[str, Any]] = {}

    key = environ.get(TRIPO_KEY_ENV, "").strip()
    if not key:
        routes["api"] = {
            "ready": False,
            "detail": f"no {TRIPO_KEY_ENV} set",
            "setup": f"Optional. Create a key on Tripo's API platform (platform.tripo3d.ai, billed separately from the website) and set {TRIPO_KEY_ENV}.",
        }
    else:
        probe = probe_api_key(key) if probe_api else {"ok": None, "detail": "key found (not checked, use --probe-api)"}
        routes["api"] = {
            "ready": False if not API_CLIENT_AVAILABLE else probe["ok"] is not False,
            "detail": probe["detail"] + ("" if API_CLIENT_AVAILABLE else ". The kit has no Tripo API client yet, so this route cannot run models"),
            "setup": "Use the chrome or by_hand route meanwhile. The key stays unused." if not API_CLIENT_AVAILABLE else "",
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
        "setup": "Make a Tripo account at studio.tripo3d.ai and sign in in any browser.",
    }
    order = [name for name in ("api", "chrome", "by_hand") if routes[name]["ready"]]
    preferred = environ.get("HOI4_TRIPO_ROUTE", "").strip()
    warnings = []
    if preferred and preferred not in routes:
        warnings.append(f"HOI4_TRIPO_ROUTE={preferred} is not a route. Use api, chrome or by_hand.")
    elif preferred and not routes[preferred]["ready"]:
        warnings.append(f"HOI4_TRIPO_ROUTE={preferred} is not ready, so the first ready route is used.")
    if probe_api and not environ.get(TRIPO_KEY_ENV, "").strip():
        warnings.append(f"--probe-api: there is no {TRIPO_KEY_ENV} to check.")
    chosen = preferred if preferred in routes and routes[preferred]["ready"] else order[0]
    return {
        "warnings": warnings,
        "chosen": chosen,
        "preferred": preferred or None,
        "routes": routes,
        "meshy": "supported for old Meshy jobs, not recommended: the checks and presets are tuned on Tripo models",
        "setup_page": SETUP_PAGE,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--probe-api", action="store_true", help="check TRIPO_API_KEY against Tripo's free balance endpoint")
    args = parser.parse_args(argv)
    result = detect(probe_api=args.probe_api)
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
    print(f"Route used: {result['chosen']} (set HOI4_TRIPO_ROUTE to api, chrome or by_hand to choose).")
    print(f"Meshy: {result['meshy']}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
