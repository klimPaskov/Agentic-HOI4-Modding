"""Put the clips of a Tripo Studio MCP export in place, as the website's "Animation in Place" switch does. No Blender.

    py -3.13 -B .tools/3d_pipeline/tripo/mcp_in_place.py <job folder>/inbox/<unit>__rigged.glb [--keep "<first words>" ...]

Why: the website's export dialog has an "Animation in Place" switch and the route needs it on (lib/glb_root.py says what a travelling
clip breaks). The MCP's `tripo_export_model` has no such option: in the live test (December 2026) the orc's walk travelled 1.46 m and
measured 2.85 hip heights sideways and forward, and even its slash 0.22, where the website's in-place clips measure 0.001 to 0.048.

What it does: in every clip, each joint of the hips chain (lib/glb_root._hips_chain: the hips and any joint above them that carries
root motion) keeps only the up-and-down part of its translation, measured along the hips' rest direction as `glb_root.root_travel`
measures. The sideways and forward part goes back to the rest pose. Rotations, every other joint and every other byte are kept. The
file first goes through `tripo/mcp_fetch.py`, which decodes Meshopt and quantization, because this tool edits plain float keys.

The travelling original is kept beside the target as `<name>.travelling.glb`: `tripo/lunge_clip.py` takes it as its travelling file
when an attack needs its lunge step back. `--keep` leaves a clip as it is (matched by its first words, as the intake matches clips).
Exit codes: 0 done (or nothing to do), 2 bad input.
"""

from __future__ import annotations

import argparse
import json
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


def _glb(doc: dict, blob: bytes) -> bytes:
    payload = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    payload += b" " * (-len(payload) % 4)
    blob += b"\x00" * (-len(blob) % 4)
    body = struct.pack("<II", len(payload), 0x4E4F534A) + payload + struct.pack("<II", len(blob), 0x004E4942) + blob
    return struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body


def _rest_axis(doc: dict, chain: Sequence[int]) -> Dict[int, np.ndarray]:
    """{chain node: the hips' rest direction (unit) in that node's parent space}."""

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
    return out


def _keys(doc: dict, accessor_index: int) -> tuple:
    accessor = doc["accessors"][accessor_index]
    if accessor.get("componentType") != FLOAT or accessor.get("type") != "VEC3" or accessor.get("sparse"):
        raise ValueError("a hips translation track is not plain float VEC3: run tripo/mcp_fetch.py on the file first")
    view = doc["bufferViews"][accessor["bufferView"]]
    stride = view.get("byteStride") or 12
    start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    return start, stride, accessor["count"]


def in_place(path: Path, out: Path, keep: Optional[List[str]] = None) -> Dict[str, tuple]:
    """Write `out` with every clip but the kept ones in place. Returns {clip: (travel before, travel after)}."""

    doc, blob = glb_root._read(path)
    data = bytearray(blob)
    chain = glb_root._hips_chain(doc, path)
    axes = _rest_axis(doc, chain)
    keep = [k for k in (keep or []) if k]
    done = set()
    for animation in doc.get("animations", []):
        name = animation.get("name", "")
        if keep and any(name.startswith(k) or k.startswith(name.strip()) for k in keep):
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
            rest = np.asarray(doc["nodes"][node].get("translation", [0.0, 0.0, 0.0]), float)
            axis = axes[node]
            for k in range(count):
                at = start + k * stride
                value = np.asarray(struct.unpack_from("<3f", data, at), float) - rest
                struct.pack_into("<3f", data, at, *(rest + (value @ axis) * axis))
    before = glb_root.root_travel(path)
    out.write_bytes(_glb(doc, bytes(data)))
    after = glb_root.root_travel(out)
    return {clip: (before.get(clip, 0.0), after.get(clip, 0.0)) for clip in before}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("glb", type=Path, help="the rigged GLB from the MCP export, after tripo/mcp_fetch.py")
    parser.add_argument("--keep", action="append", default=[], help="first words of a clip to leave travelling (repeatable)")
    args = parser.parse_args(argv)
    if not args.glb.is_file():
        print(f"{args.glb} does not exist", file=sys.stderr)
        return 2
    travelling = args.glb.with_name(args.glb.stem + ".travelling.glb")
    try:
        if not travelling.exists():
            shutil.copy2(args.glb, travelling)
        result = in_place(travelling, args.glb, args.keep)
    except ValueError as problem:
        print(f"{args.glb.name}: {problem}", file=sys.stderr)
        return 2
    for clip, (before, after) in result.items():
        print(f"{clip[:60]:60s} {before:6.3f} -> {after:6.3f} hip heights")
    print(f"saved {args.glb}, the travelling original kept as {travelling.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
