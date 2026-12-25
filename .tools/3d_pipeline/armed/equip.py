"""Shared GLB checks and assembly for a standing or mounted soldier."""

from __future__ import annotations

import io
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from lib.tripo_arm_seat import SeatError, get, read_glb, trs

HERE = Path(__file__).resolve().parent


class Stop(Exception):
    """A plain reason why nothing was built or copied."""


def run(log: Path, script: str, *args: object, game: Path | None = None) -> str:
    """One step of the build in its own process. Its output goes into the log, a failure stops the command."""

    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    if game is not None:
        env["HOI4_GAME_DIR"] = str(game)
    done = subprocess.run([sys.executable, "-B", str(HERE / script), *map(str, args)], capture_output=True, text=True, encoding="utf-8", env=env)
    with log.open("a", encoding="utf-8", newline="\n") as out:
        out.write(f"== {script}\n{done.stdout}{done.stderr}")
    if done.returncode:
        lines = (done.stdout + "\n" + done.stderr).strip().splitlines()
        issues = [line.strip() for line in lines if line.lstrip().startswith(("ERROR", "STOP", "FAIL", "- "))]
        reason = "\n".join(issues[:4] or lines[-1:]) or "no message"
        hint = repair_hint(Path(script).name, reason)
        raise Stop(f"{Path(script).name} failed. {reason}\n{hint}See {log} for the full output")
    return done.stdout


def repair_hint(step, details):
    """Offer the correction closest to the failed step, keeping the actual finding."""
    text = details.lower()
    if step in ("hand_pictures.py", "clip_pictures.py", "preview_mobile.py"):
        return "Check free space and the exported textures. For a movie, check FFmpeg with libx264. "
    if step in ("fit_fist.py", "give_weapon.py") or any(key in text for key in ("hand", "fist", "wrist", "trigger")):
        return "Check for closed empty fists, a weapon in metres and the grip marks. Use --mirror Left or Right for one damaged hand. "
    if step in ("check_unit.py", "class_clips.py"):
        return "Check the rig, weapon length and grip positions. The muzzle should point along +Y. "
    if step == "check_unit_files.py" and any(key in text for key in ("squash", "stretch", "torn")):
        return "Inspect the named pose and repair the skin weights at the folded joint before exporting again. "
    return ""


def geometry(doc, blob, prim, label):
    attrs = prim["attributes"]
    vertex, uv = [get(doc, blob, attrs[key]) for key in ("POSITION", "TEXCOORD_0")]
    indices = get(doc, blob, prim["indices"])
    if not len(indices) or indices.size % 3 or indices.min() < 0 or indices.max() >= len(vertex):
        raise Stop(f"invalid {label} triangles. Triangulate the mesh before exporting")
    if (vertex.shape[1] != 3 or uv.shape != (len(vertex), 2)
            or not np.isfinite(vertex).all() or not np.isfinite(uv).all()):
        raise Stop(f"invalid {label} mesh. Check the positions and UV coordinates before exporting")
    # The weapon writer computes fresh normals, including on an unshaded prop.
    if label in ("rider", "soldier", "horse"):
        if "NORMAL" not in attrs:
            raise Stop(f"export {label} with vertex normals")
        normal = get(doc, blob, attrs["NORMAL"])
        if normal.shape != vertex.shape or not np.isfinite(normal).all():
            raise Stop(f"recalculate the {label}'s normals before exporting")


def check_header(path):
    with path.open("rb") as src:
        magic, version, size, length, kind = struct.unpack("<4sIII4s", src.read(20))
        if (magic, version, kind) != (b"glTF", 2, b"JSON") or length + 28 > size or size != path.stat().st_size:
            raise ValueError
        src.seek(20 + length)
        count, kind = struct.unpack("<I4s", src.read(8))
        if kind != b"BIN\0" or count + 28 + length > size:
            raise ValueError


def check_transforms(doc, label):
    for node in doc["nodes"]:
        if "mesh" in node:
            matrix = np.array(node["matrix"]).reshape(4, 4).T if "matrix" in node else trs(node)
            if not np.allclose(matrix, np.eye(4)):
                raise Stop(f"apply the {label}'s object transforms before exporting the GLB")


