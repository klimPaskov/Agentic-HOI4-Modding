"""Blender side of `repair_unit.py`: repair an exported unit's mesh and export it again. Do not run directly.

blender -b --python repair_mesh.py -- <request.json>

The request names the input `.mesh`, the output `.mesh`, the repairs to run and the bridge hop
distance. The skeleton, bone order, skin of every untouched vertex, materials, shapes and
locators are kept, so the unit's existing `.anim` files still play on the repaired mesh.

Repairs, each optional and run in this order:
- `winding`: make every connected surface face one way, outward for closed parts
  (`bmesh.ops.recalc_face_normals`). The game culls back faces, so a flipped triangle is a hole
  from one side.
- `bridges`: delete the faces that fuse body parts that move apart (an edge whose two vertices
  follow bones `hops` or more parent steps apart, with neither blending the other's bone, and
  whose two sides come apart once the faces are gone), then close each opened loop on both sides. A side smaller than
  `SPECK_SHARE` of the vertices is a mis-weighted speck, not a part: it takes the weights across its bridge and is not cut.
  Skinning tears such faces into spikes and webs in every clip. A bridge inside one continuous
  skin (the two sides still connect through the rest of the mesh) is kept and reported as a
  weight seam: it needs blended weights, not a cut.
- `holes`: close open loops of at most `max_hole_edges` edges. With `winding`, a rim flap left after the holes (a triangle that walks an
  edge the same way as its neighbour and has an open edge of its own, `lib/pdx_deform.flap_triangles`) is then dropped.
- `weights`: blend existing weights across each weight seam and each leg seam named in
  `leg_seam_pairs` (bone pairs found by `lib/pdx_motion.seam_edges`), then keep four influences.
- `normals`: runs last, after `winding` and `holes`. A stored corner normal that points against its own
  face (winding flipped the face, the stored normal did not follow) takes the normal of its vertex on the
  welded copy, the angle-weighted average of the faces that share it, so split UV-seam corners agree.
  Where that average leans more than `LEAN_DEGREES` from the face (a hard edge, a box corner) the corner
  takes the face's own normal instead, so the repair never makes a corner STATIC-SHADING counts.
  Every other corner keeps its imported normal. Bones, weights, UVs and animations are not touched.

A cap takes its winding from the old faces next to it, and old faces are never turned by `holes`: only
`winding` turns them. A part that cannot be wound one way (the winding repair leaves it as it was) kept
its faces, but recalculating the whole part around a cap turned some of them and left their stored
normals pointing backwards (a total conversion mod's Guild Workshop, 0.75 % of its surface, 2026-11-24).

A `Collision` shape (a static model's selection box) is never repaired: it is only made smooth, so it exports its
8 corners again as vanilla's boxes do.

Every cap vertex is an existing boundary vertex, so caps inherit their neighbours' weights and no
new weight is invented. Imported corner normals are kept, and cap corners take the cap's face normal.
A JSON report lists what changed.
"""

import json
import math
import sys
from pathlib import Path

import addon_utils
import bmesh
import bpy

request = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
repairs = set(request["repairs"])
report = {"input": request["mesh"], "output": request["out"], "objects": {}}

for module in addon_utils.modules():
    if module.__name__.endswith("io_pdx_mesh"):
        addon_utils.enable(module.__name__, default_set=False)
        break
else:
    raise SystemExit("io_pdx_mesh is not installed for this Blender; run bootstrap_3d_workflow.py")

bpy.ops.wm.read_homefile(use_empty=True)
bpy.ops.io_pdx_mesh.import_mesh(filepath=request["mesh"], chk_locs=True)
scene = bpy.context.scene
rig = next((o for o in scene.objects if o.type == "ARMATURE"), None)


