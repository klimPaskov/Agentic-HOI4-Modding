#!/usr/bin/env python3
"""Recompute the Meshy runtime pin from a real install of the committed lock.

Run after changing `.tools/3d_pipeline/meshy_runtime/package-lock.json`, then put the printed values into
`bootstrap_3d_workflow.py` (MESHY_RUNTIME_LOCK_SHA256, MESHY_RUNTIME_TREE_SHA256, MESHY_RUNTIME_FILE_COUNT)
and HOI4 Agentic Setup's `src-tauri/src/meshy.rs`. Run it under npm 10 and npm 11 or newer (--npm) and expect the
same two values. It installs into a temporary folder and removes it.
"""

from __future__ import annotations

import argparse
import importlib.util
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PIPELINE = Path(__file__).resolve().parents[1] / ".tools" / "3d_pipeline"


def load_bootstrap():
    spec = importlib.util.spec_from_file_location("meshy_pin_bootstrap", PIPELINE / "bootstrap_3d_workflow.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--npm", default=shutil.which("npm.cmd") or shutil.which("npm"), help="the npm to install with")
    parser.add_argument("--source", type=Path, default=PIPELINE / "meshy_runtime", help="folder with package.json and package-lock.json")
    args = parser.parse_args()
    if not args.npm:
        parser.error("npm was not found. Pass --npm.")
    bootstrap = load_bootstrap()
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        for name in ("package.json", "package-lock.json"):
            shutil.copy2(args.source / name, root / name)
        subprocess.run(
            [args.npm, "ci", "--prefix", str(root), "--ignore-scripts", "--no-audit", "--no-fund"], check=True, stdout=sys.stderr
        )
        digest, count = bootstrap.mesh_y_tree_identity(root / "node_modules")
        print(f'MESHY_RUNTIME_LOCK_SHA256 = "{bootstrap.sha256_path(root / "package-lock.json").lower()}"')
        print(f'MESHY_RUNTIME_TREE_SHA256 = "{digest}"')
        print(f"MESHY_RUNTIME_FILE_COUNT = {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
