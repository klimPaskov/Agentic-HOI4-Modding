"""The split stage: cut a weapon that was modelled in the hand out of a Tripo-rigged body, then hold, clear and drop it as the grip stage does.

    blender -b --factory-startup --python split_weapon.py -- <body.glb> --out <rigged.glb> [--report report.json] [--hand RightHand]
        [--hold-clips idle,walk,hit_to_body_01,flee_01] [--hold-fade-clips chop] [--release-clips defeat_03] [--clearance-clips ...]
        [--hold-hand picture | out,forward,up] [--hold-axis picture | x,y,z]

For a job whose weapon was generated in the hand in one Tripo model (`tripo.weapon.source` "split"): the body is Tripo's Animate export
(the 65-joint skeleton and every clip). Tripo's auto-rig skins such a weapon to the finger bones, so every clip bends and stretches it, and the
clips are made for an empty hand, so even rigid it is swung through the body: on a total conversion mod's spear levy (2026-12-19) the spear
sat 78 to 90 degrees off the picture's upright pose in every role from frame 0, went into the body in five roles and 51% of the height
under the ground in the death (lib/tripo_split.py has the numbers). The steps:

1. Find the weapon by its weight on the hand and its fingers (`lib/tripo_split.find_weapon`) and cut its faces out of the body into their
   own mesh, `tripo_part_1`. The fist stays in the body as Tripo modelled it round the haft. A shield on the other forearm or in the
   other hand (`lib/tripo_split.find_strapped`) stays in the body but is bound wholly to that hand, so the wrist no longer bends it
   (`--keep-other-hand` leaves Tripo's weights). The gap the fist leaves in the cut haft is closed with a tube of the haft's radius
   (`lib/tripo_split.haft_gap`), or a dropped spear reads as two pieces.
2. Drop the holding hand's finger channels from every clip, so the modelled fist keeps its shape (the intake merges the fingers into the
   hand anyway).
3. The grip stage's steps from the bind on (`tripo/grip_weapon.py`): the weapon bound rigidly to its own `Weapon` bone under the hand, the
   arm hold in the hold clips, the hold fading as the attack starts, the clearance in every clip named, the drop at the death's fall. The
   hold's target is the picture's own grip point and weapon axis (`--hold-hand picture`, `--hold-axis picture`, the defaults), so the
   first frame of each held clip carries the weapon as the picture does.

`tripo/arm_unit.py` runs this stage with `--no-clearance` and then `tripo/drive_weapon.py`, which sets the weapon's bone by a rule per
role: the clearance search here took 38.6 machine minutes on the levy and still swung the spear with the empty hand.

The result has the grip stage's shape (body `tripo_part_0`, weapon `tripo_part_1` on `Weapon`), so the intake takes it as a separately modelled
weapon: `--rigid-part tripo_part_1=Weapon` with `release_roles` ["death"]. Exit 0 when written and clean, 3 when a frame could not be cleared
or the drop failed (the files are still written), 2 when no weapon is found in the hand (`lib/tripo_split.NoWeapon` says why).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

PIPELINE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import grip_weapon as GW
from lib import tripo_clearance as CL
from lib import tripo_split as SP
from lib.tripo_shield import SHIELD_BONE, SHIELD_PART

PREFIX = GW.PREFIX


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("body", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--hand", default="RightHand")
    parser.add_argument("--hold-clips", default="")
    parser.add_argument("--hold-fade-clips", default="")
    parser.add_argument("--release-clips", default="")
    parser.add_argument("--release-drop", type=float, default=0.04)
    parser.add_argument("--clearance-clips", default="")
    parser.add_argument("--soft-share", type=float, default=CL.SOFT_SHARE)
    parser.add_argument("--no-clearance", action="store_true")
    parser.add_argument("--clearance-allow-fail", action="store_true")
    parser.add_argument("--hold-hand", default="picture", help="'picture' (the rest pose's grip point) or out,forward,up as shares of the height")
    parser.add_argument("--hold-axis", default="picture", help="'picture' (the rest pose's weapon axis) or x,y,z")
    parser.add_argument("--keep-other-hand", action="store_true", help="leave a piece on the other forearm or hand (a shield) with Tripo's weights")
    parser.add_argument("--cut-shield", action="store_true", help="cut the piece on the other forearm (a shield) onto its own bone Shield as tripo_part_2")
    parser.add_argument("--ease-snaps", type=float, default=14.0)
    parser.add_argument("--check-frames", type=int, default=6)
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    args = parser.parse_args(argv)
    args.weapon_bone, args.weapon, args.dump_grip = True, None, None
    return args


def family_weights(body, hand) -> np.ndarray:
    """Each vertex's weight on the hand and its finger bones (Tripo's weights, normalised per vertex)."""

    family = {g.index for g in body.vertex_groups if g.name.startswith(PREFIX + hand)}
    out = np.zeros(len(body.data.vertices))
    for v in body.data.vertices:
        total = sum(g.weight for g in v.groups)
        if total > 0:
            out[v.index] = sum(g.weight for g in v.groups if g.group in family) / total
    return out


def delete_faces(obj, face_mask) -> None:
    """Delete the faces of `obj` where `face_mask` is true, and the vertices left with no face."""

    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if face_mask[f.index]], context="FACES")
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()


def split(c) -> None:
    """Cut the weapon out of the body into its own mesh object (world coordinates, no parent, no weights yet)."""

    body = c.body
    triangles = GW.body_triangles(body)
    try:
        found = SP.find_weapon(c.rest_coords, family_weights(body, c.hand), c.palm_centre, triangles)
    except SP.NoWeapon as problem:
        print(f"split_weapon: no weapon in {c.hand}: {problem}", file=sys.stderr)
        sys.stdout.flush()
        sys.stderr.flush()
        import os

        os._exit(2)
    mask = found["mask"]
    in_weapon = np.array([all(mask[i] for i in p.vertices) for p in body.data.polygons])
    weapon = body.copy()
    weapon.data = body.data.copy()
    bpy.context.scene.collection.objects.link(weapon)
    weapon.modifiers.clear()
    weapon.vertex_groups.clear()
    weapon.parent = None
    weapon.matrix_world = body.matrix_world.copy()
    delete_faces(weapon, ~in_weapon)
    delete_faces(body, in_weapon)
    # the weapon in world coordinates with an identity matrix, as the grip stage's placed weapon is
    world = GW.world_array(weapon, GW.mesh_coords(weapon))
    weapon.matrix_world = Matrix.Identity(4)
    weapon.data.vertices.foreach_set("co", world.ravel())
    weapon.data.update()
    c.weapon, c.placed = weapon, world
    c.haft_centre, c.head_dir, c.blade, c.third, c.radius = found["grip"], found["head_dir"], found["blade"], found["third"], found["radius"]
    c.rest_coords = GW.world_array(body, GW.mesh_coords(body))
    c.height = float(np.ptp(c.rest_coords[:, 2]))
    c.ground = float(c.rest_coords[:, 2].min())
    c.centre_x = float(c.rest_coords[:, 0].mean())
    c.groups = GW.dominant_groups(body)
    c.report["split"] = {"weapon_vertices": len(world), "weapon_faces": int(in_weapon.sum()), "inner_vertices": found["inner_vertices"],
                         "length_share_of_height": round(found["length_share"], 3), "haft_radius": round(found["radius"], 4),
                         "grip_point": np.round(found["grip"], 3).tolist(), "axis": np.round(found["head_dir"], 3).tolist(),
                         "body_height_without_weapon": round(c.height, 4)}


def fill_haft_gap(c) -> None:
    """Close the gap the fist leaves in the cut haft (`lib/tripo_split.haft_gap`) with a capped tube of the haft's radius, coloured as the
    haft beside it. Without it a dropped spear reads as two pieces."""

    weapon = c.weapon
    gap = SP.haft_gap(c.placed, np.asarray(c.haft_centre, float), np.asarray(c.head_dir, float), float(c.radius), c.height)
    if gap is None:
        c.report["haft_gap"] = None
        return
    axis = np.asarray(c.head_dir, float) / np.linalg.norm(c.head_dir)
    start, end = gap[0] - c.radius, gap[1] + c.radius  # overlap the cut ends a little
    middle = np.asarray(c.haft_centre, float) + axis * (start + end) / 2
    turn = Matrix(GW_rotation_to(axis)).to_4x4()
    turn.translation = middle.tolist()
    bm = bmesh.new()
    bm.from_mesh(weapon.data)
    uv = bm.loops.layers.uv.active
    before = set(bm.faces)
    nearest = min(bm.faces, key=lambda f: float(np.linalg.norm(np.asarray(f.calc_center_median()) - middle)))
    near_uv = nearest.loops[0][uv].uv.copy() if uv else None
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=8, radius1=float(c.radius), radius2=float(c.radius),
                          depth=float(end - start), matrix=turn)
    for face in set(bm.faces) - before:
        face.material_index = nearest.material_index
        face.smooth = nearest.smooth
        if uv:
            for loop in face.loops:
                loop[uv].uv = near_uv
    bm.to_mesh(weapon.data)
    bm.free()
    weapon.data.update()
    c.placed = GW.mesh_coords(weapon)
    c.report["haft_gap"] = {"from": round(gap[0], 4), "to": round(gap[1], 4), "share_of_height": round((gap[1] - gap[0]) / c.height, 4)}


def GW_rotation_to(axis):
    """The rotation that takes +z to `axis` (bmesh's cone runs along z)."""

    z = np.array([0.0, 0.0, 1.0])
    v, cos = np.cross(z, axis), float(z @ axis)
    if cos < -0.999999:
        return np.diag([1.0, -1.0, -1.0])
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k / (1 + cos)


def bind_other_hand_piece(c) -> None:
    """A shield modelled on the other forearm or in the other hand is bound wholly to that hand (`lib/tripo_split.find_strapped`), so the
    wrist no longer bends it. It stays in the body mesh. `--keep-other-hand` leaves Tripo's weights as they are."""

    if c.args.keep_other_hand:
        return
    body, arm = c.body, c.arm
    other = "LeftHand" if "Right" in c.hand else "RightHand"
    family = {g.index for g in body.vertex_groups
              if g.name.startswith(PREFIX + other) or g.name == PREFIX + other.replace("Hand", "ForeArm")}
    weights = np.zeros(len(body.data.vertices))
    for v in body.data.vertices:
        total = sum(g.weight for g in v.groups)
        if total > 0:
            weights[v.index] = sum(g.weight for g in v.groups if g.group in family) / total
    segment = (GW.rest_head(arm, PREFIX + other.replace("Hand", "ForeArm")), GW.rest_head(arm, PREFIX + other + "Middle1"))
    mask = SP.find_strapped(c.rest_coords, weights, segment, GW.body_triangles(body))
    indices = [int(i) for i in np.where(mask)[0]]
    if indices and c.args.cut_shield:
        cut_shield(c, mask, other)
        return
    if indices:
        for group in body.vertex_groups:
            group.remove(indices)
        target = body.vertex_groups.get(PREFIX + other) or body.vertex_groups.new(name=PREFIX + other)
        target.add(indices, 1.0, "REPLACE")
    c.groups = GW.dominant_groups(body)
    c.report["other_hand_piece"] = {"hand": other, "vertices_bound": len(indices)}


def cut_shield(c, mask, other) -> None:
    """`--cut-shield`: the shield on the other forearm becomes its own mesh `tripo_part_2`, bound later to its own bone `Shield` under
    that hand (`bind_shield`), so tripo/drive_weapon.py can face it toward the enemy as it does the spear. Bound to the hand it only
    followed the empty arm's turn and read as a tray carried flat in front of the chest."""

    body = c.body
    in_shield = np.array([all(mask[i] for i in p.vertices) for p in body.data.polygons])
    crumbs = SP.shield_crumbs(c.rest_coords, [tuple(p.vertices) for p in body.data.polygons], in_shield)  # its surface the mask missed
    in_shield |= crumbs
    shield = body.copy()
    shield.data = body.data.copy()
    bpy.context.scene.collection.objects.link(shield)
    shield.modifiers.clear()
    shield.vertex_groups.clear()
    shield.parent = None
    shield.matrix_world = body.matrix_world.copy()
    delete_faces(shield, ~in_shield)
    delete_faces(body, in_shield)
    world = GW.world_array(shield, GW.mesh_coords(shield))
    shield.matrix_world = Matrix.Identity(4)
    shield.data.vertices.foreach_set("co", world.ravel())
    shield.data.update()
    c.shield, c.shield_hand, c.shield_world = shield, other, world
    c.rest_coords = GW.world_array(body, GW.mesh_coords(body))
    c.groups = GW.dominant_groups(body)
    c.report["other_hand_piece"] = {"hand": other, "cut_to": SHIELD_PART, "bone": SHIELD_BONE, "vertices": len(world),
                                    "faces": int(in_shield.sum()), "crumb_faces": int(crumbs.sum())}


def bind_shield(c) -> None:
    """The cut shield's bone `Shield`, a child of the other hand at the shield's centre, and the shield bound wholly to it."""

    shield = getattr(c, "shield", None)
    if shield is None:
        return
    arm = c.arm
    centre = c.shield_world.mean(axis=0)
    bpy.ops.object.select_all(action="DESELECT")
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    bone = arm.data.edit_bones.new(PREFIX + SHIELD_BONE)
    inverse_arm = np.linalg.inv(np.array(arm.matrix_world))
    bone.head = Vector(inverse_arm[:3, :3] @ centre + inverse_arm[:3, 3])
    bone.tail = Vector(inverse_arm[:3, :3] @ (centre + np.array([0.0, 0.0, 0.08 * c.height])) + inverse_arm[:3, 3])
    bone.parent = arm.data.edit_bones[PREFIX + c.shield_hand]
    bone.use_connect = False
    bpy.ops.object.mode_set(mode="OBJECT")
    arm.pose.bones[PREFIX + SHIELD_BONE].rotation_mode = "QUATERNION"
    bpy.context.view_layer.update()
    shield.parent = arm
    shield.matrix_parent_inverse = arm.matrix_world.inverted()
    group = shield.vertex_groups.new(name=PREFIX + SHIELD_BONE)
    group.add(list(range(len(shield.data.vertices))), 1.0, "REPLACE")
    modifier = shield.modifiers.new("Armature", "ARMATURE")
    modifier.object = arm
    shield.name, shield.data.name = SHIELD_PART, SHIELD_PART
    c.extra_objects = (shield,)


def drop_finger_channels(c) -> None:
    """The holding hand's finger channels leave every clip: the fist is the modelled rest shape."""

    names = {n for finger in GW.FINGERS for n in GW.finger_names(c.hand, finger)}
    dropped = 0
    for action in bpy.data.actions:
        for fcurve, container in GW.action_fcurves(action):
            bone = fcurve.data_path.split('"')[1] if fcurve.data_path.startswith("pose.bones[") else None
            if bone in names:
                container.remove(fcurve)
                dropped += 1
    c.report["finger_channels_dropped"] = dropped


def picture_hold(c) -> None:
    """`--hold-hand picture` and `--hold-axis picture`: the target is where the rest pose (the picture's pose) holds the weapon."""

    args = c.args
    if args.hold_hand == "picture":
        side = -1.0 if "Right" in c.hand else 1.0
        hips_y = float(GW.rest_head(c.arm, PREFIX + "Hips")[1])
        g = c.haft_centre
        out = (g[0] - c.centre_x) / (side * c.height)
        forward = (hips_y - g[1]) / c.height
        up = (g[2] - c.ground) / c.height
        args.hold_hand = f"{out:.4f},{forward:.4f},{up:.4f}"
    if args.hold_axis == "picture":
        args.hold_axis = ",".join(f"{v:.4f}" for v in c.head_dir)
    c.report["hold_target"] = {"hold_hand": args.hold_hand, "hold_axis": args.hold_axis}


def main():
    args = parse_args()
    from lib import glb_root

    named = [n for text in (args.hold_clips, args.hold_fade_clips, args.release_clips, args.clearance_clips) for n in (text or "").split(",")]
    travelling = glb_root.travelling_clips(args.body, named, deaths=(args.release_clips or "").split(","))
    if travelling:
        print("split_weapon refused: clips that move the hips across the ground " + json.dumps(travelling) +
              "; export the rigged body again from Tripo with \"Animation in Place\" switched on", file=sys.stderr)
        sys.exit(4)
    c = SimpleNamespace(args=args, hand=args.hand, report={"tool": "split_weapon", "body": args.body.name, "hand": args.hand})
    GW.load_body(c)
    GW.find_hand_frame(c)
    split(c)
    fill_haft_gap(c)
    bind_other_hand_piece(c)
    drop_finger_channels(c)
    picture_hold(c)
    GW.bind_weapon(c)
    bind_shield(c)
    GW.hold_arm(c)
    c.report["rotation_keys"] = {action.name: GW.ease_clip(c, action) for action in bpy.data.actions}
    GW.clear_weapon_from_body(c)
    GW.release_clips(c)
    dropped = GW.drop_failures(c)
    lowered = GW.raise_lost(c)
    GW.export_glb(c)
    failed = c.clearance_failed
    if (failed or dropped or lowered) and not args.clearance_allow_fail:
        for label, value in (("CLEARANCE_FAILED", failed), ("DROP_FAILED", dropped), ("RAISE_LOST", lowered)):
            if value:
                print(f"{label} " + json.dumps(value), file=sys.stderr)
        raise SystemExit(3)


if __name__ == "__main__":
    try:
        main()
    except SystemExit as failure:
        import os

        if failure.code not in (None, 0):
            sys.stdout.flush()
            print(f"split_weapon failed: {failure.code}", file=sys.stderr)
            sys.stderr.flush()
            os._exit(1 if failure.code != 3 else 3)
        raise
