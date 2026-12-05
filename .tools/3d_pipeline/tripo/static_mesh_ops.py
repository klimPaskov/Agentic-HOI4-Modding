"""Surface cleanup of the static-model route, on a bmesh in Blender (`tripo/static_model_blender.py` uses them).

- `remove_slivers`: needle slivers and tiny loose open flakes (`lib.static_kinds.needle_triangles`, `loose_flakes`) go.
- `thicken_cards`: flat one-sided cards (`lib.static_kinds.flat_cards`) are solidified, centred on the sheet, as thick as
  `lib.static_kinds.card_thickness` allows, and marked in the deform layer's group `CARD_GROUP`.
- `card_cost`: the triangles `thicken_cards` will add, for the triangle budget.
- `patch_deck`: the holes in a ship's deck get the sheets of `lib.static_deck` in the deck's own planking.
- `crease_shading`: on the Blender mesh, shading normals that never lean past the crease angle from their own face.

`size` is the model's size (its largest side). The rules themselves are in `lib/static_kinds.py`, where the tests reach them.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import bmesh
import numpy as np
from mathutils import Vector

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
if str(PIPELINE_ROOT) not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT))

from lib import static_deck
from lib import static_kinds as sk

CARD_GROUP = 0  # the vertex group index that marks thickened cards until the last reduction
CREASE_DEGREES = 40.0  # faces meeting at more than this shade apart (kit rule, the route's smooth-by-angle limit)


def bm_arrays(bm):
    """A triangulated bmesh's vertex positions and triangles (indices into them), in bmesh order."""

    bm.verts.index_update()
    bm.faces.index_update()
    points = np.array([v.co[:] for v in bm.verts]) if len(bm.verts) else np.zeros((0, 3))
    triangles = np.array([[v.index for v in f.verts] for f in bm.faces], dtype=np.int64).reshape(-1, 3)
    return points, triangles


CAP_LAYER = "hole_cap"  # the face layer that marks what the hole closing made


def _caps(bm):
    layer = bm.faces.layers.int.get(CAP_LAYER)
    return np.array([bool(layer is not None and f[layer]) for f in bm.faces], dtype=bool)


def sink_doubled_caps(bm) -> int:
    """Move the hole caps that lie on a sheet's own surface (`lib.static_deck.doubled_caps`) just behind it, on their own
    vertices, and say how many."""

    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    points, triangles = bm_arrays(bm)
    bm.faces.ensure_lookup_table()
    depths = {bm.faces[f]: depth for f, depth in static_deck.doubled_caps(points, triangles, _caps(bm)).items()}
    left = set(depths)
    while left:  # one cap's triangles move together
        group, queue = [], [left.pop()]
        while queue:
            face = queue.pop()
            group.append(face)
            for edge in face.edges:
                for other in edge.link_faces:
                    if other in left:
                        left.remove(other)
                        queue.append(other)
        depth = max(depths[face] for face in group)
        for face in group:
            face.normal_update()
        away = sum((face.normal * face.calc_area() for face in group), Vector((0, 0, 0))).normalized()
        split = bmesh.ops.split(bm, geom=group)["geom"]
        for vert in [g for g in split if isinstance(g, bmesh.types.BMVert)]:
            vert.co -= away * depth
    return len(depths)


def patch_deck(bm) -> dict:
    """Close the holes a player sees through in a ship's deck with `lib.static_deck`'s sheets, and say what was closed.
    The bmesh is placed as the game takes it (z-up, the waterline at z 0)."""

    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    points, triangles = bm_arrays(bm)
    uv_layer = bm.loops.layers.uv.active
    uvs = None
    if uv_layer is not None:
        uvs = np.array([[loop[uv_layer].uv[:] for loop in face.loops] for face in bm.faces]).reshape(-1, 3, 2)
    capped = _caps(bm)
    planked = 0
    if uv_layer is not None:
        mapped = static_deck.planked_caps(points, triangles, uvs, capped)
        bm.faces.ensure_lookup_table()
        for index, corners in mapped.items():
            for loop, uv in zip(bm.faces[index].loops, corners):
                loop[uv_layer].uv = (float(uv[0]), float(uv[1]))
            uvs[index] = corners
        planked = len(mapped)
    vertices, faces, vertex_uvs, report = static_deck.deck_patches(points, triangles, uvs, capped)
    report["planked_caps"] = planked
    new = [bm.verts.new(tuple(float(v) for v in vertex)) for vertex in vertices]
    for corners in faces:
        face = bm.faces.new([new[i] for i in corners])
        face.normal_update()
        if uv_layer is not None:
            for loop, i in zip(face.loops, corners):
                loop[uv_layer].uv = (float(vertex_uvs[i][0]), float(vertex_uvs[i][1]))
    return report