def bone_hops():
    if rig is None:
        return {}
    chains = {}
    for bone in rig.data.bones:
        chain, node = [], bone
        while node is not None:
            chain.append(node.name)
            node = node.parent
        chains[bone.name] = chain
    hops = {}
    for a, chain_a in chains.items():
        position = {name: i for i, name in enumerate(chain_a)}
        for b, chain_b in chains.items():
            common = next((i for i, name in enumerate(chain_b) if name in position), None)
            hops[a, b] = position[chain_b[common]] + common if common is not None else len(chains)
    return hops


HOPS = bone_hops()


def weights_of(obj, bm):
    """Vertex index -> {bone name: weight} from the deform layer."""

    layer = bm.verts.layers.deform.verify()
    names = {group.index: group.name for group in obj.vertex_groups}
    return {v.index: {names[g]: w for g, w in v[layer].items() if g in names and w > 0} for v in bm.verts}


def blend_seams(obj, bm, seams, rings, passes):
    """Blend the existing weights across each weight seam, so the skin bends over a band instead
    of tearing along one edge. Only vertices within `rings` edges of a seam change, and each takes
    a mix of its own and its neighbours' existing weights; no bone gains a vertex it was not near."""

    layer = bm.verts.layers.deform.verify()
    region = {v for e in seams for v in e.verts}
    frontier = set(region)
    for _ in range(rings):
        frontier = {n for v in frontier for e in v.link_edges for n in e.verts} - region
        region |= frontier
    for _ in range(passes):
        current = {v: dict(v[layer].items()) for v in region}
        for v in region:
            neighbours = [n for e in v.link_edges for n in e.verts if n is not v]
            mixed = {group: weight * 0.5 for group, weight in current[v].items()}
            for n in neighbours:
                for group, weight in (current.get(n) or dict(n[layer].items())).items():
                    mixed[group] = mixed.get(group, 0.0) + 0.5 * weight / len(neighbours)
            total = sum(mixed.values())
            if total <= 0:
                continue
            deform = v[layer]
            deform.clear()
            for group, weight in mixed.items():
                deform[group] = weight / total
    return len(region)


def limit_influences(obj, bm, limit):
    """Keep each vertex's `limit` strongest existing weights and normalize them; return the vertices changed."""

    layer = bm.verts.layers.deform.verify()
    changed = 0
    for v in bm.verts:
        items = sorted(v[layer].items(), key=lambda item: -item[1])
        kept = [(group, weight) for group, weight in items[:limit] if weight > 1e-4]
        total = sum(weight for _group, weight in kept)
        if len(kept) == len(items) and abs(total - 1.0) < 1e-4:
            continue
        deform = v[layer]
        deform.clear()
        for group, weight in kept:
            deform[group] = weight / total if total > 0 else weight
        changed += 1
    return changed


def bridge_edges(bm, weights):
    found = []
    for edge in bm.edges:
        a, b = (weights[v.index] for v in edge.verts)
        if not a or not b:
            continue
        bone_a, bone_b = max(a, key=a.get), max(b, key=b.get)
        if bone_a == bone_b or HOPS.get((bone_a, bone_b), 0) < request["hops"]:
            continue
        if max(b.get(bone_a, 0.0), a.get(bone_b, 0.0)) >= 0.1:
            continue
        found.append(edge)
    return found


def leg_seam_edges(bm, weights, pairs):
    """Edges between two legs' bones named in `pairs` whose vertices do not blend each other's bone."""

    wanted = {frozenset(pair) for pair in pairs}
    found = []
    for edge in bm.edges:
        a, b = (weights[v.index] for v in edge.verts)
        if not a or not b:
            continue
        bone_a, bone_b = max(a, key=a.get), max(b, key=b.get)
        if frozenset((bone_a, bone_b)) not in wanted:
            continue
        if max(b.get(bone_a, 0.0), a.get(bone_b, 0.0)) >= 0.1:
            continue
        found.append(edge)
    return found


