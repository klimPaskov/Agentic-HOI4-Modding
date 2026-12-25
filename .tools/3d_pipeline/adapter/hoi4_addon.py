"""Resolve the same headless add-on in the adapter and the command-line tools."""

from __future__ import annotations

import importlib
import os
import sys
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path

PACKAGE = "hoi4_blender_tools"
SETTING = "HOI4_BLENDER_TOOLS"


@lru_cache(maxsize=1)
def _package(folder: str):
    """Import the nominated checkout first, then a Python package or a Blender extension."""
    if folder:
        root = Path(folder).expanduser().resolve()
        source = root if root.name == PACKAGE and (root / "__init__.py").is_file() else root / PACKAGE
        if not (source / "worker.py").is_file() or not (source / "__init__.py").is_file():
            raise ValueError(f"{SETTING} must point to an extracted HOI4 Blender Tools folder containing {PACKAGE}/worker.py")
        sys.path.insert(0, str(source.parent))
        try:
            package = importlib.import_module(PACKAGE)
        finally:
            sys.path.pop(0)
        if Path(package.__file__).resolve().parent != source:
            raise ValueError(f"A different {PACKAGE} is already loaded. Restart Python or Blender with {SETTING} set.")
        return PACKAGE
    if find_spec(PACKAGE) is not None:
        return PACKAGE
    if "bpy" in sys.modules:
        import addon_utils
        for item in addon_utils.modules():
            if item.__name__.rsplit(".", 1)[-1] == PACKAGE:
                return item.__name__
    return None


def package():
    return _package(os.environ.get(SETTING, ""))
