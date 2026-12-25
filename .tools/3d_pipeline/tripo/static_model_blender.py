"""Blender stage of the static-model route: one Tripo GLB to a HOI4 `.mesh` and its role `.anim` files.

Run by `tripo/static_model.py`, never by hand::

    blender -b --factory-startup --python static_model_blender.py -- <request.json>

The request carries the kind's contract (`config/static_kinds.json`), the vanilla role clips as each bone's
motion relative to its parent (`lib.static_kinds.local_motion`), and where to write. In order:

1. Imports the GLB, joins its meshes, turns it so the front faces -y (`facing_quarter_turns`, or the job's `front`)
   and gives it vanilla's size and place (`placement`). A ship's hull is cut at vanilla's draft below the waterline
   and the cut is closed.
2. Welds by position and collapse-decimates to the kind's triangle budget, checking the silhouettes (`lib.tripo_shape`).
3. Cuts the rigid parts on planes found by rule (`turret_cut`, `barrel_cut`, `propeller_cut`), splits them apart and
   closes each cut with a cap that takes its colours from the faces around it, so a turning turret shows no hole. The
   caps on a tank's turret cut (the ring on the hull, the turret's underside) are flat. The ring on the hull takes the
   atlas's darkest patch (`hole_uv` from static_model.py), so it reads as a hole when the death blows the turret off,
   and the turret's underside keeps its rim colour.
4. Builds the kind's skeleton (vanilla's bone names; rest places from the parts or from vanilla's shares of the box),
   binds each part rigidly to its bone, adds the `Collision` box and the locators, and gives every rendered shape the
   kind's PDX material. The shading is smooth only across faces within `CREASE_DEGREES` of each other, and no corner
   leans further from its own face (`static_mesh_ops.crease_shading`).
5. Keys each role: vanilla's motion about the model's own pivots, displacements scaled by size, plus the turn of a
   tank's turret before the shot and a propeller's spin; exports each at 30 frames a second and the mesh.

It prints `STATIC_MODEL_DONE` and writes the report the request names.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT))

from lib import hoi4_tools, motorised
from lib import static_kinds as sk
from lib import static_parts
from lib import static_propellers
from lib import static_slab
from lib import static_swing
from lib import static_yard
from lib import tripo_shape
from tripo.static_mesh_ops import CAP_LAYER, CARD_GROUP, CREASE_DEGREES, card_cost, crease_shading, cut_webs, double_inside_out_walls, drop_doubled_caps, hull_crumpled_pieces, line_long_rims, patch_deck, remove_slivers, snap_to_source, thicken_cards

request = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
# Faces within this angle of each other count as one flat plate in the first reduction step (kit rule: a degree or two
# of a generated plate's waviness, well under the 40-degree crease the shading keeps sharp).
PLANAR_DEGREES = 3.0
SMALL_HOLE_EDGES = 32
SLIT_SHARE = 1e-3
CUT_CLEARANCE = 5e-4
HULL_LEVEL = "hull_level"  # a face attribute marking the faces of hull roof the turret cut only clipped (they stay on the hull)
RING_CAP = "ring_cap"  # a face attribute marking the caps on a tank's turret cut until they are shaded
contract = request["contract"]
kind = contract["kind"]
# A tank is one rigid body on the hull bone unless the job asks for the turret cut (`turret_cut`): vanilla's own tanks
# never turn a turret that clips, and a cut that misses a domed turret leaves flat caps and a sliced model.
turret_cut = kind != "vehicle" or bool(request.get("turret_cut", False))
name = request["name"]
out = Path(request["out"])
report: dict = {"kind": kind, "name": name}

bie = hoi4_tools.blender()
report["exporter"] = bie.__name__

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene


def arrays(obj):
    return mesh_arrays(obj.data)


def mesh_arrays(mesh):
    mesh.calc_loop_triangles()
    positions = np.empty(len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", positions)
    triangles = np.empty(len(mesh.loop_triangles) * 3, dtype=np.int64)
    mesh.loop_triangles.foreach_get("vertices", triangles)
    return positions.reshape(-1, 3), triangles.reshape(-1, 3)


def triangle_count(obj):
    return sum(len(p.vertices) - 2 for p in obj.data.polygons)


def _island(start, seen):
    """The faces edge-connected to `start` that `seen` does not hold yet (they are added to it)."""

    island, stack = [], [start]
    seen.add(start)
    while stack:
        face = stack.pop()
        island.append(face)
        for edge in face.edges:
            for other in edge.link_faces:
                if other not in seen:
                    seen.add(other)
                    stack.append(other)
    return island


def _conflicts(faces):
    """Edges of `faces` whose two faces walk them the same way (one of the two faces is turned)."""

    edges = {e for f in faces for e in f.edges}
    return sum(1 for e in edges if len(e.link_loops) == 2 and e.link_loops[0].vert == e.link_loops[1].vert)


def _recalc_if_better(bm, island):
    """Blender's recalc on a piece, kept only when it leaves fewer conflicted edges: on a piece with edges shared by
    three faces it can turn more faces wrong than it mends (the Smart Mesh monument's base went from 17 to 123)."""

    before = _conflicts(island)
    facing = {f: f.normal.copy() for f in island}
    bmesh.ops.recalc_face_normals(bm, faces=island)
    bm.normal_update()
    if _conflicts(island) < before:
        _turn_lone_faces(bm, island)  # the recalc can leave a face or two at odds with its neighbours (a factory's 3)
        return True
    turned = [f for f in island if f.normal.dot(facing[f]) < 0]
    bmesh.ops.reverse_faces(bm, faces=turned)
    bm.normal_update()
    _turn_lone_faces(bm, island)
    return False


def _turn_lone_faces(bm, island, rounds=8):
    """Turn the faces at odds with most of their neighbours (two or more of their edges conflicted), a round at a
    time, while each round leaves fewer conflicted edges."""

    for _ in range(rounds):
        before = _conflicts(island)
        odd = [f for f in island if sum(1 for e in f.edges if len(e.link_loops) == 2 and e.link_loops[0].vert == e.link_loops[1].vert) >= 2]
        if not odd:
            return
        bmesh.ops.reverse_faces(bm, faces=odd)
        if _conflicts(island) >= before:
            bmesh.ops.reverse_faces(bm, faces=odd)
            return
    bm.normal_update()


def _drop_doubled_faces(bm):
    bm.verts.index_update()
    doubles, seen_faces = [], {}
    for face in bm.faces:
        key = tuple(sorted(v.index for v in face.verts))
        other = seen_faces.get(key)
        if other is not None and other.normal.dot(face.normal) > 0.99:
            doubles.append(face)
        else:
            seen_faces[key] = face
    if doubles:
        bmesh.ops.delete(bm, geom=doubles, context="FACES_ONLY")
    return len(doubles)


def _turn_inside_out_pieces(bm):
    turned, done = 0, set()
    for start in list(bm.faces):
        if start in done:
            continue
        island = _island(start, done)
        if not all(len(e.link_faces) == 2 for f in island for e in f.edges):
            continue
        volume = sum(f.verts[0].co.dot(f.verts[1].co.cross(f.verts[2].co)) for f in island if len(f.verts) == 3)
        if volume < 0:
            bmesh.ops.reverse_faces(bm, faces=island)
            turned += 1
    return turned


def consistent_winding(bm):
    """Winding: a piece with an edge its two faces walk the same way (a face turned against its neighbours, which the
    game culls) is turned consistent with Blender's recalc; only such pieces are touched (a Smart Mesh plane's wings had
    them). A face lying exactly on another one, facing the same way (a doubled face that flickers), is dropped, and a
    closed piece whose faces all point inward (UNIT-INSIDE-OUT) is turned outward. It runs after the weld and again
    after the slits and small holes are closed, because joining a slit can bring two pieces of opposite winding together
    (a Smart Mesh factory's roof gables)."""

    doubles = _drop_doubled_faces(bm)
    conflicted = [e for e in bm.edges if len(e.link_loops) == 2 and e.link_loops[0].vert == e.link_loops[1].vert]
    fixed, kept, seen = 0, 0, set()
    for edge in conflicted:
        if edge.link_faces[0] in seen:
            continue
        island = _island(edge.link_faces[0], seen)
        if _recalc_if_better(bm, island):
            fixed += len(island)
        else:
            kept += 1
    return {"conflicted_edges": len(conflicted), "faces_reoriented_in_pieces": fixed, "pieces_kept_as_they_were": kept,
            "conflicted_after": _conflicts(bm.faces), "doubled_faces_dropped": doubles, "inside_out_pieces_turned": _turn_inside_out_pieces(bm)}


def scrolling_tracks(track_vertices, rule, face_indices=None):
    """The track runs as vanilla draws them: their own material with vanilla's scrolling shader on a tread texture
    (`<name>_tracks_*.dds`, written by static_model.py from the run's own colour), and UVs whose v runs along the hull at
    vanilla's density, so the entity's texture_anim_speed scrolls the tread along the run. The atlas UVs the runs had
    are reported, so the tread takes their colour."""

    mesh = model.data
    track_material = bie.create_shader(SimpleNamespace(shader=[rule["shader"]], diff=[f"{name}_tracks_diffuse.dds"], n=[f"{name}_tracks_normal.dds"],
                                                       spec=[f"{name}_tracks_specular.dds"]), f"PDXmat_{name}Tracks", str(out))
    # the tread files are written after Blender (static_model.py), so io_pdx_mesh made named placeholders with no path, and
    # the exporter writes a texture's path: give each its file name, or the mesh's material names an empty file
    for node in track_material.node_tree.nodes:
        if node.type == "TEX_IMAGE" and node.image is not None and not node.image.filepath:
            node.image.filepath = str(Path(out) / node.image.name)
    mesh.materials.append(track_material)
    slot = len(mesh.materials) - 1
    members_set = set(int(i) for i in track_vertices)
    faces = ([mesh.polygons[i] for i in face_indices] if face_indices is not None
             else [p for p in mesh.polygons if all(v in members_set for v in p.vertices)])
    uv = mesh.uv_layers.active.data
    atlas = [tuple(uv[i].uv) for p in faces for i in p.loop_indices]
    report["track_atlas_uvs"] = [[round(a, 4), round(b, 4)] for a, b in atlas[:: max(1, len(atlas) // 2000)]]
    order = sorted(members_set)
    where = {v: k for k, v in enumerate(order)}
    points = np.array([mesh.vertices[v].co[:] for v in order])
    corners = sk.track_face_uvs(points, [[where[mesh.loops[i].vertex_index] for i in p.loop_indices] for p in faces],
                                rule["v_per_measure"] / measure, rule["v_sign"])
    for polygon, face_uvs in zip(faces, corners):
        polygon.material_index = slot
        for loop_index, (u, v) in zip(polygon.loop_indices, face_uvs):
            uv[loop_index].uv = (float(u), 1.0 - float(v))  # io_pdx_mesh writes v as 1 - the Blender v
    v_all = np.concatenate([c[:, 1] for c in corners]) if corners else np.zeros(1)
    report["tracks"] = {"faces": len(faces), "material_index": slot, "v_span": round(float(np.ptp(v_all)), 3), "v_round_the_loop": True}


# ---- 1. import, join, face front, size and place ----
before = set(bpy.data.objects)
bpy.ops.import_scene.gltf(filepath=request["glb"])
imported = [o for o in bpy.data.objects if o not in before]
meshes = [o for o in imported if o.type == "MESH" and len(o.data.polygons)]
if not meshes:
    raise SystemExit(f"{request['glb']} has no mesh")
for obj in meshes:
    world = obj.matrix_world.copy()
    obj.parent = None
    obj.matrix_world = world
    for modifier in list(obj.modifiers):
        obj.modifiers.remove(modifier)
    obj.vertex_groups.clear()
moving = request.get("moving_parts") or {}  # the nodes the job names: {"arm" | "bolt" | "barrel": node, "wheels": [node per axle]}
marks = {obj.name: obj.matrix_world.translation.copy() for obj in imported if obj.type == "EMPTY"}
for obj in imported:
    if obj not in meshes:
        bpy.data.objects.remove(obj, do_unlink=True)
# A model made in parts (Tripo's Generate in Parts) has one mesh a part. Each face keeps its part (static_parts.PART_LAYER,
# counted from 1), so the parts are welded and reduced on their own and a tank's part goes whole onto its bone.
source_parts = [obj.name for obj in meshes] if request.get("parts", "auto") is not False and len(meshes) > 1 else []
for k, obj in enumerate(meshes if source_parts else []):
    layer = obj.data.attributes.new(static_parts.PART_LAYER, "INT", "FACE")
    layer.data.foreach_set("value", [k + 1] * len(obj.data.polygons))
bpy.ops.object.select_all(action="DESELECT")
for obj in meshes:
    obj.select_set(True)
bpy.context.view_layer.objects.active = meshes[0]
if len(meshes) > 1:
    bpy.ops.object.join()
model = bpy.context.view_layer.objects.active
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
model.name = name
model.data.name = f"{name}Shape"
report["source_triangles"] = triangle_count(model)
if not model.data.uv_layers:
    if not request.get("geometry_only"):
        raise SystemExit(f"{request['glb']} has no UVs. Unwrap the mesh and export its UV coordinates with the GLB. "
                         "For a geometry trial alone, use static_model.py with --geometry-only.")
    # an untextured trial: one UV for every corner on the flat placeholder map, so the stage's UV steps run
    model.data.uv_layers.new(name="UVMap")
    for loop in model.data.uv_layers.active.data:
        loop.uv = (0.5, 0.5)
    report["geometry_only_uvs"] = True

# A generated ship's loose rope loops and the webs stretched along its ropes are cut off before anything is measured
# (sk.rigging_defects); real rigging, which holds something, stays.
if kind == "ship":
    loops, webs, count = sk.rigging_defects(*arrays(model))
    if loops or webs:
        bm = bmesh.new()
        bm.from_mesh(model.data)
        bm.faces.ensure_lookup_table()
        cut = {model.data.loop_triangles[i].polygon_index for i in set(loops) | set(webs)}
        bmesh.ops.delete(bm, geom=[bm.faces[i] for i in sorted(cut)], context="FACES")
        bm.to_mesh(model.data)
        bm.free()
    report["rigging_defects"] = {"loose_loops": count, "loop_faces": len(loops), "web_faces": len(webs)}

# ---- 1a. a map building's yard: a thin skirt close to its footprint (lib/static_yard.py), before it is sized ----
if kind == "building":
    yard_points, yard_triangles = arrays(model)
    yard_new, report["yard"] = static_yard.yard_skirt(yard_points, yard_triangles)
    if report["yard"].get("yard"):
        model.data.vertices.foreach_set("co", yard_new.astype(np.float32).ravel())
        model.data.update()

positions, triangles = arrays(model)
samples = sk.surface_samples(positions, triangles)
turns = sk.FRONT_TURNS[request["front"]] if request.get("front") else sk.facing_quarter_turns(samples, kind, contract.get("rules", {}).get("turret"))
model.data.transform(Matrix.Rotation(turns * math.pi / 2, 4, "Z"))
samples = sk.rotate_quarter_turns(samples, turns)
scale, offset = sk.placement(samples, kind, contract)
model.data.transform(Matrix.Translation(Vector(offset)) @ Matrix.Scale(scale, 4))
marks = {k: Matrix.Translation(Vector(offset)) @ Matrix.Scale(scale, 4) @ Matrix.Rotation(turns * math.pi / 2, 4, "Z") @ v for k, v in marks.items()}
report["placement"] = {"quarter_turns": turns, "front_from_job": bool(request.get("front")), "scale": round(scale, 6), "offset": [round(float(v), 4) for v in offset]}

measure = contract["size"]["source"]
draft = contract["waterline"]["draft_share"] * measure if kind == "ship" else 0.0
# A hull is cut at vanilla's draft only when its keel goes deeper by more than 1 % of the length: a cut along the keel
# itself leaves slivers and nothing a player sees.
if kind == "ship" and float(arrays(model)[0][:, 2].min()) < -draft - 0.01 * measure:
    bm = bmesh.new()
    bm.from_mesh(model.data)
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=(0, 0, -draft), plane_no=(0, 0, 1), clear_inner=True)
    rim = [e for e in bm.edges if e.is_boundary and all(abs(v.co.z + draft) < 1e-4 * measure for v in e.verts)]
    filled = bmesh.ops.holes_fill(bm, edges=rim, sides=0)
    bm.to_mesh(model.data)
    bm.free()
    report["hull_cut"] = {"draft": round(draft, 4), "rim_edges": len(rim), "cap_faces": len(filled["faces"])}

# ---- 2. weld and decimate to vanilla's budget ----
original = arrays(model)
# The cut planes are found on the full model, before the reduction thins its small parts (a barrel, a blade).
cut_samples = sk.surface_samples(*original)
bm = bmesh.new()
bm.from_mesh(model.data)
size = float(np.ptp(original[0], axis=0).max())
welded = len(bm.verts)


def part_verts(bm):
    """The vertices of each source part (one group of every vertex for a model not in parts)."""

    layer = bm.faces.layers.int.get(static_parts.PART_LAYER)
    if layer is None:
        return [list(bm.verts)]
    groups = {}
    for face in bm.faces:
        if face[layer]:
            groups.setdefault(face[layer], set()).update(face.verts)
    return [list(group) for group in groups.values()]


for group in part_verts(bm):  # parts that only touch stay apart
    bmesh.ops.remove_doubles(bm, verts=group, dist=size * 1e-5)
welded -= len(bm.verts)
bmesh.ops.triangulate(bm, faces=bm.faces[:])
report["winding"] = consistent_winding(bm)
# Needle slivers and loose open flakes go before anything is judged or reduced, and the triangles the flat cards will
# take when thickened (after the holes are closed, below) are kept back from the reduction's target.
report["slivers"] = remove_slivers(bm, size)
cards_cost = card_cost(bm, size)
bm.to_mesh(model.data)
bm.free()
# the welded, unreduced mesh, for moving the reduction's stray vertices back onto its surface (snap_to_source below)
source_mesh = model.data.copy()
budget = contract["triangle_budget"]["value"]
# The cuts and caps add triangles, so the mesh is reduced to 94 % of the budget first, less what the cards will add.
target = int(budget * 0.94) - cards_cost
current = triangle_count(model)
planar = None
part_iou = float(request.get("part_shape_iou") or tripo_shape.MIN_IOU)


def planar_then_collapse(obj, wanted):
    """First merge the faces that lie flat together (within PLANAR_DEGREES), keeping UV island borders, then collapse
    what is left to `wanted` triangles. Collapsing a generated hard-surface mesh straight to a vanilla budget crumples
    flat plates into folds and smears the texture across them; flat plates cost almost nothing once merged. Returns the
    count after the planar step."""

    bpy.context.view_layer.objects.active = obj
    decimate = obj.modifiers.new("planar", "DECIMATE")
    decimate.decimate_type = "DISSOLVE"
    decimate.angle_limit = math.radians(PLANAR_DEGREES)
    decimate.delimit = {"UV"}
    bpy.ops.object.modifier_apply(modifier=decimate.name)
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bmesh.ops.triangulate(bm, faces=bm.faces[:], quad_method="BEAUTY", ngon_method="BEAUTY")
    bm.to_mesh(obj.data)
    bm.free()
    after = triangle_count(obj)
    if after > wanted:
        protected = None
        if kind == "motorised" and obj == model:
            axles = motorised.fitted_axles(cut_samples, contract["rules"]["wheels"])
            indices = motorised.detail_vertices(*arrays(obj), axles, wanted)
            if indices:
                protected = obj.vertex_groups.new(name="transport_details")
                protected.add(indices, 1.0, "REPLACE")
                report["transport_detail_vertices"] = len(indices)
        decimate = obj.modifiers.new("decimate", "DECIMATE")
        decimate.decimate_type = "COLLAPSE"
        decimate.ratio = wanted / after
        decimate.use_collapse_triangulate = True
        if protected:
            decimate.vertex_group = protected.name
            decimate.invert_vertex_group = True
            decimate.vertex_group_factor = 1000.0
        bpy.ops.object.modifier_apply(modifier=decimate.name)
    return after


def reduce_in_parts(wanted):
    """Each source part reduced on its own to its share of `wanted` (lib/static_parts.reduce_parts), the shares by need and
    every part's shape checked as the unit route checks a reduced part; the parts are joined back into the model."""

    sources = []
    for k in range(len(source_parts)):
        mesh = model.data.copy()
        bm = bmesh.new()
        bm.from_mesh(mesh)
        layer = bm.faces.layers.int.get(static_parts.PART_LAYER)
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if f[layer] != k + 1], context="FACES")
        bm.to_mesh(mesh)
        bm.free()
        sources.append(mesh)
    objects = []
    for k, mesh in enumerate(sources):
        obj = bpy.data.objects.new(f"{name}_part_{k + 1}", mesh.copy())
        scene.collection.objects.link(obj)
        objects.append(obj)

    def reduce(k, triangles):
        obj = objects[k]
        old = obj.data
        obj.data = sources[k].copy()
        bpy.data.meshes.remove(old)
        if triangles < triangle_count(obj):
            planar_then_collapse(obj, triangles)
        return arrays(obj)

    try:
        receipt = static_parts.reduce_parts(source_parts, [mesh_arrays(m) for m in sources], wanted, reduce, part_iou)
    except static_parts.PartsBudgetError as problem:
        raise SystemExit(f"STATIC-PARTS: {problem}") from None
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    bpy.ops.object.join()
    old = model.data
    model.data = objects[0].data
    bpy.data.objects.remove(objects[0], do_unlink=True)
    bpy.data.meshes.remove(old)
    for mesh in sources:
        bpy.data.meshes.remove(mesh)
    model.data.name = f"{name}Shape"
    return receipt


parts_receipt = None
if source_parts and current > target:
    parts_receipt = reduce_in_parts(target)
elif current > target:
    planar = planar_then_collapse(model, target)
if current > target:
    bm = bmesh.new()
    bm.from_mesh(model.data)
    report["snap"] = snap_to_source(bm, source_mesh, size, static_parts.PART_LAYER)
    bm.to_mesh(model.data)
    bm.free()
bpy.data.meshes.remove(source_mesh)
# STATIC-SHAPE judges the reduction alone, before the holes below are closed: a cap over an opening adds to the outline
# by design (the Smart Mesh monument's base had wedge openings through it, and their caps read as a 0.91 top outline)
shape = tripo_shape.shape_report(original, arrays(model))
reduced_to = triangle_count(model)
# Parts that only touched come apart in their own reductions, so a model in parts is judged whole by its silhouettes alone
# (each part's shells and closure were checked on their own).
shape_problems = static_parts.silhouette_problems(shape) if parts_receipt else tripo_shape.shape_problems(shape)
# Small open loops a reviewer sees as specks of the background (the kit closes loops up to 32 edges without a seam,
# check_unit_files.SMALL_HOLE_EDGES); larger ones stay for UNIT-HOLE to report.
bm = bmesh.new()
bm.from_mesh(model.data)
# Slits first: open-edge vertices within a thousandth of the model's size of each other are one point. A reviewer saw
# such a crack on the ship's deck as a cyan rim; the weld tolerance above (a hundred-thousandth) leaves it open.
slits = len(bm.verts)
for group in part_verts(bm):
    rim_verts = [v for v in group if any(e.is_boundary for e in v.link_edges)]
    bmesh.ops.remove_doubles(bm, verts=rim_verts, dist=size * SLIT_SHARE)
slits -= len(bm.verts)
report["slit_vertices_merged"] = slits
cap_layer = bm.faces.layers.int.new(CAP_LAYER)  # (before the fill: adding a layer drops the face references taken)
closed = bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary], sides=SMALL_HOLE_EDGES)["faces"]
# An open rim of any size lying flat at the model's lowest height (a paved disc or a plinth with no underside) is
# closed too: seen from below it was a missing floor, and the cap sits on the ground where nothing is lost.
if kind in ("building", "landmark"):
    floor = min(v.co.z for v in bm.verts)
    reach = 0.01 * (max(v.co.z for v in bm.verts) - floor)
    rim = [e for e in bm.edges if e.is_boundary and all(v.co.z <= floor + reach for v in e.verts)]
    bottoms = bmesh.ops.holes_fill(bm, edges=rim, sides=0)["faces"] if rim else []
    closed = list(closed) + list(bottoms)
    report["ground_rims_closed"] = len(bottoms)
