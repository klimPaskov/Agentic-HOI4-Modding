"""Make a Tripo export fit the kit's plain-model route for a mount: no rig, and the animal's axis along Y.

Two things in a website export stop the mount route (`unit_type` mount or `quadruped_beast`, found on a K1 lancer-on-horse run, 2026-12-09):

- **A rig that Tripo's own Auto Rig added.** The kit rigs a mount itself from the plain model, so the Tripo skeleton, its skin and its
  node tree are dropped. (A rigged export also carries a node matrix, which the kit's `read_glb` does not apply, so the file the
  checks measure and the file Blender imports would otherwise differ.)
- **A three-quarter yaw.** Smart Mesh keeps the picture's viewing angle, so the horse can stand 40 degrees off the axes. The
  landmark rules (`quadruped_layout`) need the animal's length along X or Y and raise "no ground contact for the front left leg".
  The feet's principal axis in plan is turned onto Y.

Everything is done on the file's own bytes: the position and normal arrays are rotated in place about the vertical axis (so the
textures, indices and sizes are untouched), the skin, the joint and weight arrays and the animations are removed, and the nodes
become one node per mesh.
"""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

JSON_CHUNK, BIN_CHUNK = 0x4E4F534A, 0x004E4942
YAW_TOLERANCE_DEGREES = 3.0  # a smaller yaw is left as it is


def split_glb(data: bytes) -> Tuple[Dict[str, Any], bytearray]:
    document, binary, offset = None, bytearray(), 12
    while offset < len(data):
        length, kind = struct.unpack_from("<II", data, offset)
        chunk = data[offset + 8 : offset + 8 + length]
        if kind == JSON_CHUNK:
            document = json.loads(chunk)
        elif kind == BIN_CHUNK:
            binary = bytearray(chunk)
        offset += 8 + length
    if document is None:
        raise ValueError("the GLB has no JSON chunk")
    return document, binary


def join_glb(document: Dict[str, Any], binary: bytes) -> bytes:
    text = json.dumps(document, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    binary = bytes(binary) + b"\0" * (-len(binary) % 4)
    total = 12 + 8 + len(text) + 8 + len(binary)
    return (
        struct.pack("<III", 0x46546C67, 2, total)
        + struct.pack("<II", len(text), JSON_CHUNK) + text
        + struct.pack("<II", len(binary), BIN_CHUNK) + binary
    )


def _view(document: Dict[str, Any], binary: bytearray, index: int) -> np.ndarray:
    """A writable float32 (count, 3) view of a tightly packed VEC3 accessor."""

    accessor = document["accessors"][index]
    if accessor["componentType"] != 5126 or accessor["type"] != "VEC3" or "sparse" in accessor:
        raise ValueError(f"accessor {index} is not a plain float VEC3")
    view = document["bufferViews"][accessor["bufferView"]]
    if view.get("byteStride", 12) != 12:
        raise ValueError(f"accessor {index} is interleaved (byteStride {view['byteStride']})")
    start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    return np.frombuffer(binary, np.float32, accessor["count"] * 3, start).reshape(-1, 3)


def _positions(document: Dict[str, Any], binary: bytearray) -> List[int]:
    found = []
    for mesh in document.get("meshes", []):
        for primitive in mesh["primitives"]:
            if primitive.get("mode", 4) == 4:
                found.append(primitive["attributes"]["POSITION"])
    return sorted(set(found))


def working_points(document: Dict[str, Any], binary: bytearray) -> Tuple[np.ndarray, np.ndarray]:
    """The model's points in the working frame (+Z up: x, -z, y) and its triangles, as `mount_size.read_glb` gives them."""

    points, triangles, base = [], [], 0
    for mesh in document["meshes"]:
        for primitive in mesh["primitives"]:
            if primitive.get("mode", 4) != 4:
                continue
            p = np.array(_view(document, binary, primitive["attributes"]["POSITION"]), dtype=float)
            item = document["accessors"][primitive["indices"]]
            view = document["bufferViews"][item["bufferView"]]
            dtype = {5125: np.uint32, 5123: np.uint16, 5121: np.uint8}[item["componentType"]]
            t = np.frombuffer(binary, dtype, item["count"], view.get("byteOffset", 0) + item.get("byteOffset", 0)).astype(np.int64).reshape(-1, 3)
            points.append(p)
            triangles.append(t + base)
            base += len(p)
    p = np.concatenate(points)
    return np.c_[p[:, 0], -p[:, 2], p[:, 1]], np.concatenate(triangles)


def feet_yaw_degrees(points: np.ndarray, triangles: np.ndarray, load: bool) -> float:
    """How far the animal's axis (the feet's principal axis in plan) stands from Y, in degrees in (-90, 90]: rotate by this angle counter-clockwise about +Z.

    The load (a rider and its lance on a mount) is left out of the feet, as `mount_size` does."""

    import sys

    adapter = Path(__file__).resolve().parents[1] / "adapter"
    if str(adapter) not in sys.path:
        sys.path.insert(0, str(adapter))
    import quadruped_layout as ql
    import quadruped_load as qload

    body = points[~qload.find_load(points, triangles).mask] if load else points
    feet, _dragged = ql.ground_contacts(body)
    if len(feet) != 4:
        raise ValueError(f"the model does not stand on four feet ({len(feet)} ground contacts), so its yaw cannot be measured")
    centres = np.array([foot[:, :2].mean(axis=0) for foot in feet])
    values, vectors = np.linalg.eigh(np.cov((centres - centres.mean(axis=0)).T))
    axis = vectors[:, 1]  # the long axis
    angle = math.degrees(math.atan2(axis[0], axis[1]))  # from +Y
    angle = (angle + 90.0) % 180.0 - 90.0
    return angle


def drop_degenerate_triangles(document: Dict[str, Any], binary: bytearray, tolerance: float = 1e-9) -> int:
    """Remove the triangles whose area is at most `tolerance` (model units, a model about 1 tall) from every triangle index array, in place.

    The Blender geometry gate blocks a candidate with "degenerate faces remain" and its own repair leaves one of a Tripo model's
    zero-area slivers (two in the lancer on horse). The array is compacted in front and the accessor's count lowered."""

    dropped = 0
    for mesh in document["meshes"]:
        for primitive in mesh["primitives"]:
            if primitive.get("mode", 4) != 4 or "indices" not in primitive:
                continue
            positions = np.array(_view(document, binary, primitive["attributes"]["POSITION"]), dtype=float)
            item = document["accessors"][primitive["indices"]]
            view = document["bufferViews"][item["bufferView"]]
            dtype = {5125: np.uint32, 5123: np.uint16}[item["componentType"]]
            start = view.get("byteOffset", 0) + item.get("byteOffset", 0)
            indices = np.frombuffer(binary, dtype, item["count"], start)
            triangles = indices.reshape(-1, 3)
            a, b, c = (positions[triangles[:, k].astype(np.int64)] for k in range(3))
            keep = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1) > tolerance
            if keep.all():
                continue
            kept = np.ascontiguousarray(triangles[keep]).reshape(-1).copy()
            indices[: len(kept)] = kept
            item["count"] = int(len(kept))
            item["max"], item["min"] = [int(kept.max())], [int(kept.min())]
            dropped += int((~keep).sum())
    return dropped