def cut_webs(bm) -> int:
    """Delete the webs `sk.rigging_defects` finds on this bmesh, and say how many. The route cuts a ship's webs before
    anything is measured, but closing small holes can span the gap between two rigging strands and put a web back."""

    bm.verts.index_update()
    corners = bm.calc_loop_triangles()
    points = np.array([v.co[:] for v in bm.verts])
    triangles = np.array([[loop.vert.index for loop in corner] for corner in corners], dtype=np.int64)
    _loops, webs, _count = sk.rigging_defects(points, triangles)
    faces = list({corners[i][0].face for i in webs})
    if faces:
        bmesh.ops.delete(bm, geom=faces, context="FACES")
    return len(faces)


def remove_slivers(bm, size):
    """Needle slivers sticking out of a surface (`sk.needle_triangles`, removed a round at a time while any are left,
    since taking one off can leave the next) and tiny loose open flakes (`sk.loose_flakes`) are deleted. A reviewer saw
    them on a Smart Mesh tank as thin stray spikes along the hull, the glacis, the skirts and the rear deck."""

    points, triangles = bm_arrays(bm)
    open_before = sk.open_edge_count(triangles)
    triangles_before = len(triangles)
    needles = 0
    for _ in range(4):
        points, triangles = bm_arrays(bm)
        found = sk.needle_triangles(points, triangles, size)
        if not found:
            break
        faces = list(bm.faces)
        bmesh.ops.delete(bm, geom=[faces[i] for i in found], context="FACES")
        needles += len(found)
    points, triangles = bm_arrays(bm)
    flakes = sk.loose_flakes(points, triangles, size)
    faces = list(bm.faces)
    doomed = [faces[i] for piece in flakes for i in piece]
    if doomed:
        bmesh.ops.delete(bm, geom=doomed, context="FACES")
    points, triangles = bm_arrays(bm)
    return {"needles_removed": needles, "flakes_removed": len(flakes), "flake_triangles": len(doomed), "triangles_before": triangles_before,
            "triangles_after": len(triangles), "open_edges_before": open_before, "open_edges_after": sk.open_edge_count(triangles)}


HULL_PIECE_SHARE = 0.10  # a piece whose bounding box diagonal is at most this share of the model's is small (kit rule: a bolt, a hook, a fitting)
HULL_BOX_FILL = 0.6  # a hull filling less than this share of the piece's oriented bounding box is a wedge, so the box stands in (kit rule: fittings are boxes)
HULL_PLATE_FLAT = 0.2  # a piece thinner than this share of its longest side is a plate: its hull (a slanted wedge) stands in only above HULL_PLATE_FILL
HULL_PLATE_FILL = 0.75
HULL_BOX_GROWTH = 1.5  # a box stands in only when its volume is at most this times the piece's own: a box never sticks out of the surface the piece sat on
HULL_AXIS_COS = math.cos(math.radians(20.0))
HULL_PIECE_CONVEX = (0.9, 1.05)  # a small closed piece whose volume is outside this share of its convex hull's is crumpled (kit rule)