def winding_conflicts(bm):
    """Manifold edges whose two faces walk them the same way: each shows a flipped face."""

    conflicts = 0
    for edge in bm.edges:
        if len(edge.link_faces) != 2:
            continue
        a, b = (next(c for c in face.loops if c.edge is edge) for face in edge.link_faces)
        conflicts += a.vert is b.vert
    return conflicts


def face_pieces(bm):
    """The faces of each piece connected through shared edges."""

    seen = set()
    pieces = []
    for start in bm.faces:
        if start in seen:
            continue
        seen.add(start)
        piece, stack = [], [start]
        while stack:
            face = stack.pop()
            piece.append(face)
            for edge in face.edges:
                for other in edge.link_faces:
                    if other not in seen:
                        seen.add(other)
                        stack.append(other)
        pieces.append(piece)
    return pieces


def piece_conflicts(edges):
    """winding_conflicts over the given edges."""

    conflicts = 0
    for edge in edges:
        if len(edge.link_faces) != 2:
            continue
        a, b = (next(c for c in face.loops if c.edge is edge) for face in edge.link_faces)
        conflicts += a.vert is b.vert
    return conflicts


def dominant(weights, vert):
    bones = weights[vert.index]
    return max(bones, key=bones.get) if bones else None


def bridge_pairs(edges, weights):
    pairs = {}
    for edge in edges:
        key = "-".join(sorted(dominant(weights, v) for v in edge.verts))
        pairs[key] = pairs.get(key, 0) + 1
    return pairs


# A side of a fusion with fewer than this share of the mesh's vertices (and at least SPECK_MIN of them) is no body part: it is a speck the rig
# weighted to a far bone, and cutting it off leaves it floating. The Tripo dragon's run 3 kept one triangle by a forefoot, weighted to the neck,
# that the cut left 2.3% of the height off the body (UNIT-LOOSE-PART, vanilla's parts stay within 2.0%). A Tripo light horse's tail strand
# lay against its left hock (76 vertices, 0.6% of the mesh): cut off and left on the tail's last bone it swung 15% of the height off the
# body in the death; bound to the leg it rests on it is hair lying against the hock. A real part the cut is for (an arm pressed into the
# hips) is several percent of the mesh.
SPECK_SHARE = 0.01
SPECK_MIN = 8


def _cut_components(bm, bridge_faces):
    """Union-find over the faces that are not bridge faces: (find, vertex count per root)."""

    parent = {}

    def find(v):
        parent.setdefault(v, v)
        while parent[v] is not v:
            parent[v] = parent[parent[v]]
            v = parent[v]
        return v

    for face in bm.faces:
        if face in bridge_faces:
            continue
        verts = list(face.verts)
        for other in verts[1:]:
            ra, rb = find(verts[0]), find(other)
            if ra is not rb:
                parent[ra] = rb
    sizes = {}
    for v in bm.verts:
        root = find(v)
        sizes[root] = sizes.get(root, 0) + 1
    return find, sizes


def rebind_specks(obj, bm, bridges):
    """Give each speck a bridge would cut off (`SPECK_SHARE`) the weights of the vertex across its bridge, so it moves with the part it
    rests on instead of being cut loose. Returns the number of vertices rebound."""

    bridge_faces = {f for e in bridges for f in e.link_faces}
    find, sizes = _cut_components(bm, bridge_faces)
    limit = max(SPECK_MIN, SPECK_SHARE * len(bm.verts))
    layer = bm.verts.layers.deform.verify()
    across = {}
    for edge in bridges:
        a, b = edge.verts
        ra, rb = find(a), find(b)
        if ra is rb:
            continue
        for outer, root, other in ((b, ra, rb), (a, rb, ra)):
            if sizes[root] < limit <= sizes[other]:
                across.setdefault(root, outer)
    rebound = 0
    for root, outer in across.items():
        source = dict(outer[layer].items())
        for v in bm.verts:
            if find(v) is root:
                deform = v[layer]
                deform.clear()
                for group, weight in source.items():
                    deform[group] = weight
                rebound += 1
    return rebound