def rotate_and_strip(data: bytes, yaw_degrees: float) -> Tuple[bytes, int]:
    """The GLB (and how many zero-area triangles it lost) with its positions and normals turned by `yaw_degrees` about the vertical, counter-clockwise seen from above, and the rig and node tree removed."""

    document, binary = split_glb(data)
    angle = math.radians(yaw_degrees)
    c, s = math.cos(angle), math.sin(angle)
    normals = set()
    for mesh in document["meshes"]:
        for primitive in mesh["primitives"]:
            attributes = primitive["attributes"]
            if "NORMAL" in attributes:
                normals.add(attributes["NORMAL"])
            for name in ("JOINTS_0", "WEIGHTS_0"):
                attributes.pop(name, None)
    # glTF (x, y, z) is working (x, -z, y): a turn about the working Z is a turn about glTF Y.
    for index in set(_positions(document, binary)) | normals:
        array = _view(document, binary, index)
        x, z = array[:, 0].copy(), array[:, 2].copy()
        array[:, 0] = x * c + z * s
        array[:, 2] = -x * s + z * c
        if index not in normals:
            accessor = document["accessors"][index]
            accessor["min"] = array.min(axis=0).astype(float).tolist()
            accessor["max"] = array.max(axis=0).astype(float).tolist()
    dropped = drop_degenerate_triangles(document, binary)
    document.pop("skins", None)
    document.pop("animations", None)
    document["nodes"] = [{"name": f"mesh_{i}", "mesh": i} for i in range(len(document["meshes"]))]
    document["scenes"] = [{"nodes": list(range(len(document["meshes"])))}]
    document["scene"] = 0
    return join_glb(document, binary), dropped


def prepare_mount_glb(path: Path, load: bool) -> Dict[str, Any]:
    """Rewrite a plain-model export in place for the mount route and report what changed (yaw in degrees, whether a rig was dropped, how many zero-area triangles went)."""

    path = Path(path)
    data = path.read_bytes()
    document, binary = split_glb(data)
    had_rig = bool(document.get("skins")) or any(n.get("matrix") or n.get("rotation") for n in document.get("nodes", []))
    points, triangles = working_points(document, binary)
    yaw = feet_yaw_degrees(points, triangles, load)
    turned = abs(yaw) >= YAW_TOLERANCE_DEGREES
    rewritten, dropped = rotate_and_strip(data, yaw if turned else 0.0)
    if turned or had_rig or dropped:
        path.write_bytes(rewritten)
    return {"yaw_degrees": round(yaw, 2), "turned": turned, "rig_dropped": had_rig, "degenerate_triangles_dropped": dropped}
