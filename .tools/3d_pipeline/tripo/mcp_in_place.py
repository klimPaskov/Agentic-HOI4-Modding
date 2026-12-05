"""Make a rigged Tripo Studio MCP export match the website's: facing +Z, with its clips in place. No Blender.

    py -3.13 -B .tools/3d_pipeline/tripo/mcp_in_place.py <job folder>/inbox/<unit>__rigged.glb [--death "<first words>" ...] [--keep "<first words>" ...]

Why: the website's export dialog has an "Animation in Place" switch and the route needs it on (lib/glb_root.py says what a travelling
clip breaks). The MCP's `tripo_export_model` has no such option: in the live test (December 2026) the orc's walk travelled 1.46 m and
measured 2.85 hip heights sideways and forward, where the website's in-place clips measure 0.001 to 0.048.

What it does: a clip the intake would accept is left as it is (its travel within `glb_root.MAX_ROOT_TRAVEL_SHARE`, or for a clip
named with `--death` within `glb_root.DEATH_TRAVEL_LIMIT`, because a body that falls moves its hips). In every other clip, each joint of the hips chain (lib/glb_root._hips_chain: the hips and any joint above them that carries
root motion) keeps its up-and-down translation, measured along the hips' rest direction as `glb_root.root_travel` measures. Of the
sideways and forward part only the drift goes: the straight line from the first key to the last is subtracted, so the clip ends where it
starts and its hip sway and surge stay. On the live orc the walk went from 2.85 to 0.076 hip heights. When what stays still spans more
than 90 % of the clip's travel limit (the slash, 0.22 with no drift at all), it is scaled down to that, keeping its shape. Rotations,
every other joint and every other byte are kept. The website's switch strips the sway as well (its in-place walk measures 0.001), so this
keeps more of the motion than the website does. The file first goes through `tripo/mcp_fetch.py`, which decodes Meshopt and
quantization, because this tool edits plain float keys.

Facing: the website's export faces +Z, and the kit expects that. The MCP's export of the same kind of unit faced +X in the live test
(the orc's toes pointed along +X). The tool reads the facing from the rest pose's feet to toes and turns the scene's root nodes about
the up axis in whole quarter turns until it faces +Z. Clips and skins are not touched.

The travelling original (turned to face +Z) is kept beside the target as `<name>.travelling.glb`: `tripo/lunge_clip.py` takes it as its travelling file
when an attack needs its lunge step back. `--keep` leaves a clip as it is (matched by its first words, as the intake matches clips).
Exit codes: 0 done (or nothing to do), 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import struct
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT))

from lib import glb_root  # noqa: E402

FLOAT = 5126
# What stays of a clip after its drift is taken out is capped at this share of the intake's travel limit (lib/glb_root.py).
CAP_SHARE = 0.9


def _glb(doc: dict, blob: bytes) -> bytes:
    payload = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    payload += b" " * (-len(payload) % 4)
    blob += b"\x00" * (-len(blob) % 4)
    body = struct.pack("<II", len(payload), 0x4E4F534A) + payload + struct.pack("<II", len(blob), 0x004E4942) + blob
    return struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body


def steady(times: np.ndarray, across: np.ndarray, cap: float) -> np.ndarray:
    """The sideways and forward offsets with the clip's drift taken out: the straight line from the first key to the last is
    subtracted, so the clip ends where it starts (a walk loops) and its sway and surge stay. When what stays still spans more than
    `cap`, it is scaled down about the first key to span `cap`, keeping its shape."""

    if len(times) < 2 or times[-1] <= times[0]:
        return across
    share = ((times - times[0]) / (times[-1] - times[0]))[:, None]
    left = across - share * (across[-1] - across[0])
    span = float(np.ptp(left, axis=0).max())
    if span > cap > 0:
        left = left[0] + (left - left[0]) * (cap / span)
    return left


def _rest_axis(doc: dict, chain: Sequence[int]) -> tuple:
    """({chain node: the hips' rest direction (unit) in that node's parent space}, the hips' rest distance from the chain's parent)."""

    composite = np.eye(4)
    for node in chain:
        composite = composite @ glb_root._trs(doc["nodes"][node])
    rest = composite[:3, 3]
    length = float(np.linalg.norm(rest))
    if length < 1e-9:
        raise ValueError("the hips rest at their parent's origin, so there is no up direction to keep")
    axis = rest / length
    out: Dict[int, np.ndarray] = {}
    above = np.eye(3)
    for node in chain:
        local = np.linalg.solve(above, axis)
        out[node] = local / max(float(np.linalg.norm(local)), 1e-12)
        above = above @ glb_root._trs(doc["nodes"][node])[:3, :3]
    return out, length


def _keys(doc: dict, accessor_index: int) -> tuple:
    accessor = doc["accessors"][accessor_index]
    if accessor.get("componentType") != FLOAT or accessor.get("type") != "VEC3" or accessor.get("sparse"):
        raise ValueError("a hips translation track is not plain float VEC3: run tripo/mcp_fetch.py on the file first")
    view = doc["bufferViews"][accessor["bufferView"]]
    stride = view.get("byteStride") or 12
    start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    return start, stride, accessor["count"]


def in_place(path: Path, out: Path, keep: Optional[List[str]] = None, deaths: Optional[List[str]] = None) -> Dict[str, tuple]:
    """Write `out` with every clip the intake would refuse put in place, except the kept ones. Returns {clip: (travel before, after)}."""

    before = glb_root.root_travel(path)
    deaths = [d for d in (deaths or []) if d]
    death = lambda name: bool(deaths) and glb_root._named(name, deaths)  # noqa: E731
    limit = lambda name: glb_root.DEATH_TRAVEL_LIMIT if death(name) else glb_root.MAX_ROOT_TRAVEL_SHARE  # noqa: E731
    doc, blob = glb_root._read(path)
    data = bytearray(blob)
    chain = glb_root._hips_chain(doc, path)
    axes, scale = _rest_axis(doc, chain)
    keep = [k for k in (keep or []) if k]
    done = set()
    for animation in doc.get("animations", []):
        name = animation.get("name", "")
        if keep and glb_root._named(name, keep):
            continue
        if before.get(name, 0.0) <= limit(name):
            continue
        for channel in animation.get("channels", []):
            target = channel.get("target", {})
            node = target.get("node")
            if node not in axes or target.get("path") != "translation":
                continue
            output = animation["samplers"][channel["sampler"]]["output"]
            if output in done:
                continue
            done.add(output)
            start, stride, count = _keys(doc, output)
            times = np.asarray(glb_root._accessor(doc, blob, animation["samplers"][channel["sampler"]]["input"]), float)
            rest = np.asarray(doc["nodes"][node].get("translation", [0.0, 0.0, 0.0]), float)
            axis = axes[node]
            at = [start + k * stride for k in range(count)]
            values = np.array([struct.unpack_from("<3f", data, a) for a in at], float) - rest
            up = values @ axis
            across = values - np.outer(up, axis)
            new_across = steady(times, across, scale * limit(name) * CAP_SHARE)
            for a, u, c in zip(at, up, new_across):
                struct.pack_into("<3f", data, a, *(rest + u * axis + c))
    out.write_bytes(_glb(doc, bytes(data)))
    after = glb_root.root_travel(out)
    return {clip: (before.get(clip, 0.0), after.get(clip, 0.0)) for clip in before}


def _world(nodes: list, parent: Dict[int, int], index: int) -> np.ndarray:
    m = glb_root._trs(nodes[index])
    while index in parent:
        index = parent[index]
        m = glb_root._trs(nodes[index]) @ m
    return m


def facing(doc: dict) -> np.ndarray:
    """The unit's rest facing on the ground (x, z), from each foot joint to its toe joint (lib/tripo_rig names)."""

    from lib import tripo_rig

    nodes = doc.get("nodes", [])
    names = [node.get("name", "") for node in nodes]
    rig = tripo_rig.RigNames(names)
    parent = {child: i for i, node in enumerate(nodes) for child in node.get("children", [])}
    total = np.zeros(2)
    for side in ("Left", "Right"):
        foot, toe = rig.actual(f"{side}Foot"), rig.actual(f"{side}ToeBase")
        if foot is None or toe is None:
            raise ValueError(f"the rig has no {side.lower()} foot and toe joints to read its facing from")
        step = _world(nodes, parent, names.index(toe))[:3, 3] - _world(nodes, parent, names.index(foot))[:3, 3]
        total += step[[0, 2]] / max(float(np.linalg.norm(step[[0, 2]])), 1e-12)
    if float(np.linalg.norm(total)) < 1e-6:
        raise ValueError("the feet point in opposite directions, so the rig's facing cannot be read")
    return total / float(np.linalg.norm(total))


