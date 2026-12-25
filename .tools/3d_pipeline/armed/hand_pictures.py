"""Inspect both grips from four sides of the actual exported rifle.

    python hand_pictures.py FOLDER OUT.png [SIZE]

Keep the connected sleeve at the wrist. Cutting at a dominant bone
boundary leaves holes that can look like the gun piercing the hand.
"""

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from armed import raster
from lib import pdx_binary, pdx_deform

ROLES = ("idle", "move", "attack", "defend", "retreat", "death")
SIDES = ("Right", "Left")
FLIP = np.array([1., 1., -1.])
LABEL = 24


def load(path, picture):
    mesh = pdx_deform.load_mesh(path)
    uv = np.vstack([np.asarray(x.properties["u0"]).reshape(-1, 2)
                    for shape in pdx_binary.read(path).child("object").children
                    for x in shape.children if x.name == "mesh"])
    points = mesh.positions * FLIP
    with Image.open(picture) as image:
        texture = raster.shrink(image, 1536)
    return mesh, (uv, texture, raster.winding(points - points.mean(0), mesh.triangles))


def views(hand, gun, middle, along, arm, size, wide):
    """Four pictures around the bore, starting on the forearm side."""
    along = along / np.linalg.norm(along)
    first = arm - (arm @ along) * along
    first /= max(np.linalg.norm(first), 1e-8)
    second = np.cross(along, first)
    for angle in np.radians((45, 135, 225, 315)):
        z = first * np.cos(angle) + second * np.sin(angle)
        rotation = np.stack([np.cross(along, z), along, z])
        scene = [((points - middle) @ rotation.T + [0, wide * .43, 0], *surface)
                 for points, *surface in (hand, gun)]
        yield raster.raster(scene, 0., size, wide, 1., back=(90, 101, 87))


def main():
    folder = Path(sys.argv[1])
    size = int(sys.argv[3]) if len(sys.argv) > 3 else 260
    path = min(folder.glob("*.mesh"), key=lambda f: len(f.name))
    body, paint = load(path, folder / f"{path.stem}_diffuse.dds")
    texture = folder / f"{path.stem}_weapon_diffuse.dds"
    gun, metal = load(folder / f"{path.stem}_weapon.mesh", texture if texture.is_file() else folder / "weapon.png")
    bones = [name.split(":")[-1] for name in body.bones]
    bind = np.linalg.inv(body.inverse_bind)
    lead = np.array(bones)[body.joints[np.arange(len(body.positions)), body.weights.argmax(1)]]
    weapon = bones.index("Weapon")
    # Use a single barrel direction for the whole sheet. A PCA sign can
    # otherwise flip the gun between a standing pose and a crouched one.
    axis = np.linalg.svd(gun.positions - gun.positions.mean(0), full_matrices=False)[2][0]
    offset = gun.positions @ axis
    if abs(offset.min()) > abs(offset.max()):
        axis = -axis
    sheet = Image.new("RGB", (size * 8, (size + LABEL) * len(ROLES)), (26, 34, 36))
    pen = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=min(14, size // 15))
    for row, role in enumerate(ROLES):
        clip = pdx_deform.load_anim(folder / f"{path.stem}_{role}.anim")
        matrix = pdx_deform.skinning_matrices(body, clip)[0]
        skin = pdx_deform.skin(body, matrix) * FLIP
        world = matrix @ bind
        hang = world[weapon]
        rifle = (gun.positions @ hang[:3, :3].T + hang[:3, 3]) * FLIP
        along = (hang[:3, :3] @ axis) * FLIP
        for h, side in enumerate(SIDES):
            palm = bones.index(side + "Hand")
            elbow = bones.index(side + "ForeArm")
            arm = (world[elbow][:3, 3] - world[palm][:3, 3]) * FLIP
            middle = np.median(skin[lead == side + "Hand"], axis=0)
            sleeve = np.isin(lead, [side + "Hand", side + "ForeArm"])
            hand = (skin, body.triangles[sleeve[body.triangles].all(1)], *paint)
            pictures = views(hand, (rifle, gun.triangles, *metal), middle, along, arm, size, .12 * body.height)
            for i, picture in enumerate(pictures):
                x, y = (h * 4 + i) * size, row * (size + LABEL)
                sheet.paste(picture, (x, y + LABEL))
                label = f"{role.capitalize()}    |    {side} hand    |    {i + 1} of 4"
                pen.text((x + 7, y + 5), label, font=font, fill=(248, 226, 151))
                if x:
                    pen.line((x, y, x, y + LABEL + size - 1), fill=(42, 55, 55))
    sheet.save(sys.argv[2])
    print(sys.argv[2], sheet.size)


if __name__ == "__main__":
    main()