# like a cut's cap, a closed hole is one flat colour: the rim's UVs copied across it swirl the texture (a reviewer saw
# the Smart Mesh factory's window bays as pinched spirals)
uv_layer = bm.loops.layers.uv.active
if uv_layer is not None:
    for face in closed:
        first = face.loops[0][uv_layer].uv.copy()
        for loop in face.loops:
            loop[uv_layer].uv = first
for face in closed:
    face[cap_layer] = 1
bmesh.ops.triangulate(bm, faces=closed)
report["winding_after_holes"] = consistent_winding(bm)
if kind == "ship":  # a loop that was a deck sheet's own outline: its cap lies on the deck and shows through it
    report["doubled_caps"] = drop_doubled_caps(bm)
if kind == "ship":  # closing the small holes can have spanned two rigging strands with a new web
    report["rigging_defects"]["refilled_webs"] = cut_webs(bm)
# Flat one-sided cards get a thickness, then their winding is made consistent like any piece (a closed shell facing
# inward is turned out).
model.vertex_groups.clear()
model.vertex_groups.new(name="thickened_cards")  # index CARD_GROUP of the deform layer thicken_cards writes
assert model.vertex_groups["thickened_cards"].index == CARD_GROUP
report["cards"] = thicken_cards(bm, size)
report["cards"]["triangles_kept_back"] = cards_cost
report["winding_after_cards"] = consistent_winding(bm)
# A tank's small fittings that the reduction crumpled into lumps become their convex hull (static_mesh_ops.hull_crumpled_pieces).
# A model under its target was not reduced, so nothing was crumpled: its fittings stay as made. On the M2A4 Smart Mesh tank
# (6,257 triangles, target 7,095) the hulls turned 35 clean fittings (vision flaps, hinges) into jumbled blocks and left
# 29 edges between faces facing opposite ways (UNIT-WINDING).
if kind in ("vehicle", "artillery") and current > target:
    report["crumpled_pieces"] = hull_crumpled_pieces(bm, contract["rules"].get("wheels"))
    report["winding_after_hulls"] = consistent_winding(bm)