def material(doc):
    """The mesh may use any entry, even with one texture atlas."""
    primitive = doc["meshes"][0]["primitives"][0]
    return doc.get("materials", [{}])[primitive.get("material", 0)]


def image_view(doc, reference):
    """Follow the material, texture and image indices rather than assuming image zero is colour."""
    if reference is None:
        if len(doc["images"]) != 1:
            raise Stop("assign the colour image to the base colour of the mesh material and export the GLB")
        index = 0  # a standalone prop with a single embedded picture
    else:
        if reference.get("texCoord", 0) != 0:
            raise Stop("use the first UV set for the texture, then export the GLB")
        texture = doc["textures"][reference["index"]]
        index = texture.get("source", texture.get("extensions", {}).get("EXT_texture_webp", {}).get("source"))
    return doc["bufferViews"][doc["images"][index]["bufferView"]]


def texture(doc, blob, reference):
    view = image_view(doc, reference)
    start = view.get("byteOffset", 0)
    with Image.open(io.BytesIO(blob[start:start + view["byteLength"]])) as image:
        return image.convert("RGB")


def check_textures(doc, label):
    mat = material(doc)
    pbr = mat.get("pbrMetallicRoughness", {})
    if label in ("rider", "soldier", "horse"):
        if "normalTexture" not in mat or "baseColorTexture" not in pbr:
            raise Stop(f"export {label} with PBR on, including colour and normal textures")
        image_view(doc, mat["normalTexture"])
        if "metallicRoughnessTexture" in pbr:
            image_view(doc, pbr["metallicRoughnessTexture"])
    image_view(doc, pbr.get("baseColorTexture"))


def check_primitives(doc, blob, primitives, label, humanoid):
    for prim in primitives:
        if "POSITION" not in prim["attributes"]:
            raise Stop(f"export {label} with vertex positions")
        if humanoid and not {"JOINTS_0", "WEIGHTS_0"} <= prim["attributes"].keys():
            raise Stop(f"export a rigged Tripo {label} with skin weights on all meshes")
        if "indices" not in prim or prim.get("mode", 4) != 4 or "TEXCOORD_0" not in prim["attributes"]:
            raise Stop(f"export {label} as indexed triangles with UV coordinates")
        geometry(doc, blob, prim, label)


def source(path: Path, label: str):
    if not path.is_file():
        raise Stop(f"no such file: {path}. Give the path to the exported {label} GLB")
    try:
        check_header(path)
        doc, blob = read_glb(path)
        if "KHR_draco_mesh_compression" in doc.get("extensionsRequired", []):
            raise Stop(f"{path.name} uses Draco compression. Export a plain GLB with embedded textures")
        humanoid = label in ("rider", "soldier")
        if humanoid:
            check_humanoid(doc, label)
        primitives = [p for mesh in doc["meshes"] for p in mesh["primitives"]]
        if not blob or not primitives or not doc.get("images") or not doc.get("nodes"):
            raise Stop(f"export {label} as a single GLB with embedded textures")
        if any("bufferView" not in im for im in doc["images"]):
            raise Stop(f"embed the {label} textures in its GLB")
        check_primitives(doc, blob, primitives, label, humanoid)
        if not humanoid and len(primitives) != 1:
            raise Stop(f"join {label} into one textured mesh with one material and apply transforms before exporting")
        check_transforms(doc, label)
        if humanoid and len({prim.get("material", 0) for prim in primitives}) > 1:
            raise Stop(f"pack the {label} into one PBR texture atlas before rigging")
        check_textures(doc, label)
    except (SeatError, KeyError, TypeError, IndexError, ValueError, AttributeError, struct.error) as error:
        raise Stop(f"could not read {label} in {path}, export a textured binary glTF (.glb)") from error
    return doc, blob


