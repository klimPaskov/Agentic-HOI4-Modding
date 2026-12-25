"""Blender-side test of loose part edits on a procedural rigged body with a prop between its feet.

Run with the lock-selected Blender:
    blender --background --python-exit-code 1 --python .tools/3d_pipeline/tests/blender_loose_parts_integration.py
It writes only temporary .blend files and fails on the first unmet expectation.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT / "adapter"))

import blender_worker
import manual_creature_rig

BODY_VERTICES = 8


def make_unit(path: Path, second_prop: bool = False) -> None:
    """A 2 m box body and a small box prop standing between its feet, weighted to both feet."""

    blender_worker.clear_scene()
    working = bpy.data.collections.new("WORKING")
    bpy.context.scene.collection.children.link(working)
    rig_data = bpy.data.armatures.new("test_rig")
    rig = bpy.data.objects.new("test_rig", rig_data)
    working.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    for name, head, tail in (("Hips", (0, 0, 1.0), (0, 0, 1.2)), ("LeftFoot", (0.2, 0, 0.1), (0.2, -0.1, 0.0)), ("RightFoot", (-0.2, 0, 0.1), (-0.2, -0.1, 0.0))):
        bone = rig_data.edit_bones.new(name)
        bone.head, bone.tail = head, tail
    bpy.ops.object.mode_set(mode="OBJECT")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((0, 0, 1.0)) @ Matrix.Diagonal((0.6, 0.3, 2.0, 1.0)))
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((0, -0.2, 0.25)) @ Matrix.Diagonal((0.08, 0.08, 0.5, 1.0)))
    if second_prop:
        bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((0, -.22, 1.3)) @ Matrix.Diagonal((.1, .1, .2, 1.0)))
    mesh = bpy.data.meshes.new("test_unit")
    bm.to_mesh(mesh)
    bm.free()
    unit = bpy.data.objects.new("test_unit", mesh)
    working.objects.link(unit)
    unit["hoi4_working"] = True
    unit.modifiers.new("Armature", "ARMATURE").object = rig
    hips, left, right = (unit.vertex_groups.new(name=name) for name in ("Hips", "LeftFoot", "RightFoot"))
    hips.add(list(range(BODY_VERTICES)), 1.0, "REPLACE")
    prop = list(range(BODY_VERTICES, len(mesh.vertices)))
    left.add(prop, 0.5, "REPLACE")
    right.add(prop, 0.5, "REPLACE")
    bpy.ops.wm.save_as_mainfile(filepath=str(path))


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def run(job: Path, checkpoint: str, rules: list) -> dict:
    return manual_creature_rig.edit_loose_parts(
        {"job_root": str(job), "payload": {"blend_rel": "unit.blend", "checkpoint_rel": checkpoint, "rules": rules}},
        vars(blender_worker),
    )


def check_drop_with_weights(job, between_feet):
    """Deleting one prop must preserve a new binding on another in the same mesh."""
    make_unit(job / "unit.blend", second_prop=True)
    rules = [{"action": "drop", "box": between_feet},
             {"action": "follow", "box": {"z": [.55, .75]}}]
    run(job, "mixed.blend", rules)
    bpy.ops.wm.open_mainfile(filepath=str(job / "mixed.blend"))
    unit = bpy.data.objects["test_unit"]
    kept = [v for v in unit.data.vertices if v.co.y < -.16]
    expect(len(kept) == 8 and min(v.co.z for v in kept) > 1., "only the upper prop should remain")
    for vertex in kept:
        weights = {unit.vertex_groups[g.group].name: g.weight for g in vertex.groups if g.weight > 0}
        expect(weights == {"Hips": 1.0}, f"dropping the lower prop reset a following prop: {weights}")


def main() -> None:
    between_feet = {"x": [-0.1, 0.1], "z": [-0.01, 0.3]}
    with tempfile.TemporaryDirectory(prefix="hoi4_loose_parts_test_") as temporary:
        job = Path(temporary)
        make_unit(job / "unit.blend")
        bound = run(job, "bound.blend", [{"action": "bind", "bone": "Hips", "box": between_feet}])
        expect(len(bound["edited_parts"]) == 1 and bound["edited_parts"][0]["vertices"] == 8, f"one prop expected: {bound['edited_parts']}")
        bpy.ops.wm.open_mainfile(filepath=str(job / "bound.blend"))
        unit = bpy.data.objects["test_unit"]
        names = {group.index: group.name for group in unit.vertex_groups}
        for vertex in unit.data.vertices[BODY_VERTICES:]:
            weights = {names[item.group]: item.weight for item in vertex.groups if item.weight > 0}
            expect(weights == {"Hips": 1.0}, f"prop vertex {vertex.index} weights {weights}")
        expect(len(unit.data.vertices) == 16, "binding keeps every vertex")
        bpy.ops.wm.open_mainfile(filepath=str(job / "unit.blend"))
        followed = run(job, "followed.blend", [{"action": "follow", "box": between_feet}])
        expect(followed["edited_parts"][0]["action"] == "follow", "the prop must follow the body")
        bpy.ops.wm.open_mainfile(filepath=str(job / "followed.blend"))
        unit = bpy.data.objects["test_unit"]
        names = {group.index: group.name for group in unit.vertex_groups}
        for vertex in unit.data.vertices[BODY_VERTICES:]:
            weights = {names[item.group]: item.weight for item in vertex.groups if item.weight > 0}
            expect(weights == {"Hips": 1.0}, f"a following vertex takes the nearest body vertex's weights: {vertex.index} {weights}")
        expect(len(unit.data.vertices) == 16, "following keeps every vertex")
        bpy.ops.wm.open_mainfile(filepath=str(job / "unit.blend"))
        dropped = run(job, "dropped.blend", [{"action": "drop", "box": between_feet}])
        expect(dropped["edited_parts"][0]["action"] == "drop", "the prop must be dropped")
        bpy.ops.wm.open_mainfile(filepath=str(job / "dropped.blend"))
        expect(len(bpy.data.objects["test_unit"].data.vertices) == BODY_VERTICES, "only the body remains")
        try:
            run(job, "missed.blend", [{"action": "drop", "box": {"x": [0.4, 0.5]}}])
        except RuntimeError as error:
            expect("matched no part" in str(error), str(error))
        else:
            raise AssertionError("a rule that matches nothing must fail")
        check_drop_with_weights(job, between_feet)
    print("loose parts integration: pass")


main()
