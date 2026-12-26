"""Fit a standing, unrigged horse. All landmarks use the adapter's +Z up, -Y forward frame."""

from __future__ import annotations

import numpy as np
from PIL import Image
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from adapter import quadruped_layout as quad
from armed.equip import Stop, material, texture
from cavalry import stirrups
from lib import mount_size, pdx_binary, pdx_deform, pdx_write
from lib.model_dds import dxt5_bytes
from lib.skin_normals import outward, tangents
from lib.tripo_arm_seat import get

# From the adapter frame to game coordinates (one reflection, so reverse winding).
PDX = np.eye(3)[[0, 2, 1]]
SCALE = mount_size.VANILLA_HORSE_ENTITY_SCALE


def torso_vertices(names, irons):
    """Older rigs weighted the iron to Spine. Only the body can prove a grounded flank."""
    torso = np.isin(names, ["Chest", "Spine", "Pelvis"])
    torso[irons] = False
    if not torso.any():
        raise Stop("no chest, spine or pelvis vertices left after removing stirrups")
    return torso


def surface(doc, blob):
    prim = doc["meshes"][0]["primitives"][0]
    indices = get(doc, blob, prim["indices"]).reshape(-1, 3).astype(int)
    used, triangles = np.unique(indices.ravel(), return_inverse=True)
    p, normals, uv = [get(doc, blob, prim["attributes"][key])[used].astype(float)
                      for key in ("POSITION", "NORMAL", "TEXCOORD_0")]
    if not np.isfinite(p).all() or np.ptp(p[:, 1]) <= 0:
        raise Stop("invalid horse geometry, export an upright standing model with +Y up")
    basis = np.array([[1., 0, 0], [0, 0, -1], [0, 1, 0]])
    if np.ptp(p[:, 0]) > np.ptp(p[:, 2]):
        basis = basis[[1, 0, 2]]
        basis[0] *= -1
    if quad.faces_plus_y(p @ basis.T):
        basis[:2] *= -1
    p = p @ basis.T
    p[:, 2] -= p[:, 2].min()
    landmarks = quad.detect_landmarks(p)
    p[:, 0] -= landmarks["centre_x"]
    p[:, 1] -= landmarks["mid_y"]
    p *= mount_size.VANILLA_WITHERS_MAP / SCALE / landmarks["back_z"]
    return p, normals @ basis.T @ PDX, uv, triangles.reshape(-1, 3)[:, [0, 2, 1]]


def hanging_limit(lm):
    return lm["belly_z"] + .06 * lm["height"]


def hind_skin(p, faces, lm):
    """Trace both hind feet up to the top of the hair search, across UV seams."""
    h = lm["height"]
    points, weld = np.unique(np.round(p / h, 5), axis=0, return_inverse=True)
    weld = weld.ravel()
    low = points[:, 2] < hanging_limit(lm) / h
    triangles = weld[faces]
    a, b = triangles.ravel(), np.roll(triangles, 1, axis=1).ravel()
    keep = low[a] & low[b]
    graph = coo_matrix((np.ones(keep.sum()), (a[keep], b[keep])), shape=(len(points),) * 2)
    _, component = connected_components(graph, directed=False)
    feet = [lm["legs"]["Rear_" + side]["lower"] / h for side in ("Left", "Right")]
    seeds = [np.linalg.norm(points - foot, axis=1).argmin() for foot in feet]
    return np.flatnonzero(low[weld] & np.isin(component[weld], component[seeds]))


