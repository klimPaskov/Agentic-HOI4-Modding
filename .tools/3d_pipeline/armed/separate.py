"""separate.py <unit folder with .mesh and .anim> <out folder>: one model becomes body and gun, each its own .mesh.

The gun is written in the space of its bone, so an entity attached to bone Weapon sits where the single model had it. Checks every clip."""

import copy
import shutil
import sys
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]
from lib import pdx_binary as B, pdx_deform as D, pdx_write as W

BONE = "Weapon"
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


def part(root, full, path, gun):
    """Writes the gun, or everything but the gun."""
    tree = copy.deepcopy(root); objects = tree.child("object"); total = across = 0
    for shape in list(objects.children):
        skeleton = shape.child("skeleton"); local = {int(j.properties["ix"][0]): j.name for j in skeleton.children}
        for node in [x for x in shape.children if x.name == "mesh"]:
            count, mixed = keep_triangles(node, (leading(node, local) == BONE) == gun); total += count; across += mixed
            if not count: shape.children.remove(node); continue
            if gun: into_bone(node, full.inverse_bind[full.bones.index(BONE)])
            bounds(node)
        if gun: shape.children.remove(skeleton); shape.name = path.stem
        if not any(x.name == "mesh" for x in shape.children): objects.children.remove(shape)
    if gun and tree.child("locator"): tree.child("locator").children.clear()
    W.write(path, tree); return total, across


def apart(src, full, gun):
    """How far the attached gun lies from the gun of the single model, at worst in any clip, in heights of the body."""
    i = full.bones.index(BONE); lead = full.joints[np.arange(len(full.joints)), full.weights.argmax(1)]; used = np.unique(full.triangles[(lead == i)[full.triangles].all(1)]); q = np.array(D.load_mesh(gun).positions); worst = 0.0
    for clip in sorted(src.glob("*.anim")):
        M = D.skinning_matrices(full, D.load_anim(clip))
        for k in range(0, len(M), max(1, len(M) // 12)): bone = M[k][i] @ np.linalg.inv(full.inverse_bind[i]); worst = max(worst, float(np.abs(q @ bone[:3, :3].T + bone[:3, 3] - D.skin(full, M[k])[used]).max()))
    return worst / full.height


def main():
    src, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True); path = next(src.glob("*.mesh")); full = D.load_mesh(path); root = B.read(path); gun = out / f"{path.stem}_weapon.mesh"
    body, across = part(root, full, out / path.name, False); steel, _ = part(root, full, gun, True); print(f"triangles: body {body}, gun {steel}, of {len(full.triangles)}, across the cut {across}")
    for pattern in ("*.anim", "*.dds", "*.png"):
        for f in src.glob(pattern): shutil.copyfile(f, out / f.name)
    worst = apart(src, full, gun); print("worst distance between the attached gun and the single model, share of height: %.6f" % worst)
    if across or body + steel != len(full.triangles) or worst > 1e-4: sys.exit("body and gun do not come apart cleanly")


if __name__ == "__main__": main()
