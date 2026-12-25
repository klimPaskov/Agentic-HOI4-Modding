"""soft_cloth.py <folder with .mesh and .anim>: skin and cloth that a clip pulls apart share the pull with what lies around them.

A skirt over a raised thigh, or a sleeve that rests on the belt, is tied to two bones with a hard step between them. The step becomes a long smear.
Where an edge grows to three times its length in any clip, the ties of the skin around it are evened out, a little further each round, until the
stretch is spread. Hands, weapon and shield stay as they are. In place."""
import sys
from pathlib import Path

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib import pdx_binary, pdx_deform, pdx_write


def sewn_contacts(points, triangles, weights):
    """Keep both sides of an open rim that already follows another piece of skin.

    Points are welded and in body heights. The waist join in glb_to_mesh transfers
    weights across separate surfaces. Smoothing within just one surface can undo
    that join when a nearby thigh stretches. Require both proximity and at least
    95% shared skin weight so passing limbs and free hems can still move.
    """
    sides = np.vstack((triangles[:, :2], triangles[:, 1:], triangles[:, ::2]))
    edges, counts = np.unique(np.sort(sides, axis=1), axis=0, return_counts=True)
    rim = np.unique(edges[counts == 1])
    contact = np.zeros(len(points), bool)
    if not len(rim):
        return contact
    graph = coo_matrix((np.ones(len(edges)), edges.T), shape=(len(points),) * 2)
    count, labels = connected_components(graph, directed=False)
    if count < 2:
        return contact
    pairs = cKDTree(points[rim]).sparse_distance_matrix(cKDTree(points), 0.015, output_type="coo_matrix")
    a, b = rim[pairs.row], pairs.col
    apart = labels[a] != labels[b]
    a, b = a[apart], b[apart]
    shared = np.minimum(weights[a], weights[b]).sum(axis=1) >= 0.95
    contact[a[shared]] = contact[b[shared]] = True
    return contact


def skin_weights(mesh, names):
    """Expand the four slots on each vertex into one column per bone."""
    weights = np.zeros((len(mesh.positions), len(names)))
    np.add.at(weights, (np.arange(len(weights))[:, None], mesh.joints), mesh.weights)
    weights /= np.maximum(weights.sum(axis=1, keepdims=True), 1e-9)
    rigid = {"Weapon", "Shield", "Arrow", "RightHand", "LeftHand"}
    protected = [i for i, name in enumerate(names) if name in rigid or name.startswith("String")]
    return weights, weights[:, protected].sum(axis=1) > 0.15


def free_edges(triangles, fixed):
    sides = np.vstack((triangles[:, :2], triangles[:, 1:], triangles[:, ::2]))
    edges = np.unique(np.sort(sides, axis=1), axis=0)
    return edges[~fixed[edges].any(axis=1)]


def welded_skin(mesh, weights, fixed):
    """Coincident vertices along texture seams must move together."""
    normalized = mesh.positions / mesh.height
    _, weld = np.unique(np.round(normalized, 5), axis=0, return_inverse=True)
    weld = weld.ravel()
    counts = np.bincount(weld)
    averages = np.stack([np.bincount(weld, column) / counts for column in weights.T], axis=1)
    points = np.empty((len(counts), 3))
    points[weld] = normalized
    hold = np.bincount(weld, fixed.astype(float)) > 0
    hold |= sewn_contacts(points, weld[mesh.triangles], averages)
    return weld, averages, hold


def torn_edges(weights, poses, vertices, edges, rest, height):
    """Gather edges that tear in any sampled frame and count the worst frame."""
    bad = np.zeros(len(edges), bool)
    worst = 0
    for pose in poses:
        moved = np.einsum("vb,bij,vj->vi", weights, pose[:, :3, :], vertices, optimize=True)
        length = np.linalg.norm(moved[edges[:, 0]] - moved[edges[:, 1]], axis=1)
        torn = (length > 3 * rest) & (length > 0.05 * height)
        bad |= torn
        worst = max(worst, int(torn.sum()))
    return bad, worst