def _nearest_uv(faces, samples, uv_layer):
    """Each face takes the UV of the nearest sample (centre, normal, uv) that faces the same way."""

    for f in faces:
        centre, normal = f.calc_center_median(), f.normal
        best = min(samples, key=lambda s: (s[0] - centre).length * (1.0 if s[1].dot(normal) > 0 else 4.0))
        if uv_layer and best[2] is not None:
            for loop in f.loops:
                loop[uv_layer].uv = (float(best[2][0]), float(best[2][1]))


def _box_corners(mid, axes, spans):
    """The eight corners of the oriented box (axes through mid) that holds spans, the points' coordinates along the axes."""

    lo, hi = spans.min(axis=0), spans.max(axis=0)
    return [mid + np.array([x, y, z]) @ axes for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]


def _gear_test(points, triangles, wheel_rule):
    """A function telling whether a piece (its bmesh vertices) is moving gear: a track run, or a piece mostly made of a wheel's
    vertices and lying within 1.5 radii of its axle (`sk.running_gear`). Without a rule nothing is."""

    if not wheel_rule:
        return lambda verts: False
    found = sk.running_gear(points, triangles, wheel_rule)
    wheels = [({int(i) for i in w["vertices"]}, np.array(w["centre"][1:]), float(w["radius"])) for w in found["wheels"]]
    tracks = {int(i) for i in found["tracks"]}

    def moving(verts):
        index = {v.index for v in verts}
        centre = np.array([[v.co.y, v.co.z] for v in verts]).mean(axis=0)
        return index <= tracks or any(len(index & ws) * 2 >= len(index) and np.linalg.norm(centre - c) <= 1.5 * r for ws, c, r in wheels)

    return moving


def hull_crumpled_pieces(bm, wheel_rule=None):
    """Small separate pieces whose surface is crumpled (their volume is not within `HULL_PIECE_CONVEX` of their convex
    hull's, or they are not closed) become their convex hull, in the colour they had. A Smart Mesh tank's small fittings
    (tow hooks, brackets) come out of the reduction as lumps of scattered facets: a reviewer saw "a crumpled blob under the
    rear deck". The hull's faces take the UV (one texel) of the nearest of the piece's own faces facing the same way.
    A wheel, sprocket, idler or track run (`sk.running_gear` with `wheel_rule`) is moving gear and is never boxed (its hull may stand in, as before: a lump welded to a wheel's bracket
    passes for gear by position, and leaving it crumpled fails UNIT-INSIDE-OUT), and
    a box replaces a piece only when it is at most `HULL_BOX_GROWTH` times the piece's own volume (else the hull stands in).
    Returns what was replaced."""

    points, triangles = bm_arrays(bm)
    is_moving = _gear_test(points, triangles, wheel_rule)
    faces = list(bm.faces)
    uv_layer = bm.loops.layers.uv.active
    replaced = []
    groups = [[faces[i] for i in piece] for piece in sk.small_pieces(points, triangles, HULL_PIECE_SHARE)]
    for group in groups:
        closed = all(len(e.link_faces) == 2 for f in group for e in f.edges)
        if not closed:
            continue  # an open sheet is not a crumpled solid
        verts = list({v for f in group for v in f.verts})
        moving = is_moving(verts)
        scratch = bmesh.new()
        copies = {v: scratch.verts.new(v.co) for v in verts}
        hull = bmesh.ops.convex_hull(scratch, input=list(copies.values()))
        for f in [g for g in hull["geom_interior"] if isinstance(g, bmesh.types.BMFace)]:
            scratch.faces.remove(f)
        hull_faces = [f for f in scratch.faces]
        if not hull_faces:
            scratch.free()
            continue
        hull_volume = abs(scratch.calc_volume(signed=False)) if hasattr(scratch, "calc_volume") else 0.0
        hv = np.array([v.co[:] for v in verts])
        mid = hv.mean(axis=0)
        axes = np.linalg.svd(hv - mid, full_matrices=False)[2]
        spans = (hv - mid) @ axes.T
        extent = spans.max(axis=0) - spans.min(axis=0)
        obb_volume = float(np.prod(extent))
        centre_at = [round(float(x), 3) for x in mid]
        scratch.free()
        own_volume = abs(sum(f.calc_area() * (f.calc_center_median().dot(f.normal)) for f in group)) / 3.0
        ratio = own_volume / hull_volume if hull_volume > 1e-12 else 1.0
        low, high = HULL_PIECE_CONVEX
        fill = hull_volume / obb_volume if obb_volume > 1e-12 else 1.0
        if low <= ratio <= high:
            continue
        samples = [(f.calc_center_median().copy(), f.normal.copy(), np.mean([l[uv_layer].uv[:] for l in f.loops], axis=0) if uv_layer else None) for f in group]
        bmesh.ops.delete(bm, geom=group, context="FACES_ONLY")
        flat = bool(extent.min() < HULL_PLATE_FLAT * extent.max())
        boxed = bool((fill < HULL_BOX_FILL or (flat and fill < HULL_PLATE_FILL)) and obb_volume <= HULL_BOX_GROWTH * own_volume and not moving)
        if boxed:
            corners = _box_corners(mid, axes, spans)
            bmesh.ops.delete(bm, geom=[v for v in verts if v.is_valid], context="VERTS")
            verts = [bm.verts.new(Vector(c.tolist())) for c in corners]
        made = bmesh.ops.convex_hull(bm, input=verts)
        bmesh.ops.delete(bm, geom=[g for g in made["geom_interior"] if isinstance(g, bmesh.types.BMVert)], context="VERTS")
        bmesh.ops.delete(bm, geom=[e for e in {e for v in verts if v.is_valid for e in v.link_edges} if not e.link_faces], context="EDGES")
        _nearest_uv({f for v in verts if v.is_valid for f in v.link_faces}, samples, uv_layer)
        replaced.append({"triangles": len(group), "volume_share": round(float(ratio), 3), "box": boxed, "hull_volume": float(hull_volume), "obb_volume": obb_volume, "own_volume": float(own_volume), "centre": centre_at, "extent": [round(float(x), 4) for x in extent]})
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    return {"pieces": len(replaced), "replaced": replaced}