def trace_legs(p, lm):
    """Follow a leg up from its hoof. A low hanging tail can share a slice with a rear leg."""
    h, belly = lm["height"], lm["belly_z"]
    for key, leg in lm["legs"].items():
        centre = leg["lower"][:2].copy()
        centre_z = h * .04
        for part in ("lower", "middle", "upper"):
            for z in np.linspace(centre_z, leg[part][2], 7):
                band = p[(np.abs(p[:, 2] - z) < .023 * h) & (np.linalg.norm(p[:, :2] - centre, axis=1) < .068 * h)]
                if len(band) > 3:
                    centre = (band.min(0) + band.max(0))[:2] / 2
            centre_z = leg[part][2]
            leg[part][:2] = centre
        leg["top"][:2] = centre + [0, .05 * belly if key.startswith("Rear") else 0]
    if lm.get("tail"):
        # A long tail sometimes reaches forward over the hock. Track its centre independently.
        candidates = (p[:, 1] > lm["rear_y"] + .065 * h) & (np.abs(p[:, 0]) < .066 * h)
        candidates[lm.get("hind_skin", [])] = False
        tail = p[candidates]
        if len(tail) > 12:
            end = tail[:, 2].min()
            for joint, level in zip(lm["tail"][1:], np.linspace(lm["tail"][0][2], end, 4)[1:]):
                band = tail[np.abs(tail[:, 2] - level) < .04 * h]
                if len(band):
                    joint[:] = np.median(band, axis=0)


def seat(p, faces, lm):
    """Sample the centreline on faces, including low-poly saddles with no vertices in the hollow."""
    cx, h = lm["centre_x"], lm["height"]
    a, b, c = np.moveaxis(p[faces], 1, 0)
    # Intersect all triangles with a vertical plane through the centre of the horse.
    x, y = np.vstack((a, b, c)), np.vstack((b, c, a))
    crosses = (x[:, 0] < cx) != (y[:, 0] < cx)
    x, y = x[crosses], y[crosses]
    strip = x + (y - x) * ((cx - x[:, :1]) / (y[:, :1] - x[:, :1]))
    # Each intersected triangle has two crossings. Group by triangle before sampling.
    ends = strip[np.argsort(np.flatnonzero(crosses) % len(faces))].reshape(-1, 2, 3)
    front, rear = lm["front_y"], lm["rear_y"]
    ys = np.linspace(front + .18 * (rear - front), front + .76 * (rear - front), 91)
    top = []
    for y0 in ys:
        hits = ends[(ends[:, 0, 1] < y0) != (ends[:, 1, 1] < y0)]
        a, b = hits[:, 0], hits[:, 1]
        z = a[:, 2] + (b[:, 2] - a[:, 2]) * (y0 - a[:, 1]) / (b[:, 1] - a[:, 1])
        top.append(z.max(initial=0.))
    z = np.array(top)
    centre = front + .45 * (rear - front)
    rim = np.minimum(np.maximum.accumulate(z), np.maximum.accumulate(z[::-1])[::-1])
    cost = z - rim + .7 * (ys - centre) ** 2 / h
    cost[z < .67 * lm["back_z"]] = np.inf
    if not np.isfinite(cost).any():
        raise Stop("cannot find a solid saddle between the horse's legs, check the back and export with transforms applied")
    k = np.argmin(cost)
    return np.array([cx, ys[k], z[k]])


def irons(p, lm):
    """Find each tread separately, below the saddle flap and in front of the seat."""
    h, (cx, y, z) = lm["height"], lm["saddle"]
    result = {}
    for side, sign in (("Left", 1), ("Right", -1)):
        lateral = sign * (p[:, 0] - cx)
        # Exclude the shoulder, haunch and belly. The bottom of a stirrup is a short horizontal ledge.
        region = (p[:, 1] > y - .25 * h) & (p[:, 1] < y + .045 * h) & (p[:, 2] < z - .19 * h)
        q = p[region & (lateral > .146 * h) & (p[:, 2] > lm["belly_z"] + .021 * h)]
        if len(q) < 4:
            continue
        bottom = q[q[:, 2] < q[:, 2].min() + .03 * h]
        edge = sign * bottom[:, 0]
        bar = bottom[edge > edge.max() - .02 * h]
        low = bar[:, 2].min()
        if len(bar) < 2 or np.ptp(bar[:, 1]) > .14 * h:
            continue
        ymid = (bar[:, 1].min() + bar[:, 1].max()) / 2
        span = np.maximum(.033 * h, np.ptp(bar[:, 1]) / 2)
        pts = p[(lateral > .123 * h) & (np.abs(p[:, 1] - ymid) <= span) &
                (p[:, 2] >= low - .005 * h) & (p[:, 2] < low + .024 * h)]
        xmid = (pts[:, 0].min() + pts[:, 0].max()) / 2
        result[side] = np.array([xmid, ymid, pts[:, 2].max()])
    if len(result) != 2:
        raise Stop("could not locate both stirrups, use a standing horse with a clear saddle and a tread on each side")
    return result


