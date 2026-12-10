"""Bind a new weaponless body to vanilla's skeleton and export it with that skeleton unchanged (the vanilla rig trial, D-329).

`bind_to_vanilla_rig(req, h)` is the worker operation `bind_to_vanilla_rig`. It imports a vanilla skinned `.mesh` (the job holds a read-only
copy of the game file named in `vanilla_mesh_rel`) with the pinned io_pdx_mesh, imports the new body (`new_glb_rel`), fits it to vanilla's
rest pose, transfers vanilla's skin weights by nearest surface point and exports the new `.mesh` with vanilla's skeleton. The maths is
the sibling `vanilla_rig.py` (numpy only). The helpers above the handler are pure and tested without Blender (`tests/test_vanilla_rig_bind.py`). Payload:

- `vanilla_mesh_rel`, `new_glb_rel`, `output_mesh_rel` (a new `.mesh`), `report_rel` (a new `.json`), all relative to the job root;
- `vanilla_exclude` (name fragments of vanilla objects that are not the body, default `collision`);
- `source_arm_degrees` (how far the new body's arms hang below horizontal, default 0 for a T pose);
- `proportion_limit` (default 1.3) and `force` (export even when the verdict fails, for a look at the result; default false).

The handler never writes outside `output_mesh_rel` (and its `.txt` beside it) and `report_rel`, and it does not save a `.blend`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Sequence

PAYLOAD_KEYS = {"vanilla_mesh_rel", "new_glb_rel", "output_mesh_rel", "report_rel", "vanilla_exclude", "source_arm_degrees", "proportion_limit", "force"}
REQUIRED = {"vanilla_mesh_rel", "new_glb_rel", "output_mesh_rel", "report_rel"}
ARM_BONES = ("LeftArm", "RightArm", "LeftForeArm", "RightForeArm", "LeftHand", "RightHand", "Hip")


def load_rig():
    """The numpy maths, `adapter/vanilla_rig.py` (a flat sibling, as the adapter's source closure requires)."""

    import vanilla_rig

    return vanilla_rig


def validate_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(payload, dict) or set(payload) - PAYLOAD_KEYS or REQUIRED - set(payload):
        raise ValueError("Require exactly vanilla_mesh_rel, new_glb_rel, output_mesh_rel, report_rel and the optional bind settings.")
    for key in ("vanilla_mesh_rel", "new_glb_rel", "output_mesh_rel", "report_rel"):
        if not isinstance(payload[key], str) or not re.fullmatch(r"[A-Za-z0-9_./-]{1,200}", payload[key]):
            raise ValueError(f"{key} must be a plain relative path.")
    if not payload["vanilla_mesh_rel"].endswith(".mesh") or not payload["output_mesh_rel"].endswith(".mesh") or payload["output_mesh_rel"] == payload["vanilla_mesh_rel"]:
        raise ValueError("Require a vanilla .mesh to read and a different .mesh to write.")
    if not payload["new_glb_rel"].lower().endswith((".glb", ".gltf")) or not payload["report_rel"].endswith(".json"):
        raise ValueError("Require a .glb or .gltf body and a .json report.")
    degrees = payload.get("source_arm_degrees", 0.0)
    limit = payload.get("proportion_limit", 1.3)
    if isinstance(degrees, bool) or not isinstance(degrees, (int, float)) or not -90 <= degrees <= 90:
        raise ValueError("source_arm_degrees must be between -90 and 90.")
    if isinstance(limit, bool) or not isinstance(limit, (int, float)) or not 1.0 < limit <= 3.0:
        raise ValueError("proportion_limit must be above 1 and at most 3.")
    exclude = payload.get("vanilla_exclude", ["collision"])
    if not isinstance(exclude, list) or not all(isinstance(x, str) and x for x in exclude):
        raise ValueError("vanilla_exclude must be a list of name fragments.")
    if not isinstance(payload.get("force", False), bool):
        raise ValueError("force must be true or false.")
    return payload


def weight_groups(joints, weights, bones: Sequence[str]) -> List[Dict[str, float]]:
    """Per vertex, the bone name -> weight rows the vertex groups are written from. Rows sum to one, zero and unused slots are skipped."""

    rows: List[Dict[str, float]] = []
    for js, ws in zip(joints, weights):
        row: Dict[str, float] = {}
        for j, w in zip(js, ws):
            if int(j) >= 0 and float(w) > 0:
                row[bones[int(j)]] = row.get(bones[int(j)], 0.0) + float(w)
        rows.append(row)
    return rows


def check_axes(rig, bone_positions: Dict[str, Any]) -> None:
    """The maths assumes Blender's Z up and vanilla's left arm on +X. Stop with a clear message when the import came out otherwise."""

    axes = rig.BLENDER_AXES
    missing = [name for name in ARM_BONES if name not in bone_positions]
    if missing:
        raise RuntimeError("The vanilla skeleton lacks bones the fit needs: " + ", ".join(missing))
    left, right, hand = bone_positions["LeftArm"], bone_positions["RightArm"], bone_positions["LeftHand"]
    if not left[axes.side] > right[axes.side]:
        raise RuntimeError("The vanilla left arm is not on +X after import; the fit's axes do not match this io_pdx_mesh.")
    if not hand[axes.up] < left[axes.up]:
        raise RuntimeError("The vanilla hand is not below its shoulder after import; Z is not up.")


# ---------------------------------------------------------------------------------------------------------------------------------
# The Blender side. Not covered by the unit tests: it needs a Blender run, which the trial's run plan schedules.
# ---------------------------------------------------------------------------------------------------------------------------------


def _world_arrays(bpy, objects):
    """World-space vertex positions, triangles and (per vertex) the vertex group name -> weight rows of the given mesh objects."""

    import numpy as np

    positions, triangles, rows = [], [], []
    for obj in objects:
        mesh = obj.data
        mesh.calc_loop_triangles()
        base = sum(len(p) for p in positions)
        matrix = obj.matrix_world
        positions.append(np.array([tuple(matrix @ v.co) for v in mesh.vertices], dtype=float).reshape(-1, 3))
        triangles.append(np.array([t.vertices[:] for t in mesh.loop_triangles], dtype=np.int64).reshape(-1, 3) + base)
        names = {g.index: g.name for g in obj.vertex_groups}
        rows.extend({names[g.group]: g.weight for g in v.groups if g.group in names} for v in mesh.vertices)
    return np.concatenate(positions), np.concatenate(triangles), rows


def _import_vanilla(h: Dict[str, Any], req: Dict[str, Any], path: Path, exclude: Sequence[str]):
    """Import vanilla's mesh and skeleton. Returns the io_pdx_mesh handle, the armature, its body meshes and the bone data."""

    import numpy as np

    bpy = h["bpy"]
    pdx = h["load_pdx"](req["io_pdx_root"])
    before = set(bpy.data.objects)
    pdx["import_meshfile"](str(path), imp_mesh=True, imp_skel=True, imp_locs=False, join_materials=True, bonespace=False)
    objects = [o for o in bpy.data.objects if o not in before]
    armatures = [o for o in objects if o.type == "ARMATURE"]
    if len(armatures) != 1:
        raise RuntimeError(f"Expected one vanilla armature, found {len(armatures)}.")
    armature = armatures[0]
    if any(abs(c - 1.0) > 1e-4 for c in armature.matrix_world.to_scale()):
        raise RuntimeError("The vanilla armature is scaled after import; the export would not keep vanilla's skeleton.")
    skip = [x.lower() for x in exclude]
    meshes = [o for o in objects if o.type == "MESH" and not any(x in o.name.lower() for x in skip)]
    if not meshes:
        raise RuntimeError("The vanilla file has no body mesh once the excluded names are removed.")
    bones = [b.name for b in armature.data.bones]
    positions = {b.name: np.array(tuple(armature.matrix_world @ b.head_local), dtype=float) for b in armature.data.bones}
    return pdx, armature, meshes, bones, positions


def _vanilla_skin(bpy, meshes, bones):
    """Vanilla's world positions, triangles and the (V, 4) joint and weight columns of its skin."""

    import numpy as np

    positions, triangles, rows = _world_arrays(bpy, meshes)
    index = {name: i for i, name in enumerate(bones)}
    joints = np.full((len(rows), 4), -1, dtype=np.int64)
    weights = np.zeros((len(rows), 4))
    for i, row in enumerate(rows):
        for slot, (name, weight) in enumerate(sorted(row.items(), key=lambda kv: -kv[1])[:4]):
            if name in index:
                joints[i, slot], weights[i, slot] = index[name], weight
    return positions, triangles, joints, weights


def _import_new_body(bpy, path: Path):
    """Import the new body and join its parts into one mesh object. An armature in the file is refused: the route uses vanilla's."""

    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    imported = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in imported if o.type == "MESH"]
    if not meshes or any(o.type == "ARMATURE" for o in imported):
        raise RuntimeError("The new body must be a plain mesh with no armature; Tripo's rig is not used in this route.")
    for obj in imported:
        if obj.type != "MESH":
            bpy.data.objects.remove(obj, do_unlink=True)
    bpy.ops.object.select_all(action="DESELECT")
    for obj in meshes:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()
    return bpy.context.view_layer.objects.active