def double_inside_out_walls(bm):
    """Each wall that faces into the model (`sk.inside_out_walls`) gets a reversed copy, so it shows from the outside too.
    Returns the count."""

    points, triangles = bm_arrays(bm)
    found = sk.inside_out_walls(points, triangles)
    faces = list(bm.faces)
    walls = [faces[i] for i in found]
    if walls:
        copies = [g for g in bmesh.ops.duplicate(bm, geom=walls)["geom"] if isinstance(g, bmesh.types.BMFace)]
        bmesh.ops.reverse_faces(bm, faces=copies)
    return {"walls": len(walls)}


CARD_MITRE = 2.0  # a thickened card's new vertex lies at most this many thicknesses from the sheet (a mitre limit)


def _limit_spikes(added, sheet, thickness):
    """Pull back the vertices the solidify shot far off the sheet. It offsets each vertex along its normal, longer the
    sharper the sheet bends there, with no limit: where a card folds back on itself or two of its faces are turned against
    each other, one vertex lands many thicknesses away (a Smart Mesh cog's bow got a spike half a unit long, which made
    the ship 3 % too long for STATIC-SIZE). Such a vertex is put one thickness from the nearest point of the sheet, the same
    way. Returns the count."""

    pulled = 0
    for v in added:
        nearest = min(sheet, key=lambda p: (v.co - p).length_squared)
        offset = v.co - nearest
        if offset.length > CARD_MITRE * thickness:
            v.co = nearest + offset.normalized() * thickness
            pulled += 1
    return pulled


