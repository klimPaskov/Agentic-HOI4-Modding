"""Adapt HOI4 Blender Tools to the structured worker. Keep the written files as the source of proof."""

from __future__ import annotations

import hashlib
import importlib
import math
from pathlib import Path

from hoi4_addon import package


def operations():
    """Import the file operations alone. No persistent registration or UI operator is needed."""
    name = package()
    if not name:
        return None
    module = importlib.import_module(name + ".blender_export")
    names = ("PDX_MESHINDEX", "PDX_SHADER", "export_meshfile", "export_animfile", "import_meshfile",
             "import_animfile", "list_scene_pdx_meshes", "set_mesh_index")
    return {
        **{key: getattr(module, key) for key in names},
        "module": module, "native": True, "worker": importlib.import_module(name + ".worker"),
        "manifest": str(Path(module.__file__).with_name("blender_manifest.toml")),
    }


def tagged_meshes(objects, pdx):
    """Retain the texture filenames of meshes authored with an earlier version of the kit."""
    for index, obj in enumerate(objects):
        if obj.get("hoi4_source"):
            continue
        pdx["set_mesh_index"](obj, index)
        for material in obj.data.materials:
            if material is None:
                continue
            shader = material.get("hoi4_pdx_shader") or material.get("shader")
            if shader:
                material["hoi4_shader"] = shader
            if material.node_tree is None:
                continue
            for role, key in (("DIFFUSE", "diff"), ("NORMAL", "n"), ("SPECULAR", "spec")):
                node = material.node_tree.nodes.get(f"HOI4_{role}_TEXTURE")
                if node and node.image and node.image.filepath:
                    material["hoi4_" + key] = Path(node.image.filepath).name
    return set(pdx["list_scene_pdx_meshes"]())


def streams(path, worker):
    """Read the mesh itself. The native text companion is Paradox text, not an indented dump."""
    result = []
    objects = worker.read(path).child("object")
    if objects is None:
        raise RuntimeError(f"No object in {path.name}")
    for shape in objects.children:
        meshes = [child for child in shape.children if child.name == "mesh"]
        for index, mesh in enumerate(meshes):
            points, triangles = (mesh.properties.get(key) or [] for key in ("p", "tri"))
            if not points or len(points) % 3 or not all(math.isfinite(x) for x in points):
                raise RuntimeError(f"{shape.name} has an incomplete position stream")
            if not triangles or len(triangles) % 3 or not all(type(i) is int for i in triangles):
                raise RuntimeError(f"{shape.name} has an incomplete triangle stream")
            if min(triangles) < 0 or max(triangles) >= len(points) // 3:
                raise RuntimeError(f"{shape.name} triangle index outside its position stream")
            result.append(dict(stream_index=len(result), object_name=shape.name, mesh_index=index,
                               vertices=len(points) // 3, position_components=len(points),
                               triangle_indices=len(triangles), triangles=len(triangles) // 3,
                               minimum_index=min(triangles), maximum_index=max(triangles)))
    if not result:
        raise RuntimeError(f"No exported mesh streams in {path.name}")
    return result


def import_pair(pdx, mesh, path, scene):
    """Match scene samples to the clip. Refuse to guess between multiple rigs in one export."""
    result = pdx["import_meshfile"](str(mesh), imp_mesh=True, imp_skel=True, imp_locs=True,
                                    join_materials=not pdx.get("native"), bonespace=False)
    if path is None:
        return
    if not pdx.get("native"):
        pdx["import_animfile"](str(path), frame_start=1)
        return
    rigs = result["armatures"]
    if len(rigs) != 1:
        raise RuntimeError(f"Expected one armature for the preview of {path.name}, found {len(rigs)}")
    fps = pdx["worker"].read(path).child("info").properties["fps"][0]
    if not 0 < fps <= 32767:
        raise ValueError(f"{path}: invalid sample rate {fps}")
    scene.render.fps = max(1, round(fps))
    scene.render.fps_base = scene.render.fps / fps
    pdx["import_animfile"](str(path), frame_start=1, target=rigs[0])


def expected_roots(rig, module, start, bpy):
    """In a new rig the root is its evaluated world pose. Imported rigs retain their original bind axes."""
    scene = bpy.context.scene
    current, subframe = scene.frame_current, scene.frame_subframe
    base = rig.matrix_world.copy()
    expected = {}
    try:
        scene.frame_set(start)
        deps = bpy.context.evaluated_depsgraph_get()
        evaluated = rig.evaluated_get(deps)
        for bone in rig.data.bones:
            if bone.parent is not None:
                continue
            world = evaluated.matrix_world @ evaluated.pose.bones[bone.name].matrix
            basis = module.C
            if "hoi4_inverse" in bone:
                world = world @ bone.matrix_local.inverted() @ base.inverted() @ basis @ module._bind(rig, bone) @ basis
            translation, rotation, _ = (basis @ world @ basis).decompose()
            expected[bone.get("hoi4_name", bone.name)] = {
                "t": list(translation), "q": [rotation.x, rotation.y, rotation.z, rotation.w],
            }
    finally:
        scene.frame_set(current, subframe=subframe)
    return expected


def transform_report(path, tree, expected, start):
    """Check original translations, rotation signs and scale with no second write or root correction."""
    info = tree.child("info")
    samples = tree.child("samples")
    if info is None or not expected:
        raise RuntimeError(f"{path.name} has no initial root pose to compare")
    for name, pose in expected.items():
        bone = info.child(name)
        if bone is None:
            raise RuntimeError(f"Exported root {name} is missing")
        t = bone.properties["t"]
        q = bone.properties["q"]
        dt = math.dist(t, pose["t"])
        dq = min(math.dist(q, [s * x for x in pose["q"]]) for s in (-1, 1))
        if not math.isfinite(dt + dq) or dt > 1e-5 or dq > 1e-5:
            raise RuntimeError(f"Initial {name} transform differs from its evaluated root pose")
    scales = [x for bone in info.children for x in bone.properties.get("s", [])]
    if samples:
        scales.extend(samples.properties.get("s", []))
    if any(not math.isfinite(v) or abs(v - 1.) > 1e-5 for v in scales):
        raise RuntimeError("Apply armature scale and remove bone scale keys before exporting this unit")
    scale = dict(policy="verify_bone_scales", translation_scale=1., initial_scale_values_changed=0,
                 sample_scale_values_changed=0, initial_translation_values_changed=0, sample_translation_values_changed=0,
                 remaining_non_unit_initial_scales=0, remaining_non_unit_sample_scales=0)
    roots = dict(policy="verify_evaluated_world_roots", frame_start=start, expected_world_initial_roots=expected,
                 serialized_readback_passed=True, child_and_sample_fields_preserved=True, changes={},
                 file_sha256=hashlib.sha256(path.read_bytes()).hexdigest().upper())
    return scale, roots