def check_humanoid(doc, label):
    needed = {"Hips", "Spine", "Spine1", "Spine2", "Neck", "Head"}
    for side in ("Left", "Right"):
        needed.update(side + part for part in ("UpLeg", "Leg", "Foot", "ToeBase", "Shoulder", "Arm", "ForeArm", "Hand"))
    if not doc.get("skins"):
        raise Stop(f"the {label} has no skeleton. Export the rigged humanoid with closed empty fists")
    skin = doc["skins"][0]
    try:
        names = {doc["nodes"][i].get("name", "").split(":")[-1] for i in skin.get("joints", [])}
    except (IndexError, TypeError, AttributeError) as error:
        raise Stop(f"invalid {label} joints. Export the rigged humanoid and skin together") from error
    if not needed <= names:
        raise Stop(f"export a Tripo humanoid {label} with these missing joints: " + ", ".join(sorted(needed - names)))
    if "inverseBindMatrices" not in skin:
        raise Stop(f"export the {label}'s bind pose and skeleton together in one GLB")


def weapon_class(doc, choice):
    nodes = {node.get("name") for node in doc["nodes"]}
    rifle = bool(nodes.intersection(("fore", "grip_2", "muzzle", "butt")))
    if choice == "auto":
        choice = "rifle" if rifle else "lance"
    if choice == "rifle" and not ("grip" in nodes and ("fore" in nodes or "grip_2" in nodes)):
        raise Stop("give the rifle a grip and a fore (or grip_2) node, muzzle along +Y and sights along +Z")
    if choice == "rifle":
        from armed.gun_nodes import locations

        try:
            markers = locations(doc)
        except (ValueError, KeyError, TypeError, IndexError, np.linalg.LinAlgError) as error:
            raise Stop(f"export valid rifle markers in metres. {error}") from error
        if not all(np.isfinite(p).all() for p in markers.values()):
            raise Stop("export finite coordinates for the rifle markers")
        if markers["fore"][1] <= markers["grip"][1]:
            raise Stop("place the rifle's fore marker ahead of grip along +Y and export both node translations")
        if "butt" in markers and markers["butt"][1] >= markers["grip"][1]:
            raise Stop("place the butt behind grip at the shoulder end of the stock")
        if "muzzle" in markers and markers["muzzle"][1] <= markers["fore"][1]:
            raise Stop("place the muzzle marker at the open end of the barrel ahead of fore")
    if choice == "lance" and ("muzzle" in nodes or "fore" in nodes):
        raise Stop("this weapon has rifle markers, use --weapon-class rifle or remove the muzzle and fore nodes")
    return choice


def prepare(a, unit, log, *, gun=None):
    """Start with a standing humanoid. Fit the grip before changing any pose."""
    model, bones, armed = (unit / name for name in ("model", "bones", "armed"))
    bones.mkdir()
    armed.mkdir()
    rifle = gun is not None or a.weapon_class == "rifle"
    weapon = gun or a.weapon
    if rifle:
        normalised = bones / ("gun.glb" if gun is not None else "rifle.glb")
        run(log, "gun_nodes.py", weapon, normalised)
        weapon = normalised
    run(log, "glb_to_mesh.py", a.body, model, a.name, "--height", a.height)
    for path in [*model.glob("*.dds"), model / "hands.json", model / "fingers.npy"]:
        shutil.copyfile(path, bones / path.name)
    if (model / "pack.json").is_file():
        shutil.copy(model / "pack.json", armed)
    mesh = bones / f"{a.name}.mesh"
    run(log, "add_bones.py", model / mesh.name, mesh)
    run(log, "soft_wrist.py", mesh)
    run(log, "slim_legs.py", mesh)
    size = ("--body-metres", a.metres, "--thick", a.thick)
    other = ("--left-holds", weapon) if rifle else ()
    mirror = ("--mirror", a.mirror) if a.mirror else ()
    run(log, "fit_fist.py", bones, "--right-holds", weapon, *other, *size, *mirror)
    run(log, "soft_wrist.py", mesh)
    run(log, "give_weapon.py", bones, weapon, armed, *size)
    if getattr(a, "shield", None):
        run(log, "give_weapon.py", armed, a.shield, armed, "--shield", "--body-metres", a.metres)
    return armed / mesh.name


def finish(armed, log):
    if (armed.parent / "pack.json").is_file():
        run(log, "fit_pack.py", armed.parent)
    run(log, "soft_cloth.py", armed.parent)
    run(log, "small_pieces.py", armed)
    run(log, "separate.py", armed.parent, armed.parent.parent / "sep")