def line_long_rims(bm, limit, room, rounds=4):
    """Give every one-sided sheet on an open rim longer than `limit` edges a back side: a reversed copy of its faces, on
    the same points (`sk.long_rim_faces`). The flat sheet round each rim face is lined too while that fits `room`
    triangles; otherwise only the faces on the rim are. Rounds repeat while a long rim is left (a copy can leave a
    shorter chain that still joins). Returns what was done; `longest_after` is the longest open rim left."""

    added = {"rim_faces": 0, "sheet_faces": 0}
    longest_before = None
    longest = 0
    for _ in range(rounds):
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
        points, triangles = bm_arrays(bm)
        rim, sheet, longest = sk.long_rim_faces(points, triangles, limit)
        longest_before = longest if longest_before is None else longest_before
        if not rim or len(rim) > room:
            break
        chosen = rim + sheet if len(rim) + len(sheet) <= room else rim
        faces = list(bm.faces)
        copies = [g for g in bmesh.ops.duplicate(bm, geom=[faces[i] for i in chosen])["geom"] if isinstance(g, bmesh.types.BMFace)]
        bmesh.ops.reverse_faces(bm, faces=copies)
        room -= len(chosen)
        added["rim_faces"] += len(rim)
        added["sheet_faces"] += len(chosen) - len(rim)
    points, triangles = bm_arrays(bm)
    return {"limit": limit, "longest_before": longest_before, "longest_after": sk.long_rim_faces(points, triangles, limit)[2], **added}


def thicken_cards(bm, size):
    """Flat one-sided cards (`sk.flat_cards`: a drive sprocket, a bogie arm modelled as one open sheet) are given a
    thickness (`sk.card_thickness`, bounded by the gap to their neighbours), centred on the sheet, so they are no
    longer paper cutouts with open rims. The new rim faces take one colour from the rim (as a cap does)."""

    # the deform layer first: adding a layer reallocates the vertex data, which removes every vertex reference taken before
    deform = bm.verts.layers.deform.verify()
    points, triangles = bm_arrays(bm)
    cards = sk.flat_cards(points, triangles, size)
    faces = list(bm.faces)
    uv_layer = bm.loops.layers.uv.active
    done = []
    for card in cards:
        thickness = sk.card_thickness(card, points, triangles, size)
        own = [faces[i] for i in card["triangles"]]
        if thickness <= 1e-6 * size or not all(f.is_valid for f in own):
            done.append({"triangles": len(own), "thickness": 0.0})
            continue
        before_verts = {v for f in own for v in f.verts}
        before_faces = set(bm.faces)
        sheet = [v.co.copy() for v in before_verts]
        bmesh.ops.solidify(bm, geom=own, thickness=thickness)
        new_faces = [f for f in bm.faces if f not in before_faces]
        shell = before_verts | {v for f in new_faces for v in f.verts}
        added = [v for v in shell if v not in before_verts]
        pulled = _limit_spikes(added, sheet, thickness)
        if added:
            # solidify offsets one way; the shell is moved back by half, so the card's middle stays where Tripo put it
            shift = (sum((v.co for v in added), Vector()) / len(added) - sum((v.co for v in before_verts), Vector()) / len(before_verts)) / 2
            for v in shell:
                v.co -= shift
        if uv_layer is not None:
            for face in new_faces:
                if all(v in before_verts for v in face.verts) or not any(v in before_verts for v in face.verts):
                    continue  # the sheet's own two sides keep their texture; only the rim faces are one colour
                first = face.loops[0][uv_layer].uv.copy()
                for loop in face.loops:
                    loop[uv_layer].uv = first
        for v in shell:
            v[deform][CARD_GROUP] = 1.0  # the reduction after the cuts leaves these alone (its shortest edges are their rims)
        done.append({"triangles": len(own), "thickness": round(thickness, 4), "faces_added": len(new_faces), "spikes_pulled_in": pulled})
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    points, triangles = bm_arrays(bm)
    return {"cards": done, "thickened": sum(1 for c in done if c["thickness"] > 0), "open_edges_after": sk.open_edge_count(triangles)}


def _corner_leans(mesh, limit):
    """Per polygon, whether any of its corners' shading normals leans more than `limit` (a cosine) from its normal."""

    corner = mesh.corner_normals
    return [any(corner[i].vector.dot(p.normal) < limit for i in p.loop_indices) for p in mesh.polygons]