def weights(p, faces, layout, treads):
    """Smooth across connected edges, sharing weights at UV seams. Keep the iron and saddle on the spine."""
    joints, values = quad.skin_weights(p, layout)
    w = np.zeros((len(p), len(layout.bones)))
    np.put_along_axis(w, joints, values, axis=1)
    lm, names = layout.landmarks, layout.names()
    h, saddle = lm["height"], lm["saddle"]
    if lm["tail"]:
        y = lm["tail"][0][1]
        hair = (p[:, 1] > y - .015 * h) & (np.abs(p[:, 0]) < .074 * h) & (p[:, 2] < hanging_limit(lm))
        # A hoof behind the hip can lie inside the very same box as the tail.
        hair[lm.get("hind_skin", [])] = False
        w[hair] = 0
        for i in range(3):
            joint = np.array(lm["tail"][i:i + 2]).mean(0)
            w[hair, names.index(f"Tail_{i + 1:02d}")] = (np.linalg.norm(p[hair] - joint, axis=1) + .025 * h) ** -3
        w[hair] /= w[hair].sum(1, keepdims=True)
    lock = (np.abs(p[:, 1] - saddle[1]) < .115 * h) & (p[:, 2] > saddle[2] - .07 * h)
    for tread in treads.values():
        lock |= (np.linalg.norm(p[:, :2] - tread[:2], axis=1) < .065 * h) & (p[:, 2] > tread[2] - .03 * h)
    w[lock] = 0
    w[lock, names.index("Spine")] = 1
    _, weld = np.unique(np.round(p / h, 5), axis=0, return_inverse=True)
    weld = weld.ravel()
    edges = weld[np.vstack([faces[:, [i, (i + 1) % 3]] for i in range(3)])]
    edges = np.vstack((edges, edges[:, ::-1]))
    adj = coo_matrix((np.ones(len(edges)), edges.T)).tocsr()
    deg = np.asarray(adj.sum(axis=1))
    v = np.zeros((len(deg), len(names)))
    np.add.at(v, weld, w)
    v /= v.sum(1, keepdims=True)
    # Keep the saddle fixed during smoothing. Pinning only after the last
    # pass pulls the neighbouring shoulder seam apart in a long stride.
    fixed = np.unique(weld[lock])
    for _ in range(6):
        v = .5 * (v + (adj @ v) / deg)
        v[fixed] = 0
        v[fixed, names.index("Spine")] = 1
    w = v[weld]
    ids = np.argsort(-w, axis=1)[:, :4]
    values = np.take_along_axis(w, ids, axis=1)
    return np.where(values > 0, ids, -1), values / values.sum(1, keepdims=True)


def node(name, depth, **props):
    return pdx_binary.PdxNode(name, depth, props, [])


def floats(x):
    return np.asarray(x, dtype=float).ravel().tolist()


def hinge(layout, points, treads, locked, ids, values):
    """Hang each iron from the leather, with a short bend where the two join."""
    layout.landmarks["stirrup_vertices"] = np.flatnonzero(locked)
    spine = layout.names().index("Spine")
    ids[locked] = [spine, -1, -1, -1]
    values[locked] = [1., 0., 0., 0.]
    height = np.ptp(points[:, 1])
    for side, tread in treads.items():
        use = locked & (points[:, 0] * tread[0] > 0) & (points[:, 1] < tread[1] + .10 * height)
        if not use.any():
            continue
        top = points[use, 1].max()
        centre = points[use & (points[:, 1] >= top - .009 * height)].mean(0)
        bone = quad.Bone("Stirrup_" + side, tuple(centre @ PDX), tuple(tread @ PDX), "Spine")
        share = np.clip((top - points[use, 1]) / (.024 * height), 0., 1.)
        index = len(layout.bones)
        layout.bones.append(bone)
        ids[use, 0] = np.where(share >= .5, index, spine)
        ids[use, 1] = np.where((share == 0) | (share == 1), -1, np.where(share >= .5, spine, index))
        values[use, 0] = np.maximum(share, 1. - share)
        values[use, 1] = np.minimum(share, 1. - share)