def _apply_binding(bpy, new, armature, bones: Sequence[str], fitted, transfer, material) -> None:
    """Write the fitted positions and the transferred weights into the new mesh and parent it to vanilla's armature."""

    mesh = new.data
    new.matrix_world = type(new.matrix_world)()  # identity: the fitted positions are world positions
    mesh.vertices.foreach_set("co", fitted.reshape(-1))
    mesh.update()
    new.name = "bound_body"
    for group in list(new.vertex_groups):
        new.vertex_groups.remove(group)
    for name in bones:
        new.vertex_groups.new(name=name)
    for vertex, row in enumerate(weight_groups(transfer.joints, transfer.weights, bones)):
        for name, weight in row.items():
            new.vertex_groups[name].add([vertex], weight, "REPLACE")
    new.parent = armature
    new.parent_type = "OBJECT"
    new.matrix_parent_inverse = armature.matrix_world.inverted()
    for modifier in list(new.modifiers):
        new.modifiers.remove(modifier)
    new.modifiers.new(name="Armature", type="ARMATURE").object = armature
    if not mesh.materials and material is not None:
        mesh.materials.append(material.copy())


def _export(bpy, h: Dict[str, Any], pdx: Dict[str, Any], new, output: Path) -> Dict[str, Any]:
    bpy.ops.object.select_all(action="DESELECT")
    new.select_set(True)
    bpy.context.view_layer.objects.active = new
    pdx["set_mesh_index"](new.data, 0)
    output.parent.mkdir(parents=True, exist_ok=True)
    exporter = h["run_captured"](pdx, "export_meshfile", str(output), exp_mesh=True, exp_skel=True, exp_locs=False, exp_selected=True,
                                 as_blendshape=False, debug_mode=True, split_verts=False, sort_verts="+", plain_txt=True)
    return {"exported": output.is_file(), "output_mesh_bytes": output.stat().st_size if output.is_file() else 0,
            "exporter_warnings": h["exporter_warnings"](exporter)}


