"""The shared Tripo Agentic Canvas links of the 3D presets: look one up, or list them all.

    py -3.13 -B .tools/3d_pipeline/tripo/canvas_links.py                 every preset, its Canvas workflow and its link
    py -3.13 -B .tools/3d_pipeline/tripo/canvas_links.py armed_humanoid  one preset
    py -3.13 -B .tools/3d_pipeline/tripo/canvas_links.py --json          for the agent

Agents: run this and give the user the link when the user wants the Canvas path or asks where to find a workflow. A user opens the
link, signs in to Tripo, clones the project into their own account, and replaces the input picture. When a preset has no link yet the
tool says so and points at the node-by-node steps in docs/3d-canvas.md, which build the same workflow by hand.

A link is stored in `config/tripo_canvas_workflows.json`: `workflows.<name>.link` for every preset that uses that workflow, or
`links.<preset>` for one preset alone. A shared project holds only node settings and placeholders, never a private drawing (D-126).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT))

from lib import tripo_presets

GUIDE = "docs/3d-canvas.md"
ALLOWED_HOSTS = ("https://studio.tripo3d.ai/", "https://www.tripo3d.ai/")  # referral-ok: host prefixes, not a link


def lookup(config: Path = tripo_presets.CONFIG) -> List[Dict[str, Any]]:
    """One row per preset: its Canvas workflow, its link (or None) and what to do when there is none."""
    presets = tripo_presets.load(config / tripo_presets.PRESETS.name)
    workflows = json.loads((config / tripo_presets.WORKFLOWS.name).read_text(encoding="utf-8"))
    rows: List[Dict[str, Any]] = []
    for name in tripo_presets.names(presets):
        preset = tripo_presets.get(name, presets)
        key = preset["canvas"]
        flow = workflows["workflows"].get(key, {})
        link = (workflows.get("links") or {}).get(name) or flow.get("link")
        rows.append(
            {
                "preset": name,
                "workflow": flow.get("title", key),
                "link": link,
                "how": "Open the link, clone the project into your Tripo account, replace the Upload node's picture."
                if link
                else f"No shared link yet: build the workflow node by node from {GUIDE} (the card does the same steps on the page).",
            }
        )
    return rows


def check_links(rows: List[Dict[str, Any]]) -> List[str]:
    """Problems in the stored links: a link must be an https Tripo page."""
    return [f"{row['preset']}: {row['link']!r} is not a Tripo page" for row in rows if row["link"] and not str(row["link"]).startswith(ALLOWED_HOSTS)]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("preset", nargs="?", help="one preset name; omit to list all")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    rows = lookup()
    if args.preset:
        rows = [row for row in rows if row["preset"] == args.preset]
        if not rows:
            print(f"Unknown preset {args.preset!r}.", file=sys.stderr)
            return 2
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    for row in rows:
        print(f"{row['preset']}: {row['workflow']}: {row['link'] or 'no shared link yet'}")
        if args.preset:
            print(f"  {row['how']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