def write(path, layout, data, treads, rider, scale):
    p, n, uv, faces = data
    ids, values = weights(p, faces, layout, treads)
    p = p @ PDX
    fitted = {side: q @ PDX for side, q in treads.items()}
    locked = stirrups.fit(p, faces, fitted, rider, scale)
    hinge(layout, p, fitted, locked, ids, values)
    stirrups.shading(p, faces, n, locked)
    n = outward(p, n, faces)
    centre = (p.min(0) + p.max(0)) / 2
    mesh = node("mesh", 3, p=floats(p), n=floats(n), ta=floats(tangents(p, n, uv, faces)),
                u0=floats(uv), tri=faces.ravel().tolist(), boundingsphere=floats(np.r_[centre, np.linalg.norm(p - centre, axis=1).max()]))
    mesh.children = [node("aabb", 4, min=floats(p.min(0)), max=floats(p.max(0))),
                     node("material", 4, shader=["PdxMeshAdvanced"], diff=[""], n=[""], spec=[""]),
                     node("skin", 4, bones=[4], ix=ids.ravel().tolist(), w=floats(values))]
    skel = node("skeleton", 3)
    for i, bone in enumerate(layout.bones):
        tx = np.vstack((np.eye(3), -np.array(bone.head) @ PDX))
        parent = {"pa": [layout.names().index(bone.parent)]} if bone.parent else {}
        skel.children.append(node(bone.name, 4, ix=[i], tx=floats(tx), **parent))
    root, obj, shape = node("File", 0), node("object", 1), node(path.stem + "Shape", 2)
    root.children = [obj, node("locator", 1)]
    obj.children, shape.children = [shape], [mesh, skel]
    pdx_write.write(path, root)
    return pdx_deform.load_mesh(path), fitted, np.flatnonzero(locked)


def textures(doc, blob, path):
    def image(ref):
        return texture(doc, blob, ref).resize((1024, 1024), Image.Resampling.LANCZOS)

    mat = material(doc)
    pbr = mat["pbrMetallicRoughness"]
    col, nor = image(pbr["baseColorTexture"]), image(mat["normalTexture"])
    zero = Image.new("L", col.size)
    gloss, metal = Image.new("L", col.size, 80), zero
    if "metallicRoughnessTexture" in pbr:
        rm = np.asarray(image(pbr["metallicRoughnessTexture"])).astype(float)
        gl = 255 - rm[:, :, 1]
        gloss = Image.fromarray((gl * min(1., 110 / max(1., np.percentile(gl, 95)))).astype("uint8"))
        metal = Image.fromarray((.3 * rm[:, :, 2]).astype("uint8"))
    maps = {"diffuse": col.convert("RGBA"), "normal": Image.merge("RGBA", (zero, nor.getchannel(0), zero, nor.getchannel(1))),
            "specular": Image.merge("RGBA", (zero, Image.new("L", col.size, 56), metal, gloss))}
    for kind, im in maps.items():
        path.with_name(path.stem + "_" + kind + ".dds").write_bytes(dxt5_bytes(im))


def fit(path, doc, blob, armed, scale):
    try:
        data = surface(doc, blob)
    except quad.LandmarkError as error:
        raise Stop(f"cannot fit the horse: {error}. Use a standing horse with four separate hooves and +Y up") from error
    p, _, _, faces = data
    lm = quad.detect_landmarks(p)
    if lm.get("tail"):
        lm["hind_skin"] = hind_skin(p, faces, lm)
    trace_legs(p, lm)
    lm["saddle"] = seat(p, faces, lm)
    treads = irons(p, lm)
    layout = quad.build_layout(lm)
    mesh, treads, vertices = write(path, layout, data, treads, pdx_deform.load_mesh(armed), scale)
    textures(doc, blob, path)
    return mesh, layout, treads, vertices
