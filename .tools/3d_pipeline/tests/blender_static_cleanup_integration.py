"""Blender-side test of the static route's surface cleanup (tripo/static_mesh_ops.py) on a procedural model.

Run with the lock-selected Blender:
    blender --background --factory-startup --python-exit-code 1 --python .tools/3d_pipeline/tests/blender_static_cleanup_integration.py
The model is a closed hull box with a closed thin barrel, an open wedge flake on its deck, a needle sliver hanging off an
open plate, and a flat one-sided disc card beside it. Then the shading rule (`crease_shading`) runs on a box carrying
smooth imported normals, a pointed cone and a sphere with one face asked flat. Last, `snap_to_source` moves vertices
pushed off a sphere back onto it and leaves one pushed less than its limit. It fails on the first unmet expectation.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT))

from tripo.static_mesh_ops import CARD_GROUP, CREASE_DEGREES, bm_arrays, card_cost, crease_shading, cut_webs, line_long_rims, remove_slivers, snap_to_source, thicken_cards

from lib import static_kinds as sk


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(f"STATIC_CLEANUP_INTEGRATION_FAILED: {message}")


def build() -> bmesh.types.BMesh:
    bm = bmesh.new()
    bm.loops.layers.uv.new("UVMap")
    bmesh.ops.create_cube(bm, size=1.0)  # the hull: -0.5 to 0.5
    # a closed thin barrel
    bmesh.ops.create_cone(bm, cap_ends=True, segments=8, radius1=0.02, radius2=0.02, depth=1.0,
                          matrix=Matrix.Translation((0.0, -1.0, 0.3)) @ Matrix.Rotation(math.pi / 2, 4, "X"))
    # an open wedge flake on the deck (two side plates and the sloped strip)
    o = (0.1, 0.1, 0.5)
    v = [bm.verts.new(c) for c in [o, (o[0], o[1] + 0.04, o[2]), (o[0], o[1], o[2] + 0.04),
                                   (o[0] + 0.005, o[1], o[2]), (o[0] + 0.005, o[1] + 0.04, o[2]), (o[0] + 0.005, o[1], o[2] + 0.04)]]
    for a, b, c in [(0, 1, 2), (3, 5, 4), (1, 4, 5), (1, 5, 2)]:
        bm.faces.new((v[a], v[b], v[c]))
    # an open plate with a needle sliver hanging off its edge
    plate = [bm.verts.new(c) for c in [(1.0, 0.0, 0.0), (1.5, 0.0, 0.0), (1.5, 0.5, 0.0), (1.0, 0.5, 0.0)]]
    bm.faces.new((plate[0], plate[1], plate[2]))
    bm.faces.new((plate[0], plate[2], plate[3]))
    near = bm.verts.new((1.01, 0.0, 0.0))
    tip = bm.verts.new((1.0, -0.6, 0.3))
    bm.faces.new((near, plate[0], tip))
    # a flat one-sided card: a fan disc facing x, a little off the hull's side
    centre = bm.verts.new((-0.6, 0.0, 0.0))
    ring = [bm.verts.new((-0.6, 0.3 * math.cos(a), 0.3 * math.sin(a))) for a in [k * math.tau / 12 for k in range(12)]]
    for k in range(12):
        bm.faces.new((centre, ring[k], ring[(k + 1) % 12]))
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    return bm


def main() -> None:
    bm = build()
    size = 2.6
    points, triangles = bm_arrays(bm)
    before = len(triangles)
    sliver = remove_slivers(bm, size)
    expect(sliver["needles_removed"] == 1, f"one needle removed, got {sliver}")
    expect(sliver["flakes_removed"] == 1 and sliver["flake_triangles"] == 4, f"the wedge flake removed, got {sliver}")
    expect(sliver["triangles_after"] == before - 5, f"only the needle and the flake go, got {sliver}")
    points, triangles = bm_arrays(bm)
    expect(sum(1 for p in points if abs(p[0]) < 0.03 and abs(p[2] - 0.3) < 0.03 and p[1] < -0.45) >= 16, "the closed barrel stays")
    cost = card_cost(bm, size)
    expect(cost > 0, "the card costs triangles")
    cards = thicken_cards(bm, size)
    expect(cards["thickened"] >= 1, f"the disc card is thickened, got {cards}")
    points, triangles = bm_arrays(bm)
    card = [p for p in points if abs(p[0] + 0.6) < 0.05]
    expect(len(card) > 13, "the card got a second layer")
    xs = sorted(p[0] for p in card)
    thickness = xs[-1] - xs[0]
    expect(abs(thickness - min(sk.CARD_THICKNESS_SHARE * size, sk.CARD_SIDE_SHARE * 0.6)) < 1e-4, f"the card is the rule's thickness, got {thickness}")
    expect(abs((xs[-1] + xs[0]) / 2 + 0.6) < 1e-5, "the thickness is centred on the sheet")
    open_card = [e for e in bm.edges if e.is_boundary and all(abs(v.co.x + 0.6) < 0.05 for v in e.verts)]
    expect(not open_card, f"the card has no open edge left, got {len(open_card)}")
    deform = bm.verts.layers.deform.active
    marked = [v for v in bm.verts if deform is not None and v[deform].get(CARD_GROUP, 0.0) > 0.5]
    on_disc = [v for v in marked if abs(v.co.x + 0.6) < 0.05]
    expect(len(on_disc) == len(card), f"every disc vertex is marked for the reduction, got {len(on_disc)} of {len(card)}")
    expect(all(abs(v.co.x + 0.6) < 0.05 or v.co.x > 0.9 for v in marked), "only card vertices (the disc, the open plate) are marked")
    mesh = bpy.data.meshes.new("cleanup")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new("cleanup", mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.vertex_groups.new(name="thickened_cards")
    weighted = sum(1 for v in mesh.vertices for g in v.groups if g.group == CARD_GROUP and g.weight > 0.5)
    expect(weighted == len(marked), "the marks reach the mesh's vertex group")
    shading = check_shading()
    snap = check_snap()
    folded = check_folded_card()
    lined = check_lined_rims()
    web = check_refilled_web()
    print("STATIC_CLEANUP_INTEGRATION_OK", sliver, cards["thickened"], round(thickness, 4), shading, snap, folded, lined, web)


def check_folded_card() -> dict:
    """A card whose faces turn against each other: the solidify offsets some vertex far along a near-cancelled normal,
    which the mitre limit pulls back, so the thickened card stays within the sheet's own bounds."""

    bm = bmesh.new()
    centre = bm.verts.new((0.0, 0.0, 0.0))
    ring = [bm.verts.new((0.0, 0.3 * math.cos(a), 0.3 * math.sin(a))) for a in [k * math.tau / 12 for k in range(12)]]
    for k in range(12):
        face = (centre, ring[k], ring[(k + 1) % 12])
        bm.faces.new(face if k not in (3, 4) else (face[0], face[2], face[1]))
    flap = bm.verts.new((0.004, 0.0, 0.0))
    bm.faces.new((centre, ring[0], flap))
    sheet = [v.co.copy() for v in bm.verts]
    found = thicken_cards(bm, 1.0)
    far = max(min((v.co - p).length for p in sheet) for v in bm.verts)
    thickness = found["cards"][0]["thickness"]
    expect(found["thickened"] == 1 and far <= 2.0 * thickness + 1e-6, f"no vertex shoots off the folded card, got {far} for thickness {thickness}: {found}")
    bm.free()
    return {"far": round(far, 4), "thickness": thickness}