def bind_to_vanilla_rig(req: Dict[str, Any], h: Dict[str, Any]) -> Dict[str, Any]:
    bpy = h["bpy"]
    payload = validate_payload(req["payload"])
    job = Path(req["job_root"]).resolve()
    vanilla_path = h["within"](job, payload["vanilla_mesh_rel"])
    glb_path = h["within"](job, payload["new_glb_rel"])
    output = h["within"](job, payload["output_mesh_rel"], allow_missing=True)
    report_path = h["within"](job, payload["report_rel"], allow_missing=True)
    if output.exists() or output.with_suffix(".txt").exists() or report_path.exists():
        raise FileExistsError("The output mesh or the report already exists; choose new names.")
    rig = load_rig()

    h["clear_scene"]()
    pdx, armature, meshes, bones, bone_positions = _import_vanilla(h, req, vanilla_path, payload.get("vanilla_exclude", ["collision"]))
    check_axes(rig, bone_positions)
    v_positions, v_triangles, v_joints, v_weights = _vanilla_skin(bpy, meshes, bones)
    new = _import_new_body(bpy, glb_path)
    n_positions, n_triangles, _ = _world_arrays(bpy, [new])

    result = rig.bind(n_positions, n_triangles, v_positions, v_triangles, v_joints, v_weights, bones, bone_positions, rig.BLENDER_AXES,
                      source_arm_degrees=float(payload.get("source_arm_degrees", 0.0)), limit=float(payload.get("proportion_limit", 1.3)))
    report: Dict[str, Any] = {
        "operation": "bind_to_vanilla_rig", "passed": result["passed"], "fit": result["fit"], "fit_report": result["fit_report"],
        "proportions": result["proportions"], "vanilla_vertices": int(len(v_positions)), "new_vertices": int(len(n_positions)),
        "new_triangles": int(len(n_triangles)), "bones": len(bones), "exported": False, "forced": bool(payload.get("force", False)),
        "new_provider_call": False,
    }
    if not result["passed"] and not payload.get("force", False):
        report["status"] = "refused_fit_or_proportions_failed"
        return _write_report(report_path, report, job)

    material = meshes[0].data.materials[0] if meshes[0].data.materials else None
    _apply_binding(bpy, new, armature, bones, result["positions"], result["transfer"], material)
    report.update(_export(bpy, h, pdx, new, output))
    report["material"] = "copied from the vanilla body; set the textures before the game load" if material is not None else "none"
    report["skeleton_check"] = "not run here: run lib/vanilla_bind_check.py on the output and the vanilla file"
    report["status"] = "exported_requires_kit_checks_and_visual_review" if report["exported"] else "export_needs_attention"
    return _write_report(report_path, report, job)


def _write_report(path: Path, report: Dict[str, Any], job: Path) -> Dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    report["report"] = path.relative_to(job).as_posix()
    path.write_text(json.dumps(report, indent=2, allow_nan=False, default=_plain) + "\n", encoding="utf-8")
    return report


def _plain(value):
    if hasattr(value, "tolist"):
        return value.tolist()
    if hasattr(value, "item"):
        return value.item()
    raise TypeError(type(value).__name__)