elif kind in ("vehicle", "artillery"):
    report["crumpled_pieces"] = {"skipped": "not reduced", "triangles": current, "target": target}
if kind in ("vehicle", "artillery"):
    # A wall that faces into the hull (nothing behind its back) shows the inside through it from outside: it gets a reversed copy
    report["inside_out_walls"] = double_inside_out_walls(bm)
bm.to_mesh(model.data)
bm.free()
report["small_holes_closed"] = len(closed)
report["reduction"] = {"welded_vertices": welded, "from": len(original[1]), "after_planar": planar, "to": reduced_to, "budget": budget,
                       "iou": shape["iou"], "shells_before": shape["shells_before"]["shells"], "shells_after": shape["shells_after"]["shells"],
                       "problems": shape_problems}
if parts_receipt:
    report["reduction"]["parts"] = parts_receipt
elif source_parts:
    report["reduction"]["parts"] = {"within_target": True, "parts": source_parts}

# ---- 3. rigid parts ----
positions, triangles = arrays(model)
samples = cut_samples
low, high = positions.min(axis=0), positions.max(axis=0)
parts_report = {}
pivots = {}
cuts = []  # (plane point, plane normal) of each cut, for the caps
truck_axles = []

bm = bmesh.new()
bm.from_mesh(model.data)


def bisect(faces, co, no):
    geom = list({e for f in faces for e in f.edges}) + list({v for f in faces for v in f.verts}) + list(faces)
    bmesh.ops.bisect_plane(bm, geom=geom, plane_co=co, plane_no=no, dist=1e-6 * size)
    cuts.append((Vector(co), Vector(no)))


def centre(face):
    return face.calc_center_median()


hull_layer = bm.faces.layers.int.new(HULL_LEVEL) if kind == "vehicle" else None  # (before the cuts: a new layer removes the face references)
part_layer = bm.faces.layers.int.get(static_parts.PART_LAYER)
whole_region = {}  # a source part that lies wholly on one side of the cuts -> the rigid part it goes to whole


def whole_sides(faces, side):
    """static_parts.whole_parts on these faces: {part id: True when the part lies wholly on the side `side` marks}."""

    if part_layer is None or not faces:
        return {}
    return static_parts.whole_parts(np.array([f[part_layer] for f in faces]), np.array([f.calc_area() for f in faces]),
                                    np.array([bool(side(f)) for f in faces]))


def uncut(faces, decided):
    return [f for f in faces if part_layer is None or f[part_layer] not in decided]
if kind == "vehicle":
    turret = sk.turret_cut(samples, contract["rules"]["turret"])
    barrel = sk.barrel_cut(samples, turret["cut_z"], contract["rules"]["barrel"])
    # The collar: a Smart Mesh's sunk ring leaves a faceted skirt of small faces standing a hair out of the roof round the
    # turret's base, which the turret covers. Uncovered (the turret gone, or the light low) it shows as a bright thin ring.
    # Its faces (small, sloping, in the ring's band) are snapped down into the roof plane.
    above = samples[(samples[:, 2] >= turret["cut_z"]) & (samples[:, 1] >= barrel["cut_y"])]
    axis = (above.min(axis=0) + above.max(axis=0)) / 2
    ring_radius = sk.ring_footprint(positions, triangles, turret["cut_z"], axis)
    turret_height = float(samples[:, 2].max()) - turret["cut_z"]
    bm.normal_update()
    in_band = lambda c, lo, hi: lo <= math.hypot(c.x - axis[0], c.y - axis[1]) / ring_radius <= hi and turret["cut_z"] - 0.1 * turret_height <= c.z <= turret["cut_z"] + 0.04 * turret_height
    roof_levels = [centre(f).z for f in bm.faces if abs(f.normal.z) > 0.95 and in_band(centre(f), 0.85, 1.5)]
    collar = [f for f in bm.faces if in_band(centre(f), 0.85, 1.15) and abs(f.normal.z) < math.cos(math.radians(30))
              and max(v.co.z for v in f.verts) - min(v.co.z for v in f.verts) <= 0.04 * turret_height]
    snapped = 0
    if turret_cut and roof_levels and collar:
        roof_z = min(float(np.median(roof_levels)), turret["cut_z"] - 1e-3 * turret_height)
        moved = {v for f in collar for v in f.verts if v.co.z > roof_z}
        for v in moved:
            v.co.z = roof_z
        snapped = len(moved)
    collar_report = {"faces": len(collar), "vertices_snapped": snapped}
    # A source part (a model in parts) lying wholly over or under a cut goes whole to that side and is not sliced: a
    # turret part sunk a little into the hull stays one closed turret.
    over_turret = whole_sides(bm.faces[:], lambda f: centre(f).z > turret["cut_z"]) if turret_cut else {}
    if turret_cut:
        bisect(uncut(bm.faces[:], over_turret), (0, 0, turret["cut_z"]), (0, 0, 1))
    is_upper = (lambda f: over_turret[f[part_layer]] if part_layer is not None and f[part_layer] in over_turret else centre(f).z > turret["cut_z"]) if turret_cut else (lambda f: False)
    upper = [f for f in bm.faces if is_upper(f)]
    # (only a part wholly over the turret cut may also go whole past the barrel cut: a part the turret cut slices is
    # sliced by the barrel cut too, so no face of it crosses a plane without a cut there)
    before_barrel = whole_sides([f for f in upper if part_layer is not None and over_turret.get(f[part_layer])], lambda f: centre(f).y < barrel["cut_y"])
    if turret_cut:
        bisect(uncut(upper, before_barrel), (0, barrel["cut_y"], 0), (0, 1, 0))
    for part, over in over_turret.items():
        # (a part wholly over the turret cut but cut by the barrel's goes by the barrel cut alone: "upper")
        whole_region[part] = "body" if not over else ("barrel" if before_barrel.get(part) else "turret" if part in before_barrel else "upper")
    part_of = {}
    for face in bm.faces:
        c = centre(face)
        known = whole_region.get(face[part_layer]) if part_layer is not None else None
        part_of[face] = known if known in ("body", "turret", "barrel") else ("body" if not is_upper(face) else ("barrel" if c.y < barrel["cut_y"] else "turret"))
    # Hull roof the cut only clipped (a Smart Mesh's roof plates and bolts lie a hair above it, outside the turret's ring)
    # is not the turret's: carried off with it, it leaves a hole in the roof and hangs beside the flying turret.
    bm.verts.index_update()
    link = list(range(len(bm.verts)))

    def root(i):
        while link[i] != i:
            link[i] = link[link[i]]
            i = link[i]
        return i

    roof_faces = [f for f in bm.faces if part_of[f] != "body"]
    for face in roof_faces:
        for v in face.verts[1:]:
            link[root(v.index)] = root(face.verts[0].index)
    shells = {}
    for face in roof_faces:
        shells.setdefault(root(face.verts[0].index), []).append(face)
    shell_faces = list(shells.values())
    shell_points = [np.array([v.co[:] for v in {v for f in fs for v in f.verts}]) for fs in shell_faces]
    flat = sk.hull_level_pieces(shell_points, turret["cut_z"], float(samples[:, 2].max()), axis, ring_radius)
    for k in flat:
        for face in shell_faces[k]:
            part_of[face] = "body"
            face[hull_layer] = 1
    parts_report_hull = {"ring_radius": round(float(ring_radius), 4), "pieces": len(flat), "faces": sum(len(shell_faces[k]) for k in flat)}
    above = samples[samples[:, 2] >= turret["cut_z"]]
    above = above[above[:, 1] >= barrel["cut_y"]]
    pivots["turret"] = [float((above[:, 0].min() + above[:, 0].max()) / 2), float((above[:, 1].min() + above[:, 1].max()) / 2), turret["cut_z"]]
    pivots["barrel_base"] = barrel["pivot"]
    pivots["barrel_tip"] = barrel["pivot"]
    parts_report = {"turret_cut": turret, "barrel_cut": barrel, "hull_level_roof": parts_report_hull, "collar": collar_report, "turret_cut_applied": turret_cut}
elif kind == "artillery" and moving:
    # The file names its moving nodes, so nothing is cut or guessed: each node goes whole onto its bone.
    thrower = contract["thrower"]
    wanted = {moving[thrower]: "barrel", **{node: "wheels" if k == 0 else f"wheels_{k + 1}" for k, node in enumerate(moving["wheels"])},
              **{moving[r]: r for r in ("sling", "load", "weight") if moving.get(r)},
              **{node: f"{r}_{k + 1}" for r in ("bow", "cord") for k, node in enumerate(moving.get(r) or [])},
              **({moving["winch"]: "winch"} if moving.get("winch") else {}),
              **{node: f"haul_{r + 1}_{i + 1}" for r, rope in enumerate(moving.get("haul") or []) for i, node in enumerate(rope)}}
    missing = [node for node in wanted if node not in source_parts]
    if missing:
        raise SystemExit(f"moving_parts names {', '.join(missing)}; the GLB's mesh nodes are {', '.join(source_parts) or 'one piece'}")
    whole_region = {k + 1: wanted.get(node, "body") for k, node in enumerate(source_parts)}
    # a face that closed a small hole came without its part's number: it belongs to the part round it
    open_faces = [face for face in bm.faces if not face[part_layer]]
    while open_faces:
        known = {face: next((o[part_layer] for e in face.edges for o in e.link_faces if o[part_layer]), 0) for face in open_faces}
        for face, number in known.items():
            face[part_layer] = number or (0 if any(known.values()) else source_parts.index("body") + 1 if "body" in source_parts else 1)
        open_faces = [face for face in open_faces if not face[part_layer]]
    part_of = {face: whole_region[face[part_layer]] for face in bm.faces}
    named_points = {}
    for face, part in part_of.items():
        named_points.setdefault(part, []).extend(v.co[:] for v in face.verts)
    named_points = {part: np.array(p) for part, p in named_points.items()}
    own = named_points["barrel"]
    if thrower == "arm":
        found = static_swing.find_arm_pivot(own, named_points["body"])
        mark = marks.get("arm_pivot")  # an empty node of this name says where the axle is
        pivot = np.array(mark[:]) if mark is not None else np.array(found["pivot"])
        tip = max((np.array(found["tip"]), np.array(found["butt"])), key=lambda p: float(np.linalg.norm(p - pivot)))
        gun = {"pivot": [float(v) for v in pivot], "muzzle": [float(v) for v in tip], "axis": [float(v) for v in (tip - pivot) / np.linalg.norm(tip - pivot)],
               "length": float(np.linalg.norm(tip - pivot)), "radius": 0.0, "riders": {}, "pivot_from": "the file's arm_pivot" if mark is not None else found["method"]}
    else:
        middle, along, _length = sk.barrel_axis(own)
        along = along if along[1] < 0 else -along
        reach = (own - middle) @ along
        gun = {"pivot": [float(v) for v in middle + reach.min() * along], "muzzle": [float(v) for v in middle + reach.max() * along], "axis": [float(v) for v in along],
               "length": float(np.ptp(reach)), "radius": float(np.linalg.norm(own - middle - np.outer(reach, along), axis=1).max())}
    if "sling" in named_points:  # it hangs where the empty node `sling_pivot` says, or at the arm's tip
        mark = marks.get("sling_pivot")
        gun["riders"]["sling"] = [float(v) for v in (mark[:] if mark is not None else gun["muzzle"])]
    if "weight" in named_points:
        if marks.get("weight_pivot") is None:
            raise SystemExit("a counterweight needs the empty node weight_pivot (its hinge on the arm) in the GLB")
        gun["riders"]["weight"] = [float(v) for v in marks["weight_pivot"][:]]
    if "load" in named_points:
        gun["riders"]["load"] = [float(v) for v in (named_points["load"].min(axis=0) + named_points["load"].max(axis=0)) / 2]
    for rider, at in (gun.get("riders") or {}).items():
        pivots[contract["parts"][rider]] = at
    if moving.get("bow"):  # the empty nodes say where the arms turn, where the cord is tied and where it meets the bolt
        needed = ["bow_pivot_1", "bow_pivot_2", "cord_pivot_1", "cord_pivot_2", "nock"]
        if [m for m in needed if m not in marks]:
            raise SystemExit(f"a bow needs the empty nodes {', '.join(needed)} in the GLB")
        gun["bow"] = {m: [float(v) for v in marks[m][:]] for m in needed}
        for k in (1, 2):
            pivots[contract["parts"][f"bow_{k}"]], pivots[contract["parts"][f"cord_{k}"]] = gun["bow"][f"bow_pivot_{k}"], gun["bow"][f"cord_pivot_{k}"]
    if moving.get("haul"):  # the empty nodes say where each rope leaves the winch and where it is tied
        needed = [f"haul_{end}_{r + 1}" for r in range(len(moving["haul"])) for end in ("from", "to")]
        if not moving.get("winch") or [m for m in needed if m not in marks]:
            raise SystemExit(f"haul ropes need a winch and the empty nodes {', '.join(needed)} in the GLB")
        gun["haul"] = {m: [float(v) for v in marks[m][:]] for m in needed}
        gun["haul"]["winch"] = [float(v) for v in (named_points["winch"].min(axis=0) + named_points["winch"].max(axis=0)) / 2]
        mark = marks.get("winch_pivot")
        if mark is not None:
            gun["haul"]["winch"] = [float(v) for v in mark[:]]
        pivots[contract["parts"]["winch"]] = gun["haul"]["winch"]
        for r, rope in enumerate(moving["haul"]):
            for i in range(len(rope)):
                pivots[contract["parts"][f"haul_{r + 1}_{i + 1}"]] = gun["haul"][f"haul_from_{r + 1}"]
    pivots["barrel_base"], pivots["barrel_end"] = gun["pivot"], gun["muzzle"]
    parts_report = {"gun_barrel": gun, "moving_parts": wanted}