def check_lined_rims() -> dict:
    """An open grid sheet gets a back side when its rim is longer than the limit, and is left when it is not."""

    def grid():
        bm = bmesh.new()
        bmesh.ops.create_grid(bm, x_segments=8, y_segments=8, size=1.0)
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
        return bm

    bm = grid()
    faces = len(bm.faces)
    kept = line_long_rims(bm, 64, 10000)
    expect(len(bm.faces) == faces and kept["longest_after"] == 32, f"a rim under the limit is left, got {kept}")
    done = line_long_rims(bm, 24, 10000)
    points, triangles = bm_arrays(bm)
    expect(len(triangles) == 2 * faces and done["longest_before"] == 32 and done["longest_after"] == 0, f"the whole sheet gets a back side, got {done}")
    bm.free()
    bm = grid()
    done = line_long_rims(bm, 24, 70)
    expect(len(bm.faces) <= faces + 70 and done["sheet_faces"] == 0 and done["rim_faces"] > 0, f"without room only the rim faces are lined, got {done}")
    bm.free()
    return done


def worst_lean(mesh) -> float:
    """The largest angle in degrees between a corner's shading normal and its own face's normal."""

    return max(math.degrees(math.acos(max(-1.0, min(1.0, mesh.corner_normals[i].vector.dot(p.normal))))) for p in mesh.polygons for i in p.loop_indices)


def shaded(make, name):
    bpy.ops.object.select_all(action="DESELECT")
    make()
    obj = bpy.context.active_object
    obj.name = name
    bpy.ops.object.shade_smooth_by_angle(angle=math.radians(CREASE_DEGREES))
    return obj.data