def _clear_custom_normals(mesh):
    """Drop custom split normals (a glTF import sets the file's own normals as custom ones). True when there were any."""

    if not mesh.has_custom_normals:
        return False
    layer = mesh.attributes.get("custom_normal")
    if layer is not None:
        mesh.attributes.remove(layer)
    if mesh.has_custom_normals:
        mesh.normals_split_custom_set([(0.0, 0.0, 0.0)] * len(mesh.loops))  # zero keeps Blender's own normal
    return True


def crease_shading(mesh, degrees=CREASE_DEGREES, flat=()):
    """Shading normals that never lean past the crease angle from their own face, on a mesh shaded smooth by angle.

    0. The normals the GLB brought (a glTF import keeps them as custom normals) are dropped. Tripo writes one smooth
       normal a vertex, averaged across hard corners, and the weld averaged them further: on a Smart Mesh tank, factory
       and landmark 75 to 82 % of the exported surface had a corner leaning past 45 degrees from its face.
    1. An edge is sharp where its faces meet at more than `degrees`, and wherever smoothing across it is not defined:
       an edge with one face or more than two, or one of whose faces has no area.
    2. A face with a corner whose normal still leans more than `degrees` from the face (a smooth fan that wraps round a
       tip or a fold, mixing faces that point apart) is shaded flat: its edges are sharp and its corners take its
       normal. So are the `flat` polygons (indices).
    A reviewer saw such leaning corners as smeared streaks and an X across a plain wall (the Smart Mesh factory's annex)
    and as a cone on a flat lid (a tank's empty turret ring). Returns what was found and changed."""

    limit = math.cos(math.radians(degrees))
    # the GLB's own normals (Tripo writes one smooth normal a vertex, averaged across hard corners) go first
    imported_leaning = int(sum(_corner_leans(mesh, limit))) if mesh.has_custom_normals else 0
    imported = _clear_custom_normals(mesh)
    polygons = mesh.polygons
    tiny = 1e-12 * max(1.0, max((p.area for p in polygons), default=1.0))
    faces_of = {}
    for p in polygons:
        for key in p.edge_keys:
            faces_of.setdefault(key, []).append(p.index)
    sharp = set()
    for key, faces in faces_of.items():
        if len(faces) != 2 or any(polygons[f].area <= tiny for f in faces) or polygons[faces[0]].normal.dot(polygons[faces[1]].normal) < limit:
            sharp.add(key)
    for edge in mesh.edges:
        edge.use_edge_sharp = tuple(sorted(edge.vertices)) in sharp
    mesh.update()
    leaning = _corner_leans(mesh, limit)
    flat_faces = set(int(i) for i in flat) | {i for i, lean in enumerate(leaning) if lean}
    keys = {key for i in flat_faces for key in polygons[i].edge_keys}
    for edge in mesh.edges:
        if tuple(sorted(edge.vertices)) in keys:
            edge.use_edge_sharp = True
    mesh.update()
    corner = [c.vector.copy() for c in mesh.corner_normals]
    for i in flat_faces:
        for loop in polygons[i].loop_indices:
            corner[loop] = polygons[i].normal.copy()
    mesh.normals_split_custom_set(corner)
    after = _corner_leans(mesh, limit)
    return {"crease_degrees": degrees, "imported_normals_cleared": imported, "faces_leaning_imported": imported_leaning,
            "sharp_edges": sum(1 for e in mesh.edges if e.use_edge_sharp), "faces_leaning": int(sum(leaning)),
            "faces_shaded_flat": len(flat_faces), "faces_leaning_after": int(sum(after))}


def card_cost(bm, size):
    """The triangles thickening the cards will add (each sheet's triangles again, two a rim edge), for the budget."""

    points, triangles = bm_arrays(bm)
    cost = 0
    for card in sk.flat_cards(points, triangles, size):
        chosen = triangles[card["triangles"]]
        rim = sum(1 for faces in sk._edge_faces(chosen).values() if len(faces) == 1)
        cost += len(chosen) + 2 * rim
    return cost


SNAP_SHARE = 0.0025
"""A reduced vertex farther than this share of the model's size from the source surface is moved back onto it."""
SNAP_UV_REACH = 0.05
"""A moved corner takes the source's UV at its new place only when that UV is this close to its old one (else it is
across a seam, where the source's UV belongs to the other island, and the old UV stays)."""