def split_fusions(bm, bridges, weights):
    """Split bridge edges into fusions (cut them) and weight seams (keep them).

    A fusion joins two body parts that are separate once the joining faces are gone, such as an arm
    pressed into the hips. A weight seam sits inside one continuous skin, such as an elephant's ear
    root between head and shoulder: cutting it would open the skin, so it needs blended weights
    instead. Each cluster of bridge faces is a fusion when the vertices on its two sides are no
    longer connected through the rest of the mesh."""

    bridge_faces = {f for e in bridges for f in e.link_faces}
    parent = {}

    def find(v):
        parent.setdefault(v, v)
        while parent[v] is not v:
            parent[v] = parent[parent[v]]
            v = parent[v]
        return v

    for face in bm.faces:
        if face in bridge_faces:
            continue
        verts = list(face.verts)
        for other in verts[1:]:
            ra, rb = find(verts[0]), find(other)
            if ra is not rb:
                parent[ra] = rb
    fused, seams = [], []
    for edge in bridges:
        a, b = edge.verts
        (fused if find(a) is not find(b) else seams).append(edge)
    return fused, seams


def cap_loops(bm, edges, max_edges):
    """Close the open loops among `edges` that have at most `max_edges` edges (0: any size) and
    triangulate the caps. Returns the number of loops closed."""

    boundary = [e for e in edges if e.is_valid and e.is_boundary]
    if not boundary:
        return 0
    result = bmesh.ops.holes_fill(bm, edges=boundary, sides=max_edges)
    faces = list(result.get("faces", []))
    # holes_fill skips some loop shapes. Close what is left by walking each loop and making one
    # polygon over its own vertices.
    for loop in boundary_loops([e for e in boundary if e.is_valid and e.is_boundary]):
        if 3 <= len(loop) and (max_edges == 0 or len(loop) <= max_edges):
            try:
                faces.append(bm.faces.new(loop))
            except ValueError:
                continue  # a face over these vertices already exists
    faces = [f for f in faces if f.is_valid]
    if faces:
        result = bmesh.ops.triangulate(bm, faces=faces, quad_method="BEAUTY", ngon_method="BEAUTY")
        orient_caps(bm, set(result["faces"]))
    return len(faces)


def runs_forward(face, edge):
    """Whether `face` walks `edge` from its first vertex to its second."""

    for loop in face.loops:
        if loop.edge is edge:
            return loop.vert is edge.verts[0]
    return False


def orient_caps(bm, caps):
    """Wind every cap the way the old faces next to it run, without turning any old face.

    Two faces that share an edge are wound alike when they walk it in opposite directions. Caps that
    touch an old face follow it, the caps of a fan follow those, and a cap group that touches no old
    face is wound outward on its own."""

    caps = set(caps)
    if not caps:
        return
    oriented, frontier = set(), []
    for face in caps:
        for edge in face.edges:
            old = [other for other in edge.link_faces if other not in caps]
            if len(edge.link_faces) == 2 and len(old) == 1:
                if runs_forward(face, edge) == runs_forward(old[0], edge):
                    face.normal_flip()
                oriented.add(face)
                frontier.append(face)
                break
    while frontier:
        face = frontier.pop()
        for edge in list(face.edges):
            # Copy the faces first: a flip reverses the corners this walk would follow, and on a dense
            # cap fan the walk never ended (an hour in Blender on a 20,596-triangle figure, 2026-12-18).
            linked = list(edge.link_faces)
            if len(linked) != 2:
                continue
            for other in linked:
                if other in caps and other not in oriented:
                    if runs_forward(other, edge) == runs_forward(face, edge):
                        other.normal_flip()
                    oriented.add(other)
                    frontier.append(other)
    rest = [face for face in caps if face not in oriented]
    if rest:
        bmesh.ops.recalc_face_normals(bm, faces=rest)
    bm.normal_update()


