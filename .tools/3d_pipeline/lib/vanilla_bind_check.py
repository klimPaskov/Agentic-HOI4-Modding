"""Check an exported vanilla-rig body against the vanilla file it was bound to (the vanilla rig trial, D-329). No Blender.

The Blender step (`adapter/vanilla_rig_bind.py`) exports the new `.mesh` with vanilla's skeleton. This reads both files with
`pdx_deform.load_mesh` and says whether the skeleton is vanilla's (every bone, parent and inverse bind matrix, which is what keeps vanilla's
clips and attach nodes working), whether every vertex carries weight on at most four bones summing to one, and whether the weights sit on
bones vanilla has. `adapter/vanilla_rig.py` holds the skeleton comparison and is loaded by path, because the adapter folder is flat.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np

from . import pdx_deform

ADAPTER_RIG = Path(__file__).resolve().parents[1] / "adapter" / "vanilla_rig.py"
VERTEX_LIMIT = 65535  # a stream's vertex ceiling in the renderer


def rig_module():
    name = "vanilla_rig_adapter"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ADAPTER_RIG)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module  # a dataclass looks its module up here
        spec.loader.exec_module(module)
    return sys.modules[name]


def check_meshes(exported: pdx_deform.SkinnedMesh, vanilla: pdx_deform.SkinnedMesh) -> Dict[str, object]:
    """Problems found comparing an exported body with vanilla's mesh, and the numbers behind them."""

    problems: List[str] = list(rig_module().skeleton_unchanged(exported, vanilla))
    body = ~exported.collision if len(exported.collision) == len(exported.positions) else np.ones(len(exported.positions), dtype=bool)
    weights, joints = exported.weights[body], exported.joints[body]
    sums = weights.sum(axis=1)
    unweighted = int((sums < 0.999).sum())
    influences = int(((weights > 0).sum(axis=1)).max()) if len(weights) else 0
    if not exported.skinned or unweighted:
        problems.append(f"{unweighted} of {len(weights)} vertices carry no full skin weight")
    if influences > 4:
        problems.append(f"a vertex has {influences} influences, the renderer reads four")
    if len(weights) > VERTEX_LIMIT:
        problems.append(f"{len(weights)} vertices is over the stream limit {VERTEX_LIMIT}")
    used = {int(j) for j in np.unique(joints[weights > 0])}
    foreign = sorted(exported.bones[j] for j in used if exported.bones[j] not in vanilla.bones)
    if foreign:
        problems.append("weights sit on bones vanilla lacks: " + ", ".join(foreign))
    return {"problems": problems, "passed": not problems, "vertices": int(len(weights)), "unweighted": unweighted, "max_influences": influences,
            "bones_used": sorted(exported.bones[j] for j in used)}


def check_files(exported: Path, vanilla: Path) -> Dict[str, object]:
    return check_meshes(pdx_deform.load_mesh(Path(exported)), pdx_deform.load_mesh(Path(vanilla)))