def _source_trees(source, layer_name):
    """One BVH tree per source part (by the part face attribute, or one for a model in one piece), with each tree's
    triangles' corner positions and UVs for the UV lookup."""

    from mathutils.bvhtree import BVHTree

    bm = bmesh.new()
    bm.from_mesh(source)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    layer = bm.faces.layers.int.get(layer_name)
    uv_layer = bm.loops.layers.uv.active
    groups = {}
    for face in bm.faces:
        groups.setdefault(face[layer] if layer is not None else 0, []).append(face)
    trees = {}
    for part, faces in groups.items():
        verts = sorted({v for f in faces for v in f.verts}, key=lambda v: v.index)
        index = {v: i for i, v in enumerate(verts)}
        polygons = [[index[v] for v in f.verts] for f in faces]
        corners = np.array([[list(v.co) for v in f.verts] for f in faces])
        uvs = np.array([[list(loop[uv_layer].uv) for loop in f.loops] for f in faces]) if uv_layer is not None else None
        trees[part] = (BVHTree.FromPolygons([v.co.copy() for v in verts], polygons), corners, uvs)
    bm.free()
    return trees


def _barycentric(p, corners):
    a, b, c = corners
    v0, v1, v2 = b - a, c - a, p - a
    d00, d01, d11, d20, d21 = v0 @ v0, v0 @ v1, v1 @ v1, v2 @ v0, v2 @ v1
    denom = d00 * d11 - d01 * d01
    if abs(denom) < 1e-20:
        return np.array([1.0, 0.0, 0.0])
    v = (d11 * d20 - d01 * d21) / denom
    w = (d00 * d21 - d01 * d20) / denom
    return np.array([1.0 - v - w, v, w])


def snap_to_source(bm, source, size, layer_name, share=SNAP_SHARE):
    """Move each vertex the reduction left farther than `share` of `size` from the source surface (`source`, the mesh
    before the reduction) back onto the nearest point of its own part's source surface. A collapse puts a merged vertex
    where its error quadric is least, which on a generated model's dense running gear can be well off the surface: a
    reviewer saw the result as spikes and crumpled shards on the bogies and the turret roof. The triangles stay as
    they are, so nothing is removed and the budget is kept; the moved corners take the source's UV at their new place
    when it is near their old one. Returns how many vertices moved, and the largest and median distances before and
    after (as shares of `size`)."""

    trees = _source_trees(source, layer_name)
    layer = bm.faces.layers.int.get(layer_name)
    uv_layer = bm.loops.layers.uv.active
    limit = share * size
    before, after, moved, uv_kept = [], [], 0, 0
    for vert in bm.verts:
        parts = {f[layer] for f in vert.link_faces} if layer is not None else set(trees)
        found = [trees[p][0].find_nearest(vert.co) + (p,) for p in parts if p in trees]
        found = [f for f in found if f[0] is not None]
        if not found:
            continue
        location, _normal, triangle, distance, part = min(found, key=lambda f: f[3])
        before.append(distance)
        if distance <= limit:
            after.append(distance)
            continue
        vert.co = location
        moved += 1
        after.append(0.0)
        _tree, corners, uvs = trees[part]
        if uv_layer is None or uvs is None:
            continue
        weights = _barycentric(np.array(location), corners[triangle])
        new_uv = weights @ uvs[triangle]
        for loop in vert.link_loops:
            old = np.array(loop[uv_layer].uv)
            if np.linalg.norm(new_uv - old) <= SNAP_UV_REACH:
                loop[uv_layer].uv = Vector(new_uv)
            else:
                uv_kept += 1
    shares = lambda values: (round(float(np.max(values)) / size, 5), round(float(np.median(values)) / size, 6)) if values else (0.0, 0.0)
    return {"moved": moved, "share": share, "uv_kept_across_seams": uv_kept,
            "before_max_median": shares(before), "after_max_median": shares(after)}