def boundary_loops(edges):
    """Ordered vertex rings of the open loops formed by `edges`.

    Walks face corners around each vertex, so two loops that touch at one vertex come out as two
    rings instead of one figure eight."""

    remaining = {e for e in edges if e.is_valid and e.is_boundary}
    loops = []
    while remaining:
        edge = remaining.pop()
        corner = edge.link_loops[0]
        ring = [corner.vert]
        while True:
            step = corner.link_loop_next
            while not step.edge.is_boundary:
                step = step.link_loop_radial_next.link_loop_next
            if step.edge is edge or step.edge not in remaining:
                break
            remaining.discard(step.edge)
            ring.append(step.vert)
            corner = step
        loops.extend(_split_at_repeats(ring))
    return loops


def _split_at_repeats(ring):
    """Split a ring that passes a vertex twice into simple rings."""

    out, stack, position = [], [], {}
    for vert in ring:
        if vert in position:
            start = position[vert]
            out.append(stack[start:])
            for gone in stack[start + 1:]:
                position.pop(gone, None)
            stack = stack[: start + 1]
        else:
            position[vert] = len(stack)
            stack.append(vert)
    out.append(stack)
    return [simple for simple in out if len(simple) >= 3]


def is_collision(obj):
    """A static model's selection box: the game's `Collision` shader (io_pdx_mesh keeps it on the material)."""

    return "collision" in obj.name.lower() or any(slot.material and str(slot.material.get("shader", "")).lower() == "collision" for slot in obj.material_slots)


LEAN_DEGREES = 45.0  # STATIC-SHADING's limit (lib/static_kinds.SHADING_LEAN_DEGREES)
LEAN_COS = math.cos(math.radians(LEAN_DEGREES))