elif kind == "artillery":
    # A towed gun's barrel leaves the carriage where it meets the cradle (sk.gun_barrel, found on the full model): the cut is
    # square to the bore, which may be elevated, and slices only the faces round the bore, so a wheel or a trail beside the
    # cut plane is not touched.
    gun = sk.gun_barrel(samples, contract["rules"]["barrel"])
    axis_v, pivot_v = Vector(gun["axis"]), Vector(gun["pivot"])
    reach = sk.BARREL_REACH * gun["radius"]
    near_bore = lambda v: ((v.co - pivot_v) - (v.co - pivot_v).project(axis_v)).length <= reach
    whole_barrel = whole_sides(bm.faces[:], lambda f: bool(sk.in_barrel(np.array([centre(f)[:]]), gun)[0]))
    bisect([f for f in uncut(bm.faces[:], whole_barrel) if any(near_bore(v) for v in f.verts)], gun["pivot"], gun["axis"])
    for part, on_barrel in whole_barrel.items():
        whole_region[part] = "barrel" if on_barrel else "body"
    centres_now = np.array([centre(f)[:] for f in bm.faces])
    on_barrel = sk.in_barrel(centres_now, gun)
    part_of = {}
    for face, barrel_face in zip(bm.faces, on_barrel):
        known = whole_region.get(face[part_layer]) if part_layer is not None else None
        part_of[face] = known or ("barrel" if barrel_face else "body")
    pivots["barrel_base"] = gun["pivot"]
    pivots["barrel_end"] = gun["muzzle"]
    parts_report = {"gun_barrel": gun}
    # A gun made as one closed skin (an HD model) has its wheels fused to the axle: they are cut off along the tyre's inner
    # edge, so that they are pieces of their own, as sk.gun_wheels looks for them on the final mesh.
    bm.verts.ensure_lookup_table()
    fused_points = np.array([v.co[:] for v in bm.verts])
    bm.verts.index_update()
    fused_faces = np.array([[v.index for v in f.verts[:3]] for f in bm.faces])
    fused = [w for w in sk.gun_wheels(fused_points, fused_faces, contract["rules"]["wheels"]) if w.get("fused")]
    middle_x = float(fused_points[:, 0].min() + fused_points[:, 0].max()) / 2
    for number, wheel in enumerate(fused):
        side, inner_x, drum = float(np.sign(wheel["centre"][0] - middle_x)), wheel["inner"], sk.FUSED_RIM[1] * wheel["radius"]
        def in_drum(c, axis=wheel["centre"], radius=drum):
            return math.hypot(c.y - axis[1], c.z - axis[2]) <= radius

        # (a tyre edge lies a hair inside the cut, so no sliver of it stays on the axle)
        plane_x = inner_x - side * 1e-3 * size
        near = [f for f in bm.faces if part_of.get(f) != "barrel" and all(in_drum(v.co) for v in f.verts) and max(side * v.co.x for v in f.verts) > side * plane_x]
        near_set = set(near)
        known = {f: part_of[f] for f in bm.faces if f not in near_set}
        bisect(near, (plane_x, 0, 0), (1, 0, 0))
        for f in bm.faces:
            c = centre(f)
            part_of[f] = known[f] if f in known else (f"wheel_{number}" if side * c.x > side * plane_x and in_drum(c) else "body")
    parts_report["fused_wheels_cut"] = len(fused)
elif kind == "motorised":
    part_of = {face: "body" for face in bm.faces}
    rule = contract["rules"]["wheels"]
    separate = motorised.road_wheels(positions, triangles, rule)
    fitted = motorised.fitted_axles(samples, rule)
    if len(separate) < len(fitted) or motorised.axle_problem(separate, (low[0] + high[0]) / 2):
        truck_axles = fitted
    for wheel in truck_axles:
        # A long axle can be one edge across the entire truck. Split it at each tyre,
        # keeping the cut inside the hub so no fender or adjacent axle comes with it.
        inner, radius = wheel["inner"], wheel["radius"]
        _, y, z = wheel["centre"]
        near = [f for f in bm.faces if all(math.hypot(v.co.y - y, v.co.z - z) < 0.75 * radius for v in f.verts)
                and min(v.co.x for v in f.verts) <= inner <= max(v.co.x for v in f.verts)]
        if not near:
            continue
        bisect(near, (inner, 0, 0), (1, 0, 0))
        # Select the outside by connectivity. No edge is severed except at the axle plane.
        rim = [e for e in bm.edges if all(abs(v.co.x - inner) < 1e-5 * size and
                                           math.hypot(v.co.y - y, v.co.z - z) < 0.75 * radius for v in e.verts)]
        bmesh.ops.split_edges(bm, edges=rim)
    parts_report["fused_wheels_cut"] = len(truck_axles)
elif kind == "plane":
    rule = contract["rules"]["propeller"]
    twins = static_propellers.wing_discs(samples) if rule else {}
    propeller = None if twins else sk.try_propeller_cut(samples, rule)
    if twins:
        # Cut each spinner in its own plane. The glazed nose between the discs stays untouched.
        def wing_part(point):
            for bone, disc in twins.items():
                if disc["side"] * (point.x - disc["inner"]) > 0 and (point - Vector(disc["hub"])).dot(Vector(disc["axis"])) < 0:
                    return bone
            return "body"

        for bone, disc in twins.items():
            faces = [f for f in bm.faces if all(disc["side"] * (v.co.x - disc["inner"]) > 0 for v in f.verts)]
            bisect(faces, disc["hub"], disc["axis"])
            pivots[bone] = disc["hub"]
            contract["parts"][bone] = bone
            for clip in request["motion"].values():
                clip["extras"][bone] = [dict(clip["extras"]["propeller"][0], axis=disc["axis"])]
        contract["extra_bones"].append("propeller_right")
        part_of = {face: wing_part(centre(face)) for face in bm.faces}
        parts_report = {"propeller_cut": None, "wing_discs": twins}
    elif propeller is None:
        # no blade disc at the nose (propellers on the wings, or none): one rigid body as vanilla's planes are, the bone at the nose
        nose = samples[samples[:, 1] <= samples[:, 1].min() + 0.01 * float(np.ptp(samples[:, 1]))]
        part_of = {face: "body" for face in bm.faces}
        pivots["propeller"] = [float(np.median(nose[:, 0])), float(samples[:, 1].min()), float(np.median(nose[:, 2]))]
        parts_report = {"propeller_cut": None, "propeller": "none: no blade disc ahead of the cowling, so the plane stays one rigid body like vanilla's planes"}
    else:
        bisect(bm.faces[:], (0, propeller["cut_y"], 0), (0, 1, 0))
        part_of = {face: ("propeller" if centre(face).y < propeller["cut_y"] else "body") for face in bm.faces}
        pivots["propeller"] = propeller["hub"]
        parts_report = {"propeller_cut": propeller}
else:
    part_of = {face: "body" for face in bm.faces}

# Each moving part is split off with its own vertices (no vertex may follow two bones), then every loop the cuts
# opened is closed; holes_fill copies the neighbouring faces' UVs, so a cap takes the colours around it.
for part in sorted({p for p in part_of.values() if p != "body"}):
    faces = [f for f in bm.faces if part_of.get(f) == part]
    if faces:
        bmesh.ops.split(bm, geom=faces, use_only_faces=True)
caps = 0
if cuts:
    on_cut = lambda v: any(abs((v.co - co).dot(no)) < 1e-4 * size for co, no in cuts)
    # the caps on a tank's turret cut are marked, so the ring can be told from a deck lying at the cut's height (the
    # layer first: adding a layer reallocates the face data, which removes every face reference taken before)
    ring_layer = bm.faces.layers.int.new(RING_CAP) if kind == "vehicle" else None
    rim = [e for e in bm.edges if e.is_boundary and all(on_cut(v) for v in e.verts)]
    filled = bmesh.ops.holes_fill(bm, edges=rim, sides=0)["faces"]
    caps = len(filled)
    for wheel in truck_axles:
        # Leave clearance between the two caps, so the exporter does not weld their coincident edges.
        side, inner, radius = wheel["side"], wheel["inner"], wheel["radius"]
        _, y, z = wheel["centre"]
        for v in bm.verts:
            if abs(v.co.x - inner) < 1e-5 * size and math.hypot(v.co.y - y, v.co.z - z) < 0.75 * radius:
                if any(side * (e.other_vert(v).co.x - inner) > 1e-5 * size for e in v.link_edges):
                    v.co.x += side * 0.01 * radius
    if kind == "artillery":  # a hollow bore cut off from its muzzle is a closed pocket inside the cradle, facing inward: nobody sees it and the recoiling barrel hits it
        pockets, seen_faces = [], set()
        for start in list(bm.faces):
            if start in seen_faces:
                continue
            island = _island(start, seen_faces)
            if len(island) < 0.1 * len(bm.faces) and all(len(e.link_faces) == 2 for f in island for e in f.edges) and all(near_bore(v) for f in island for v in f.verts):
                tris = [(f.verts[0].co, f.verts[i].co, f.verts[i + 1].co) for f in island for i in range(1, len(f.verts) - 1)]
                if sum(a.dot(b.cross(c)) for a, b, c in tris) < 0:
                    pockets += island
        pocket_set = set(pockets)
        filled = [f for f in filled if f not in pocket_set]
        if pockets:
            bmesh.ops.delete(bm, geom=pockets, context="FACES")
        parts_report["bore_pocket_faces_dropped"] = len(pockets)
        # A wheel cut off one skin stands face to face with what lay against it (a brake lever, a trail leg): as it turns
        # it would graze them. Its inner face steps back by a twentieth of its radius, and what of the carriage reaches
        # into the wheel's drum is pressed back to the cut.
        for wheel in fused:
            side, drum = float(np.sign(wheel["centre"][0] - middle_x)), sk.FUSED_RIM[1] * wheel["radius"]
            plane_x, seen_faces = wheel["inner"] - side * 1e-3 * size, set()
            def inside(v, axis=wheel["centre"], radius=drum):
                return math.hypot(v.co.y - axis[1], v.co.z - axis[2]) <= radius * 1.001

            def outside_plane(v, sign=side, boundary=plane_x):
                return sign * v.co.x > sign * boundary - 1e-4 * size

            of_wheel = set()
            for start in list(bm.faces):
                if start not in seen_faces:
                    verts = {v for f in _island(start, seen_faces) for v in f.verts}
                    if all(inside(v) and outside_plane(v) for v in verts):
                        of_wheel |= verts
            step = plane_x + side * sk.FUSED_GAP * wheel["radius"]
            for v in of_wheel:
                v.co.x = side * max(side * v.co.x, side * step)
            hub = np.array(wheel["centre"][1:3], float)
            pressed = set()
            for e in bm.edges:  # every carriage edge that runs through the drum, also between two points outside it
                if e.verts[0] in of_wheel or min(side * v.co.x for v in e.verts) > side * plane_x + sk.FUSED_PRESS * wheel["radius"]:
                    continue
                p, q = (np.array(v.co[1:3], float) - hub for v in e.verts)
                along = q - p
                at = min(1.0, max(0.0, float(-p @ along / max(along @ along, 1e-12))))
                if np.linalg.norm(p + at * along) <= drum:
                    pressed.update(v for v in e.verts if 0 < side * (v.co.x - plane_x) < sk.FUSED_PRESS * wheel["radius"])
            for v in pressed:
                v.co.x = plane_x
        flat, seen_faces = [], set()  # a loose bit that lay wholly in the gap is now a flat leaf without a volume
        for start in list(bm.faces) if fused else []:
            if start not in seen_faces:
                island = _island(start, seen_faces)
                across = [v.co.x for f in island for v in f.verts]
                if max(across) - min(across) < 2e-3 * size:
                    flat += island
        if flat:
            gone = set(flat)
            filled = [f for f in filled if f not in gone]
            bmesh.ops.delete(bm, geom=flat, context="FACES")
        parts_report["flat_bits_dropped"] = len(flat)
    if ring_layer is not None:
        # Only the turret's underside (facing down) takes the dark hole texel below. The hull's lid over the ring keeps
        # its rim's colour, the roof's, as a vanilla hull keeps its roof when the turret flies off: on the M2A4 a dark
        # lid followed the faceted cut and two strict reviewers saw "a jagged black blob" on the roof in the death.
        for face in filled:
            if face.normal.z < -0.99 and abs(centre(face).z - turret["cut_z"]) < 1e-4 * size:
                face[ring_layer] = 1
    # holes_fill copies the rim's UVs across the cap, which smears the texture into a swirl a reviewer sees when the
    # turret is gone (the death clip): every corner of a cap takes one rim UV, so the cap is one flat colour
    uv = bm.loops.layers.uv.active
    if uv is not None:
        for face in filled:
            first = face.loops[0][uv].uv.copy()
            for loop in face.loops:
                loop[uv].uv = first
