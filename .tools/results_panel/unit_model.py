#!/usr/bin/env python3
"""Turn one finished 3D unit into what a results panel shows: the game's own model with its movements, and two pictures.

Run: python -B .tools/results_panel/unit_model.py <unit folder> <out folder>
The unit folder holds <stem>.mesh, <stem>_diffuse.dds, <stem>_<movement>.anim and, if the unit carries something,
<stem>_weapon.mesh and <stem>_shield.mesh. Writes model.glb, finished.png and map.png. Needs numpy, scipy and Pillow.
"""
import argparse
import io
import json
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

MOVES = {"idle": "Idle", "move": "Walk", "attack": "Attack", "defend": "Defend", "retreat": "Retreat", "death": "Death"}  # file ending: name on the page
MIRROR = np.diag([1.0, 1.0, -1.0, 1.0])  # the game's space is left-handed, glTF's is right-handed
SHADE = (0.31, 0.31, 0.305)  # of the shadow in the model to turn, before the viewer brightens it
BACKDROP, GROUND = (199, 199, 198), (96, 104, 84)


def surface(pdx, path):
    """Triangles, texture places and normals of a .mesh, without its selection box and unpainted parts."""
    mesh, uv, painted = pdx.load_mesh(path), [], []
    for shape in pdx.read(path).child("object").children:
        for part in (x for x in shape.children if x.name == "mesh"):
            count, u = len(part.properties["p"]) // 3, part.properties.get("u0")
            uv.append(np.array(u, float).reshape(-1, 2) if u else np.zeros((count, 2)))
            painted.append(np.full(count, bool(u)))
    seen = np.concatenate(painted) & ~mesh.collision
    tris = mesh.triangles[seen[mesh.triangles].all(1)]
    return mesh, tris, np.vstack(uv)


def texture(folder, stem, part, kind="diffuse"):
    """The part's own texture, else the body's."""
    for name in (f"{stem}{part}_{kind}.dds", f"{stem}_{kind}.dds"):
        if (folder / name).is_file():
            return Image.open(folder / name).convert("RGBA")
    return None


def load(pdx, folder):
    meshes = sorted(folder.glob("*.mesh"), key=lambda f: len(f.name))
    if not meshes:
        sys.exit(f"no .mesh in {folder}")
    stem = meshes[0].stem
    body, tris, uv = surface(pdx, meshes[0])
    unit = {"stem": stem, "body": body, "bind": np.linalg.inv(body.inverse_bind), "moves": {},
            "parts": [{"tris": tris, "uv": uv, "mesh": body, "bone": None, "tex": texture(folder, stem, "")
                       , "normal": texture(folder, stem, "", "normal")}]}
    names = [b.split(":")[-1].lower() for b in body.bones]
    for file in meshes[1:]:
        part = file.stem[len(stem):]
        if part.strip("_") not in names:
            sys.exit(f"{file.name}: the body has no bone named {part.strip('_')}")
        mesh, tris, uv = surface(pdx, file)
        own = (folder / f"{stem}{part}_normal.dds").is_file() or not (folder / f"{stem}{part}_diffuse.dds").is_file()
        unit["parts"].append({"tris": tris, "uv": uv, "mesh": mesh, "bone": names.index(part.strip("_")), "tex": texture(folder, stem, part),
                              "normal": texture(folder, stem, part, "normal") if own else None})
    for move in MOVES:
        file = folder / f"{stem}_{move}.anim"
        if file.is_file():
            anim = pdx.load_anim(file)
            unit["moves"][move] = (anim.fps, pdx.skinning_matrices(body, anim))
    if "idle" not in unit["moves"]:
        sys.exit(f"{stem}_idle.anim is missing")
    return unit