for obj in [o for o in scene.objects if o.type == "MESH"]:
    entry = {"triangles_before": len(obj.data.polygons)}
    if is_collision(obj):
        # io_pdx_mesh imports every face sharp, and a sharp box exports one vertex a corner of each face (24).
        # Smooth with no custom normals it exports its 8 corners again, as vanilla's selection boxes have.
        if "sharp_face" in obj.data.attributes:
            obj.data.attributes.remove(obj.data.attributes["sharp_face"])
        if "custom_normal" in obj.data.attributes:  # Blender 4.1 and later keep custom normals as this attribute
            obj.data.attributes.remove(obj.data.attributes["custom_normal"])
        entry["kept_as_imported"] = "collision shape"
        report["objects"][obj.name] = entry
        continue
    # io_pdx_mesh imports every face as sharp, so corner normals read back as flat face normals and
    # the exporter splits every corner: the unit would shade faceted. Clear the flag so the imported
    # smooth normals apply, then keep each corner's normal through the edits.
    if "sharp_face" in obj.data.attributes:
        obj.data.attributes.remove(obj.data.attributes["sharp_face"])
    corner_normals = [tuple(n.vector) for n in obj.data.corner_normals]
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    kept = bm.loops.layers.float_vector.new("kept_normal")
    corner = 0
    for face in bm.faces:
        for loop in face.loops:
            loop[kept] = corner_normals[corner]
            corner += 1
    height = max((max(v.co.z for v in bm.verts) - min(v.co.z for v in bm.verts)), 1e-6) if bm.verts else 1.0
    # Weld split seams (UVs and normals live on face corners, so nothing is lost), so surfaces connect.
    count = len(bm.verts)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=height * 1e-5)
    entry["welded_vertices"] = count - len(bm.verts)
    if "winding" in repairs:
        conflicts_before = winding_conflicts(bm)
        flipped = []
        unresolved = 0
        # Each connected piece on its own: one piece that cannot be wound one way (it folds through itself, or three
        # faces share an edge where a jacket meets the trousers) kept the whole figure's winding as it was, and a
        # tangled waist left 86 flipped edges on a figure whose other pieces wound cleanly (2026-12-18).
        for piece in face_pieces(bm):
            edges = {e for f in piece for e in f.edges}
            before_piece = piece_conflicts(edges)
            if not before_piece:
                continue
            normals = [f.normal.copy() for f in piece]
            bmesh.ops.recalc_face_normals(bm, faces=piece)
            bm.normal_update()
            turned = [f for f, n in zip(piece, normals) if f.normal.dot(n) < 0]
            if piece_conflicts(edges) >= before_piece:
                # this piece cannot be wound one way: keep its winding and report it
                for face in turned:
                    face.normal_flip()
                bm.normal_update()
                unresolved += before_piece
                continue
            flipped.extend(turned)
        if unresolved:
            # A piece that cannot be wound one way is cut along the edges where its faces still disagree (the vertices
            # stay where they are, so the cut does not show), and each side is wound on its own.
            folds = [e for e in bm.edges if len(e.link_faces) == 2 and piece_conflicts([e])]
            if folds:
                bmesh.ops.split_edges(bm, edges=folds)
                entry["fold_edges_cut"] = len(folds)
                unresolved = 0
                for piece in face_pieces(bm):
                    edges = {e for f in piece for e in f.edges}
                    before_piece = piece_conflicts(edges)
                    if not before_piece:
                        continue
                    normals = [f.normal.copy() for f in piece]
                    bmesh.ops.recalc_face_normals(bm, faces=piece)
                    bm.normal_update()
                    turned = [f for f, n in zip(piece, normals) if f.normal.dot(n) < 0]
                    if piece_conflicts(edges) >= before_piece:
                        for face in turned:
                            face.normal_flip()
                        bm.normal_update()
                        unresolved += before_piece
                        continue
                    flipped.extend(turned)
        conflicts_after = winding_conflicts(bm)
        if unresolved:
            entry["winding_unresolved"] = unresolved
        entry["faces_flipped"] = len(flipped)
        entry["winding_conflicts"] = [conflicts_before, conflicts_after]
    if "bridges" in repairs and rig is not None:
        bm.verts.ensure_lookup_table()
        weights = weights_of(obj, bm)
        bridges = bridge_edges(bm, weights)
        entry["speck_vertices_rebound"] = rebind_specks(obj, bm, bridges)
        if entry["speck_vertices_rebound"]:
            weights = weights_of(obj, bm)
            bridges = bridge_edges(bm, weights)
        fused, seams = split_fusions(bm, bridges, weights)
        faces = list({f for e in fused for f in e.link_faces})
        pairs = bridge_pairs(fused, weights)
        entry["weight_seams"] = bridge_pairs(seams, weights)
        loop_edges = {e for f in faces for e in f.edges}
        bmesh.ops.delete(bm, geom=faces, context="FACES_ONLY")
        # Edges that joined the two parts directly are now loose; drop them, keep both sides' rims.
        loose = [e for e in loop_edges if e.is_valid and not e.link_faces]
        bmesh.ops.delete(bm, geom=loose, context="EDGES")
        # A cut can open into an existing seam, so close every open loop that touches a cut vertex.
        cut = {v for e in loop_edges if e.is_valid for v in e.verts}
        touched = {v for loop in boundary_loops([e for e in bm.edges if e.is_boundary]) if cut & set(loop) for v in loop}
        rims = [e for e in bm.edges if e.is_boundary and (e.verts[0] in touched or e.verts[0] in cut)]
        entry.update({"bridge_edges": len(fused), "bridge_faces_removed": len(faces), "bridge_pairs": pairs,
                      "caps": cap_loops(bm, rims, 0)})  # a cut rim is always closed, whatever its size
    if "holes" in repairs:
        entry["holes_closed"] = cap_loops(bm, list(bm.edges), request["max_hole_edges"])
        over = request.get("cap_over_edges")
        if over:
            # An open rim longer than any vanilla unit's (a jacket hem of 61 edges at the waist, 2026-12-18) fails
            # UNIT-HOLE whatever it is: it gets a cap, which sits inside the garment where the camera does not reach.
            long_verts = {v for loop in boundary_loops([e for e in bm.edges if e.is_boundary]) if len(loop) > over for v in loop}
            rims = [e for e in bm.edges if e.is_boundary and e.verts[0] in long_verts and e.verts[1] in long_verts]
            entry["long_loops_capped"] = cap_loops(bm, rims, 0) if rims else 0
    if "winding" in repairs:
        # A rim flap the cut folds left (it walks an edge the same way as its neighbour and has an open edge of its own) is dropped:
        # no winding of it agrees with both neighbours (the ents' crown, 2026-12-19). lib/pdx_deform.flap_triangles picks them on the
        # welded surface, as the check counts flips.
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import numpy as np
        from lib.pdx_deform import flap_triangles

        bm.verts.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        triangles = [f for f in bm.faces if len(f.verts) == 3]
        if triangles:
            flaps = flap_triangles(np.array([tuple(v.co) for v in bm.verts]), np.array([[v.index for v in f.verts] for f in triangles]),
                                   height * 1e-5)
            if len(flaps):
                bmesh.ops.delete(bm, geom=[triangles[i] for i in flaps], context="FACES_ONLY")
                loose = [e for e in bm.edges if not e.link_faces]
                if loose:
                    bmesh.ops.delete(bm, geom=loose, context="EDGES")
                loose_verts = [v for v in bm.verts if not v.link_faces]
                if loose_verts:
                    bmesh.ops.delete(bm, geom=loose_verts, context="VERTS")
            entry["rim_flaps_removed"] = int(len(flaps))
    if "weights" in repairs and rig is not None:
        bm.verts.ensure_lookup_table()
        weights = weights_of(obj, bm)
        _fused, seams = split_fusions(bm, bridge_edges(bm, weights), weights)
        legs = leg_seam_edges(bm, weights, request.get("leg_seam_pairs") or [])
        entry["leg_seam_edges"] = len(legs)
        entry["seam_vertices_blended"] = blend_seams(obj, bm, seams + legs, request["seam_rings"], request["seam_passes"])
        entry["influences_limited"] = limit_influences(obj, bm, 4)
    if "normals" in repairs:
        bm.normal_update()
        replaced = 0
        for face in bm.faces:
            for loop in face.loops:
                stored = loop[kept]
                if stored.length >= 0.5 and stored.dot(face.normal) < 0:
                    vertex_normal = loop.vert.normal.copy()
                    loop[kept] = vertex_normal if vertex_normal.dot(face.normal) > LEAN_COS else face.normal.copy()
                    replaced += 1
        entry["normal_corners_recalculated"] = replaced
    open_edges = [e for e in bm.edges if e.is_boundary]
    entry["open_edges_after"] = len(open_edges)
    entry["open_junctions_after"] = sum(1 for v in {v for e in open_edges for v in e.verts} if sum(1 for e in v.link_edges if e.is_boundary) > 2)
    entry["open_loops_after"] = sorted((len(loop) for loop in boundary_loops(open_edges)), reverse=True)[:10]
    for face in bm.faces:
        for loop in face.loops:
            if loop[kept].length < 0.5:  # a cap corner: no imported normal
                loop[kept] = face.normal
    bm.to_mesh(obj.data)
    bm.free()
    attribute = obj.data.attributes["kept_normal"]
    normals = [tuple(value.vector) for value in attribute.data]
    obj.data.attributes.remove(attribute)
    obj.data.normals_split_custom_set(normals)
    obj.data.update()
    entry["triangles_after"] = len(obj.data.polygons)
    report["objects"][obj.name] = entry

Path(request["out"]).parent.mkdir(parents=True, exist_ok=True)
bpy.ops.io_pdx_mesh.export_mesh(filepath=request["out"], chk_mesh=True, chk_skel=True, chk_locs=True, chk_selected=False)
Path(request["report"]).write_text(json.dumps(report, indent=1), encoding="utf-8")
print("REPAIR_DONE", request["out"])