def check_refilled_web() -> dict:
    """Two stays from one masthead with a closed hole between them: the new face is a web and is cut, the stays stay."""

    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)  # the hull, 10 long: the model's size the rigging rule measures against
    bmesh.ops.scale(bm, vec=(10.0, 2.0, 1.0), verts=bm.verts)
    head = Vector((0.0, 0.0, 6.0))
    feet = [Vector((4.0, -0.6, 0.5)), Vector((4.0, 0.6, 0.5))]
    ropes = []
    for foot in feet:  # a stay: a thin three-sided tube, open at its ends
        ring = [Vector((0.02, 0.0, 0.0)), Vector((-0.01, 0.017, 0.0)), Vector((-0.01, -0.017, 0.0))]
        lower = [bm.verts.new(foot + offset) for offset in ring]
        upper = [bm.verts.new(head + offset) for offset in ring]
        for i in range(3):
            j = (i + 1) % 3
            ropes += [bm.faces.new((lower[i], lower[j], upper[j])), bm.faces.new((lower[i], upper[j], upper[i]))]
        ropes_end = (lower, upper)
        if foot is feet[0]:
            first = ropes_end
    web = bm.faces.new((first[1][0], first[0][0], ropes_end[0][0]))  # what hole closing leaves between the stays
    faces_before = len(bm.faces)
    cut = cut_webs(bm)
    result = {"web_cut": cut, "faces_removed": faces_before - len(bm.faces),
              "stays_kept": all(face.is_valid for face in ropes), "web_gone": not web.is_valid, "again": cut_webs(bm)}
    expect(cut == 1 and result["web_gone"] and result["stays_kept"] and result["again"] == 0, f"only the web goes, got {result}")
    bm.free()
    return result


def check_shading() -> dict:
    # a box with one smooth normal a vertex (as Tripo's GLB brings them): every corner 54.7 degrees off its face
    box = shaded(lambda: bpy.ops.mesh.primitive_cube_add(size=1.0, location=(10, 0, 0)), "imported_box")
    box.normals_split_custom_set_from_vertices([v.co.normalized() for v in box.vertices])
    expect(worst_lean(box) > 50, f"the imported normals lean, got {worst_lean(box):.1f}")
    found = crease_shading(box)
    expect(found["imported_normals_cleared"] and found["faces_leaning_imported"] == 6, f"the imported normals are found and dropped, got {found}")
    expect(worst_lean(box) < 1e-3, f"the box shades flat, got {worst_lean(box):.2f}")
    # a pointed cone: neighbouring sides 30 degrees apart (smooth), but the fan round the tip spans all of them
    cone = shaded(lambda: bpy.ops.mesh.primitive_cone_add(vertices=12, radius1=0.2, depth=3.0, location=(14, 0, 0)), "cone")
    expect(worst_lean(cone) > CREASE_DEGREES, f"the tip's fan leans, got {worst_lean(cone):.1f}")
    found = crease_shading(cone)
    expect(found["faces_leaning"] >= 12 and found["faces_leaning_after"] == 0, f"the sides at the tip are made flat, got {found}")
    expect(worst_lean(cone) <= CREASE_DEGREES + 1e-3, f"no corner leans past the crease, got {worst_lean(cone):.2f}")
    # a smooth sphere stays smooth, but a face asked flat takes its own normal
    sphere = shaded(lambda: bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, location=(18, 0, 0)), "sphere")
    asked = 100
    found = crease_shading(sphere, flat=[asked])
    expect(found["faces_shaded_flat"] == 1, f"only the face asked is flat, got {found}")
    face = sphere.polygons[asked]
    expect(all(sphere.corner_normals[i].vector.dot(face.normal) > 0.9999 for i in face.loop_indices), "the face asked flat takes its normal")
    other = sphere.polygons[asked + 30]
    expect(any(sphere.corner_normals[i].vector.dot(other.normal) < 0.9999 for i in other.loop_indices), "the rest of the sphere stays smooth")
    return {"box": round(worst_lean(box), 3), "cone": round(worst_lean(cone), 2), "sphere": round(worst_lean(sphere), 2)}


def check_snap() -> dict:
    # the source: a UV sphere of radius 1 (size 2); the reduced copy has three vertices pushed 0.1 out and one 0.002 out
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, radius=1.0, location=(0, 0, 0))
    source = bpy.context.active_object.data
    bm = bmesh.new()
    bm.from_mesh(source)
    faces = len(bm.faces)
    bm.verts.ensure_lookup_table()
    far = [bm.verts[i] for i in (5, 40, 90)]
    kept = [co.copy() for co in (v.co for v in far)]
    for vert in far:
        vert.co = vert.co * 1.1
    near = bm.verts[60]
    near.co = near.co * 1.002
    found = snap_to_source(bm, source, 2.0, "static_part")
    expect(found["moved"] == 3, f"the three far vertices move, got {found}")
    expect(all((v.co - k).length < 1e-4 for v, k in zip(far, kept)), "they land back on the sphere's vertices")
    expect(abs(near.co.length - 1.002) < 1e-6, "the vertex inside the limit stays")
    expect(found["after_max_median"][0] <= found["share"] + 1e-6, f"nothing is left past the limit, got {found}")
    expect(len(bm.faces) == faces, "no face is added or removed")
    bm.free()
    return {"moved": found["moved"], "before_max": found["before_max_median"][0]}


main()
