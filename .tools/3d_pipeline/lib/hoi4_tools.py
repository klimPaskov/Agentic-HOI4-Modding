"""Use HOI4 Blender Tools for file I/O and Blender. Support kit installs made before the add-on."""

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


def worker():
    """The same lossless tree adapter in Python and Blender, including in headless jobs."""
    name = package()
    return importlib.import_module(name + ".worker") if name else None


def blender():
    """Return file operations directly, without opening panels or changing user preferences."""
    name = package()
    if name:
        print(f"Using HOI4 Blender Tools ({name})", flush=True)
        return importlib.import_module(name + ".blender_export")
    import addon_utils
    for item in addon_utils.modules():
        if item.__name__.rsplit(".", 1)[-1] == "io_pdx_mesh":
            addon_utils.enable(item.__name__, default_set=False)
            print("Using the installed io_pdx_mesh compatibility path", flush=True)
            return importlib.import_module(item.__name__ + ".pdx_blender.blender_import_export")
    raise SystemExit(f"Install HOI4 Blender Tools or set {SETTING} to its extracted folder, then repeat the command.")


def shader(material):
    return material.get("hoi4_shader") or material.get("shader", "")


def import_clip(backend, path, rig):
    """Pin the target explicitly when a rider and horse share bone names."""
    if package():
        # Review commands ask for source sample numbers. Key one scene frame
        # per sample even on a factory scene that defaults to 24 frames/s.
        import bpy
        rate = float(worker().read(path).child("info").properties["fps"][0])
        if not 0 < rate <= 32767:
            raise ValueError(f"{path}: invalid clip rate {rate}")
        settings = bpy.context.scene.render
        settings.fps = max(1, round(rate))
        settings.fps_base = settings.fps / rate
        return backend.import_animfile(str(path), frame_start=1, target=rig)
    return backend.import_animfile(str(path), frame_start=1)


def export_clip(backend, path, rig, first, last, fps):
    options = dict(frame_start=first, frame_end=last, uniform_scale=True)
    if package():
        options.update(target=rig, fps=fps)
    return backend.export_animfile(str(path), **options)
