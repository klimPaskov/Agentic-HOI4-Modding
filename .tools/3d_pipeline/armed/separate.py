"""separate.py <unit folder with .mesh and .anim> <out folder>: export the body and its rigid attachments.

Each prop is written in its own bone space. Reattach it and compare with the original on every frame."""

import copy
import shutil
import sys
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
from lib import pdx_binary as B, pdx_deform as D, pdx_write as W
from lib.skin_normals import outward, tangents

PROPS = ("Weapon", "Shield")
floats = lambda x: [float(v) for v in np.asarray(x).ravel()]


def leading(mesh_node, local):
    """The bone each corner follows most."""
    skin = mesh_node.child("skin").properties; n = len(mesh_node.properties["p"]) // 3; ix = np.array(skin["ix"]).reshape(n, 4); w = np.where(ix >= 0, np.array(skin["w"]).reshape(n, 4), -1)
    return np.array([local.get(int(ix[i, w[i].argmax()]), "") for i in range(n)])


def keep_triangles(node, on):
    """Only the triangles whose three corners are in `on` stay. Returns how many stay and how many lay across the cut."""
    pr, n = node.properties, len(on); T = np.array(pr["tri"], int).reshape(-1, 3); across = int((on[T].any(1) & ~on[T].all(1)).sum()); T = T[on[T].all(1)]; used = np.unique(T); new = np.full(n, -1); new[used] = np.arange(len(used))
    for k, v in list(pr.items()):
        if k == "tri": pr[k] = [int(x) for x in new[T].ravel()]
        elif len(v) % n == 0 and len(v) >= n: pr[k] = floats(np.array(v).reshape(n, -1)[used])
    skin = node.child("skin").properties; skin["ix"] = [int(x) for x in np.array(skin["ix"]).reshape(n, 4)[used].ravel()]; skin["w"] = floats(np.array(skin["w"]).reshape(n, 4)[used])
    return len(T), across


def into_bone(node, inverse):
    """Points, normals and tangents go into the space of the bone, and the ties go."""
    pr = node.properties; R = inverse[:3, :3] / np.cbrt(abs(np.linalg.det(inverse[:3, :3])))
    pr["p"] = floats(np.array(pr["p"]).reshape(-1, 3) @ inverse[:3, :3].T + inverse[:3, 3]); pr["n"] = floats(np.array(pr["n"]).reshape(-1, 3) @ R.T)
    if "ta" in pr: ta = np.array(pr["ta"]).reshape(-1, 4); ta[:, :3] = ta[:, :3] @ R.T; pr["ta"] = floats(ta)
    node.children.remove(node.child("skin"))


def bounds(node):
    pr = node.properties; q = np.array(pr["p"]).reshape(-1, 3); box = node.child("aabb")
    if len(pr.get("boundingsphere", [])) == 4: mid = (q.min(0) + q.max(0)) / 2; pr["boundingsphere"] = floats(mid) + [float(np.linalg.norm(q - mid, axis=1).max())]
    if box: box.properties["min"] = floats(q.min(0)); box.properties["max"] = floats(q.max(0))


def shading(node):
    """Rebuild the tangent frame where fitting a hand or garment turned a normal inwards."""
    data = node.properties
    points = np.asarray(data["p"]).reshape(-1, 3)
    faces = np.asarray(data["tri"]).reshape(-1, 3)
    old = np.asarray(data["n"]).reshape(-1, 3)
    normals = outward(points, old, faces)
    if not np.array_equal(old, normals):
        data["n"] = floats(normals)
        if "u0" in data and "ta" in data:
            data["ta"] = floats(tangents(points, normals, np.asarray(data["u0"]).reshape(-1, 2), faces))


def part(root, full, path, bone=None):
    """Write one rigid attachment, or the body with all attachments removed."""
    tree = copy.deepcopy(root)
    objects = tree.child("object")
    total = across = 0
    for shape in list(objects.children):
        skeleton = shape.child("skeleton")
        local = {int(j.properties["ix"][0]): j.name for j in skeleton.children}
        for node in [x for x in shape.children if x.name == "mesh"]:
            owner = leading(node, local)
            include = owner == bone if bone else ~np.isin(owner, PROPS)
            count, mixed = keep_triangles(node, include)
            total += count
            across += mixed
            if not count:
                shape.children.remove(node)
                continue
            if bone:
                into_bone(node, full.inverse_bind[full.bones.index(bone)])
            shading(node)
            bounds(node)
        if bone:
            shape.children.remove(skeleton)
            shape.name = path.stem
        if not any(x.name == "mesh" for x in shape.children):
            objects.children.remove(shape)
    if bone and tree.child("locator"):
        tree.child("locator").children.clear()
    if not total:
        sys.exit(f"no faces on {bone or 'the body'}. Check the weapon and hand bindings")
    W.write(path, tree)
    return total, across


def apart(src, full, pieces):
    """Maximum deviation of the detached props as a share of the body's height."""
    lead = D.dominant_bones(full)
    attachments = []
    for bone, path in pieces.items():
        i = full.bones.index(bone)
        used = np.unique(full.triangles[(lead == i)[full.triangles].all(1)])
        vertices = D.load_mesh(path).positions
        if len(used) != len(vertices):
            sys.exit(f"vertex count changed when detaching {bone}")
        attachments.append((i, np.linalg.inv(full.inverse_bind[i]), used, vertices))
    worst = 0.0
    for clip in sorted(src.glob("*.anim")):
        for pose in D.skinning_matrices(full, D.load_anim(clip)):
            points = D.skin(full, pose)
            for i, bind, used, vertices in attachments:
                bone = pose[i] @ bind
                moved = vertices @ bone[:3, :3].T + bone[:3, 3]
                worst = max(worst, float(np.abs(moved - points[used]).max()))
    return worst / full.height


def main():
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    path = next(src.glob("*.mesh"))
    full, root = D.load_mesh(path), B.read(path)
    body, across = part(root, full, out / path.name)
    lead = D.dominant_bones(full)
    pieces = {}
    total = body
    for bone in PROPS:
        if bone not in full.bones or not (lead == full.bones.index(bone)).any():
            continue
        pieces[bone] = out / f"{path.stem}_{bone.lower()}.mesh"
        count, mixed = part(root, full, pieces[bone], bone)
        total += count
        across += mixed
        print(f"{bone}: {count} triangles")
    if "Weapon" not in pieces:
        sys.exit("no weapon geometry. Bind the weapon to the Weapon bone before separating it")
    if across or total != len(full.triangles):
        sys.exit("a triangle bridges two pieces. Separate the body, weapon and shield in the source")
    for pattern in ("*.anim", "*.dds", "*.png"):
        for f in src.glob(pattern):
            shutil.copyfile(f, out / f.name)
    worst = apart(src, full, pieces)
    print(f"triangles: body {body}, total {total}, across the cut {across}")
    print(f"worst distance between attached props and the single model, share of height: {worst:.6f}")
    if not np.isfinite(worst) or worst > 1e-4:
        sys.exit("a prop moved after separation. Bind it wholly to its own bone")


if __name__ == "__main__":
    main()