def smooth_nearby(averages, links, seeds, hold, rings):
    """Fade smoothing with graph distance from the vertices of stretched edges."""
    left, right = links.T
    degree = np.bincount(links.ravel(), minlength=len(averages))
    order = np.argsort(np.r_[left, right], kind="stable")
    adjacent = np.r_[right, left][order]
    starts = np.r_[0, np.cumsum(degree)[:-1]].clip(max=len(adjacent) - 1)
    reach = seeds.astype(float)
    for _ in range(rings):
        nearby = np.maximum.reduceat(reach[adjacent], starts)
        reach = np.maximum(reach, 0.88 * nearby)
    reach[hold] = 0
    divisor = np.maximum(degree, 1.0)[:, None]
    for _ in range(8):
        total = np.zeros_like(averages)
        np.add.at(total, left, averages[right])
        np.add.at(total, right, averages[left])
        averages += (total / divisor - averages) * (0.7 * reach)[:, None]
    return reach > 0


def four_strongest(weights):
    result = weights.copy()
    discard = np.argsort(-result, axis=1)[:, 4:]
    np.put_along_axis(result, discard, 0, axis=1)
    return result / result.sum(axis=1, keepdims=True)


def repair(mesh, poses, weights, fixed):
    edges = free_edges(mesh.triangles, fixed)
    rest = np.linalg.norm(mesh.positions[edges[:, 0]] - mesh.positions[edges[:, 1]], axis=1)
    vertices = np.c_[mesh.positions, np.ones(len(mesh.positions))]
    weld, averages, hold = welded_skin(mesh, weights, fixed)
    links = np.unique(np.sort(weld[edges], axis=1), axis=0)
    links = links[links[:, 0] != links[:, 1]]
    seeds = np.zeros(len(averages), bool)
    candidate = weights
    best = (np.inf, weights, 0)
    for turn in range(9):
        bad, worst = torn_edges(candidate, poses, vertices, edges, rest, mesh.height)
        if turn == 0:
            initial = worst
        if worst < best[0]:
            best = (worst, candidate, turn)
        if worst <= 3 or turn == 8:
            break
        seeds[weld[edges[bad]]] = True
        changed = smooth_nearby(averages, links, seeds, hold, 6 + turn)
        candidate = np.where(changed[weld, None], four_strongest(averages[weld]), weights)
    return initial, best


def write_skin(node, bone_ids, weights, changed):
    """Map global columns back to the local skeleton, leaving unchanged rows intact."""
    skin = node.child("skin").properties
    indices = np.array(skin["ix"]).reshape(-1, 4)
    values = np.array(skin["w"]).reshape(-1, 4)
    top = np.argsort(-weights, axis=1)[:, :4]
    kept = np.take_along_axis(weights, top, axis=1)
    local = np.where(kept > 1e-6, bone_ids[top], -1)
    kept = np.where(local >= 0, kept, 0)
    kept /= np.maximum(kept.sum(axis=1, keepdims=True), 1e-9)
    indices[changed] = local[changed]
    values[changed] = kept[changed]
    skin["ix"] = indices.ravel().tolist()
    skin["w"] = values.ravel().tolist()


def save_weights(path, names, original, repaired):
    root = pdx_binary.read(path)
    offset = 0
    for shape in root.child("object").children:
        skeleton = {joint.name.split(":")[-1]: int(joint.properties["ix"][0])
                    for joint in shape.child("skeleton").children}
        bone_ids = np.array([skeleton.get(name, -1) for name in names])
        for node in shape.children:
            if node.name != "mesh":
                continue
            end = offset + len(node.properties["p"]) // 3
            changed = np.abs(repaired[offset:end] - original[offset:end]).max(axis=1) > 1e-6
            write_skin(node, bone_ids, repaired[offset:end], changed)
            offset = end
    pdx_write.write(path, root)


def main():
    folder = Path(sys.argv[1])
    path = next(folder.glob("*.mesh"))
    mesh = pdx_deform.load_mesh(path)
    names = [name.split(":")[-1] for name in mesh.bones]
    weights, fixed = skin_weights(mesh, names)
    poses = np.concatenate([
        pdx_deform.skinning_matrices(mesh, pdx_deform.load_anim(clip))[::4]
        for clip in sorted(folder.glob("*.anim"))
    ])
    initial, (worst, repaired, turn) = repair(mesh, poses, weights, fixed)
    if worst < initial:
        save_weights(path, names, weights, repaired)
    print("cloth: edges pulled apart in the worst frame", initial, "then", worst, "after", turn, "rounds")


if __name__ == "__main__":
    main()