def face_front(path: Path, out: Path) -> float:
    """Write `out` turned about the up axis, in whole quarter turns, so the unit faces +Z as the website's export does. Returns the
    degrees turned (0 when it already faced +Z). Only the scene's root nodes change, so every clip and skin is kept as it is."""

    doc, blob = glb_root._read(path)
    x, z = facing(doc)
    turn = -round(math.degrees(math.atan2(x, z)) / 90.0) * 90.0
    if turn % 360 == 0:
        out.write_bytes(path.read_bytes())
        return 0.0
    half = math.radians(turn) / 2
    q = np.array([0.0, math.sin(half), 0.0, math.cos(half)])
    rotation = glb_root._trs({"rotation": list(q)})[:3, :3]
    for index in doc["scenes"][doc.get("scene", 0)]["nodes"]:
        node = doc["nodes"][index]
        if "matrix" in node:
            raise ValueError("a root node carries a matrix, not a translation and rotation")
        x1, y1, z1, w1 = node.get("rotation", [0.0, 0.0, 0.0, 1.0])
        x0, y0, z0, w0 = q
        node["rotation"] = [w0 * x1 + x0 * w1 + y0 * z1 - z0 * y1, w0 * y1 - x0 * z1 + y0 * w1 + z0 * x1,
                            w0 * z1 + x0 * y1 - y0 * x1 + z0 * w1, w0 * w1 - x0 * x1 - y0 * y1 - z0 * z1]
        if "translation" in node:
            node["translation"] = list(rotation @ np.asarray(node["translation"], float))
    out.write_bytes(_glb(doc, blob))
    return turn


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("glb", type=Path, help="the rigged GLB from the MCP export, after tripo/mcp_fetch.py")
    parser.add_argument("--death", action="append", default=[],
                        help="first words of the death clip, judged against the wider death limit (repeatable)")
    parser.add_argument("--keep", action="append", default=[], help="first words of a clip to leave travelling (repeatable)")
    args = parser.parse_args(argv)
    if not args.glb.is_file():
        print(f"{args.glb} does not exist", file=sys.stderr)
        return 2
    travelling = args.glb.with_name(args.glb.stem + ".travelling.glb")
    try:
        if not travelling.exists():
            turned = face_front(args.glb, travelling)
            print(f"turned {turned:+.0f} degrees about the up axis to face +Z" if turned else "already faces +Z")
        result = in_place(travelling, args.glb, args.keep, args.death)
    except ValueError as problem:
        print(f"{args.glb.name}: {problem}", file=sys.stderr)
        return 2
    for clip, (before, after) in result.items():
        print(f"{clip[:60]:60s} {before:6.3f} -> {after:6.3f} hip heights")
    print(f"saved {args.glb}, the travelling original kept as {travelling.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