# A sheet the model's own surface leaves open along a long edge (a track's inner wall, a fender plate) is one-sided: seen
# from the open side it is culled and the background shows through (a magenta gap between the road wheels from below).
# Each such sheet (the faces joined to the open edge's face that lie within 15 degrees of it) gets a reversed copy.
sheet_edges = [e for e in bm.edges if e.is_boundary and e.calc_length() >= 0.03 * size] if kind == "vehicle" else []
hull_side = lambda f: centre(f).z <= turret["cut_z"]  # (the faces were split and rebuilt: part_of no longer holds them)
sheet_seeds = [e.link_faces[0] for e in sheet_edges if hull_side(e.link_faces[0])]
sheet, queue = set(), list(sheet_seeds)
while queue:
    f = queue.pop()
    if f in sheet:
        continue
    sheet.add(f)
    for edge in f.edges:
        for g in edge.link_faces:
            if g not in sheet and hull_side(g) and g.normal.dot(f.normal) >= math.cos(math.radians(15)):
                queue.append(g)
if sheet:
    copies = [g for g in bmesh.ops.duplicate(bm, geom=list(sheet))["geom"] if isinstance(g, bmesh.types.BMFace)]
    bmesh.ops.reverse_faces(bm, faces=copies)
parts_report["double_sided_sheets"] = {"open_edges": len(sheet_edges), "faces_copied": len(sheet) if sheet else 0}
# Any other open rim longer than the group's vanilla maximum (UNIT-HOLE) bounds a one-sided sheet a player sees through from
# behind (a cog's deck panels and aftercastle planking): it gets a back side, within the triangle budget (line_long_rims).
if request.get("open_rim_limit"):
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    report["lined_rims"] = line_long_rims(bm, int(request["open_rim_limit"]), budget - len(bm.faces))
if kind == "ship":  # a hole in the deck shows the water through the ship: a sheet in the deck's own planking closes it
    report["deck_sheets"] = patch_deck(bm)
bmesh.ops.triangulate(bm, faces=bm.faces[:])
bm.to_mesh(model.data)
bm.free()
# The caps can take the model past the budget: reduce once more (the parts are separate pieces now, so they stay apart).
if triangle_count(model) > budget:
    decimate = model.modifiers.new("decimate", "DECIMATE")
    decimate.decimate_type = "COLLAPSE"
    decimate.ratio = budget / triangle_count(model) * 0.995
    decimate.use_collapse_triangulate = True
    if model.vertex_groups.get("transport_details"):
        decimate.vertex_group = "transport_details"
        decimate.invert_vertex_group = True
        decimate.vertex_group_factor = 1000.0
    elif model.vertex_groups.get("thickened_cards"):
        # a thickened card's rim edges are the shortest in the model: the collapse would fold the card flat again
        decimate.vertex_group = "thickened_cards"
        decimate.invert_vertex_group = True
        decimate.vertex_group_factor = 1000.0
    bpy.context.view_layer.objects.active = model
    bpy.ops.object.modifier_apply(modifier=decimate.name)
    parts_report["second_reduction"] = triangle_count(model)
for group in list(model.vertex_groups):
    model.vertex_groups.remove(group)
# The parts on the final faces. A face off the cut planes belongs to the region its centre lies in. The parts were
# split apart, so each is its own set of vertex-connected pieces: a cap (a face on a cut plane) and any piece take the
# part most of their piece's other faces have, so a cap closes the part it is joined to whichever way it faces.
bm = bmesh.new()
bm.from_mesh(model.data)


def region(c, upper=False):
    if kind == "vehicle" and not turret_cut:
        return "body"
    if kind == "vehicle":
        if c.z <= parts_report["turret_cut"]["cut_z"] and not upper:
            return "body"
        return "barrel" if c.y < parts_report["barrel_cut"]["cut_y"] else "turret"
    if kind == "plane":
        if parts_report.get("wing_discs"):
            return wing_part(c)
        return "propeller" if parts_report["propeller_cut"] and c.y < parts_report["propeller_cut"]["cut_y"] else "body"
    if kind == "artillery":
        return "barrel" if bool(sk.in_barrel(np.array([c[:]]), parts_report["gun_barrel"])[0]) else "body"
    return "body"


def on_cut_plane(face):
    c = centre(face)
    return any(abs((c - co).dot(no)) < 1e-4 * size and abs(face.normal.dot(no)) > 0.99 for co, no in cuts)


parent = list(range(len(bm.verts)))


def find(i):
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i


for face in bm.faces:
    first = face.verts[0].index
    for v in face.verts[1:]:
        parent[find(v.index)] = find(first)
hull_layer = bm.faces.layers.int.get(HULL_LEVEL)
part_layer = bm.faces.layers.int.get(static_parts.PART_LAYER)


def region_of(face):
    if hull_layer is not None and face[hull_layer]:
        return "body"
    known = whole_region.get(face[part_layer]) if part_layer is not None else None
    return region(centre(face), upper=True) if known == "upper" else known or region(centre(face))


votes = {}
for face in bm.faces:
    if not on_cut_plane(face):
        votes.setdefault(find(face.verts[0].index), []).append(region_of(face))
face_part = []
for face in bm.faces:
    piece = votes.get(find(face.verts[0].index))
    face_part.append("body" if hull_layer is not None and face[hull_layer] else (max(set(piece), key=piece.count) if piece else region(centre(face))))
if HULL_LEVEL in model.data.attributes:
    model.data.attributes.remove(model.data.attributes[HULL_LEVEL])
# The caps on a tank's turret cut close the turret ring on the hull and the turret's underside. When the death blows the
# turret off, the ring must read as a hole, not a neat lid: these faces are shaded flat and take one dark texel (below).
ring_layer = bm.faces.layers.int.get(RING_CAP)
ring_caps = [i for i, face in enumerate(bm.faces) if face[ring_layer]] if ring_layer is not None else []
if RING_CAP in model.data.attributes:
    model.data.attributes.remove(model.data.attributes[RING_CAP])
# The clipped tops of hull fittings the turret cut sliced (pieces lying just above the cut) stay on the hull.
if kind == "vehicle":
    turret_pieces = {}
    for i, face in enumerate(bm.faces):
        if face_part[i] == "turret":
            turret_pieces.setdefault(find(face.verts[0].index), []).append(i)
    if turret_pieces:
        keys = list(turret_pieces)
        faces_list = list(bm.faces)
        heights = [[v.co.z for i in turret_pieces[k] for v in faces_list[i].verts] for k in keys]
        top = max(max(h) for h in heights)
        slivers = sk.cut_slivers(heights, parts_report["turret_cut"]["cut_z"], top)
        for k in slivers:
            for i in turret_pieces[keys[k]]:
                face_part[i] = "body"
        parts_report["cut_slivers_kept_on_hull"] = len(slivers)
# A tank's road wheels and track runs (separate pieces in a Smart Mesh) leave the hull: each wheel gets its own bone
# under vanilla's wheel_suspention and spins, the tracks follow wheel_suspention as vanilla's do.
wheel_parts = {}
if kind in ("vehicle", "motorised") and contract["rules"].get("wheels"):
    bm.verts.ensure_lookup_table()
    final_points = np.array([v.co[:] for v in bm.verts])
    final_triangles = np.array([[v.index for v in face.verts] for face in bm.faces])
    if kind == "motorised":
        wheels = (motorised.split_wheels(final_points, final_triangles, truck_axles) if truck_axles else
                  motorised.road_wheels(final_points, final_triangles, contract["rules"]["wheels"]))
        if truck_axles and len(wheels) != len(truck_axles):
            raise ValueError(f"STATIC-WHEELS: separated {len(wheels)} of {len(truck_axles)} tyres. Check for a bridge to the bed or fender.")
        problem = motorised.axle_problem(wheels, (low[0] + high[0]) / 2)
        if problem:
            raise ValueError(f"STATIC-WHEELS: {problem}. Separate each tyre and hub from the chassis and align both sides.")
        gear = {"wheels": wheels, "tracks": []}
    else:
        gear = sk.running_gear(final_points, final_triangles, contract["rules"]["wheels"])
    owner = {}
    for k, wheel in enumerate(gear["wheels"]):
        name_k = f"wheel_{k + 1:02d}"
        wheel_parts[name_k] = {"centre": [float(v) for v in wheel["centre"]], "radius": wheel["radius"]}
        for index in wheel["vertices"]:
            owner[int(index)] = name_k
    for index in gear["tracks"]:
        owner.setdefault(int(index), "tracks")
    for i, face in enumerate(bm.faces):
        if face_part[i] != "body":
            continue
        owners = {owner.get(v.index) for v in face.verts}
        if len(owners) == 1 and None not in owners:
            face_part[i] = owners.pop()
    parts_report["wheels"] = {k: {"centre": [round(v, 3) for v in w["centre"]], "radius": round(w["radius"], 3)} for k, w in wheel_parts.items()}
# A towed gun's two road wheels (separate round pieces, sk.gun_wheels) leave the carriage onto one bone at the axle, as
# vanilla's wheel_base carries both, and turn together in the move.
gun_axle = None
gun_axles = {}  # wheel bone -> the axle's middle and the wheels' radius
if kind == "artillery" and moving:
    for k in range(len(moving["wheels"])):
        part = "wheels" if k == 0 else f"wheels_{k + 1}"
        q = np.array([v.co[:] for face, p in zip(bm.faces, face_part) if p == part for v in face.verts])
        middle = (q.min(axis=0) + q.max(axis=0)) / 2
        axle = {"centre": [float(v) for v in middle], "radius": float(np.ptp(q[:, 2])) / 2}
        gun_axles[contract["parts"][part]] = axle
        pivots[contract["parts"][part]] = axle["centre"]
        if k == 0:
            gun_axle = axle
            sides = [q[q[:, 0] >= middle[0]], q[q[:, 0] < middle[0]]]
            parts_report["gun_wheels"] = [{"centre": [round(float(v), 3) for v in (s.min(axis=0) + s.max(axis=0)) / 2], "radius": round(axle["radius"], 3)} for s in sides]
    parts_report["gun_axles"] = gun_axles
