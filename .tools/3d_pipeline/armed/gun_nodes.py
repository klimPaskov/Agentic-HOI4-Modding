"""Normalise the rifle's grip, fore-end and butt markers into the mesh's local coordinates."""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.tripo_arm_seat import get, trs

MARKERS = ("grip", "fore", "grip_2", "butt", "muzzle")


def locations(doc):
    """Read marker origins even when an exporter used a matrix or a parent empty."""
    nodes = doc["nodes"]
    parents = {child: i for i, node in enumerate(nodes) for child in node.get("children", [])}

    def world(index):
        result = np.eye(4)
        seen = set()
        while index is not None:
            if index in seen:
                raise ValueError("the rifle has a loop in its node hierarchy")
            seen.add(index)
            node = nodes[index]
            if "translation" in node and np.shape(node["translation"]) != (3,):
                raise ValueError("use three coordinates for each rifle marker")
            matrix = np.asarray(node["matrix"], float).reshape(4, 4).T if "matrix" in node else trs(node)
            result = matrix @ result
            index = parents.get(index)
        return result

    mesh = next((i for i, node in enumerate(nodes) if node.get("mesh") == 0), None)
    local = np.linalg.inv(world(mesh))
    positions = {}
    for i, node in enumerate(nodes):
        name = node.get("name")
        if name in MARKERS:
            if name in positions:
                raise ValueError(f"keep just one {name} marker on the rifle")
            positions[name] = (local @ world(i))[:3, 3]
    if "fore" not in positions and "grip_2" in positions:
        positions["fore"] = positions["grip_2"]
    return positions


def normalise(doc, blob):
    positions = locations(doc)
    if "butt" not in positions:
        prim = doc["meshes"][0]["primitives"][0]
        vertices = get(doc, blob, prim["attributes"]["POSITION"])
        rear = vertices[vertices[:, 1] < vertices[:, 1].min() + .03]
        positions["butt"] = (rear.max(0) + rear.min(0)) / 2
    # The working copy only feeds the two grip tools. Leave the input scene untouched.
    nodes = {node.get("name"): node for node in doc["nodes"]}
    for name, pos in positions.items():
        if name not in nodes:
            scene = doc.get("scenes", [{}])[doc.get("scene", 0)]
            scene.setdefault("nodes", []).append(len(doc["nodes"]))
            nodes[name] = {"name": name}
            doc["nodes"].append(nodes[name])
        nodes[name].pop("matrix", None)
        nodes[name]["translation"] = pos.tolist()
    return positions


def main(source, target):
    raw = source.read_bytes()
    size = struct.unpack_from("<I", raw, 12)[0]
    doc = json.loads(raw[20:20 + size])
    positions = normalise(doc, raw[28 + size:])
    payload = json.dumps(doc).encode()
    payload += b" " * (-len(payload) % 4)
    rest = raw[20 + size:]
    header = struct.pack("<4sIII4s", b"glTF", 2, 20 + len(payload) + len(rest), len(payload), b"JSON")
    target.write_bytes(header + payload + rest)
    print("gun points:", {k: v.round(3).tolist() for k, v in positions.items()})


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