def extent(pdx, unit, move):
    """Where a movement takes place: its middle, its half height, and its half width seen from every 15 degrees of half a turn."""
    count = len(unit["moves"][move][1])
    points = np.vstack([p[0][::3] for f in range(0, count, max(1, count // 12)) for p in posed(pdx, unit, move, f)])
    low, high = points.min(0), points.max(0)
    middle = (low + high) / 2
    x, z = (points - middle)[:, [0, 2]].T
    wide = [np.abs(x * np.cos(a) - z * np.sin(a)).max() for a in np.radians(np.arange(0, 180, 15))]
    return [round(float(v), 3) for v in (*middle, (high[1] - low[1]) / 2, *wide)]


# ---- the model for the browser

class Glb:
    """Collects the pieces of one glTF file."""

    def __init__(self):
        self.blob, self.views, self.access, self.images = bytearray(), [], [], []

    def view(self, data, target=None):
        self.blob.extend(b"\0" * (-len(self.blob) % 4))
        self.views.append({"buffer": 0, "byteOffset": len(self.blob), "byteLength": len(data), **({"target": target} if target else {})})
        self.blob.extend(data)
        return len(self.views) - 1

    def put(self, array, kind, code, target=None, limits=False):
        array = np.ascontiguousarray(array)
        entry = {"bufferView": self.view(array.tobytes(), target), "componentType": code, "count": len(array), "type": kind}
        if limits:
            flat = array.reshape(len(array), -1)
            entry.update(min=[float(x) for x in flat.min(0)], max=[float(x) for x in flat.max(0)])
        self.access.append(entry)
        return len(self.access) - 1

    def picture(self, image):
        out = io.BytesIO()
        image.convert("RGB").save(out, "JPEG", quality=88)
        self.images.append({"bufferView": self.view(out.getvalue()), "mimeType": "image/jpeg"})
        return len(self.images) - 1

    def write(self, file, doc):
        doc = {"asset": {"version": "2.0"}, "scene": 0, **doc, "images": self.images, "textures": [{"source": i} for i in range(len(self.images))],
               "accessors": self.access, "bufferViews": self.views, "buffers": [{"byteLength": len(self.blob)}]}
        head = json.dumps(doc, separators=(",", ":")).encode()
        head += b" " * (-len(head) % 4)
        body = bytes(self.blob) + b"\0" * (-len(self.blob) % 4)
        file.write_bytes(struct.pack("<III", 0x46546C67, 2, 28 + len(head) + len(body)) + struct.pack("<II", len(head), 0x4E4F534A) + head
                         + struct.pack("<II", len(body), 0x004E4942) + body)


def paint(part, out):
    """The material of a part."""
    made = {"pbrMetallicRoughness": {"baseColorTexture": {"index": out.picture(part["tex"])}, "metallicFactor": 0, "roughnessFactor": 0.85}, "doubleSided": True}
    if part["normal"] is not None and part["normal"].size[0] > 64:
        n = np.asarray(part["normal"]).astype(float) / 127.5 - 1  # the game keeps x in green and y in alpha
        x, y = n[..., 1], n[..., 3]
        z = np.sqrt(np.clip(1 - x * x - y * y, 0, 1))
        made["normalTexture"] = {"index": out.picture(Image.fromarray(np.uint8(np.clip((np.stack([x, y, z], 2) + 1) * 127.5, 0, 255))))}
    return made


def shape(part, out, material):
    """The mesh of a part."""
    mesh = part["mesh"]
    used, tris = np.unique(part["tris"], return_inverse=True)
    tris = tris.reshape(-1, 3)[:, [0, 2, 1]]
    norm = mesh.normals[used] * [1, 1, -1]
    norm = norm / np.maximum(np.linalg.norm(norm, axis=1, keepdims=True), 1e-9)
    norm[np.linalg.norm(norm, axis=1) < 0.5] = [0, 1, 0]
    at = {"POSITION": out.put((mesh.positions[used] * [1, 1, -1]).astype("<f4"), "VEC3", 5126, 34962, True),
          "NORMAL": out.put(norm.astype("<f4"), "VEC3", 5126, 34962), "TEXCOORD_0": out.put(part["uv"][used].astype("<f4"), "VEC2", 5126, 34962)}
    if part["bone"] is None:
        weights = mesh.weights[used]
        at["JOINTS_0"] = out.put(np.where(weights > 0, mesh.joints[used], 0).astype("<u2"), "VEC4", 5123, 34962)
        at["WEIGHTS_0"] = out.put(weights.astype("<f4"), "VEC4", 5126, 34962)
    return {"primitives": [{"attributes": at, "indices": out.put(tris.ravel().astype("<u4"), "SCALAR", 5125, 34963), "material": material}]}


def pieces(matrix):
    """Places, turns and sizes of a stack of matrices."""
    from scipy.spatial.transform import Rotation
    size = np.linalg.norm(matrix[..., :3, :3], axis=-2)
    quat = Rotation.from_matrix((matrix[..., :3, :3] / size[..., None, :]).reshape(-1, 3, 3)).as_quat().reshape(*matrix.shape[:-2], 4)
    return matrix[..., :3, 3], quat, size


def figure(unit, first, nodes, meshes, name=""):
    """One node for each bone, the body on them and each carried part on its bone. Returns where the bones begin and the body's own node."""
    start, half = len(nodes), len(unit["parts"]) if name else 0
    bones = [b.split(":")[-1] + name for b in unit["body"].bones]
    nodes += [{"name": b, "translation": first[0][i].tolist(), "rotation": first[1][i].tolist(), "scale": first[2][i].tolist()} for i, b in enumerate(bones)]
    nodes.append({"name": "Body" + name, "mesh": half, "skin": 1 if name else 0})
    for number, part in enumerate(unit["parts"][1:], 1):
        nodes.append({"name": f"Part {number}{name}", "mesh": half + number})
        nodes[start + part["bone"]].setdefault("children", []).append(len(nodes) - 1)
    return start


def clip(name, fps, matrices, starts, out):
    """One movement, for the figure and for its shadow."""
    place, turn, size = pieces(matrices)
    for f in range(1, len(turn)):  # the shorter way round between two frames
        turn[f] *= np.where((turn[f] * turn[f - 1]).sum(-1, keepdims=True) < 0, -1, 1)
    time = out.put((np.arange(len(place)) / fps).astype("<f4"), "SCALAR", 5126, None, True)
    made = {"name": name, "samplers": [], "channels": []}
    for bone in range(matrices.shape[1]):
        tracks = [("translation", place, "VEC3"), ("rotation", turn, "VEC4")] + ([("scale", size, "VEC3")] if np.ptp(size[:, bone]) > 1e-3 else [])
        for path, values, kind in tracks:
            made["samplers"].append({"input": time, "output": out.put(values[:, bone].astype("<f4"), kind, 5126)})
            made["channels"] += [{"sampler": len(made["samplers"]) - 1, "target": {"node": s + bone, "path": path}} for s in starts]
    return made


def glb(pdx, unit, file):
    """One skinned glTF: every bone is a node of its own that carries its place in the world, so no hierarchy is needed."""
    out, materials, meshes, nodes, drawn = Glb(), [], [], [], {}
    for part in unit["parts"]:
        key = part["tex"].tobytes()
        if key not in drawn:
            materials.append(paint(part, out))
            drawn[key] = len(materials) - 1
        meshes.append(shape(part, out, drawn[key]))
    body, bones = unit["body"], len(unit["body"].bones)
    world = {k: MIRROR @ (m @ unit["bind"]) @ MIRROR for k, (_, m) in unit["moves"].items()}
    first = pieces(world["idle"][0])
    figure(unit, first, nodes, meshes)
    # The shadow: the same figure once more, dark and pressed flat on the ground by its parent, so it follows every movement.
    materials.append({"pbrMetallicRoughness": {"baseColorFactor": [*SHADE, 1], "metallicFactor": 0, "roughnessFactor": 1}, "extensions": {"KHR_materials_unlit": {}}, "doubleSided": True})
    meshes += [{"primitives": [{**p, "material": len(materials) - 1} for p in mesh["primitives"]]} for mesh in meshes]
    twin = figure(unit, first, nodes, meshes, " shadow")
    nodes.append({"name": "Ground", "scale": [1, 0.001, 1], "translation": [0, -0.02, 0], "children": list(range(twin, twin + bones))})
    children = {c for n in nodes for c in n.get("children", [])}
    inverse = out.put((MIRROR @ body.inverse_bind @ MIRROR).transpose(0, 2, 1).astype("<f4"), "MAT4", 5126)
    out.write(file, {
        "asset": {"version": "2.0", "extras": {"frames": {MOVES[move]: extent(pdx, unit, move) for move in unit["moves"]}}},
        "scenes": [{"nodes": [i for i in range(len(nodes)) if i not in children]}], "nodes": nodes, "meshes": meshes, "materials": materials,
        "skins": [{"joints": list(range(s, s + bones)), "inverseBindMatrices": inverse} for s in (0, twin)],
        "animations": [clip(MOVES[move], fps, world[move], (0, twin), out) for move, (fps, _) in unit["moves"].items()],
        "extensionsUsed": ["KHR_materials_unlit"]})


# ---- the pictures

def posed(pdx, unit, move, frame):
    """Every part in one frame of a movement: points, normals, triangles, texture places, texture."""
    skins = unit["moves"][move][1][frame]
    out = []
    for part in unit["parts"]:
        mesh = part["mesh"]
        if part["bone"] is None:
            points = pdx.skin(mesh, skins)
            safe = np.where(mesh.joints >= 0, mesh.joints, 0)
            turned = np.einsum("vkij,vj->vki", skins[safe][..., :3, :3], mesh.normals)
            normals = (turned * mesh.weights[..., None]).sum(1)
        else:
            at = skins[part["bone"]] @ unit["bind"][part["bone"]]
            points, normals = mesh.positions @ at[:3, :3].T + at[:3, 3], mesh.normals @ at[:3, :3].T
        out.append((points * [1, 1, -1], normals * [1, 1, -1], part["tris"], part["uv"], np.asarray(part["tex"].convert("RGB")).astype(float)))
    return out


def triangle(xy, depth, wide, high):
    """The pixels of a triangle that lie before what is drawn already: where they are, which ones, and their share of the three corners."""
    a, b, d = xy
    area = (b[0] - a[0]) * (d[1] - a[1]) - (d[0] - a[0]) * (b[1] - a[1])
    x0, y0 = np.maximum(np.floor(xy.min(0)).astype(int), 0)
    x1, y1 = np.minimum(np.ceil(xy.max(0)).astype(int) + 1, (wide, high))
    if abs(area) < 1e-9 or x0 >= x1 or y0 >= y1:
        return None
    gx, gy = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
    wb = ((gx - a[0]) * (d[1] - a[1]) - (d[0] - a[0]) * (gy - a[1])) / area
    wd = ((b[0] - a[0]) * (gy - a[1]) - (gx - a[0]) * (b[1] - a[1])) / area
    share = np.stack([1 - wb - wd, wb, wd], 2)
    z = share @ depth[1]
    spot = np.s_[y0:y1, x0:x1]
    inside = (share >= -1e-6).all(2) & (z > depth[0][spot])
    return (spot, inside, share[inside], z[inside]) if inside.any() else None


def read(tex, place):
    """The colour of a texture at places between its pixels."""
    th, tw = tex.shape[:2]
    fx, fy = (place[:, 0] % 1) * tw - 0.5, (place[:, 1] % 1) * th - 0.5
    ix, iy = np.floor(fx).astype(int), np.floor(fy).astype(int)
    rx, ry = (fx - ix)[:, None], (fy - iy)[:, None]
    return ((tex[iy % th, ix % tw] * (1 - rx) + tex[iy % th, (ix + 1) % tw] * rx) * (1 - ry)
            + (tex[(iy + 1) % th, ix % tw] * (1 - rx) + tex[(iy + 1) % th, (ix + 1) % tw] * rx) * ry)


def draw(parts, wide, high, scale, turn=-0.5, tilt=0.1, back=BACKDROP, floor=0.945):
    """A lit picture with every pixel read from the texture, drawn at twice the size and made smaller."""
    w, h, k = wide * 2, high * 2, scale * 2
    c, s, ct, st = np.cos(turn), np.sin(turn), np.cos(tilt), np.sin(tilt)
    view = np.array([[1, 0, 0], [0, ct, -st], [0, st, ct]]) @ np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    colour, depth, hit = np.zeros((h, w, 3)), np.full((h, w), -np.inf), np.zeros((h, w), bool)
    low = min(p[0][:, 1].min() for p in parts)
    turned = [(p[0] - [0, low, 0]) @ view.T for p in parts]
    centre = (min(t[:, 0].min() for t in turned) + max(t[:, 0].max() for t in turned)) / 2
    base = h * floor
    key, fill = np.array([-0.45, 0.6, 0.66]), np.array([0.75, 0.15, 0.6])
    for (_, normals, tris, uv, tex), points in zip(parts, turned):
        xy = np.stack([w / 2 + (points[:, 0] - centre) * k, base - points[:, 1] * k], 1)
        n = normals @ view.T
        n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
        for t in tris:
            found = triangle(xy[t], (depth, points[t, 2]), w, h)
            if not found:
                continue
            spot, inside, share, z = found
            normal = share @ n[t]
            normal *= np.where(normal[:, 2:] < 0, -1, 1)
            light = 0.62 + 0.62 * np.clip(normal @ key, 0, 1) + 0.2 * np.clip(normal @ fill, 0, 1)
            colour[spot][inside] = 255 * (read(tex, share @ uv[t]) / 255) ** 0.8 * light[:, None]
            depth[spot][inside] = z
            hit[spot][inside] = True
    paper = np.ones((h, w, 3)) * np.array(back, float)
    dark = np.zeros((h, w), np.uint8)
    for points in turned:  # each point dropped on the ground
        flat = np.linalg.solve(view, points.T).T * [1, 0, 1] @ view.T
        x, y = (w / 2 + (flat[:, 0] - centre) * k).astype(int), (base - flat[:, 1] * k).astype(int)
        ok = (x >= 0) & (x < w) & (y >= 0) & (y < h)
        dark[y[ok], x[ok]] = 255
    soft = Image.fromarray(dark).filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(max(2, k * 0.12)))
    paper *= 1 - 0.38 * (np.asarray(soft).astype(float) / 255)[..., None]
    out = np.where(hit[..., None], colour, paper)
    return Image.fromarray(np.uint8(np.clip(out, 0, 255))).resize((wide, high), Image.LANCZOS)


def pictures(pdx, unit, out):
    stand = posed(pdx, unit, "idle", 0)
    points = np.vstack([p[0] for p in stand])
    tall = np.ptp(points[:, 1])
    high, scale = 1500, 1500 * 0.86 / (tall * 1.05)
    wide = int(np.clip(np.ptp(points[:, 0]) * scale * 1.25, 1000, 1500))
    draw(stand, wide, high, scale).save(out / "finished.png")
    # map size: the body about 52 pixels tall, saved at twice that for sharp screens
    body = np.ptp(posed(pdx, unit, "idle", 0)[0][0][:, 1])
    shots = [("idle", 0.0), ("move", 0.25), ("attack", 0.5)]
    strip = Image.new("RGB", (700, 200), GROUND)
    for i, (move, at) in enumerate(s for s in shots if s[0] in unit["moves"]):
        frames = len(unit["moves"][move][1])
        strip.paste(draw(posed(pdx, unit, move, int(at * (frames - 1))), 233, 200, 104 / body, turn=-0.6, tilt=0.35, back=GROUND, floor=0.78), (i * 233, 0))
    strip.save(out / "map.png")


def main():
    parser = argparse.ArgumentParser(description="Make the model and the pictures of a finished unit for a results panel.")
    parser.add_argument("unit", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--kit", type=Path, default=Path(__file__).resolve().parents[1] / "3d_pipeline", help="the folder with the readers of the game's files")
    args = parser.parse_args()
    if not (args.kit / "lib" / "pdx_deform.py").is_file():
        sys.exit(f"{args.kit} has no lib/pdx_deform.py")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(args.kit))
    from lib import pdx_deform as pdx
    args.out.mkdir(parents=True, exist_ok=True)
    unit = load(pdx, args.unit)
    glb(pdx, unit, args.out / "model.glb")
    pictures(pdx, unit, args.out)
    print(f"{unit['stem']}: movements {', '.join(unit['moves'])}, model.glb {(args.out / 'model.glb').stat().st_size / 1e6:.1f} MB, finished.png, map.png")


if __name__ == "__main__":
    main()