elif kind == "artillery":
    bm.verts.ensure_lookup_table()
    final_points = np.array([v.co[:] for v in bm.verts])
    final_triangles = np.array([[v.index for v in face.verts] for face in bm.faces])
    found_wheels = sk.gun_wheels(final_points, final_triangles, contract["rules"]["wheels"])
    owner = {int(index) for wheel in found_wheels for index in wheel["vertices"]}
    for i, face in enumerate(bm.faces):
        if face_part[i] == "body" and all(v.index in owner for v in face.verts):
            face_part[i] = "wheels"
    if parts_report.get("fused_wheels_cut"):  # a hub plate or brake drum that came off the skin as a piece of its own turns with its wheel
        number, seen_faces = {f: i for i, f in enumerate(bm.faces)}, set()
        for start in list(bm.faces):
            if start in seen_faces:
                continue
            island = _island(start, seen_faces)
            for wheel in found_wheels:
                side, rim = np.sign(wheel["centre"][0] - middle_x), sk.FUSED_RIM[1] * wheel["radius"]
                edge = min(side * final_points[i][0] for i in wheel["vertices"]) - 2e-3 * size
                if all(side * v.co.x >= edge and math.hypot(v.co.y - wheel["centre"][1], v.co.z - wheel["centre"][2]) <= rim for f in island for v in f.verts):
                    for f in island:
                        face_part[number[f]] = "wheels"
    if found_wheels:
        centres = np.array([w["centre"] for w in found_wheels])
        gun_axle = {"centre": [float(v) for v in centres.mean(axis=0)], "radius": float(np.mean([w["radius"] for w in found_wheels]))}
        pivots[contract["parts"]["wheels"]] = gun_axle["centre"]
        gun_axles[contract["parts"]["wheels"]] = gun_axle
    parts_report["gun_wheels"] = [{"centre": [round(float(v), 3) for v in w["centre"]], "radius": round(w["radius"], 3)} for w in found_wheels]
    parts_report["gun_axle"] = gun_axle
vertex_part = {}
for face, part in zip(bm.faces, face_part):
    for v in face.verts:
        vertex_part.setdefault(v.index, set()).add(part)
shared = sum(1 for parts in vertex_part.values() if len(parts) > 1)
if part_layer is not None:
    # which rigid part each source part ended on (triangles), and the parts that went whole onto their bone
    landed = {}
    for face, part in zip(bm.faces, face_part):
        if face[part_layer]:
            where = landed.setdefault(source_parts[face[part_layer] - 1], {})
            where[part] = where.get(part, 0) + 1
    parts_report["source_parts"] = landed
    parts_report["whole_parts"] = {source_parts[k - 1]: where for k, where in sorted(whole_region.items())}
bm.free()
if static_parts.PART_LAYER in model.data.attributes:
    model.data.attributes.remove(model.data.attributes[static_parts.PART_LAYER])
parts_report["caps"] = caps
parts_report["vertices_in_two_parts"] = shared
parts_report["triangles_per_part"] = {p: face_part.count(p) for p in sorted(set(face_part))}
report["parts"] = parts_report

# A spinning propeller sweeps a disc: when the disc reaches below the plane's ground, the plane is lifted by the
# difference, so no blade passes under it (a reviewer saw a blade tip dip below the ground in idle).
if kind == "plane" and parts_report.get("propeller_cut"):
    hub = Vector(pivots["propeller"])
    blades = [Vector(v) for v in arrays(model)[0] if v[1] < parts_report["propeller_cut"]["cut_y"]]
    radius = max(((v - hub) - (v - hub).project(Vector((0, 1, 0)))).length for v in blades) if blades else 0.0
    ground = contract["size"]["ground_share"] * measure
    lift = max(0.0, ground - (hub.z - radius))
    if lift > 0:
        model.data.transform(Matrix.Translation((0, 0, lift)))
        pivots["propeller"] = [hub.x, hub.y, hub.z + lift]
    parts_report["propeller_sweep"] = {"radius": round(radius, 4), "lift": round(lift, 4)}

# ---- 3b. the base slab of a building or landmark: flat top, square outline (lib/static_slab.py) ----
slab, report["slab"] = static_slab.square_mesh(model.data, kind)

# ---- 4. skeleton, weights, collision, locators, material ----
positions, triangles = arrays(model)
low, high = positions.min(axis=0), positions.max(axis=0)
textures = request["textures"]
material = bie.create_shader(SimpleNamespace(shader=[contract["shader"]], diff=[textures["diffuse"]], n=[textures["normal"]], spec=[textures["specular"]]),
                             f"PDXmat_{name}Shape", str(out))
model.data.materials.clear()
model.data.materials.append(material)
while len(model.data.uv_layers) > 1:
    model.data.uv_layers.remove(model.data.uv_layers[-1])
bpy.context.view_layer.objects.active = model
model.select_set(True)
bpy.ops.object.shade_smooth_by_angle(angle=math.radians(CREASE_DEGREES))
mesh = model.data
# The shading keeps every face within the crease angle of its own normal (static_mesh_ops.crease_shading); the ring
# caps are flat.
report["shading"] = crease_shading(mesh, CREASE_DEGREES, flat=ring_caps)
if ring_caps:
    hole = request.get("hole_uv")
    uv = mesh.uv_layers.active.data
    # Only the ring on the hull reads as a hole. The thrown turret's underside keeps the one rim colour its cap took: a
    # dark lid there faced the map camera through the whole flight and a reviewer read it as a black pan (December 2026).
    holed = [p for p in ring_caps if face_part[p] != "turret"]
    if hole:
        for p in holed:
            for loop_index in mesh.polygons[p].loop_indices:
                uv[loop_index].uv = (float(hole[0]), float(hole[1]))
    parts_report["ring_caps"] = {"faces": len(ring_caps), "holed": len(holed), "hole_uv": hole}
if slab is not None:
    report["slab"]["faces_shaded_flat"] = static_slab.shade_flat(mesh, slab)  # a corner shared with its sides must not lean

bone_specs = list(contract["skeleton"]["bones"]) + [{"name": b, "parent": "root", "head_share": None} for b in contract.get("extra_bones", [])]
wheel_parent = "root" if kind == "motorised" else "wheel_suspention"
bone_specs += [{"name": k, "parent": wheel_parent, "head_share": None} for k in wheel_parts]
for k, wheel in wheel_parts.items():
    pivots[k] = wheel["centre"]
rig = None
heads = {}
tank_hinge = None
if kind == "vehicle" and turret_cut and request["motion"].get("death", {}).get("mounted_wreck") and "barrel" in face_part:
    # Put the wreck hinge on the upper lip of the mantlet. The cut then folds
    # into the housing instead of opening a wedge above the drooping gun.
    tube = triangles[np.array(face_part) == "barrel"]
    tank_hinge = list(pivots["barrel_base"])
    rim = positions[np.unique(tube)]
    tank_hinge[2] = float(rim[rim[:, 1] >= rim[:, 1].max() - 0.001 * measure, 2].max())
if bone_specs:
    for spec in bone_specs:
        heads[spec["name"]] = pivots.get(spec["name"]) or sk.box_point(low, high, spec["head_share"])
    armature = bpy.data.armatures.new(f"{name}_rig")
    rig = bpy.data.objects.new(f"{name}_rig", armature)
    scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    for spec in bone_specs:
        bone = armature.edit_bones.new(spec["name"])
        bone.head = Vector(tank_hinge if tank_hinge and spec["name"] == "barrel_base" else heads[spec["name"]])
        bone.tail = bone.head + Vector((0, 0.03 * measure, 0))
        bone.roll = 0.0
    for spec in bone_specs:
        if spec.get("parent"):
            armature.edit_bones[spec["name"]].parent = armature.edit_bones[spec["parent"]]
            armature.edit_bones[spec["name"]].use_connect = False
    bpy.ops.object.mode_set(mode="OBJECT")
    part_bone = {**contract["parts"], **{k: k for k in wheel_parts}}
    groups = {part: model.vertex_groups.new(name=bone) for part, bone in part_bone.items()}
    bm = bmesh.new()
    bm.from_mesh(model.data)
    members = {part: set() for part in part_bone}
    for face, part in zip(bm.faces, face_part):
        for v in face.verts:
            members.setdefault(part, set()).add(v.index)
    bm.free()
    for part, indices in members.items():
        if part in groups and indices:
            groups[part].add(sorted(indices), 1.0, "REPLACE")
    # A part cut off the body is set off its cut by a hair (CUT_CLEARANCE of the height, under a millimetre at game
    # size), so its rim and the body's do not share positions: the file checks weld shared positions, and a turret
    # blown off in a death then read as a seam torn across the hull.
    clearance = CUT_CLEARANCE * float(np.ptp(positions[:, 2]))
    away = {"turret": (0.0, 0.0, clearance), "barrel": (0.0, -clearance, 0.0), "propeller": (0.0, -clearance, 0.0)}
    for bone, disc in parts_report.get("wing_discs", {}).items():
        away[bone] = tuple(-clearance * v for v in disc["axis"])
    if kind == "artillery":  # a towed gun's barrel is set off its cut along its own (elevated) bore
        away["barrel"] = tuple(clearance * float(v) for v in parts_report["gun_barrel"]["axis"])
    if moving:  # parts the file keeps apart were never cut
        away = {}
    for part, vector in away.items():
        for index in members.get(part, ()):
            model.data.vertices[index].co += Vector(vector)
    if any(members.get(part) for part in away):
        parts_report["cut_clearance"] = round(clearance, 5)
    model.parent = rig
    model.modifiers.new("Armature", "ARMATURE").object = rig
    track_rule = contract.get("rules", {}).get("tracks")
    if track_rule and members.get("tracks"):
        scrolling_tracks(members["tracks"], track_rule)
    elif track_rule and request.get("fused_treads") and not wheel_parts:
        # A continuous skin stays rigid on the hull. Only its exposed tread faces change
        # shader and UVs, without adding geometry or opening any seam in the wheel wells.
        faces = sk.fused_tread_faces(positions, triangles)
        if faces:
            # The shader adds V with time. The ground run travels towards +Y
            # relative to the moving tank, so V must decrease towards the rear.
            # Broader shoes keep the end pins legible on a map-scale welded strip.
            tread = dict(track_rule, v_sign=-1., v_per_measure=0.72 * track_rule["v_per_measure"])
            scrolling_tracks(np.unique(triangles[faces]), tread, faces)
            report["tracks"]["fused"] = True
report["bones"] = {b: [round(float(v), 4) for v in h] for b, h in heads.items()}

if contract.get("collision"):
    box = contract["collision"]
    span = high - low
    extent = np.asarray(box["size_share"]) * span
    middle = low + np.asarray(box["centre_share"]) * span
    bottom = low[2] + box["bottom_share"] * span[2]
    x0, x1 = middle[0] - extent[0] / 2, middle[0] + extent[0] / 2
    y0, y1 = middle[1] - extent[1] / 2, middle[1] + extent[1] / 2
    z0, z1 = bottom, bottom + extent[2]
    corners = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    faces = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    box_mesh = bpy.data.meshes.new(box["name"])
    box_mesh.from_pydata(corners, [], faces)
    uv = box_mesh.uv_layers.new(name="UVMap")
    for loop in uv.data:  # one UV for every corner, so the exporter keeps the box's 8 vertices (vanilla's boxes have 8)
        loop.uv = (0.0, 0.0)
    collision = bpy.data.objects.new(box["name"].replace("Shape", "") or "collision", box_mesh)
    scene.collection.objects.link(collision)
    for polygon in box_mesh.polygons:
        polygon.use_smooth = True
    box_mesh.materials.append(bie.create_shader(SimpleNamespace(shader=["Collision"]), "PDXmat_collision", str(out)))
    if rig:
        collision.vertex_groups.new(name="root").add(list(range(8)), 1.0, "REPLACE")
        collision.parent = rig
        collision.modifiers.new("Armature", "ARMATURE").object = rig
    report["collision"] = {"low": [round(v, 4) for v in (x0, y0, z0)], "high": [round(v, 4) for v in (x1, y1, z1)]}
else:
    collision = None

locators = []
for spec in contract.get("locators", []):
    if spec["name"] == "barrel" and "barrel_cut" in parts_report:
        where = parts_report["barrel_cut"]["muzzle"]
    elif kind == "motorised" and spec["name"] in ("left_wheel", "right_wheel"):
        where = motorised.wheel_locator(wheel_parts, spec["name"])
    elif kind == "artillery" and spec["name"] == "muzzle":
        where = parts_report["gun_barrel"]["muzzle"]
    elif kind == "artillery" and spec["name"] == "smoke":
        where = parts_report["gun_barrel"]["pivot"]  # vanilla's breech smoke rides on the barrel's rear
    elif kind == "artillery" and spec["name"] in ("left_wheel", "right_wheel") and len(parts_report.get("gun_wheels", [])) == 2:
        # where each wheel meets the ground (vanilla's tyre-track particles): left is +x, as vanilla's
        wheel = parts_report["gun_wheels"][0 if spec["name"] == "left_wheel" else 1]
        where = [wheel["centre"][0], wheel["centre"][1], wheel["centre"][2] - wheel["radius"]]
    else:
        where = sk.box_point(low, high, spec["share"])
    empty = bpy.data.objects.new(spec["name"], None)
    empty.empty_display_type = "PLAIN_AXES"
    scene.collection.objects.link(empty)
    if spec.get("parent") and rig is not None:
        empty.parent = rig
        empty.parent_type = "BONE"
        empty.parent_bone = spec["parent"]
    bpy.context.view_layer.update()
    empty.matrix_world = Matrix.Translation(Vector(where))
    locators.append(empty)
report["locators"] = {e.name: [round(float(v), 4) for v in e.matrix_world.translation] for e in locators}

# ---- 5. clips ----
clip_reports = {}
if rig is not None and request.get("motion"):
    rest = {bone.name: bone.matrix_local.copy() for bone in rig.data.bones}
    order = [spec["name"] for spec in bone_specs]
    scene.render.fps, scene.render.fps_base = sk.HOI4_FPS, 1.0
    barrel_scale = 1.0
    if "barrel_cut" in parts_report and request.get("vanilla_barrel_length"):
        # A barrel recoils by the share of its own length vanilla's does, not by the share of the hull, and never less than
        # vanilla's recoil at the model's scale (applied per clip below): the M2A4's short 37 mm gun, held to its own
        # length, recoiled a few pixels and two strict reviewers saw no firing motion in the attack.
        barrel_scale = parts_report["barrel_cut"]["length"] / request["vanilla_barrel_length"]
    parents = {spec["name"]: spec.get("parent") for spec in bone_specs}
    # rest positions of each bone's vertices (at most 600 a bone, for speed), for the landing and ground rules
    rest_points = {}
    for part, indices in members.items():
        bone = part_bone.get(part) or part
        if bone in parents and indices:
            chosen = np.array(sorted(indices))[:: max(1, len(indices) // 600)]
            rest_points[bone] = np.vstack([rest_points.get(bone, np.zeros((0, 3))), positions[chosen]])

    def subtree(top):
        found = {top}
        changed = True
        while changed:
            changed = False
            for bone, parent in parents.items():
                if parent in found and bone not in found:
                    found.add(bone)
                    changed = True
        return found

    def moved(world, bones):
        points = [rest_points[b] @ world[b][:3, :3].T + world[b][:3, 3] for b in bones if b in rest_points]
        return np.vstack(points) if points else np.zeros((0, 3))

    def translate(world, bones, vector):
        for b in bones:
            m = np.eye(4)
            m[:3, 3] = vector
            world[b] = m @ world[b]

    # A tank's turret turns only as far as it clears the hull (sk.turret_clear_yaw, measured on this model): vanilla's
    # idle traverse swept the M2A4's anti-aircraft post through a deck fitting. Each clip but the death keeps its turns'
    # shape and timing, scaled toward rest on the side that went past the clear angle (sk.scaled_turns).
    turret_bone = (contract.get("parts") or {}).get("turret")
    clear_yaw = None
    if kind == "vehicle" and turret_cut and turret_bone in parents and "turret" in pivots:
        mounted = sk._mounted_on("turret", contract.get("mounts", {}))
        part_of_face = np.array(face_part)
        turning = triangles[np.isin(part_of_face, sorted(mounted))]
        hull = triangles[part_of_face == "body"]
        clear_yaw = sk.turret_clear_yaw(positions, turning, hull, pivots["turret"], up=2)
        parts_report["turret_clear_yaw"] = [round(clear_yaw[0], 1), round(clear_yaw[1], 1)]
        if sk.turret_is_fixed(clear_yaw):
            parts_report["turret_fixed"] = sk.TURRET_FIXED_MESSAGE

    def twist_degrees(q):
        """The turn of a channel's rotation about the up axis (its twist), in degrees."""
        return math.degrees(2.0 * math.atan2(q[3], q[0]))

    for role, clip in request["motion"].items():
        wreck = None
        droop = None
        if role == "death" and clip.get("mounted_wreck") and clear_yaw is not None and not sk.turret_is_fixed(clear_yaw):
            wreck = sk.wreck_yaw(clip["frames"], clear_yaw)
            clip_reports.setdefault(role, {})["wreck_yaw"] = round(float(wreck[-1]), 2)
            if tank_hinge:
                droop = sk.dropped_gun(positions, tube, hull, tank_hinge, pivots["turret"], wreck)
                clip_reports[role]["wreck_drop"] = round(float(droop[-1]), 2)
        if kind == "motorised":
            motorised.prepare_clip(clip, role, wheel_parts)
            body_surface = sk.mount_surface(positions, triangles, np.isin(np.arange(len(positions)), list(members["body"])))
            share = motorised.suspension_share(clip["bones"]["chassi"], heads["chassi"], wheel_parts, body_surface)
            clip_reports.setdefault(role, {})["suspension_share"] = round(share, 4)
        turret_channel = clip["bones"].get(turret_bone) if turret_bone else None
        turret_turns = None
        if clear_yaw is not None and role != "death" and turret_channel:
            raw = np.unwrap(np.radians([twist_degrees(q) for q in turret_channel["q"]]))
            # the turn before the shot (an attack's `turn` extra about the up axis) is part of the turret's traverse and
            # is scaled with it; played on top of the scaled turns it swung a turret that cannot turn through the hull
            raw = np.radians(sk.turret_turn_with_extras(np.degrees(raw), clip.get("extras", {}).get(turret_bone, [])))
            if role == "move" and request.get("fused_treads") and not wheel_parts and np.max(np.abs(raw)) < 1e-5:
                # With the track planted, a locked-forward gun reads as the
                # pause between shots. Scan the road ahead during the drive.
                raw = math.radians(9) * np.sin(np.linspace(0, 2 * math.pi, clip["frames"]))
                turret_turns = np.degrees(raw)
            turns, shares = sk.scaled_turns(np.degrees(raw), clear_yaw)
            if shares != (1.0, 1.0) or any(sk.is_turret_turn_extra(e) for e in clip.get("extras", {}).get(turret_bone, [])):
                turret_turns = turns  # (a turn extra is played from these turns, so it is not played again below)
            clip_reports.setdefault(role, {})["turret_traverse"] = {"clip": [round(float(np.degrees(raw).min()), 1), round(float(np.degrees(raw).max()), 1)],
                                                                    "shares": [round(shares[0], 3), round(shares[1], 3)]}
        # A fixed turret fires without the turn before the shot: the hull kicks back and settles once instead (sk.hull_kick)
        kicked, kick_pivot = None, None
        hull_bone = (contract.get("parts") or {}).get("body")
        if role == "attack" and parts_report.get("turret_fixed") and hull_bone in parents and "barrel_tip" in clip["bones"]:
            shot = np.linalg.norm(np.array(clip["bones"]["barrel_tip"]["d"]), axis=1)
            kick = sk.FIXED_KICK
            kicked = sk.hull_kick(clip["frames"], shot, kick["degrees"] * kick["gain"], kick["settle_frames"])
            clip_reports.setdefault(role, {})["hull_kick_degrees"] = round(float(kicked.max()), 2)
            hull_points = rest_points.get(hull_bone)
            kick_pivot = None if hull_points is None else [float(hull_points[:, 0].mean()), float(hull_points[:, 1].max()), float(hull_points[:, 2].min())]
        action = bpy.data.actions.new(f"{name}_{role}")
        rig.animation_data_create()
        rig.animation_data.action = action
        frames = clip["frames"]
        # A towed gun's barrel recoils along its own bore by vanilla's tube recoil at the model's scale (static_model.clip_motion),
        # at most `max_barrel_share` of its own length (a one-piece barrel sliding further pokes out behind the breech) and
        # never under STATIC-RECOIL's least.
        gun_recoil, gun_bones = None, {}
        if kind == "artillery":
            gun_bones = {"barrel": contract["parts"]["barrel"], "wheels": contract["parts"]["wheels"], "tube": contract["rules"]["recoil"]["tube"]}
            if clip.get("recoil") and "gun_barrel" in parts_report and contract.get("thrower") != "arm" and not moving.get("bow"):
                back = np.asarray(clip["recoil"], dtype=float)
                rule = contract["rules"]["recoil"]
                limit = max(rule["max_barrel_share"] * parts_report["gun_barrel"]["length"], 1.05 * rule["min_share"] * measure)
                peak = float(back.max(initial=0.0))
                factor = min(1.0, limit / peak) if peak > 1e-9 else 1.0
                gun_recoil = back * factor
                if contract.get("thrower") == "bolt":
                    gun_recoil = gun_recoil[::-1]  # drawn back slowly, shot forward fast: a gun's recoil the other way round in time
                clip_reports.setdefault(role, {})["barrel_recoil"] = {"vanilla_peak": round(peak, 4), "peak": round(peak * factor, 4), "limit": round(limit, 4)}
        arm_turns, rider_poses = None, {}
        if contract.get("thrower") == "arm" and role == "attack":
            swing = {**static_swing.RULE, **(moving.get("swing") or {})}
            gun = parts_report["gun_barrel"]
            sign = static_swing.throw_sign(gun["pivot"], (1.0, 0.0, 0.0), gun["muzzle"])
            arm_turns = sign * static_swing.swing_angles(frames, swing)
            if gun["riders"]:
                riders = static_swing.rider_poses(arm_turns, sign, gun["pivot"], gun["muzzle"], gun["riders"].get("sling"), gun["riders"].get("load"), moving.get("throw"))
                if "weight" in gun["riders"]:
                    riders["weight"] = static_swing.weight_poses(arm_turns, sign, gun["riders"]["weight"])
                rider_poses = {contract["parts"][r]: poses for r, poses in riders.items()}
            clip_reports.setdefault(role, {})["arm_swing_degrees"] = [round(float(arm_turns.min()), 1), round(float(arm_turns.max()), 1)]
        if moving.get("bow") and role == "attack":
            gun = parts_report["gun_barrel"]
            bow = gun["bow"]
            middle = (np.array(gun["pivot"]) + np.array(gun["muzzle"])) / 2
            shot = static_swing.bow_poses(frames, [bow["bow_pivot_1"], bow["bow_pivot_2"]], [bow["cord_pivot_1"], bow["cord_pivot_2"]], bow["nock"], middle, moving.get("shot"))
            rider_poses = {contract["parts"][part]: poses for part, poses in shot.items()}
        if moving.get("haul") and role == "attack":
            haul = parts_report["gun_barrel"]["haul"]
            ropes = []
            for r in range(len(moving["haul"])):
                tied = np.array(haul[f"haul_to_{r + 1}"])
                if moving.get("bow"):  # it holds the cord's middle
                    follow = np.array([a @ c for a, c in zip(shot["bow_1"], shot["cord_1"])])
                else:
                    follow = static_swing.swing_matrices(parts_report["gun_barrel"]["pivot"], (1.0, 0.0, 0.0), arm_turns)
                ropes.append((haul[f"haul_from_{r + 1}"], np.array([m[:3, :3] @ tied + m[:3, 3] for m in follow])))
            drawn = static_swing.haul_poses(ropes, len(moving["haul"][0]), haul["winch"])
            rider_poses = {**rider_poses, **{contract["parts"][part]: poses for part, poses in drawn.items()}}
        # A machine without powder only jolts: vanilla's recoil of the whole gun read as a cannon's shot on a ballista
        kick = 1.0
        if role == "attack" and contract.get("thrower") in ("arm", "bolt"):
            kick = float({**static_swing.BOW_RULE, **(moving.get("shot") or {}), **(moving.get("throw") or {})}["kick_share"])
        # Vanilla's gun rocks about a point near its trail's end: a model with a longer trail for its height would lift its
        # wheels further by the same turn. The carriage plays the share of vanilla's turn that keeps the wheels within
        # STATIC-WHEEL-GROUND's limit (sk.carriage_pitch_share).
        carriage_share = 1.0
        carriage = (contract.get("parts") or {}).get("body") if kind == "artillery" else None
        if carriage and clip["bones"].get(carriage) and gun_bones.get("wheels") in rest_points:
            channel = clip["bones"][carriage]
            everything = np.vstack([rest_points[b] for b in order if b in rest_points])
            height = float(np.ptp(everything[:, 2]))
            limit = sk.CARRIAGE_LIFT_MARGIN * float(contract["rules"]["move_ground"]["max_share"]) * height
            carriage_share = sk.carriage_pitch_share(channel["q"], channel["d"], heads[carriage], rest_points[gun_bones["wheels"]], everything, limit)
            clip_reports.setdefault(role, {})["carriage_turn_share"] = round(carriage_share, 4)
        worlds = []
        for f in range(frames):
            world = {}
            for bone in order:
                c = Vector(heads[bone])
                # a wheel turns only by the spin: vanilla's wheel channels also park its spare wheel bones far away
                channel = None if bone in wheel_parts else clip["bones"].get(bone)
                if bone in gun_axles:  # (each axle keeps vanilla's travel with the carriage)
                    channel = clip["bones"].get(gun_bones["wheels"])
                if bone == gun_bones.get("barrel") and contract.get("thrower") in ("arm", "bolt"):
                    channel = None
                if kind == "artillery" and bone == gun_bones["tube"]:
                    channel = None  # the muzzle rides the one-piece barrel; vanilla's tube telescopes out of its sleeve
                rotation = Quaternion(channel["q"][f]) if channel else Quaternion()
                if wreck is not None and bone == turret_bone:
                    rotation = Quaternion(Vector((0., 0., 1.)), math.radians(float(wreck[f])))
                if droop is not None and bone == "barrel_base":
                    c = Vector(tank_hinge)
                    rotation = Quaternion(Vector((1., 0., 0.)), math.radians(float(droop[f])))
                if kick < 1.0 and (bone == carriage or bone in gun_axles):
                    rotation = Quaternion().slerp(rotation, kick)
                if carriage_share < 1.0 and bone == carriage:
                    rotation = Quaternion().slerp(rotation, carriage_share)
                if turret_turns is not None and bone == turret_bone:
                    # keep the channel's swing, replace its twist about the up axis by the scaled turn
                    twist = Quaternion(Vector((0.0, 0.0, 1.0)), math.radians(twist_degrees(channel["q"][f])))
                    rotation = Quaternion(Vector((0.0, 0.0, 1.0)), math.radians(float(turret_turns[f]))) @ twist.inverted() @ rotation
                shift = Vector(channel["d"][f]) * (sk.recoil_share(barrel_scale, clip["scale"]) if bone.startswith("barrel") and channel else 1.0) if channel else Vector()
                if kick < 1.0 and (bone == carriage or bone in gun_axles):
                    shift = shift * kick
                if gun_recoil is not None and bone == gun_bones["barrel"]:
                    shift = Vector(parts_report["gun_barrel"]["axis"]) * -float(gun_recoil[f])
                if arm_turns is not None and bone == gun_bones["barrel"]:
                    rotation = Quaternion(Vector((1.0, 0.0, 0.0)), math.radians(float(arm_turns[f])))
                spin = clip.get("wheel_spin")
                gun_wheel = bone in gun_axles
                if spin and (bone in wheel_parts or gun_wheel):
                    # vanilla's road wheel turn, scaled so the rim moves as far as vanilla's: a smaller wheel turns faster
                    radius = gun_axles[bone]["radius"] if gun_wheel else wheel_parts[bone]["radius"]
                    if kind == "motorised":
                        radius = spin["radius"]  # tyres on a common axle keep the same phase through the loop
                    turn = spin["degrees"][f] * spin["radius"] / max(radius, 1e-6) * kick
                    # (a gun's wheel bone keeps vanilla's travel with the carriage but turns only by the spin)
                    rotation = (Quaternion() if gun_wheel else rotation) @ Quaternion(Vector((1.0, 0.0, 0.0)), math.radians(turn))
                for extra in clip.get("extras", {}).get(bone, []):
                    if turret_turns is not None and bone == turret_bone and sk.is_turret_turn_extra(extra):
                        continue
                    if extra["type"] == "turn":
                        rotation = rotation @ Quaternion(Vector(extra["axis"]), math.radians(extra["degrees"][f]))
                    elif extra["type"] == "spin":
                        rotation = rotation @ Quaternion(Vector(extra["axis"]), math.radians(extra["degrees_per_frame"] * f))
                local = np.array(Matrix.Translation(c + shift) @ rotation.to_matrix().to_4x4() @ Matrix.Translation(-c))
                if kicked is not None and bone == hull_bone and kick_pivot is not None:
                    # nose up about the hull's rear foot, so no part of it goes below the ground (it would lift the running gear)
                    pitch = Matrix.Rotation(-math.radians(float(kicked[f])), 4, "X")
                    local = np.array(Matrix.Translation(Vector(kick_pivot)) @ pitch @ Matrix.Translation(-Vector(kick_pivot))) @ local
                if bone in rider_poses:
                    local = rider_poses[bone][f]
                world[bone] = (world[parents[bone]] if parents.get(bone) else np.eye(4)) @ local
            worlds.append(world)
        rules = {}
        if role == "move" and request.get("tow_trails") and kind == "artillery" and not moving and gun_axles:
            axle = gun_bones["wheels"]
            centre = np.asarray(heads[axle])
            pitch = sk.tow_pitch(positions[sorted(members["body"])], positions[sorted(members["wheels"])],
                                 centre, gun_axles[axle]["radius"], worlds, carriage, axle)
            if pitch:
                # The carriage and gun turn together. The undisturbed axle keeps
                # both tyres on the ground and their original phase and speed.
                rigid = subtree(carriage) - subtree(axle)
                for world in worlds:
                    pivot = Vector(sk._apply(world[axle], centre[None])[0])
                    turn = np.array(Matrix.Translation(pivot) @ Matrix.Rotation(pitch, 4, "X") @ Matrix.Translation(-pivot))
                    for bone in rigid:
                        world[bone] = turn @ world[bone]
                rules["tow_pitch_degrees"] = round(math.degrees(pitch), 3)
        # In a death, a mounted part that flies off (a tank's turret) is free: it lands clear of the hull and on the ground.
        free = set()
        if role == "death":
            gap = (contract.get("rigid") or {}).get("max_gap_share", 0.01) * measure
            for bone in contract.get("mounts", {}):
                channel = clip["bones"].get(bone)
                if channel and float(np.linalg.norm(np.array(channel["d"]), axis=1).max()) > gap:
                    # (a part with no vertices, such as an uncut tank's turret, has nothing to land)
                    if not any(bone in subtree(other) for other in free) and any(b in rest_points for b in subtree(bone)):
                        free |= subtree(bone)
        body = [b for b in order if b not in free]
        if free:
            centres = np.array([moved(w, free).mean(axis=0) for w in worlds])
            progress = sk.flight_progress(centres)
            # it lands on its flat base: the turn that sets its up axis back to world up is eased in over the flight
            top = next(bone for bone in order if bone in free)
            settle = sk.upright_turn(worlds[-1][top])
            settle_q = sk._quaternion_from_matrix(settle)
            for w, share, centre in zip(worlds, progress, centres):
                turn = np.eye(4)
                turn[:3, :3] = sk.quaternion_matrix(sk._slerp(np.array([1.0, 0.0, 0.0, 0.0]), settle_q, float(share)))
                about = np.eye(4)
                about[:3, 3] = centre
                back = np.eye(4)
                back[:3, 3] = -centre
                for bone in free:
                    w[bone] = about @ turn @ back @ w[bone]
            rules["landing_turn_degrees"] = round(sk.rotation_angle(settle_q), 1)
            # it comes down on the ground: vanilla's flight ends where vanilla's turret lay, which after the turn upright
            # left the Smart Mesh turret's base a third of the height in the air; the drop is eased in with the flight
            drop = max(0.0, float(moved(worlds[-1], free)[:, 2].min()))
            for w, share in zip(worlds, progress):
                translate(w, free, (0.0, 0.0, -drop * float(share) ** 2))
            rules["landing_drop"] = round(drop, 4)
            shift = sk.landing_shift(moved(worlds[-1], free), moved(worlds[-1], body))
            for w, share in zip(worlds, progress):
                translate(w, free, shift * share)
            rules["landing_shift"] = [round(float(v), 4) for v in shift]
            # on its way off it passes over the hull, never through it (sk.flight_clearance)
            over = sk.flight_clearance([moved(w, free) for w in worlds], [moved(w, body) for w in worlds], [float(s) > 0.0 for s in progress],
                                       margin=0.01 * measure)
            for w, lift in zip(worlds, over):
                translate(w, free, (0.0, 0.0, float(lift)))
            rules["flight_lift_max"], rules["flight_lift_end"] = round(float(over.max()), 4), round(float(over[-1]), 4)
        # A fixed gun or a short arc of clear travel still needs a visible wreck.
        # Roll every bone together before measuring contact, including the wheels.
        grounded_wreck = kind == "vehicle" and role == "death" and not free
        if grounded_wreck:
            rules["wreck_hull_roll"] = sk.settle_wreck(worlds, droop)
        if grounded_wreck or (kind == "vehicle" and not wheel_parts and not free):
            contact = {part_bone[key]: positions[sorted(members[key])] for key in ("body", "tracks", *wheel_parts) if members.get(key)}
            lifts = sk.ground_tank(worlds, contact, role == "move")
            rules["body_lift_max"] = round(float(lifts.max()), 4)
        elif kind in ("vehicle", "artillery"):
            if kind == "vehicle" and free and not wheel_parts:
                # The ejected assembly lands independently. Ground only the
                # hull and leave the separate flight path intact.
                body_worlds = [{bone: w[bone] for bone in body} for w in worlds]
                sk.ground_tank(body_worlds, {part_bone["body"]: positions[sorted(members["body"])]}, False)
            lifts = np.zeros(frames) if role == "death" or kind == "vehicle" else sk.ground_lift([moved(w, body)[:, 2].min() for w in worlds])
            for w, lift in zip(worlds, lifts):
                translate(w, order, (0.0, 0.0, lift))
            rules["body_lift_max"] = round(float(lifts.max()), 4)
            if free:
                free_lifts = sk.ground_lift([moved(w, free)[:, 2].min() for w in worlds])
                for w, lift in zip(worlds, free_lifts):
                    translate(w, free, (0.0, 0.0, lift))
                rules["free_lift_max"] = round(float(free_lifts.max()), 4)
        previous = {}
        for f, world in enumerate(worlds):
            for bone in order:
                parent = parents.get(bone)
                local = np.linalg.inv(world[parent]) @ world[bone] if parent else world[bone]
                basis = rest[bone].inverted() @ Matrix(local.tolist()) @ rest[bone]
                location, quaternion, grown = basis.decompose()
                if bone in previous and previous[bone].dot(quaternion) < 0:
                    quaternion.negate()
                previous[bone] = quaternion.copy()
                pose = rig.pose.bones[bone]
                pose.rotation_mode = "QUATERNION"
                pose.location, pose.rotation_quaternion = location, quaternion
                pose.keyframe_insert("location", frame=f + 1)
                pose.keyframe_insert("rotation_quaternion", frame=f + 1)
                if bone in rider_poses:  # a stone that is gone is shrunk away
                    pose.scale = grown
                    pose.keyframe_insert("scale", frame=f + 1)
        path = out / f"{name}_{role}.anim"
        bpy.context.view_layer.objects.active = rig
        scene.frame_start, scene.frame_end = 1, frames
        hoi4_tools.export_clip(bie, path, rig, 1, frames, sk.HOI4_FPS)
        clip_reports[role] = {**clip_reports.get(role, {}), "frames": frames, "file": path.name, **rules}
    for pose in rig.pose.bones:
        pose.location, pose.rotation_quaternion, pose.scale = Vector(), Quaternion(), Vector((1.0, 1.0, 1.0))
    rig.animation_data.action = None
report["clips"] = clip_reports

# ---- export the mesh ----
if rig is not None:
    rig.data.pose_position = "REST"
bpy.context.view_layer.update()
bpy.ops.object.select_all(action="DESELECT")
for obj in [model] + ([collision] if collision else []) + locators:
    obj.select_set(True)
bpy.context.view_layer.objects.active = model
if hoi4_tools.package():
    for index, obj in enumerate([model] + ([collision] if collision else [])):
        obj["hoi4_shape"] = obj.data.name
        bie.set_mesh_index(obj, index)
mesh_path = out / f"{name}.mesh"
bie.export_meshfile(str(mesh_path), exp_mesh=True, exp_skel=rig is not None, exp_locs=True, exp_selected=True, as_blendshape=False,
                    split_verts=False, sort_verts="+", plain_txt=False)
report["mesh"] = mesh_path.name
report["triangles"] = triangle_count(model)
final_points, final_triangles = arrays(model)
report["open_edges_final"] = sk.open_edge_count(tripo_shape.weld(final_points, size * 1e-5)[final_triangles])
report["box"] = {"low": [round(float(v), 4) for v in low], "high": [round(float(v), 4) for v in high]}
if request.get("blend"):
    bpy.ops.wm.save_as_mainfile(filepath=request["blend"])
Path(request["report"]).write_text(json.dumps(report, indent=1), encoding="utf-8")
print("STATIC_MODEL_DONE", mesh_path)
